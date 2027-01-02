"""The Chinese editions share the English editions' data, policies and code."""
import unittest
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


class ChinesePages(unittest.TestCase):
    def test_pages(self):
        for name in ("bulletin", "validators", "rules", "newcomers", "why", "join"):
            with self.subTest(name=name):
                en = (ROOT / "web" / f"{name}.html").read_text(encoding="utf-8")
                zh = (ROOT / "web" / f"{name}.zh.html").read_text(encoding="utf-8")
                self.assertIn('<html lang="zh-Hans">', zh)
                policy = re.search(r'<meta http-equiv="Content-Security-Policy"[^>]*>', en)[0]
                self.assertIn(policy, zh)
                self.assertNotIn('as="font"', zh)
                self.assertNotIn('href="style.css"', zh)
                self.assertIn('@import "style.css"', (ROOT / "web" / "zh.css").read_text(encoding="utf-8"))
                self.assertEqual(re.findall(r"<script.*?</script>", zh, re.S), [
                    f'<script type="module" src="{script}.js"></script>' for script in ("zh", name)
                ])
                self.assertIn(f'href="{name}.html"', zh)
                self.assertIn('href="zh.css"', zh)
                if name != "join":
                    self.assertIn('href="join.zh.html">进场前体检</a>', zh)

    def test_readme(self):
        doc = (ROOT / "README.zh.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(doc.splitlines()), 120)
        for page in ("bulletin", "validators", "rules", "newcomers", "why", "join"):
            self.assertIn(f"/{page}.zh.html", doc)
