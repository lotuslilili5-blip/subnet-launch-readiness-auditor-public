"""What was read of the chain's past. A final block does not change, and the public node that keeps the history answers
about ninety questions about it and then four in a minute. So what was read is kept on this computer, and what nobody read
here comes from the copy that is published with the bulletin; watch.py asks the chain for some of that again.
"""

from __future__ import annotations

import contextlib
import gzip
import json
import os
import urllib.request
import zlib
from collections.abc import Iterable
from pathlib import Path

SCHEMA = "slra-past/2"  # the first one did not know the split of all rewards
COPY = "https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/past.json"
_MOST = 1000  # blocks, a year and a half of every twelfth hour
_LARGEST = 20_000_000  # bytes


def usual_place() -> Path | None:
    """None for a user without a home, as in some containers: nothing is kept then."""
    try:
        return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "slra" / "held-back.json"
    except RuntimeError:
        return None


def _share(value: object) -> bool:
    return value is None or type(value) in (int, float) and 0 <= value <= 1


def _split(value: object) -> bool:
    return isinstance(value, list) and len(value) == 5 and None not in value and all(map(_share, value))


def _block(kept: object) -> bool:
    match kept:
        case [int(), dict() as noted, None]:
            return all(map(_share, noted.values()))
        case [int(), dict() as noted, dict() as divided]:
            return all(map(_share, noted.values())) and all(map(_split, divided.values()))
    return False


def _turn(kept: object) -> bool:
    match kept:
        case [int(), int(), before, after, changed]:
            shares = None not in (before, after) and _share(before) and _share(after)
            return shares and (changed is None or len(changed) == 2 and all(map(_split, changed)))
    return False


class Memory:
    """What the chain said, and not what follows from it, so that a better rule can be applied to it later.

    ``blocks``: the hash of a block -> [its second, {netuid: the chain's note of the miners' part}, {netuid: the split of
    all rewards, where it is not the standard one}, or None where the chain did not have it yet].
    ``turns``: "netuid", and the hashes of the two samples around a step -> [its block, its second, the part held back at
    the block before it, and at this one, and None or the two splits, where that changed there].
    """

    def __init__(self, path: Path | None = None, text: str | None = None, copy: Memory | None = None):
        self.path, self.copy = path, copy
        self.blocks: dict[str, list] = {}
        self.turns: dict[str, list] = {}
        self.lent: tuple[set[str], set[str]] = set(), set()  # which blocks and turns of the copy were used
        try:
            kept = json.loads(path.read_text(encoding="utf-8") if path else text or "{}")
            if kept.get("schema") == SCHEMA:
                self.blocks = {at: one for at, one in kept["blocks"].items() if _block(one)}
                self.turns = {at: one for at, one in kept["turns"].items() if _turn(one)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # it is read again

    def block(self, at: str, netuids: Iterable[int]) -> list | None:
        """None where one of these subnets is not in it."""
        wanted = {str(one) for one in netuids}
        if (own := self.blocks.get(at)) and wanted <= own[1].keys():
            return own
        lent = self.copy and self.copy.blocks.get(at)
        if not lent or not wanted <= lent[1].keys():
            return None
        self.lent[0].add(at)
        return lent

    def turn(self, between: str) -> list | None:
        if between in self.turns or self.copy is None or between not in self.copy.turns:
            return self.turns.get(between)
        self.lent[1].add(between)
        return self.copy.turns[between]

    def beat(self, netuid: int) -> int | None:
        """A block of a payout of this subnet."""
        turns = [*self.turns.items(), *(self.copy.turns.items() if self.copy else ())]
        return next((turn[0] for between, turn in turns if between.startswith(f"{netuid} ")), None)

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


def usual(fresh: bool = False) -> Memory:
    """That of this computer, and behind it the published copy, unless that is not wanted or cannot be had."""
    copy = None
    if not fresh:
        with contextlib.suppress(OSError, ValueError, EOFError, zlib.error):
            copy = Memory(text=_fetched(COPY).decode())
    return Memory(usual_place(), copy=copy if copy and copy.blocks else None)


def _fetched(url: str) -> bytes:
    with urllib.request.urlopen(
        urllib.request.Request(url, headers={"Accept-Encoding": "gzip"}), timeout=20
    ) as reply:
        data = reply.read(_LARGEST)
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
