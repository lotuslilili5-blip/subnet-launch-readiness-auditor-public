"""Rehearse the example subnet's migration with tests of its own, then check that a break would be noticed.

python3 examples/rehearsal/run.py [--v10-python PYTHON --v11-python PYTHON]
"""

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from auditor.migrate.prove import PYTHON  # noqa: E402
from auditor.migrate.rehearse import rehearse_repo  # noqa: E402

TESTS = 7


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--v10-python", help="an interpreter with bittensor 10 and pytest")
    parser.add_argument(
        "--v11-python", help="an interpreter with bittensor 11.3, the adapter's needs and pytest"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="slra-example-", ignore_cleanup_errors=True) as tmp:
        subnet, kept = Path(tmp, "subnet"), Path(tmp, "kept")
        shutil.copytree(HERE.parent / "v10-subnet", subnet)
        shutil.copytree(HERE / "tests", subnet / "tests")
        pythons = {"v10_python": args.v10_python, "v11_python": args.v11_python}
        migrated = rehearse_repo(subnet, **pythons, keep=kept)
        print(migrated.to_markdown().replace(tmp + os.sep, ""))
        pythons = {
            "v10_python": args.v10_python or kept / "python-before" / PYTHON,
            "v11_python": args.v11_python or kept / "python-after" / PYTHON,
        }
        as_it_is = rehearse_repo(subnet, **pythons, baseline=subnet)
        print(
            f"Without the migration: {as_it_is.verdict}, {len(as_it_is.broken)} of {TESTS} tests pass no more."
        )
    good = migrated.verdict == "SAME" and len(migrated.passing) == TESTS and len(as_it_is.broken) == TESTS
    print("The rehearsal is as expected." if good else "The rehearsal is NOT as expected.")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
