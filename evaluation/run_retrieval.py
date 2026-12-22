"""Compare retrieval methods against the public phase 1 source labels."""
import json
import math
import argparse
import os
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from app.config import ROOT, Settings, load_config
from app.retrieval import LocalModels, bm25, reciprocal_rank_fusion
from app.storage import Repository


def page_key(row):
    return (row["name"], row["page"])


def metrics(rows, expected, k):
    ranked = list(dict.fromkeys(page_key(row) for row in rows))[:k]
    hits = [int(key in expected) for key in ranked]
    recall = sum(hits) / len(expected)
    dcg = sum(hit / math.log2(i + 2) for i, hit in enumerate(hits))
    ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(expected))))
    return {"recall": recall, "ndcg": dcg / ideal if ideal else 0.0}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--parade", action="store_true", help="Đo thêm pg_search trên database 5433")
    args = parser.parse_args()
    config = load_config("retrieval.yaml")
    repo = Repository(Settings().database_url)
    models = LocalModels(config)
    questions = json.loads((ROOT / "evaluation/phase1_questions.json").read_text())
    with repo.connect() as conn:
        corpus = conn.execute(
            """SELECT c.id, c.document_id, c.page, c.content, d.name
               FROM chunks c JOIN documents d ON d.id = c.document_id
               WHERE d.visibility = 'public' AND d.embedding_model = %s""",
            (config["embedding_model"],),
        ).fetchall()
    by_id = {row["id"]: row for row in corpus}
    results = []
    for sample in questions:
        if not sample["answerable"]:
            continue
        question = sample["question"]
        start = time.perf_counter()
        vector = models.embed([question])[0]
        with repo.connect() as conn:
            dense = conn.execute(
                """SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id
                   WHERE d.visibility = 'public' AND d.embedding_model = %s
                   ORDER BY c.embedding <=> %s::vector LIMIT %s""",
                (config["embedding_model"], json.dumps(vector), config["dense_top_k"]),
            ).fetchall()
        dense_ids = [row["id"] for row in dense]
        dense_seconds = time.perf_counter() - start
        start = time.perf_counter()
        scores = bm25(question, [row["content"] for row in corpus])
        lexical = sorted(zip(scores, corpus), key=lambda pair: (-pair[0], pair[1]["id"]))
        lexical_ids = [row["id"] for score, row in lexical if score > 0][:config["bm25_top_k"]]
        bm25_seconds = time.perf_counter() - start
        hybrid = reciprocal_rank_fusion([dense_ids, lexical_ids], config["rrf_constant"])
        candidates = [by_id[key] for key in hybrid[:config["rerank_top_k"]]]
        start = time.perf_counter()
        reranked = models.rerank(question, candidates) if candidates else []
        rerank_seconds = time.perf_counter() - start
        expected = {(source["document"], source["page"]) for source in sample["expected_sources"]}
        methods = {
            "dense": [by_id[key] for key in dense_ids],
            "bm25": [by_id[key] for key in lexical_ids],
            "hybrid": [by_id[key] for key in hybrid],
            "reranked": reranked,
        }
        if args.parade:
            target = os.environ.get("SEARCHBENCH_DATABASE_URL", "postgresql://rag:rag@localhost:5433/rag")
            start = time.perf_counter()
            with psycopg.connect(target, row_factory=dict_row) as conn:
                parade = conn.execute(
                    """SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id
                       WHERE c.content ||| %s::text AND d.visibility = 'public'
                         AND d.embedding_model = %s
                       ORDER BY pdb.score(c.id) DESC, c.id LIMIT %s""",
                    (question, config["embedding_model"], config["bm25_top_k"]),
                ).fetchall()
            parade_seconds = time.perf_counter() - start
            parade_ids = [row["id"] for row in parade]
            parade_hybrid = reciprocal_rank_fusion([dense_ids, parade_ids], config["rrf_constant"])
            start = time.perf_counter()
            parade_reranked = models.rerank(question, [by_id[key] for key in parade_hybrid[:config["rerank_top_k"]]])
            parade_rerank_seconds = time.perf_counter() - start
            methods.update({"pg_search": [by_id[key] for key in parade_ids],
                            "pg_hybrid": [by_id[key] for key in parade_hybrid],
                            "pg_reranked": parade_reranked})
        results.append({
            "id": sample["id"], "language": sample["language"],
            "metrics": {name: {str(k): metrics(rows, expected, k) for k in (5, 10)}
                        for name, rows in methods.items()},
            "seconds": {"dense_with_embedding": dense_seconds, "bm25": bm25_seconds,
                        "rerank": rerank_seconds},
        })
        if args.parade:
            results[-1]["seconds"].update({"pg_search": parade_seconds, "pg_rerank": parade_rerank_seconds})
        print("Completed", sample["id"], flush=True)
    summary = {}
    for method in results[0]["metrics"]:
        summary[method] = {
            f"{metric}@{k}": sum(row["metrics"][method][str(k)][metric] for row in results) / len(results)
            for k in (5, 10) for metric in ("recall", "ndcg")
        }
    output = {"sample_count": len(results), "unit": "unique document and PDF page",
              "summary": summary, "samples": results}
    destination = ROOT / "evaluation/retrieval_results.json"
    destination.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
