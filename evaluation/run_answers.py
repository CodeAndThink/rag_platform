"""Run the RAG pipeline on the public evaluation questions."""
import asyncio
import argparse
import json
import os
import time

from app.config import ROOT
from app.groq import ModelUnavailable
from app.pipeline import Pipeline


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--pause", type=float, default=40)
    args = parser.parse_args()
    pipeline = Pipeline()
    pipeline.repo.url = os.environ.get(
        "SEARCHBENCH_DATABASE_URL", "postgresql://rag:rag@localhost:5433/rag"
    )
    pipeline.config["lexical_backend"] = "pg_search"
    pipeline.config["rerank_enabled"] = True
    questions = json.loads((ROOT / "evaluation/phase1_questions.json").read_text())
    results = []
    output = ROOT / "evaluation/answer_results.json"
    for sample in questions[:args.limit]:
        start = time.perf_counter()
        try:
            result = await pipeline.query(sample["question"], sample["id"])
            expected = {(s["document"], s["page"]) for s in sample["expected_sources"]}
            cited = {(c.document_name, c.page) for c in result.citations}
            results.append({
                "id": sample["id"], "answerable": sample["answerable"],
                "status": result.status, "answer": result.answer,
                "citations": [c.model_dump() for c in result.citations],
                "expected_source_hit": bool(expected & cited) if expected else None,
                "seconds": time.perf_counter() - start,
            })
        except ModelUnavailable as exc:
            results.append({"id": sample["id"], "error": str(exc),
                            "seconds": time.perf_counter() - start})
        output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print("Completed", sample["id"], results[-1].get("status", "error"), flush=True)
        await asyncio.sleep(args.pause)


if __name__ == "__main__":
    asyncio.run(main())
