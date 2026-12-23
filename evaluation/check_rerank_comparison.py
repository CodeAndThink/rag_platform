"""Compare which passages are found with and without reranking. Local models only, about four minutes on an Apple M1.

Both PDFs are searched together with the configured settings, as the API does. Two question sets:
- tuned: the 36 questions of phase 7, which were also used to choose settings. Judged by page.
- held_out: 48 questions never used for tuning. Judged by the passage that states the answer.
"""
import asyncio
import json
import re
import statistics
import time

from app.config import ROOT
from app.pipeline import Pipeline
from evaluation.phase7_questions import pages_for, questions
from evaluation.rerank_questions import held_out, normal

SOURCES = {"RAG_module.pdf": "en", "RAG_module_vi.pdf": "vi"}
MODES = ("off", "on", "on_no_slots")


def is_right(item: dict, row: dict) -> bool:
    source = SOURCES[row["name"]]
    if "patterns" in item:
        return bool(re.search(item["patterns"][source], normal(row["content"])))
    return row["page"] in pages_for(item["key"], source)


def check_answers_exist(pipeline: Pipeline, items: list[dict]) -> None:
    with pipeline.repo.connect() as conn:
        rows = conn.execute("""SELECT c.content, c.page, d.name FROM chunks c JOIN documents d ON d.id=c.document_id
                               WHERE d.name=ANY(%s)""", (list(SOURCES),)).fetchall()
    for item in items:
        for name in SOURCES:
            if not any(row["name"] == name and is_right(item, row) for row in rows):
                raise SystemExit(f"{item['id']}: no passage of {name} contains the answer")


async def measure(pipeline: Pipeline, item: dict, vector: list[float], seconds: list[float]) -> dict:
    config, size = pipeline.config, pipeline.config["rerank_top_k"]

    def retrieve(**changes):
        return pipeline.repo.retrieve(item["question"], vector, {**config, **changes})[:size]

    candidates = {"off": retrieve(rerank_enabled=False), "on": retrieve(rerank_enabled=True),
                  "on_no_slots": retrieve(rerank_enabled=True, rerank_lexical_slots=0)}
    started = time.perf_counter()
    ranked = {"off": candidates["off"], "on": pipeline.local.rerank(item["question"], candidates["on"])}
    seconds.append(time.perf_counter() - started)
    same = {row["id"] for row in candidates["on"]} == {row["id"] for row in candidates["on_no_slots"]}
    ranked["on_no_slots"] = ranked["on"] if same else pipeline.local.rerank(item["question"], candidates["on_no_slots"])
    sample = {key: item[key] for key in ("id", "language", "question")}
    for mode, rows in ranked.items():
        hits = [is_right(item, row) for row in rows]
        context = await pipeline.select_context(rows)
        size_of = lambda chosen: sum(len(row["content"]) for row in chosen)
        sample[mode] = {
            "rank": hits.index(True) + 1 if any(hits) else None,
            "first": hits[0], "top3": any(hits[:3]), "top5": any(hits[:5]),
            "mrr": 1 / (hits.index(True) + 1) if any(hits) else 0,
            "in_context": any(is_right(item, row) for row in context),
            "right_share": size_of([row for row in context if is_right(item, row)]) / size_of(context),
            "top": [{"document": row["name"], "page": row["page"], "right": hit, "text": normal(row["content"])[:160]}
                    for row, hit in zip(rows[:5], hits)]}
    return sample


def summary(samples: list[dict]) -> dict:
    return {mode: {key: round(statistics.mean(sample[mode][key] for sample in samples), 3)
                   for key in ("first", "top3", "top5", "mrr", "in_context", "right_share")} for mode in MODES}


def changes(samples: list[dict], key: str) -> dict:
    return {"better": [s["id"] for s in samples if s["on"][key] and not s["off"][key]],
            "worse": [s["id"] for s in samples if s["off"][key] and not s["on"][key]]}


async def main():
    pipeline, seconds, report = Pipeline(), [], {}
    pipeline.local.rerank("warm up", [{"content": "warm up"}])
    sets = {"tuned": questions(), "held_out": held_out()}
    for items in sets.values():
        check_answers_exist(pipeline, items)
    for name, items in sets.items():
        vectors = pipeline.local.embed([item["question"] for item in items])
        samples = [await measure(pipeline, item, vector, seconds) for item, vector in zip(items, vectors, strict=True)]
        report[name] = {"questions": len(samples), "all": summary(samples),
                        **{language: summary(chosen) for language in ("vi", "en", "mixed")
                           if (chosen := [s for s in samples if s["language"] == language])},
                        "changes": {key: changes(samples, key) for key in ("first", "top5", "in_context")},
                        "samples": samples}
    report["rerank_seconds"] = {"median": round(statistics.median(seconds), 2), "max": round(max(seconds), 2)}
    report["config"] = {key: value for key, value in pipeline.config.items() if key.startswith(
        ("rerank", "rrf", "context", "dense", "bm25", "lexical", "chunk", "embedding_model"))}
    (ROOT / "evaluation/rerank_comparison_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for name in sets:
        print(name, json.dumps({key: value for key, value in report[name].items() if key != "samples"},
                               ensure_ascii=False, indent=1))
    print(report["rerank_seconds"])


if __name__ == "__main__":
    asyncio.run(main())
