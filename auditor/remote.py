"""Optional https GitHub URL input: shallow-clone to a temp dir, audit, clean up.

The audit itself stays offline/static; the network is touched only when the
caller explicitly passes a URL instead of a local path. Only plain
``https://github.com/<owner>/<repo>`` URLs are accepted: no credentials in
the URL, no other schemes/hosts, no query/fragment, so a pasted URL cannot
smuggle a token or point the clone at an arbitrary endpoint.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from urllib.parse import urlsplit

from auditor.model import AuditError

_REPO_PATH = re.compile(r"^/([A-Za-z0-9_.\-]+)/([A-Za-z0-9_.\-]+?)(?:\.git)?/?$")


def is_url(value: str) -> bool:
    return "://" in value or value.startswith("git@")


def validate_github_url(url: str) -> str:
    """Return the normalized clone URL or raise AuditError. No network."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        raise AuditError("malformed URL") from None
    if parts.scheme != "https":
        raise AuditError("unsupported URL scheme (https required)")
    if parts.username or parts.password:
        raise AuditError("embedded URL credentials are not allowed")
    if parts.hostname != "github.com":
        raise AuditError("unsupported URL host")
    if parts.query or parts.fragment:
        raise AuditError("URL query or fragment is not allowed")
    match = _REPO_PATH.match(parts.path)
    if not match or match.group(1) in {".", ".."} or match.group(2) in {".", ".."}:
        raise AuditError("invalid repository path")
    return f"https://github.com/{match.group(1)}/{match.group(2)}.git"


@contextmanager
def cloned_repo(url: str) -> Iterator[Path]:
    """Shallow-clone a validated URL into a temp dir; always clean up."""
    clone_url = validate_github_url(url)
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    with tempfile.TemporaryDirectory(prefix="auditor-clone-") as tmp:
        dest = Path(tmp) / "repo"
        try:
            result = subprocess.run(
                ["git", "clone", "--depth", "1", "--", clone_url, str(dest)],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
                stdin=subprocess.DEVNULL,
                env=env,
            )
        except subprocess.TimeoutExpired:
            raise AuditError("Git clone timed out") from None
        except OSError:
            raise AuditError("could not start Git") from None
        except Exception:
            # Limit this catch to the Git call. Even unexpected exceptions can
            # include the command, URL or Git output. Never wrap audit errors.
            raise AuditError("Git clone failed") from None
        if result.returncode != 0:
            raise AuditError("Git clone failed")
        yield dest
