"""Measure the evidence judge on labelled answers. Calls Groq once per case, paced for an 8,000 token/minute quota."""
import asyncio
import json
import time

from app.config import ROOT, Settings, load_config
from app.groq import GroqClient, ModelUnavailable
from app.verification import EvidenceVerifier

PAUSE_SECONDS = 4


async def main():
    models, settings = load_config("models.yaml"), load_config("verification.yaml")
    alias = models["models"]["evidence_judge"]
    verifier = EvidenceVerifier(GroqClient(Settings().groq_api_key, models),
                                (ROOT / alias["prompt"]).read_text(encoding="utf-8"), settings["judge_attempts"])
    results = []
    for case in json.loads((ROOT / "evaluation/judge_cases.json").read_text(encoding="utf-8")):
        started = time.perf_counter()
        try:
            unsupported = await verifier.unsupported(case["question"], case["answer"], [case["source"]])
            outcome = {"accepted": not unsupported, "correct": (not unsupported) == case["supported"],
                       "unsupported": unsupported}
        except ModelUnavailable as exc:
            outcome = {"error": exc.code, "correct": None}
        results.append({"id": case["id"], "expected": case["supported"], **outcome,
                        "seconds": round(time.perf_counter() - started, 2)})
        print(results[-1], flush=True)
        await asyncio.sleep(PAUSE_SECONDS)
    judged = [item for item in results if item["correct"] is not None]
    good, bad = ([item for item in judged if item["expected"] is value] for value in (True, False))
    report = {"model": alias["id"], "judged": len(judged), "errors": len(results) - len(judged),
              "good_answers_accepted": f"{sum(item['correct'] for item in good)}/{len(good)}",
              "bad_answers_rejected": f"{sum(item['correct'] for item in bad)}/{len(bad)}", "cases": results}
    (ROOT / "evaluation/phase7_judge_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print({key: value for key, value in report.items() if key != "cases"})


if __name__ == "__main__":
    asyncio.run(main())
