"""Is the installed command the same tool as this folder?

usage: python3 tools/check_install.py [COMMAND ...]    (default: subnet-auditor)

Both work on copies of the example subnet, in a new folder that holds nothing else. Each run has to end with
the right exit code, and the reports and the files afterwards have to be the same. Python's standard library
only.
"""

from __future__ import annotations

import difflib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLED, MODULE = "subnet-auditor migrate ", "python3 -m auditor migrate "
RUNS = (  # with the exit code: 1 means that there is work left
    (0, "--version"),
    (0, str(ROOT / "examples" / "fixtures" / "complete"), "--json"),
    (1, "migrate", "scan", "keep"),
    (0, "migrate", "apply", "keep", "--adapter", "--write", "--force"),
    (0, "migrate", "verify", "keep", "--json"),
    (0, "migrate", "tasks", "keep"),
    (1, "migrate", "apply", "move", "--scaffold", "--write", "--force", "--json"),
    (1, "migrate", "tasks", "move", "--baseline", "keep"),
)


def work(
    command: list[str], folder: Path, env: dict[str, str]
) -> tuple[list[tuple[int, str]], dict[str, bytes]]:
    """The exit code and the output of every run, and the files afterwards."""
    for name in ("keep", "move"):
        shutil.copytree(
            ROOT / "examples" / "v10-subnet", folder / name, ignore=shutil.ignore_patterns("*.pyc")
        )
    ended = []
    for _, *arguments in RUNS:
        run = subprocess.run([*command, *arguments], cwd=folder, env=env, capture_output=True)
        text = (run.stdout + run.stderr).decode("utf-8", "backslashreplace")
        ended.append((run.returncode, text.replace(INSTALLED, MODULE)))
    files = {path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file()}
    return ended, {name: path.read_bytes() for name, path in files.items() if "__pycache__" not in name}


def main(command: list[str]) -> int:
    started = shutil.which(command[0])
    if started is None:
        print(f"{command[0]} is not installed, or its folder is not on the PATH")
        return 1
    alone = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
    with tempfile.TemporaryDirectory() as folder:
        one, two = Path(folder, "installed"), Path(folder, "here")
        installed, left = work([started, *command[1:]], one, alone)
        here, right = work([sys.executable, "-m", "auditor"], two, {**alone, "PYTHONPATH": str(ROOT)})
    good = True
    for (wanted, *arguments), (code, text), (code_here, text_here) in zip(RUNS, installed, here):
        if code == wanted and (code, text) == (code_here, text_here):
            print(f"exit {code}, the same: {' '.join(arguments)}")
            continue
        good = False
        print(f"NOT AS IT SHOULD BE, exit {code}, here {code_here}, right {wanted}: {' '.join(arguments)}")
        lines, lines_here = text.splitlines(), text_here.splitlines()
        diff = list(difflib.unified_diff(lines_here, lines, "here", "installed", n=1, lineterm=""))
        print("\n".join(diff[:20] or lines[:40]))
    changed = sorted(name for name in left.keys() | right.keys() if left.get(name) != right.get(name))
    print(f"files afterwards: {len(right)}, {f'DIFFERENT: {changed}' if changed else 'the same'}")
    return 0 if good and not changed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or ["subnet-auditor"]))
