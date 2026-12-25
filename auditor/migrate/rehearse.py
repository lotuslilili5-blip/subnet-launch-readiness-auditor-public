"""Run a repository's own tests before and after its migration, and compare them test by test.

The one command that runs the code of a repository: its owner asks for it by name. It works on two copies:
one as it is, with bittensor 10, and one that ``apply --adapter`` changed, with bittensor 11.3. The tests see
an empty home folder and none of the user's settings, so no wallet and no key; nothing else holds them back.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from ..model import AuditError
from ..secrets import safe_snippet
from .apply import apply_repo
from .deps import V11, admits
from .prove import _ABOUT, _ENVIRONMENT, PYTHON, _run, _say, requirements
from .scan import DEP_SPEC

PASSED, NOT_RUN = "passed", "not run"
WARNING = (
    "rehearse runs the code of this repository: its tests, and what installing it runs. It works on copies "
    "and hands over no wallet, no .env file and none of your settings, but it is no sandbox."
)
_PLUGIN = Path(__file__).with_name("rehearse_plugin.py")
_LEFT_OUT = frozenset(
    ".git .hg .svn .venv venv __pycache__ node_modules .tox .nox .eggs .mypy_cache .pytest_cache "
    ".ruff_cache".split()
)
_SETTINGS = re.compile(r"\.env(?!\.(example|sample|template|dist)$)(\..+)?$")
_REQUIREMENTS = re.compile(r"((dev|tests?)[-_])?requirements([-_.](dev|tests?|ci))?\.txt")
_EXTRAS = ("dev", "test", "tests", "testing")
_UUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b")
_AGAIN = 200  # more tests than this do not get a second try
_SHOWN = 50

Outcomes = dict[str, tuple[str, str]]


@dataclass(frozen=True)
class Test:
    """One test, by pytest's name for it, with how it ended on each side."""

    name: str
    before: str
    after: str
    message: str = ""


@dataclass(frozen=True)
class Run:
    """The tests on one side."""

    sdk: str
    python: str
    bittensor: bool  # whether the tests loaded it
    adapter: tuple[str, ...]
    stopped: str | None  # why the run has no end
    outcomes: Outcomes


@dataclass(frozen=True)
class Rehearsal:
    target: str
    before: Run
    after: Run
    unsteady: tuple[Test, ...]  # passed on 11 at the second try
    changed: int | None  # files that the migration changed or added; None: it was made before
    left: int  # places that the migration left as they are

    @property
    def tests(self) -> tuple[Test, ...]:
        names = sorted({*self.before.outcomes, *self.after.outcomes})
        none = (NOT_RUN, "")
        return tuple(
            Test(name, self.before.outcomes.get(name, none)[0], *self.after.outcomes.get(name, none))
            for name in names
        )

    @property
    def passing(self) -> tuple[Test, ...]:
        return tuple(test for test in self.tests if test.before == test.after == PASSED)

    @property
    def broken(self) -> tuple[Test, ...]:
        again = {test.name for test in self.unsteady}
        return tuple(t for t in self.tests if t.before == PASSED != t.after and t.name not in again)

    @property
    def only_after(self) -> tuple[Test, ...]:
        return tuple(test for test in self.tests if test.before != PASSED == test.after)

    @property
    def unloadable(self) -> tuple[Test, ...]:
        """Files, not tests: pytest names a file when it cannot even read the tests in it."""
        return tuple(
            t for t in self.tests if t.before == NOT_RUN and t.after == "error" and "::" not in t.name
        )

    @property
    def never(self) -> tuple[Test, ...]:
        others = {test.name for test in self.unloadable}
        return tuple(t for t in self.tests if PASSED not in (t.before, t.after) and t.name not in others)

    @property
    def verdict(self) -> str:
        if self.before.stopped or self.after.stopped:
            return "NOT FINISHED"
        if self.broken:
            return "DIFFERENT"
        used = self.before.bittensor and self.after.bittensor
        return "SAME" if used and (self.passing or self.unsteady) else "NOTHING SHOWN"

    @property
    def exit_code(self) -> int:
        return 0 if self.verdict == "SAME" else 1

    def to_json(self) -> str:
        def side(run: Run) -> dict:
            about = {"bittensor": run.sdk, "python": run.python, "stopped": run.stopped}
            return about | {"tests loaded bittensor": run.bittensor, "adapter": list(run.adapter)}

        lists = {"no longer loads": self.unloadable, "broken": self.broken, "second try": self.unsteady}
        lists |= {"passed only after": self.only_after, "passed on neither": self.never}
        report = {
            "schema": "slra-migrate-rehearse/1",
            "target": self.target,
            "verdict": self.verdict,
            "exit_code": self.exit_code,
            "before": side(self.before),
            "after": side(self.after),
            "changed_files": self.changed,
            "places_left": self.left,
            "counts": {"passed on both": len(self.passing)}
            | {name: len(some) for name, some in lists.items()},
            "tests": {name: [vars(test) for test in some] for name, some in lists.items()},
        }
        return json.dumps(report, indent=2, ensure_ascii=False) + "\n"

    def to_markdown(self) -> str:
        before, after = self.before, self.after
        ran = "The tests of this repository ran on this computer, on copies: "
        if self.changed is None:
            ran += "the code before the migration, and the migrated code."
        else:
            ran += f"as they are, and after `migrate apply --adapter` ({_count(self.changed, 'file')} changed or added"
            ran += f", {_count(self.left, 'place')} left as it was)." if self.left == 1 else (
                f", {self.left} places left as they were)." if self.left else ")."
            )  # fmt: skip
        lines = [
            "# Rehearsal: the repository's own tests on both versions",
            "",
            f"Target: `{self.target}`",
            "",
        ]
        lines += [f"**Result: {self.verdict}**. {self._meaning()}", "", ran, ""]
        lines += ["| | Before | After |", "|---|---|---|"]
        lines += [f"| SDK | bittensor {before.sdk} | bittensor {after.sdk} |"]
        lines += [f"| Python | {before.python} | {after.python} |"]
        used = [("yes" if run.bittensor else "no") for run in (before, after)]
        if after.adapter:
            used[1] += ", through " + ", ".join(f"`{name}`" for name in after.adapter)
        lines += [f"| The tests loaded bittensor | {used[0]} | {used[1]} |"]
        passed = [sum(how == PASSED for how, _ in run.outcomes.values()) for run in (before, after)]
        lines += [f"| Tests that passed | {passed[0]} | {passed[1]} |", ""]
        lines += self._list("No longer loads", self.unloadable)
        lines += self._list("Passed before, not after", self.broken)
        lines += self._list(
            "Passed after at the second try", self.unsteady,
            "They failed in the whole run and passed when they ran again: chance, or they depend on each other.",
        )  # fmt: skip
        lines += self._list(
            "Passed on neither", self.never,
            "Skipped, or failed before the migration too: they say nothing about it.",
        )  # fmt: skip
        lines += self._list("Passed only after", self.only_after)
        lines += ["This compares what the tests check, and nothing that they do not. Test on a test network"]
        lines += ["before you switch."]
        return "\n".join(lines) + "\n"

    def _meaning(self) -> str:
        if self.verdict == "NOT FINISHED":
            return " ".join(
                f"With bittensor {run.sdk}, {run.stopped}."
                for run in (self.before, self.after)
                if run.stopped
            )
        if self.verdict == "DIFFERENT":
            return f"{_count(len(self.broken), 'test')} passed before the migration and not after it."
        if self.verdict == "SAME":
            return f"Every test that passed before the migration passed after it: {len(self.passing) + len(self.unsteady)}."
        if not self.passing and not self.unsteady:
            return "No test passed before the migration."
        return "The tests did not load bittensor on both sides, so they say nothing about the migration."

    def _list(self, title: str, tests: Sequence[Test], what: str = "") -> list[str]:
        if not tests:
            return []
        lines = [f"## {title} ({len(tests)})", "", *([what, ""] if what else [])]
        for test in tests[:_SHOWN]:
            how = f"{test.before} before, {test.after} after"
            said = f": {safe_snippet(test.message, 300)}" if test.message else ""
            lines.append(f"- `{safe_snippet(test.name, 300)}`: {how}{said}")
        if len(tests) > _SHOWN:
            lines.append(f"- and {len(tests) - _SHOWN} more (`--json` lists all)")
        return [*lines, ""]


def rehearse_repo(
    target: Path,
    *,
    baseline: Path | None = None,
    v10_python: str | Path | None = None,
    v11_python: str | Path | None = None,
    python: str | Path | None = None,
    install: Sequence[str] | None = None,
    tests: Sequence[str] = (),
    env: Iterable[str] = (),
    timeout: float = 1800.0,
    keep: Path | None = None,
) -> Rehearsal:
    """Run the tests of ``target`` on both sides. With ``baseline``, ``target`` is migrated already."""
    if keep is not None and keep.exists() and (not keep.is_dir() or any(keep.iterdir())):
        raise AuditError(f"{keep} is not empty: --keep names a new folder")
    with tempfile.TemporaryDirectory(prefix="slra-rehearse-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp).resolve() if keep is None else keep.absolute()
        work.mkdir(parents=True, exist_ok=True)
        before, after = work / "before", work / "after"
        _copy(target if baseline is None else baseline, before)
        _copy(target, after)
        changed, left = None, 0
        if baseline is None:
            applied = apply_repo(after, adapter=True, write=True, force=True, pins_now=True)
            copies = applied.adapter.copies if applied.adapter is not None else ()
            changed, left = len(applied.changed) + len(copies), len(applied.remaining)
        with ThreadPoolExecutor(2) as pool:
            one = pool.submit(_side, before, "<11", v10_python, python, install)
            two = pool.submit(_side, after, DEP_SPEC, v11_python, python, install)
            sides = [(before, *one.result()), (after, *two.result())]
        for folder in (before, after):
            _new_history(folder)
        given = {name: os.environ[name] for name in (*_ENVIRONMENT, *env) if name in os.environ}
        runs = []
        for folder, interpreter, sdk, version in sides:  # one after the other: tests may want the same port
            _say(f"Running the tests with bittensor {sdk} ...")
            runs.append(_tests(folder, interpreter, sdk, version, tests, given, timeout))
        runs = _same_names(*runs)
        result = Rehearsal(str(target), runs[0], runs[1], (), changed, left)
        if result.verdict == "DIFFERENT" and len(result.broken) <= _AGAIN:
            names = [
                test.name for test in result.broken if test.after != NOT_RUN and "<uuid>" not in test.name
            ]
            if names:
                _say(f"Running {_count(len(names), 'test')} again ...")
                again = _tests(*sides[1], names, given, timeout, strict=False).outcomes
                steady = tuple(t for t in result.broken if again.get(t.name, ("", ""))[0] == PASSED)
                result = Rehearsal(str(target), runs[0], runs[1], steady, changed, left)
        return result


def _copy(source: Path, to: Path) -> None:
    def left_out(folder: str, names: list[str]) -> set[str]:
        out = {name for name in names if name in _LEFT_OUT or _SETTINGS.fullmatch(name)}
        return out | {name for name in names if Path(folder, name, "pyvenv.cfg").is_file()}

    try:
        shutil.copytree(source, to, symlinks=True, ignore=left_out)
    except shutil.Error as error:
        path, _, why = error.args[0][0]
        raise AuditError(f"cannot copy {path}: {why}") from error


def _new_history(folder: Path) -> None:
    """Give a copy a git history of one commit: tests may read .git/HEAD. Its own may hold a token and is not copied."""
    git = shutil.which("git")
    if git is None:
        return
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env |= {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }  # no hook and no filter of the user's
    who = ["-c", "user.name=rehearsal", "-c", "user.email=rehearsal@localhost", "-c", "gc.auto=0"]
    try:
        for words in (
            ["init", "--quiet"],
            ["add", "--all"],
            [*who, "commit", "--quiet", "--allow-empty", "--message", "The code as it is tested"],
        ):
            _run([git, *words], timeout=300, env=env, cwd=folder)
    except AuditError as error:
        _say(f"The copy {folder.name} has no git history: {error}")


# --------------------------------------------------------------------------
# an interpreter with the SDK, the repository's packages and pytest
# --------------------------------------------------------------------------


def what_to_install(root: Path) -> list[str]:
    """What pip gets for this repository: its requirement files, and itself if it is a package."""
    words = []
    for path in sorted(root.glob("*.txt")):
        if _REQUIREMENTS.fullmatch(path.name):
            words += ["-r", path.name]
    try:
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        project = {}
    if "project" in project or "build-system" in project or (root / "setup.py").is_file():
        about = project.get("project")
        offered = about.get("optional-dependencies") if isinstance(about, dict) else None
        extras = [name for name in _EXTRAS if isinstance(offered, dict) and name in offered]
        words += ["-e", f".[{','.join(extras)}]" if extras else "."]
    return words


def _side(
    root: Path, spec: str, given: str | Path | None, base: str | Path | None, install: Sequence[str] | None
) -> tuple[Path, str, str]:
    """The interpreter for this copy, with the versions of bittensor and of Python that it has."""
    later = spec != "<11"
    needs = requirements(V11, own_calls=True) if later else {}
    if given is not None:
        python = Path(os.path.abspath(shutil.which(str(given)) or given))
    else:
        folder = root.with_name(f"python-{root.name}")
        python = folder / PYTHON
        words = what_to_install(root) if install is None else list(install)
        _say(
            f"Installing bittensor{spec} and {' '.join(words) or 'nothing else'} for the code {root.name} ..."
        )
        try:
            _run([base or sys.executable, "-m", "venv", folder], timeout=300)
            pip = [python, "-m", "pip", "--disable-pip-version-check", "--no-input", "install", "--quiet"]
            without_git = {**os.environ, "SETUPTOOLS_SCM_PRETEND_VERSION": "0.0.0"}  # the copy has no .git
            wanted = [f"bittensor{spec}", "pytest", *needs.values()]
            _run([*pip, *words, *wanted], timeout=3600, env=without_git, cwd=root)
        except AuditError as error:
            option = "--v11-python" if later else "--v10-python"
            raise AuditError(
                f"could not install what the code {root.name} needs: {error} "
                f"(--install says what to install, {option} names an interpreter that has it all)"
            ) from error
    try:
        sdk, version, missing = json.loads(_run([python, "-B", "-c", _ABOUT, "pytest", *needs], timeout=120))
    except ValueError as error:
        raise AuditError(f"cannot run {python}: it does not answer like Python") from error
    if not admits(spec, sdk):
        raise AuditError(f"{python} has bittensor {sdk}; the code {root.name} needs bittensor{spec}")
    if missing:
        raise AuditError(f"{python} lacks {', '.join(missing)}")
    return python, sdk, version


# --------------------------------------------------------------------------
# the tests
# --------------------------------------------------------------------------


def _tests(
    root: Path, python: Path, sdk: str, version: str, words: Sequence[str], given: dict[str, str],
    timeout: float, *, strict: bool = True,
) -> Run:  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="slra-tests-", ignore_cleanup_errors=True) as tmp:
        home, out, plugin = Path(tmp, "home"), Path(tmp, "outcomes"), Path(tmp, "plugin")
        home.mkdir()
        plugin.mkdir()
        shutil.copy(_PLUGIN, plugin / "slra_outcomes.py")
        env = given | {"HOME": str(home), "USERPROFILE": str(home), "SLRA_OUTCOMES": str(out)}
        env |= {"PYTHONPATH": str(plugin), "PATH": f"{python.parent}{os.pathsep}{given.get('PATH', '')}"}
        command = [
            python,
            "-B",
            "-m",
            "pytest",
            "-p",
            "slra_outcomes",
            "--continue-on-collection-errors",
            *words,
        ]
        said, stopped = _watched([str(word) for word in command], root, env, timeout, Path(tmp, "said"))
        found, loaded, end = read_outcomes(out)
        if stopped is None and end is None:
            stopped = "the run broke off"
        if stopped is not None and (last := _last_started(out)):
            stopped += f" in `{safe_snippet(last, 300)}`"
    if strict and stopped is None and end not in (0, 1):
        why = "found no test" if end == 5 else "could not run the tests"
        last = " / ".join(line.strip() for line in said.splitlines()[-3:] if line.strip())
        raise AuditError(
            f"pytest {why} with bittensor {sdk}: {safe_snippet(last.replace(str(root), '.'), 300)}"
        )
    outcomes = {name: (how, message.replace(str(root), ".")) for name, (how, message) in found.items()}
    used = any(one["bittensor"] is not None for one in loaded)
    adapter = tuple(sorted({name for one in loaded for name in one["adapter"]}))
    return Run(sdk, version, used, adapter, stopped, outcomes)


def read_outcomes(path: Path) -> tuple[Outcomes, list[dict], int | None]:
    """How each test ended, what was loaded, and pytest's exit code if it came to an end."""
    outcomes: Outcomes = {}
    loaded, end = [], None
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else ():
        try:
            what = json.loads(line)
        except ValueError:
            continue  # cut off in the middle
        if "test" in what:  # a later part of the same test counts if it is worse: a failed teardown
            old = outcomes.get(what["test"])
            if old is None or what["outcome"] != PASSED:
                outcomes[what["test"]] = (what["outcome"], what["message"])
        elif "loaded" in what:
            loaded.append(what["loaded"])
        elif "end" in what:
            end = what["end"]
    return outcomes, loaded, end


def _same_names(before: Run, after: Run) -> tuple[Run, Run]:
    """Both runs, with one name for a test whose name has a new uuid in it each time."""
    sides = [{}, {}]
    for own, other, names in ((before, after, sides[0]), (after, before, sides[1])):
        for name in own.outcomes.keys() - other.outcomes.keys():
            if (plain := _UUID.sub("<uuid>", name)) != name:
                names.setdefault(plain, []).append(name)
    shared = [plain for plain in sides[0].keys() & sides[1].keys() if all(len(s[plain]) == 1 for s in sides)]
    new = [{names[plain][0]: plain for plain in shared} for names in sides]
    return tuple(
        replace(run, outcomes={names.get(name, name): how for name, how in run.outcomes.items()})
        for run, names in zip((before, after), new)
    )


def _last_started(path: Path) -> str:
    """The test in which a run without an end stopped."""
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = [line for line in text.splitlines() if line.startswith('{"start"') and line.endswith("}")]
    return json.loads(lines[-1])["start"] if lines else ""


def _watched(
    command: list[str], root: Path, env: dict[str, str], timeout: float, log: Path
) -> tuple[str, str | None]:
    """Run it to its end or to the time limit, then end what it has started; what it said, and why it stopped."""
    stopped = None
    with log.open("wb") as said:
        try:
            run = subprocess.Popen(
                command, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=said, stderr=said,
                start_new_session=True,
            )  # fmt: skip
        except OSError as error:
            raise AuditError(f"cannot run {command[0]}: {error.strerror or error}") from error
        try:
            run.wait(timeout)
        except subprocess.TimeoutExpired:
            stopped = f"the tests did not finish in {timeout:g} s (--timeout)"
        finally:
            _end(run)
    return log.read_text(encoding="utf-8", errors="replace"), stopped


def _end(run: subprocess.Popen) -> None:
    if os.name == "nt":
        run.kill()
    else:
        try:
            os.killpg(run.pid, signal.SIGKILL)  # servers that a test left running as well
        except (ProcessLookupError, PermissionError):
            pass
    run.wait()


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"
