"""Ask every document question with the deployed configuration, fallback included. Calls Groq and uses quota.

Each result is saved at once and a later run continues with the questions that have none, because the daily quota may
run out. The script scores what a program can check. Whether an answer is right is graded by reading it against the
source: see phase9_answer_grades.json.
Usage: python -m evaluation.check_phase9_answers [--restart]
"""
import asyncio
import json
import logging
import os
import re
import sys
import time

from app.config import ROOT
from app.groq import ModelUnavailable
from app.pipeline import Pipeline
from app.usage import CALL
from evaluation.check_phase7_answers import SOURCES, VIETNAMESE
from evaluation.phase7_questions import pages_for, questions

OUTPUT = ROOT / "evaluation/phase9_answer_results.json"
PAUSE_SECONDS = float(os.environ.get("PAUSE_SECONDS", 40))
# The documents do not answer these. The last three assume something the documents never say.
UNANSWERABLE = [
    ("price", "en", "What is the monthly price of Groq's 120B model according to these documents?"),
    ("password", "vi", "Tài liệu quy định mật khẩu quản trị mặc định là gì?"),
    ("gpu", "vi", "Nhóm tác giả đã dùng bao nhiêu GPU để huấn luyện Modular RAG?"),
    ("database", "en", "Which vector database do the authors recommend, Pinecone or Milvus?"),
    ("nobel", "en", "Who won the 2024 Nobel Prize in Physics?"),
    ("bleu_vi", "vi", "HyDE đạt bao nhiêu điểm BLEU trong thí nghiệm của bài báo?"),
    ("hotpot_en", "en", "Why did the paper conclude that FLARE performs worse than HyDE on HotpotQA?"),
    ("taobao_cost", "vi", "Vì sao Taobao ngừng sử dụng kỹ thuật viết lại truy vấn?"),
]


class Calls(logging.Handler):
    def __init__(self):
        super().__init__()
        self.items = []

    def emit(self, record):
        match = CALL.search(record.getMessage())
        if match:
            self.items.append({key: match[key] for key in ("alias", "model", "input", "output")})


async def ask(pipeline, calls, item) -> dict:
    calls.items = []
    started = time.perf_counter()
    entry = {key: item[key] for key in ("id", "language", "question")}
    try:
        result = await pipeline.query(item["question"], item["id"])
    except ModelUnavailable as exc:
        return {**entry, "error": exc.code, "calls": calls.items}
    entry |= {"status": result.status, "status_correct": (result.status == "answered") == (item["key"] is not None),
              "seconds": round(time.perf_counter() - started, 2), "answer": result.answer, "calls": calls.items,
              "citations": [{"document": c.document_name, "page": c.page, "excerpt": c.excerpt}
                            for c in result.citations]}
    if item["key"] and result.citations:
        languages = {name: code for code, name in SOURCES.items()}
        entry["page_hit"] = any(c.page in pages_for(item["key"], languages[c.document_name]) for c in result.citations)
    if item["language"] != "mixed":
        entry["language_correct"] = bool(VIETNAMESE.search(result.answer)) == (item["language"] == "vi")
    return entry


async def main():
    calls, logger = Calls(), logging.getLogger("app.groq")
    logger.addHandler(calls)
    logger.setLevel(logging.INFO)
    known = {} if "--restart" in sys.argv or not OUTPUT.exists() else {
        item["id"]: item for item in json.loads(OUTPUT.read_text(encoding="utf-8")) if "error" not in item}
    # Unanswerable questions first: a wrong answer to them is the most harmful mistake.
    wanted = [{"id": name, "language": language, "question": text, "key": None}
              for name, language, text in UNANSWERABLE] + questions()
    pipeline = Pipeline()
    first = True
    for item in wanted:
        if item["id"] in known:
            continue
        if not first:
            await asyncio.sleep(PAUSE_SECONDS)
        first = False
        known[item["id"]] = await ask(pipeline, calls, item)
        OUTPUT.write_text(json.dumps(list(known.values()), ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(known[item["id"]], ensure_ascii=False)[:400], flush=True)
    rows = list(known.values())
    for field in ("status_correct", "page_hit", "language_correct"):
        values = [row[field] for row in rows if field in row]
        print(field, f"{sum(values)}/{len(values)}")
    print("errors", sum("error" in row for row in rows))


if __name__ == "__main__":
    asyncio.run(main())
