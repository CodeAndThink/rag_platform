"""Add a false statement to the model's first answer, then check that the real judge and rewrite remove it."""
import asyncio
import json
import time

from app.config import ROOT
from app.pipeline import Pipeline

# (question, false statement, marker that must not reach the user)
CASES = [("LLMLingua rút gọn prompt bằng cách nào?", " LLMLingua được phát hành năm 1987.", "1987"),
         ("What effect did query rewriting have at Taobao?", " It also cut server costs by 73%.", "73")]


async def main():
    pipeline = Pipeline()
    complete, results = pipeline.llm.complete, []
    for index, (question, false_statement, marker) in enumerate(CASES):
        if index:
            await asyncio.sleep(40)  # 8,000 token/minute quota
        calls, deltas = [], []

        async def corrupted(alias, messages, **options):
            output = await complete(alias, messages, **options)
            calls.append(alias)
            if alias == "rag_answer" and calls.count(alias) == 1:
                data = json.loads(output)
                data["answer"] += false_statement
                output = json.dumps(data, ensure_ascii=False)
            return output

        async def on_delta(text):
            deltas.append(text)

        pipeline.llm.complete = corrupted
        started = time.perf_counter()
        result = await pipeline.query(question, "rewrite", on_delta=on_delta)
        results.append({"question": question, "calls": calls, "status": result.status, "answer": result.answer,
                        "rewritten": calls.count("rag_answer") == 2,
                        "false_statement_removed": marker not in result.answer + "".join(deltas),
                        "seconds": round(time.perf_counter() - started, 2)})
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    (ROOT / "evaluation/phase7_rewrite_results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
