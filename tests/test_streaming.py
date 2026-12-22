import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.answer_stream import AnswerStreamDecoder, partial_string
from app.groq import GroqClient, ModelUnavailable
from app.pipeline import Pipeline


class DecoderTests(unittest.TestCase):
    def test_partial_escapes_and_unicode(self):
        self.assertEqual(partial_string('hello\\'), 'hello')
        self.assertEqual(partial_string('hello\\uD83D'), 'hello')
        self.assertEqual(partial_string('hello\\uD83D\\uDE00'), 'hello😀')
        self.assertEqual(partial_string('a\\"b" trailing'), 'a"b')

    def test_stream_only_after_known_sources(self):
        decoder = AnswerStreamDecoder({"a"})
        self.assertEqual(decoder.feed('{"status":"answered","source_ids":["a"],"answer":"Xin'), 'Xin')
        self.assertEqual(decoder.feed(' chào"}'), ' chào')
        other = AnswerStreamDecoder({"a"})
        self.assertEqual(other.feed('{"status":"answered","source_ids":["unknown"],"answer":"text"}'), '')

    def test_unordered_json_is_buffered(self):
        decoder = AnswerStreamDecoder({"a"})
        self.assertEqual(decoder.feed('{"answer":"text","source_ids":["a"],"status":"answered"}'), '')


class StreamPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_generation_emits_then_returns_citations(self):
        pipeline = Pipeline()
        pipeline.config.update(expand_page_context=False, rerank_enabled=False)
        pipeline.verification = {"enabled": False}  # Live text is only sent without the evidence check.
        pipeline.local.embed = MagicMock(return_value=[[0.1]])
        pipeline.repo.retrieve = MagicMock(return_value=[{"id": "a", "document_id": "d", "name": "a.md",
                                                          "page": None, "content": "Warranty is 24 months."}])

        async def fragments(*args):
            for part in ('{"status":"answered","source_ids":["a"],"answer":"', '24 ', 'months."}'):
                yield part

        pipeline.llm.stream_complete = fragments
        chunks = []

        async def delta(value):
            chunks.append(value)

        result = await pipeline.query("Warranty?", "trace", on_delta=delta)
        self.assertEqual(''.join(chunks), '24 months.')
        self.assertEqual(result.citations[0].chunk_id, 'a')

    async def test_malformed_after_delta_fails(self):
        pipeline = Pipeline()
        pipeline.config.update(expand_page_context=False, rerank_enabled=False)
        pipeline.verification = {"enabled": False}  # Live text is only sent without the evidence check.
        pipeline.local.embed = MagicMock(return_value=[[0.1]])
        pipeline.repo.retrieve = MagicMock(return_value=[{"id": "a", "document_id": "d", "name": "a.md",
                                                          "page": None, "content": "text"}])

        async def fragments(*args):
            yield '{"status":"answered","source_ids":["a"],"answer":"partial'

        pipeline.llm.stream_complete = fragments
        with self.assertRaises(ModelUnavailable):
            await pipeline.query("Question", "trace", on_delta=AsyncMock())


class StreamRetryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = GroqClient("example", {
            "groq": {"base_url": "https://example.invalid", "timeout_seconds": 1, "max_retries": 3,
                     "max_wait_seconds": 20, "missing_model_seconds": 3600},
            "models": {"sample": {"id": "sample", "temperature": 0.2, "max_output_tokens": 512}},
        })

    async def test_retries_before_first_fragment(self):
        calls = []

        class Response:
            headers = {}

            def __init__(self, status):
                self.status_code = status

            async def aiter_lines(self):
                yield 'data: {"choices":[{"delta":{"content":"hello"}}]}'
                yield 'data: [DONE]'

        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            @asynccontextmanager
            async def stream(self, *args, **kwargs):
                calls.append(1)
                yield Response(429 if len(calls) == 1 else 200)

        with patch("app.groq.httpx.AsyncClient", return_value=Client()), \
             patch("app.groq.asyncio.sleep", new_callable=AsyncMock):
            fragments = [part async for part in self.client.stream_complete("sample", [])]
        self.assertEqual(fragments, ["hello"])
        self.assertEqual(len(calls), 2)

    async def test_interrupted_stream_is_not_retried(self):
        calls = []

        class Response:
            status_code = 200

            async def aiter_lines(self):
                yield 'data: {"choices":[{"delta":{"content":"partial"}}]}'
                raise httpx.ReadError("interrupted")

        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            @asynccontextmanager
            async def stream(self, *args, **kwargs):
                calls.append(1)
                yield Response()

        with patch("app.groq.httpx.AsyncClient", return_value=Client()):
            with self.assertRaises(ModelUnavailable):
                _ = [part async for part in self.client.stream_complete("sample", [])]
        self.assertEqual(len(calls), 1)
