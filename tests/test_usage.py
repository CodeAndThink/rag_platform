import unittest

from app.usage import summarize


class UsageTests(unittest.TestCase):
    def test_cost_per_question(self):
        line = "INFO app.groq trace_id={} llm alias=a model=m seconds=1.0 retries=1 input_tokens=1000 output_tokens=100"
        report = summarize([line.format("t1"), line.format("t1"), line.format("t2"), "other line"], {"m": [1, 10]})
        self.assertEqual((report["calls"][0]["calls"], report["calls"][0]["retries"], report["questions"]), (3, 3, 2))
        self.assertAlmostEqual(report["estimated_usd_total"], 0.006)
        self.assertAlmostEqual(report["estimated_usd_per_question"], 0.003)


if __name__ == "__main__":
    unittest.main()
