"""The GitHub Action wrapper (action.yml and auditor/action.py)."""

import contextlib
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor import action
from tests.fake_chain import Chain, served

ROOT = Path(__file__).resolve().parents[1]


class ActionRunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.output = self.tmp / "github_output"
        self.summary = self.tmp / "step_summary.md"
        self.runner_temp = self.tmp / "runner temp"
        self.runner_temp.mkdir()
        self.output.touch()
        self.summary.touch()

    def run_action(self, workspace=ROOT, **inputs):
        env = {
            "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_OUTPUT": str(self.output),
            "GITHUB_STEP_SUMMARY": str(self.summary),
            "RUNNER_TEMP": str(self.runner_temp),
        }
        values = {"command": "audit", "path": ".", "threshold": "80", "fail": "true", "report": ""}
        values.update(inputs)
        for key, value in values.items():
            env[f"INPUT_{key.upper()}"] = value
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = action.main(env)
        return code, out.getvalue()

    def outputs(self):
        pairs = {}
        for line in self.output.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            pairs[name] = value
        return pairs

    def test_audit_passes_on_complete_fixture(self):
        code, _ = self.run_action(path="examples/fixtures/complete")
        self.assertEqual(code, 0)
        self.assertEqual(self.outputs()["exit-code"], "0")
        self.assertIn("97.22", self.summary.read_text(encoding="utf-8"))

    def test_a_subnet_s_number_holds_the_code_against_the_chain(self):
        chain = Chain(7, repository="https://github.com/owner/x")
        with served(chain) as address:
            code, _ = self.run_action(path="examples/fixtures/complete", netuid="7", network=address)
            self.assertEqual(code, 0)
            self.assertIn("# Subnet 7 (Reverse): LOOK FIRST", self.summary.read_text(encoding="utf-8"))
            self.assertEqual(self.outputs()["exit-code"], "0")
            code, _ = self.run_action(path="examples/fixtures/complete", netuid="8", network=address)
            self.assertEqual(code, 2)
        for wrong in ({"netuid": "seven"}, {"netuid": "-1"}, {"netuid": "7", "command": "migrate-scan"}):
            code, said = self.run_action(path="examples/fixtures/complete", **wrong)
            self.assertEqual(code, 3)
            self.assertIn("netuid", said)

    def test_an_update_is_explained(self):
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(self.tmp / "repo")]
        (self.tmp / "repo").mkdir()
        subprocess.run([*git, "init", "-q"], check=True)
        for text in ("SHARE = 0.4\n", "SHARE = 0.2\n"):
            (self.tmp / "repo" / "reward.py").write_text(text, encoding="utf-8")
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "-q", "-m", "Faster"], check=True)
        code, _ = self.run_action(self.tmp / "repo", command="update", **{"from": "HEAD~1"})
        self.assertEqual((code, self.outputs()["exit-code"]), (1, "1"))
        text = self.summary.read_text(encoding="utf-8")
        self.assertIn("# Update leaflet: LOOK FIRST", text)
        self.assertIn("`SHARE`: `0.4` -> `0.2`", text)
        self.assertEqual(Path(self.outputs()["report"]).read_text(encoding="utf-8").strip() in text, True)
        self.assertNotIn("sarif", self.outputs())
        for wrong in ({"command": "update"}, {"command": "audit", "from": "HEAD~1"}, {"command": "update", "from": "--all"}):
            code, said = self.run_action(self.tmp / "repo", **wrong)
            self.assertEqual(code, 3, said)
            self.assertIn("from", said)

    def test_below_threshold_fails_the_step(self):
        code, _ = self.run_action(path="examples/fixtures/below")
        self.assertEqual(code, 1)
        self.assertEqual(self.outputs()["exit-code"], "1")

    def test_fail_false_reports_but_passes(self):
        code, out = self.run_action(path="examples/fixtures/below", fail="false")
        self.assertEqual(code, 0)
        self.assertIn("::notice::", out)
        self.assertIn("exited 1", out)
        self.assertEqual(self.outputs()["exit-code"], "1")

    def test_fail_input_case_insensitive(self):
        for spelling in ("False", "FALSE", " false "):
            with self.subTest(spelling=spelling):
                code, _ = self.run_action(path="examples/fixtures/below", fail=spelling)
                self.assertEqual(code, 0)
        code, out = self.run_action(path="examples/fixtures/below", fail="maybe")
        self.assertEqual(code, 3)
        self.assertIn("::error::", out)

    def test_tool_error_always_fails(self):
        code, out = self.run_action(path="no/such/dir", fail="false")
        self.assertEqual(code, 3)
        self.assertIn("::error::", out)
        self.assertIn("does not exist", out)

    def test_bad_inputs_are_refused(self):
        for inputs in ({"command": "deploy"}, {"threshold": "abc"}, {"threshold": "101"},
                       {"threshold": "-1"}, {"threshold": "nan"}, {"report": "a\nb.md"}):
            with self.subTest(inputs=inputs):
                code, out = self.run_action(**{"path": "examples/fixtures/complete", **inputs})
                self.assertEqual(code, 3)
                self.assertIn("::error::", out)

    def test_report_defaults_outside_the_workspace(self):
        code, _ = self.run_action(path="examples/fixtures/complete")
        self.assertEqual(code, 0)
        report = Path(self.outputs()["report"])
        self.assertTrue(str(report).startswith(str(self.runner_temp)), report)
        self.assertGreater(report.stat().st_size, 0)

    def test_default_reports_do_not_collide(self):
        self.run_action(path="examples/fixtures/complete")
        first = self.outputs()["report"]
        self.output.write_text("")
        self.run_action(path="examples/fixtures/below", fail="false")
        second = self.outputs()["report"]
        self.assertNotEqual(first, second)
        self.assertIn("97.22", Path(first).read_text(encoding="utf-8"))

    def test_report_parent_dirs_created(self):
        report = self.tmp / "new dir" / "sub" / "r.md"
        code, _ = self.run_action(path="examples/fixtures/complete", report=str(report))
        self.assertEqual(code, 0)
        self.assertGreater(report.stat().st_size, 0)
        self.assertEqual(self.outputs()["report"], str(report))

    def test_relative_paths_resolve_against_the_workspace(self):
        workspace = self.tmp / "workspace"
        shutil.copytree(ROOT / "examples" / "fixtures" / "complete", workspace / "sub")
        code, _ = self.run_action(workspace=workspace, path="sub", report="out/r.md")
        self.assertEqual(code, 0)
        self.assertGreater((workspace / "out" / "r.md").stat().st_size, 0)

    def test_migrate_scan_annotations(self):
        code, out = self.run_action(command="migrate-scan", path="examples/v10-subnet", fail="false")
        self.assertEqual(code, 0)
        self.assertEqual(self.outputs()["exit-code"], "1")
        self.assertIn("::warning file=examples/v10-subnet/neurons/miner.py,line=", out)
        self.assertLessEqual(out.count("::warning "), action.MAX_ANNOTATIONS)
        self.assertIn("Bittensor 11", self.summary.read_text(encoding="utf-8"))

    def test_annotations_capped(self):
        with mock.patch.object(action, "MAX_ANNOTATIONS", 5):
            code, out = self.run_action(command="migrate-scan", path="examples/v10-subnet", fail="false")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("::warning "), 5)
        self.assertIn("35 more", out)

    def test_annotations_follow_githubs_step_limit(self):
        # GitHub shows at most 10 warning annotations per step; the rest are counted in a notice
        code, out = self.run_action(command="migrate-scan", path="examples/v10-subnet", fail="false")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("::warning "), 10)
        self.assertIn("30 more", out)

    def test_a_scan_and_an_audit_come_with_a_file_for_code_scanning(self):
        for command, path in (("migrate-scan", "examples/v10-subnet"), ("audit", "examples/fixtures/below")):
            with self.subTest(command=command):
                self.output.write_text("", encoding="utf-8")
                self.run_action(command=command, path=path)
                outputs = self.outputs()
                self.assertEqual(outputs["sarif"], outputs["report"] + ".sarif")
                (run,) = json.loads(Path(outputs["sarif"]).read_text(encoding="utf-8"))["runs"]
                self.assertTrue(run["results"])
                self.assertIn(f"/{command}/", run["automationDetails"]["id"])
        self.output.write_text("", encoding="utf-8")
        self.run_action(command="migrate-tasks", path="examples/v10-subnet")
        self.assertNotIn("sarif", self.outputs())

    def test_migrate_tasks_writes_json_output(self):
        code, _ = self.run_action(command="migrate-tasks", path="examples/v10-subnet", fail="false")
        self.assertEqual(code, 0)
        outputs = self.outputs()
        self.assertEqual(outputs["exit-code"], "1")
        self.assertTrue(outputs["json"].endswith("migration_tasks.json"), outputs)
        self.assertTrue(Path(outputs["json"]).is_file())
        self.assertGreater(Path(outputs["report"]).stat().st_size, 0)


class HelperTests(unittest.TestCase):
    def test_escape_workflow_command_text(self):
        self.assertEqual(action.escape_data("50%\nx\r"), "50%25%0Ax%0D")
        self.assertEqual(action.escape_property("a:b,c"), "a%3Ab%2Cc")

    def test_summary_truncated_when_huge(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "summary.md"
            action.append_summary(path, "t", "x" * 2_000_000, limit=1000)
            text = path.read_text(encoding="utf-8")
            self.assertLess(path.stat().st_size, 1200)
            self.assertIn("truncated", text)
            self.assertTrue(text.startswith("## t\n"))

    def test_action_yml_passes_inputs_through_env(self):
        yml = (ROOT / "action.yml").read_text(encoding="utf-8")
        run_blocks = re.findall(r"run: \|\n((?:\s{8}.*\n)+)", yml)
        self.assertTrue(run_blocks)
        self.assertFalse(any("${{" in block for block in run_blocks))
        self.assertIn('"${SLRA_PYTHON:-python3}" -m auditor.action', yml)
        for name in ("command", "path", "threshold", "fail", "report"):
            self.assertIn(f"INPUT_{name.upper()}: ${{{{ inputs.{name} }}}}", yml)

    def test_action_yml_keeps_the_callers_python(self):
        # setup-python must not switch python3 for the caller's later steps
        yml = (ROOT / "action.yml").read_text(encoding="utf-8")
        setup = yml[yml.index("uses: actions/setup-python"):yml.index("- id: run")]
        self.assertIn("id: setup", yml[yml.index("steps:"):yml.index("- id: run")])
        self.assertIn("update-environment: false", setup)
        self.assertIn("SLRA_PYTHON: ${{ steps.setup.outputs.python-path }}", yml)


if __name__ == "__main__":
    unittest.main()
