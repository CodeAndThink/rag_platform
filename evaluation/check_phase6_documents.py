"""Check document confirmation expiry and reuse on a generated test document."""
import json
from uuid import uuid4


from app.config import ROOT
from app.document_api import documents
from evaluation.auth_client import admin_client
from evaluation.document_cleanup import remove_test_document


def main():
    client = admin_client()
    response = client.post("/v1/documents", files={"file": ("phase6.md", f"Test document {uuid4()}".encode())},
                           data={"visibility": "public"})
    response.raise_for_status()
    document_id = response.json()["id"]
    try:
        path = f"/v1/documents/{document_id}"
        first = client.post(path + "/delete-requests")
        first.raise_for_status()
        expired_id = first.json()["confirmation_id"]
        with documents.repo.connect() as conn:
            conn.execute("UPDATE document_delete_requests SET expires_at=now()-interval '1 second' WHERE id=%s",
                         (expired_id,))
        expired = client.post(path + "/delete-confirmations", json={"confirmation_id": expired_id})
        second = client.post(path + "/delete-requests")
        second.raise_for_status()
        confirmation = {"confirmation_id": second.json()["confirmation_id"]}
        accepted = client.post(path + "/delete-confirmations", json=confirmation)
        accepted.raise_for_status()
        repeated = client.post(path + "/delete-confirmations", json=confirmation)
        result = {"request": first.status_code, "expired": expired.status_code,
                  "confirmed": accepted.status_code, "reused": repeated.status_code}
        (ROOT / "evaluation/phase6_document_results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(result)
        if (first.status_code, expired.status_code, accepted.status_code, repeated.status_code) != (202, 409, 200, 409):
            raise SystemExit(1)
    finally:
        if documents.get(document_id):
            remove_test_document(client, document_id)


if __name__ == "__main__":
    main()
