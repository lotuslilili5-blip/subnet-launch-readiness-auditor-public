"""Fetches files of the page that is public now, so that the next one can go on from them.

    python3 web/last.py FOLDER FILE...

A file that the page does not have yet (404) is left out. Any other failure ends with exit code 1, and nothing is
published then: a page that was made without its past would put back what is known, and overwrite it.
"""

from __future__ import annotations

import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PAGE = "https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/"
PAUSES = (5, 20, 60)  # seconds


def fetched(name: str) -> bytes | None:
    """The file, or None if the page has none of this name."""
    for pause in (*PAUSES, None):
        try:
            with urllib.request.urlopen(PAGE + name, timeout=60) as answer:
                data = answer.read()
                if len(data) == int(answer.headers.get("Content-Length") or len(data)):
                    return data
                why = "it broke off"
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            why = str(error)
        except OSError as error:
            why = str(error)
        if pause is None:
            break
        print(f"{name}: {why}; again in {pause} seconds", file=sys.stderr)
        time.sleep(pause)
    raise SystemExit(f"{name} could not be fetched from the page: {why}")


def main(arguments: list[str]) -> int:
    folder, *names = arguments
    for name in names:
        data = fetched(name)
        print(f"{name}: " + ("not there yet" if data is None else f"{len(data):,} bytes"))
        if data is not None:
            place = Path(folder, name)
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_bytes(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
