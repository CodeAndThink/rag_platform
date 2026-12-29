import unittest
from unittest.mock import AsyncMock, patch

import psycopg
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import auth
from app.config import Settings
from app.errors import ApiError
from app.guests import address_key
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
        counter = patch("app.main.take_guest_question")
        self.take = counter.start()
        self.addCleanup(counter.stop)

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

    def test_daily_limit_stops_guests_before_any_model_is_called(self):
        for code in ("GUEST_LIMIT_REACHED", "GUEST_ADDRESS_LIMIT_REACHED"):
            self.take.side_effect = ApiError(code)
            for path in PATHS:
                response = self.ask(path)
                self.assertEqual(response.status_code, 429)
                self.assertEqual(response.json()["error"]["code"], code)
        self.query.assert_not_awaited()

    def test_every_answered_question_counts_once_against_the_setting(self):
        for path in PATHS:
            self.take.reset_mock()
            with patch.dict("os.environ", {"GUEST_DAILY_LIMIT": "7"}):
                self.ask(path)
            self.take.assert_called_once()
            self.assertEqual(self.take.call_args.args[1], 7)

    def test_refused_questions_do_not_count(self):
        for path in PATHS:
            self.ask(path, filters={"document_ids": ["doc-1"]})
            with patch("app.main.Pipeline.token_count", return_value=513):
                self.assertEqual(self.ask(path).status_code, 413)
        self.take.assert_not_called()

    def test_signed_in_users_are_not_counted(self):
        self.take.side_effect = ApiError("GUEST_LIMIT_REACHED")
        token, _ = auth.issue_token(USER)
        for path in PATHS:
            self.assertEqual(self.ask(path, headers={"Authorization": f"Bearer {token}"}).status_code, 200)
        self.take.assert_not_called()

    def test_guests_wait_when_they_cannot_be_counted(self):
        self.take.side_effect = psycopg.OperationalError("down")
        for path in PATHS:
            self.assertEqual(self.ask(path).status_code, 503)
        self.query.assert_not_awaited()

    def test_limit_setting(self):
        self.assertEqual(Settings.model_fields["guest_daily_limit"].default, 50)
        with patch.dict("os.environ", {"GUEST_DAILY_LIMIT": "-1"}), self.assertRaises(ValidationError):
            Settings()

    def test_address_is_not_used_unless_configured(self):
        for value in ({}, {"GUEST_ADDRESS_DAILY_LIMIT": ""}):
            with patch.dict("os.environ", value):
                self.ask(PATHS[0])
            self.assertEqual(self.take.call_args.args[2:], (None, None))

    def test_address_limit_counts_a_code_in_place_of_the_address(self):
        with patch.dict("os.environ", {"GUEST_ADDRESS_DAILY_LIMIT": "10", "JWT_SECRET": SECRET}):
            for path in PATHS:
                self.ask(path)
                self.assertEqual(self.take.call_args.args[2:], (address_key("testclient", SECRET), 10))

    def test_address_limit_setting(self):
        self.assertIsNone(Settings.model_fields["guest_address_daily_limit"].default)
        for value in ("0", "-1", "x"):
            with patch.dict("os.environ", {"GUEST_ADDRESS_DAILY_LIMIT": value}), self.assertRaises(ValidationError):
                Settings()

    def test_everything_else_still_needs_an_account(self):
        with patch.dict("os.environ", {"GUEST_QUESTIONS": "true"}):
            for path in ("/v1/documents", "/v1/documents/doc-1/original", "/v1/datasets", "/v1/users", "/v1/auth/me"):
                self.assertEqual(self.client.get(path).status_code, 401, path)
            response = self.client.post("/v1/structured-query", json={"question": "x", "dataset": "sales_demo"})
            self.assertEqual(response.status_code, 401)


class AddressKeyTests(unittest.TestCase):
    def test_hides_the_address_and_needs_the_secret(self):
        key = address_key("203.0.113.7", SECRET)
        self.assertNotIn("203.0.113.7", key)
        self.assertEqual(key, address_key("203.0.113.7", SECRET))
        self.assertNotEqual(key, address_key("203.0.113.8", SECRET))
        self.assertNotEqual(key, address_key("203.0.113.7", "another-secret"))

    def test_one_ipv6_network_is_one_guest(self):
        key = address_key("2001:db8:1:2::1", SECRET)
        self.assertEqual(key, address_key("2001:db8:1:2:ffff::9", SECRET))
        self.assertNotEqual(key, address_key("2001:db8:1:3::1", SECRET))

    def test_ipv4_written_as_ipv6_is_the_same_guest(self):
        self.assertEqual(address_key("::ffff:203.0.113.7", SECRET), address_key("203.0.113.7", SECRET))


if __name__ == "__main__":
    unittest.main()
