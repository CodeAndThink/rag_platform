import json

import psycopg
from psycopg.rows import dict_row

from app.retrieval import bm25, keep_lexical, reciprocal_rank_fusion


def visible(include_private: bool) -> list[str]:
    return ["public", "private"] if include_private else ["public"]


def total_count(rows: list[dict], offset: int, first_page) -> int:
    """Total from rows that carry it. Past the last page there are no rows, so ask for the first one."""
    if not rows and offset:
        rows = first_page()
    return rows[0]["total"] if rows else 0


class Repository:
    def __init__(self, url: str):
        self.url = url

    def connect(self):
        return psycopg.connect(self.url, row_factory=dict_row)

    def page_chunks(self, row: dict, model: str, include_private: bool = False) -> list[dict]:
        if row["page"] is None and not row.get("parent_id"):
            return []
        with self.connect() as conn:
            if row.get("parent_id"):
                return conn.execute(
                    """SELECT c.id,c.document_id,c.page,c.content,c.parent_id,d.name
                       FROM chunks c JOIN documents d ON d.id=c.document_id
                       WHERE c.parent_id=%s AND d.visibility=ANY(%s) AND d.embedding_model=%s
                       ORDER BY c.position NULLS LAST,c.id""", (row["parent_id"], visible(include_private), model),
                ).fetchall()
            return conn.execute(
                """SELECT c.id, c.document_id, c.page, c.content, d.name
                   FROM chunks c JOIN documents d ON d.id = c.document_id
                   WHERE c.document_id = %s AND c.page = %s AND d.visibility = ANY(%s)
                     AND d.embedding_model = %s ORDER BY c.id""",
                (row["document_id"], row["page"], visible(include_private), model),
            ).fetchall()

    def save(self, document: dict, chunks: list[dict], vectors: list[list[float]]) -> str:
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM documents WHERE sha256 = %s", (document["sha256"],)).fetchone()
            if existing:
                return existing["id"]
            conn.execute(
                "INSERT INTO documents (id, name, sha256, embedding_model) VALUES (%s, %s, %s, %s)",
                (document["id"], document["name"], document["sha256"], document["model"]),
            )
            for chunk, vector in zip(chunks, vectors, strict=True):
                conn.execute(
                    "INSERT INTO chunks (id, document_id, page, content, embedding) VALUES (%s, %s, %s, %s, %s::vector)",
                    (chunk["id"], document["id"], chunk["page"], chunk["content"], json.dumps(vector)),
                )
        return document["id"]

    def retrieve(self, question: str, vector: list[float], config: dict, filters: dict | None = None,
                 include_private: bool = False) -> list[dict]:
        filters = filters or {}
        visibility = visible(include_private)
        ids = filters.get("document_ids")
        metadata = json.dumps(filters.get("metadata") or {}, ensure_ascii=False)
        filter_params = (ids, ids, metadata)
        filter_sql = " AND (%s::text[] IS NULL OR d.id=ANY(%s::text[])) AND d.metadata @> %s::jsonb "
        with self.connect() as conn:
            # Keep scanning the HNSW index until enough permitted rows are found.
            conn.execute("SELECT set_config('hnsw.iterative_scan', 'strict_order', true)")
            dense = conn.execute(
                """SELECT c.id, c.document_id, c.page, c.content, c.parent_id, d.name
                   FROM chunks c JOIN documents d ON d.id = c.document_id
                   WHERE d.visibility = ANY(%s) AND d.status='ready' AND d.embedding_model = %s""" + filter_sql +
                "ORDER BY c.embedding <=> %s::vector LIMIT %s",
                (visibility, config["embedding_model"], *filter_params, json.dumps(vector), config["dense_top_k"]),
            ).fetchall()
            if config.get("lexical_backend") == "pg_search":
                lexical = conn.execute(
                    """SELECT c.id, c.document_id, c.page, c.content, c.parent_id, d.name
                       FROM chunks c JOIN documents d ON d.id = c.document_id
                       WHERE c.content ||| %s::text AND d.visibility = ANY(%s)
                         AND d.status='ready' AND d.embedding_model = %s""" + filter_sql +
                    "ORDER BY pdb.score(c.id) DESC, c.id LIMIT %s",
                    (question, visibility, config["embedding_model"], *filter_params, config["bm25_top_k"]),
                ).fetchall()
                by_id = {row["id"]: row for row in [*dense, *lexical]}
                ids = reciprocal_rank_fusion(
                    [[row["id"] for row in dense], [row["id"] for row in lexical]], config["rrf_constant"],
                    config.get("rrf_weights"))
                ids = keep_lexical(ids, [row["id"] for row in lexical], config)
                return [by_id[item] for item in ids]
            corpus = conn.execute(
                """SELECT c.id, c.document_id, c.page, c.content, c.parent_id, d.name
                   FROM chunks c JOIN documents d ON d.id = c.document_id
                   WHERE d.visibility = ANY(%s) AND d.status='ready' AND d.embedding_model = %s""" + filter_sql,
                (visibility, config["embedding_model"], *filter_params),
            ).fetchall()
        scores = bm25(question, [row["content"] for row in corpus])
        lexical = sorted(zip(scores, corpus), key=lambda item: -item[0])
        lexical_ids = [row["id"] for score, row in lexical if score > 0][:config["bm25_top_k"]]
        ids = reciprocal_rank_fusion([[row["id"] for row in dense], lexical_ids], config["rrf_constant"],
                                     config.get("rrf_weights"))
        ids = keep_lexical(ids, lexical_ids, config)
        by_id = {row["id"]: row for row in corpus}
        return [by_id[item] for item in ids if item in by_id]
