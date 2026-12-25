"""A repository's own git settings can name programs. Reading the repository must not start them."""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from auditor.checks import _git_activity
from auditor.migrate.apply import apply_repo
from auditor.model import AuditError


@unittest.skipIf(os.name == "nt", "the programs here are shell scripts")
class GitSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name, "repo")
        self.ran = Path(folder.name, "ran")
        self.program = Path(folder.name, "program.sh")
        self.program.write_text(f"#!/bin/sh\necho x >> '{self.ran}'\ncat\n")
        self.program.chmod(0o755)
        self.root.mkdir()
        (self.root / "miner.py").write_text("import bittensor as bt\n\nbt.logging.info(1)\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "one")

    def git(self, *args: str, stdin: bytes = b"") -> bytes:
        who = ("-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false")
        done = subprocess.run(
            ["git", *who, *args], cwd=self.root, input=stdin, capture_output=True, check=True
        )
        return done.stdout

    def write(self, force: bool = False) -> None:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            apply_repo(self.root, write=True, force=force, adapter=True)

    def test_the_date_of_a_signed_commit(self) -> None:
        commit = self.git("cat-file", "commit", "HEAD")
        head, _, message = commit.partition(b"\n\n")
        signed = (
            head
            + b"\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----\n\n"
            + message
        )
        name = self.git("hash-object", "-t", "commit", "-w", "--stdin", stdin=signed).decode().strip()
        self.git("update-ref", "HEAD", name)
        self.git("config", "log.showSignature", "true")
        self.git("config", "gpg.program", str(self.program))
        self.git("log", "-1", "--format=%ct")
        self.assertTrue(self.ran.exists())  # git itself would start it
        self.ran.unlink()
        status, summary, _ = _git_activity(self.root)
        self.assertEqual((status, "0 days old (1 commit(s))" in summary), ("pass", True))
        self.assertFalse(self.ran.exists())

    def test_objects_that_are_not_there_are_not_fetched(self) -> None:
        self.git("config", "core.repositoryformatversion", "1")
        self.git("config", "extensions.partialClone", "origin")
        self.git("config", "remote.origin.promisor", "true")
        self.git("config", "remote.origin.url", str(self.root))
        self.git("config", "remote.origin.uploadpack", str(self.program))
        self.git("update-ref", "--no-deref", "HEAD", self.git("rev-parse", "HEAD").decode().strip())
        name = self.git("rev-parse", "HEAD").decode().strip()
        (self.root / ".git/objects" / name[:2] / name[2:]).unlink()
        self.assertIsNone(_git_activity(self.root))
        self.assertFalse(self.ran.exists())

    def test_a_filter_of_the_repository_is_not_run_before_writing(self) -> None:
        (self.root / ".gitattributes").write_text("*.py filter=x\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "two")
        os.utime(self.root / "miner.py", (1, 1))  # git now has to look into the file
        self.git("config", "filter.x.clean", str(self.program))
        with self.assertRaisesRegex(AuditError, r"filter\.x\.clean.*--force"):
            self.write()
        self.assertFalse(self.ran.exists())
        self.write(force=True)
        self.assertFalse(self.ran.exists())
        self.assertIn("bittensor_v10", (self.root / "miner.py").read_text())

    def test_a_filter_that_an_included_file_defines(self) -> None:
        (self.root / ".git/more").write_text(f'[filter "x"]\n\tprocess = {self.program}\n')
        self.git("config", "include.path", "more")
        with self.assertRaisesRegex(AuditError, r"filter\.x\.process"):
            self.write()

    def test_git_lfs_is_no_reason_to_refuse(self) -> None:
        self.git("config", "filter.lfs.clean", "git-lfs clean -- %f")
        self.git("config", "filter.lfs.process", "git-lfs filter-process")
        self.git("config", "filter.lfs.smudge", "git-lfs smudge -- %f")
        self.write()


if __name__ == "__main__":
    unittest.main()
