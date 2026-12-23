"""How this copy of the tool was started, for the commands that it suggests."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

INSTALLED = "subnet-auditor"  # what pyproject.toml calls the command of an installed copy


def started_as() -> str:
    """What starts this copy: the installed command, or Python with the package."""
    return INSTALLED if Path(*sys.argv[:1]).stem == INSTALLED else "python3 -m auditor"


def quoted(argument: str) -> str:
    """The argument for a command line of this system."""
    return subprocess.list2cmdline([argument]) if os.name == "nt" else shlex.quote(argument)
