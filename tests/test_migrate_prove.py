"""`migrate prove`: the same questions to both SDKs. Stand-in interpreters answer here; no network, no SDK."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor.__main__ import main
from auditor.migrate import adapter, prove
from auditor.migrate.adapter import probes
from auditor.migrate.deps import V10, V11
from auditor.migrate.prove import NOT_ASKED, environment, prove_repo
from auditor.migrate.report import prove_to_json, prove_to_markdown
from auditor.model import AuditError

HOTKEYS = "metagraph(netuid).hotkeys"
STAND_IN = """#!{python}
import json, os, sys, time
args, about = sys.argv[1:], json.loads({about!r})
home = os.listdir(os.environ["HOME"]) if "-c" not in args else []
with open(about["log"], "a") as log:
    log.write(json.dumps([args, dict(os.environ, FILES=home)]) + "\\n")
if "-c" in args:
    if about["sdk"] == "none":
        sys.exit("importlib.metadata.PackageNotFoundError: No package metadata was found for bittensor")
    print(json.dumps([about["sdk"], "3.12.1", [name for name in about["lacks"] if name in args]]))
    raise SystemExit
open(os.path.join(os.environ["HOME"], "left"), "w").close()
time.sleep(about["sleeps"])
if about["fails"]:
    sys.exit("Traceback ...\\n" + about["fails"])
inputs = json.load(open(args[args.index("--inputs") + 1])) if "--inputs" in args else {{}}
report = {{
    "sdk": about["sdk"], "python": "3.12.1", "block": inputs.get("block", 100), "seconds": 0.5,
    "inputs": inputs.get("inputs", {{"netuid": 2, "hotkey": "5H"}}),
    "results": about["results"]["no chain" if "--no-chain" in args else "chain"],
}}
json.dump(report, open(args[args.index("--out") + 1], "w"))
"""


def value(what: object, kind: str = "int") -> dict:
    return {"type": kind, "value": what}


def error(kind: str, message: str = "") -> dict:
    return {"error": kind, "message": message}


class ProveCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.said = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def stand_in(
        self, sdk: str, results: dict, *, fails: str = "", sleeps: float = 0, lacks: tuple[str, ...] = ()
    ) -> Path:
        """A program that answers like an interpreter with that SDK."""
        if os.name == "nt":
            self.skipTest("it starts by its #! line; bittensor's wallet has no package for Windows either")
        path = self.root / f"python-{sdk}"
        parts: dict[str, dict] = {"chain": {}, "no chain": {}}
        for call, found in results.items():
            on_chain = prove._group(call) in ("chain", "metagraph")
            parts["chain" if on_chain else "no chain"][call] = found
        about = {"sdk": sdk, "results": parts, "fails": fails, "sleeps": sleeps, "lacks": lacks}
        about["log"] = str(self.root / f"{sdk}.log")
        path.write_text(STAND_IN.format(python=sys.executable, about=json.dumps(about)))
        path.chmod(0o755)
        return path

    def calls(self, sdk: str, chain: bool = True) -> list[tuple[list[str], dict[str, str]]]:
        """The runs that asked a chain, or those that asked the rest."""
        lines = (self.root / f"{sdk}.log").read_text().splitlines()
        runs = [(args, env) for args, env in map(json.loads, lines) if "-c" not in args]
        return [(args, env) for args, env in runs if ("--no-chain" in args) != chain]

    def prove(self, one: dict, two: dict, target: Path | None = None, **more: object) -> prove.ProveResult:
        pythons = {"v10_python": self.stand_in(V10, one), "v11_python": self.stand_in(V11, two)}
        return prove_repo(target, **{"netuid": 2, "network": "local", **pythons, **more})

    def statuses(self, one: dict, two: dict) -> tuple[list[str], int]:
        result = self.prove(one, two)
        return [row.status for row in result.rows], result.exit_code


class CompareTests(ProveCase):
    def test_the_same_answers(self) -> None:
        answers = {"tempo(netuid)": value(360), HOTKEYS: value(["5H"], "list"), "Balance(1.5)": value(1)}
        result = self.prove(answers, answers)
        self.assertEqual([row.status for row in result.rows], ["same"] * 3)
        self.assertEqual([row.group for row in result.rows], ["offline", "chain", "metagraph"])
        self.assertEqual((result.exit_code, result.block, result.netuid), (0, 100, 2))
        text = prove_to_markdown(result)
        self.assertIn("**Result: SAME**", text)
        self.assertIn("bittensor 10.5.0", text)
        self.assertIn("bittensor 11.3.16", text)
        self.assertIn(adapter.sha256(adapter.CORE), text)

    def test_another_value_or_type_is_a_difference(self) -> None:
        self.assertEqual(
            self.statuses({"tempo(netuid)": value(360)}, {"tempo(netuid)": value(361)}), (["different"], 1)
        )
        self.assertEqual(
            self.statuses({"tempo(netuid)": value(1)}, {"tempo(netuid)": value(1, "float")}),
            (["different"], 1),
        )
        result = self.prove({HOTKEYS: value(["5H", "5G"])}, {HOTKEYS: value(["5H", "5F"])})
        text = prove_to_markdown(result)
        self.assertIn("**Result: DIFFERENT**", text)
        self.assertIn('"5G"', text)  # the place where they part, not the whole answer
        self.assertIn('"5F"', text)
        self.assertNotIn('"5H"', text)

    def test_errors(self) -> None:
        call = "subnet(missing)"
        for one, two, expected in (
            (error("ValueError", "x"), error("ValueError", "x"), (["same"], 0)),
            (error("ValueError", "x"), error("ValueError", "y"), (["same error"], 0)),
            (error("ValueError", "x"), error("KeyError", "x"), (["different"], 1)),
            (error("ValueError", "x"), value(None), (["different"], 1)),
        ):
            with self.subTest(one=one, two=two):
                self.assertEqual(self.statuses({call: one}, {call: two}), expected)

    def test_a_block_the_node_no_longer_has_is_no_difference(self) -> None:
        for gone in (
            error("StateDiscardedError", "State discarded for 0x1."),
            error("SubstrateRequestException", "Client error: UnknownBlock: State already discarded for 0x"),
            # what bittensor 10 gives for the children of a key then
            value({"tuple": [False, [], "Subtensor returned: State discarded for 0x12."]}, "tuple"),
        ):
            for one, two in ((gone, value(1)), (value(1), gone), (gone, gone)):
                with self.subTest(one=one, two=two):
                    self.assertEqual(
                        self.statuses({"tempo(netuid)": one}, {"tempo(netuid)": two}), (["not available"], 1)
                    )
        gone = {"tempo(netuid)": gone}
        self.assertIn("**Result: NOT ALL COMPARED**", prove_to_markdown(self.prove(gone, gone)))

    def test_a_lost_connection_is_no_difference(self) -> None:
        for lost in (error("TimeoutError"), error("ConnectionClosedError", "x"), error("_ConnectionFailed")):
            with self.subTest(lost):
                self.assertEqual(
                    self.statuses({"tempo(netuid)": value(1)}, {"tempo(netuid)": lost}),
                    (["not compared"], 1),
                )

    def test_a_question_only_one_side_answered(self) -> None:
        self.assertEqual(
            self.statuses({"a": value(1), "b": value(1)}, {"a": value(1)})[0], ["same", "different"]
        )

    def test_known_differences_are_shown_and_accepted_only_as_known(self) -> None:
        call = "utils.networking.ip_to_int('nope')"
        self.assertIn(call, probes.OBJECTS)
        known = ({call: error("AddrFormatError", "x")}, {call: error("ValueError", "y")})
        self.assertEqual(self.statuses(*known), (["known"], 0))
        self.assertIn("## Known differences", prove_to_markdown(self.prove(*known)))
        self.assertEqual(self.statuses(known[0], {call: error("KeyError")}), (["different"], 1))

    def test_identities_that_bittensor_10_cannot_read(self) -> None:
        for call in ("get_delegate_identities()", "query_identity(second_coldkey)"):
            with self.subTest(call):
                self.assertIn(call, probes.READS)
                crash, answer = error("UnicodeDecodeError", "x"), value({"dict": []}, "dict")
                self.assertEqual(self.statuses({call: crash}, {call: answer}), (["known"], 0))
                self.assertEqual(self.statuses({call: answer}, {call: crash}), (["different"], 1))

    def test_a_known_difference_inside_an_answer(self) -> None:
        def block(own: str, inner: str, length: int = 9) -> dict:
            nested = {"dict": [["call_function", "remark"], ["call_hash", inner]]}
            argument = {"dict": [["name", "calls"], ["value", [nested, nested]]]}
            call = {"dict": [["call_args", [argument]], ["call_hash", own]]}
            extrinsic = {"value": {"dict": [["extrinsic_length", length], ["call", call]]}}
            return value({"object": "BlockInfo", "fields": {"extrinsics": [extrinsic]}}, "BlockInfo")

        call = "get_block_info()"
        self.assertIn(call, probes.READS)
        one, two = {call: block("0x1", "0x2")}, {call: block("0x1", "0x3")}
        self.assertEqual(self.statuses(one, two), (["known"], 0))
        text = prove_to_markdown(self.prove(one, two))
        self.assertIn(".extrinsics[0].value['call']['call_args'][0]['value'][0]['call_hash']", text)
        for other in (block("0x9", "0x3"), block("0x1", "0x3", length=8), block("0x9", "0x2")):
            self.assertEqual(self.statuses(one, {call: other}), (["different"], 1))
        more = json.loads(json.dumps(two))
        more[call]["value"]["fields"]["timestamp"] = None  # a field that one side does not have
        self.assertEqual(self.statuses(one, more), (["different"], 1))
        other = "get_children(hotkey, netuid)"  # what is known about one question says nothing about others
        self.assertEqual(self.statuses({other: one[call]}, {other: two[call]}), (["different"], 1))

    def test_nothing_compared_is_no_success(self) -> None:
        self.assertEqual(self.statuses({}, {}), ([], 1))

    def test_json(self) -> None:
        data = json.loads(prove_to_json(self.prove({"a": value(1)}, {"a": value(2)})))
        self.assertEqual(data["schema"], "slra-migrate-prove/1")
        self.assertEqual((data["exit_code"], data["block"], data["netuid"]), (1, 100, 2))
        self.assertEqual(data["summary"]["different"], 1)
        (row,) = data["rows"]
        self.assertEqual((row["call"], row["status"]), ("a", "different"))


class RunTests(ProveCase):
    def test_both_are_asked_the_same_and_see_nothing_of_the_user(self) -> None:
        self.prove({"a": value(1)}, {"a": value(1)}, block=77)
        ((first, env),) = self.calls(V10)
        self.assertEqual(first[first.index("--block") + 1], "77")
        self.assertEqual(first[first.index("--netuid") + 1], "2")
        ((second, other),) = self.calls(V11)
        self.assertIn("--inputs", second)
        for one in (first, second):
            self.assertEqual(Path(one[2]).name, "probes.py")
            self.assertEqual(one[:2], ["-I", "-B"])
        runs = [env, other, *(one for sdk in (V10, V11) for _args, one in self.calls(sdk, chain=False))]
        self.assertEqual(len(runs), 4)
        for one in runs:
            self.assertNotEqual(one["HOME"], os.environ.get("HOME"))
            self.assertEqual(one["FILES"], [])  # no wallet is there, and nothing of an earlier run
        with mock.patch.dict(os.environ, {"BT_WALLET_PATH": "/secret", "MY_TOKEN": "x"}):
            self.prove({"a": value(1)}, {"a": value(1)})
        self.assertFalse({"BT_WALLET_PATH", "MY_TOKEN"} & set(self.calls(V10)[-1][1]))

    def test_the_chain_is_asked_without_anything_else_in_between(self) -> None:
        """A node keeps the state of a block only for some time."""
        self.prove({"a": value(1)}, {"a": value(1)}, client="both", everything=True)
        for sdk in (V10, V11):
            ((rest, _env),) = self.calls(sdk, chain=False)
            self.assertIn("--messages", rest)
            clients = []
            for args, _env in self.calls(sdk):
                self.assertIn("--no-objects", args)
                self.assertNotIn("--messages", args)
                clients.append(args[args.index("--client") + 1])
            self.assertEqual(clients, ["blocking", "async"])
            for args, _env in [*self.calls(sdk), (rest, None)]:
                self.assertIn("--all", args)

    def test_a_run_that_fails_is_an_input_error_with_its_last_words(self) -> None:
        broken = self.stand_in(V10, {}, fails="netuid 2 has no neurons at block 5")
        other = self.stand_in(V11, {})
        with self.assertRaisesRegex(AuditError, "netuid 2 has no neurons at block 5"):
            prove_repo(None, netuid=2, network="local", v10_python=broken, v11_python=other)

    def test_a_block_that_is_too_old_for_the_node(self) -> None:
        said = "async_substrate_interface.errors.StateDiscardedError: State discarded for 0x12."
        broken = self.stand_in(V10, {}, fails=said)
        with self.assertRaisesRegex(AuditError, r"State discarded for 0x12\. .*--network archive"):
            prove_repo(None, netuid=2, block=5, v10_python=broken, v11_python=self.stand_in(V11, {}))

    def test_a_run_that_does_not_end(self) -> None:
        slow = self.stand_in(V10, {}, sleeps=30)
        other = self.stand_in(V11, {})
        with self.assertRaisesRegex(AuditError, "did not finish in 1 s"):
            prove_repo(None, netuid=2, v10_python=slow, v11_python=other, timeout=1)

    def test_the_versions_must_fit(self) -> None:
        good = {"v10_python": self.stand_in(V10, {}), "v11_python": self.stand_in(V11, {})}
        old = self.stand_in("10.3.1", {})
        new = self.stand_in("11.4.0", {})
        with self.assertRaisesRegex(AuditError, "10.3.1"):
            prove_repo(None, netuid=2, **{**good, "v10_python": old})
        with self.assertRaisesRegex(AuditError, "11.4.0"):
            prove_repo(None, netuid=2, **{**good, "v11_python": new})
        with self.assertRaisesRegex(AuditError, "cannot run"):
            prove_repo(None, netuid=2, **{**good, "v11_python": self.root / "missing"})
        without = self.stand_in("none", {})
        with self.assertRaisesRegex(AuditError, "python-none: .*No package metadata was found for bittensor"):
            prove_repo(None, netuid=2, **{**good, "v11_python": without})

    def test_an_interpreter_must_have_what_the_adapter_imports(self) -> None:
        lacks = ("fastapi", "numpy")
        good = {"v10_python": self.stand_in(V10, {}, lacks=lacks), "v11_python": self.stand_in(V11, {})}
        prove_repo(None, netuid=2, **good)  # bittensor 10 brings what it needs
        with self.assertRaisesRegex(AuditError, r"-m pip install 'fastapi>=[^']+' 'numpy>=[^']+'$"):
            prove_repo(None, netuid=2, **{**good, "v11_python": self.stand_in(V11, {}, lacks=lacks)})

    def test_an_interpreter_for_calls_of_its_own_must_have_the_client_for_them(self) -> None:
        pythons = self.stand_in(V10, {}), self.stand_in(V11, {}, lacks=("async_substrate_interface",))
        prove.sides(*pythons)
        with self.assertRaisesRegex(AuditError, r"-m pip install 'async-substrate-interface>=[^']+'$"):
            prove.sides(*pythons, own_calls=True)

    def test_an_address_with_a_key_in_it_is_not_shown(self) -> None:
        secret = "wss://user:hunter2@node.example.com/v1/hunter3?key=hunter4"
        answers = {"a": error("X", f"cannot reach {secret}")}
        result = self.prove(answers, answers, network=secret)
        for text in (prove_to_markdown(result), prove_to_json(result)):
            self.assertIn("wss://node.example.com", text)
            self.assertNotIn("hunter", text)
        token = "0123456789abcdef"
        for address in (f"wss://node.example.com/v1/{token}/ws", f"wss://node.example.com?key={token}"):
            answers = {"a": error("X", f"refused: {token}")}  # a part of the address alone
            self.assertNotIn(token, prove_to_markdown(self.prove(answers, answers, network=address)))
        broken = self.stand_in(V10, {}, fails=f"cannot reach {secret}")
        with self.assertRaises(AuditError) as caught:
            prove_repo(None, netuid=2, network=secret, v10_python=broken, v11_python=broken)
        self.assertNotIn("hunter", str(caught.exception))

    def test_without_a_chain(self) -> None:
        answers = {"Balance(1.5)": value(1)}
        result = self.prove(answers, answers, chain=False)
        for sdk in (V10, V11):
            self.assertEqual((len(self.calls(sdk, chain=False)), self.calls(sdk)), (1, []))
        self.assertIsNone(result.block)
        self.assertNotIn("netuid", prove_to_markdown(result))

    def test_the_answers_can_be_kept(self) -> None:
        folder = self.root / "answers"
        call = "tempo(netuid)"
        self.prove({"a": value(1), call: value(3)}, {"a": value(2), call: value(4)}, answers=folder)
        kept = {path.name: json.loads(path.read_text())["results"] for path in folder.iterdir()}
        self.assertEqual(
            kept,
            {
                "bittensor-10-no-chain.json": {"a": value(1)},
                "bittensor-11-no-chain.json": {"a": value(2)},
                "bittensor-10-blocking.json": {call: value(3)},
                "bittensor-11-blocking.json": {call: value(4)},
            },
        )


class RepositoryTests(ProveCase):
    CODE = """import bittensor as bt

sub = bt.Subtensor()
graph = sub.metagraph(2)
print(graph.hotkeys, graph.uids, sub.get_current_block(), sub.tempo(2))
sub.set_weights(wallet, 2, [0], [1.0])
bt.logging.info("x")
"""
    ANSWERS = {"tempo(netuid)": value(1), HOTKEYS: value([]), "metagraph(netuid).uids": value(3)}

    def repo(self, files: dict[str, str | bytes]) -> Path:
        root = self.root / "repo"
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return root

    def test_what_a_repository_uses_is_matched_with_the_questions(self) -> None:
        two = {**self.ANSWERS, "metagraph(netuid).uids": value(4)}
        for migrated in (False, True):
            code = self.CODE.replace("import bittensor", "import bittensor_v10") if migrated else self.CODE
            files = {"miner.py": code} | ({adapter.CORE: adapter.data(adapter.CORE)} if migrated else {})
            result = self.prove(self.ANSWERS, two, self.repo(files))
            used = {one.name: (one.asked, one.result) for one in result.used}
            with self.subTest(migrated=migrated):
                self.assertEqual(used["Subtensor.metagraph"], (2, "different"))
                self.assertEqual(used["Metagraph.hotkeys"], (1, "same"))
                self.assertEqual(used["Metagraph.uids"], (1, "different"))
                self.assertEqual(used["Subtensor.tempo"], (1, "same"))
                self.assertEqual(used["Subtensor.set_weights"][0], 0)
                self.assertIn("writes", used["Subtensor.set_weights"][1])
                self.assertIn("every block", used["Subtensor.get_current_block"][1])
        text = prove_to_markdown(result)
        self.assertIn("## What this repository uses", text)
        self.assertIn("`miner.py:4`", text)

    def test_what_only_a_chain_can_answer_is_named_when_none_was_asked(self) -> None:
        answers = {"Balance(1.5)": value(1)}
        result = self.prove(answers, answers, self.repo({"a.py": self.CODE}), chain=False)
        used = {one.name: one.result for one in result.used}
        self.assertEqual(used["Subtensor.tempo"], "no chain was asked")
        self.assertIn("writes", used["Subtensor.set_weights"])

    def test_helpers_and_modules(self) -> None:
        code = """import bittensor as bt
from bittensor.core.metagraph import AsyncMetagraph
from bittensor.core.extrinsics import weights
from bittensor.utils.weight_utils import process_weights_for_netuid
bt.logging.info("x")
"""
        call = probes.WITH_CLIENT[0]
        answers = {"weights(netuid)": value(1), call: value(2), "said('info', None)": value("x")}
        answers |= {"metagraph(netuid).n": value(3)}
        result = self.prove(answers, answers, self.repo({"a.py": code}), client="both")
        used = {one.name: (one.asked, one.result) for one in result.used}
        self.assertEqual(used["process_weights_for_netuid"], (2, "same"))
        self.assertEqual(used["logging"], (1, "same"))
        self.assertEqual(used["AsyncMetagraph"], (1, "same"))
        self.assertEqual(used["weights"][0], 0)  # the module, not the read of that name
        self.assertIn("module", used["weights"][1])

    def test_the_awaiting_client_is_asked_when_the_code_uses_it(self) -> None:
        self.prove(self.ANSWERS, self.ANSWERS, self.repo({"a.py": self.CODE}))
        self.assertEqual([args[args.index("--client") + 1] for args, _env in self.calls(V11)], ["blocking"])
        code = "import bittensor as bt\nsub = bt.AsyncSubtensor()\n"
        result = self.prove(self.ANSWERS, self.ANSWERS, self.repo({"a.py": code}))
        self.assertEqual([args[args.index("--client") + 1] for args, _env in self.calls(V11)[1:]], ["async"])
        self.assertEqual({row.client for row in result.rows}, {"async"})

    def test_an_edited_adapter_is_not_the_one_that_was_compared(self) -> None:
        files = {"m.py": "import bittensor_v10\n", adapter.CORE: adapter.data(adapter.CORE) + b"x = 1\n"}
        result = self.prove(self.ANSWERS, self.ANSWERS, self.repo(files))
        self.assertEqual(result.exit_code, 1)
        self.assertIn(f"`{adapter.CORE}:1`", prove_to_markdown(result))

    def test_every_name_is_asked_about_or_has_a_reason(self) -> None:
        """Three classes stand only in the answers about a metagraph; they are listed by hand."""
        asked = {re.match(r"\w+", call)[0] for call in probes.READS + probes.PLAIN + probes.METAGRAPHS}
        names = {f"Subtensor.{name}" for name in asked}
        names |= {f"Metagraph.{name}" for name in probes.METAGRAPH_FIELDS} | set(NOT_ASKED)
        for owner in ("Subtensor", "AsyncSubtensor", "Metagraph", "AsyncMetagraph"):
            for name in adapter.surface().members(f"bittensor_v10.{owner}"):
                if not name.startswith("_"):
                    self.assertIn(f"{owner.removeprefix('Async')}.{name}", names)
        words = " ".join(probes.OBJECTS + probes.PASSWORDS + probes.MESSAGES + probes.WITH_CLIENT)
        names |= set(re.findall(r"\w+", words))
        names |= {"Subtensor", "AsyncSubtensor", "Metagraph", "AsyncMetagraph"}
        names |= {"MetagraphInfoEmissions", "MetagraphInfoParams", "MetagraphInfoPool"}
        self.assertEqual(sorted(set(adapter.name_table()) - names), [])
        known = set(adapter.name_table()) | {name for name in NOT_ASKED if "." in name}
        self.assertEqual(sorted(set(NOT_ASKED) - known), [])
        both = {name for name in NOT_ASKED if name in set(re.findall(r"\w+", words))}
        self.assertEqual(both, set())  # a reason for what is asked after all


class EnvironmentTests(ProveCase):
    """How the two SDKs are installed; pip and venv are played by a function."""

    def setUp(self) -> None:
        super().setUp()
        self.ran: list[list[str]] = []
        self.wheel, self.fails = b"wheel", ""

    def run_(self, command: list[object], **_more: object) -> str:
        words = [str(word) for word in command]
        self.ran.append(words)
        if self.fails and self.fails in words:
            raise AuditError("No matching distribution found")
        if "venv" in words:
            python = Path(words[-1]) / prove.PYTHON
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("")
        if "download" in words:
            target = Path(words[words.index("--dest") + 1])
            (target / "bittensor-10.5.0-py3-none-any.whl").write_bytes(self.wheel)
        return ""

    def make(self, digest: str) -> Path:
        with (
            mock.patch.object(prove, "_run", self.run_),
            mock.patch.object(prove, "PINNED", {V10: (digest, "MIT")}),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return environment(V10, self.root / "cache")

    def test_it_is_made_once_from_the_wheel_the_index_was_built_from(self) -> None:
        digest = "ad2a3a8f9b3b0d4b6a1b3f2d1c0e9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e"
        with self.assertRaisesRegex(AuditError, "SHA-256"):
            self.make(digest)
        self.assertFalse(
            any("install" in words for words in self.ran)
        )  # not installed when it is another file
        import hashlib

        digest = hashlib.sha256(self.wheel).hexdigest()
        python = self.make(digest)
        self.assertTrue(python.is_file())
        (install,) = [words for words in self.ran if "install" in words]
        self.assertTrue(install[-1].endswith(".whl") or any(word.endswith(".whl") for word in install))
        count = len(self.ran)
        self.assertEqual(self.make(digest), python)
        self.assertEqual(len(self.ran), count)  # it is there already

    def test_one_that_failed_half_way_is_made_again(self) -> None:
        import hashlib

        digest = hashlib.sha256(self.wheel).hexdigest()
        self.fails = "install"
        with self.assertRaisesRegex(AuditError, "--v10-python"):  # what to do instead
            self.make(digest)
        self.fails = ""
        self.ran.clear()
        self.make(digest)
        self.assertTrue(any("venv" in words for words in self.ran))

    def test_the_eleven_side_gets_what_the_adapter_needs(self) -> None:
        needs = prove.requirements(V11).values()
        self.assertIn(adapter.REQUIRES[adapter.CORE]["numpy"], needs)
        self.assertIn(adapter.REQUIRES[adapter.NET]["fastapi"], needs)
        self.assertEqual(prove.requirements(V10), {})

    def test_calls_of_its_own_need_one_package_more(self) -> None:
        raw = set(adapter.REQUIRES_LATER["substrate"].values())
        self.assertFalse(raw & set(prove.requirements(V11).values()))  # nothing that is asked here needs it
        self.assertLessEqual(raw, set(prove.requirements(V11, own_calls=True).values()))
        self.assertEqual(prove.requirements(V10, own_calls=True), {})  # bittensor 10 brings it


class CommandTests(ProveCase):
    def run_main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["migrate", "prove", *argv])
        return code, out.getvalue(), err.getvalue()

    def test_command_line(self) -> None:
        answers = {"a": value(1)}
        pythons = ["--v10-python", str(self.stand_in(V10, answers))]
        pythons += ["--v11-python", str(self.stand_in(V11, answers))]
        report = self.root / "report.md"
        code, out, _err = self.run_main(
            "--netuid", "2", "--network", "local", *pythons, "--output", str(report)
        )
        self.assertEqual(code, 0)
        self.assertIn("**Result: SAME**", out)
        self.assertEqual(report.read_text(), out)
        code, out, _err = self.run_main("--netuid", "2", *pythons, "--json")
        self.assertEqual((code, json.loads(out)["exit_code"]), (0, 0))
        code, _out, err = self.run_main(*pythons)
        self.assertEqual(code, 3)
        self.assertIn("--netuid", err)
        self.assertEqual(self.run_main("--no-chain", *pythons)[0], 0)


class ProbesTests(unittest.TestCase):
    def test_the_script_starts_without_an_sdk(self) -> None:
        script = Path(probes.__file__)
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(script), "--help"], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    @unittest.skipIf(os.name == "nt", "HOME does not name the home folder there")
    def test_the_home_folder_is_not_named(self) -> None:
        """Each run has its own, so an answer that names it would differ."""
        with tempfile.TemporaryDirectory() as folder:
            home, out = Path(folder, "somewhere"), Path(folder, "out.json")
            rows = {"wallet()": value(f"{home}/.bittensor", "str"), "x": error("OSError", f"no {home}/y")}
            with (
                mock.patch.dict(os.environ, {"HOME": str(home)}),
                mock.patch.dict(sys.modules, {"some_sdk": mock.Mock(__version__="1")}),
                mock.patch.object(probes, "run_objects", return_value=rows),
                mock.patch.object(sys, "argv", ["probes.py"]),
                mock.patch.object(sys, "path", list(sys.path)),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                probes.main(["--no-chain", "--module", "some_sdk", "--out", str(out)])
            results = json.loads(out.read_text())["results"]
        self.assertEqual(results["wallet()"], value("<home>/.bittensor", "str"))
        self.assertEqual(results["x"], error("OSError", "no <home>/y"))


if __name__ == "__main__":
    unittest.main()
