"""Has bittensor moved on? The newest release on PyPI against what the adapter has been tried with.

    python3 tools/newest_sdk.py

It prints the newest release that the requirement written by `migrate apply --adapter` allows.
Exit 1: there is a newer one that the requirement shuts out, so nobody has tried the adapter with it.
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor.migrate.deps import admits  # noqa: E402
from auditor.migrate.scan import DEP_SPEC  # noqa: E402

INDEX = "https://pypi.org/pypi/bittensor/json"


def newest(releases: dict[str, list[dict]]) -> tuple[str | None, str]:
    """The newest one that the requirement allows, and the newest of all: finished ones that can be installed."""
    good = [
        version
        for version, files in releases.items()
        if re.fullmatch(r"\d+(\.\d+)*", version) and any(not one["yanked"] for one in files)
    ]
    good.sort(key=lambda version: [int(number) for number in version.split(".")])
    allowed = [version for version in good if admits(DEP_SPEC, version)]
    return (allowed or [None])[-1], good[-1]


def main() -> int:
    with urllib.request.urlopen(INDEX, timeout=30) as reply:
        allowed, last = newest(json.load(reply)["releases"])
    print(allowed)
    if allowed != last:
        print(
            f"bittensor {last} is out. The adapter asks for {DEP_SPEC} and has not been tried with it.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
