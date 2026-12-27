"""Ask git about a repository without starting a program that the repository names.

A folder that came with its ``.git`` (an archive, a shared disk) has git settings of its own,
and some of them are commands: ``gpg.program`` for signed commits, ``core.fsmonitor`` and
``filter.*`` for ``git status``, ``remote.*.uploadpack`` for objects that are not there. A
clone from GitHub brings no such settings.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

# What `git lfs install --local` writes. The program is the user's own git-lfs.
_LFS = frozenset({"git-lfs clean -- %f", "git-lfs filter-process"})


def run(
    root: Path, *args: str, timeout: float, given: bytes = b""
) -> subprocess.CompletedProcess[bytes] | None:
    """The finished git command, or None where git is not installed. Raises as ``subprocess`` does.

    ``given`` is what the command reads from its input."""
    git = shutil.which("git")
    if git is None:
        return None
    env = {
        **os.environ,
        "LC_ALL": "C",
        "LANGUAGE": "",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_LAZY_FETCH": "1",  # git 2.44; before that, no protocol to fetch with does the same
        "GIT_ALLOW_PROTOCOL": "none",
    }
    command = [git, "-c", "core.fsmonitor=false", "--no-optional-locks", "--no-pager", "-C", str(root), *args]
    return subprocess.run(command, input=given, capture_output=True, env=env, timeout=timeout, check=False)


def head_time(root: Path) -> int | None:
    """When HEAD was committed. `git log` could check its signature, with a program from the settings."""
    done = _quietly(root, "cat-file", "commit", "HEAD")
    for line in (done or b"").partition(b"\n\n")[0].split(b"\n"):
        if line.startswith(b"committer "):
            seconds = line.split()[-2:-1]
            return int(seconds[0]) if seconds and seconds[0].isdigit() else None
    return None


def commit_count(root: Path) -> int | None:
    done = _quietly(root, "rev-list", "--count", "HEAD")
    return int(done) if done and done.strip().isdigit() else None


def _quietly(root: Path, *args: str) -> bytes | None:
    try:
        done = run(root, *args, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return None if done is None or done.returncode else done.stdout


def filters(root: Path, timeout: float) -> list[str]:
    """The settings of the repository itself (not of the user) whose program `git status` would start."""
    done = run(root, "config", "--show-scope", "--null", "--get-regexp", r"^filter\..*\.(clean|process)$",
               timeout=timeout)  # fmt: skip
    if done is None or done.returncode == 1:  # none is set
        return []
    if done.returncode:
        raise subprocess.SubprocessError("git config failed")
    parts = done.stdout.decode("utf-8", "replace").split("\0")
    found = set()
    for scope, entry in zip(parts[::2], parts[1::2]):
        name, _, value = entry.partition("\n")
        if scope in ("local", "worktree") and value and value not in _LFS:
            found.add(name)
    return sorted(found)
