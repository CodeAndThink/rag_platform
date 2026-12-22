"""Summarize model calls, tokens and estimated cost from the application log.

Usage: python -m app.usage LOG_FILE [LOG_FILE ...]
"""
from collections import defaultdict
import json
import re
import statistics
import sys

from app.config import load_config

CALL = re.compile(r"(?:trace_id=(?P<trace>\S+) )?llm alias=(?P<alias>\S+) model=(?P<model>\S+) seconds=(?P<seconds>[\d.]+) "
                  r"retries=(?P<retries>\d+) input_tokens=(?P<input>\d+) output_tokens=(?P<output>\d+)")


def summarize(lines, prices: dict) -> dict:
    groups, questions = defaultdict(list), defaultdict(float)
    for line in lines:
        match = CALL.search(line)
        if match:
            price = prices.get(match["model"], (0, 0))
            cost = (int(match["input"]) * price[0] + int(match["output"]) * price[1]) / 1_000_000
            groups[match["alias"], match["model"]].append((match, cost))
            questions[match["trace"] or "-"] += cost
    known = {trace: cost for trace, cost in questions.items() if trace != "-"}
    return {
        "calls": [{"alias": alias, "model": model, "calls": len(items),
                   "average_input_tokens": round(statistics.mean(int(item["input"]) for item, _ in items)),
                   "average_output_tokens": round(statistics.mean(int(item["output"]) for item, _ in items)),
                   "median_seconds": round(statistics.median(float(item["seconds"]) for item, _ in items), 2),
                   "retries": sum(int(item["retries"]) for item, _ in items),
                   "estimated_usd": round(sum(cost for _, cost in items), 6)}
                  for (alias, model), items in sorted(groups.items())],
        "questions": len(known),
        "estimated_usd_per_question": round(statistics.mean(known.values()), 6) if known else None,
        "estimated_usd_total": round(sum(questions.values()), 6)}


def main():
    lines = []
    for name in sys.argv[1:]:
        with open(name, encoding="utf-8") as file:
            lines += file.readlines()
    print(json.dumps(summarize(lines, load_config("models.yaml")["prices"]), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
