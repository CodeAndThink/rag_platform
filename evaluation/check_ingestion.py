"""Check the existing public sample ingestion and duplicate handling."""
import json
import os

from app.config import ROOT
from app.storage import Repository


def main():
    repo = Repository(os.environ.get("SEARCHBENCH_DATABASE_URL", "postgresql://rag:rag@localhost:5433/rag"))
    with repo.connect() as conn:
        documents = conn.execute(
            "SELECT id, name, sha256, embedding_model FROM documents WHERE visibility = 'public' ORDER BY name"
        ).fetchall()
        details = []
        for doc in documents:
            stats = conn.execute(
                """SELECT count(*) AS chunks, count(DISTINCT page) AS pages,
                          min(page) AS first_page, max(page) AS last_page,
                          min(vector_dims(embedding)) AS min_dimensions,
                          max(vector_dims(embedding)) AS max_dimensions
                   FROM chunks WHERE document_id = %s""", (doc["id"],)
            ).fetchone()
            details.append((doc, stats))
    results = []
    for doc, stats in details:
        duplicate_id = repo.save(
            {"id": "unused", "name": doc["name"], "sha256": doc["sha256"],
             "model": doc["embedding_model"]}, [], [])
        results.append({"document": doc["name"], **stats, "duplicate_reuses_id": duplicate_id == doc["id"]})
    (ROOT / "evaluation/ingestion_results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
