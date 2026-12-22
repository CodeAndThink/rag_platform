"""Check whether the right page reaches the model's context, with and without reranking.

Searches both PDFs together, as the API does. Local models only, about two minutes on an Apple M1.
"""
import asyncio
import json
import statistics
import time

from app.config import ROOT
from app.pipeline import Pipeline
from evaluation.phase7_questions import pages_for, questions

SOURCES = {"RAG_module.pdf": "en", "RAG_module_vi.pdf": "vi"}


async def main():
    pipeline = Pipeline()
    asked = questions()
    samples, seconds = [], []
    for item, vector in zip(asked, pipeline.local.embed([item["question"] for item in asked]), strict=True):
        def right(row):
            return row["page"] in pages_for(item["key"], SOURCES[row["name"]])

        rows = pipeline.repo.retrieve(item["question"], vector, pipeline.config)
        started = time.perf_counter()
        ranked = {"hybrid": rows, "rerank10": pipeline.local.rerank(item["question"], rows[:10])}
        seconds.append(time.perf_counter() - started)
        sample = {"id": item["id"], "language": item["language"]}
        for method, found in ranked.items():
            context = await pipeline.select_context(found)
            sample[method] = {"first": right(found[0]), "in_context": any(map(right, context)),
                              "right_share": round(sum(len(row["content"]) for row in context if right(row))
                                                   / sum(len(row["content"]) for row in context), 3)}
        samples.append(sample)
    report = {"questions": len(samples), "rerank10_median_seconds": round(statistics.median(seconds), 2),
              "summary": {language: {method: {key: round(statistics.mean(sample[method][key] for sample in chosen), 3)
                                              for key in ("first", "in_context", "right_share")}
                                     for method in ("hybrid", "rerank10")}
                          for language in ("en", "vi", "mixed", "all")
                          if (chosen := [s for s in samples if language in (s["language"], "all")])},
              "samples": samples}
    (ROOT / "evaluation/phase7_context_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "samples"}, indent=1))
    print("missing:", {method: [s["id"] for s in samples if not s[method]["in_context"]]
                       for method in ("hybrid", "rerank10")})


if __name__ == "__main__":
    asyncio.run(main())
