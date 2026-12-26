"""The chain proof asks for everything, and its committed report is about the shipped adapter files.

The proof itself needs both SDKs and a chain, so it runs in its own workflow (chain-proof.yml).
"""

from __future__ import annotations

import asyncio
import http.server
import importlib
import itertools
import json
import math
import re
import subprocess
import sys
import threading
import time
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


class NoAnswerTests(unittest.TestCase):
    """Two sides that both get no answer look the same, and nothing was compared."""

    PAIR = "client v11, server v10"

    def ended(self, code: int) -> dict:
        return {"name": "Echo", "answer": None, "dendrite": {"status_code": code, "hotkey": "5F"}}

    def test_two_messages_without_an_answer_are_not_the_same(self) -> None:
        judge, good = script("interop").judge, self.ended(200)
        for code in (400, 408, 422, 503, 504):
            lost = self.ended(code)
            answers = {
                "echo": (lost, good),
                "stream": (["one", lost], ["one", good]),
                "echo, list of two": (
                    [{"status_code": 200}, {"status_code": code}],
                    [{"status_code": 200}] * 2,
                ),
            }
            for name, (bad, right) in answers.items():
                with self.subTest(code=code, name=name):
                    self.assertEqual(judge(self.PAIR, name, bad, bad).status, "not compared")
                    self.assertEqual(judge(self.PAIR, name, bad, right).status, "not compared")
                    self.assertEqual(judge(self.PAIR, name, right, bad).status, "different")
                    self.assertEqual(judge(self.PAIR, name, right, right).status, "same")

    def test_a_server_waits_for_requests_whose_caller_has_gone(self) -> None:
        settle, under_way = script("interop").settle, ["slow"]
        timer = threading.Timer(0.3, under_way.clear)
        timer.start()
        settle(under_way)
        self.assertEqual(under_way, [])
        settle(["never ends"], patience=0.1)  # and does not wait for ever

    def test_a_question_about_a_failure_has_to_end_with_that_failure(self) -> None:
        interop = script("interop")
        # The digits of a port can turn up anywhere in a signature.
        signature = "0x" + ("ab44321" * 19)[:128]
        text = f"no match for {signature} of 127.0.0.1:44321"
        self.assertEqual(interop.plain(text, 44321), "no match for <signature> of 127.0.0.1:<port>")
        asked = {name for group in REPORT["groups"] if group["group"] == self.PAIR for name in group["same"]}
        self.assertLessEqual(set(interop.CODES), asked)
        self.assertEqual((interop.CODES["timeout"], interop.CODES["nobody listens"]), (408, 503))
        for name, code in interop.CODES.items():
            with self.subTest(name=name):
                right, wrong = self.ended(code), self.ended(200)
                self.assertEqual(interop.judge(self.PAIR, name, right, right).status, "same")
                self.assertEqual(interop.judge(self.PAIR, name, wrong, wrong).status, "not compared")

    def test_two_writes_that_lost_the_connection_are_not_the_same(self) -> None:
        judge = script("writes").judge
        for kind in ("TimeoutError", "ConnectionClosedError", "ConnectionRefusedError", "MaxRetriesExceeded"):
            raised = {"raised": kind, "text": "words"}
            returned = {"success": False, "message": "words", "error": [kind, "words"]}
            for lost in (raised, returned, {"all": [{"success": True}, returned]}):
                with self.subTest(lost=lost):
                    self.assertEqual(judge("weights, async", "one neuron", lost, lost).status, "not compared")
        for refused in (
            {"raised": "SubstrateRequestException", "text": "Invalid Transaction"},
            {"success": False, "message": "exceeds the rate limit", "error": ["dict", "{}"]},
            {"success": True, "message": "Success", "error": ["NoneType", "None"]},
            {"is_success": True, "error": None},  # a receipt
            {"is_success": False, "error": {"name": "FundsUnavailable"}},
            {"bytes": "0x0503"},  # a call that was only built
        ):
            with self.subTest(refused=refused):
                self.assertEqual(judge("weights, async", "one neuron", refused, refused).status, "same")

    def test_validators_that_both_got_no_reply_do_not_agree(self) -> None:
        judge = script("subnet").judge
        scores, miners = "scores of the validator", ("miner10", "miner11")
        right = {**dict.fromkeys(miners, 0.1), "silent": 0.0}
        self.assertEqual(judge(scores, right, dict(reversed(right.items()))).status, "same")
        for wrong in ({}, dict.fromkeys(right, 0.0), {**right, "miner11": 0.0}, {**right, "silent": 0.1}):
            with self.subTest(wrong=wrong):
                row = judge(scores, wrong, wrong)
                self.assertEqual(row.status, "different")
                self.assertIn("0.1", row.why)  # both sides are alike, so the report has to say what is wrong
        self.assertEqual(judge("address of the miner on the chain", {"ip": 1}, {"ip": 1}).status, "same")
        self.assertEqual(judge("address of the miner on the chain", {"ip": 1}, {"ip": 2}).status, "different")
        self.assertEqual(judge("address of the miner on the chain", {}, {}).status, "different")


class PaymentTests(unittest.TestCase):
    """Payments are compared to the last unit of money, with accounts that only one side uses."""

    ME, YOU, OTHER = ("5" + letter * 47 for letter in "ABC")

    def key(self, address: str, byte: int) -> SimpleNamespace:
        return SimpleNamespace(ss58_address=address, public_key=bytes([byte]) * 32)

    def payer(self, subtensor: object = None) -> object:
        names = SimpleNamespace(
            Wallet=lambda name, **_: SimpleNamespace(
                coldkeypub=self.key(self.ME, 1), hotkey=self.key(self.YOU, 2)
            )
        )
        return script("payments").Payer(names, subtensor, "wallets", "v10", "async", "transfers")

    def test_all_begin_with_the_same_money_in_accounts_of_their_own(self) -> None:
        common = script("common")
        accounts = common.purses()
        self.assertEqual(len(accounts), len(common.PURSES) * 4)
        for role, money in common.PURSES.items():
            mine = {common.account(role, side, client) for side in common.SIDES for client in common.CLIENTS}
            self.assertEqual((len(mine), {accounts[name] for name in mine}), (4, {money}))
        self.assertLess(common.PURSES["poor"] * 10**9, common.PRICE)

    def test_a_name_stands_for_every_address(self) -> None:
        payer = self.payer()
        payer.purse("payer")
        answer = {"from": self.ME, "to": ["0x" + "02" * 32, self.OTHER], "text": f"{self.ME} paid 5", "n": 5}
        self.assertEqual(
            payer.named(answer),
            {"from": "<payer>", "to": ["<payer's hotkey>", "<somebody>"], "text": "<payer> paid 5", "n": 5},
        )
        # A node gives each question another number, which no answer has to be the same in.
        said = "Subscription 0x41517fe19b9c7420b0b971c6adde1e44 dropped"
        self.assertEqual(payer.named({"error": said}), {"error": "Subscription <number> dropped"})

    def test_nobody_is_paid_by_two_groups(self) -> None:
        """What an address holds would else depend on which of them came first."""
        payments, common, uris = script("payments"), script("common"), []

        def key(uri: str) -> SimpleNamespace:
            uris.append(uri)
            return self.key(uri, len(uris))

        names = SimpleNamespace(Keypair=SimpleNamespace(create_from_uri=key))
        for side, client, group in itertools.product(common.SIDES, common.CLIENTS, payments.GROUPS):
            payments.Payer(names, None, "wallets", side, client, group).somebody("first")
        self.assertEqual((len(uris), len(set(uris))), (16, 16))

    def test_events_are_in_the_same_order_whatever_the_addresses_are(self) -> None:
        node = SimpleNamespace(get_block_number=lambda block_hash: 77)
        found = []
        for payer_is, other_is in ((self.ME, self.YOU), (self.YOU, self.ME)):
            payer = self.payer(SimpleNamespace(substrate=node))
            payer.people = {payer_is: "<payer>", other_is: "<receiver>"}
            deposits = [{"who": payer_is, "amount": 5}, {"who": other_is, "amount": 5}]

            async def events(deposits: list = deposits) -> list:
                return [
                    {"module_id": "Balances", "event_id": "Deposit", "attributes": one} for one in deposits
                ]

            found.append(asyncio.run(payer.receipt(self.receipt(triggered_events=events())))["events"])
        self.assertEqual([one["who"] for _, one in found[0]], ["<payer>", "<receiver>"])
        self.assertEqual(*found)

    def receipt(self, **more: object) -> SimpleNamespace:
        async def later(value: object) -> object:
            return value

        events = [
            ("SubtensorModule", "NeuronRegistered", [5, 7, self.YOU]),
            ("Balances", "Withdraw", {"who": self.ME, "amount": 5}),
        ]
        fields = {
            "triggered_events": later(
                [{"event": {"module_id": m, "event_id": e, "attributes": a}} for m, e, a in events]
            ),
            "is_success": later(True),
            "error_message": later(None),
            "total_fee_amount": later(5),
            "extrinsic_idx": later(3),
            "get_extrinsic_identifier": lambda: later("77-3"),
            "extrinsic_hash": "0x" + "ab" * 32,
            "block_hash": "0x" + "cd" * 32,
            "finalized": False,
        }
        return SimpleNamespace(**{**fields, **more})

    def test_a_receipt_shows_where_the_money_went(self) -> None:
        node = SimpleNamespace(get_block_number=lambda block_hash: {"0x" + "cd" * 32: 77}[block_hash])
        payer = self.payer(SimpleNamespace(substrate=node))
        payer.purse("payer")
        found = asyncio.run(payer.receipt(self.receipt()))
        self.assertEqual(
            found["events"],
            [
                ["Balances.Withdraw", {"who": "<payer>", "amount": 5}],
                # Numbers of neurons are given in turn, so they are not the same for both sides.
                ["SubtensorModule.NeuronRegistered", None],
            ],
        )
        self.assertEqual((found["fee"], found["finalized"], found["identifier"]), (5, False, True))

        async def wrong() -> str:
            return "78-3"

        found = asyncio.run(payer.receipt(self.receipt(get_extrinsic_identifier=wrong)))
        self.assertFalse(found["identifier"])

    def test_a_payment_nobody_waits_for_may_be_seen_before_or_after_its_block(self) -> None:
        soon = script("payments").soon_or_late

        def answer(after: object, there: int = 95) -> dict:
            amounts = {"balance_before": {"Balance": 100}, "balance_after": after and {"Balance": after}}
            return {"data": amounts, "on the chain": [{"data": {"free": there}}, {"data": {"free": 5}}]}

        self.assertEqual(soon(answer(100)), soon(answer(95)))  # a block came in between, or it did not
        self.assertNotEqual(soon(answer(94)), soon(answer(95)))
        self.assertNotEqual(soon(answer(100, there=94)), soon(answer(100)))  # the chain itself has to agree
        self.assertNotEqual(soon(answer(None)), soon(answer(95)))
        refused = {"success": False, "data": None, "on the chain": []}
        self.assertEqual(soon(refused), refused)

    def test_one_unit_of_money_is_a_difference(self) -> None:
        judge = script("payments").judge_payment
        one = {"success": True, "message": "Success", "on the chain": [{"data": {"free": 10**9}}]}
        two = {**one, "on the chain": [{"data": {"free": 10**9 - 1}}]}
        self.assertEqual(judge("transfers, async", "one TAO", one, one).status, "same")
        row = judge("transfers, async", "one TAO", one, two)
        self.assertEqual((row.part, row.status), ("payments", "different"))

    def test_bittensor_10_pays_first_and_each_group_with_both_clients(self) -> None:
        payments, common = script("payments"), script("common")
        log = []

        class Child:
            def __init__(self, python: str, _script: Path, *args: object) -> None:
                self.key = (python, *args[1:4])
                log.append(("start", self.key))

            def result(self, timeout: float) -> dict:
                time.sleep(0.02)
                log.append(("end", self.key))
                return {"one": {"success": True}, "two": {"success": self.key[0] == "a"}}

        with mock.patch.object(payments, "Child", Child):
            rows = payments.run({"v10": "a", "v11": "b"}, Path("wallets"), "ws://node")
        started = [key for what, key in log if what == "start"]
        asked = {(client, group) for _, _, client, group in started}
        self.assertEqual(asked, {(client, group) for client in common.CLIENTS for group in payments.GROUPS})
        for client, group in asked:
            first, second = ("a", "v10", client, group), ("b", "v11", client, group)
            self.assertLess(log.index(("end", first)), log.index(("start", second)))
        # Two root registrations in one block do not cost the same, so nobody registers at the same time.
        joining = [key for key in started if key[3] == "registrations"]
        for before, after in itertools.pairwise(joining):
            self.assertLess(log.index(("end", before)), log.index(("start", after)))
        self.assertEqual(Counter(row.status for row in rows), {"same": len(asked), "different": len(asked)})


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

    def test_the_newest_build_of_the_chain_is_named_by_its_hash(self) -> None:
        run, commands = script("run"), []

        def answer(command: list[str], **_: object) -> SimpleNamespace:
            commands.append(command)
            return SimpleNamespace(stdout="ghcr.io/x@sha256:ff\n")

        with mock.patch.object(subprocess, "run", answer):
            self.assertEqual((run.image_of(None), commands), (run.IMAGE, []))
            self.assertEqual(run.image_of("testnet"), "ghcr.io/x@sha256:ff")
        tag = "ghcr.io/raofoundation/subtensor-localnet:testnet"
        self.assertEqual((commands[0][:2], commands[0][-1]), (["docker", "pull"], tag))


class ChainProofReportTests(unittest.TestCase):
    def test_it_is_about_the_files_that_are_shipped(self) -> None:
        self.assertEqual(REPORT["adapter"], {name: adapter.sha256(name) for name in adapter.FILES})
        self.assertEqual([REPORT["sdks"][side]["bittensor"] for side in ("v10", "v11")], [V10, V11])

    def test_everything_was_compared_and_nothing_was_different(self) -> None:
        self.assertEqual((REPORT["counts"]["different"], REPORT["counts"]["not compared"]), (0, 0))
        self.assertEqual(REPORT["total"], sum(REPORT["counts"][status] for status in AGREES))
        self.assertEqual(
            {group["part"] for group in REPORT["groups"]},
            {"reads", "raw", "writes", "payments", "subnet", "messages"},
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
