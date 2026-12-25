"""`migrate rehearse`: a repository's own tests before and after. Stand-in interpreters play pytest and pip."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from auditor.__main__ import main
from auditor.migrate import rehearse, rehearse_plugin
from auditor.migrate.prove import _run
from auditor.migrate.rehearse import rehearse_repo
from auditor.model import AuditError

STAND_IN = """#!{python}
import json, os, sys, time
args, about = sys.argv[1:], json.loads({about!r})
def files():
    return sorted(os.path.join(at, name) for at, _, names in os.walk(".") for name in names if ".git" not in at)
with open(about["log"], "a") as log:
    json.dump([args, dict(os.environ), files(), os.getcwd()], log)
    log.write("\\n")
if "-c" in args:
    print(json.dumps([about["sdk"], "3.12.1", [name for name in about["lacks"] if name in args]]))
    raise SystemExit
runs = about["runs"]
turn = sum('"pytest", "-p"' in line for line in open(about["log"])) - 1
run = runs[min(turn, len(runs) - 1)]
open("made-by-a-test", "w").close()
with open(os.environ["SLRA_OUTCOMES"], "w") as out:
    out.write(json.dumps({{"start": "a::last"}}) + "\\n")
    for test, outcome in run["tests"].items():
        said = "" if outcome == "passed" else about["says"].replace("HERE", os.getcwd())
        out.write(json.dumps({{"test": test, "outcome": outcome, "message": said}}) + "\\n")
    out.write(json.dumps({{"loaded": run["loaded"]}}) + "\\n")
    if run["end"] is not None:
        out.write(json.dumps({{"end": run["end"]}}) + "\\n")
print("last words")
time.sleep(run["sleeps"])
sys.exit(run["end"] or 0)
"""
CODE = "import bittensor as bt\n\n\ndef block(subtensor: bt.Subtensor) -> int:\n    return subtensor.get_current_block()\n"
LOADED = {"bittensor": "x", "adapter": ["net.bittensor_v10"]}


def run(tests: dict, *, end: int | None = 0, loaded: dict | None = None, sleeps: float = 0) -> dict:
    return {"tests": tests, "end": end, "loaded": LOADED if loaded is None else loaded, "sleeps": sleeps}


class RehearseCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.repo = self.root / "repo"
        self.write("net/__init__.py", "")
        self.write("net/chain.py", CODE)
        self.write("requirements.txt", "bittensor==10.5.0\n")
        self.said = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def stand_in(self, sdk: str, runs: list[dict], says: str = "", lacks: tuple[str, ...] = ()) -> Path:
        if os.name == "nt":
            self.skipTest("it starts by its #! line; bittensor's wallet has no package for Windows either")
        path = self.root / f"python-{sdk}"
        about = {"sdk": sdk, "runs": runs, "says": says, "lacks": lacks, "log": str(self.root / f"{sdk}.log")}
        path.write_text(STAND_IN.format(python=sys.executable, about=json.dumps(about)))
        path.chmod(0o755)
        return path

    def calls(self, sdk: str) -> list[list]:
        return [call for call in map(json.loads, (self.root / f"{sdk}.log").open()) if "-c" not in call[0]]

    def rehearse(
        self, one: list[dict], two: list[dict], says: str = "", **more: object
    ) -> rehearse.Rehearsal:
        pythons = {
            "v10_python": self.stand_in("10.5.0", one, says),
            "v11_python": self.stand_in("11.3.16", two, says),
        }
        return rehearse_repo(self.repo, **{**pythons, **more})


class CompareTests(RehearseCase):
    def test_the_same_tests_pass(self) -> None:
        tests = {"tests/test_a.py::test_one": "passed", "tests/test_a.py::test_two": "skipped"}
        result = self.rehearse([run(tests)], [run(tests)])
        self.assertEqual((result.exit_code, result.verdict), (0, "SAME"))
        self.assertEqual((len(result.passing), len(result.never), result.broken), (1, 1, ()))
        text = result.to_markdown()
        for said in ("**Result: SAME**", "bittensor 10.5.0", "bittensor 11.3.16", "net.bittensor_v10"):
            self.assertIn(said, text)
        self.assertEqual(json.loads(result.to_json())["counts"]["passed on both"], 1)

    def test_a_test_that_only_passes_on_10_is_broken(self) -> None:
        one = {"a::x": "passed", "a::y": "passed", "a::z": "passed"}
        result = self.rehearse(
            [run(one)], [run({"a::x": "passed", "a::y": "failed"})], says="no Axon in HERE"
        )
        self.assertEqual((result.exit_code, result.verdict), (1, "DIFFERENT"))
        self.assertEqual([(t.name, t.before, t.after) for t in result.broken],
                         [("a::y", "passed", "failed"), ("a::z", "passed", "not run")])  # fmt: skip
        self.assertIn("`a::y`", result.to_markdown())
        self.assertIn("no Axon in", result.to_markdown())
        self.assertNotIn("slra-rehearse", result.to_markdown())  # the folder of the copy says nothing

    def test_a_broken_test_gets_a_second_try(self) -> None:
        one = {"a::x": "passed", "a::y": "passed"}
        first = run({"a::x": "passed", "a::y": "failed"})
        result = self.rehearse([run(one)], [first, run({"a::y": "passed"})])
        self.assertEqual((result.exit_code, result.broken), (0, ()))
        self.assertEqual([test.name for test in result.unsteady], ["a::y"])
        self.assertIn("second try", result.to_markdown())
        self.assertEqual(self.calls("11.3.16")[1][0][-1], "a::y")  # only that one ran again

    def test_what_fails_before_says_nothing_about_the_migration(self) -> None:
        one = {"a::x": "passed", "a::y": "failed", "a::z": "failed"}
        two = {"a::x": "passed", "a::y": "error", "a::z": "passed", "a::new": "passed"}
        result = self.rehearse([run(one, end=1)], [run(two, end=1)])
        self.assertEqual(result.exit_code, 0)
        self.assertEqual([test.name for test in result.never], ["a::y"])
        self.assertEqual([test.name for test in result.only_after], ["a::new", "a::z"])
        self.assertIn("failed before the migration too", result.to_markdown())

    def test_a_file_that_no_longer_loads(self) -> None:
        one, two = run({"a.py::x": "passed", "b.py": "error"}), run({"a.py": "error", "b.py": "error"}, end=1)
        result = self.rehearse([one], [two], says="no Synapse")
        self.assertEqual([test.name for test in result.unloadable], ["a.py"])
        self.assertEqual([test.name for test in result.never], ["b.py"])
        self.assertIn("## No longer loads (1)", result.to_markdown())
        self.assertIn("no Synapse", result.to_markdown())

    def test_a_pass_that_shows_nothing(self) -> None:
        tests = {"a::x": "passed"}
        for loaded_10, loaded_11, said in (
            ({"bittensor": None, "adapter": []}, LOADED, "did not load bittensor"),
            (LOADED, {"bittensor": None, "adapter": []}, "did not load bittensor"),
        ):
            with self.subTest(said):
                result = self.rehearse([run(tests, loaded=loaded_10)], [run(tests, loaded=loaded_11)])
                self.assertEqual((result.exit_code, result.verdict), (1, "NOTHING SHOWN"))
                self.assertIn(said, result.to_markdown())
        result = self.rehearse([run({"a::x": "failed"}, end=1)], [run({"a::x": "failed"}, end=1)])
        self.assertEqual((result.exit_code, result.verdict), (1, "NOTHING SHOWN"))

    def test_a_run_that_does_not_end(self) -> None:
        tests = {"a::x": "passed"}
        crashed = self.rehearse([run(tests)], [run(tests, end=None)])
        self.assertEqual((crashed.exit_code, crashed.verdict), (1, "NOT FINISHED"))
        slow = self.rehearse([run(tests)], [run(tests, end=None, sleeps=30)], timeout=2)
        self.assertEqual((slow.exit_code, slow.verdict), (1, "NOT FINISHED"))
        self.assertIn("2 s", slow.to_markdown())
        self.assertIn("in `a::last`", slow.to_markdown())

    def test_names_with_a_random_part(self) -> None:
        """pytest makes a name from the values, and a uuid is another one in each run."""
        one, two = "7c01da3f-186c-4e58-b9f9-173867e92e93", "4abeac4f-a955-46ca-97d8-0157e52b7d6e"
        same = self.rehearse([run({f"a::x[{one}]": "passed"})], [run({f"a::x[{two}]": "passed"})])
        self.assertEqual((same.verdict, [test.name for test in same.tests]), ("SAME", ["a::x[<uuid>]"]))
        fails = self.rehearse([run({f"a::x[{one}]": "passed"})], [run({f"a::x[{two}]": "failed"})])
        self.assertEqual((fails.verdict, len(fails.broken)), ("DIFFERENT", 1))
        self.assertEqual(len(self.calls("11.3.16")), 2)  # no second try: the name is never the same
        fixed = self.rehearse([run({f"a::x[{one}]": "passed"})], [run({f"a::x[{one}]": "passed"})])
        self.assertEqual([test.name for test in fixed.tests], [f"a::x[{one}]"])

    def test_no_tests_and_wrong_options_are_errors(self) -> None:
        self.stand_in("10.5.0", [])  # skips on Windows, which a subtest would hide
        for end in (5, 4, 3):
            with self.subTest(end), self.assertRaises(AuditError) as caught:
                self.rehearse([run({}, end=end)], [run({}, end=end)])
        self.assertIn("last words", str(caught.exception))


class CopyTests(RehearseCase):
    TESTS = {"a::x": "passed"}

    def test_the_repository_stays_as_it_is(self) -> None:
        self.write(".env", "TOKEN=x")
        self.write(".git/config", "[remote]")
        self.write("venv/lib/x.py", "")
        self.write("own-env/pyvenv.cfg", "")
        before = {path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file()}
        self.rehearse([run(self.TESTS)], [run(self.TESTS)])
        self.assertEqual(before, {path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file()})
        (old,), (new,) = self.calls("10.5.0"), self.calls("11.3.16")
        self.assertEqual(old[2], ["./net/__init__.py", "./net/chain.py", "./requirements.txt"])
        self.assertEqual(sorted({*new[2]} - {*old[2]}), ["./net/bittensor_v10.py"])
        self.assertFalse(Path(old[3]).exists())  # the copies are gone afterwards

    def test_the_copies_have_a_new_history(self) -> None:
        """Some tests read .git/HEAD or ask git. The repository's own history may hold a token, so it is not copied."""
        self.write(".git/config", "[remote]")
        kept = self.root / "kept"
        self.rehearse([run(self.TESTS)], [run(self.TESTS)], keep=kept)
        for side in ("before", "after"):
            git = ["git", "-C", str(kept / side)]
            said = subprocess.run([*git, "log", "--format=%an %s"], capture_output=True, text=True)
            self.assertEqual(said.stdout, "rehearsal The code as it is tested\n")
            self.assertTrue((kept / side / ".git" / "HEAD").is_file())
            self.assertNotIn("[remote]", (kept / side / ".git" / "config").read_text())
        with mock.patch("auditor.migrate.rehearse.shutil.which", return_value=None):
            self.assertEqual(self.rehearse([run(self.TESTS)], [run(self.TESTS)]).verdict, "SAME")

    def test_the_tests_see_no_settings_of_the_user(self) -> None:
        with mock.patch.dict(os.environ, {"MY_API_KEY": "not for tests", "WANTED": "yes"}):
            self.rehearse([run(self.TESTS)], [run(self.TESTS)], env=("WANTED",), tests=("-k", "fast"))
        for sdk in ("10.5.0", "11.3.16"):
            args, env, _, _ = self.calls(sdk)[0]
            self.assertNotIn("MY_API_KEY", env)
            self.assertEqual(env["WANTED"], "yes")
            self.assertNotEqual(env["HOME"], os.environ.get("HOME"))
            self.assertEqual(args[-2:], ["-k", "fast"])

    def test_a_repository_that_was_migrated_already(self) -> None:
        before = self.root / "before"
        before.mkdir()
        (before / "old.py").write_text(CODE)
        result = self.rehearse([run(self.TESTS)], [run(self.TESTS)], baseline=before)
        self.assertEqual(self.calls("10.5.0")[0][2], ["./old.py"])
        self.assertEqual(
            self.calls("11.3.16")[0][2], ["./net/__init__.py", "./net/chain.py", "./requirements.txt"]
        )
        self.assertIsNone(result.changed)

    def test_the_copies_can_be_kept(self) -> None:
        kept = self.root / "kept"
        self.rehearse([run(self.TESTS)], [run(self.TESTS)], keep=kept)
        self.assertTrue((kept / "after" / "net" / "bittensor_v10.py").is_file())
        with self.assertRaisesRegex(AuditError, "not empty"):
            self.rehearse([run(self.TESTS)], [run(self.TESTS)], keep=kept)


class EnvironmentTests(RehearseCase):
    def test_bittensor_11_is_asked_for_although_places_are_left(self) -> None:
        """`apply` moves the pin last; with the old one in the copy, pip could not install 11 at all."""
        self.write("net/left.py", "from bittensor.core.chain_data import NoSuchThing\n")
        test = [run({"a::x": "passed"})]
        result = self.rehearse(test, test, keep=self.root / "kept")
        self.assertEqual(result.left, 1)
        self.assertIn("bittensor>=11.3", (self.root / "kept/after/requirements.txt").read_text())
        self.assertEqual((self.repo / "requirements.txt").read_text(), "bittensor==10.5.0\n")

    def test_a_conflict_is_named(self) -> None:
        says = (
            "ERROR: Cannot install bittensor<11.4 and sdk==1.0 because these package versions have conflicts.\n"
            "ERROR: ResolutionImpossible: for help visit https://pip.pypa.io/\n"
        )
        code = f"import sys; sys.stderr.write({says!r}); sys.exit(1)"
        with self.assertRaisesRegex(AuditError, "Cannot install bittensor<11.4 and sdk==1.0"):
            _run([sys.executable, "-c", code], timeout=60)

    def test_wrong_interpreters(self) -> None:
        good = [run({"a::x": "passed"})]
        with self.assertRaisesRegex(AuditError, "has bittensor 11.3.16"):
            rehearse_repo(self.repo, v10_python=self.stand_in("11.3.16", good), v11_python=sys.executable)
        with self.assertRaisesRegex(AuditError, "lacks pytest"):
            rehearse_repo(
                self.repo,
                v10_python=self.stand_in("10.5.0", good, lacks=("pytest",)),
                v11_python=sys.executable,
            )

    def test_what_is_installed(self) -> None:
        self.write("requirements-dev.txt", "pytest-asyncio\n")
        self.write("constraints.txt", "")
        self.write(
            "pyproject.toml", '[project]\nname = "n"\n[project.optional-dependencies]\ndev = []\ngpu = []\n'
        )
        self.assertEqual(
            rehearse.what_to_install(self.repo),
            ["-r", "requirements-dev.txt", "-r", "requirements.txt", "-e", ".[dev]"],
        )
        (self.repo / "pyproject.toml").write_text("[tool.black]\n")
        self.assertEqual(rehearse.what_to_install(self.repo)[4:], [])
        (self.repo / "pyproject.toml").write_text("[broken")
        self.assertEqual(rehearse.what_to_install(self.repo)[4:], [])


class CommandTests(RehearseCase):
    def test_the_command_line(self) -> None:
        tests = [run({"a::x": "passed"})]
        out = self.root / "report.md"
        words = ["migrate", "rehearse", str(self.repo), "--output", str(out)]
        words += ["--v10-python", str(self.stand_in("10.5.0", tests))]
        words += ["--v11-python", str(self.stand_in("11.3.16", tests)), "--", "-k", "x"]
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(main(words), 0)
        self.assertIn("**Result: SAME**", printed.getvalue())
        self.assertEqual(out.read_text(), printed.getvalue())
        self.assertIn("runs the code", self.said.getvalue())
        self.assertEqual(self.calls("11.3.16")[0][0][-2:], ["-k", "x"])

    def test_it_takes_no_address(self) -> None:
        with mock.patch("auditor.migrate.command.cloned_repo") as clone:
            self.assertEqual(main(["migrate", "rehearse", "https://github.com/a/b"]), 3)
        clone.assert_not_called()
        self.assertIn("runs the code", self.said.getvalue())


class PluginTests(unittest.TestCase):
    """The part that runs inside pytest, with reports as pytest makes them."""

    def report(self, when: str, outcome: str, **more: object) -> types.SimpleNamespace:
        crash = types.SimpleNamespace(message="AssertionError: 1 != 2\nmore")
        longrepr = types.SimpleNamespace(reprcrash=crash) if outcome == "failed" else None
        return types.SimpleNamespace(nodeid="t::x", when=when, outcome=outcome, longrepr=longrepr, **more)

    def outcome(self, *reports: types.SimpleNamespace) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "out")
            with mock.patch.object(rehearse_plugin, "_OUT", str(out)):
                with mock.patch("builtins.open", side_effect=OSError("disk gone")):  # as a test may do
                    rehearse_plugin.pytest_runtest_logstart("t::x", ())
                for report in reports:
                    rehearse_plugin.pytest_runtest_logreport(report)
                rehearse_plugin.pytest_sessionfinish(types.SimpleNamespace(config=object()), 1)
            tests, _, ended = rehearse.read_outcomes(out)
            self.assertEqual(rehearse._last_started(out), "t::x")
        self.assertEqual(ended, 1)
        return tests

    def test_outcomes(self) -> None:
        up, down = self.report("setup", "passed"), self.report("teardown", "passed")
        for middle, wanted in (
            (self.report("call", "passed"), "passed"),
            (self.report("call", "failed"), "failed"),
            (self.report("call", "skipped"), "skipped"),
            (self.report("call", "skipped", wasxfail="known"), "xfailed"),
        ):
            with self.subTest(wanted):
                self.assertEqual(self.outcome(up, middle, down)["t::x"][0], wanted)
        self.assertEqual(self.outcome(self.report("setup", "failed"), down)["t::x"][0], "error")
        both = self.outcome(up, self.report("call", "passed"), self.report("teardown", "failed"))
        self.assertEqual(both["t::x"], ("error", "AssertionError: 1 != 2"))


if __name__ == "__main__":
    unittest.main()
