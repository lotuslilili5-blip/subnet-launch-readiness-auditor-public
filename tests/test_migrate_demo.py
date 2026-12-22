"""The example subnet's migration replays offline as recorded (examples/v10-subnet-demo)."""

import contextlib
import importlib.util
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "v10-subnet-demo" / "run_demo.py"
RUNTIME_CHECK = ROOT / "examples" / "v10-subnet-demo" / "runtime_check.py"


@unittest.skipIf(shutil.which("git") is None, "the demo needs git")
class DemoTests(unittest.TestCase):
    def test_demo_replays(self):
        done = subprocess.run([sys.executable, str(DEMO)], cwd=ROOT, capture_output=True, text=True, timeout=600)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[-1], "All 7 steps as expected.")
        self.assertEqual(sum(line.endswith(" ok") for line in lines), 7, done.stdout)
        self.assertIn("4. AI step: git apply ai-step.patch: exit 0 (expected 0) ok", lines)
        self.assertIn("6. verify work --baseline before: exit 0 (expected 0) ok", lines)

    def test_update_refuses_a_run_that_did_not_go_as_expected(self):
        spec = importlib.util.spec_from_file_location("run_demo_under_test", DEMO)
        run_demo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run_demo)
        with tempfile.TemporaryDirectory() as tmp:
            run_demo.OUTPUT = Path(tmp) / "output"
            run_demo.PATCH = Path(tmp) / "missing.patch"
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = run_demo.main(["--update"])
            self.assertEqual(code, 1)
            self.assertFalse(run_demo.OUTPUT.exists(), out.getvalue())
            self.assertIn("output/ not updated", out.getvalue())



class RuntimeCheckTests(unittest.TestCase):
    @unittest.skipIf(importlib.util.find_spec("bittensor") is not None, "bittensor is installed here")
    def test_runtime_check_needs_bittensor(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = subprocess.run([sys.executable, str(RUNTIME_CHECK), tmp], capture_output=True, text=True,
                                  timeout=120)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("needs bittensor 11.1", done.stdout + done.stderr)

    def test_needs_message_names_the_version_found(self):
        spec = importlib.util.spec_from_file_location("runtime_check_under_test", RUNTIME_CHECK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.needs_message("11.3.16"),
                         "needs bittensor 11.1 (found 11.3.16; see README: Runtime check)")
        self.assertEqual(module.needs_message(None),
                         "needs bittensor 11.1 (not installed; see README: Runtime check)")


if __name__ == "__main__":
    unittest.main()
