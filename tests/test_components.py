import tempfile
import unittest
from pathlib import Path

from app.ingest import parse, split_text
from app.chunking import parent_child_chunks
from app.retrieval import bm25, reciprocal_rank_fusion, source_excerpt, terms


class IngestionTests(unittest.TestCase):
    def test_parent_child_preserves_headings_and_source(self):
        text = "# Warranty\n" + "A" * 25 + "\n## Terms\n" + "B" * 12
        parents = parent_child_chunks(text, 24, 12, 3)
        self.assertEqual(parents[0]["heading"], "Warranty")
        self.assertEqual(parents[-1]["heading"], "Terms")
        for parent in parents:
            self.assertIn(parent["content"], text)
            for child in parent["children"]:
                self.assertIn(child, parent["content"])
                self.assertLessEqual(len(child), 12)

    def test_heading_in_code_fence_is_not_a_section(self):
        text = "# Example\n```\n# code\n```\nend"
        parents = parent_child_chunks(text, 100, 50, 5)
        self.assertEqual(len(parents), 1)
        self.assertEqual(parents[0]["heading"], "Example")

    def test_invalid_parent_size(self):
        with self.assertRaises(ValueError):
            parent_child_chunks("text", 5, 10, 1)

    def test_page_strategy_keeps_headings_in_source(self):
        text = "# First\nOne.\n# Second\nTwo."
        parents = parent_child_chunks(text, 100, 50, 5, "page")
        self.assertEqual(len(parents), 1)
        self.assertEqual(parents[0]["content"], text)

    def test_markdown_preserves_content(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.md"
            content = "# Quy định\n\nThời hạn là 30 ngày."
            path.write_text(content, encoding="utf-8")
            self.assertEqual(parse(path), [(None, content)])

    def test_chunk_overlap(self):
        chunks = split_text("abcdefghijk", 5, 2)
        self.assertEqual(chunks, ["abcde", "defgh", "ghijk"])
        self.assertTrue(all(len(chunk) <= 5 for chunk in chunks))

    def test_split_prefers_the_end_of_a_paragraph(self):
        text = "First one. Still first.\n\nSecond starts. It goes on for a while."
        self.assertEqual(split_text(text, 45, 0)[0], "First one. Still first.\n\n")

    def test_split_uses_the_end_of_a_sentence_in_a_long_paragraph(self):
        text = "Bảo hành là 24 tháng. Phí giao hàng được tính riêng theo khu vực."
        self.assertEqual(split_text(text, 40, 0)[0], "Bảo hành là 24 tháng. ")

    def test_split_uses_the_end_of_a_line_without_punctuation(self):
        text = "- alpha beta\n- gamma delta\n- epsilon zeta"
        self.assertEqual(split_text(text, 30, 0), ["- alpha beta\n- gamma delta\n", "- epsilon zeta"])

    def test_split_keeps_words_whole(self):
        text = "alpha beta gamma delta epsilon"
        self.assertEqual(split_text(text, 13, 0), ["alpha beta ", "gamma delta ", "epsilon"])

    def test_split_keeps_table_rows_whole(self):
        rows = [f"| Item {n}. Note | {n}00 |\n" for n in range(1, 7)]
        text = "| Name | Price |\n|---|---|\n" + "".join(rows)
        chunks = split_text(text, 80, 30)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            for line in chunk.splitlines(keepends=True):
                self.assertIn(line, text.splitlines(keepends=True))

    def test_split_does_not_separate_a_table_header_from_its_first_row(self):
        text = "Intro text here.\n| A | B |\n|---|---|\n| long cell | value |\n"
        self.assertEqual(split_text(text, 40, 0)[0], "Intro text here.\n")

    def test_split_does_not_leave_a_heading_at_the_end(self):
        text = "Some opening words.\n\n## Terms\n\nThe terms are listed here."
        self.assertEqual(split_text(text, 35, 0)[0], "Some opening words.\n\n")

    def test_split_does_not_separate_a_list_number_from_its_text(self):
        text = "Opening words here.\n1. First item is long"
        self.assertEqual(split_text(text, 25, 0)[0], "Opening words here.\n")

    def test_overlap_starts_at_a_sentence(self):
        text = "One is here now. Two is here. Three is here. Four is here."
        self.assertEqual(split_text(text, 45, 20)[1], "Three is here. Four is here.")

    def test_overlap_starts_at_a_word_in_a_long_sentence(self):
        text = "alpha beta gamma delta epsilon"
        self.assertEqual(split_text(text, 18, 8), ["alpha beta gamma ", "gamma delta ", "delta epsilon"])

    def test_split_without_overlap_loses_nothing(self):
        text = "# Title\n\nOne. Two!\r\n\r\n| a | b |\n|---|---|\n| 1 | 2 |\n\n" + "x" * 50 + "\nend of it"
        for size in range(1, 70):
            chunks = split_text(text, size, 0)
            self.assertEqual("".join("".join(chunks).split()), "".join(text.split()))
            self.assertTrue(all(len(chunk) <= size for chunk in chunks))

    def test_split_with_overlap_covers_the_source(self):
        # Unique letters, so that each passage is found at its own place in the source.
        letters = iter(chr(code) for code in range(0x4E00, 0x4F00))
        layout = "x x. x x x.\n\n| x | x |\n|-|-|\n| x | x |\n" + "x" * 40 + " x."
        text = "".join(next(letters) if char == "x" else char for char in layout)
        for size in range(8, 60):
            for overlap in range(size):
                covered = 0
                for chunk in split_text(text, size, overlap):
                    start = text.find(chunk, max(0, covered - overlap))
                    self.assertGreaterEqual(start, 0)
                    self.assertEqual(text[covered:start].strip(), "")
                    self.assertLessEqual(len(chunk), size)
                    covered = max(covered, start + len(chunk))
                self.assertEqual(text[covered:].strip(), "")

    def test_invalid_overlap(self):
        with self.assertRaises(ValueError):
            split_text("abc", 5, 5)


class RetrievalTests(unittest.TestCase):
    def test_unicode_terms(self):
        self.assertEqual(terms("Bảo hành 24 tháng"), ["bảo", "hành", "24", "tháng"])

    def test_bm25_prefers_matching_document(self):
        scores = bm25("warranty period", ["Warranty period is 24 months", "Delivery fee applies"])
        self.assertGreater(scores[0], scores[1])
        self.assertEqual(scores[1], 0)

    def test_bm25_empty_corpus(self):
        self.assertEqual(bm25("question", []), [])

    def test_weighted_fusion(self):
        ranked = reciprocal_rank_fusion([["a", "b"], ["b", "c"]], 60, [4, 1])
        self.assertEqual(ranked[0], "b")
        self.assertEqual(set(ranked), {"a", "b", "c"})

    def test_zero_weight(self):
        self.assertEqual(reciprocal_rank_fusion([["a"], ["b"]], 60, [1, 0]), ["a"])

    def test_invalid_weights(self):
        with self.assertRaises(ValueError):
            reciprocal_rank_fusion([["a"]], 60, [1, 2])

    def test_excerpt_is_verbatim(self):
        text = "Introduction. " * 40 + "The warranty period is 24 months. " + "Other content. " * 40
        excerpt = source_excerpt(text, "What is the warranty period?", "24 months", 100)
        self.assertIn(excerpt, text)
        self.assertIn("warranty period", excerpt)
        self.assertLessEqual(len(excerpt), 100)


if __name__ == "__main__":
    unittest.main()
