"""Exercise public document lifecycle using temporary, generated samples."""
import io
import json
import hashlib
from uuid import uuid4
from unittest.mock import patch

from docx import Document
import pypdfium2 as pdfium

from app.config import ROOT, load_config
from app.documents import Documents
from evaluation.auth_client import admin_client
from evaluation.document_cleanup import remove_test_document


def main():
    client = admin_client()
    service = Documents()
    with service.repo.connect() as conn:
        pg_search = bool(conn.execute("SELECT 1 FROM pg_extension WHERE extname='pg_search'").fetchone())
    marker = str(uuid4())
    text = f"Tài liệu thử nghiệm vòng đời. Retrieval uses indexed passages. {marker}"
    doc = Document()
    doc.add_paragraph(text + " DOCX")
    buffer = io.BytesIO()
    doc.save(buffer)
    pdf_buffer = io.BytesIO()
    with pdfium.PdfDocument(ROOT / "data/raw/evaluation/RAG_module.pdf") as source:
        with pdfium.PdfDocument.new() as single_page:
            single_page.import_pages(source, [3])
            single_page.save(pdf_buffer)
    pdf_bytes = pdf_buffer.getvalue() + f"\n% sample {marker}\n".encode()
    samples = [("sample.md", text.encode()), ("sample.docx", buffer.getvalue()), ("sample.pdf", pdf_bytes)]
    created = []
    results = []
    try:
        for name, content in samples:
            response = client.post("/v1/documents", files={"file": (name, content)},
                                   data={"metadata": json.dumps({"category": "sample"}),
                                         "visibility": "public"})
            response.raise_for_status()
            document_id = response.json()["id"]
            created.append(document_id)
            details = client.get(f"/v1/documents/{document_id}").json()
            status = details["status"]
            pages = client.get(f"/v1/documents/{document_id}/pages")
            pages.raise_for_status()
            original = client.get(f"/v1/documents/{document_id}/original")
            original.raise_for_status()
            config = load_config("retrieval.yaml")
            vector = [1.0] + [0.0] * (config["embedding_dimensions"] - 1)
            filter_results = []
            for backend in (["python_bm25", "pg_search"] if pg_search else ["python_bm25"]):
                config["lexical_backend"] = backend
                rows = service.repo.retrieve("Retrieval indexing", vector, config,
                                             {"document_ids": [document_id], "metadata": {"category": "sample"}})
                excluded = service.repo.retrieve("Retrieval indexing", vector, config,
                                                 {"document_ids": [document_id], "metadata": {"category": "other"}})
                empty = service.repo.retrieve("Retrieval indexing", vector, config, {"document_ids": []})
                filter_results.append(bool(rows) and all(row["document_id"] == document_id and row["parent_id"]
                                                        for row in rows) and not excluded and not empty)
            duplicate = client.post("/v1/documents", files={"file": (name, content)},
                                    data={"visibility": "public"})
            confirmation = client.delete(f"/v1/documents/{document_id}")
            results.append({"format": name.rsplit(".", 1)[1], "status": status,
                            "duplicate_reuses_id": duplicate.json()["id"] == document_id,
                            "confirmation_status": confirmation.status_code,
                            "original_matches": hashlib.sha256(original.content).hexdigest() == details["sha256"],
                            "metadata_matches": details["metadata"] == {"category": "sample"},
                            "markdown_pages": len(pages.json()), "filters_passed": all(filter_results)})
        with patch("app.documents.parse", side_effect=ValueError("sample failure")):
            failed = client.post("/v1/documents", files={"file": ("retry.md", (text + " retry").encode())},
                                 data={"visibility": "public"})
        failed.raise_for_status()
        document_id = failed.json()["id"]
        created.append(document_id)
        failed_status = client.get(f"/v1/documents/{document_id}").json()["status"]
        retried = client.post(f"/v1/documents/{document_id}/retry")
        retried.raise_for_status()
        final_status = client.get(f"/v1/documents/{document_id}").json()["status"]
        results.append({"format": "retry", "status": final_status, "failed_before_retry": failed_status == "failed",
                        "duplicate_reuses_id": True, "confirmation_status": 409})
    finally:
        for document_id in created:
            remove_test_document(client, document_id)
    filename = "document_lifecycle_parade_results.json" if pg_search else "document_lifecycle_results.json"
    (ROOT / "evaluation" / filename).write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False))
    if any(item["status"] != "ready" or item.get("failed_before_retry") is False or not item["duplicate_reuses_id"]
           or item.get("original_matches") is False or item.get("metadata_matches") is False
           or item.get("markdown_pages") == 0 or item.get("filters_passed") is False
           or item["confirmation_status"] != 409 for item in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
