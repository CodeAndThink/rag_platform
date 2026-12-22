"""Summarize saved answer runs without making additional model calls."""
import json
import math
import statistics

from app.config import ROOT


def main():
    rows = json.loads((ROOT / "evaluation/answer_results.json").read_text())
    times = sorted(row["seconds"] for row in rows if "seconds" in row)
    report = {
        "questions": len(rows),
        "errors": sum("error" in row for row in rows),
        "answered": sum(row.get("status") == "answered" for row in rows),
        "insufficient_evidence": sum(row.get("status") == "insufficient_evidence" for row in rows),
        "expected_source_hits": sum(row.get("expected_source_hit") is True for row in rows),
        "median_seconds": statistics.median(times) if times else None,
        "p95_seconds_nearest_rank": times[math.ceil(0.95 * len(times)) - 1] if times else None,
    }
    (ROOT / "evaluation/run_summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
