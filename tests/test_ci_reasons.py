"""Exercise the self-audit JSON check from this project's workflow offline."""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from auditor import run_audit
from auditor.report import to_dict


ROOT = Path(__file__).resolve().parents[1]


class SelfAuditGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow = (ROOT / ".github/workflows/readiness.yml").read_text(encoding="utf-8")
        # Only the project's self-audit Python block. No shell or Actions runner.
        step = workflow.split("- name: Self-audit ", 1)[1].split("- name:", 1)[0]
        block = step.split("python3 - <<'PY'\n", 1)[1].split("\n          PY\n", 1)[0]
        cls.script = textwrap.dedent(block)
        cls.report = to_dict(run_audit(ROOT, threshold=70))
        cls.reasons = cls.report["hard_fail_reasons"]

    def check_gate(self, should_pass, **changed):
        report = dict(self.report, **changed)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "readiness-report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            result = subprocess.run([sys.executable, "-I", "-S", "-"], cwd=tmp,
                                    input=self.script, text=True, capture_output=True,
                                    timeout=10)
        self.assertEqual(result.returncode == 0, should_pass, result.stderr)

    def test_accepts_the_actual_reason(self):
        self.assertEqual(len(self.reasons), 1)
        self.check_gate(True)

    def test_rejects_an_extra_reason_even_if_duplicated(self):
        self.check_gate(False, hard_fail_reasons=self.reasons + ["Unexpected failure"])
        self.check_gate(False, hard_fail_reasons=self.reasons * 2)

    def test_rejects_a_missing_or_reworded_reason(self):
        self.check_gate(False, hard_fail_reasons=[])
        self.check_gate(False, hard_fail_reasons=[self.reasons[0] + "!"])

    def test_rejects_another_answer_about_the_validator(self):
        for change in ({"status": "pass"}, {"summary": "A validator was found."}):
            checks = [dict(one, **change) if one["id"] == "validator_entrypoint" else one for one in self.report["checks"]]
            with self.subTest(change):
                self.assertNotEqual(checks, self.report["checks"])
                self.check_gate(False, checks=checks)
        self.check_gate(False, checks=[one for one in self.report["checks"] if one["id"] != "validator_entrypoint"])


if __name__ == "__main__":
    unittest.main()
