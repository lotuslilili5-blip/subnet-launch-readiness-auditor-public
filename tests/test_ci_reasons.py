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

    def check_gate(self, reasons, should_pass):
        report = dict(self.report, hard_fail_reasons=reasons)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "readiness-report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            result = subprocess.run([sys.executable, "-I", "-S", "-"], cwd=tmp,
                                    input=self.script, text=True, capture_output=True,
                                    timeout=10)
        self.assertEqual(result.returncode == 0, should_pass, result.stderr)

    def test_accepts_the_two_actual_reasons(self):
        self.assertEqual(len(self.reasons), 2)
        self.check_gate(self.reasons, True)
        self.check_gate(self.reasons[::-1], True)

    def test_rejects_an_extra_reason_even_if_duplicated(self):
        self.check_gate(self.reasons + ["Unexpected failure"], False)
        self.check_gate(self.reasons + self.reasons[:1], False)

    def test_rejects_a_missing_reason(self):
        self.check_gate(self.reasons[:1], False)
        self.check_gate(self.reasons[1:], False)

    def test_rejects_rewording_either_reason(self):
        for index in range(2):
            changed = self.reasons.copy()
            changed[index] += "!"
            self.check_gate(changed, False)
