"""How many places among the reranked passages should go to the best keyword matches? No Groq.

For every document question: is the right page first after reranking, and is it in the context. Pages are compared as
in phase 7. The configured number of reranked passages stays the same, so the time per question does too.
"""
import asyncio
import json

from app.config import ROOT
from app.pipeline import Pipeline
from evaluation.check_phase7_answers import SOURCES
from evaluation.phase7_questions import pages_for, questions

SLOTS = (0, 1, 2, 3)


async def main():
    pipeline, results = Pipeline(), []
    languages = {name: code for code, name in SOURCES.items()}
    size = pipeline.config["rerank_top_k"]
    for item in questions():
        vector = pipeline.local.embed([item["question"]])[0]
        chosen = {slots: pipeline.repo.retrieve(item["question"], vector, {**pipeline.config, "rerank_lexical_slots": slots},
                                                None)[:size] for slots in SLOTS}
        # Scores do not depend on the other passages, so each passage is scored once.
        order = pipeline.local.rerank(item["question"], list({row["id"]: row for rows in chosen.values()
                                                              for row in rows}.values()))
        entry = {"id": item["id"]}
        for slots, rows in chosen.items():
            allowed = {row["id"] for row in rows}
            ranked = [row for row in order if row["id"] in allowed]
            hits = [row["page"] in pages_for(item["key"], languages[row["name"]]) for row in ranked]
            entry[f"first_{slots}"] = hits[0]
            entry[f"top5_{slots}"] = any(hits[:5])
            entry[f"context_{slots}"] = any(row["page"] in pages_for(item["key"], languages[row["name"]])
                                            for row in await pipeline.select_context(ranked))
        results.append(entry)
    report = {"questions": len(results),
              **{field: sum(row[field] for row in results) for field in results[0] if field != "id"},
              "missed": {slots: [row["id"] for row in results if not row[f"context_{slots}"]] for slots in SLOTS}}
    (ROOT / "evaluation/phase9_candidate_results.json").write_text(
        json.dumps({**report, "samples": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
