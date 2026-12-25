from concurrent.futures import ThreadPoolExecutor
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy

from app.retrieval import LocalModels

CONFIG = {"embedding_model": "e", "embedding_dimensions": 2, "embedding_batch_size": 2, "rerank_enabled": True,
          "reranker_model": "r"}


class LocalModelTests(unittest.TestCase):
    def test_models_load_once_and_are_never_used_in_parallel(self):
        created, active, overlaps = [], [], []

        class Model:
            def __init__(self, name, **kwargs):
                time.sleep(0.02)
                created.append(name)

            def use(self, count):
                active.append(threading.get_ident())
                overlaps.append(len(active))
                time.sleep(0.002)
                active.pop()
                return numpy.ones(count)

            def encode(self, texts, **kwargs):
                return numpy.ones((len(self.use(len(texts))), 2))

            def predict(self, pairs, **kwargs):
                return self.use(len(pairs))

        library = SimpleNamespace(SentenceTransformer=Model, CrossEncoder=Model)
        with patch.dict(sys.modules, sentence_transformers=library), patch.object(LocalModels, "loaded", {}):
            def work(index):
                models = LocalModels(CONFIG)  # Ingestion and queries use separate instances.
                if index % 2:
                    return len(models.rerank("q", [{"content": "a"}, {"content": "b"}]))
                return len(models.embed(["a", "b", "c"]))

            with ThreadPoolExecutor(8) as pool:
                self.assertEqual(list(pool.map(work, range(16))), [3, 2] * 8)
        self.assertEqual(sorted(created), ["e", "r"])
        self.assertEqual(max(overlaps), 1)

    def test_a_passage_found_by_two_questions_keeps_its_best_score(self):
        scores = {("vi", "a"): 0.2, ("vi", "b"): 0.6, ("en", "a"): 0.9, ("en", "c"): 0.1}
        models = LocalModels(CONFIG)
        models.scores = lambda pairs: [scores[pair] for pair in pairs]
        a, b, c = ({"id": name, "content": name} for name in "abc")
        self.assertEqual(models.rerank_searches([("vi", [a, b]), ("en", [a, c])]), [a, b, c])


if __name__ == "__main__":
    unittest.main()
