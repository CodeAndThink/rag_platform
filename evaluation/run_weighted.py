"""Compare weighted RRF and reranking on the public ParadeDB corpus."""
import json
import os
import time

from app.config import ROOT, load_config
from app.retrieval import LocalModels, reciprocal_rank_fusion
from app.storage import Repository
from evaluation.run_retrieval import metrics


def main():
    config = load_config("retrieval.yaml")
    repo = Repository(os.environ.get("SEARCHBENCH_DATABASE_URL", "postgresql://rag:rag@localhost:5433/rag"))
    models = LocalModels(config)
    questions = json.loads((ROOT / "evaluation/phase1_questions.json").read_text())
    with repo.connect() as conn:
        rows = conn.execute(
            """SELECT c.id, c.document_id, c.page, c.content, d.name
               FROM chunks c JOIN documents d ON d.id = c.document_id
               WHERE d.visibility = 'public' AND d.embedding_model = %s""",
            (config["embedding_model"],),
        ).fetchall()
    by_id = {row["id"]: row for row in rows}
    samples = []
    for sample in questions:
        if not sample["answerable"]:
            continue
        question = sample["question"]
        vector = models.embed([question])[0]
        with repo.connect() as conn:
            dense = conn.execute(
                """SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id
                   WHERE d.visibility = 'public' AND d.embedding_model = %s
                   ORDER BY c.embedding <=> %s::vector LIMIT %s""",
                (config["embedding_model"], json.dumps(vector), config["dense_top_k"]),
            ).fetchall()
            lexical = conn.execute(
                """SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id
                   WHERE c.content ||| %s::text AND d.visibility = 'public' AND d.embedding_model = %s
                   ORDER BY pdb.score(c.id) DESC, c.id LIMIT %s""",
                (question, config["embedding_model"], config["bm25_top_k"]),
            ).fetchall()
        dense_ids = [row["id"] for row in dense]
        lexical_ids = [row["id"] for row in lexical]
        rankings = {"dense": dense_ids}
        for weight in (1, 2, 4, 8):
            rankings[f"rrf_{weight}_to_1"] = reciprocal_rank_fusion(
                [dense_ids, lexical_ids], config["rrf_constant"], [weight, 1])
        candidates = {name: ids[:config["rerank_top_k"]] for name, ids in rankings.items()}
        union = list(dict.fromkeys(item for ids in candidates.values() for item in ids))
        start = time.perf_counter()
        ordered = models.rerank(question, [by_id[key] for key in union])
        elapsed = time.perf_counter() - start
        order = {row["id"]: rank for rank, row in enumerate(ordered)}
        for name, ids in candidates.items():
            rankings[name + "_reranked"] = sorted(ids, key=order.__getitem__)
        expected = {(s["document"], s["page"]) for s in sample["expected_sources"]}
        samples.append({
            "id": sample["id"], "language": sample["language"],
            "metrics": {name: {str(k): metrics([by_id[key] for key in ids], expected, k)
                               for k in (5, 10)} for name, ids in rankings.items()},
            "rerank_union_seconds": elapsed,
        })
        print("Completed", sample["id"], flush=True)
    summary = {
        name: {f"{metric}@{k}": sum(s["metrics"][name][str(k)][metric] for s in samples) / len(samples)
               for k in (5, 10) for metric in ("recall", "ndcg")}
        for name in samples[0]["metrics"]
    }
    output = {"sample_count": len(samples), "summary": summary, "samples": samples}
    (ROOT / "evaluation/weighted_results.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
