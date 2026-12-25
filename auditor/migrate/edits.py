"""Exact text edits for migration rewrites.

``ast`` reports columns as UTF-8 byte offsets; edits work on the decoded text in
character offsets. A rewritten file keeps its BOM and its line breaks, which
are counted the way Python's tokenizer counts them (``\\r\\n``, ``\\r``, ``\\n``).
"""

from __future__ import annotations

import bisect
import difflib
import re
from collections.abc import Iterable
from dataclasses import dataclass

_LINE_BREAK = re.compile(r"\r\n|\r|\n")
_DIFF_LINE = re.compile(r"[^\n]*\n|[^\n]+$")  # git splits diff lines on \n only
_BOM = "\ufeff"


class EditConflict(ValueError):
    """Two edits touch the same text, or an edit lies outside the text."""


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class Source:
    text: str  # decoded, without the BOM
    bom: bool
    newline: str  # the file's first line break, "\n" when it has none
    line_starts: tuple[int, ...]  # character offset where each line starts; index 0 is line 1

    @classmethod
    def from_bytes(cls, data: bytes) -> Source:
        text = data.decode("utf-8")  # strict: a lossy decode would corrupt the file on write
        bom = text.startswith(_BOM)
        if bom:
            text = text[1:]
        first = _LINE_BREAK.search(text)
        starts = (0, *(match.end() for match in _LINE_BREAK.finditer(text)))
        return cls(text, bom, first.group() if first else "\n", starts)

    def line_start(self, line: int) -> int:
        return self.line_starts[line - 1]

    def line_end(self, line: int) -> int:
        """Offset just past the line's break, or the end of the text."""
        return self.line_starts[line] if line < len(self.line_starts) else len(self.text)

    def line_of(self, offset: int) -> int:
        return bisect.bisect_right(self.line_starts, offset)

    def offset(self, line: int, byte_col: int) -> int:
        """Character offset of an ``ast`` position (1-based line, UTF-8 byte column)."""
        start = self.line_start(line)
        prefix = self.text[start : self.line_end(line)].encode("utf-8")[:byte_col]
        return start + len(prefix.decode("utf-8"))

    def to_bytes(self, text: str) -> bytes:
        return ((_BOM if self.bom else "") + text).encode("utf-8")


def apply_edits(text: str, edits: Iterable[Edit]) -> str:
    """Apply non-overlapping edits; an insertion at a range's start goes before it."""
    ordered = sorted(edits, key=lambda edit: (edit.start, edit.end))
    reach = 0  # end of the furthest replaced range so far
    inserted_at: int | None = None
    for edit in ordered:
        if not 0 <= edit.start <= edit.end <= len(text):
            raise EditConflict(f"edit {edit.start}:{edit.end} lies outside the text")
        if edit.start < reach:
            raise EditConflict(f"edit {edit.start}:{edit.end} overlaps another")
        if edit.start == edit.end:
            if inserted_at == edit.start:
                raise EditConflict(f"two insertions at {edit.start}")
            inserted_at = edit.start
        else:
            reach = edit.end
    for edit in reversed(ordered):
        text = text[: edit.start] + edit.text + text[edit.end :]
    return text


def unified_diff(path: str, old: str, new: str) -> str:
    """A ``git apply``-able diff of one file; empty when nothing changed."""
    if old == new:
        return ""
    return _diff(_DIFF_LINE.findall(old), _DIFF_LINE.findall(new), f"a/{path}", f"b/{path}")


def new_file_diff(path: str, text: str) -> str:
    """A ``git apply``-able diff that creates ``path`` holding ``text``."""
    return _diff([], _DIFF_LINE.findall(text), "/dev/null", f"b/{path}") if text else ""


def _diff(old: list[str], new: list[str], old_name: str, new_name: str) -> str:
    lines = difflib.unified_diff(old, new, old_name, new_name, n=3)
    out: list[str] = []
    for line in lines:
        out.append(line)
        if not line.endswith("\n"):
            out.append("\n\\ No newline at end of file\n")
    return "".join(out)
