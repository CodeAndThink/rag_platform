"""Evaluate the new parent/child index on temporary copies of the public PDFs."""
import argparse
import asyncio
import json
import time
from uuid import uuid4


from app.config import ROOT, load_config
from app.documents import Documents
from evaluation.auth_client import admin_client
from app.pipeline import Pipeline
from app.retrieval import LocalModels, reciprocal_rank_fusion
from evaluation.run_retrieval import metrics
from evaluation.document_cleanup import remove_test_document


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pg-search", action="store_true")
    parser.add_argument("--ask", action="store_true", help="Gọi Groq cho hai câu đầu")
    parser.add_argument("--strategy", choices=["heading", "page"], default="heading")
    args = parser.parse_args()
    service = Documents()
    client = admin_client()
    config = load_config("retrieval.yaml")
    config["lexical_backend"] = "pg_search" if args.pg_search else "python_bm25"
    ids = []
    run = str(uuid4())
    report = {"backend": config["lexical_backend"], "strategy": args.strategy, "samples": [], "answers": []}
    try:
        for name in ("RAG_module.pdf", "RAG_module_vi.pdf"):
            data = (ROOT / "data/raw/evaluation" / name).read_bytes() + f"\n% evaluation {run}\n".encode()
            row, created = service.register(name, data, metadata={"evaluation_run": run})
            if not created:
                raise ValueError("Tài liệu thử đã tồn tại")
            ids.append(row["id"])
            service.process(row["id"], chunk_strategy=args.strategy)
            if service.get(row["id"])["status"] != "ready":
                raise ValueError(f"Không xử lý được {name}")
        with service.repo.connect() as conn:
            report["index"] = conn.execute("""SELECT count(DISTINCT p.id) AS parents, count(c.id) AS children
                FROM parent_chunks p LEFT JOIN chunks c ON c.parent_id=p.id WHERE p.document_id=ANY(%s)""",
                (ids,)).fetchone()
        models = LocalModels(config)
        questions = json.loads((ROOT / "evaluation/phase1_questions.json").read_text())
        filters = {"document_ids": ids, "metadata": {"evaluation_run": run}}
        for sample in questions:
            if not sample["answerable"]:
                continue
            vector = models.embed([sample["question"]])[0]
            expected = {(s["document"], s["page"]) for s in sample["expected_sources"]}
            scores = {}
            rankings = {}
            for name, weights in (("dense", [1, 0]), ("bm25", [0, 1]), ("hybrid", [1, 1])):
                start = time.perf_counter()
                rows = service.repo.retrieve(sample["question"], vector, {**config, "rrf_weights": weights}, filters)
                rankings[name] = rows
                scores[name] = {str(k): metrics(rows, expected, k) for k in (5, 10)}
                scores[name]["seconds"] = time.perf_counter() - start
            by_id = {row["id"]: row for name in ("dense", "bm25") for row in rankings[name]}
            for weight in (2, 4, 8):
                ids_ranked = reciprocal_rank_fusion([[r["id"] for r in rankings["dense"]],
                                                    [r["id"] for r in rankings["bm25"]]],
                                                   config["rrf_constant"], [weight, 1])
                scores[f"hybrid_{weight}_to_1"] = {str(k): metrics([by_id[i] for i in ids_ranked], expected, k)
                                                  for k in (5, 10)}
            report["samples"].append({"id": sample["id"], "metrics": scores})
        if args.ask:
            pipeline = Pipeline()
            pipeline.config = config
            for sample in questions[:2]:
                answer = await pipeline.query(sample["question"], sample["id"], filters)
                with service.repo.connect() as conn:
                    valid = []
                    for citation in answer.citations:
                        row = conn.execute("SELECT document_id,page,content FROM chunks WHERE id=%s",
                                           (citation.chunk_id,)).fetchone()
                        valid.append(bool(row and row["document_id"] == citation.document_id
                                          and row["page"] == citation.page and citation.excerpt in row["content"]))
                report["answers"].append({"id": sample["id"], "status": answer.status,
                                          "citations_valid": all(valid) and bool(valid),
                                          "citations": [c.model_dump() for c in answer.citations]})
    finally:
        for document_id in ids:
            remove_test_document(client, document_id)
    report["summary"] = {
        method: {f"{metric}@{k}": sum(s["metrics"][method][str(k)][metric] for s in report["samples"])
                 / len(report["samples"]) for k in (5, 10) for metric in ("recall", "ndcg")}
        for method in ("dense", "bm25", "hybrid", "hybrid_2_to_1", "hybrid_4_to_1", "hybrid_8_to_1")
    }
    (ROOT / f"evaluation/phase45_{args.strategy}_{config['lexical_backend']}_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"index": report["index"], "summary": report["summary"],
                      "answer_statuses": [a["status"] for a in report["answers"]]}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
