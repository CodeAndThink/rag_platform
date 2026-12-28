"""Measure whether translated questions find the right passage, to decide whether a model may translate them.

The 24 Vietnamese held-out questions are searched as the API does, in memory and without a database. Each corpus is one
sample PDF together with a Vietnamese PDF about another subject, which competes for the places.
1. Translate, one Groq request for each question. Results go to evaluation/translations__MODEL.json:
   python -m evaluation.with_model MODEL_ID evaluation.check_translation translate [REQUESTS_PER_MINUTE]
2. Search with every saved translation, the original question alone and the English question written by hand:
   python -m evaluation.check_translation search OTHER_VIETNAMESE.pdf
"""
import asyncio
import json
import re
import statistics
import sys
import time
from pathlib import Path

from app.config import ROOT
from app.ingest import parse, split_text
from app.pipeline import Pipeline
from app.retrieval import bm25, keep_lexical, reciprocal_rank_fusion
from evaluation.rerank_questions import held_out, normal

FOLDER = ROOT / "evaluation"
SAMPLES = {"en": "RAG_module.pdf", "vi": "RAG_module_vi.pdf"}


def vietnamese() -> list[dict]:
    return [item for item in held_out() if item["language"] == "vi"]


async def translate(per_minute: float) -> None:
    pipeline, output = Pipeline(), {}
    for number, item in enumerate(vietnamese()):
        if number:
            await asyncio.sleep(60 / per_minute + 1)
        started = time.perf_counter()
        text = await pipeline.llm.complete("query_translation", [
            {"role": "system", "content": pipeline.prompt("query_translation")},
            {"role": "user", "content": item["question"]}], json_mode=False)
        output[item["key"]] = {"english": " ".join((text or "").split()),
                               "seconds": round(time.perf_counter() - started, 2)}
        print(item["key"], output[item["key"]], flush=True)
        (FOLDER / "translations.json").write_text(json.dumps(output, ensure_ascii=False, indent=1), encoding="utf-8")


class Corpus:
    """The search of app.storage over passages in memory, with exact instead of approximate vector search."""

    def __init__(self, pipeline: Pipeline, paths: list[Path]):
        config = pipeline.config
        self.rows = [{"id": f"{path.name}:{page}:{number}", "name": path.name, "page": page, "content": text}
                     for path in paths for page, content in parse(path)
                     for number, text in enumerate(split_text(content, config["chunk_chars"], config["overlap_chars"]))]
        self.vectors = pipeline.local.embed([row["content"] for row in self.rows])

    def retrieve(self, question, vector, config, filters=None, include_private=False) -> list[dict]:
        def best(scores, size):
            return [self.rows[i]["id"] for i in sorted(range(len(scores)), key=lambda i: -scores[i])[:size]]

        near = best([sum(a * b for a, b in zip(vector, other)) for other in self.vectors], config["dense_top_k"])
        scores = bm25(question, [row["content"] for row in self.rows])
        words = best(scores, min(config["bm25_top_k"], sum(score > 0 for score in scores)))
        ids = reciprocal_rank_fusion([near, words], config["rrf_constant"], config["rrf_weights"])
        by_id = {row["id"]: row for row in self.rows}
        return [by_id[item] for item in keep_lexical(ids, words, config)]


async def search(other: Path) -> None:
    pipeline, items = Pipeline(), vietnamese()
    english = {item["key"]: item["question"] for item in held_out() if item["language"] == "en"}
    ways = {"original": {}, "handwritten": english}
    seconds = {}
    for path in sorted(FOLDER.glob("translations__*.json")):
        saved, label = json.loads(path.read_text(encoding="utf-8")), path.stem.split("__")[1]
        if len(saved) != len(items):
            raise SystemExit(f"{path.name}: {len(saved)}/{len(items)} questions translated")
        ways[label] = {key: value["english"] for key, value in saved.items()}
        seconds[label] = statistics.median(value["seconds"] for value in saved.values())
    report = {"median_translation_seconds": seconds, "corpora": {}}
    for language, name in SAMPLES.items():
        corpus = Corpus(pipeline, [ROOT / "data/raw/evaluation" / name, other])
        pipeline.repo.retrieve = corpus.retrieve
        sample = [row for row in corpus.rows if row["name"] == name]
        result = report["corpora"][name] = {"passages": len(sample), "other_passages": len(corpus.rows) - len(sample)}

        def right(item, row):
            return row["name"] == name and bool(re.search(item["patterns"][language], normal(row["content"])))

        for item in items:
            if not any(right(item, row) for row in sample):
                raise SystemExit(f"{item['key']}: no passage of {name} contains the answer")
        for way, texts in ways.items():
            async def in_english(question, texts=texts):
                return texts.get(next(item["key"] for item in items if item["question"] == question))

            pipeline.in_english = in_english
            # Without a translation the API reads rerank_top_k passages of the original question.
            ranks = {}
            for item in items:
                hits = [right(item, row) for row in await pipeline.search(item["question"], "vi", None, False)]
                ranks[item["key"]] = hits.index(True) + 1 if any(hits) else None
            result[way] = {"top5": sum(rank is not None and rank <= 5 for rank in ranks.values()),
                           "first": sum(rank == 1 for rank in ranks.values()),
                           "missed": {key: rank for key, rank in ranks.items() if rank is None or rank > 5}}
            print(name, way, json.dumps(result[way]), flush=True)
    (FOLDER / "translation_results.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:2] == ["translate"]:
        asyncio.run(translate(float(sys.argv[2]) if len(sys.argv) > 2 else 20))
    elif sys.argv[1:2] == ["search"] and len(sys.argv) == 3:
        asyncio.run(search(Path(sys.argv[2])))
    else:
        raise SystemExit(__doc__)
