import json
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app import auth
from app.main import app, pipeline
from app.schemas import Citation, QueryResponse


class QueryApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.act_as("User")
        self.addCleanup(app.dependency_overrides.clear)
        self.result = QueryResponse(
            status="answered", answer="Indexing, retrieval, generation.",
            citations=[Citation(document_id="doc", document_name="sample.pdf", page=4,
                                chunk_id="chunk", excerpt="three key components")],
            trace_id="sample-trace",
        )

    def act_as(self, role):
        for dependency in (auth.current_user, auth.current_asker):
            app.dependency_overrides[dependency] = lambda: auth.Principal("id", "name", role, "trace")

    def test_role_controls_private_retrieval(self):
        for role, expected in (("User", False), ("Admin", True)):
            self.act_as(role)
            for path in ("/v1/query", "/v1/query/stream"):
                with patch("app.main.Pipeline.token_count", return_value=4), \
                     patch.object(pipeline, "query", new_callable=AsyncMock, return_value=self.result) as query:
                    self.client.post(path, json={"question": "What is RAG?"})
                self.assertIs(query.await_args.kwargs["include_private"], expected)

    def test_live(self):
        response = self.client.get("/health/live")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "alive")

    def test_request_id_is_returned(self):
        trace_id = str(uuid4())
        response = self.client.get("/health/live", headers={"X-Request-ID": trace_id})
        self.assertEqual(response.headers["X-Request-ID"], trace_id)

    def test_query_response(self):
        with patch("app.main.Pipeline.token_count", return_value=4), \
             patch.object(pipeline, "query", new_callable=AsyncMock, return_value=self.result):
            response = self.client.post("/v1/query", json={"question": "What is RAG?"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["citations"][0]["page"], 4)

    def test_query_passes_metadata_filters(self):
        with patch("app.main.Pipeline.token_count", return_value=4), \
             patch.object(pipeline, "query", new_callable=AsyncMock, return_value=self.result) as query:
            response = self.client.post("/v1/query", json={"question": "What is RAG?",
                "filters": {"document_ids": ["doc-1"], "metadata": {"category": "manual"}}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(query.await_args.args[2], {"document_ids": ["doc-1"], "metadata": {"category": "manual"}})

    def test_stream_events(self):
        with patch("app.main.Pipeline.token_count", return_value=4), \
             patch.object(pipeline, "query", new_callable=AsyncMock, return_value=self.result):
            response = self.client.post("/v1/query/stream", json={"question": "What is RAG?"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.headers["content-type"])
        events = []
        for block in response.text.strip().split("\n\n"):
            name, data = block.split("\n", 1)
            events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
        self.assertEqual([name for name, _ in events], ["meta", "answer", "citations", "done"])
        self.assertEqual(events[-1][1]["status"], "answered")

    def test_stream_delta_and_error(self):
        async def query(question, trace_id, filters, on_delta, include_private):
            from app.groq import ModelUnavailable
            await on_delta("partial")
            raise ModelUnavailable()

        with patch("app.main.Pipeline.token_count", return_value=4), patch.object(pipeline, "query", query):
            response = self.client.post("/v1/query/stream", json={"question": "Question"})
        self.assertIn("event: delta", response.text)
        self.assertIn("event: error", response.text)
        self.assertNotIn("event: done", response.text)

    def test_question_limit(self):
        with patch("app.main.Pipeline.token_count", return_value=513), \
             patch.object(pipeline, "query", new_callable=AsyncMock) as query:
            response = self.client.post("/v1/query", json={"question": "long question"})
        self.assertEqual(response.status_code, 413)
        query.assert_not_awaited()

    def test_missing_question(self):
        response = self.client.post("/v1/query", json={})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
