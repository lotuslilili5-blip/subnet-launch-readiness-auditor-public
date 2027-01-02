"""Runs checks that ask the chain, one after the other, as often as it takes until each was made to the end.

    python3 tools/daily.py check_scores check_owners ...

They all ask the same public node, and now and then it does not answer for some minutes. That a check could not be made is
another thing than that it found a difference, and the two are told apart here. Exit code 0: every check was made, and
nothing differs. 1: something differs, also the second time, or in a block of the past. 3: a check could not be made to the end.
In a workflow on GitHub the output ``differs`` says true for 1.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAUSES = (90, 300, 600)  # seconds
PAST = {"check_line"}  # what they look at has happened, and a minute later they would look at something else


def made(name: str) -> int:
    """0, 1 or 3, as above. What differs is looked at a second time, as the chain may have moved on in between: but not if it
    was a block of the past."""
    code, differed = 3, 0
    for pause in (*PAUSES, None):
        print(f"== {name}", flush=True)
        code = subprocess.run([sys.executable, str(HERE / f"{name}.py"), "--names"], check=False).returncode
        differed += code not in (0, 3)
        if code == 0 or differed == (1 if name in PAST else 2) or pause is None:
            break
        print(f"Once more in {pause} seconds", flush=True)
        time.sleep(pause)
    return code if code in (0, 3) else 1


def main(names: list[str]) -> int:
    codes = {name: made(name) for name in names}
    said = {0: "nothing differs", 1: "SOMETHING DIFFERS", 3: "not checked to the end"}
    print("\n".join(f"{name}: {said[code]}" for name, code in codes.items()))
    if place := os.environ.get("GITHUB_OUTPUT"):
        with open(place, "a", encoding="utf-8") as out:
            out.write(f"differs={str(1 in codes.values()).lower()}\n")
    return next((code for code in (1, 3) if code in codes.values()), 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
