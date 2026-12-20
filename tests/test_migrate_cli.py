"""`python3 -m auditor migrate scan`: dispatch, output and exit codes. Offline."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest.mock import patch

from auditor.__main__ import main
from auditor.migrate.report import SCHEMA


ROOT = Path(__file__).resolve().parents[1]
MARKER = "INVALID-TEST-ONLY-NOT-A-CREDENTIAL"
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}
Outcome = namedtuple("Outcome", "code out err")


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return Outcome(code, out.getvalue(), err.getvalue())


def cli(args, cwd):
    return subprocess.run([sys.executable, "-m", "auditor", *args], cwd=cwd, env=ENV,
                          capture_output=True, text=True, timeout=60)


class MigrateScanCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.v10 = self.tmp / "v10"
        self.v10.mkdir()
        (self.v10 / "app.py").write_text("import bittensor as bt\nbt.logging.info('hi')\n")
        self.clean = self.tmp / "clean"
        self.clean.mkdir()
        (self.clean / "app.py").write_text("import logging\nlogging.info('hi')\n")

    def test_json_report_exits_1_when_there_is_work(self):
        result = run(["migrate", "scan", str(self.v10), "--json"])
        self.assertEqual((result.code, result.err), (1, ""))
        data = json.loads(result.out)
        self.assertEqual(data["schema"], SCHEMA)
        self.assertEqual(data["target"], str(self.v10))
        self.assertEqual(data["summary"]["by_tier"]["A"], 1)

    def test_markdown_report_exits_0_when_clean(self):
        result = run(["migrate", "scan", str(self.clean)])
        self.assertEqual((result.code, result.err), (0, ""))
        self.assertTrue(result.out.startswith("# Bittensor 11 migration scan: "))
        self.assertIn("No Bittensor 10-only usage found.", result.out)

    def test_output_file_holds_the_printed_report(self):
        report = self.tmp / "scan.md"
        result = run(["migrate", "scan", str(self.v10), "--output", str(report)])
        self.assertEqual(result.code, 1)
        self.assertEqual(report.read_text(encoding="utf-8"), result.out)

    def test_input_errors_exit_3_without_a_report(self):
        cases = (
            (["migrate", "scan", str(self.tmp / "nope")],
             f"error: path does not exist: {self.tmp / 'nope'}\n"),
            (["migrate", "scan", str(self.v10 / "app.py")],
             f"error: path is not a directory: {self.v10 / 'app.py'}\n"),
            (["migrate", "scan"], "error: invalid arguments (see --help)\n"),
            (["migrate", "scan", str(self.v10), "--threshold", "80"],
             "error: invalid arguments (see --help)\n"),
            (["migrate", "scan", str(self.v10), "--output", str(self.clean)],
             "error: cannot process input or write report\n"),
        )
        for argv, message in cases:
            with self.subTest(argv=argv[2:]):
                self.assertEqual(run(argv), Outcome(3, "", message))

    def test_url_target_is_reported_as_the_url(self):
        url = "https://github.com/example/demo"

        @contextlib.contextmanager
        def fake_clone(value):
            self.assertEqual(value, url)
            yield self.v10

        with patch("auditor.migrate.command.cloned_repo", fake_clone):
            result = run(["migrate", "scan", url, "--json"])
        self.assertEqual(result.code, 1)
        self.assertEqual(json.loads(result.out)["target"], url)

    def test_invalid_url_is_refused_without_echoing_it(self):
        result = run(["migrate", "scan", f"https://{MARKER}@github.com/example/demo"])
        self.assertEqual(result, Outcome(3, "", "error: embedded URL credentials are not allowed\n"))

    def test_help_lists_the_scan_command(self):
        for args, expected in ((["migrate", "-h"], "scan"), (["migrate", "scan", "--help"], "--json")):
            with self.subTest(args=args):
                done = cli(args, ROOT)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(expected, done.stdout)


class MigrateTasksCommandTests(unittest.TestCase):
    V10 = 'import bittensor as bt\nsub = bt.Subtensor("finney")\ngraph = sub.metagraph(1)\n'

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = self.tmp / "work"
        self.work.mkdir()
        (self.work / "a.py").write_text(self.V10)

    def test_markdown_is_printed_and_work_exits_1(self):
        result = run(["migrate", "tasks", str(self.work)])
        self.assertEqual((result.code, result.err), (1, ""))
        self.assertTrue(result.out.startswith("# Bittensor 11 migration tasks: "), result.out[:80])
        self.assertIn("- [ ] **T1**", result.out)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["a.py"])  # nothing written into the target

    def test_json_has_the_tasks_schema(self):
        result = run(["migrate", "tasks", str(self.work), "--json"])
        self.assertEqual(result.code, 1)
        data = json.loads(result.out)
        self.assertEqual((data["schema"], data["target"]), ("slra-migrate-tasks/1", str(self.work)))
        self.assertEqual(data["tasks"][0]["kind"], "B-SUBTENSOR")

    def test_out_writes_the_markdown_and_the_json_beside_it(self):
        out = self.tmp / "report" / "MIGRATION_TASKS.md"  # its directory is made
        result = run(["migrate", "tasks", str(self.work), "--out", str(out)])
        self.assertEqual((result.code, result.err), (1, ""))
        beside = out.parent / "migration_tasks.json"
        self.assertTrue(out.read_text(encoding="utf-8").startswith("# Bittensor 11 migration tasks: "))
        self.assertEqual(json.loads(beside.read_text(encoding="utf-8"))["summary"]["tasks"], 1)
        self.assertIn(str(out), result.out)
        self.assertIn(str(beside), result.out)
        self.assertNotIn("- [ ]", result.out)

    def test_a_clean_tree_exits_0(self):
        (self.work / "a.py").write_text("import logging\nlogging.info('hi')\n")
        result = run(["migrate", "tasks", str(self.work)])
        self.assertEqual(result.code, 0)
        self.assertIn("No migration tasks:", result.out)

    def test_input_errors_exit_3(self):
        cases = (
            (["--baseline", str(self.tmp / "missing")], "baseline is not a local directory"),
            (["--out", str(self.tmp / "x.md"), "--json"], "invalid arguments"),
            (["--out", str(self.tmp / "migration_tasks.json")], "migration_tasks.json is written beside it"),
        )
        for extra, message in cases:
            with self.subTest(extra=extra):
                result = run(["migrate", "tasks", str(self.work), *extra])
                self.assertEqual((result.code, result.out), (3, ""))
                self.assertIn(message, result.err)
        result = run(["migrate", "tasks", str(self.tmp / "missing")])
        self.assertEqual((result.code, result.err), (3, f"error: path does not exist: {self.tmp / 'missing'}\n"))

    def test_help_lists_the_tasks_command(self):
        done = cli(["migrate", "-h"], ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("tasks", done.stdout)
        done = cli(["migrate", "tasks", "--help"], ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--out", done.stdout)


class LegacyAuditTests(unittest.TestCase):
    def test_a_directory_named_migrate_is_still_audited(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(ROOT / "examples/fixtures/complete", Path(tmp) / "migrate")
            done = cli(["migrate", "--threshold", "80", "--json"], tmp)
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual((data["hard_fail"], data["exit_code"]), (False, 0))

    def test_the_complete_fixture_still_passes(self):
        done = cli(["examples/fixtures/complete", "--threshold", "80"], ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
