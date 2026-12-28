import json
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.config import load_config
from app.groq import GroqClient, ModelUnavailable


def response(status, body=None, headers=None):
    return httpx.Response(status, json=body or {}, headers=headers or {})


class LlmRetryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = GroqClient("example", {
            "groq": {"base_url": "https://example.invalid", "timeout_seconds": 1, "max_retries": 3,
                     "max_wait_seconds": 20, "missing_model_seconds": 3600},
            "models": {"sample": {"id": "sample", "temperature": 0.2, "max_output_tokens": 512}},
        })

    async def call_with(self, responses):
        transport = MagicMock()
        transport.post = AsyncMock(side_effect=responses)
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=transport)
        context.__aexit__ = AsyncMock(return_value=False)
        with patch("app.groq.httpx.AsyncClient", return_value=context), \
             patch("app.groq.asyncio.sleep", new_callable=AsyncMock) as sleep:
            try:
                result = await self.client.complete("sample", [{"role": "user", "content": "hello"}])
                return result, transport.post.await_count, sleep.await_count
            except ModelUnavailable as exc:
                self.error = exc
                return None, transport.post.await_count, sleep.await_count
            finally:
                self.models = [call.kwargs["json"]["model"] for call in self.payloads(transport)]
                self.efforts = [call.kwargs["json"].get("reasoning_effort") for call in self.payloads(transport)]
                self.waited = [call.args[0] for call in sleep.await_args_list]

    @staticmethod
    def payloads(transport):
        return transport.post.await_args_list

    def with_fallback(self):
        self.client.config["models"]["sample"]["fallback_models"] = ["second", "third"]
        return response(200, {"choices": [{"message": {"content": "{}"}}]})

    async def test_daily_quota_moves_to_the_next_model_and_is_remembered(self):
        ok = self.with_fallback()
        empty = response(429, headers={"Retry-After": "864"})
        self.assertEqual((await self.call_with([empty, ok]))[0], "{}")
        self.assertEqual((self.models, self.waited), (["sample", "second"], [0]))
        await self.call_with([ok])
        self.assertEqual(self.models, ["second"])
        with patch("app.groq.time.monotonic", return_value=time.monotonic() + 900):
            await self.call_with([ok])
        self.assertEqual(self.models, ["sample"])

    async def test_all_models_out_of_quota(self):
        self.with_fallback()
        empty = [response(429, headers={"Retry-After": str(wait)}) for wait in (864, 100, 500)]
        self.assertEqual((await self.call_with(empty))[1], 3)
        self.assertEqual((await self.call_with([]))[1], 0)
        self.assertEqual(self.error.code, "RATE_LIMITED")
        self.assertTrue(95 <= self.error.retry_after_seconds <= 100)

    async def test_short_wait_stays_then_moves(self):
        ok = self.with_fallback()
        short = response(429, headers={"Retry-After": "7"})
        await self.call_with([short, ok])
        self.assertEqual((self.models, self.waited), (["sample", "sample"], [7]))
        await self.call_with([response(503), response(503), ok])
        self.assertEqual(self.models, ["sample", "sample", "second"])
        self.assertEqual(self.client.blocked, {})

    async def test_an_urgent_call_moves_at_once_without_blocking_the_model(self):
        ok = self.with_fallback()
        self.client.config["models"]["sample"]["switch_at_once"] = True
        for failure in (response(429, headers={"Retry-After": "7"}), response(503)):
            with self.subTest(status=failure.status_code):
                await self.call_with([failure, ok])
                self.assertEqual((self.models, self.waited), (["sample", "second"], [0]))
                self.assertEqual(self.client.blocked, {})

    async def test_retry_budget_is_shared(self):
        self.with_fallback()
        self.assertEqual((await self.call_with([response(503)] * 4))[1], 4)
        self.assertEqual(self.models, ["sample", "sample", "second", "second"])

    async def test_withdrawn_model(self):
        ok = self.with_fallback()
        await self.call_with([response(404), ok])
        self.assertEqual(self.models, ["sample", "second"])
        self.client.config["models"]["sample"]["fallback_models"] = []
        self.client.blocked.clear()
        for _ in range(2):
            await self.call_with([response(404)])
            self.assertEqual(self.error.code, "MODEL_CONFIGURATION_ERROR")

    async def test_broken_json_is_tried_again(self):
        ok = self.with_fallback()
        broken = response(400, {"error": {"code": "json_validate_failed"}})
        await self.call_with([broken, broken, ok])
        self.assertEqual(self.models, ["sample", "sample", "second"])

    async def test_model_settings_follow_the_model(self):
        ok = self.with_fallback()
        self.client.config["groq"]["model_options"] = {"second": {"reasoning_effort": "none"}}
        self.client.config["models"]["sample"]["reasoning_effort"] = "low"
        await self.call_with([response(404), ok])
        self.assertEqual(self.efforts, ["low", "none"])

    async def test_bad_request_does_not_move(self):
        self.with_fallback()
        for status in (400, 401, 413):
            self.assertEqual((await self.call_with([response(status)]))[1], 1)

    async def test_transient_then_success(self):
        ok = response(200, {"choices": [{"message": {"content": '{"ok":true}'}}]})
        result, calls, waits = await self.call_with([response(429), ok])
        self.assertEqual(result, '{"ok":true}')
        self.assertEqual((calls, waits), (2, 1))

    async def test_retry_budget(self):
        result, calls, waits = await self.call_with([response(503) for _ in range(4)])
        self.assertIsNone(result)
        self.assertEqual((calls, waits), (4, 3))

    async def test_non_transient(self):
        result, calls, waits = await self.call_with([response(400)])
        self.assertIsNone(result)
        self.assertEqual((calls, waits), (1, 0))

    async def test_long_retry_after(self):
        result, calls, waits = await self.call_with([response(429, headers={"Retry-After": "60"})])
        self.assertIsNone(result)
        self.assertEqual((calls, waits), (1, 0))


class AnswerFallbackTests(unittest.IsolatedAsyncioTestCase):
    """The shipped models.yaml: answers continue with the second model when the first is out of quota."""

    MAIN, FALLBACK = "openai/gpt-oss-120b", "qwen/qwen3.8-27b"

    def setUp(self):
        self.client = GroqClient("example", load_config("models.yaml"))
        self.requests = []
        original = httpx.AsyncClient
        clients = patch("app.groq.httpx.AsyncClient",
                        lambda **kwargs: original(transport=httpx.MockTransport(self.reply), **kwargs))
        clients.start()
        self.addCleanup(clients.stop)

    def reply(self, request):
        body = json.loads(request.content)
        self.requests.append((body["model"], body.get("reasoning_effort")))
        if body["model"] == self.MAIN:
            return httpx.Response(429, headers={"Retry-After": "864"})
        if body.get("stream"):
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    async def ask(self, stream):
        if stream:
            return "".join([part async for part in self.client.stream_complete("rag_answer", [])])
        return await self.client.complete("rag_answer", [])

    async def test_answer_moves_to_the_fallback_and_skips_the_empty_model(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.client.blocked.clear()
                self.requests.clear()
                self.assertEqual([await self.ask(stream), await self.ask(stream)], ["ok", "ok"])
                # Reasoning is off for the fallback: it would use up the few output tokens of the free plan.
                self.assertEqual(self.requests, [(self.MAIN, "low"), (self.FALLBACK, "none"), (self.FALLBACK, "none")])


if __name__ == "__main__":
    unittest.main()
