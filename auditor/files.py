"""Repository walk and small text helpers. Read-only."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "site-packages",
    ".eggs",
    # A nested checkout of this auditor (the CI example's auditor-tool/)
    # must never be counted as part of the target: its tests/protocol
    # would otherwise inflate the target's score. Trade-off: a target
    # directory literally named auditor-tool is excluded from the audit;
    # rename it or audit it as the root path.
    "auditor-tool",
}

SKIP_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".whl",
    ".pyc",
    ".pyo",
    ".so",
    ".dll",
    ".exe",
    ".zip",
    ".gz",
    ".tgz",
    ".bz2",
    ".7z",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp4",
    ".mp3",
    ".wav",
    ".bin",
    ".lock",
}

SKIP_NAMES = {
    "poetry.lock",
    "Pipfile.lock",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.lock",
}

MAX_BYTES = 1_000_000
ENTRY_EXCLUDE = {
    "tests",
    "test",
    "testing",
    "docs",
    "doc",
    "__pycache__",
    "node_modules",
    "venv",
    ".venv",
    "dist",
    "build",
    ".git",
    ".tox",
    "site-packages",
}


@dataclass
class Repo:
    root: Path
    files: tuple[Path, ...]
    _cache: dict[Path, str | None] = field(default_factory=dict)

    def text(self, rel: Path) -> str | None:
        if rel not in self._cache:
            self._cache[rel] = read_text(self.root / rel)
        return self._cache[rel]

    def py_files(self) -> tuple[Path, ...]:
        return tuple(path for path in self.files if path.suffix.lower() == ".py")

    def abs(self, rel: Path) -> Path:
        return self.root / rel


def load_repo(path: Path) -> Repo:
    root = path.resolve()
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            name
            for name in dirnames
            if name not in SKIP_DIRS and not name.endswith(".egg-info")
        ]
        base = Path(dirpath)
        for name in filenames:
            if name in SKIP_NAMES:
                continue
            suffix = Path(name).suffix.lower()
            if suffix in SKIP_SUFFIXES:
                continue
            absolute = base / name
            if absolute.is_symlink():
                continue
            try:
                rel = absolute.relative_to(root)
            except ValueError:
                continue
            found.append(rel)
    found.sort(key=lambda item: item.as_posix())
    return Repo(root=root, files=tuple(found))


def read_text(path: Path, max_bytes: int = MAX_BYTES) -> str | None:
    try:
        if not path.is_file() or path.is_symlink():
            return None
        size = path.stat().st_size
        if size > max_bytes:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:1024]:
        return None
    return data.decode("utf-8", errors="replace")


def line_at(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def posix(rel: Path) -> str:
    text = rel.as_posix()
    return "." if text in {"", "."} else text


def entry_excluded(rel: Path) -> bool:
    return any(part.lower() in ENTRY_EXCLUDE or part.startswith(".") for part in rel.parts[:-1])
