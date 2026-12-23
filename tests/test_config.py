import os
import unittest
from unittest.mock import patch

import yaml
from pydantic import ValidationError

from app.config import ROOT, load_config
from app.pipeline import Pipeline


class RerankSettingTests(unittest.TestCase):
    def pipeline_setting(self, value):
        with patch.dict(os.environ, {"RERANK_ENABLED": value}):
            return Pipeline().config["rerank_enabled"]

    def test_environment_turns_reranking_on_or_off(self):
        self.assertIs(self.pipeline_setting("false"), False)
        self.assertIs(self.pipeline_setting("true"), True)

    def test_empty_value_keeps_the_file_setting(self):
        for in_file in (True, False):
            with self.subTest(in_file=in_file), patch("app.config.yaml.safe_load",
                                                      return_value={"rerank_enabled": in_file}), \
                    patch.dict(os.environ, {"RERANK_ENABLED": ""}):
                self.assertIs(load_config("retrieval.yaml")["rerank_enabled"], in_file)

    def test_unclear_value_is_refused(self):
        with self.assertRaises(ValidationError):
            self.pipeline_setting("maybe")

    def test_nothing_else_changes(self):
        with patch.dict(os.environ, {"RERANK_ENABLED": "false"}):
            for name in ("retrieval.yaml", "auth.yaml"):
                expected = yaml.safe_load((ROOT / "config" / name).read_text(encoding="utf-8"))
                if name == "retrieval.yaml":
                    expected["rerank_enabled"] = False
                self.assertEqual(load_config(name), expected)


if __name__ == "__main__":
    unittest.main()
