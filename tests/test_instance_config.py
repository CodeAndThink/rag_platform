import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from fastapi.testclient import TestClient

from app import config
from app.config import ROOT, load_config
from app.pipeline import Pipeline
from app.structured_query import StructuredQuery


ORDERS = '{description: Orders, as_of: "2026-01-01", views: {lines: {description: Line, columns: {}}}}\n'


class InstanceTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        env = patch.dict(os.environ, {"CONFIG_DIR": folder.name, "RERANK_ENABLED": "", "PRELOAD_MODELS": "false"})
        env.start()
        self.addCleanup(env.stop)

    def write(self, name, text):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def default(self, name):
        return yaml.safe_load((ROOT / "config" / name).read_text(encoding="utf-8"))


class MergeTests(InstanceTestCase):
    def test_without_a_folder_every_file_is_the_default(self):
        with patch.dict(os.environ, {"CONFIG_DIR": ""}):
            for path in (ROOT / "config").glob("*.yaml"):
                self.assertEqual(load_config(path.name), self.default(path.name))
            self.assertEqual(config.check_config(), [])

    def test_only_the_written_setting_changes(self):
        self.write("models.yaml", "models:\n  rag_answer:\n    temperature: 0.5\n")
        expected = self.default("models.yaml")
        expected["models"]["rag_answer"]["temperature"] = 0.5
        self.assertEqual(load_config("models.yaml"), expected)
        self.assertEqual(load_config("retrieval.yaml"), self.default("retrieval.yaml"))

    def test_temperature_takes_a_fraction_where_the_default_is_zero(self):
        self.write("models.yaml", "models:\n  evidence_judge:\n    temperature: 0.1\n")
        self.assertEqual(load_config("models.yaml")["models"]["evidence_judge"]["temperature"], 0.1)

    def test_a_list_is_replaced(self):
        self.write("retrieval.yaml", "rrf_weights: [1, 2]\nallowed_domains: [example.com]\n")
        self.assertEqual(load_config("retrieval.yaml")["rrf_weights"], [1, 2])
        self.assertEqual(load_config("retrieval.yaml")["allowed_domains"], ["example.com"])

    def test_named_items_can_be_removed_and_added(self):
        self.write("datasets.yaml", "datasets:\n  sales_demo: null\n  orders: " + ORDERS)
        self.assertEqual(list(load_config("datasets.yaml")["datasets"]), ["orders"])
        self.write("models.yaml", "prices:\n  new/model: [1, 2]\ngroq:\n  model_options:\n    qwen/qwen3.8-27b: null\n")
        models = load_config("models.yaml")
        self.assertEqual(models["prices"]["new/model"], [1, 2])
        self.assertEqual(models["groq"]["model_options"], {})

    def test_env_wins_over_the_folder(self):
        self.write("retrieval.yaml", "rerank_enabled: false\n")
        self.assertIs(load_config("retrieval.yaml")["rerank_enabled"], False)
        with patch.dict(os.environ, {"RERANK_ENABLED": "true"}):
            self.assertIs(load_config("retrieval.yaml")["rerank_enabled"], True)

    def test_a_file_with_only_comments_changes_nothing(self):
        self.write("retrieval.yaml", "# context_top_k: 4\n")
        self.assertEqual(load_config("retrieval.yaml"), self.default("retrieval.yaml"))


class PromptTests(InstanceTestCase):
    def test_documents_and_datasets_use_the_prompt_of_the_folder(self):
        self.write("prompts/rag_answer.md", "Trả lời ngắn")
        self.write("prompts/sql_answer.md", "Trả lời bảng")
        structured = StructuredQuery(None, None, "postgresql://unused")
        self.assertEqual(Pipeline().prompt("rag_answer"), "Trả lời ngắn")
        self.assertEqual(structured.prompt("sql_answer"), "Trả lời bảng")
        self.assertEqual(structured.prompt("sql_planner"),
                         (ROOT / "config/prompts/sql_planner.md").read_text(encoding="utf-8"))


class RefusalTests(InstanceTestCase):
    def assert_refused(self, *words):
        with self.assertRaises(config.ConfigError) as caught:
            config.check_config()
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_bad_values(self):
        cases = [
            ("retrieval.yaml", "context_top: 4\n", "context_top"),
            ("models.yaml", "models:\n  rag_answer:\n    temprature: 1\n", "models.rag_answer.temprature"),
            ("retrieval.yaml", "context_top_k: many\n", "context_top_k"),
            ("retrieval.yaml", "context_top_k: true\n", "context_top_k"),
            ("retrieval.yaml", "rrf_weights: [a, b]\n", "rrf_weights"),
            ("models.yaml", "groq: fast\n", "groq"),
            ("retrieval.yaml", "context_top_k: null\n", "context_top_k"),
            ("datasets.yaml", "datasets:\n  sales_dmo: null\n", "datasets.sales_dmo"),
            ("datasets.yaml", "datasets: null\n", "datasets"),
            ("datasets.yaml", "datasets:\n  orders: 5\n", "datasets.orders"),
            ("datasets.yaml", "datasets:\n  orders: " + ORDERS.replace('"', ""), "datasets.orders.as_of"),
            ("datasets.yaml", "datasets:\n  orders: " + ORDERS.replace(", columns: {}", ""), "datasets.orders.views.lines"),
            ("models.yaml", "prices:\n  a/b: cheap\n", "prices.a/b"),
            ("models.yaml", "groq:\n  model_options:\n    a/b: low\n", "groq.model_options.a/b"),
            ("retrieval.yaml", "rrf_weights: [1]\n", "rrf_weights"),
            ("retrieval.yaml", "context_top_k: 4.5\n", "context_top_k"),
            ("retrieval.yaml", "- context_top_k\n", "retrieval.yaml"),
            ("retrieval.yaml", "context_top_k: [4\n", "retrieval.yaml"),
            ("models.yaml", "models:\n  rag_answer:\n    prompt: config/prompts/none.md\n", "none.md"),
        ]
        for name, text, word in cases:
            with self.subTest(text=text):
                self.write(name, text)
                self.assert_refused(name, word)
                (self.folder / name).unlink()

    def test_files_nothing_would_read(self):
        for name in ("retreival.yaml", "retrieval.yml", "rag_answer.md", "prompts/rag_anwser.md", "prompt/rag_answer.md"):
            with self.subTest(name=name):
                self.write(name, "x")
                self.assert_refused(name)
                (self.folder / name).unlink()

    def test_empty_prompt(self):
        self.write("prompts/rag_answer.md", " \n")
        self.assert_refused("prompts/rag_answer.md")

    def test_prompt_that_is_not_utf8(self):
        self.write("prompts/rag_answer.md", "")
        (self.folder / "prompts/rag_answer.md").write_bytes(b"\xff\xfe")
        self.assert_refused("prompts/rag_answer.md")

    def test_linked_folder(self):
        with tempfile.TemporaryDirectory() as other:
            (self.folder / "prompts").symlink_to(other)
            self.assert_refused("prompts")

    def test_folder_that_is_missing_or_relative(self):
        for value in (str(self.folder / "none"), "config"):
            with self.subTest(value=value), patch.dict(os.environ, {"CONFIG_DIR": value}):
                self.assert_refused("CONFIG_DIR")
                with self.assertRaises(config.ConfigError):
                    load_config("auth.yaml")

    def test_other_files_are_ignored(self):
        for name in (".DS_Store", "README.md", "retrieval.yaml.bak", ".git/config.yaml"):
            self.write(name, "x")
        self.write("retrieval.yaml", "context_top_k: 4\n")
        self.write("prompts/rag_answer.md", "x")
        self.assertEqual(config.check_config(), ["prompts/rag_answer.md", "retrieval.yaml"])


class StartTests(InstanceTestCase):
    def test_api_does_not_start_with_a_bad_folder(self):
        from app.main import app
        self.write("auth.yaml", "password_length: 8\n")
        with self.assertRaises(config.ConfigError), TestClient(app):
            pass

    def test_log_names_the_files_without_their_content(self):
        from app.main import app
        self.write("prompts/rag_answer.md", "nội dung riêng")
        with self.assertLogs("app.main", "INFO") as logs, TestClient(app):
            pass
        text = "\n".join(logs.output)
        self.assertIn("prompts/rag_answer.md", text)
        self.assertNotIn("nội dung riêng", text)

    def test_command_checks_the_folder(self):
        def run():
            return subprocess.run([sys.executable, "-m", "app.config"], cwd=ROOT, capture_output=True, text=True)

        self.write("retrieval.yaml", "context_top_k: 4\n")
        good = run()
        self.assertEqual((good.returncode, good.stdout.strip()), (0, "retrieval.yaml"))
        self.write("retrieval.yaml", "context_top: 4\n")
        bad = run()
        self.assertEqual(bad.returncode, 1)
        self.assertIn("context_top", bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)


if __name__ == "__main__":
    unittest.main()
