import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app import auth
from app.config import Settings
from app.main import app, pipeline
from app.schemas import Citation, QueryResponse

SECRET = "unit-test-secret-" + "x" * 32
PATHS = ("/v1/query", "/v1/query/stream")
USER = {"id": "u1", "username": "reader", "role": "User", "active": True, "token_version": 1}
RESULT = QueryResponse(status="answered", answer="Three steps.", trace_id="trace", citations=[
    Citation(document_id="doc-1", document_name="handbook.pdf", page=4, chunk_id="chunk-1", excerpt="quoted passage")])


class GuestTests(unittest.TestCase):
    """Questions without signing in, through the real dependency."""

    def setUp(self):
        self.client = TestClient(app)
        for item in (patch.object(auth, "jwt_secret", return_value=SECRET),
                     patch.object(auth.users, "by_id", side_effect=lambda value: USER if value == "u1" else None),
                     patch("app.main.Pipeline.token_count", return_value=4)):
            item.start()
            self.addCleanup(item.stop)
        mocked = patch.object(pipeline, "query", new_callable=AsyncMock, return_value=RESULT)
        self.query = mocked.start()
        self.addCleanup(mocked.stop)

    def ask(self, path, enabled=True, headers=None, **body):
        with patch.dict("os.environ", {"GUEST_QUESTIONS": str(enabled).lower()}):
            return self.client.post(path, json={"question": "How?", **body}, headers=headers or {})

    def test_off_unless_configured(self):
        self.assertIs(Settings.model_fields["guest_questions"].default, False)
        for path in PATHS:
            response = self.ask(path, enabled=False)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["error"]["code"], "UNAUTHENTICATED")
        self.query.assert_not_awaited()

    def test_guest_gets_the_answer_without_any_source(self):
        for path in PATHS:
            response = self.ask(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("Three steps.", response.text)
            for hidden in ("doc-1", "handbook.pdf", "chunk-1", "quoted passage"):
                self.assertNotIn(hidden, response.text)
        self.assertEqual(self.ask("/v1/query").json()["citations"], [])
        self.assertIn('event: citations\ndata: {"items": []}', self.ask("/v1/query/stream").text)

    def test_guest_never_searches_private_documents(self):
        for path in PATHS:
            self.ask(path)
            self.assertIs(self.query.await_args.kwargs["include_private"], False)

    def test_guest_cannot_choose_documents(self):
        for path in PATHS:
            for filters in ({"document_ids": ["doc-1"]}, {"metadata": {"team": "hr"}}):
                self.assertEqual(self.ask(path, filters=filters).status_code, 401)
        self.query.assert_not_awaited()

    def test_a_refused_sign_in_does_not_become_a_guest(self):
        for path in PATHS:
            for value in ("Bearer garbage", "Bearer", "Basic abc"):
                self.assertEqual(self.ask(path, headers={"Authorization": value}).status_code, 401, value)
        self.query.assert_not_awaited()

    def test_signed_in_user_still_gets_sources(self):
        token, _ = auth.issue_token(USER)
        for path in PATHS:
            response = self.ask(path, headers={"Authorization": f"Bearer {token}"}, filters={"document_ids": ["doc-1"]})
            self.assertEqual(response.status_code, 200)
            self.assertIn("handbook.pdf", response.text)

    def test_everything_else_still_needs_an_account(self):
        with patch.dict("os.environ", {"GUEST_QUESTIONS": "true"}):
            for path in ("/v1/documents", "/v1/documents/doc-1/original", "/v1/datasets", "/v1/users", "/v1/auth/me"):
                self.assertEqual(self.client.get(path).status_code, 401, path)
            response = self.client.post("/v1/structured-query", json={"question": "x", "dataset": "sales_demo"})
            self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
