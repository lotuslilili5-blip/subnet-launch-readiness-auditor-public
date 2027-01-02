"""What a command says while somebody waits at the terminal."""

import contextlib
import io
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor import invocation, join, newcomers, rulebook, why
from auditor.__main__ import COMMANDS, main
from auditor.chain import ChainError

ROOT = Path(__file__).resolve().parents[1]


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


class FirstStepTests(unittest.TestCase):
    """Who types the name of the tool, or of a command, and nothing else."""

    def said(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_the_name_alone_shows_what_can_be_asked(self) -> None:
        code, out, err = self.said()
        self.assertEqual((code, out), (3, ""))
        lines = err.splitlines()
        self.assertEqual(lines[0], "error: a repository is missing: give its path or address, or --netuid N")
        self.assertIn("  PATH ", err)
        self.assertIn("  --netuid N ", err)
        for usage, tells in COMMANDS:
            self.assertRegex(err, rf"(?m)^  {usage} +{tells}$")
        self.assertIn("python3 -m auditor validators 67", lines[-1])
        self.assertLessEqual(max(map(len, lines)), 110)

    def test_an_option_alone_gets_the_error_alone(self) -> None:
        self.assertEqual(len(self.said("--json")[2].splitlines()), 1)

    def test_the_help_lists_the_same_commands(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            main(["--help"])
        for usage, tells in COMMANDS:
            self.assertRegex(out.getvalue(), rf"(?m)^  {usage} +{tells}$")

    def test_a_command_that_needs_more_says_what(self) -> None:
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            for usage, _ in COMMANDS:
                name = usage.split()[0]
                if name == "watch":  # needs nothing more
                    continue
                code, out, err = self.said(name)
                with self.subTest(name):
                    self.assertEqual((code, out), (3, ""))
                    self.assertEqual(
                        err,
                        f"error: {name} needs more than its name: python3 -m auditor {usage}\n"
                        f"All its options: python3 -m auditor {name} --help\n",
                    )
            self.assertEqual(self.said("whom")[2], "error: path does not exist: whom\n")

    def test_a_folder_of_that_name_is_still_audited(self) -> None:
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            Path("why").mkdir()
            Path("why/README.md").write_text("# A subnet\n", encoding="utf-8")
            code, out, err = self.said("why")
            self.assertEqual((code, err), (2, ""))
            self.assertIn("No miner entrypoint", out)


class WaitingTests(unittest.TestCase):
    def said(self, stream: io.StringIO, *given: int) -> str:
        with contextlib.redirect_stderr(stream):
            invocation.reading(*given)
        return stream.getvalue()

    def test_at_a_terminal(self) -> None:
        self.assertEqual(
            self.said(Terminal(), 67, 30),
            "Reading 30 days of subnet 67 from the chain. This takes about a minute.\n",
        )
        self.assertEqual(
            self.said(Terminal(), 67, 1),
            "Reading a day of subnet 67 from the chain. This takes about a minute.\n",
        )
        self.assertEqual(
            self.said(Terminal(), 67, 90),
            "Reading 90 days of subnet 67 from the chain. This can take a few minutes.\n",
        )

    def test_from_a_block_on(self) -> None:
        self.assertEqual(
            self.said(Terminal(), 67, None),
            "Reading the past of subnet 67 from the chain. This takes about a minute.\n",
        )

    def test_nothing_in_a_log_or_a_pipe(self) -> None:
        self.assertEqual(self.said(io.StringIO(), 67, 30), "")

    def test_the_commands_that_take_long(self) -> None:
        for module, given in (
            (join, ["7"]),
            (newcomers, ["7", "--days", "90"]),
            (rulebook, ["7"]),
            (why, ["7", "3", "--days", "2"]),
        ):
            out = Terminal()
            with (
                self.subTest(module.__name__),
                mock.patch.object(module, "node"),
                mock.patch.object(module, "look", side_effect=ChainError("away")),
                contextlib.redirect_stderr(out),
                self.assertRaises(ChainError),
            ):
                module.main(given)
            self.assertRegex(
                out.getvalue(), r"^Reading \d+ days of subnet 7 from the chain\. This .+ minutes?\.\n$"
            )

    def test_the_rules_of_today_are_there_at_once(self) -> None:
        out = Terminal()
        with (
            mock.patch.object(rulebook, "node"),
            mock.patch.object(rulebook, "look", side_effect=ChainError("away")),
            contextlib.redirect_stderr(out),
            self.assertRaises(ChainError),
        ):
            rulebook.main(["7", "--days", "0"])
        self.assertEqual(out.getvalue(), "")


STOPPED = """
import sys, time
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from auditor.__main__ import main


def waits(_):
    with ThreadPoolExecutor() as pool:
        pool.submit(time.sleep, 20)
        print("waiting", flush=True)


sys.argv = ["subnet-auditor", "COMMAND", "7"]
with mock.patch("auditor.MODULE.main", waits):
    sys.exit(main())
"""


@unittest.skipIf(os.name == "nt", "this signal cannot be sent to one program there")
class StoppedTests(unittest.TestCase):
    def test_who_stops_the_waiting_has_the_terminal_back_at_once(self) -> None:
        for command, module in {"join": "join", "rules": "rulebook", "validators": "scores"}.items():
            with self.subTest(command):
                code = STOPPED.replace("COMMAND", command).replace("MODULE", module)
                program = subprocess.Popen(
                    [sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE
                )
                self.addCleanup(program.kill)
                self.assertEqual(program.stdout.readline().split(), [b"waiting"])
                program.send_signal(signal.SIGINT)
                _, said = program.communicate(timeout=10)
                self.assertEqual(said, b"")
                self.assertEqual(program.returncode, -signal.SIGINT)


if __name__ == "__main__":
    unittest.main()
