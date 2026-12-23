import json
import unittest
from unittest.mock import AsyncMock, Mock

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


class SourceIdTests(unittest.TestCase):
    def test_copied_source_ids_are_removed(self):
        from app.pipeline import without_ids
        ids = ["a1-b2", "c3-d4"]
        self.assertEqual(without_ids("One [a1-b2, c3-d4]. Two (source_id: c3-d4), [1] and [see] stay.", ids),
                         "One. Two, [1] and [see] stay.")
        self.assertEqual(without_ids("Nothing here.", {}), "Nothing here.")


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
