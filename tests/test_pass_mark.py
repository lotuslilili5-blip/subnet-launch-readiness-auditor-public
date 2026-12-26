"""One pass mark, wherever the audit is started from."""

import contextlib
import inspect
import io
import json
import re
import unittest
from pathlib import Path

from auditor import run_audit
from auditor.__main__ import main
from auditor.model import PASS_MARK
from auditor.tools import audit_launch_readiness

ROOT = Path(__file__).resolve().parents[1]


class PassMarkTests(unittest.TestCase):
    def test_every_entrance_has_the_same_mark(self):
        self.assertEqual(PASS_MARK, 80)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main([str(ROOT / "examples/fixtures/complete"), "--json"])
        self.assertEqual(json.loads(out.getvalue())["threshold"], PASS_MARK)
        self.assertEqual(inspect.signature(run_audit).parameters["threshold"].default, PASS_MARK)
        self.assertEqual(inspect.signature(audit_launch_readiness).parameters["threshold"].default, PASS_MARK)
        hook = (ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
        self.assertIn(f'"--threshold", "{PASS_MARK:g}"', hook)
        action = (ROOT / "action.yml").read_text(encoding="utf-8")
        self.assertEqual(re.search(r'threshold:.*?default: "([^"]*)"', action, re.S)[1], f"{PASS_MARK:g}")


if __name__ == "__main__":
    unittest.main()
