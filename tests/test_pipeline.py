import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.groq import ModelUnavailable
from app.pipeline import Pipeline


class PipelineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pipeline = Pipeline()
        self.pipeline.config["expand_page_context"] = False
        self.pipeline.config["rerank_enabled"] = False
        self.pipeline.verification = {"enabled": False, "max_regenerations": 1, "judge_attempts": 2}
        self.row = {"id": "chunk-1", "document_id": "doc-1", "name": "sample.pdf",
                    "page": 4, "content": "The warranty period is 24 months."}
        self.pipeline.local.embed = Mock(return_value=[[0.1]])
        self.pipeline.repo.retrieve = Mock(return_value=[self.row])

    async def test_answer_with_source(self):
        self.pipeline.llm.complete = AsyncMock(side_effect=[
            json.dumps({"status": "answered", "answer": "24 months.", "source_ids": ["chunk-1"]}),
        ])
        result = await self.pipeline.query("What is the warranty period?", "trace")
        self.assertEqual(result.status, "answered")
        self.assertEqual(result.citations[0].page, 4)
        self.assertIn(result.citations[0].excerpt, self.row["content"])
        generation = self.pipeline.llm.complete.await_args_list[0].args[1]
        self.assertEqual(json.loads(generation[1]["content"])["question_language"], "en")

    async def test_private_access_defaults_off_and_is_forwarded(self):
        self.pipeline.config["expand_page_context"] = True
        self.pipeline.repo.page_chunks = Mock(return_value=[])
        for kwargs, expected in (({}, False), ({"include_private": True}, True)):
            self.pipeline.llm.complete = AsyncMock(side_effect=["{}"])
            await self.pipeline.query("Question", "trace", **kwargs)
            self.assertIs(self.pipeline.repo.retrieve.call_args.kwargs["include_private"], expected)
            self.assertIs(self.pipeline.repo.page_chunks.call_args.kwargs["include_private"], expected)

    async def test_best_passages_are_kept_before_the_rest_of_their_pages(self):
        def passage(name, page):
            return {"id": name, "document_id": "d", "page": page, "parent_id": None, "content": name.ljust(10, ".")}

        found = [passage("first", 1), passage("second", 2)]
        self.pipeline.config.update(expand_page_context=True, context_top_k=2, context_max_chars=30)
        self.pipeline.repo.page_chunks = Mock(side_effect=lambda row, *_, **__: [
            passage(f"p{row['page']}a", row["page"]), row, passage(f"p{row['page']}b", row["page"])])

        chosen = await self.pipeline.select_context(found)

        # Two passages and one neighbour fit. Each passage stays next to its own page.
        self.assertEqual([row["id"] for row in chosen], ["first", "p1a", "second"])

    async def test_no_sources(self):
        self.pipeline.llm.complete = AsyncMock()
        self.pipeline.repo.retrieve = Mock(return_value=[])
        result = await self.pipeline.query("Question", "trace")
        self.assertEqual(result.status, "insufficient_evidence")
        self.pipeline.llm.complete.assert_not_awaited()

    async def test_unknown_citation(self):
        self.pipeline.llm.complete = AsyncMock(side_effect=[
            '{"status":"answered","answer":"24 months","source_ids":["missing"]}',
        ])
        result = await self.pipeline.query("Question", "trace")
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertEqual(result.citations, [])

    async def test_limited_domains_are_classified_first(self):
        self.pipeline.config["allowed_domains"] = ["warranty"]
        for output in ("not JSON", "[]", '{"intent":"out_of_scope"}', '{"intent":"needs_clarification"}'):
            self.pipeline.llm.complete = AsyncMock(return_value=output)
            result = await self.pipeline.query("Question", "trace")
            self.assertEqual(result.status, "insufficient_evidence")
            self.pipeline.repo.retrieve.assert_not_called()
        self.pipeline.llm.complete = AsyncMock(side_effect=[
            '{"intent":"in_scope"}', '{"status":"answered","answer":"24 months","source_ids":["chunk-1"]}'])
        self.assertEqual((await self.pipeline.query("Question", "trace")).status, "answered")

    async def test_model_failure_propagates(self):
        self.pipeline.llm.complete = AsyncMock(side_effect=ModelUnavailable("unavailable"))
        with self.assertRaises(ModelUnavailable):
            await self.pipeline.query("Question", "trace")


class TwoLanguageSearchTests(unittest.IsolatedAsyncioTestCase):
    """A question that is not in English is also searched for in English."""
    VIETNAMESE = "Thời hạn bảo hành là bao nhiêu?"

    def setUp(self):
        self.pipeline = Pipeline()
        self.pipeline.config.update(expand_page_context=False, rerank_enabled=True, rerank_top_k=20, allowed_domains=[],
                                    translate_question=True, translation_top_k=2, translation_timeout_seconds=1)
        self.pipeline.verification = {"enabled": False, "max_regenerations": 1, "judge_attempts": 2}
        self.pipeline.local.embed = Mock(side_effect=lambda texts: [[float(len(text))] for text in texts])
        self.pipeline.local.reranker = Mock(side_effect=AssertionError("tests must not load a model"))
        self.pipeline.local.scores = Mock(side_effect=lambda pairs: [0.5] * len(pairs))
        self.found = {self.VIETNAMESE: ["vi-1", "both", "vi-3"], "What is the warranty period?": ["both", "en-2", "en-3"]}
        self.pipeline.repo.retrieve = Mock(side_effect=lambda question, *_, **__: [
            {"id": name, "document_id": "d", "name": "a.pdf", "page": 1, "content": name}
            for name in self.found.get(question, ["other"])])
        self.translation = AsyncMock(return_value=" What is the warranty period?\n")
        self.prompts = []

        async def complete(alias, messages, **options):
            if alias == "query_translation":
                return await self.translation(messages, **options)
            self.prompts.append(json.loads(messages[1]["content"]))
            return "{}"

        self.pipeline.llm.complete = complete

    def searched(self):
        return [call.args[0] for call in self.pipeline.repo.retrieve.call_args_list]

    async def test_each_language_gets_its_own_places(self):
        await self.pipeline.query(self.VIETNAMESE, "trace")

        self.assertEqual(self.searched(), [self.VIETNAMESE, "What is the warranty period?"])
        # Each passage is judged with the question that found it.
        self.assertEqual(self.pipeline.local.scores.call_args.args[0], [
            (self.VIETNAMESE, "vi-1"), (self.VIETNAMESE, "both"),
            ("What is the warranty period?", "both"), ("What is the warranty period?", "en-2")])
        self.assertEqual([call.args[2]["rerank_top_k"] for call in self.pipeline.repo.retrieve.call_args_list], [2, 2])
        self.assertEqual([call.args[1] for call in self.pipeline.repo.retrieve.call_args_list],
                         [[float(len(text))] for text in self.searched()])

    async def test_the_answer_uses_the_original_question(self):
        await self.pipeline.query(self.VIETNAMESE, "trace")
        self.assertEqual(self.prompts[0]["question"], self.VIETNAMESE)
        self.assertEqual(self.prompts[0]["question_language"], "vi")

    async def test_both_searches_keep_the_filters_and_the_private_access(self):
        filters = {"document_ids": ["d"]}
        for allowed in (False, True):
            self.pipeline.repo.retrieve.reset_mock()
            await self.pipeline.query(self.VIETNAMESE, "trace", filters, include_private=allowed)
            calls = self.pipeline.repo.retrieve.call_args_list
            self.assertEqual([call.args[3] for call in calls], [filters, filters])
            self.assertEqual([call.kwargs["include_private"] for call in calls], [allowed, allowed])

    async def test_no_translation_when_it_cannot_help(self):
        for question, changes in (("What is the warranty period?", {}), (self.VIETNAMESE, {"translate_question": False}),
                                  (self.VIETNAMESE, {"rerank_enabled": False})):
            with self.subTest(question=question, changes=changes):
                self.pipeline.repo.retrieve.reset_mock()
                with patch.dict(self.pipeline.config, changes):
                    await self.pipeline.query(question, "trace")
                self.translation.assert_not_awaited()
                self.assertEqual(self.searched(), [question])
                self.assertEqual(self.pipeline.repo.retrieve.call_args.args[2]["rerank_top_k"], 20)

    async def test_a_question_in_an_unclear_language_is_translated(self):
        await self.pipeline.query("FLARE retrieval?", "trace")
        self.assertEqual(self.searched(), ["FLARE retrieval?", "What is the warranty period?"])

    async def test_a_failed_translation_falls_back_to_the_usual_search(self):
        async def slow(*_, **__):
            await asyncio.sleep(5)

        self.pipeline.config["translation_timeout_seconds"] = 0.01
        for outcome in ({"side_effect": ModelUnavailable("out", "RATE_LIMITED")}, {"side_effect": slow},
                        {"return_value": "  "}, {"return_value": None}, {"return_value": self.VIETNAMESE}):
            with self.subTest(outcome=outcome):
                self.pipeline.repo.retrieve.reset_mock()
                self.translation = AsyncMock(**outcome)
                await self.pipeline.query(self.VIETNAMESE, "trace")
                self.assertEqual(self.searched(), [self.VIETNAMESE])
                self.assertEqual(self.pipeline.repo.retrieve.call_args.args[2]["rerank_top_k"], 20)

    async def test_the_log_of_a_failure_has_the_reason_and_not_the_question(self):
        self.translation = AsyncMock(side_effect=ModelUnavailable("out", "RATE_LIMITED"))
        with self.assertLogs("app.pipeline", "WARNING") as logs:
            await self.pipeline.query(self.VIETNAMESE, "trace")
        self.assertIn("RATE_LIMITED", logs.output[0])
        self.assertNotIn("bảo hành", "".join(logs.output))


class SourceIdTests(unittest.TestCase):
    def test_copied_source_ids_are_removed(self):
        from app.pipeline import without_ids
        ids = ["a1-b2", "c3-d4"]
        self.assertEqual(without_ids("One [a1-b2, c3-d4]. Two (source_id: c3-d4), [1] and [see] stay.", ids),
                         "One. Two, [1] and [see] stay.")
        self.assertEqual(without_ids("Nothing here.", {}), "Nothing here.")


class LineBreakTests(unittest.TestCase):
    def test_line_breaks_escaped_twice_become_line_breaks(self):
        # Seen in production: the model wrote \\n in its JSON, so readers saw the characters.
        output = r'{"status":"answered","source_ids":["a"],"answer":"One.\\n\\nTwo:\\n- item\\n\\nđuôi\\nĐầu"}'
        self.assertEqual(Pipeline.parse_answer(output, {"a": {}})[0], "One.\n\nTwo:\n- item\n\nđuôi\nĐầu")

    def test_other_backslashes_stay(self):
        from app.pipeline import real_line_breaks
        for text in (r"Use $\nabla f$ and $a \neq b$.", r"Open C:\new.", r"The character `\n` ends a line.",
                     r'print("\n")', "```\nprint('One.\\nTwo.')\n```"):
            with self.subTest(text=text):
                self.assertEqual(real_line_breaks(text), text)


class KeepLexicalTests(unittest.TestCase):
    def test_keyword_matches_get_a_place_without_growing_the_list(self):
        from app.retrieval import keep_lexical
        config = {"rerank_enabled": True, "rerank_top_k": 3, "rerank_lexical_slots": 2}
        ids = ["a", "b", "c", "d", "e"]
        self.assertEqual(keep_lexical(ids, ["e", "a"], config), ["a", "b", "e", "c", "d"])
        self.assertEqual(keep_lexical(ids, ["d", "e"], config), ["a", "d", "e", "b", "c"])
        self.assertEqual(keep_lexical(ids, ["e"], {**config, "rerank_enabled": False}), ids)
        self.assertEqual(keep_lexical([], [], config), [])


if __name__ == "__main__":
    unittest.main()
