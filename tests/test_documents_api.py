import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import auth
from app.main import app
from app.document_api import documents
from app.documents import VisibilityConflict

ADMIN = auth.Principal("a1", "admin", "Admin", "trace")
USER = auth.Principal("u1", "reader", "User", "trace")


class DocumentApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.act_as(ADMIN)
        self.addCleanup(app.dependency_overrides.clear)
        self.row = {"id": "test-id", "name": "sample.md", "status": "queued", "visibility": "public"}

    def act_as(self, principal):
        app.dependency_overrides[auth.current_user] = lambda: principal

    def test_upload_schedules_new_document(self):
        with patch.object(documents, "register", return_value=(self.row, True)), \
             patch.object(documents, "process") as process:
            response = self.client.post("/v1/documents", files={"file": ("sample.md", b"sample text")},
                                        data={"visibility": "public"})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["status"], "queued")
        process.assert_called_once_with("test-id")

    def test_duplicate_does_not_reschedule(self):
        with patch.object(documents, "register", return_value=(self.row, False)), \
             patch.object(documents, "process") as process:
            response = self.client.post("/v1/documents", files={"file": ("sample.md", b"sample text")},
                                        data={"visibility": "public"})
        self.assertEqual(response.status_code, 202)
        process.assert_not_called()

    def test_invalid_format(self):
        response = self.client.post("/v1/documents", files={"file": ("sample.csv", b"a,b")},
                                    data={"visibility": "public"})
        self.assertEqual(response.status_code, 415)

    def test_metadata_must_be_json_object(self):
        for value in ("not-json", "[]", '{"value": NaN}'):
            response = self.client.post("/v1/documents", files={"file": ("sample.md", b"text")},
                                        data={"metadata": value, "visibility": "public"})
            self.assertEqual(response.status_code, 422)

    def test_pages_for_missing_document(self):
        with patch.object(documents, "get", return_value=None):
            self.assertEqual(self.client.get("/v1/documents/missing/pages").status_code, 404)

    def test_missing_and_confirmation(self):
        with patch.object(documents, "get", return_value=None):
            self.assertEqual(self.client.get("/v1/documents/missing").status_code, 404)
        with patch.object(documents, "get", return_value=self.row):
            self.assertEqual(self.client.delete("/v1/documents/test-id").status_code, 409)
            self.assertEqual(self.client.delete("/v1/documents/test-id?confirm=true").status_code, 409)

    def test_delete_request_and_confirmation(self):
        with patch.object(documents, "get", return_value=self.row), \
             patch.object(documents, "request_delete", return_value={"id": "confirmation", "expires_at": "later"}):
            response = self.client.post("/v1/documents/test-id/delete-requests")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["confirmation_id"], "confirmation")
        with patch.object(documents, "confirm_delete", return_value=None):
            response = self.client.post("/v1/documents/test-id/delete-confirmations", json={"confirmation_id": "invalid"})
        self.assertEqual(response.status_code, 409)

    def test_retry_requires_failed_state(self):
        with patch.object(documents, "get", return_value=self.row), patch.object(documents, "retry", return_value=False):
            self.assertEqual(self.client.post("/v1/documents/test-id/retry").status_code, 409)

    def test_upload_requires_valid_visibility(self):
        for data in ({}, {"visibility": "internal"}):
            response = self.client.post("/v1/documents", files={"file": ("sample.md", b"text")}, data=data)
            self.assertEqual(response.status_code, 422)

    def test_upload_passes_visibility_and_reports_conflict(self):
        with patch.object(documents, "register", side_effect=VisibilityConflict()) as register:
            response = self.client.post("/v1/documents", files={"file": ("sample.md", b"text")},
                                        data={"visibility": "private"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "VISIBILITY_CONFLICT")
        self.assertEqual(register.call_args.kwargs["visibility"], "private")

    def test_user_cannot_manage_documents(self):
        self.act_as(USER)
        with patch.object(auth, "record_denied"), patch.object(documents, "get") as get, \
             patch.object(documents, "register") as register:
            responses = [
                self.client.post("/v1/documents", files={"file": ("a.md", b"x")}, data={"visibility": "public"}),
                self.client.post("/v1/documents/test-id/retry"),
                self.client.delete("/v1/documents/test-id"),
                self.client.post("/v1/documents/test-id/delete-requests"),
                self.client.post("/v1/documents/test-id/delete-confirmations", json={"confirmation_id": "c"}),
                self.client.patch("/v1/documents/test-id", json={"visibility": "private"}),
                self.client.post("/v1/documents/test-id/publish-requests"),
                self.client.post("/v1/documents/test-id/publish-confirmations", json={"confirmation_id": "c"}),
            ]
        self.assertEqual([item.status_code for item in responses], [403] * 8)
        get.assert_not_called()
        register.assert_not_called()

    def test_private_document_looks_missing_to_user(self):
        trace = {"X-Request-ID": "11111111-1111-4111-8111-111111111111"}
        paths = ["", "/pages", "/original", "/assets", "/assets/image"]
        self.act_as(USER)
        for path in paths:
            with patch.object(auth, "record_denied") as denied, \
                 patch.object(documents, "get", return_value={**self.row, "visibility": "private"}):
                private = self.client.get("/v1/documents/test-id" + path, headers=trace)
            denied.assert_called_once()
            with patch.object(documents, "get", return_value=None):
                missing = self.client.get("/v1/documents/test-id" + path, headers=trace)
            self.assertEqual(private.status_code, 404)
            self.assertEqual(private.json(), missing.json())

    def test_admin_reads_private_document(self):
        with patch.object(documents, "get", return_value={**self.row, "visibility": "private"}):
            self.assertEqual(self.client.get("/v1/documents/test-id").json()["visibility"], "private")

    def test_list_is_limited_by_role(self):
        with patch.object(documents, "list", return_value=[]) as listing:
            self.client.get("/v1/documents")
            self.assertEqual(listing.call_args.args[2], ["public", "private"])
            self.client.get("/v1/documents?visibility=private")
            self.assertEqual(listing.call_args.args[2], ["private"])
            self.act_as(USER)
            self.client.get("/v1/documents")
            self.assertEqual(listing.call_args.args[2], ["public"])
            self.client.get("/v1/documents?visibility=private")
            self.assertEqual(listing.call_args.args[2], [])

    def test_confirmation_is_bound_to_caller(self):
        with patch.object(documents, "confirm_delete", return_value=None) as confirm:
            self.client.post("/v1/documents/test-id/delete-confirmations", json={"confirmation_id": "c"})
        self.assertEqual(confirm.call_args.args, ("test-id", "c", ADMIN))

    def test_publishing_needs_confirmation(self):
        private = {**self.row, "visibility": "private"}
        with patch.object(documents, "get", return_value=private), \
             patch.object(documents, "make_private", return_value=private) as make_private:
            response = self.client.patch("/v1/documents/test-id", json={"visibility": "public"})
            self.assertEqual(response.json()["error"]["code"], "PUBLISH_CONFIRMATION_REQUIRED")
            make_private.assert_not_called()
            response = self.client.patch("/v1/documents/test-id", json={"visibility": "private"})
        self.assertEqual(response.status_code, 200)
