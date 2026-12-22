import json
import unittest
from unittest.mock import AsyncMock, Mock

from app.groq import ModelUnavailable
from app.pipeline import Pipeline
from app.verification import EvidenceVerifier, parse_claims


def claims(*verdicts):
    return json.dumps({"claims": [{"claim": f"claim {i}", "verdict": verdict,
                                   "source_ids": ["S1"] if verdict == "supported" else []}
                                  for i, verdict in enumerate(verdicts)]})


def answer(text, ids=("c1",), status="answered"):
    return json.dumps({"status": status, "source_ids": list(ids), "answer": text})


class ParseTests(unittest.TestCase):
    def test_untrusted_output_is_rejected(self):
        for raw in ("", "text", "[]", "{}", '{"claims": []}', '{"claims": ["x"]}',
                    '{"claims": [{"claim": "x", "verdict": "yes", "source_ids": ["S1"]}]}',
                    '{"claims": [{"claim": "x", "verdict": "supported", "source_ids": []}]}',
                    '{"claims": [{"claim": "x", "verdict": "supported", "source_ids": ["S9"]}]}', None):
            self.assertIsNone(parse_claims(raw, {"S1"}), raw)
        self.assertEqual(len(parse_claims(claims("supported", "unclear"), {"S1"})), 2)


class VerifiedPipelineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pipeline = Pipeline()
        self.pipeline.config.update(expand_page_context=False, rerank_enabled=False)
        self.pipeline.verification = {"enabled": True, "max_regenerations": 1, "judge_attempts": 2}
        self.pipeline.local.embed = Mock(return_value=[[0.1]])
        self.pipeline.repo.retrieve = Mock(return_value=[
            {"id": "c1", "document_id": "d", "name": "a.pdf", "page": 1, "content": "The period is 24 months."},
            {"id": "c2", "document_id": "d", "name": "a.pdf", "page": 2, "content": "Uncited passage."}])
        self.deltas = []

    async def ask(self, *outputs):
        self.llm = AsyncMock(side_effect=outputs)
        self.pipeline.llm.complete = self.llm

        async def on_delta(text):
            self.deltas.append(text)
        return await self.pipeline.query("How long?", "trace", on_delta=on_delta)

    async def test_supported_answer_is_sent_after_the_check(self):
        result = await self.ask(answer("24 months."), claims("supported"))
        self.assertEqual((result.status, self.deltas), ("answered", ["24 months."]))
        judged = json.loads(self.llm.await_args_list[1].args[1][1]["content"])
        self.assertEqual([item["text"] for item in judged["context"]], ["The period is 24 months."])

    async def test_unsupported_answer_is_rewritten_and_checked_again(self):
        result = await self.ask(answer("24 months, renewable."), claims("supported", "unsupported"),
                                answer("24 months."), claims("supported"))
        self.assertEqual((result.answer, self.deltas), ("24 months.", ["24 months."]))
        feedback = json.loads(self.llm.await_args_list[2].args[1][-1]["content"])
        self.assertEqual(feedback["unsupported_claims"], ["claim 1"])

    async def test_still_unsupported_is_withheld(self):
        for verdict in ("unsupported", "unclear"):
            result = await self.ask(answer("Wrong."), claims(verdict), answer("Wrong again."), claims(verdict))
            self.assertEqual((result.status, result.citations, self.deltas), ("insufficient_evidence", [], []))
            self.assertNotIn("Wrong", result.answer)

    async def test_rewrite_may_decline(self):
        result = await self.ask(answer("Wrong."), claims("unsupported"), answer("", (), "insufficient_evidence"))
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertTrue(result.answer.startswith("Sorry"))

    async def test_refusal_is_vietnamese_by_default(self):
        for question in ("RAG?", "Thời hạn là bao lâu?"):
            self.pipeline.llm.complete = AsyncMock(side_effect=[answer("", (), "insufficient_evidence")])
            result = await self.pipeline.query(question, "trace")
            self.assertTrue(result.answer.startswith("Xin lỗi"), question)

    async def test_invalid_judgement_is_retried_then_fails_closed(self):
        result = await self.ask(answer("24 months."), "broken", claims("supported"))
        self.assertEqual(result.status, "answered")
        self.deltas.clear()
        with self.assertRaises(ModelUnavailable) as caught:
            await self.ask(answer("24 months."), "broken", "broken")
        self.assertEqual((caught.exception.code, self.deltas), ("UPSTREAM_BAD_RESPONSE", []))

    async def test_judge_outage_keeps_its_own_code(self):
        with self.assertRaises(ModelUnavailable) as caught:
            await self.ask(answer("24 months."), ModelUnavailable("", "RATE_LIMITED", 5))
        self.assertEqual((caught.exception.code, self.deltas), ("RATE_LIMITED", []))


if __name__ == "__main__":
    unittest.main()
