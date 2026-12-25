import math
import re
import threading
from collections import Counter


def terms(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold(), flags=re.UNICODE)


def source_excerpt(text: str, question: str, answer: str, limit: int = 400) -> str:
    """Select a verbatim source sentence with overlap with the question and answer."""
    if len(text) <= limit:
        return text
    query_terms = set(terms(question)) | set(terms(answer))
    spans = list(re.finditer(r"[^.!?\n]+(?:[.!?]|$)", text))
    if not spans:
        return text[:limit]
    best = max(spans, key=lambda span: len(set(terms(span.group())) & query_terms))
    start = max(0, min(best.start(), len(text) - limit))
    return text[start:start + limit]


def bm25(question: str, texts: list[str], k1: float = 1.2, b: float = 0.75) -> list[float]:
    """BM25 baseline for a small public corpus."""
    if not texts:
        return []
    counts = [Counter(terms(text)) for text in texts]
    lengths = [sum(count.values()) for count in counts]
    average = sum(lengths) / len(lengths) or 1
    query = set(terms(question))
    frequencies = {term: sum(term in count for count in counts) for term in query}
    scores = []
    for count, length in zip(counts, lengths):
        score = 0.0
        for term in query:
            tf = count[term]
            if tf:
                df = frequencies[term]
                idf = math.log(1 + (len(counts) - df + 0.5) / (df + 0.5))
                score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / average))
        scores.append(score)
    return scores


def reciprocal_rank_fusion(lists: list[list[str]], constant: int = 60,
                           weights: list[float] | None = None) -> list[str]:
    if weights is None:
        weights = [1.0] * len(lists)
    if len(weights) != len(lists) or any(weight < 0 for weight in weights):
        raise ValueError("Trọng số phải không âm và khớp số danh sách")
    scores: dict[str, float] = {}
    for ranked, weight in zip(lists, weights):
        if weight == 0:
            continue
        for rank, item in enumerate(ranked, 1):
            scores[item] = scores.get(item, 0.0) + weight / (constant + rank)
    return sorted(scores, key=lambda item: (-scores[item], item))


def keep_lexical(ids: list[str], lexical: list[str], config: dict) -> list[str]:
    """Give the best keyword matches a place among the passages the reranker reads.

    The fusion trusts meaning far more than keywords, which can push the only passage with a rare name out of reach.
    """
    slots = config.get("rerank_lexical_slots", 0) if config.get("rerank_enabled") else 0
    size = config.get("rerank_top_k", 0)
    missing = [item for item in lexical[:slots] if item not in ids[:size]]
    if not missing:
        return ids
    head = ids[:size - len(missing)]
    return head + missing + [item for item in ids[len(head):] if item not in missing]


class LocalModels:
    """Embedding and reranking on this machine.

    Every instance shares the loaded models: each takes about 2.3 GB. One lock covers loading and use, because
    loading twice at once corrupts a model and the GPU backend of macOS is not safe across threads.
    """
    loaded: dict = {}
    lock = threading.Lock()

    def __init__(self, config: dict):
        self.config = config

    def encoder(self):
        key = ("embedding", self.config["embedding_model"], self.config.get("embedding_revision"))
        if key not in self.loaded:
            from sentence_transformers import SentenceTransformer
            self.loaded[key] = SentenceTransformer(key[1], revision=key[2])
        return self.loaded[key]

    def reranker(self):
        key = ("reranker", self.config["reranker_model"], self.config.get("reranker_revision"))
        if key not in self.loaded:
            import torch
            from sentence_transformers import CrossEncoder
            # Half precision is about a quarter faster on a GPU and is slow or unsupported on a CPU.
            gpu = torch.cuda.is_available() or torch.backends.mps.is_available()
            self.loaded[key] = CrossEncoder(key[1], revision=key[2],
                                            model_kwargs={"torch_dtype": torch.float16} if gpu else None)
        return self.loaded[key]

    def preload(self) -> None:
        self.embed(["warm up"])
        if self.config["rerank_enabled"]:
            self.rerank("warm up", [{"content": "warm up"}])

    def embed(self, texts: list[str]) -> list[list[float]]:
        size, vectors = self.config["embedding_batch_size"], []
        for start in range(0, len(texts), size):
            with self.lock:  # Released between batches so questions are answered during a long ingestion.
                vectors += self.encoder().encode(texts[start:start + size], batch_size=size, normalize_embeddings=True,
                                                 show_progress_bar=False).tolist()
        if any(len(vector) != self.config["embedding_dimensions"] for vector in vectors):
            raise ValueError("Chiều vector không khớp cấu hình")
        return vectors

    def scores(self, pairs: list[tuple[str, str]]) -> list[float]:
        """Return how well each passage answers its question."""
        with self.lock:
            return [float(score) for score in self.reranker().predict(pairs, show_progress_bar=False)]

    def rerank(self, question: str, rows: list[dict]) -> list[dict]:
        scores = self.scores([(question, row["content"]) for row in rows])
        return [row for _, row in sorted(zip(scores, rows), key=lambda pair: -pair[0])]

    def rerank_searches(self, searches: list[tuple[str, list[dict]]]) -> list[dict]:
        """Rank the passages of several questions together, each by the question that found it."""
        found = [(question, row) for question, rows in searches for row in rows]
        best = {}
        for score, (_, row) in zip(self.scores([(question, row["content"]) for question, row in found]), found):
            if row["id"] not in best or score > best[row["id"]][0]:
                best[row["id"]] = (score, row)
        return [row for _, row in sorted(best.values(), key=lambda pair: -pair[0])]
