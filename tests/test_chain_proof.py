"""The chain proof asks for everything, and its committed report is about the shipped adapter files.

The proof itself needs both SDKs and a chain, so it runs in its own workflow (chain-proof.yml).
"""

from __future__ import annotations

import asyncio
import http.server
import importlib
import json
import math
import re
import subprocess
import sys
import threading
import unittest
from collections import Counter
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import mock

from auditor.migrate import adapter
from auditor.migrate.adapter import probes
from auditor.migrate.deps import V10, V11

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "examples" / "chain-proof"
REPORT = json.loads((ROOT / "demo-reports" / "chain-proof.json").read_text(encoding="utf-8"))
AGREES = ("same", "same error, other words", "known difference")


def script(name: str) -> ModuleType:
    sys.path.insert(0, str(FOLDER))
    try:
        return importlib.import_module(name)
    finally:
        sys.path.remove(str(FOLDER))


class RawReadsTests(unittest.TestCase):
    def test_a_constant_and_a_storage_item_of_the_same_name_are_both_asked(self) -> None:
        chain = {
            "block": 9,
            "blocks": [8],
            "constants": ["Proxy.Limit", "Proxy.Deposit"],
            "items": {"Proxy.Limit": ["scale_info::0"]},
            "roots": ["scale_info::0"],
            "types": [{"id": 0, "type": {"def": {"primitive": "u8"}}}],
            "names": {"0": "u8"},
        }
        asked, groups = script("raw").questions(chain, None)
        self.assertEqual(
            Counter(groups.values()),
            {
                "every constant": 2,
                "every storage item": 1,
                "whole blocks": 1,
                "every type, 8 random values each": 1,
            },
        )
        self.assertEqual(asked["constants"], ["Proxy.Limit", "Proxy.Deposit"])

    def test_the_connection_is_closed_when_all_is_read(self) -> None:
        # Python can hang at its end when a connection of bittensor 10 is still open.
        raw, seen = script("raw"), []

        class Subtensor:
            substrate = SimpleNamespace(init_runtime=lambda: None)

            def __init__(self, network: str) -> None:
                seen.append(network)

            def __enter__(self):
                return self

            def __exit__(self, *_error) -> None:
                seen.append("closed")

            def query_constant(self, *name) -> str:
                seen.append(name)
                return "one"

        nothing = {"entries": None, "block": 9, "items": {}, "blocks": [], "types": {}}
        with mock.patch.object(raw, "load", lambda side: SimpleNamespace(Subtensor=Subtensor)):
            found = raw.read("v10", "local", {**nothing, "constants": ["Proxy.Limit"]})
        self.assertEqual(list(found), ["constant Proxy.Limit"])
        self.assertEqual(seen, ["local", ("Proxy", "Limit", 9), "closed"])


class Answer:
    """What a write gives back, as far as `writes.py` looks at it."""

    error = extrinsic_function = extrinsic_fee = extrinsic_receipt = None

    def __init__(self, success: bool, data: object = None) -> None:
        self.success, self.message = success, "Success" if success else "CommitBlockNotInRevealRange"
        self.data = data

    def __iter__(self):
        return iter((self.success, self.message))


class SealingChain:
    """A subnet that takes the reveal of a commit in the epoch after it; a write takes one block.

    Locked weights wait for the random number that is out when the next epoch begins, if blocks take as
    long as the SDK was told; really they take 0.25 s. It reaches the chain `delay` blocks later. Then the
    chain reveals them by itself, if it is still the epoch for that and the chain is not `broken`.
    """

    EPOCH, NUMBER = 60, 1000

    def __init__(self, block: int, delay: float = 0, broken: bool = False) -> None:
        self.block, self.committed, self.weights = block, None, {}
        self.locked, self.delay, self.broken = ("", math.inf, math.inf), delay, broken

    def next_epoch(self, block: int) -> int:
        return (block // self.EPOCH + 1) * self.EPOCH

    def get_current_block(self) -> int:
        return self.block

    def get_next_epoch_start_block(self, netuid: int) -> int:
        return self.next_epoch(self.block)

    def wait_for_block(self, block: int) -> None:
        self.block = max(self.block, block)

    def get_uid_for_hotkey_on_subnet(self, address: str, netuid: int) -> str:
        return address

    def get_subnet_hyperparameters(self, netuid: int) -> SimpleNamespace:
        return SimpleNamespace(commit_reveal_period=1, tempo=self.EPOCH)

    def query_module(self, module: str, item: str, params: list) -> object:
        name, block, out = self.locked
        came = out + self.delay
        if item == "LastStoredRound":
            return self.NUMBER if self.block >= came else self.NUMBER - 1
        if params[-1] == name:
            revealed = max(self.next_epoch(block), came)
            in_time = revealed < self.next_epoch(block) + self.EPOCH
            return [[0, 1]] if in_time and self.block >= revealed and not self.broken else None
        return self.weights.get(params[-1])

    def commit_weights(self, *_args, **_options) -> Answer:
        self.block += 1
        self.committed = self.block // self.EPOCH
        return Answer(True)

    def reveal_weights(self, wallet: SimpleNamespace, *_args, **_options) -> Answer:
        self.block += 1
        if self.block // self.EPOCH != self.committed + 1:
            return Answer(False)
        self.weights[wallet.hotkey.ss58_address] = [[0, 1]]
        return Answer(True)

    def set_weights(self, wallet: SimpleNamespace, *_args, block_time: float, **_options) -> Answer:
        self.block += 1
        out = self.block + (self.next_epoch(self.block) - self.block) * block_time / 0.25
        self.locked = wallet.hotkey.ss58_address, self.block, out
        return Answer(True, {"reveal_round": self.NUMBER})


class SealedWeightsTests(unittest.TestCase):
    def answers(self, chain: SealingChain) -> dict:
        self.writes = script("writes")
        names = SimpleNamespace(
            Wallet=lambda name, **_: SimpleNamespace(hotkey=SimpleNamespace(ss58_address=name))
        )
        writer = self.writes.Writer(names, chain, "wallets")
        asyncio.run(self.writes.sealed(writer, "by hand", "by the chain"))
        return writer.answers

    def test_the_early_reveal_is_early_wherever_in_an_epoch_it_begins(self) -> None:
        # Once a commit fell on the last blocks of an epoch, so one side's early reveal was in time.
        for block in range(600, 600 + SealingChain.EPOCH):
            with self.subTest(block=block):
                found = self.answers(SealingChain(block))
                self.assertTrue(found["commit with a salt"]["success"])
                self.assertFalse(found["reveal too early"]["success"])
                self.assertTrue(found["reveal with the salt"]["success"])
                self.assertEqual(found["revealed by hand"], [[0, 1]])
                self.assertEqual(found[self.writes.BY_CHAIN], [[0, 1]])

    def test_the_random_number_has_more_than_an_epoch_to_reach_the_chain(self) -> None:
        # Locked in block 668, revealed in the epoch from 720 to 779. The servers can be that slow.
        for delay in (0, 30, 60, 90):
            with self.subTest(delay=delay):
                found = self.answers(SealingChain(600, delay))
                self.assertEqual(found[self.writes.BY_CHAIN], [[0, 1]])
        for delay in (112, 200, math.inf):
            with self.subTest(delay=delay):
                found = self.answers(SealingChain(600, delay))
                self.assertEqual(found[self.writes.BY_CHAIN], self.writes.LATE)

    def test_no_excuse_when_the_chain_has_the_number_and_does_not_reveal(self) -> None:
        found = self.answers(SealingChain(600, broken=True))
        self.assertEqual(found["revealed by hand"], [[0, 1]])
        self.assertNotIn(self.writes.BY_CHAIN, found)

    def test_only_a_number_that_was_late_for_both_is_accepted(self) -> None:
        writes, run = script("writes"), script("run")
        weights = [[0, 16384]]
        for one, two, code in (
            (weights, weights, 0),
            (writes.LATE, writes.LATE, 0),
            (weights, writes.LATE, 1),
            (writes.LATE, weights, 1),
            (None, None, 1),
            (weights, None, 1),
            (weights, [[0, 1]], 1),
        ):
            with self.subTest(one=one, two=two):
                row = writes.judge("sealed weights, async", writes.BY_CHAIN, one, two)
                self.assertEqual(row.status == "same", one == two == weights)
                self.assertEqual(run.exit_code([row], late_numbers=True), code)
                self.assertEqual(run.exit_code([row], late_numbers=False), 0 if row.status == "same" else 1)
        self.assertEqual(run.exit_code([], late_numbers=True), 1)


class NumberServerTests(unittest.TestCase):
    """The chain's nodes ask public servers for random numbers, and wait for one that never answers."""

    def test_a_server_is_there_if_it_gives_a_whole_answer_in_time(self) -> None:
        answers, over = script("run").answers, threading.Event()

        class Server(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path == "/says-nothing":
                    over.wait(20)
                self.send_response(403 if self.path == "/refuses" else 200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                if self.path == "/stops":
                    over.wait(20)
                self.wfile.write(b"{}")

            def log_message(self, *_args) -> None:
                pass

        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server) as server:
            url = f"http://127.0.0.1:{server.server_port}/"
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                found = {
                    path: answers(url + path, 0.5) for path in ("fine", "refuses", "says-nothing", "stops")
                }
            finally:
                over.set()
                server.shutdown()
        self.assertEqual(found, {"fine": True, "refuses": True, "says-nothing": False, "stops": False})
        self.assertFalse(answers(url, 0.5), "nobody is there any more")

    def test_the_chain_starts_without_the_servers_that_do_not_answer(self) -> None:
        run, commands = script("run"), []
        silent = ("api.drand.sh", "api.drand.secureweb3.com:6875")
        with (
            mock.patch.object(
                run, "answers", lambda url: not url.startswith(tuple(f"https://{s}/" for s in silent))
            ),
            mock.patch.object(subprocess, "run", lambda command, **_: commands.append(command)),
            mock.patch.object(run, "say"),
            run.docker(),
        ):
            pass
        start, stop = commands
        self.assertEqual(
            [word for word in start if "add-host" in word],
            ["--add-host=api.drand.sh:127.0.0.1", "--add-host=api.drand.secureweb3.com:127.0.0.1"],
        )
        self.assertEqual((start[:2], start[-1]), (["docker", "run"], run.IMAGE))
        self.assertEqual(stop[:2], ["docker", "stop"])


class ChainProofReportTests(unittest.TestCase):
    def test_it_is_about_the_files_that_are_shipped(self) -> None:
        self.assertEqual(REPORT["adapter"], {name: adapter.sha256(name) for name in adapter.FILES})
        self.assertEqual([REPORT["sdks"][side]["bittensor"] for side in ("v10", "v11")], [V10, V11])

    def test_everything_was_compared_and_nothing_was_different(self) -> None:
        self.assertEqual((REPORT["counts"]["different"], REPORT["counts"]["not compared"]), (0, 0))
        self.assertEqual(REPORT["total"], sum(REPORT["counts"][status] for status in AGREES))
        self.assertEqual(
            {group["part"] for group in REPORT["groups"]}, {"reads", "raw", "writes", "subnet", "messages"}
        )
        for group in REPORT["groups"]:
            with self.subTest(group=group["group"]):
                self.assertEqual(len(group["same"]) + len(group["other"]), sum(group["counts"].values()))
                for row in group["other"]:
                    self.assertIn(row["status"], AGREES)

    def test_it_answers_every_question_of_today(self) -> None:
        asked = {name for group in REPORT["groups"] for name in group["same"]}
        asked |= {row["name"] for group in REPORT["groups"] for row in group["other"]}
        for row in {*probes.READS, *probes.PLAIN, *probes.WITH_CLIENT, *probes.OBJECTS, *probes.PASSWORDS}:
            self.assertIn(row, asked)

    def test_the_readable_report_is_made_from_the_same_run(self) -> None:
        text = (ROOT / "demo-reports" / "chain-proof.md").read_text(encoding="utf-8")
        self.assertEqual(text, script("run").to_markdown(REPORT))
        self.assertIn("**Result: THE SAME.**", text)

    def test_the_image_is_the_one_in_the_script(self) -> None:
        source = (FOLDER / "run.py").read_text(encoding="utf-8")
        self.assertIn(REPORT["chain"]["image"].partition("@")[2], source)


class ChainProofGuideTests(unittest.TestCase):
    TEXT = (FOLDER / "README.md").read_text(encoding="utf-8")

    def test_every_script_is_named_and_there(self) -> None:
        for name in re.findall(r"\]\((\w+\.py)\)", self.TEXT):
            self.assertTrue((FOLDER / name).is_file(), name)
        for path in FOLDER.glob("*.py"):
            if path.name not in ("common.py", "run.py"):
                self.assertIn(f"({path.name})", self.TEXT)


if __name__ == "__main__":
    unittest.main()
