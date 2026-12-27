"""How often does a subnet begin to hold back its miners' rewards, and could the public code have told? In totals.

    python3 examples/held-back/study.py [--update]

It reads from the chain, every twelve hours of the last 90 days, which part of the miners' rewards each subnet held back,
and counts the steps that lasted. For each step up it looks whether the main branch of the repository that the subnet
names on the chain had a commit in the week before. Nothing from a repository is run, and only its history is fetched.

It needs git and the network, no key and no bittensor.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from auditor.chain import node  # noqa: E402
from auditor.launch import _slug  # noqa: E402
from auditor.model import AuditError  # noqa: E402
from auditor.update import timeline, watch  # noqa: E402
from auditor.update.versions import run  # noqa: E402

SCHEMA = "slra-held-back/1"
REPORT = ROOT / "demo-reports" / "held-back.json"
DAYS = 90
WEEK = 7 * 86400
SOME, NONE, YOUNG = "some commit", "no commit", "the repository is younger"
UNREAD, HIDDEN = "the repository cannot be read", "no public repository"


class Step(NamedTuple):
    netuid: int
    repository: str | None
    size: float  # above zero: more is held back than before
    before: int  # the last sample before it, in seconds
    after: int  # the first one after it


@contextmanager
def history(url: str):
    """The commits of the main branch, without a single file."""
    with tempfile.TemporaryDirectory(prefix="slra-held-back-") as folder:
        command = ["git", "clone", "-q", "--bare", "--single-branch", "--filter=tree:0", url, folder]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=300, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})  # fmt: skip
        except (OSError, subprocess.SubprocessError):
            raise AuditError(UNREAD) from None
        yield Path(folder)


def before(root: Path, last: int, step: int) -> str:
    """What the main branch did between a week before the last sample and the step."""

    def newest(moment: int) -> bytes:
        done = run(root, "rev-list", "-1", "--first-parent", f"--before=@{moment} +0000", "HEAD")
        return done.stdout.strip() if done is not None and done.returncode == 0 else b""

    old, new = newest(last - WEEK), newest(step)
    return YOUNG if not old else NONE if old == new else SOME


def looked_up(rows: list[Step], workers: int = 6) -> list[tuple[int, str]]:
    """For each step up, what the repository did in the week before."""
    asked: dict[str, list[Step]] = defaultdict(list)
    kinds = []
    for one in rows:
        if one.size > 0:
            kinds += [] if one.repository else [(one.netuid, HIDDEN)]
            if one.repository:
                asked[one.repository].append(one)

    def read(url: str) -> list[tuple[int, str]]:
        try:
            with history(url) as root:
                return [(one.netuid, before(root, one.before, one.after)) for one in asked[url]]
        except AuditError:
            return [(one.netuid, UNREAD) for one in asked[url]]

    with ThreadPoolExecutor(workers) as pool:
        for some in pool.map(read, asked):
            kinds += some
    return kinds


def totals(
    block: int, moment: int, days: int, now: list[float], rows: list[Step], kinds: list[tuple[int, str]]
) -> dict:
    silent = Counter(netuid for netuid, kind in kinds if kind == NONE)
    known = Counter(netuid for netuid, kind in kinds if kind in (NONE, SOME))
    up, down = [one for one in rows if one.size > 0], [one for one in rows if one.size < 0]
    return {
        "schema": SCHEMA,
        "block": block,
        "date": time.strftime("%Y-%m-%d", time.gmtime(moment)),
        "days": days,
        "now": {
            "subnets": len(now),
            "nothing": sum(one < 0.005 for one in now),
            "half": sum(one >= 0.5 for one in now),
            "all": sum(one >= 0.995 for one in now),
        },
        "steps": {
            "up": len(up),
            "up_subnets": len({one.netuid for one in up}),
            "down": len(down),
            "down_subnets": len({one.netuid for one in down}),
        },
        "week_before": dict(Counter(kind for _, kind in kinds)),
        "without_a_commit": {
            "steps": silent.total(),
            "of": known.total(),
            "subnets": len(silent),
            "of_subnets": len(known),
            "most": max(silent.values(), default=0),
        },
    }


def to_markdown(found: dict) -> str:
    now, moved, kinds = found["now"], found["steps"], found["week_before"]
    silent = found["without_a_commit"]
    note = ""
    if silent["most"] > 3:
        note = f"\nOne subnet that went to and fro makes {silent['most']} of the {silent['steps']}: the count of subnets says more.\n"
    return f"""# Miners' rewards that are held back: {found["days"]} days, in totals

Read on {found["date"]} up to block {found["block"]:,}, every twelve hours, without names on purpose.

A subnet can send miners' rewards to neurons of its own owner. The chain destroys or recycles that part, so no miner
gets it, and notes how large it was. Many subnets do so by design.

| What | Number |
|---|---:|
| Subnets that are read | {now["subnets"]} |
| ... that hold back nothing now | {now["nothing"]} |
| ... that hold back half or more | {now["half"]} |
| ... that hold back everything | {now["all"]} |
| Steps up in {found["days"]} days, by a fifth of the rewards or more, that held for most of the next three days | {moved["up"]}, on {moved["up_subnets"]} subnets |
| Steps down | {moved["down"]}, on {moved["down_subnets"]} subnets |
| Of the steps up: on a subnet with a public repository whose history reaches back to the week before | {silent["of"]}, on {silent["of_subnets"]} subnets |
| ... **of these subnets, had at least one step without a commit on the main branch in the week before** | **{silent["subnets"]} of {silent["of_subnets"]}** |
| ... of these steps, had no commit in that week | {silent["steps"]} of {silent["of"]} |
| Not known: on a subnet that names no public repository on GitHub | {kinds.get(HIDDEN, 0)} |
| ... the repository is younger, or cannot be read | {kinds.get(YOUNG, 0) + kinds.get(UNREAD, 0)} |
{note}
So whoever follows only the code misses a part of these steps, and whoever follows only the chain learns of them once
they are there. That is why this tool shows both.

A step is known to twelve hours here, and a commit within these hours counts as one before the step, so "without a
commit" is rather counted too low. The time is the one that a commit carries; it may have been pushed later.

What it does not say: why a subnet did so, and whether the commits of the others had anything to do with it. Other
branches, private code and what a team wrote in its chat are not looked at.
[`examples/held-back/study.py`](../examples/held-back/study.py) does it again for anybody; a later run gives other numbers.
"""


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--update", action="store_true", help="write demo-reports/held-back.json and .md")
    parser.add_argument("--fresh", action="store_true", help=watch.FRESH)
    given = parser.parse_args(arguments)
    ask, memory = node(watch.HISTORY), watch.remembered(given.fresh)
    with watch.reading(memory):
        past = watch.past(ask, DAYS, memory)
        print(watch.origin(ask, memory), file=sys.stderr)
    moments = past.moments
    rows, now = [], []
    for netuid, (_, _, repository) in past.known.items():
        shares = watch.held(past, netuid)
        slug = _slug(repository)
        rows += [
            Step(netuid, f"https://github.com/{slug}" if slug else None, size, moments[at - 1], moments[at])
            for at, size in timeline.steps(shares)
        ]
        now += [shares[-1]] if shares[-1] is not None else []
    found = totals(past.blocks[-1], moments[-1], DAYS, now, rows, looked_up(rows))
    text = to_markdown(found)
    if given.update:
        REPORT.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
        REPORT.with_suffix(".md").write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
