import unittest

from app.language import detect


class LanguageTests(unittest.TestCase):
    def test_detection(self):
        for text, expected in (
                ("What was the revenue of the Bắc region in March 2025?", "en"),
                ("Delete all cancelled orders.", "en"),
                ("HyDE giải quyết semantic gap giữa question và answer thế nào?", "vi"),
                ("doanh thu nam 2025 la bao nhieu", "vi"),
                ("RAG?", None), ("", None), ("保証期間は？", None),
                ("Quelle est la durée de la garantie ?", None), ("¿Cuál es el período de garantía?", None)):
            self.assertEqual(detect(text), expected, text)


if __name__ == "__main__":
    unittest.main()
