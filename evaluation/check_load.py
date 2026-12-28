"""Measure latency and throughput with concurrent users on a real HTTP server.

Embedding, reranking and PostgreSQL are real. Groq is replaced by a stub that waits as long as the real calls took,
so the result shows the capacity of this server and not the quota of the account. The database is only read.
Usage: python -m evaluation.check_load [--no-rerank] [LEVEL ...]
"""
import asyncio
import json
import math
import os
import socket
import statistics
import subprocess
import sys
import time

import httpx

from app.config import ROOT
from evaluation.phase7_questions import questions

# Median seconds of real calls in the phase 7 runs. The translation was measured on 24 questions on 2026-12-25.
CALL_SECONDS = {"rag_answer": 1.3, "evidence_judge": 1.0, "query_translation": 0.6}


def serve(port: int):
    import uvicorn
    from app.auth import Principal, current_asker
    from app.main import app, pipeline

    asked = questions()
    english = {item["key"]: item["question"] for item in asked if item["language"] == "en"}
    translations = {item["question"]: english[item["key"]] for item in asked}

    async def complete(alias, messages, **options):
        await asyncio.sleep(CALL_SECONDS[alias])
        if alias == "query_translation":
            return translations[messages[1]["content"]]
        if alias == "evidence_judge":
            return '{"claims":[{"claim":"x","verdict":"supported","source_ids":["S1"]}]}'
        source = json.loads(messages[1]["content"])["context"][0]
        return json.dumps({"status": "answered", "source_ids": [source["source_id"]], "answer": source["text"][:80]})

    pipeline.llm.complete = complete
    pipeline.config["rerank_enabled"] = "--no-rerank" not in sys.argv
    app.dependency_overrides[current_asker] = lambda: Principal("load", "load", "User")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


async def level(client: httpx.AsyncClient, users: int, asked: list[str]) -> dict:
    pending, seconds, failures = iter(asked), [], []

    async def user():
        for question in pending:
            started = time.perf_counter()
            try:
                response = await client.post("/v1/query", json={"question": question})
                if response.status_code != 200 or response.json()["status"] != "answered":
                    failures.append(response.status_code)
            except httpx.HTTPError as exc:
                failures.append(type(exc).__name__)
            seconds.append(time.perf_counter() - started)

    started = time.perf_counter()
    await asyncio.gather(*(user() for _ in range(users)))
    elapsed, ordered = time.perf_counter() - started, sorted(seconds)
    return {"users": users, "requests": len(asked), "failures": failures,
            "median_seconds": round(statistics.median(ordered), 2),
            "p95_seconds": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 2),
            "requests_per_minute": round(len(asked) / elapsed * 60, 1)}


async def main(levels: list[int], options: list[str]):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "LOG_LEVEL": "WARNING", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    server = subprocess.Popen([sys.executable, "-m", "evaluation.check_load", "--serve", str(port), *options], cwd=ROOT, env=env)
    texts = [item["question"] for item in questions()]
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=120) as client:
            for _ in range(120):
                try:
                    await client.get("/health/live")
                    break
                except httpx.HTTPError:
                    await asyncio.sleep(0.5)
            # Several first questions at once: the models must still load only once.
            report = {"call_seconds": CALL_SECONDS, "cold_start": await level(client, 3, texts[:3]), "levels": []}
            for users in levels:
                report["levels"].append(await level(client, users, [texts[i % len(texts)] for i in range(max(8, users * 2))]))
                print(report["levels"][-1], flush=True)
        report["server_exit"] = server.poll()
    finally:
        server.terminate()
        server.wait(20)
    print(json.dumps({key: value for key, value in report.items() if key != "levels"}))
    if len(levels) > 1:
        (ROOT / f"evaluation/phase9_load{'_no_rerank' if options else ''}_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if any(item["failures"] for item in (report["cold_start"], *report["levels"])):
        sys.exit(1)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve(int(sys.argv[2]))
    else:
        options = [item for item in sys.argv[1:] if item.startswith("--")]
        asyncio.run(main([int(item) for item in sys.argv[1:] if item not in options] or [1, 4, 8], options))
