"""Compare model-written queries with reference results. Calls Groq; paced for an 8,000 token/minute quota.

Arguments: question IDs to run, all by default. --plan-only skips writing and judging the answer, which leaves
two requests per question. The account allows 100 requests a day for each model.
"""
import asyncio
from decimal import Decimal
import json
import os
import re
import sys
import time

import psycopg

from app.config import ROOT, load_config
from app.groq import ModelUnavailable
from app.pipeline import Pipeline
from app.structured_query import StructuredQuery
from evaluation.phase8_questions import QUESTIONS

PAUSE_SECONDS = float(os.environ.get("PAUSE_SECONDS", 22))
VIETNAMESE = re.compile(r"\b(doanh|của|là|trong|năm|đơn|xin lỗi|khu vực)\b", re.IGNORECASE)


def same(found: list[dict], expected: list[tuple]) -> bool:
    """Every reference row must match its own result row. Extra columns, such as a label, are fine."""
    def clean(value):
        return round(Decimal(str(value)), 1) if isinstance(value, (int, float, Decimal)) else str(value)

    left = [{clean(value) for value in row.values() if value is not None} for row in found]
    for row in expected:
        match = next((item for item in left if {clean(value) for value in row} <= item), None)
        if match is None:
            return False
        left.remove(match)
    return not left


async def main():
    pipeline = Pipeline()
    service = StructuredQuery(pipeline.llm, pipeline.verifier)
    complete, execute = service.llm.complete, service.execute
    results = []
    plan_only, wanted = "--plan-only" in sys.argv, {item for item in sys.argv[1:] if not item.startswith("--")}
    chosen = [item for item in QUESTIONS if not wanted or item[0] in wanted]
    for index, (name, question, reference) in enumerate(chosen):
        if index:
            await asyncio.sleep(PAUSE_SECONDS)
        calls, outputs, fetched = [], [], []

        async def recorded(alias, messages, **options):
            if plan_only and alias == "sql_answer":
                return '{"status":"answered","answer":"-"}'
            if plan_only and alias == "evidence_judge":
                return '{"claims":[{"claim":"-","verdict":"supported","source_ids":["S1"]}]}'
            calls.append(alias)
            outputs.append(await complete(alias, messages, **options))
            return outputs[-1]

        def run(*args):
            fetched[:] = execute(*args)
            return list(fetched)

        service.llm.complete, service.execute = recorded, run
        started = time.perf_counter()
        entry = {"id": name, "question": question}
        try:
            result = await service.query(question, "sales_demo", "Admin", name)
            entry.update(status=result.status, answer=result.answer,
                         conditions=[item for source in result.sources for item in source.conditions])
            if reference:
                with psycopg.connect(service.url) as conn:
                    entry["result_correct"] = same(fetched, conn.execute(reference).fetchall())
                entry["correct"] = entry["result_correct"] and result.status == "answered"
            else:
                entry["correct"] = result.status in ("insufficient_evidence", "needs_clarification")
            if plan_only:
                planned = json.loads(outputs[0]).get("language")
                entry["language_correct"] = planned == ("vi" if name.endswith("_vi") else "en")
            else:
                entry["language_correct"] = bool(VIETNAMESE.search(result.answer)) == name.endswith("_vi")
            entry["correct"] &= entry["language_correct"]
        except ModelUnavailable as exc:
            entry.update(error=exc.code, correct=False)
        entry.update(calls=calls, seconds=round(time.perf_counter() - started, 2))
        if not entry["correct"]:
            entry["model_outputs"] = outputs
        results.append(entry)
        print(json.dumps(entry, ensure_ascii=False), flush=True)
    report = {"model": load_config("models.yaml")["models"]["sql_planner"]["id"],
              "correct": f"{sum(item['correct'] for item in results)}/{len(results)}", "samples": results}
    report["plan_only"] = plan_only
    name = "phase8_plan_results" if plan_only else "phase8_answer_results"
    if plan_only or len(chosen) == len(QUESTIONS):
        (ROOT / f"evaluation/{name}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report["correct"])


if __name__ == "__main__":
    asyncio.run(main())
