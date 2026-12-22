"""Check verified answers for each language pair with real models. Calls Groq and uses quota.

Paced for an 8,000 token/minute quota, so the run takes several minutes.
"""
import asyncio
import json
import logging
import re
import statistics
import time

from app.config import ROOT
from app.groq import ModelUnavailable
from app.pipeline import Pipeline
from evaluation.phase7_questions import pages_for, questions

SOURCES = {"en": "RAG_module.pdf", "vi": "RAG_module_vi.pdf"}
VIETNAMESE = re.compile(r"[ăâđêôơưạảấầẩậắằẳặẹẻẽếềểệỉịọỏốồổộớờởợụủứừửựỳỵỷỹ]", re.IGNORECASE)
# (question, source it is limited to). The last two have no answer in the documents.
CASES = [("taobao_vi", "vi"), ("taobao_en", "en"), ("lingua_vi", "en"), ("verify_en", "vi"),
         ("flare_mixed", None), ("middle_vi", None)]
UNANSWERABLE = [("price", "en", "What is the monthly price of Groq's 120B model according to these documents?"),
                ("password", "vi", "Tài liệu quy định mật khẩu quản trị mặc định là gì?")]
PAUSE_SECONDS = 40


async def main():
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("app.groq").setLevel(logging.INFO)  # shows output tokens against the 512 limit
    pipeline = Pipeline()
    with pipeline.repo.connect() as conn:
        documents = {row["name"]: row["id"] for row in conn.execute("SELECT id,name FROM documents").fetchall()}
    by_id = {item["id"]: item for item in questions()}
    judged = []
    original = pipeline.verifier.unsupported

    async def recorded(*args):
        judged.append(await original(*args))
        return judged[-1]

    pipeline.verifier.unsupported = recorded
    cases = [(name, by_id[name]["language"], by_id[name]["question"], source, by_id[name]["key"])
             for name, source in CASES] + [(*item, None, None) for item in UNANSWERABLE]
    results = []
    for index, (name, language, question, source, key) in enumerate(cases):
        if index:
            await asyncio.sleep(PAUSE_SECONDS)
        judged.clear()
        filters = {"document_ids": [documents[SOURCES[source]]]} if source else None
        started = time.perf_counter()
        try:
            result = await pipeline.query(question, name, filters)
        except ModelUnavailable as exc:
            results.append({"id": name, "error": exc.code})
            print(results[-1], flush=True)
            continue
        entry = {"id": name, "language": language, "source": source or "any", "status": result.status,
                 "status_correct": (result.status == "answered") == (key is not None),
                 "checks": [len(item) for item in judged], "seconds": round(time.perf_counter() - started, 2),
                 "answer": result.answer}
        if key and result.citations:
            languages = {name: code for code, name in SOURCES.items()}
            entry["page_hit"] = any(item.page in pages_for(key, languages[item.document_name])
                                    for item in result.citations)
            with pipeline.repo.connect() as conn:
                rows = {row["id"]: row for row in conn.execute(
                    "SELECT id,document_id,page,content FROM chunks WHERE id=ANY(%s)",
                    ([item.chunk_id for item in result.citations],)).fetchall()}
            entry["citations_valid"] = all(
                item.chunk_id in rows and rows[item.chunk_id]["page"] == item.page
                and rows[item.chunk_id]["document_id"] == item.document_id
                and item.excerpt in rows[item.chunk_id]["content"] for item in result.citations)
            if language != "mixed":
                entry["answer_language_correct"] = bool(VIETNAMESE.search(result.answer)) == (language == "vi")
        results.append(entry)
        print(json.dumps(entry, ensure_ascii=False), flush=True)
    done = [item for item in results if "error" not in item]

    def rate(field):
        values = [item[field] for item in done if field in item]
        return f"{sum(values)}/{len(values)}"

    report = {"rerank_enabled": pipeline.config["rerank_enabled"], "verification": pipeline.verification,
              "errors": len(results) - len(done), "median_seconds": statistics.median(i["seconds"] for i in done),
              **{field: rate(field) for field in ("status_correct", "page_hit", "citations_valid",
                                                  "answer_language_correct")}, "samples": results}
    (ROOT / "evaluation/phase7_answer_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print({key: value for key, value in report.items() if key != "samples"})


if __name__ == "__main__":
    asyncio.run(main())
