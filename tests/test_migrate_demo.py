"""The example subnet's migration replays offline as recorded (examples/v10-subnet-demo)."""

import contextlib
import importlib.util
import io
import os
import re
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
        self.assertEqual(lines[-1], "All 9 steps as expected.")
        self.assertEqual(sum(line.endswith(" ok") for line in lines), 9, done.stdout)
        for line in (
            "2. apply adapter --adapter --write: exit 0 (expected 0) ok",
            "3. verify adapter --baseline before: exit 0 (expected 0) ok",
            "6. AI step: git apply ai-step.patch: exit 0 (expected 0) ok",
            "8. verify work --baseline before: exit 0 (expected 0) ok",
        ):
            self.assertIn(line, lines)

    def test_demo_replays_where_the_encoding_is_not_utf_8(self):
        # As on Windows, where a pipe has the encoding of the system.
        done = subprocess.run([sys.executable, str(DEMO), "--until", "tasks"], cwd=ROOT, capture_output=True, text=True,
                              timeout=600, env={**os.environ, "PYTHONIOENCODING": "cp1252"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_outputs_are_those_of_the_steps_and_the_readme_links_each(self):
        folder = ROOT / "examples" / "v10-subnet-demo"
        names = {path.name for path in (folder / "output").iterdir()}
        self.assertEqual(names, {
            "1-scan.md", "2-adapter-apply.md", "3-adapter-verify.md", "4-apply.md", "MIGRATION_TASKS.md",
            "migration_tasks.json", "7-apply-pin.md", "8-verify.md", "9-tasks-after.md",
        })
        readme = (folder / "README.md").read_text(encoding="utf-8")
        self.assertEqual({name for name in names if f"](output/{name})" not in readme}, set())

    def test_the_adapter_route_changes_import_lines_and_requirements_only(self):
        """What the README says about it, read from the recorded diff."""
        text = (ROOT / "examples" / "v10-subnet-demo" / "output" / "2-adapter-apply.md").read_text(encoding="utf-8")
        diff = text.split("```diff\n")[1].split("\n```")[0]
        gone = [line[1:] for line in re.findall(r"^-(?!--).*", diff, re.M)]
        self.assertEqual(len(gone), 4)
        self.assertEqual([line for line in gone if not line.startswith(("import ", "from "))], ["bittensor==10.5.0"])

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
        self.assertIn("needs bittensor 11.3", done.stdout + done.stderr)

    def test_needs_message_names_the_version_found(self):
        spec = importlib.util.spec_from_file_location("runtime_check_under_test", RUNTIME_CHECK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.needs_message("11.1.0"),
                         "needs bittensor 11.3 (found 11.1.0; see README: Runtime check)")
        self.assertEqual(module.needs_message(None),
                         "needs bittensor 11.3 (not installed; see README: Runtime check)")


if __name__ == "__main__":
    unittest.main()
