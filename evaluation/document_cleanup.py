"""Confirm deletion of a document created by an evaluation run."""


def remove_test_document(client, document_id: str):
    request = client.post(f"/v1/documents/{document_id}/delete-requests")
    request.raise_for_status()
    response = client.post(f"/v1/documents/{document_id}/delete-confirmations",
                           json={"confirmation_id": request.json()["confirmation_id"]})
    response.raise_for_status()
    repeated = client.post(f"/v1/documents/{document_id}/delete-confirmations",
                           json={"confirmation_id": request.json()["confirmation_id"]})
    if repeated.status_code != 409:
        raise AssertionError("Xác nhận đã dùng phải trả 409")
