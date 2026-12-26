"""Offline regressions. All targets are static text, never imported or run."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor import run_audit
from auditor.__main__ import main
from auditor.files import read_text
from auditor.report import to_json, to_markdown

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples/fixtures"


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def complete(self):
        shutil.copytree(FIXTURES / "complete", self.root, dirs_exist_ok=True)

    def put(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def test_display_text_is_not_dispatch_or_a_working_suite(self):
        self.complete()
        shutil.rmtree(self.root / "neurons")
        self.put("scripts/cli.py", 'def main():\n    protocol = str("demo")\n'
                 '    print("miner", "validator", protocol)\n'
                 'if __name__ == "__main__": main()\n')
        readme = (self.root / "README.md").read_text()
        self.put("README.md", readme.replace("pip install -r requirements.txt", "")
                 .replace("neurons/miner.py", "scripts/cli.py miner")
                 .replace("neurons/validator.py", "scripts/cli.py validator"))
        self.put("reward.py", "def reward(x): return 0\n")
        self.put("protocol.py", "def parse_label(text): return text\n")
        self.put("tests/reward_checks.py", "def test_title(): assert True\n")
        self.put(".github/workflows/ci.yml", "jobs:\n  demo:\n    steps:\n      - run: echo pytest\n")
        r = run_audit(self.root, threshold=80)
        self.assertEqual(r.exit_code, 2)
        for role in ("miner", "validator"):
            self.assertTrue(r.check(role + "_entrypoint").hard_fail)
        for name in ("readme_setup", "protocol", "reward_logic", "tests", "ci"):
            with self.subTest(check=name):
                self.assertNotEqual(r.check(name).status, "pass")

    def test_ci_requires_a_runner_and_keeps_command_chains(self):
        for command, expected in [
            ("python -m pip install pytest", "warn"),
            ('echo "pytest && pytest"', "warn"),
            ("python -m pip install pytest && python -m pytest", "pass"),
            ("uv run pytest -q", "pass"),
        ]:
            with self.subTest(command=command):
                self.put(".github/workflows/test.yml", f"steps:\n  - run: {command}\n")
                self.assertEqual(run_audit(self.root).check("ci").status, expected)

    def test_comments_and_test_doubles_are_not_a_protocol(self):
        self.put("notes.py", "# btauth is planned\n")
        self.put("tests/test_api.py", "from sandbox import Synapse\n")
        self.assertNotEqual(run_audit(self.root).check("protocol").status, "pass")
        self.put("api.py", "import btauth\n")
        self.assertEqual(run_audit(self.root).check("protocol").status, "pass")

    def test_scoring_module_prefers_a_scoring_function(self):
        helper = "def public_suites(): return list()\n"
        self.put("scoring.py", helper)
        self.assertEqual(run_audit(self.root).check("reward_logic").status, "warn")
        self.put("scoring.py", helper + "def challenge_scores(xs): return sum(xs)\n")
        self.put("round.py", "from scoring import challenge_scores\nprint(challenge_scores([]))\n")
        check = run_audit(self.root).check("reward_logic")
        self.assertEqual(check.status, "pass")
        self.assertEqual(check.evidence[0].line, 2)

    def test_src_package_main_and_protocol_package(self):
        self.put("src/demo/__init__.py", "")
        self.put("src/demo/__main__.py", 'import argparse\ndef main():\n'
                 '    p = argparse.ArgumentParser()\n'
                 '    p.add_argument("role", choices=["miner", "validator"])\n'
                 '    protocol = p.parse_args().role\n    print(protocol)\n'
                 'if __name__ == "__main__": main()\n')
        message = ("from dataclasses import dataclass\n@dataclass(slots=True)\n"
                   "class Request:\n    text: str\n")
        self.put("src/demo/protocol/messages.py", message)
        r = run_audit(self.root)
        self.assertFalse(r.hard_fail)
        self.assertEqual(r.check("protocol").status, "pass")
        self.assertEqual(r.check("protocol").evidence[0].line, 3)
        self.put("src/demo/protocol/messages.py", "")
        self.put("src/demo/config.py", message)
        self.assertNotEqual(run_audit(self.root).check("protocol").status, "pass")

    def test_separate_subprojects_cannot_supply_each_others_roles(self):
        for name, role in (("a", "miner"), ("b", "validator")):
            prefix = f"apps/{name}/"
            self.put(prefix + "pyproject.toml", f'[project]\nname="{name}"\n')
            self.put(prefix + "pkg/__init__.py", "")
            self.put(prefix + f"pkg/{role}.py",
                     'def main():\n    protocol = str("demo")\n    print(protocol)\n')
            self.assertEqual(run_audit(self.root / prefix).check(role + "_entrypoint").status, "pass")
        self.assertTrue(run_audit(self.root).hard_fail)

    def test_explicit_filler_does_not_cause_a_hard_failure(self):
        self.complete()
        self.put("example.py", 'mnemonic = "' + " ".join(["zzdummy"] * 12) + '"\n')
        self.assertEqual(run_audit(self.root).check("no_hardcoded_keys").status, "pass")
        # A single filler word in otherwise distinct inert text is insufficient.
        mixed = " ".join(["zzdummy", *["zzinert"] * 10, "zzstop"])
        self.put("example.py", f'mnemonic = "{mixed}"\n')
        self.assertTrue(run_audit(self.root).check("no_hardcoded_keys").hard_fail)

    def test_reports_omit_inert_values_in_other_evidence(self):
        self.complete()
        marker = "INVALID-EXAMPLE-MARKER"
        readme = (self.root / "README.md").read_text()
        self.put("README.md", readme.replace("--netuid 1", f"--netuid 1 --private-key <{marker}>")
                 + f"\n[manual](https://docs.invalid/help?label={marker})\n")
        r = run_audit(self.root)
        for output in (to_json(r), to_markdown(r)):
            self.assertNotIn(marker, output)
        self.assertEqual(r.check("readme_miner").evidence[0].line, 10)

    def test_partial_coverage_cannot_claim_every_file_was_scanned(self):
        self.complete()
        self.put("unavailable.txt", "inert text")
        with patch("auditor.files.read_text", side_effect=lambda p:
                   None if p.name == "unavailable.txt" else read_text(p)):
            c = run_audit(self.root).check("no_hardcoded_keys")
        self.assertEqual(c.status, "warn")
        self.assertIn("1 skipped", c.evidence[0].message)
        self.assertFalse(c.hard_fail)

    def test_input_and_write_errors_produce_no_report_on_stdout(self):
        for flags in (["--threshold", "bad"], ["--output", str(self.root)]):
            out = io.StringIO()
            with self.subTest(flags=flags), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main([str(self.root), "--json", *flags]), 3)
                self.assertEqual(out.getvalue(), "")

    def test_scores_and_thresholds_are_distinct_from_maintenance(self):
        for fixture, score, code in (("complete", 97.22, 0), ("below", 75.0, 1),
                                     ("missing-validator", 85.51, 2)):
            with self.subTest(fixture=fixture):
                target = FIXTURES / fixture
                plain = run_audit(target, 80)
                arch = run_audit(target, 80, archived=True)
                self.assertEqual((plain.percent, plain.exit_code), (score, code))
                self.assertEqual((arch.percent, arch.exit_code), (score, code))
                self.assertEqual(json.loads(to_json(arch))["archive_status"], "archived")
                self.assertEqual(sum(c.scored for c in arch.checks), 19)
                self.assertIn("19 scored", to_markdown(arch))
                self.assertIn("WARN", json.loads(to_json(arch))["score_explanation"])
        self.assertEqual(run_audit(FIXTURES / "below", 75).exit_code, 0)
        self.assertEqual(run_audit(FIXTURES / "below", 75.01).exit_code, 1)

    def test_example_gate_and_readme_match_the_fixture_threshold(self):
        example = (ROOT / "examples/github-action.yml").read_text()
        self.assertIn("python3 -m auditor ../target --threshold 80", example)
        readme = (ROOT / "README.md").read_text()
        for name in ("complete", "below", "missing-validator"):
            self.assertIn(f"examples/fixtures/{name} --threshold 80", readme)
        self.assertIn("Python 3.11", readme)
        self.assertIn("self-audit", readme)
