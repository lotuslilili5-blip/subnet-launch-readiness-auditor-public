"""README.md, PITCH.md and the migration-report issue template agree with what was measured."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PITCH = ROOT / "PITCH.md"
TEMPLATE = ROOT / ".github" / "ISSUE_TEMPLATE" / "migration-report.md"
TOTALS = json.loads((ROOT / "demo-reports" / "real-subnets.json").read_text(encoding="utf-8"))["totals"]


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _pin_problems(text: str) -> list[str]:
    """What is wrong with the action's `uses:` references in text (empty when all are pinned)."""
    refs = re.findall(r"uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@(<commit SHA>\S*|\S+)", text)
    if not refs:
        return ["no uses: line"]
    return [ref for ref in refs if not re.fullmatch(r"<commit SHA>|[0-9a-f]{40}", ref)]


class DocsTests(unittest.TestCase):
    def setUp(self):
        self.readme = _text(ROOT / "README.md")
        self.pitch = _text(PITCH)

    def test_readme_first_screen_leads_with_migration(self):
        head = "\n".join(self.readme.splitlines()[:45])
        for text in ("bittensor 11", "migrate apply", "demo-reports/real-subnets.md"):
            self.assertIn(text, head)

    def test_readme_and_pitch_totals_match_measurement(self):
        rewritten = f"{TOTALS['rewritten']:,} of {TOTALS['findings']:,}"
        share = f"{100 * TOTALS['rewritten'] / TOTALS['findings']:.1f}%"
        for name, text in (("README.md", self.readme), ("PITCH.md", self.pitch)):
            with self.subTest(name):
                self.assertIn(rewritten, text)
                self.assertIn(share, text)

    def test_action_usage_is_pinned(self):
        self.assertEqual(_pin_problems(self.readme), [])

    def test_pin_check_accepts_any_full_sha(self):
        line = "- uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@{}\n"
        for sha in ("3d9f0c1e" + "0" * 32, "ad9f0c1e" + "0" * 32):
            with self.subTest(sha=sha):
                self.assertEqual(_pin_problems(line.format(sha)), [])
        for ref in ("v1", "main", "3d9f0c1", "1.2.3", "<commit SHA>x"):
            with self.subTest(ref=ref):
                self.assertTrue(_pin_problems(line.format(ref)))

    def test_pitch_sections(self):
        # Rival projects are not named: the public snapshot's build refuses their names in any file.
        for heading in ("## Problem", "## Proof", "## Go-to-market", "## Status"):
            self.assertIn(heading, self.pitch)

    def test_pitch_length(self):
        words = len(self.pitch.split())
        self.assertTrue(600 <= words <= 900, words)

    def test_pitch_test_count_is_not_overstated(self):
        match = re.search(r"[Mm]ore than (\d+) unit tests", self.pitch)
        self.assertIsNotNone(match)
        methods = sum(len(re.findall(r"^\s+def test_", _text(path), re.M)) for path in (ROOT / "tests").glob("test_*.py"))
        self.assertLessEqual(int(match.group(1)), methods)

    def test_docs_have_no_local_urls(self):
        for path in (ROOT / "README.md", PITCH, TEMPLATE):
            text = _text(path)
            with self.subTest(path.name):
                self.assertTrue(text)
                for local in ("localhost", "127.0.0.1", "example.com"):
                    self.assertNotIn(local, text)

    def test_claims_stay_within_the_evidence(self):
        # Phrases that said more than was shown (final review of stage 6); whitespace-insensitive.
        demo = _text(ROOT / "examples" / "v10-subnet-demo" / "README.md")
        overclaims = {
            "README.md": (self.readme, ("broke nothing", "first 50 findings", "every bittensor 10 usage",
                                        "in the other six the findings go")),
            "PITCH.md": (self.pitch, ("nothing broke", "broke something", "every bittensor 10 usage",
                                      "(11.2, 12)", "requests (15 of 15 cases)", "for the other six")),
            "examples/v10-subnet-demo/README.md": (demo, ("call is valid in 11.1",)),
        }
        for name, (text, phrases) in overclaims.items():
            flat = " ".join(text.split())
            for phrase in phrases:
                with self.subTest(name, phrase=phrase):
                    self.assertNotIn(phrase, flat)

    def test_limits_are_disclosed(self):
        logging_share = f"{TOTALS['logging_rewrites']:,} of the {TOTALS['rewritten']:,}"
        required = {
            "README.md": (self.readme, (logging_share, "first 10 findings", "11.3", "configure_verifier")),
            "PITCH.md": (self.pitch, (logging_share, "11.3")),
        }
        for name, (text, phrases) in required.items():
            flat = " ".join(text.split())
            for phrase in phrases:
                with self.subTest(name, phrase=phrase):
                    self.assertIn(phrase, flat)

    def test_action_section_says_whether_cross_repo_use_was_checked(self):
        start = self.readme.index("### With the GitHub Action")
        section = " ".join(self.readme[start:self.readme.index("\n### ", start + 1)].split())
        self.assertTrue("has not been verified" in section or "ci-crossrepo-check.md" in section)

    def test_relative_links_point_to_files(self):
        docs = [ROOT / "README.md", PITCH, ROOT / "demo-reports" / "README.md",
                ROOT / "examples" / "v10-subnet-demo" / "README.md"]
        for doc in docs:
            prose = re.sub(r"`[^`\n]*`", "", re.sub(r"```.*?```", "", _text(doc), flags=re.S))
            for target in re.findall(r"\]\(([^)\s]+)\)", prose):
                path = target.split("#", 1)[0]
                if not path or re.match(r"[a-z]+:", path):
                    continue
                with self.subTest(doc=doc.name, link=target):
                    self.assertTrue((doc.parent / path).exists())

    def test_issue_template_front_matter(self):
        text = _text(TEMPLATE)
        self.assertTrue(text.startswith("---\nname: Migration report\n"), text[:80])
        front = text.split("---", 2)[1]
        self.assertIn("about: Tried the migration on your subnet? Tell us what worked", front)
        self.assertIn("labels: feedback", front)


if __name__ == "__main__":
    unittest.main()
