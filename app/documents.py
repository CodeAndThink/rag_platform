"""Local document ingestion and lifecycle operations."""
from __future__ import annotations
import hashlib
import io
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from psycopg.types.json import Jsonb

from app.auth import CLI, Principal, write_audit
from app.config import ROOT, Settings, load_config
from app.ingest import parse
from app.chunking import parent_child_chunks
from app.retrieval import LocalModels
from app.storage import Repository

ORIGINALS = ROOT / "data" / "originals"
SUPPORTED = {".pdf", ".docx", ".md", ".txt"}
MEDIA_TYPES = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
               ".md": "text/markdown", ".txt": "text/plain"}


class VisibilityConflict(Exception):
    """The same content already exists with a different visibility."""


class Documents:
    def __init__(self, repo: Repository | None = None):
        self.repo = repo or Repository(Settings().database_url)

    def original_path(self, digest: str, suffix: str) -> Path:
        namespace = hashlib.sha256(self.repo.url.encode()).hexdigest()[:16]
        return ORIGINALS / namespace / (digest + suffix)

    def register(self, name: str, data: bytes, ocr: bool = False, language: str = "vi",
                 engine: str = "rapid", metadata: dict | None = None,
                 caption_images: bool = False, visibility: str = "public",
                 actor: Principal = CLI) -> tuple[dict, bool]:
        suffix = Path(name).suffix.lower()
        if suffix not in SUPPORTED or not data:
            raise ValueError("Định dạng không được hỗ trợ hoặc tệp rỗng")
        digest = hashlib.sha256(data).hexdigest()
        path = self.original_path(digest, suffix)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            temporary.write(data)
            temporary_path = Path(temporary.name)
        temporary_path.replace(path)
        config = load_config("retrieval.yaml")
        document_id = str(uuid4())
        with self.repo.connect() as conn:
            row = conn.execute(
                """INSERT INTO documents (id, name, sha256, embedding_model, status, original_path,
                   ingest_ocr, ocr_language, ocr_engine, source_format, media_type, size_bytes, metadata, caption_images, visibility)
                   VALUES (%s,%s,%s,%s,'queued',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (sha256) DO NOTHING RETURNING *""",
                (document_id, name, digest, config["embedding_model"], str(path.relative_to(ROOT)), ocr, language, engine,
                 suffix[1:], MEDIA_TYPES[suffix], len(data), Jsonb(metadata or {}), caption_images, visibility),
            ).fetchone()
            if row:
                write_audit(conn, actor, "document.upload", document_id, detail={"visibility": visibility})
                return row, True
            existing = conn.execute(
                """UPDATE documents SET original_path=COALESCE(original_path, %s),
                   source_format=COALESCE(source_format, %s), media_type=COALESCE(media_type, %s),
                   size_bytes=COALESCE(size_bytes, %s) WHERE sha256=%s RETURNING *""",
                (str(path.relative_to(ROOT)), suffix[1:], MEDIA_TYPES[suffix], len(data), digest),
            ).fetchone()
            if existing["visibility"] != visibility:
                raise VisibilityConflict()
            return existing, False

    def get(self, document_id: str) -> dict | None:
        with self.repo.connect() as conn:
            return conn.execute("SELECT * FROM documents WHERE id=%s", (document_id,)).fetchone()

    def list(self, limit: int, offset: int, visibility: list[str]) -> list[dict]:
        with self.repo.connect() as conn:
            return conn.execute("""SELECT *, count(*) OVER () AS total FROM documents WHERE visibility=ANY(%s)
                                   ORDER BY created_at DESC, id LIMIT %s OFFSET %s""",
                                (visibility, limit, offset)).fetchall()

    def pages(self, document_id: str, limit: int, offset: int) -> list[dict]:
        with self.repo.connect() as conn:
            return conn.execute("""SELECT page_index, source_page, markdown FROM document_pages
                                   WHERE document_id=%s ORDER BY page_index LIMIT %s OFFSET %s""",
                                (document_id, limit, offset)).fetchall()

    def assets(self, document_id: str) -> list[dict]:
        with self.repo.connect() as conn:
            return conn.execute("""SELECT id, source_page, caption, caption_model, sha256, asset_path
                                   FROM media_assets WHERE document_id=%s ORDER BY source_page,id""",
                                (document_id,)).fetchall()

    def retry(self, document_id: str) -> bool:
        with self.repo.connect() as conn:
            return bool(conn.execute(
                """UPDATE documents SET status='queued', error_message=NULL, updated_at=now()
                   WHERE id=%s AND status='failed' AND original_path IS NOT NULL RETURNING id""",
                (document_id,),
            ).fetchone())

    def process(self, document_id: str, chunk_strategy: str | None = None) -> None:
        with self.repo.connect() as conn:
            row = conn.execute(
                """UPDATE documents SET status='processing', updated_at=now()
                   WHERE id=%s AND status='queued' RETURNING *""", (document_id,),
            ).fetchone()
        if not row:
            return
        try:
            config = load_config("retrieval.yaml")
            if row["embedding_model"] != config["embedding_model"]:
                raise ValueError("Model embedding đã thay đổi")
            images = [] if row["caption_images"] else None
            pages = parse(ROOT / row["original_path"], ocr=row["ingest_ocr"], ocr_language=row["ocr_language"],
                          ocr_engine=row["ocr_engine"], assets=images)
            assets = []
            if images:
                from app.captions import ImageCaptioner
                captioner = ImageCaptioner()
                seen = set()
                folder = ROOT / "data/assets" / document_id
                folder.mkdir(parents=True, exist_ok=True)
                for page, image in images:
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                    digest = hashlib.sha256(buffer.getvalue()).hexdigest()
                    if (page, digest) in seen:
                        continue
                    seen.add((page, digest))
                    asset_id = str(uuid4())
                    path = folder / (asset_id + ".png")
                    path.write_bytes(buffer.getvalue())
                    assets.append((asset_id, page, digest, str(path.relative_to(ROOT)),
                                   captioner.caption(image), captioner.config["caption_model"]))
            parents = []
            chunks = []
            for page, text in pages:
                for section in parent_child_chunks(text, config["parent_chars"], config["chunk_chars"],
                                                   config["overlap_chars"], chunk_strategy or config["chunk_strategy"]):
                    parent_id = str(uuid4())
                    parents.append((parent_id, page, len(parents), section["heading"], section["content"]))
                    for position, part in enumerate(section["children"]):
                        embedding_text = f"{section['heading']}\n{part}" if section["heading"] else part
                        chunks.append((str(uuid4()), page, part, parent_id, position, embedding_text))
            if not chunks:
                raise ValueError("Tài liệu không có văn bản")
            vectors = LocalModels(config).embed([chunk[5] for chunk in chunks])
            output = ROOT / "data" / "processed" / document_id
            output.mkdir(parents=True, exist_ok=True)
            for page, text in pages:
                (output / f"page_{page or 1}.md").write_text(text, encoding="utf-8")
            with self.repo.connect() as conn:
                for asset_id, page, digest, path, caption, model in assets:
                    conn.execute("""INSERT INTO media_assets (id,document_id,source_page,sha256,asset_path,caption,caption_model)
                                    VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                                 (asset_id, document_id, page, digest, path, caption, model))
                for index, (page, text) in enumerate(pages, start=1):
                    conn.execute("""INSERT INTO document_pages (document_id,page_index,source_page,markdown)
                                    VALUES (%s,%s,%s,%s)""", (document_id, index, page, text))
                for parent_id, page, position, heading, content in parents:
                    conn.execute("""INSERT INTO parent_chunks (id,document_id,page,position,heading,content)
                                    VALUES (%s,%s,%s,%s,%s,%s)""",
                                 (parent_id, document_id, page, position, heading, content))
                for (chunk_id, page, part, parent_id, position, _), vector in zip(chunks, vectors, strict=True):
                    conn.execute("""INSERT INTO chunks (id,document_id,page,content,embedding,parent_id,position)
                                    VALUES (%s,%s,%s,%s,%s::vector,%s,%s)""",
                                 (chunk_id, document_id, page, part, json.dumps(vector), parent_id, position))
                page_count = len(pages) if row["source_format"] == "pdf" else None
                conn.execute("""UPDATE documents SET status='ready', page_count=%s, markdown_page_count=%s,
                                updated_at=now() WHERE id=%s""", (page_count, len(pages), document_id))
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("Document processing failed: %s", type(exc).__name__)
            with self.repo.connect() as conn:
                conn.execute("""UPDATE documents SET status='failed', error_message='Không thể xử lý tài liệu',
                                updated_at=now() WHERE id=%s AND status='processing'""", (document_id,))

    def request_delete(self, document_id: str, actor: Principal) -> dict | None:
        ttl = load_config("documents.yaml")["delete_confirmation_ttl_seconds"]
        with self.repo.connect() as conn:
            request = conn.execute("""INSERT INTO document_delete_requests (id,document_id,expires_at,requested_by,action)
                SELECT %s,id,now() + (%s * interval '1 second'),%s,'delete' FROM documents
                WHERE id=%s AND status IN ('ready','failed') RETURNING *""",
                (str(uuid4()), ttl, actor.id, document_id)).fetchone()
            if request:
                write_audit(conn, actor, "document.delete_request", document_id)
            return request

    def confirm_delete(self, document_id: str, confirmation_id: str, actor: Principal) -> dict | None:
        with self.repo.connect() as conn:
            request = conn.execute("""SELECT id FROM document_delete_requests
                WHERE id=%s AND document_id=%s AND requested_by=%s AND action='delete' AND confirmed_at IS NULL AND expires_at>now()
                FOR UPDATE""", (confirmation_id, document_id, actor.id)).fetchone()
            if not request:
                return None
            removed = conn.execute("""DELETE FROM documents WHERE id=%s AND status IN ('ready','failed')
                                      RETURNING *""", (document_id,)).fetchone()
            if not removed:
                return None
            conn.execute("UPDATE document_delete_requests SET confirmed_at=now() WHERE id=%s", (confirmation_id,))
            write_audit(conn, actor, "document.delete", document_id)
            return removed

    @staticmethod
    def _lock(conn, document_id: str) -> dict | None:
        """Lock the document first in every visibility change so changes cannot interleave."""
        return conn.execute("SELECT * FROM documents WHERE id=%s FOR UPDATE", (document_id,)).fetchone()

    @staticmethod
    def _set_visibility(conn, document_id: str, visibility: str) -> dict:
        # Unused publish confirmations must not take effect after this change.
        conn.execute("""DELETE FROM document_delete_requests
                        WHERE document_id=%s AND action='publish' AND confirmed_at IS NULL""", (document_id,))
        return conn.execute("UPDATE documents SET visibility=%s, updated_at=now() WHERE id=%s RETURNING *",
                            (visibility, document_id)).fetchone()

    def make_private(self, document_id: str, actor: Principal) -> dict | None:
        with self.repo.connect() as conn:
            before = self._lock(conn, document_id)
            if not before or before["visibility"] == "private":
                return before
            row = self._set_visibility(conn, document_id, "private")
            write_audit(conn, actor, "document.make_private", document_id)
            return row

    def request_publish(self, document_id: str, actor: Principal) -> dict | None:
        ttl = load_config("documents.yaml")["publish_confirmation_ttl_seconds"]
        with self.repo.connect() as conn:
            row = self._lock(conn, document_id)
            if not row or row["visibility"] != "private":
                return None
            write_audit(conn, actor, "document.publish_request", document_id)
            return conn.execute("""INSERT INTO document_delete_requests
                (id,document_id,expires_at,requested_by,action)
                VALUES (%s,%s,now() + (%s * interval '1 second'),%s,'publish') RETURNING *""",
                (str(uuid4()), document_id, ttl, actor.id)).fetchone()

    def confirm_publish(self, document_id: str, confirmation_id: str, actor: Principal) -> dict | None:
        with self.repo.connect() as conn:
            if not self._lock(conn, document_id):
                return None
            if not conn.execute("""UPDATE document_delete_requests SET confirmed_at=now()
                    WHERE id=%s AND document_id=%s AND requested_by=%s AND action='publish'
                      AND confirmed_at IS NULL AND expires_at>now() RETURNING id""",
                    (confirmation_id, document_id, actor.id)).fetchone():
                return None
            write_audit(conn, actor, "document.publish", document_id)
            return self._set_visibility(conn, document_id, "public")

    def resume_queued(self) -> None:
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT id FROM documents WHERE status='queued' ORDER BY created_at").fetchall()
        for row in rows:
            self.process(row["id"])

    def mark_interrupted(self) -> int:
        with self.repo.connect() as conn:
            return conn.execute("""UPDATE documents SET status='failed',
                error_message='Tiến trình trước đã gián đoạn', updated_at=now()
                WHERE status='processing'""").rowcount


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Khôi phục xử lý tài liệu")
    parser.add_argument("command", choices=["resume-queued", "mark-interrupted"])
    args = parser.parse_args()
    service = Documents()
    if args.command == "resume-queued":
        service.resume_queued()
    else:
        print(service.mark_interrupted())
