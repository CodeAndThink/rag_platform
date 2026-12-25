import json
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, Mock, patch

import psycopg

from app.config import load_config
from app.errors import ApiError
from app.groq import ModelUnavailable
from app.sql_guard import UnsafeQuery, check
from app.structured_query import StructuredQuery, readable, unknown_numbers

CONFIG = load_config("datasets.yaml")
VIEWS = CONFIG["datasets"]["sales_demo"]["views"]
LINES = "analytics.sales_lines"


def run(sql, params=None):
    return check(sql, params or {}, VIEWS, 50)


class GuardTests(unittest.TestCase):
    def test_normal_queries_pass(self):
        for sql, params in (
                (f"SELECT SUM(amount) AS r FROM {LINES} WHERE status = :s AND order_date >= :d", {"s": "completed", "d": "2025-01-01"}),
                ("SELECT region, COUNT(*) AS n FROM sales_lines GROUP BY region ORDER BY n DESC LIMIT 5", {}),
                (f"SELECT DATE_TRUNC('quarter', order_date) AS q, SUM(amount) AS r FROM {LINES} GROUP BY 1 ORDER BY 1", {}),
                (f"SELECT TO_CHAR(order_date, 'YYYY-MM') AS m, COUNT(*) FILTER (WHERE status = 'cancelled') AS c FROM {LINES} GROUP BY 1", {}),
                (f"WITH t AS (SELECT region, SUM(amount) AS r FROM {LINES} GROUP BY region) "
                 "SELECT region, ROUND(100.0 * r / NULLIF(SUM(r) OVER (), 0), 2) AS share, RANK() OVER (ORDER BY r DESC) AS k FROM t", {}),
                (f"SELECT EXTRACT(YEAR FROM order_date) AS y, SUM(CASE WHEN status = :s THEN amount ELSE 0 END) AS r FROM {LINES} GROUP BY 1", {"s": "completed"})):
            self.assertTrue(run(sql, params)[0].startswith(("SELECT", "WITH")), sql)

    def test_unsafe_queries_are_refused(self):
        for sql in (
                "", None, "not sql", "DROP TABLE users", f"DELETE FROM {LINES}", f"UPDATE {LINES} SET amount = 0",
                f"SELECT 1 AS a FROM {LINES}; SELECT 2", "SELECT 1", f"SELECT amount INTO x FROM {LINES}",
                f"SELECT amount FROM {LINES} FOR UPDATE", "SELECT * FROM users", "SELECT * FROM public.users",
                "SELECT * FROM pg_catalog.pg_user", "SELECT * FROM information_schema.tables",
                "SELECT * FROM analytics.demo_orders", f"SELECT amount FROM other.{LINES}", f"SELECT ctid FROM {LINES}",
                f"SELECT s FROM {LINES} s", f"SELECT sales_lines FROM {LINES}", f"SELECT COUNT(s) AS n FROM {LINES} s",
                f"SELECT secret FROM {LINES}", f"SELECT pg_sleep(9) AS a FROM {LINES}",
                f"SELECT set_config('role', 'rag', false) AS a FROM {LINES}", f"SELECT current_user AS a FROM {LINES}",
                f"SELECT version() AS a FROM {LINES}", f"SELECT pg_read_file('/etc/passwd') AS a FROM {LINES}",
                f"SELECT amount FROM {LINES} WHERE region = (SELECT password_hash FROM users)",
                f"SELECT region FROM {LINES} UNION SELECT username FROM users",
                "WITH d AS (DELETE FROM users RETURNING *) SELECT * FROM d",
                f"WITH RECURSIVE t AS (SELECT 1 AS n FROM {LINES} UNION ALL SELECT n FROM t) SELECT n FROM t",
                f"WITH sales_targets AS (SELECT region FROM {LINES}) SELECT region FROM sales_targets",
                f"SELECT 'users'::regclass AS a FROM {LINES}", f"SELECT amount FROM {LINES} LIMIT (SELECT 5)",
                f"SELECT g AS a FROM {LINES}, generate_series(1, 1000000) g",
                f"SELECT amount FROM {LINES} WHERE region = :missing",
                f"SELECT amount AS \"a%(x)s\" FROM {LINES}"):
            with self.assertRaises(UnsafeQuery, msg=sql):
                run(sql)
        for params in ([], {"a b": 1}, {"unused": 1}, {"r": ["x"]}, {"r": {"a": 1}}):
            with self.assertRaises(UnsafeQuery, msg=str(params)):
                check(f"SELECT amount FROM {LINES} WHERE region = :r", params, VIEWS, 50)

    def test_text_can_be_joined_for_labels_only(self):
        run(f"SELECT CONCAT('Q', EXTRACT(QUARTER FROM order_date)) AS q, SUM(amount) AS r FROM {LINES} GROUP BY q")
        run(f"SELECT 'Q' || EXTRACT(QUARTER FROM order_date)::int AS q, SUM(amount) AS r FROM {LINES} GROUP BY q")
        doubled = "".join(f", c{i} AS (SELECT x || x AS x FROM c{i - 1})" for i in range(1, 30))
        for sql in (f"WITH c0 AS (SELECT region AS x FROM {LINES}){doubled} SELECT x FROM c29",
                    f"SELECT CONCAT(sales_lines) AS x FROM {LINES}", f"SELECT sales_lines || '' AS x FROM {LINES}",
                    f"SELECT CONCAT(pg_read_file('/etc/passwd')) AS x FROM {LINES}"):
            with self.assertRaises(UnsafeQuery, msg=sql):
                run(sql)

    def test_text_matches_whatever_its_case(self):
        for sql in (f"SELECT quantity FROM {LINES} WHERE product = :p", f"SELECT quantity FROM {LINES} WHERE :p = product",
                    f"SELECT quantity FROM {LINES} WHERE product IN (:p)",
                    f"SELECT SUM(CASE WHEN product <> :p THEN quantity END) AS n FROM {LINES}"):
            ready, _, _ = run(sql, {"p": "CHUỘT"})
            self.assertEqual(ready.count("LOWER("), 2, ready)
        ready, _, conditions = run(f"SELECT quantity FROM {LINES} WHERE order_id = :i AND product = :p", {"i": 5, "p": "x"})
        self.assertEqual((ready.count("LOWER("), conditions.count("Tên sản phẩm = x")), (2, 1))

    def test_values_are_bound_and_rows_limited(self):
        sql, params, conditions = run(f"SELECT product FROM {LINES} WHERE product LIKE '50%' AND region = :r LIMIT 900",
                                      {"r": "x' OR '1'='1"})
        self.assertNotIn("50", sql.replace("LIMIT 51", ""))
        self.assertIn("LIMIT 51", sql)
        self.assertEqual(sorted(params.values()), ["50%", "x' OR '1'='1"])
        self.assertIn("Khu vực = x' OR '1'='1", conditions)


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.llm, self.verifier = Mock(), Mock(unsupported=AsyncMock(return_value=[]))
        self.service = StructuredQuery(self.llm, self.verifier, "postgresql://unused")
        self.service.execute = Mock(return_value=[{"revenue": Decimal("1234567.50")}])
        self.reviews = []
        self.plan = {"status": "ready", "language": "vi", "params": {"r": "Bắc"},
                     "sql": f"SELECT SUM(amount) AS revenue FROM {LINES} WHERE region = :r"}

    async def ask(self, *outputs, role="Admin", dataset="sales_demo"):
        outputs, reviews = list(outputs), iter(self.reviews)

        async def complete(alias, messages, **options):
            if alias == "sql_reviewer":
                return next(reviews, '{"problem":"","matches":true}')
            item = outputs.pop(0)
            if isinstance(item, Exception):
                raise item
            return json.dumps(item)

        self.llm.complete = AsyncMock(side_effect=complete)
        return await self.service.query("Doanh thu miền Bắc?", dataset, role, "trace")

    async def test_answer_has_a_checkable_source(self):
        result = await self.ask(self.plan, {"status": "answered", "answer": "Doanh thu là 1.234.567,5 VND."})
        self.assertEqual(result.status, "answered")
        self.assertEqual(result.sources[0].conditions, ["Khu vực = Bắc"])
        self.assertEqual(result.sources[0].result_excerpt, "revenue: 1234567.5")
        self.assertNotIn("SELECT", result.model_dump_json())

    async def test_line_breaks_escaped_twice_become_line_breaks(self):
        result = await self.ask(self.plan, {"status": "answered", "answer": r"Doanh thu:\n\n- 1.234.567,5 VND"})
        self.assertEqual(result.answer, "Doanh thu:\n\n- 1.234.567,5 VND")

    async def test_access_is_per_dataset(self):
        for role, dataset in (("User", "sales_demo"), ("Admin", "nothing")):
            with self.assertRaises(ApiError) as caught:
                await self.ask(role=role, dataset=dataset)
            self.assertEqual((caught.exception.code, self.llm.complete.await_count), ("RESOURCE_NOT_FOUND", 0))
        with patch("app.structured_query.load_config", return_value={"datasets": {
                "a": {}, "b": {"roles": ["Admin", "User"]}}}):
            self.assertEqual((list(readable("User")), list(readable("Admin"))), (["b"], ["a", "b"]))

    async def test_refused_sql_is_never_run(self):
        bad = {**self.plan, "sql": "SELECT * FROM users", "params": {}}
        result = await self.ask(bad, bad)
        self.assertEqual((result.status, self.service.execute.call_count), ("insufficient_evidence", 0))
        result = await self.ask(bad, self.plan, {"status": "answered", "answer": "1.234.567,5 VND"})
        self.assertEqual(result.status, "answered")
        self.assertIn("previous_error", self.llm.complete.await_args_list[1].args[1][1]["content"])

    async def test_query_for_another_question_is_never_run(self):
        for reviews in (['{"problem":"wrong year","matches":false}'] * 2, ["broken"] * 2, ['{"matches":"true"}'] * 2):
            self.reviews = reviews
            result = await self.ask(self.plan, self.plan)
            self.assertEqual((result.status, self.service.execute.call_count), ("insufficient_evidence", 0))
        self.reviews = ['{"problem":"wrong year","matches":false}']
        result = await self.ask(self.plan, self.plan, {"status": "answered", "answer": "1.234.567,5 VND"})
        self.assertEqual(result.status, "answered")
        self.assertIn("wrong year", self.llm.complete.await_args_list[2].args[1][1]["content"])

    async def test_clarification_unsupported_and_empty(self):
        result = await self.ask({"status": "needs_clarification", "language": "vi",
                                 "clarification": "Bạn cần customer_type hay analytics.sales_lines?"})
        self.assertEqual((result.status, result.answer), (
            "needs_clarification", "Bạn cần Loại khách hay Mỗi dòng là một đơn hàng gồm một sản phẩm?"))
        result = await self.ask({"status": "unsupported", "language": "en"})
        self.assertTrue(result.answer.startswith("Xin lỗi"))  # The question decides, not the model.
        for rows in ([], [{"revenue": None}]):
            self.service.execute.return_value = rows
            self.assertEqual((await self.ask(self.plan)).status, "insufficient_evidence")

    async def test_wrong_figures_are_withheld(self):
        wrong, right = ({"status": "answered", "answer": f"Doanh thu là {n} VND"} for n in ("9.999.999", "1234567,5"))
        self.assertEqual((await self.ask(self.plan, wrong, right)).answer, right["answer"])
        self.assertEqual((await self.ask(self.plan, wrong, wrong)).status, "insufficient_evidence")
        self.verifier.unsupported.return_value = ["claim"]
        self.assertEqual((await self.ask(self.plan, right, right)).status, "insufficient_evidence")

    async def test_only_connection_errors_are_retried(self):
        with patch("app.structured_query.asyncio.sleep", new_callable=AsyncMock):
            self.service.execute.side_effect = [psycopg.OperationalError()] * 5 + [[{"revenue": 5}]]
            self.assertEqual((await self.ask(self.plan, {"status": "answered", "answer": "5 VND"})).status, "answered")
            for error, count in ((psycopg.OperationalError, 6), (psycopg.errors.QueryCanceled, 1)):
                self.service.execute = Mock(side_effect=error())
                with self.assertRaises(error):
                    await self.ask(self.plan)
                self.assertEqual(self.service.execute.call_count, count)
        self.service.execute = Mock(side_effect=psycopg.errors.UndefinedTable())
        with self.assertRaises(ApiError) as caught:
            await self.ask(self.plan)
        self.assertEqual(caught.exception.code, "SERVICE_NOT_READY")

    async def test_model_outage_is_reported(self):
        with self.assertRaises(ModelUnavailable):
            await self.ask(ModelUnavailable("", "RATE_LIMITED"))

    def test_number_check(self):
        rows = [{"d": date(2025, 3, 1), "r": Decimal("1234567.80"), "p": Decimal("12.345")}]
        context = "d: 2025-03-01; r: 1234567.8; p: 12.345"
        self.assertEqual(unknown_numbers("Tháng 3/2025: 1.234.567,80 và 1,234,567.8, 12,345%", context, rows), [])
        self.assertEqual(unknown_numbers("Đạt 1.234.568 và 2024", context, rows), ["1.234.568", "2024"])


if __name__ == "__main__":
    unittest.main()
