"""Did a rehearsal end as demo-reports/real-rehearsals.json says, test by test?

usage: python3 tools/check_rehearsal.py REPOSITORY REPORT    (REPORT: from `migrate rehearse --json --output`)

Some of the published results are tests that break, so a pass here means "the same as published", not "nothing breaks".
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PUBLISHED = Path(__file__).resolve().parents[1] / "demo-reports" / "real-rehearsals.json"


def differences(published: dict, report: dict) -> list[str]:
    said = [
        f"{key}: published {published[key]}, now {report[key]}"
        for key in ("verdict", "changed_files", "counts")
        if published[key] != report[key]
    ]
    for how, names in published["tests"].items():
        now = {test["name"] for test in report["tests"][how]}
        said += [f"{how}, new: {name}" for name in sorted(now - set(names))]
        said += [f"{how}, no longer: {name}" for name in sorted(set(names) - now)]
    return said


def main(repository: str, report: str) -> int:
    published = json.loads(PUBLISHED.read_text(encoding="utf-8"))[repository]
    said = differences(published, json.loads(Path(report).read_text(encoding="utf-8")))
    if said:
        print(f"{repository}: NOT as published in demo-reports/real-rehearsals.json", *said, sep="\n  ")
        return 1
    counts = ", ".join(f"{number} {how}" for how, number in published["counts"].items() if number)
    print(f"{repository}: as published. Verdict {published['verdict']}: {counts}.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
