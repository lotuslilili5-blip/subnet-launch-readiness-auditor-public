"""Installs the adapter from the requirement line that `migrate apply --adapter --package` writes, and compares it.

    python3 tools/check_package.py

It needs the network and `uv`. The line names a commit of the public repository, so this fails when that commit has other
files than the ones here: then the commit in auditor/migrate/adapter/__init__.py is to be renewed.
"""

import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor.migrate import adapter  # noqa: E402

ASK = "import bittensor, bittensor_v10 as bt; print(bittensor.__version__, bt.Balance.from_tao(1), bt.Synapse.__name__)"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="slra-package-") as folder:
        python = Path(folder, "venv", "bin", "python")
        wanted = Path(folder, "requirements.txt")
        wanted.write_text(f"{adapter.PACKAGE} @ {adapter.PACKAGE_URL}\n", encoding="utf-8")
        subprocess.run(["uv", "venv", "--quiet", python.parents[1]], check=True)
        subprocess.run(["uv", "pip", "install", "--quiet", "--python", python, "-r", wanted], check=True)
        (home,) = Path(folder, "venv").glob("lib/python*/site-packages")
        for name in adapter.FILES:
            found = hashlib.sha256((home / name).read_bytes()).hexdigest()
            if found != adapter.sha256(name):
                print(f"{name} of commit {adapter.PACKAGE_COMMIT} is not the one here")
                return 1
        print(
            subprocess.run(
                [python, "-I", "-c", ASK], check=True, capture_output=True, text=True
            ).stdout.strip()
        )
    print(f"The package of commit {adapter.PACKAGE_COMMIT} has the same two files, and they load.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
