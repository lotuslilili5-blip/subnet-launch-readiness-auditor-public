"""Two versions of a repository, read from git alone: nothing is checked out and nothing is run."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from auditor import gitread
from auditor.files import MAX_BYTES
from auditor.model import AuditError
from auditor.remote import validate_github_url

_MISSING = (
    "git does not have all files of these versions here: fetch them, or give the address of the repository"
)
_REVISION = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./\-]*(?:[~^][0-9]*)*")


def committed(root: Path, commit: str) -> int:
    """The second at which that version was committed."""
    head = git(root, "cat-file", "commit", commit).partition(b"\n\n")[0]
    found = re.search(rb"(?m)^committer .* (\d+) [+-]\d+$", head)
    if found is None:
        raise AuditError("the commit does not say when it was made")
    return int(found.group(1))


def changed(root: Path, old: str, new: str) -> list[str]:
    """The names of the files that differ."""
    names = git(root, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", old, new).split(b"\0")
    return [os.fsdecode(name) for name in names if name]


def commit(root: Path, name: str) -> str:
    if _REVISION.fullmatch(name):
        done = run(root, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")
        if done is not None and done.returncode == 0:
            return done.stdout.decode().strip()
    raise AuditError(f"the repository has no commit {name[:80]!r} (a tag, a branch or a commit is asked for)")


def run(root: Path, *args: str, given: bytes = b"") -> subprocess.CompletedProcess[bytes] | None:
    try:
        return gitread.run(root, *args, timeout=60, given=given)
    except (OSError, subprocess.SubprocessError):
        return None


def git(root: Path, *args: str, given: bytes = b"") -> bytes:
    done = run(root, *args, given=given)
    if done is None or done.returncode:
        raise AuditError("git could not read the repository")
    return done.stdout


def texts(root: Path, version: str, wanted: list[str]) -> dict[str, str | None]:
    """The texts of the files in that version; None for one that is too large or no text."""
    found: dict[str, str | None] = {}
    small: dict[str, bytes] = {}
    for at in range(0, len(wanted), 200):
        listed = git(
            root,
            "ls-tree",
            "-r",
            "-l",
            "-z",
            version,
            "--",
            *(f":(literal){one}" for one in wanted[at : at + 200]),
        )
        for entry in filter(None, listed.split(b"\0")):
            described, _, name = entry.partition(b"\t")
            mode, kind, blob, size = described.split()
            if kind != b"blob" or mode == b"120000":
                continue
            if not size.isdigit():
                raise AuditError(_MISSING)
            found[os.fsdecode(name)] = None
            if int(size) <= MAX_BYTES:
                small[os.fsdecode(name)] = blob
    contents = _blobs(root, set(small.values()))
    for name, blob in small.items():
        try:
            found[name] = contents[blob].decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    return found


def _blobs(root: Path, wanted: set[bytes]) -> dict[bytes, bytes]:
    """The contents of many files with one start of git."""
    names = sorted(wanted)
    found = {}
    for first in range(0, len(names), 500):
        some = names[first : first + 500]
        data, at = git(root, "cat-file", "--batch", given=b"\n".join(some) + b"\n"), 0
        for name in some:
            head, _, _ = data[at : at + 200].partition(b"\n")
            told = head.split()
            if len(told) != 3 or told[:2] != [name, b"blob"]:
                raise AuditError(_MISSING)
            start = at + len(head) + 1
            at = start + int(told[2]) + 1
            found[name] = data[start : at - 1]
    return found


def before(root: Path, new: str, days: int) -> str:
    """The version that was the newest one that many days ago."""
    moment = int(time.time()) - days * 86400
    done = run(root, "rev-list", "-1", "--first-parent", f"--before=@{moment} +0000", new)
    if done is None or done.returncode or not done.stdout.strip():
        raise AuditError(f"the history that is here does not go back {days} days")
    return done.stdout.decode().strip()


@contextmanager
def fetched(url: str, old: str, new: str, days: int = 0) -> Iterator[tuple[Path, str, str, Path]]:
    """Both versions of a GitHub repository, and the messages between them, in a folder that is cleaned up.

    With ``days`` the old version is the one of that many days ago."""
    address = validate_github_url(url)
    for name in (new,) if days else (old, new):
        if not _REVISION.fullmatch(name):
            raise AuditError(f"{name[:80]!r} is no tag, branch or commit")
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    # After a fetch git tidies up in the background, from 2.54 on for as little as two packs: it would still write
    # into the folder while that is removed.
    alone = ("-c", "maintenance.auto=false", "-c", "gc.auto=0")

    def call(*args: str) -> None:
        subprocess.run(
            ["git", *alone, *args],
            capture_output=True,
            check=True,
            timeout=120,
            env=env,
            stdin=subprocess.DEVNULL,
        )

    with tempfile.TemporaryDirectory(prefix="auditor-update-") as folder:
        root, history = Path(folder, "repo"), Path(folder, "history")

        def fetch(name: str) -> str:
            try:
                call("-C", str(root), "fetch", "-q", "--depth", "1", address, name)
            except (OSError, subprocess.SubprocessError):
                raise AuditError(
                    "git could not fetch these versions (GitHub wants whole commit ids)"
                ) from None
            return commit(root, "FETCH_HEAD")

        def messages(*of: str) -> None:
            """The history without any file; the leaflet says so where it is missing."""
            try:
                call("init", "-q", "--bare", str(history))
                call("-C", str(history), "remote", "add", "origin", address)
                call("-C", str(history), "fetch", "-q", "--filter=tree:0", "--no-tags", "origin", *of)
            except (OSError, subprocess.SubprocessError):
                pass

        try:
            call("init", "-q", str(root))
        except (OSError, subprocess.SubprocessError):
            raise AuditError("git could not make a folder for these versions") from None
        if days:
            new = fetch(new)
            messages(new)
            old = fetch(before(history, new, days))
        else:
            old, new = fetch(old), fetch(new)
            messages(old, new)
        yield root, old, new, history
