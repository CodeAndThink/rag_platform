"""Copy the public evaluation corpus into the separate ParadeDB instance."""
import os

import psycopg

from app.config import Settings
from app.storage import Repository


def main():
    target = os.environ.get("SEARCHBENCH_DATABASE_URL", "postgresql://rag:rag@localhost:5433/rag")
    with Repository(Settings().database_url).connect() as source:
        documents = source.execute(
            "SELECT id, name, sha256, embedding_model FROM documents WHERE visibility = 'public'"
        ).fetchall()
        chunks = source.execute(
            """SELECT c.id, c.document_id, c.page, c.content, c.embedding::text AS embedding
               FROM chunks c JOIN documents d ON d.id = c.document_id
               WHERE d.visibility = 'public'"""
        ).fetchall()
    with psycopg.connect(target) as destination:
        with destination.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO documents (id, name, sha256, embedding_model)
                   VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                [(d["id"], d["name"], d["sha256"], d["embedding_model"]) for d in documents],
            )
            cursor.executemany(
                """INSERT INTO chunks (id, document_id, page, content, embedding)
                   VALUES (%s, %s, %s, %s, %s::vector) ON CONFLICT DO NOTHING""",
                [(c["id"], c["document_id"], c["page"], c["content"], c["embedding"]) for c in chunks],
            )
    print(f"Copied {len(documents)} documents and {len(chunks)} chunks")


if __name__ == "__main__":
    main()
