"""A rehearsal of a public repository against the published result (tools/check_rehearsal.py)."""

import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = json.loads((ROOT / "demo-reports" / "real-rehearsals.json").read_text(encoding="utf-8"))
MINOS = "minos-protocol/minos_subnet"


def _report(repo: str) -> dict:
    """What `migrate rehearse --json` writes when it finds what is published."""
    told = copy.deepcopy(PUBLISHED[repo])
    told["tests"] = {how: [{"name": name} for name in names] for how, names in told["tests"].items()}
    return told


def _check(repo: str, report: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.json"
        path.write_text(report, encoding="utf-8")
        done = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "check_rehearsal.py"), repo, str(path)],
            capture_output=True,
            text=True,
        )
    return done.returncode, done.stdout + done.stderr


class CheckRehearsalTests(unittest.TestCase):
    def test_the_published_result_passes_also_where_tests_break(self):
        for repo in PUBLISHED:
            with self.subTest(repo=repo):
                code, said = _check(repo, json.dumps(_report(repo)))
                self.assertEqual(code, 0, said)
                self.assertIn("as published", said)
        self.assertIn("10 broken", _check(MINOS, json.dumps(_report(MINOS)))[1])

    def test_one_more_broken_test_fails_and_is_named(self):
        report = _report(MINOS)
        report["counts"]["broken"] += 1
        report["tests"]["broken"].append({"name": "tests/test_new.py::test_new"})
        code, said = _check(MINOS, json.dumps(report))
        self.assertEqual(code, 1)
        self.assertIn("tests/test_new.py::test_new", said)

    def test_another_test_in_the_place_of_a_known_one_fails(self):
        report = _report(MINOS)
        gone = report["tests"]["broken"][0]["name"]
        report["tests"]["broken"][0]["name"] = "tests/test_new.py::test_new"
        code, said = _check(MINOS, json.dumps(report))
        self.assertEqual(code, 1)
        self.assertIn(gone, said)

    def test_fewer_tests_or_another_verdict_fail(self):
        fewer = _report(MINOS)
        fewer["counts"]["passed on both"] -= 1
        better = _report(MINOS)
        better["verdict"] = "SAME"
        for report in (fewer, better):
            self.assertEqual(_check(MINOS, json.dumps(report))[0], 1)

    def test_no_report_is_no_pass(self):
        for text in ("", "{}", "[]"):
            with self.subTest(text=text):
                self.assertNotEqual(_check(MINOS, text)[0], 0)
        self.assertNotEqual(_check("nobody/nothing", json.dumps(_report(MINOS)))[0], 0)


class PublishedTests(unittest.TestCase):
    def test_the_workflow_runs_the_published_commits_and_compares_each(self):
        workflow = (ROOT / ".github" / "workflows" / "real-rehearsal.yml").read_text(encoding="utf-8")
        ran = dict(re.findall(r"\{repo: (\S+), sha: (\w{40}),", workflow))
        self.assertEqual(ran, {repo: row["commit"] for repo, row in PUBLISHED.items()})
        self.assertIn('check_rehearsal.py "$REPO"', workflow)

    def test_the_page_gives_the_same_numbers(self):
        page = (ROOT / "demo-reports" / "real-rehearsals.md").read_text(encoding="utf-8")
        for repo, row in PUBLISHED.items():
            with self.subTest(repo=repo):
                cells = next(line for line in page.splitlines() if line.startswith(f"| {repo} ")).split("|")
                self.assertEqual(int(cells[3]), row["changed_files"])
                self.assertTrue(cells[4].strip().startswith(f"{row['counts']['passed on both']:,}"))
                # what passed only at the second try is counted as a failure there
                self.assertEqual(
                    int(cells[5].split(",")[0]), row["counts"]["broken"] + row["counts"]["second try"]
                )


if __name__ == "__main__":
    unittest.main()
