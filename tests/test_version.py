import re
import unittest

from app.config import ROOT, VERSION
from app.main import app


class VersionTests(unittest.TestCase):
    def test_api_reports_the_project_version(self):
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        self.assertEqual(app.openapi()["info"]["version"], VERSION)

    def test_newest_release_in_the_changelog_is_the_project_version(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        releases = re.findall(r"^## \[(\d+\.\d+\.\d+)\] - \d{4}-\d{2}-\d{2}$", changelog, re.MULTILINE)
        self.assertEqual(releases[0], VERSION)


if __name__ == "__main__":
    unittest.main()
