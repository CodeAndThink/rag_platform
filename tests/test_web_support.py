"""What the browser client relies on: CORS, the current account and total counts."""
import unittest
from unittest.mock import patch

from fastapi.middleware import Middleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app import auth
from app.document_api import documents
from app.main import app, cors_options

WEB = "https://web.test"
ADMIN = auth.Principal("a1", "admin", "Admin", "trace")
USER = auth.Principal("u1", "reader", "User", "trace")


class WebSupportTests(unittest.TestCase):
    def setUp(self):
        # Same position as app.add_middleware gives it, without changing the shared app for other tests.
        self.use([item for item in app.user_middleware if item.cls is not CORSMiddleware],
                 f"{WEB}, http://localhost:5173/")
        self.client = TestClient(app, raise_server_exceptions=False)

    def use(self, others, origins):
        before = app.user_middleware
        def restore():
            app.user_middleware, app.middleware_stack = before, None
            app.dependency_overrides.clear()
        self.addCleanup(restore)
        app.user_middleware = [Middleware(CORSMiddleware, **cors_options(origins)), *others]
        app.middleware_stack = None

    def act_as(self, principal):
        for dependency in (auth.current_user, auth.current_asker):
            app.dependency_overrides[dependency] = lambda: principal

    def preflight(self, origin):
        return self.client.options("/v1/query/stream", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-request-id"})

    def test_origins_setting(self):
        self.assertEqual(cors_options(" https://a.test/ ,, http://b.test")["allow_origins"],
                         ["https://a.test", "http://b.test"])
        self.assertEqual(cors_options("")["allow_origins"], [])
        with self.assertRaises(ValueError):
            cors_options("*")

    def test_preflight(self):
        allowed = self.preflight(WEB)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.headers["access-control-allow-origin"], WEB)
        self.assertNotIn("access-control-allow-credentials", allowed.headers)
        self.assertNotIn("access-control-allow-origin", self.preflight("https://other.test").headers)

    def test_closed_by_default(self):
        self.use(app.user_middleware[1:], "")
        response = self.client.get("/health/live", headers={"Origin": WEB})
        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_every_response_is_readable_by_the_web(self):
        self.assertEqual(self.client.get("/v1/auth/me", headers={"Origin": WEB}).status_code, 401)
        self.act_as(ADMIN)
        with patch.object(documents, "list", side_effect=RuntimeError("secret detail")):
            failed = self.client.get("/v1/documents", headers={"Origin": WEB})
        self.assertEqual((failed.status_code, failed.json()["error"]["code"]), (500, "INTERNAL_ERROR"))
        self.assertNotIn("secret detail", failed.text)
        for response in (failed, self.client.get("/health/live", headers={"Origin": WEB}),
                         self.client.get("/v1/documents?limit=0", headers={"Origin": WEB}),
                         self.client.get("/missing", headers={"Origin": WEB})):
            self.assertEqual(response.headers["access-control-allow-origin"], WEB, response.status_code)
            self.assertIn("X-Request-ID", response.headers["access-control-expose-headers"])
            self.assertIn("X-Request-ID", response.headers)

    def test_stream_is_readable_by_the_web(self):
        self.act_as(USER)
        with patch("app.main.Pipeline.token_count", return_value=1), \
             patch("app.main.pipeline.query", side_effect=RuntimeError):
            response = self.client.post("/v1/query/stream", json={"question": "x"}, headers={"Origin": WEB})
        self.assertEqual(response.headers["access-control-allow-origin"], WEB)
        self.assertIn("event: error", response.text)

    def test_me(self):
        self.act_as(USER)
        self.assertEqual(self.client.get("/v1/auth/me").json(), {"id": "u1", "username": "reader", "role": "User"})

    def test_document_total(self):
        self.act_as(USER)
        row = {"id": "d1", "name": "a.md", "status": "ready", "visibility": "public", "total": 7}
        with patch.object(documents, "list", return_value=[row]) as listed:
            response = self.client.get("/v1/documents?limit=1")
        self.assertEqual(response.headers["X-Total-Count"], "7")
        self.assertNotIn("total", response.json()[0])
        listed.assert_called_once_with(1, 0, ["public"])

    def test_total_past_the_last_page(self):
        self.act_as(USER)
        with patch.object(documents, "list", side_effect=[[], [{"total": 7}]]):
            response = self.client.get("/v1/documents?offset=50")
        self.assertEqual((response.json(), response.headers["X-Total-Count"]), ([], "7"))

    def test_user_total(self):
        self.act_as(ADMIN)
        with patch.object(auth.users, "list", return_value=[]):
            self.assertEqual(self.client.get("/v1/users").headers["X-Total-Count"], "0")


if __name__ == "__main__":
    unittest.main()
