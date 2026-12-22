"""Verify optional local captioning on one public PDF page."""
import io
import json
from uuid import uuid4

import pypdfium2 as pdfium

from app.config import ROOT
from app.documents import Documents
from evaluation.auth_client import admin_client
from evaluation.document_cleanup import remove_test_document


def main():
    buffer = io.BytesIO()
    with pdfium.PdfDocument(ROOT / "data/raw/evaluation/RAG_module.pdf") as source:
        with pdfium.PdfDocument.new() as page:
            page.import_pages(source, [3])
            page.save(buffer)
    data = buffer.getvalue() + f"\n% caption test {uuid4()}\n".encode()
    service = Documents()
    row, created = service.register("caption_sample.pdf", data, caption_images=True)
    if not created:
        raise ValueError("Tài liệu thử đã tồn tại")
    client = admin_client()
    try:
        service.process(row["id"])
        status = service.get(row["id"])["status"]
        assets = client.get(f"/v1/documents/{row['id']}/assets").json()
        image_ok = bool(assets) and client.get(f"/v1/documents/{row['id']}/assets/{assets[0]['id']}").status_code == 200
        result = {"status": status, "asset_count": len(assets), "image_readable": image_ok,
                  "captions": [a["caption"] for a in assets], "source_pages": [a["source_page"] for a in assets]}
        (ROOT / "evaluation/caption_results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
        if status != "ready" or not image_ok or not all(result["captions"]):
            raise SystemExit(1)
    finally:
        remove_test_document(client, row["id"])


if __name__ == "__main__":
    main()
