"""An installed copy: `uvx`, `pipx install` or `pip install`, from PyPI or from git, gives `subnet-auditor`.

CI installs it for real and compares it with this folder (readiness.yml). What needs no network is here:
the package is what it says, and the commands that the tool suggests start the copy that suggests them.
"""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import auditor
from auditor import mcp
from auditor.__main__ import main
from auditor.invocation import quoted
from auditor.migrate.scaffold import plan_scaffold
from auditor.migrate.scan import load_sdk
from auditor.tools import TOOLS

ROOT = Path(__file__).resolve().parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
NAME, MODULE = "subnet-auditor", "python3 -m auditor"
STARTED = {
    "/home/me/.local/bin/subnet-auditor": NAME,
    "/venv/Scripts/subnet-auditor.exe": NAME,
    "/src/auditor/__main__.py": MODULE,
    "-c": MODULE,
    "": MODULE,
}


def run(started: str, *arguments: object) -> str:
    """What the tool prints when it is started like that."""
    out = io.StringIO()
    argv = [str(argument) for argument in arguments]
    with mock.patch.object(sys, "argv", [started, *argv]), contextlib.redirect_stdout(out):
        try:
            main(argv)
        except SystemExit as end:
            assert not end.code, end.code
    return out.getvalue()


def printed(encoding: str, *arguments: object) -> str:
    """What the tool writes where there is only this encoding."""
    out = io.TextIOWrapper(io.BytesIO(), encoding=encoding)
    with mock.patch.object(sys, "stdout", out):
        try:
            main([str(argument) for argument in arguments])
        except SystemExit as end:
            assert not end.code, end.code
        out.flush()
    return out.buffer.getvalue().decode(encoding)


class HookTests(unittest.TestCase):
    """What `pre-commit` finds in this repository: it installs the package and starts the entry."""

    def hooks(self) -> dict[str, list[str]]:
        text = (ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
        found = {}
        for hook in re.split(r"^- ", text, flags=re.M)[1:]:
            fields = dict(re.findall(r"^\s*(\w+): (.+)$", hook, flags=re.M))
            self.assertEqual((fields["language"], fields["pass_filenames"]), ("python", "false"))
            found[fields["id"]] = shlex.split(fields["entry"]) + json.loads(fields.get("args", "[]"))
        return found

    def outcome(self, hook: str, files: dict[str, str]) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text, encoding="utf-8")
            command, *argv = self.hooks()[hook]
            self.assertEqual(command, NAME)
            out = io.StringIO()
            with contextlib.chdir(tmp), contextlib.redirect_stdout(out):
                return main(argv), out.getvalue()

    def test_a_commit_that_calls_what_11_lacks_is_stopped(self) -> None:
        old = "import bittensor as bt\nprint(bt.Subtensor().get_current_block())\n"
        code, out = self.outcome("bittensor-11", {"miner.py": old})
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("miner.py:2:7: A-BLOCK "), out)
        self.assertEqual(self.outcome("bittensor-11", {"miner.py": old.replace("get_current_block()", "block")})[0], 0)

    def test_the_audit_is_a_gate_at_80(self) -> None:
        code, out = self.outcome("launch-readiness", {"README.md": "# A subnet\n"})
        self.assertEqual(code, 2)
        self.assertIn("Static gate: HARD FAIL", out)
        self.assertEqual(self.hooks()["launch-readiness"][-2:], ["--threshold", "80"])


class PackageTests(unittest.TestCase):
    def test_the_commands_start_the_tool_and_its_server(self) -> None:
        scripts = PROJECT["project"]["scripts"]
        self.assertEqual(scripts, {NAME: "auditor.__main__:main", mcp.COMMAND: "auditor.mcp:main"})
        for command, start in ((NAME, main), (mcp.COMMAND, mcp.main)):
            module, _, function = scripts[command].partition(":")
            self.assertIs(getattr(importlib.import_module(module), function), start)

    def test_it_brings_no_other_package(self) -> None:
        self.assertEqual(PROJECT["project"]["dependencies"], [])

    def test_it_holds_the_tool_and_not_the_tests_or_examples(self) -> None:
        self.assertEqual(PROJECT["tool"]["flit"]["module"]["name"], "auditor")

    def test_the_readme_asks_for_the_same_python(self) -> None:
        self.assertEqual(PROJECT["project"]["requires-python"], ">=3.11")
        self.assertIn("Python 3.11 or newer", (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_the_version_is_the_one_of_the_code(self) -> None:
        self.assertEqual(PROJECT["project"]["dynamic"], ["version"])
        self.assertEqual(run(MODULE, "--version"), f"{NAME} {auditor.__version__}\n")

    def test_the_readme_has_the_line_that_installs_it(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"\nuvx {NAME} migrate scan ", text)
        self.assertIn(f"\npipx install {NAME}\n", text)
        self.assertIn(f"git+{PROJECT['project']['urls']['Source']}", text)  # the newest state, before a release

    def test_no_page_asks_for_the_long_line(self) -> None:
        source = f"git+{PROJECT['project']['urls']['Source']}"
        pages = [*(ROOT / "docs").glob("*.md"), *(ROOT / "web").glob("*.html"), *(ROOT / "web").glob("*.js")]
        self.assertGreater(len(pages), 6)
        self.assertEqual([one.name for one in pages if source in one.read_text(encoding="utf-8")], [])


class ReleaseTests(unittest.TestCase):
    """What goes to PyPI. A version there can never be changed, so it is looked at before."""

    PAGE = (ROOT / PROJECT["project"]["readme"]).read_text(encoding="utf-8")
    WORKFLOW = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")

    def test_the_links_of_its_page_work_outside_the_repository(self) -> None:
        targets = re.findall(r"\]\(([^)\s]+)", self.PAGE)
        self.assertGreater(len(targets), 5)
        self.assertEqual([one for one in targets if not one.startswith("https://")], [])
        home = PROJECT["project"]["urls"]["Source"] + "/blob/main/"
        files = [one.removeprefix(home).partition("#")[0] for one in targets if one.startswith(home)]
        self.assertTrue(files)
        self.assertEqual([one for one in files if not (ROOT / one).is_file()], [])

    def test_the_commands_of_its_page_exist(self) -> None:
        lines = re.findall(rf"^(?:uvx )?{NAME} (.+?)(?: +#.*)?$", self.PAGE, flags=re.M)
        self.assertGreater(len(lines), 4)
        for line in lines:
            words = shlex.split(line)
            asked = words[: 2 if words[0] == "migrate" else 1 if words[0] in ("update", "watch", "timeline") else 0]
            with self.subTest(line):
                told = run(NAME, *asked, "--help")
                for option in (word for word in words if word.startswith("--")):
                    self.assertIn(option, told)

    def test_the_changelog_begins_with_this_version(self) -> None:
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^## (.+)$", text, flags=re.M)[0], auditor.__version__)
        newest = text.split("\n## ")[1]
        named = re.findall(r"`((?:check|explain|list|show|lookup|plan|scan|apply|verify)_\w+)`", newest)
        self.assertEqual([name for name in named if name not in TOOLS], [])  # the questions of the MCP server

    def test_it_is_started_by_hand_and_from_main_only(self) -> None:
        asked = self.WORKFLOW.partition("\non:\n")[2].partition("\n\n")[0]
        self.assertEqual(asked.strip(), "workflow_dispatch:")
        self.assertEqual(self.WORKFLOW.count("if: github.ref == 'refs/heads/main'"), 1)

    def test_only_the_step_that_publishes_may_speak_for_the_repository(self) -> None:
        """No password and no token: PyPI believes this one job, and that job runs none of our code."""
        before, _, publish = self.WORKFLOW.partition("\n  publish:\n")
        self.assertNotIn("id-token", before)
        self.assertIn("\npermissions:\n  contents: read\n", before)
        self.assertIn("    environment: pypi\n    permissions:\n      id-token: write\n", publish)
        self.assertNotIn("run:", publish)
        self.assertNotIn("checkout", publish)
        self.assertNotIn("secrets.", self.WORKFLOW)
        for action in re.findall(r"uses: (\S+)", self.WORKFLOW):
            self.assertRegex(action, r"@[0-9a-f]{40}$")


class SuggestedCommandTests(unittest.TestCase):
    """A command in a report is there to be copied."""

    def setUp(self) -> None:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.subnet = folder / "subnet"
        shutil.copytree(ROOT / "examples" / "v10-subnet", self.subnet)

    def test_they_start_the_copy_that_suggests_them(self) -> None:
        asked = {
            ("scan",): "migrate apply",
            ("apply",): "migrate scan",
            ("verify",): "migrate apply",
            ("tasks",): "migrate verify",
            ("tasks", "--json"): "migrate verify",
        }
        for started, name in STARTED.items():
            for (command, *options), suggested in asked.items():
                with self.subTest(started=started, command=command, options=options):
                    text = run(started, "migrate", command, self.subnet, *options)
                    self.assertIn(f"{name} {suggested} ", text)
                    other = MODULE if name == NAME else f"{NAME} "
                    self.assertNotIn(other, text)

    def test_the_command_that_lists_the_tasks_again(self) -> None:
        for started, name in STARTED.items():
            with self.subTest(started=started):
                text = run(started, "migrate", "tasks", self.subnet)
                self.assertIn(f"`{name} migrate tasks {quoted(str(self.subnet))}`", text)

    def test_a_folder_is_quoted_as_the_system_needs_it(self) -> None:
        # cmd.exe knows only double quotes, and a backslash needs none.
        for system, spaced, plain in (
            ("posix", "'my subnet'", "subnet"),
            ("nt", '"my subnet"', "C:\\me\\subnet"),
        ):
            with self.subTest(system=system), mock.patch.object(os, "name", system):
                self.assertEqual((quoted("my subnet"), quoted(plain)), (spaced, plain))

    def test_a_folder_with_a_space_is_one_argument(self) -> None:
        subnet = self.subnet.rename(self.subnet.with_name("my subnet"))
        for command in ("scan", "apply", "verify", "tasks"):
            with self.subTest(command=command):
                suggested = re.findall(
                    rf"`{NAME} migrate \w+ ([^`]+)`", run(NAME, "migrate", command, subnet)
                )
                self.assertTrue(suggested)
                self.assertEqual([a for a in suggested if not a.startswith(quoted(str(subnet)))], [])

    def test_the_help_shows_how_it_was_started(self) -> None:
        for started, name in STARTED.items():
            with self.subTest(started=started):
                self.assertIn(f"usage: {name} [-h]", run(started, "--help"))
                self.assertIn(f"usage: {name} migrate scan [-h]", run(started, "migrate", "scan", "--help"))

    def test_generated_files_are_the_same_however_it_was_started(self) -> None:
        # `verify` compares them with what it would generate itself, maybe on another computer.
        made = []
        for started in STARTED:
            with mock.patch.object(sys, "argv", [started]):
                made.append([(file.path, file.text) for file in plan_scaffold(self.subnet, load_sdk()).files])
        self.assertTrue(made[0])
        self.assertEqual(made, [made[0]] * len(STARTED))


class WindowsCheckoutTests(unittest.TestCase):
    """Git for Windows ends the lines of its checkouts with \\r\\n, those of the tool too when pipx installs it."""

    def test_the_tool_writes_the_same_adapter(self) -> None:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        for path in (ROOT / "auditor").rglob("*"):
            if path.suffix in (".py", ".json"):
                copy = folder / "windows" / path.relative_to(ROOT)
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        ended = {}
        for tool in (ROOT, folder / "windows"):
            work = folder / f"for-{tool.name}"
            shutil.copytree(ROOT / "examples" / "v10-subnet", work / "subnet")
            ended[tool] = [
                subprocess.run(
                    [sys.executable, "-B", "-m", "auditor", "migrate", *command.split()],
                    cwd=work,
                    env={**os.environ, "PYTHONPATH": str(tool)},
                    capture_output=True,
                )
                for command in ("apply subnet --adapter --write --force", "verify subnet")
            ]
            self.assertEqual([run.returncode for run in ended[tool]], [0, 0], tool)
        here, there = ([run.stdout for run in runs] for runs in ended.values())
        self.assertEqual(here, there)


class TerminalTests(unittest.TestCase):
    """The reports have an arrow and a dash. A file that Windows writes for `> report.md` may have no place for them."""

    def test_a_character_that_is_missing_is_escaped(self) -> None:
        subnet = ROOT / "examples" / "v10-subnet"
        for encoding in ("ascii", "cp437", "cp1252"):
            for arguments in (("migrate", "--help"), ("migrate", "scan", subnet)):
                with self.subTest(encoding=encoding, arguments=arguments):
                    text, escaped = printed("utf-8", *arguments), printed(encoding, *arguments)
                    self.assertIn("\\u2192", escaped)
                    self.assertEqual(
                        re.sub(r"\\u([0-9a-f]{4})", lambda found: chr(int(found[1], 16)), escaped), text
                    )

    def test_a_json_report_says_the_same(self) -> None:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        subnet = folder / "sous-r\N{LATIN SMALL LETTER E WITH ACUTE}seau \N{ROCKET}"
        shutil.copytree(ROOT / "examples" / "fixtures" / "complete", subnet)
        text = printed("utf-8", subnet, "--json")
        self.assertIn(subnet.name, text)
        for encoding in ("ascii", "cp437", "cp1252"):
            with self.subTest(encoding=encoding):
                self.assertEqual(json.loads(printed(encoding, subnet, "--json")), json.loads(text))


if __name__ == "__main__":
    unittest.main()
