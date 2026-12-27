"""What was read of the chain's past, kept on this computer. A final block does not change, and the public node that
keeps the history gives out only so much of it in a minute: the second subnet that is asked for costs next to nothing.
"""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path

SCHEMA = "slra-past/1"
_MOST = 1000  # blocks, a year and a half of every twelfth hour


def usual_place() -> Path | None:
    """None for a user without a home, as in some containers: nothing is kept then."""
    try:
        return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "slra" / "held-back.json"
    except RuntimeError:
        return None


def _share(value: object) -> bool:
    return value is None or type(value) in (int, float) and 0 <= value <= 1


def _block(kept: object) -> bool:
    match kept:
        case [int(), dict() as held]:
            return all(map(_share, held.values()))
    return False


def _turn(kept: object) -> bool:
    match kept:
        case [int(), int(), before, after]:
            return None not in (before, after) and _share(before) and _share(after)
    return False


class Memory:
    """``blocks``: the hash of a block -> [its second, {netuid: the part held back}]; ``turns``: "netuid", and the hashes
    of the two samples around a step -> [its block, its second, the part at the block before it, and at this one].
    """

    def __init__(self, path: Path | None = None):
        self.path = path
        self.blocks: dict[str, list] = {}
        self.turns: dict[str, list] = {}
        try:
            kept = json.loads(path.read_text(encoding="utf-8")) if path else {}
            if kept.get("schema") == SCHEMA:
                self.blocks = {at: one for at, one in kept["blocks"].items() if _block(one)}
                self.turns = {at: one for at, one in kept["turns"].items() if _turn(one)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # it is read again

    def keep(self) -> None:
        if self.path is None:
            return
        newest = sorted(self.blocks, key=lambda one: self.blocks[one][0])[-_MOST:]
        text = json.dumps(
            {"schema": SCHEMA, "blocks": {one: self.blocks[one] for one in newest}, "turns": self.turns},
            separators=(",", ":"),
        )
        written = self.path.with_name(f"{self.path.name}.{os.getpid()}")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            written.write_text(text, encoding="utf-8")
            os.replace(written, self.path)
        except OSError:  # the next one reads it again
            with contextlib.suppress(OSError):
                written.unlink()
