"""Measure retrieval and reranking for each question and source language. Uses local models only.

Takes three to four minutes on an Apple M1: every question is reranked against both PDFs.
"""
import json
import statistics
import time

from app.config import ROOT, Settings, load_config
from app.retrieval import LocalModels
from app.storage import Repository
from evaluation.phase7_questions import FACTS, pages_for, questions
from evaluation.run_retrieval import metrics

SOURCES = {"en": "RAG_module.pdf", "vi": "RAG_module_vi.pdf"}
METHODS = {"dense": [1, 0], "bm25": [0, 1], "hybrid": None}


def summary(samples: list[dict]) -> dict:
    return {method: {key: round(statistics.mean(sample[method][key] for sample in samples), 3)
                     for key in ("hit@1", "hit@5", "ndcg@5")} for method in samples[0]}


def score(rows: list[dict], name: str, pages: list[int]) -> dict:
    """Any listed page is enough, so the best-ranked one counts."""
    values = [(metrics(rows, {(name, page)}, 1)["recall"], metrics(rows, {(name, page)}, 5)["recall"],
               metrics(rows, {(name, page)}, 5)["ndcg"]) for page in pages]
    return dict(zip(("hit@1", "hit@5", "ndcg@5"), (max(column) for column in zip(*values))))


def main():
    config = load_config("retrieval.yaml")
    repo, models = Repository(Settings().database_url), LocalModels(config)
    with repo.connect() as conn:
        documents = {row["name"]: row["id"] for row in conn.execute("SELECT id,name FROM documents").fetchall()}
        for key, _, words, *_ in FACTS:
            for source, name in SOURCES.items():
                pages = pages_for(key, source)
                text = " ".join(row["content"] for row in conn.execute(
                    "SELECT content FROM chunks WHERE document_id=%s AND page=ANY(%s)",
                    (documents[name], pages)).fetchall()).lower().replace("\xad", "-")
                missing = [word for word in words if word.lower() not in text]
                if missing:
                    raise SystemExit(f"{key}: {name} pages {pages} do not contain {missing}")
    asked = questions()
    vectors = models.embed([item["question"] for item in asked])
    pairs, seconds = {}, []
    for item, vector in zip(asked, vectors, strict=True):
        for source, name in SOURCES.items():
            filters = {"document_ids": [documents[name]]}
            found = {method: repo.retrieve(item["question"], vector,
                                           {**config, "rrf_weights": weights or config["rrf_weights"]}, filters)
                     for method, weights in METHODS.items()}
            started = time.perf_counter()
            top = found["hybrid"][:10]
            found["hybrid_rerank10"] = models.rerank(item["question"], top)
            seconds.append(time.perf_counter() - started)
            keep = {row["id"] for row in top[:5]}
            found["hybrid_rerank5"] = [row for row in found["hybrid_rerank10"] if row["id"] in keep]
            pairs.setdefault(f"{item['language']}->{source}", []).append(
                {method: score(rows, name, pages_for(item["key"], source)) for method, rows in found.items()})
        print("Measured", item["id"], flush=True)
    report = {"questions": len(asked), "pairs": {pair: summary(samples) for pair, samples in sorted(pairs.items())},
              "overall": summary([sample for samples in pairs.values() for sample in samples]),
              "rerank10_seconds": {"median": round(statistics.median(seconds), 2), "max": round(max(seconds), 2)},
              "config": {key: config[key] for key in ("embedding_model", "embedding_revision", "reranker_model",
                                                      "reranker_revision", "rrf_weights", "chunk_strategy")}}
    (ROOT / "evaluation/phase7_retrieval_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
