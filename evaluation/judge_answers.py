"""Evaluate factual support in saved public answers using the configured small model."""
import asyncio
import argparse
import json
import os
import time

from app.config import ROOT, Settings, load_config
from app.groq import GroqClient, ModelUnavailable
from app.storage import Repository


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    settings = Settings()
    client = GroqClient(settings.groq_api_key, load_config("models.yaml"))
    repo = Repository(os.environ.get("SEARCHBENCH_DATABASE_URL", "postgresql://rag:rag@localhost:5433/rag"))
    prompt = (ROOT / "config/prompts/evidence_judge.md").read_text(encoding="utf-8")
    answers = json.loads((ROOT / "evaluation/answer_results.json").read_text())
    questions = {q["id"]: q["question"] for q in json.loads((ROOT / "evaluation/phase1_questions.json").read_text())}
    results = []
    answers = [answer for answer in answers if answer.get("status") == "answered"]
    if args.limit:
        answers = answers[:args.limit]
    for answer in answers:
        ids = [c["chunk_id"] for c in answer.get("citations", [])]
        with repo.connect() as conn:
            rows = conn.execute(
                """SELECT c.id, c.content FROM chunks c JOIN documents d ON d.id = c.document_id
                   WHERE c.id = ANY(%s) AND d.visibility = 'public'""", (ids,),
            ).fetchall()
        source_map = {f"S{i}": row["id"] for i, row in enumerate(rows, 1)}
        context = [{"source_id": f"S{i}", "text": row["content"]} for i, row in enumerate(rows, 1)]
        raw = ""
        try:
            raw = await client.complete("router_fast", [
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps({
                    "question": questions[answer["id"]], "answer": answer["answer"],
                    "context": context}, ensure_ascii=False)},
            ], reasoning_effort="low")
            raw = raw or ""
            start = raw.find("{")
            if start < 0:
                raise ValueError("No JSON object")
            parsed, _ = json.JSONDecoder().raw_decode(raw[start:])
            claims = parsed["claims"]
            allowed = set(source_map)
            valid = isinstance(claims, list) and bool(claims) and all(
                isinstance(c, dict) and isinstance(c.get("claim"), str)
                and c.get("verdict") in {"supported", "unsupported", "unclear"}
                and isinstance(c.get("source_ids"), list)
                and all(isinstance(i, str) and i in allowed for i in c["source_ids"])
                and (c["verdict"] != "supported" or bool(c["source_ids"]))
                for c in claims)
            if valid:
                for claim in claims:
                    claim["source_ids"] = [source_map[i] for i in claim["source_ids"]]
            results.append({"id": answer["id"], "valid_judge_output": valid,
                            "claims": claims if valid else []})
            if not valid:
                results[-1]["invalid_output"] = parsed
        except (ModelUnavailable, ValueError, KeyError, TypeError) as exc:
            results.append({"id": answer["id"], "error": str(exc) if isinstance(exc, ModelUnavailable)
                            else "invalid_judge_output", "error_type": type(exc).__name__,
                            "output_chars": len(raw or ""), "has_object": "{" in (raw or "")})
        (ROOT / "evaluation/judge_results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print("Judged", answer["id"], flush=True)
        if answer is not answers[-1]:
            await asyncio.sleep(12)
    print("Completed", len(results), "answers")


if __name__ == "__main__":
    asyncio.run(main())
