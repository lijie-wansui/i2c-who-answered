"""Verify the offline HTML envelope, including hostile content in C comments."""
import base64
import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "i2c-who-answered" / "scripts"))
from whoanswered.report import render


class ReportTests(unittest.TestCase):
    def test_inert_payload_round_trip(self):
        text = '/* </ScRipt><img src="//example.org"><script> */\n&测试\u2028@@CSS@@'
        trace = {"schema": 1, "before": {"code": text}, "analysis": text}
        page = render(trace)
        self.assertNotIn("<img ", page)
        blocks = re.findall(r"<script\b[^>]*>(.*?)</script>", page, re.I | re.S)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(json.loads(blocks[0]), trace)
        self.assertEqual(page, render(trace))

    def test_only_bundled_script_and_style_allowed(self):
        page = render({"schema": 1})
        policy = re.search(r'Content-Security-Policy" content="([^"]+)"', page)[1]
        self.assertIn("default-src 'none'", policy)
        for tag in ("style", "script"):
            data = re.search(rf"<{tag}>(.*?)</{tag}>", page, re.S)[1]
            actual = base64.b64encode(hashlib.sha256(data.encode()).digest()).decode()
            self.assertIn(f"{tag}-src 'sha256-{actual}'", policy)
        self.assertNotIn("unsafe-inline", policy)
        self.assertNotRegex(page, r"(?i)<(?:script|link|img)\b[^>]*(?:src|href)\s*=")

    def test_unknown_version_and_invalid_numbers_fail_early(self):
        for record in ({"schema": 2}, {"schema": 1, "reading": float("nan")}):
            with self.subTest(record=record), self.assertRaises(ValueError):
                render(record)


if __name__ == "__main__":
    unittest.main()
