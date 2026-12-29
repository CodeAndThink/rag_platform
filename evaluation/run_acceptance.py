"""Run every check that needs no Groq quota and record the outcome. Takes a few minutes.

Checks run one after another: most load the local models, and two copies would not fit in 16 GB of memory.
"""
from datetime import datetime, timezone
import json
import os
import subprocess
import sys
import time

from app.config import ROOT, load_config

CHECKS = {
    "unit tests": ["-m", "unittest", "discover", "-s", "tests", "-q"],
    "roles, accounts, lockout, private documents": ["-m", "evaluation.check_phase6_access"],
    "structured data limits": ["-m", "evaluation.check_phase8_access"],
    "document deletion": ["-m", "evaluation.check_phase6_documents"],
    "document lifecycle": ["-m", "evaluation.check_document_lifecycle"],
    "retrieval and citations on the sample": ["-m", "evaluation.check_phase45", "--strategy", "page"],
    "concurrent users": ["-m", "evaluation.check_load", "4"],
}


def main():
    # The checks expect the settings and the sample dataset of the repository, not those of one instance.
    os.environ["CONFIG_DIR"] = ""
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    results = {}
    for name, command in CHECKS.items():
        started = time.perf_counter()
        done = subprocess.run([sys.executable, *command], cwd=ROOT, env=env, capture_output=True, text=True)
        results[name] = {"passed": done.returncode == 0, "seconds": round(time.perf_counter() - started, 1)}
        print(name, results[name], flush=True)
        if done.returncode:
            print(done.stdout[-1500:], done.stderr[-1500:])
    report = {"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "checks": results,
              "retrieval": load_config("retrieval.yaml"),
              "models": {name: [item["id"], *item.get("fallback_models", [])]
                         for name, item in load_config("models.yaml")["models"].items()}}
    (ROOT / "evaluation/acceptance_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.exit(not all(item["passed"] for item in results.values()))


if __name__ == "__main__":
    main()
