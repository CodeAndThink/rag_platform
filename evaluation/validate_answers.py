"""Check citation provenance and answerability on saved public results."""
import json
import os

from app.config import ROOT
from app.storage import Repository


def main():
    url = os.environ.get("SEARCHBENCH_DATABASE_URL", "postgresql://rag:rag@localhost:5433/rag")
    samples = {q["id"]: q for q in json.loads((ROOT / "evaluation/phase1_questions.json").read_text())}
    results = json.loads((ROOT / "evaluation/answer_results.json").read_text())
    report = []
    with Repository(url).connect() as conn:
        for result in results:
            sample = samples[result["id"]]
            checks = []
            for citation in result.get("citations", []):
                row = conn.execute(
                    """SELECT c.page, c.content, c.document_id, d.name, d.visibility
                       FROM chunks c JOIN documents d ON d.id = c.document_id WHERE c.id = %s""",
                    (citation["chunk_id"],),
                ).fetchone()
                checks.append(bool(
                    row and row["document_id"] == citation["document_id"]
                    and row["name"] == citation["document_name"]
                    and row["page"] == citation["page"]
                    and row["visibility"] == "public"
                    and citation["excerpt"] and citation["excerpt"] in row["content"]
                ))
            report.append({
                "id": result["id"],
                "answerability_correct": (
                    result.get("status") == ("answered" if sample["answerable"] else "insufficient_evidence")
                ),
                "citations_checked": len(checks),
                "citations_valid": sum(checks),
                "expected_source_hit": result.get("expected_source_hit"),
                "error": result.get("error"),
            })
    path = ROOT / "evaluation/answer_validation.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "samples": len(report),
        "answerability_correct": sum(r["answerability_correct"] for r in report),
        "citations_checked": sum(r["citations_checked"] for r in report),
        "citations_valid": sum(r["citations_valid"] for r in report),
    }, indent=2))


if __name__ == "__main__":
    main()
