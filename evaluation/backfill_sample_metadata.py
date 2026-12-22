"""Attach original files and saved Markdown pages to the existing sample documents."""
import hashlib
import re

from app.config import ROOT
from app.documents import Documents


def main():
    service = Documents()
    for name in ("RAG_module.pdf", "RAG_module_vi.pdf"):
        data = (ROOT / "data/raw/evaluation" / name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        with service.repo.connect() as conn:
            row = conn.execute("SELECT id FROM documents WHERE sha256=%s", (digest,)).fetchone()
            if not row:
                raise ValueError(f"Chưa có tài liệu {name}")
            chunk_pages = conn.execute("SELECT DISTINCT page FROM chunks WHERE document_id=%s", (row["id"],)).fetchall()
        files = (ROOT / "data/processed" / row["id"]).glob("page_*.md")
        pages = {}
        for file in files:
            match = re.fullmatch(r"page_(\d+)\.md", file.name)
            if match:
                pages[int(match[1])] = file.read_text(encoding="utf-8")
        if not pages or not {item["page"] for item in chunk_pages}.issubset(pages):
            raise ValueError(f"Markdown không khớp trang nguồn của {name}")
        service.register(name, data)
        with service.repo.connect() as conn:
            original = service.original_path(digest, ".pdf").relative_to(ROOT)
            conn.execute("UPDATE documents SET original_path=%s WHERE id=%s", (str(original), row["id"]))
            for page, markdown in sorted(pages.items()):
                conn.execute("""INSERT INTO document_pages (document_id,page_index,source_page,markdown)
                                VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                             (row["id"], page, page, markdown))
            conn.execute("UPDATE documents SET page_count=%s, markdown_page_count=%s WHERE id=%s",
                         (len(pages), len(pages), row["id"]))
        print(name, len(pages), "pages")


if __name__ == "__main__":
    main()
