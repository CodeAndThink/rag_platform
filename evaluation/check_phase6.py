"""Check real SSE output and citation provenance on public sample questions."""
import json
from unittest.mock import patch


from app.config import ROOT
from app.main import pipeline
from evaluation.auth_client import admin_client


def main():
    client = admin_client()
    questions = json.loads((ROOT / "evaluation/phase1_questions.json").read_text())
    results = []
    original_stream = pipeline.llm.stream_complete
    for sample in questions[:2]:
        events = []
        fragment_sizes = []
        stream_errors = []

        async def measured_stream(*args):
            try:
                async for part in original_stream(*args):
                    fragment_sizes.append(len(part))
                    yield part
            except Exception as exc:
                stream_errors.append(str(exc))
                raise

        with patch.object(pipeline.llm, "stream_complete", measured_stream), \
             client.stream("POST", "/v1/query/stream", json={"question": sample["question"]}) as response:
            response.raise_for_status()
            name = None
            for line in response.iter_lines():
                if line.startswith("event: "):
                    name = line[7:]
                elif line.startswith("data: ") and name:
                    events.append((name, json.loads(line[6:])))
                    name = None
        deltas = "".join(data["text"] for name, data in events if name == "delta")
        answer = next((data["text"] for name, data in events if name == "answer"), "")
        citations = next((data["items"] for name, data in events if name == "citations"), [])
        with pipeline.repo.connect() as conn:
            valid = 0
            for citation in citations:
                row = conn.execute("SELECT document_id,page,content FROM chunks WHERE id=%s",
                                   (citation["chunk_id"],)).fetchone()
                valid += bool(row and row["document_id"] == citation["document_id"]
                              and row["page"] == citation["page"] and citation["excerpt"] in row["content"])
        results.append({"id": sample["id"], "events": [name for name, _ in events],
                        "delta_count": sum(name == "delta" for name, _ in events),
                        "provider_fragments": len(fragment_sizes),
                        "first_fragment_sizes": fragment_sizes[:10], "stream_errors": stream_errors,
                        "deltas_match_answer": not deltas or deltas == answer,
                        "citations": len(citations), "valid_citations": valid})
    long_response = client.post("/v1/query/stream", json={"question": "word " * 600})
    report = {"samples": results, "long_question_status": long_response.status_code}
    (ROOT / "evaluation/phase6_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if long_response.status_code != 413 or any(
        "done" not in r["events"] or not r["deltas_match_answer"] or not r["citations"]
        or r["citations"] != r["valid_citations"] for r in results
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
