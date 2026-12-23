"""Run an evaluation with one model in every role, to decide whether it may serve as a fallback.

Usage: python -m evaluation.with_model MODEL_ID MODULE [ARGS...]
MODEL_ID "main" keeps the configured model of each role and turns the fallback off; its results are the main results.
Results go to separate files that carry the model name, so the main results stay as they are.
"""
from pathlib import Path
import runpy
import sys

from app import groq


def main():
    model, module = sys.argv[1], sys.argv[2]
    original, write_text = groq.Models.__init__, Path.write_text
    label = model.rsplit("/", 1)[-1]

    def only(self, blocked, alias, config, options):
        config = {"id": config["id"] if model == "main" else model}
        original(self, blocked, alias, config, {**options, "max_wait_seconds": 70})

    def separate(self, *args, **kwargs):
        path = self.with_name(f"{self.stem}__{label}{self.suffix}") if self.parent.name == "evaluation" else self
        return write_text(path, *args, **kwargs)

    groq.Models.__init__ = only
    if model != "main":
        Path.write_text = separate
    sys.argv = [module, *sys.argv[3:]]
    runpy.run_module(module, run_name="__main__")


if __name__ == "__main__":
    main()
