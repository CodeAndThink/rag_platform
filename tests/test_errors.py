import json
import re
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import psycopg
from fastapi.testclient import TestClient

from app import auth
from app.config import ROOT
from app.document_api import documents
from app.errors import ERRORS
from app.groq import GroqClient, ModelUnavailable
from app.main import app, pipeline

TRACE = "11111111-1111-4111-8111-111111111111"


class ErrorFormatTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False, headers={"X-Request-ID": TRACE})
        for dependency in (auth.current_user, auth.current_asker):
            app.dependency_overrides[dependency] = lambda: auth.Principal("a1", "admin", "Admin", TRACE)
        self.addCleanup(app.dependency_overrides.clear)

    def check(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(set(response.json()), {"error"})
        error = response.json()["error"]
        self.assertEqual((error["code"], error["trace_id"]), (code, TRACE))
        self.assertTrue(error["message"])
        self.assertEqual(response.headers["X-Request-ID"], TRACE)
        return error

    def test_framework_errors(self):
        self.check(self.client.get("/v1/none"), 404, "RESOURCE_NOT_FOUND")
        response = self.client.put("/v1/documents")
        self.check(response, 405, "METHOD_NOT_ALLOWED")
        self.assertIn("allow", response.headers)
        self.check(self.client.post("/v1/query", content="{", headers={"Content-Type": "application/json"}),
                   400, "BAD_REQUEST")

    def test_validation_names_the_field_without_echoing_input(self):
        error = self.check(self.client.post("/v1/query", json={}), 422, "VALIDATION_ERROR")
        self.assertEqual(error["fields"][0]["field"], "question")
        response = self.client.post("/v1/auth/login", json={"password": "my-secret-password"})
        error = self.check(response, 422, "VALIDATION_ERROR")
        self.assertEqual(error["fields"][0]["field"], "username")
        self.assertNotIn("my-secret-password", response.text)

    def test_unauthenticated(self):
        app.dependency_overrides.clear()
        response = self.client.get("/v1/documents")
        self.check(response, 401, "UNAUTHENTICATED")
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    def test_document_errors(self):
        row = {"id": "d", "name": "a.md", "status": "processing", "visibility": "public"}
        self.check(self.client.post("/v1/documents", files={"file": ("a.csv", b"x")}, data={"visibility": "public"}),
                   415, "UNSUPPORTED_MEDIA_TYPE")
        error = self.check(self.client.post("/v1/documents", files={"file": ("a.md", b"")},
                                            data={"visibility": "public"}), 422, "VALIDATION_ERROR")
        self.assertEqual(error["fields"][0]["field"], "file")
        with patch.object(documents, "get", return_value=row), patch.object(documents, "retry", return_value=False), \
             patch.object(documents, "request_delete", return_value=None):
            self.check(self.client.post("/v1/documents/d/retry"), 409, "DOCUMENT_NOT_RETRYABLE")
            self.check(self.client.delete("/v1/documents/d"), 409, "DELETE_CONFIRMATION_REQUIRED")
            self.check(self.client.post("/v1/documents/d/delete-requests"), 409, "DOCUMENT_PROCESSING")

    def test_failures_hide_internal_details(self):
        for exc, status, code in ((psycopg.OperationalError("host=secret"), 503, "SERVICE_NOT_READY"),
                                  (psycopg.errors.QueryCanceled("secret"), 504, "UPSTREAM_TIMEOUT"),
                                  (psycopg.ProgrammingError("secret sql"), 500, "INTERNAL_ERROR"),
                                  (RuntimeError("secret"), 500, "INTERNAL_ERROR")):
            with patch.object(documents, "get", side_effect=exc):
                response = self.client.get("/v1/documents/d")
            self.check(response, status, code)
            self.assertNotIn("secret", response.text)

    def test_model_errors_match_in_json_and_stream(self):
        failure = ModelUnavailable("raw upstream text", "RATE_LIMITED", 7)
        with patch("app.main.Pipeline.token_count", return_value=4), \
             patch.object(pipeline, "query", new_callable=AsyncMock, side_effect=failure):
            plain = self.client.post("/v1/query", json={"question": "q"})
            stream = self.client.post("/v1/query/stream", json={"question": "q"})
        error = self.check(plain, 429, "RATE_LIMITED")
        self.assertEqual((error["retry_after_seconds"], plain.headers["Retry-After"]), (7, "7"))
        event = next(block for block in stream.text.split("\n\n") if block.startswith("event: error"))
        self.assertEqual(json.loads(event.split("data: ", 1)[1]), plain.json())

    def test_codes_match_the_specification(self):
        documented = set(re.findall(r"`([A-Z]+(?:_[A-Z]+)+|FORBIDDEN|UNAUTHENTICATED)`",
                                    (ROOT / "docs/specs/API_SPEC.md").read_text(encoding="utf-8")))
        self.assertEqual(set(ERRORS) - documented, set())


class GroqErrorTests(unittest.IsolatedAsyncioTestCase):
    async def outcome(self, handler):
        config = {"groq": {"base_url": "http://groq.test", "timeout_seconds": 1, "max_retries": 3, "max_wait_seconds": 20, "missing_model_seconds": 3600},
                  "models": {"m": {"id": "m", "temperature": 0, "max_output_tokens": 1}}}
        client, real = GroqClient("key", config), httpx.AsyncClient
        results = []
        with patch("app.groq.httpx.AsyncClient", lambda **_: real(transport=httpx.MockTransport(handler))), \
             patch("app.groq.asyncio.sleep", new_callable=AsyncMock):
            for call in ("complete", "stream"):
                with self.assertRaises(ModelUnavailable) as caught:
                    if call == "complete":
                        await client.complete("m", [])
                    else:
                        [part async for part in client.stream_complete("m", [])]
                results.append((caught.exception.code, caught.exception.retry_after_seconds))
        self.assertEqual(results[0], results[1])
        return results[0]

    async def test_status_mapping(self):
        for status, code in ((400, "UPSTREAM_BAD_RESPONSE"), (401, "MODEL_CONFIGURATION_ERROR"),
                             (403, "MODEL_CONFIGURATION_ERROR"), (404, "MODEL_CONFIGURATION_ERROR"),
                             (413, "MODEL_INPUT_TOO_LARGE"), (422, "UPSTREAM_BAD_RESPONSE"),
                             (498, "MODEL_CAPACITY_EXCEEDED"), (500, "MODEL_UNAVAILABLE"), (418, "UPSTREAM_ERROR")):
            self.assertEqual(await self.outcome(lambda request: httpx.Response(status)), (code, None), status)

    async def test_rate_limit_keeps_retry_after(self):
        self.assertEqual(await self.outcome(lambda r: httpx.Response(429, headers={"Retry-After": "12"})),
                         ("RATE_LIMITED", 12))

    async def test_connection_failure(self):
        def fail(request):
            raise httpx.ConnectTimeout("late")
        self.assertEqual(await self.outcome(fail), ("UPSTREAM_TIMEOUT", None))


if __name__ == "__main__":
    unittest.main()
