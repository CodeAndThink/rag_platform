"""Check structured queries on a scratch PostgreSQL database: API, roles, read-only limits. No Groq calls."""
import json
import os
import secrets
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.config import ROOT, Settings

LINES = "analytics.sales_lines"


def scenarios(url: str) -> dict:
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from app import auth, structured_query
    from app.config import load_config
    from app.main import app
    from app.sql_guard import check
    checks = {}
    config = load_config("datasets.yaml")
    views, limits = config["datasets"]["sales_demo"]["views"], config["limits"]
    service = app.state.structured

    def refused(sql, error, change=None):
        try:
            service.execute(sql, {}, {**limits, **(change or {})})
        except error:
            return True
        return False

    # Straight to the database, as if the syntax check had missed them.
    checks["reader_cannot_read_users"] = refused("SELECT * FROM public.users", psycopg.errors.InsufficientPrivilege)
    checks["reader_cannot_read_documents"] = refused("SELECT * FROM public.chunks", psycopg.errors.InsufficientPrivilege)
    checks["reader_cannot_read_base_tables"] = refused("SELECT * FROM analytics.demo_orders",
                                                       psycopg.errors.InsufficientPrivilege)
    checks["reader_cannot_write"] = refused("DELETE FROM analytics.demo_orders", psycopg.Error)
    checks["reader_cannot_create"] = refused("CREATE TABLE analytics.x (a int)", psycopg.Error)
    checks["slow_query_stops"] = refused("SELECT pg_sleep(5)", psycopg.errors.QueryCanceled, {"statement_timeout_ms": 200})
    with psycopg.connect(url) as conn:
        checks["migration_repeatable"] = conn.execute(f"SELECT count(*) FROM {LINES}").fetchone()[0] == 2400

    def value(sql, params=None):
        ready, bound, _ = check(sql, params or {}, views, limits["max_rows"])
        return service.execute(ready, bound, limits)

    with psycopg.connect(url) as conn:
        expected = conn.execute("""SELECT sum(o.quantity*p.unit_price) FROM analytics.demo_orders o
            JOIN analytics.demo_products p ON p.id=o.product_id
            WHERE o.status='completed' AND o.order_date BETWEEN '2025-01-01' AND '2025-03-31'""").fetchone()[0]
    rows = value(f"SELECT SUM(amount) AS r FROM {LINES} WHERE status = 'completed' AND order_date >= :a AND order_date < :b",
                 {"a": "2025-01-01", "b": "2025-04-01"})
    checks["bound_dates_match_base_tables"] = rows == [{"r": expected}] and expected > 0
    checks["group_by_quarter_runs"] = len(value(
        f"SELECT DATE_TRUNC('quarter', order_date) AS q, SUM(amount) AS r FROM {LINES} GROUP BY 1 ORDER BY 1")) == 8
    checks["percent_and_like_run"] = value(
        f"SELECT COUNT(*) AS n FROM {LINES} WHERE product LIKE '%Laptop%'")[0]["n"] > 0
    checks["join_and_window_run"] = len(value(
        f"""WITH s AS (SELECT region, SUM(amount) AS r FROM {LINES} WHERE status = :s GROUP BY region),
            t AS (SELECT region, SUM(target_amount) AS g FROM analytics.sales_targets GROUP BY region)
            SELECT s.region, ROUND(100.0 * s.r / NULLIF(t.g, 0), 2) AS pct, RANK() OVER (ORDER BY s.r DESC) AS k
            FROM s JOIN t ON t.region = s.region ORDER BY k""", {"s": "completed"})) == 3
    checks["text_ignores_case"] = value(
        f"SELECT SUM(quantity) AS n FROM {LINES} WHERE product = :p AND region IN (:r)", {"p": "CHUỘT KHÔNG DÂY", "r": "nam"}
    ) == value(f"SELECT SUM(quantity) AS n FROM {LINES} WHERE product LIKE 'Chuột%' AND region = 'Nam'") != [{"n": None}]
    checks["row_limit"] = len(value(f"SELECT order_id FROM {LINES}")) == limits["max_rows"] + 1

    plan = {"status": "ready", "language": "vi", "sql": f"SELECT COUNT(*) AS n FROM {LINES} WHERE status = :s",
            "params": {"s": "completed"}}
    called = []

    async def complete(alias, messages, **options):
        called.append(alias)
        if alias == "sql_planner":
            return json.dumps(plan)
        if alias == "sql_reviewer":
            return '{"problem":"","matches":true}'
        if alias == "evidence_judge":
            return '{"claims":[{"claim":"x","verdict":"supported","source_ids":["S1"]}]}'
        figure = messages[1]["content"].split("n: ")[1].split('"')[0].split("\\n")[0]
        return json.dumps({"status": "answered", "answer": f"Có {figure} đơn hoàn thành."})

    password = secrets.token_urlsafe(24)
    tokens = {}
    with TestClient(app) as client, patch.object(service.llm, "complete", complete):
        for name, role in (("reader", "User"), ("boss.admin", "Admin")):
            auth.users.create(name, password, role)
            tokens[role] = {"Authorization": "Bearer " + client.post(
                "/v1/auth/login", json={"username": name, "password": password}).json()["access_token"]}

        def ask(role, dataset="sales_demo", question="Có bao nhiêu đơn hoàn thành?"):
            return client.post("/v1/structured-query", json={"question": question, "dataset": dataset},
                               headers=tokens.get(role))

        answer = ask("Admin")
        checks["admin_gets_answer"] = answer.status_code == 200 and answer.json()["status"] == "answered"
        checks["source_is_complete"] = {"dataset", "description", "as_of", "queried_at", "conditions",
                                        "result_excerpt"} <= set(answer.json()["sources"][0])
        checks["sql_not_returned"] = "SELECT" not in answer.text and "analytics" not in answer.text
        called.clear()
        denied, missing = ask("User"), ask("User", "nothing")
        checks["user_denied_like_missing"] = (denied.status_code, missing.status_code) == (404, 404) and (
            denied.json()["error"]["message"] == missing.json()["error"]["message"]) and not called
        checks["login_required"] = ask(None).status_code == 401
        checks["long_question_refused"] = ask("Admin", question="số " * 600).json()["error"]["code"] == "QUESTION_TOO_LONG"
        checks["dataset_list_by_role"] = [
            [item["name"] for item in client.get("/v1/datasets", headers=tokens[role]).json()]
            for role in ("User", "Admin")] == [[], ["sales_demo"]]
        opened = json.loads(json.dumps(config))
        opened["datasets"]["sales_demo"]["roles"] = ["Admin", "User"]
        with patch.object(structured_query, "load_config",
                          lambda name: opened if name == "datasets.yaml" else load_config(name)):
            checks["user_allowed_when_opened"] = ask("User").json().get("status") == "answered"
        plan.update(sql="SELECT username FROM public.users", params={})
        checks["other_tables_refused"] = ask("Admin").json()["status"] == "insufficient_evidence"
        with psycopg.connect(url) as conn:
            conn.execute("DROP VIEW analytics.sales_lines")
        plan.update(sql=f"SELECT COUNT(*) AS n FROM {LINES}")
        checks["missing_view_is_not_ready"] = ask("Admin").json()["error"]["code"] == "SERVICE_NOT_READY"
    return checks


def main():
    if os.environ.get("PHASE8_CHILD"):
        checks = scenarios(os.environ["DATABASE_URL"])
        print(json.dumps(checks, indent=1))
        (ROOT / "evaluation/phase8_access_results.json").write_text(json.dumps(checks, indent=2), encoding="utf-8")
        sys.exit(not all(checks.values()))
    server = conninfo_to_dict(Settings().database_url)
    name = "phase8_" + uuid4().hex[:12]
    url = make_conninfo(**{**server, "dbname": name})
    env = {**os.environ, "DATABASE_URL": url, "JWT_SECRET": secrets.token_hex(32), "PHASE8_CHILD": "1"}
    with psycopg.connect(Settings().database_url, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
        try:
            for module in ("app.migrate", "app.load_sample", "app.migrate", "app.load_sample"):
                subprocess.run([sys.executable, "-m", module], cwd=ROOT, env=env, check=True, stdout=subprocess.DEVNULL)
            code = subprocess.run([sys.executable, "-m", "evaluation.check_phase8_access"], cwd=ROOT, env=env).returncode
        finally:
            conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    sys.exit(code)


if __name__ == "__main__":
    main()
