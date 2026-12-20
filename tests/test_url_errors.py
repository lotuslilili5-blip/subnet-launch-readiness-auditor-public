"""Check CLI error privacy offline. All inputs are intentionally invalid placeholders."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor.__main__ import main
from auditor.remote import cloned_repo


ROOT = Path(__file__).resolve().parents[1]
MARKER = "INVALID-TEST-ONLY-NOT-A-CREDENTIAL"
URL = f"https://github.com/{MARKER}/demo"


class UrlErrorTests(unittest.TestCase):
    def check_error(self, code, out, err, path, category):
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertFalse(path.exists())
        self.assertNotIn(MARKER, out + err)
        self.assertEqual(err, f"error: {category}\n")

    def test_invalid_url_cli_never_echoes_input(self):
        cases = (
            (f"http://{MARKER}@github.com/example/demo", "unsupported URL scheme (https required)"),
            (f"https://{MARKER}@github.com/example/demo", "embedded URL credentials are not allowed"),
            (f"https://{MARKER}.invalid/example/demo", "unsupported URL host"),
            (f"{URL}?q={MARKER}", "URL query or fragment is not allowed"),
            (f"{URL}#{MARKER}", "URL query or fragment is not allowed"),
            (f"{URL}/extra", "invalid repository path"),
            (f"https://[{MARKER}/demo", "malformed URL"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.json"
            for url, category in cases:
                with self.subTest(category=category):
                    # An empty executable search path also keeps a regression offline.
                    result = subprocess.run(
                        [sys.executable, "-B", "-S", "-m", "auditor", url,
                         "--json", "--output", str(report)],
                        cwd=ROOT, capture_output=True, text=True, timeout=10,
                        env={**os.environ, "PATH": tmp},
                    )
                    self.check_error(result.returncode, result.stdout, result.stderr,
                                     report, category)

    def test_clone_failures_hide_git_output_and_exception_details(self):
        failed = subprocess.CompletedProcess(["git", URL], 128, MARKER, "fatal: " + MARKER)
        for error, category in (
            (None, "Git clone failed"),
            (subprocess.TimeoutExpired(["git", URL], 120, stderr=MARKER), "Git clone timed out"),
            (OSError(MARKER), "could not start Git"),
            (subprocess.CalledProcessError(1, ["git", URL], stderr=MARKER), "Git clone failed"),
            (ValueError(MARKER), "Git clone failed"),
            (RuntimeError(MARKER), "Git clone failed"),
        ):
            with self.subTest(error=type(error).__name__), tempfile.TemporaryDirectory() as tmp:
                report = Path(tmp) / "report.json"
                out, err = io.StringIO(), io.StringIO()
                with patch("auditor.remote.subprocess.run", return_value=failed,
                           side_effect=error) as git, contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    code = main([URL, "--json", "--output", str(report)])
                git.assert_called_once()
                self.check_error(code, out.getvalue(), err.getvalue(), report, category)

    def test_valid_url_keeps_the_normalized_shallow_clone_command(self):
        with patch("auditor.remote.subprocess.run") as git:
            git.return_value.returncode = 0
            with cloned_repo("https://github.com/example/demo.git/") as dest:
                self.assertEqual(git.call_args.args[0], [
                    "git", "clone", "--depth", "1", "--",
                    "https://github.com/example/demo.git", str(dest),
                ])
                self.assertEqual(git.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
            self.assertFalse(dest.parent.exists())
