import json
import unittest
from unittest.mock import patch

import httpx

from app.config import load_config
from app.groq import GroqClient


class TranslationFallbackTests(unittest.IsolatedAsyncioTestCase):
    """The shipped models.yaml: a translation moves on at once, and uses the answer's fallback model last."""

    async def test_order_of_the_models(self):
        order = ["openai/gpt-oss-20b", "openai/gpt-oss-safeguard-20b", "qwen/qwen3.8-27b"]
        original = httpx.AsyncClient
        for working in order:
            asked = []

            def reply(request):
                asked.append(json.loads(request.content)["model"])
                if asked[-1] != working:
                    return httpx.Response(429, headers={"Retry-After": "7"})
                return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

            with self.subTest(working=working), \
                 patch("app.groq.httpx.AsyncClient",
                       lambda **kwargs: original(transport=httpx.MockTransport(reply), **kwargs)):
                client = GroqClient("example", load_config("models.yaml"))
                self.assertEqual(await client.complete("query_translation", [], json_mode=False), "ok")
                self.assertEqual(asked, order[:order.index(working) + 1])


if __name__ == "__main__":
    unittest.main()
