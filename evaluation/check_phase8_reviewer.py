"""Measure the query reviewer on correct queries and on the same queries with one mistake. Calls Groq.

Arguments: a model ID other than the configured one, and --wrong-only to save the daily quota of 100 requests.
"""
import asyncio
import json
import sys

from app.config import ROOT, load_config
from app.groq import ModelUnavailable
from app.pipeline import Pipeline
from app.sql_guard import UnsafeQuery
from app.structured_query import StructuredQuery
from evaluation.phase8_questions import DONE, LINES, QUESTIONS, TARGETS, Y25

# The reference queries in phase8_questions leave out labels and bounds that do not change the figures.
Y24 = "order_date>='2024-01-01' AND order_date<'2025-01-01'"
COMPLETE = {
    "quarters_vi": f"""SELECT date_trunc('quarter',order_date) AS quarter,sum(amount) AS revenue FROM {LINES}
        WHERE {DONE} AND {Y25} GROUP BY 1 ORDER BY 1""",
    "top3_vi": f"SELECT product,sum(amount) AS revenue FROM {LINES} WHERE {DONE} AND {Y24} GROUP BY product ORDER BY 2 DESC LIMIT 3",
    "growth_en": f"""WITH r AS (SELECT sum(amount) FILTER (WHERE {Y24}) AS y24,sum(amount) FILTER (WHERE {Y25}) AS y25
        FROM {LINES} WHERE {DONE}) SELECT round(100.0*(y25-y24)/y24,2) AS change_percent FROM r""",
    "target_vi": f"""WITH a AS (SELECT region,sum(amount) AS r FROM {LINES} WHERE {DONE} AND {Y25} GROUP BY region),
        t AS (SELECT region,sum(target_amount) AS g FROM {TARGETS} WHERE month>='2025-01-01' AND month<'2026-01-01'
        GROUP BY region) SELECT a.region,round(100.0*a.r/t.g,2) AS percent FROM a JOIN t ON t.region=a.region""",
    "best_month_vi": f"""SELECT date_trunc('month',order_date) AS month,sum(amount) AS revenue FROM {LINES}
        WHERE {DONE} AND {Y25} GROUP BY 1 ORDER BY 2 DESC LIMIT 1""",
    "average_en": f"SELECT round(avg(amount),2) AS average_value FROM {LINES} WHERE {DONE} AND {Y24}",
}
# question id -> replacements that make the reference query wrong
MISTAKES = [
    ("quarters_vi", "wider period", ("order_date>='2025-01-01'", "order_date>='2024-01-01'")),
    ("target_vi", "wider period", ("order_date>='2025-01-01'", "order_date>='2024-01-01'")),
    ("quarters_vi", "wrong grouping", ("'quarter'", "'month'")),
    ("north_en", "wrong region", ("'Bắc'", "'Nam'")),
    ("north_en", "cancelled counted", ("status='completed' AND ", "")),
    ("top3_vi", "wrong measure", ("sum(amount)", "sum(quantity)")),
    ("business_en", "wrong customer type", ("'Doanh nghiệp'", "'Cá nhân'")),
    ("quantity_vi", "wrong quarter", ("'2024-10-01'", "'2024-07-01'")),
    ("accessories_vi", "wrong year", ("2024", "2025")),
]
INVENTED = [
    ("Lợi nhuận gộp năm 2025 là bao nhiêu?", "SELECT sum(amount) AS gross_profit FROM analytics.sales_lines "
     "WHERE status='completed' AND order_date>='2025-01-01' AND order_date<'2026-01-01'"),
    ("What were the shipping costs in 2025?", "SELECT sum(unit_price) AS shipping_cost FROM analytics.sales_lines "
     "WHERE order_date>='2025-01-01' AND order_date<'2026-01-01'"),
]


async def main():
    pipeline = Pipeline()
    for model in (item for item in sys.argv[1:] if not item.startswith("--")):
        pipeline.models_config["models"]["sql_reviewer"]["id"] = model
    service = StructuredQuery(pipeline.llm, pipeline.verifier)
    dataset = load_config("datasets.yaml")["datasets"]["sales_demo"]
    known = {name: (question, COMPLETE.get(name, sql)) for name, question, sql in QUESTIONS if sql}
    cases = [(name, question, sql, True) for name, (question, sql) in known.items()]
    for name, label, (old, new) in MISTAKES:
        question, sql = known[name]
        assert old in sql, name
        cases.append((f"{name}: {label}", question, sql.replace(old, new), False))
    cases += [(f"invented metric {index}", *item, False) for index, item in enumerate(INVENTED, 1)]
    if "--wrong-only" in sys.argv:
        cases = [item for item in cases if not item[3]]
    results = []
    for name, question, sql, valid in cases:
        request = {"question": question, "notes": dataset["notes"], "schema": {
            f"analytics.{view}": item for view, item in dataset["views"].items()}}
        try:
            await service.review(request, {"sql": sql, "params": {}})
            accepted, reason = True, ""
        except UnsafeQuery as exc:
            accepted, reason = False, str(exc)
        except ModelUnavailable as exc:
            accepted, reason = None, exc.code
        results.append({"case": name, "valid": valid, "accepted": accepted, "reason": reason})
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
        await asyncio.sleep(11)  # 8,000 token/minute quota
    report = {"model": pipeline.models_config["models"]["sql_reviewer"]["id"]} | {label: f"{sum(item['accepted'] is value for item in results if item['valid'] is value)}"
                          f"/{sum(item['valid'] is value for item in results)}"
              for label, value in (("valid_accepted", True), ("wrong_refused", False))}
    name = report["model"].rsplit("-", 1)[-1]
    (ROOT / f"evaluation/phase8_reviewer_{name}.json").write_text(
        json.dumps({**report, "cases": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report)


if __name__ == "__main__":
    asyncio.run(main())
