"""The server for AI coding tools: the Model Context Protocol, spoken in both of its forms, and the tools."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from auditor import __version__, mcp, tools
from auditor.audit import run_audit
from auditor.chain import ChainError
from auditor.migrate.adapter import CORE
from auditor.migrate.apply import apply_repo
from auditor.migrate.deps import V10, V11
from auditor.model import AuditError
from auditor.update import timeline, watch
from tests.fake_chain import Chain
from tests.fake_votes import HEAD as LAST, Steps, Votes
from tests.test_newcomers import STEPS, Node
from tests.test_rulebook import HEAD, Past
from tests.test_watch import FETCHED
from tests.test_watch import Node as Held

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "v10-subnet"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
VERSION, CAPABILITIES, INFO = (
    f"io.modelcontextprotocol/{key}" for key in ("protocolVersion", "clientCapabilities", "serverInfo")
)
ENVELOPE = {VERSION: MODERN, CAPABILITIES: {}}
OLD = "import bittensor as bt\n\nsubtensor = bt.Subtensor()\nprint(subtensor.get_current_block())\n"


def message(method: str, params: object = None, **rest: object) -> dict:
    return {"jsonrpc": "2.0", "method": method, **({} if params is None else {"params": params}), **rest}


class Talk:
    """A client: it numbers its requests and reads the answers."""

    def __init__(self, version: str | None = MODERN) -> None:
        self.server, self.last = mcp.Server(), 0
        self.version = version
        if version != MODERN and version is not None:
            self.hello = self.ask("initialize", self.greeting(version))["result"]
            assert self.send(message("notifications/initialized")) is None

    @staticmethod
    def greeting(version: str) -> dict:
        return {
            "protocolVersion": version,
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        }

    def send(self, sent: object) -> object:
        answer = self.server.answer(sent if isinstance(sent, bytes) else json.dumps(sent).encode())
        if answer is None:
            return None
        assert b"\n" not in answer
        return json.loads(answer)

    def ask(self, method: str, params: dict | None = None) -> dict:
        self.last += 1
        if self.version == MODERN:
            params = {**(params or {}), "_meta": ENVELOPE}
        answer = self.send(message(method, params, id=self.last))
        assert isinstance(answer, dict) and (answer["jsonrpc"], answer["id"]) == ("2.0", self.last), answer
        return answer

    def error(self, method: str, params: dict | None = None) -> tuple[int, str]:
        error = self.ask(method, params)["error"]
        return error["code"], error["message"]

    def call(self, name: str, **arguments: object) -> str:
        result = self.ask("tools/call", {"name": name, "arguments": arguments})["result"]
        (content,) = result["content"]
        assert (content["type"], result["isError"]) == ("text", False), content
        return content["text"]

    def refused(self, name: str, **arguments: object) -> str:
        result = self.ask("tools/call", {"name": name, "arguments": arguments})["result"]
        assert result["isError"] is True, result
        return result["content"][0]["text"]


class ProtocolTests(unittest.TestCase):
    def test_a_client_that_shakes_hands_first(self) -> None:
        for version in LEGACY:
            with self.subTest(version=version):
                talk = Talk(version)
                self.assertEqual(talk.hello["protocolVersion"], version)
                self.assertEqual(talk.hello["capabilities"], {"tools": {}})
                self.assertEqual(talk.hello["serverInfo"]["version"], __version__)
                self.assertIn("lookup_bittensor_name", talk.hello["instructions"])
                listed = talk.ask("tools/list")["result"]
                self.assertEqual(set(listed), {"tools"})
                self.assertEqual(set(talk.ask("tools/call", CHECK)["result"]), {"content", "isError"})

    def test_a_version_from_before_or_after_gets_the_last_one_with_a_handshake(self) -> None:
        for version in ("2023-01-01", MODERN, "2099-01-01"):
            self.assertEqual(
                Talk(None).ask("initialize", Talk.greeting(version))["result"]["protocolVersion"], LEGACY[0]
            )

    def test_a_client_without_a_handshake(self) -> None:
        talk = Talk()
        found = talk.ask("server/discover")["result"]
        self.assertEqual((found["supportedVersions"], found["capabilities"]), ([MODERN], {"tools": {}}))
        self.assertIn("lookup_bittensor_name", found["instructions"])
        listed, called = talk.ask("tools/list")["result"], talk.ask("tools/call", CHECK)["result"]
        for result in (found, listed, called):
            self.assertEqual(result["resultType"], "complete")
            self.assertEqual(result["_meta"][INFO]["version"], __version__)
        for result in (found, listed):
            self.assertEqual((result["ttlMs"] > 0, result["cacheScope"]), (True, "public"))
        self.assertEqual(listed["tools"], Talk(LEGACY[0]).ask("tools/list")["result"]["tools"])

    def test_both_kinds_of_client_can_use_one_server(self) -> None:
        talk = Talk(LEGACY[0])
        both = [message("tools/list", {"_meta": ENVELOPE}, id="new"), message("tools/list", id="old")]
        self.assertEqual(["resultType" in talk.send(one)["result"] for one in both], [True, False])

    def test_a_version_that_it_does_not_have(self) -> None:
        for version in ("1900-01-01", LEGACY[0]):
            answer = Talk(None).send(message("tools/list", {"_meta": {**ENVELOPE, VERSION: version}}, id=1))
            self.assertEqual(answer["error"]["code"], -32022)
            self.assertEqual(answer["error"]["data"], {"supported": [MODERN], "requested": version})

    def test_a_request_that_says_too_little_of_its_client(self) -> None:
        for params in ({"_meta": {VERSION: MODERN}}, {"_meta": {**ENVELOPE, CAPABILITIES: None}}):
            error = Talk(None).send(message("tools/list", params, id=1))["error"]
            self.assertEqual(error["code"], -32602)
            self.assertIn(CAPABILITIES, error["message"])
        odd = message("tools/list", {"_meta": {**ENVELOPE, VERSION: 7}}, id=1)
        self.assertEqual(Talk(None).send(odd)["error"]["code"], -32602)
        for params in (None, {}, {"_meta": {}}):  # neither a handshake nor an envelope
            error = Talk(None).send(message("tools/list", params, id=1))["error"]
            self.assertEqual(error["code"], -32602)
            self.assertIn(VERSION, error["message"])

    def test_ping(self) -> None:
        self.assertEqual(Talk(None).send(message("ping", id=1))["result"], {})  # before the handshake too
        self.assertEqual(Talk(LEGACY[0]).ask("ping")["result"], {})
        self.assertEqual(Talk().error("ping")[0], -32601)  # 2026-07-28 has none

    def test_what_it_does_not_offer(self) -> None:
        for talk in (Talk(), Talk(LEGACY[0])):
            for method in ("resources/list", "prompts/list", "logging/setLevel", "subscriptions/listen", "x"):
                self.assertEqual(talk.error(method)[0], -32601, method)
        self.assertEqual(Talk().error("initialize", Talk.greeting(MODERN))[0], -32601)
        self.assertEqual(Talk(LEGACY[0]).error("server/discover")[0], -32601)

    def test_a_notification_is_never_answered(self) -> None:
        for talk in (Talk(), Talk(LEGACY[0]), Talk(None)):
            for method in (
                "notifications/cancelled",
                "notifications/initialized",
                "notifications/x",
                "tools/list",
            ):
                self.assertIsNone(talk.send(message(method, {"requestId": 1})))
            self.assertIsNone(talk.send(message("notifications/x", "no object")))
        self.assertIsNone(
            Talk().send({"jsonrpc": "2.0", "id": 5, "result": {}})
        )  # it never asked for anything

    def test_what_is_no_request(self) -> None:
        talk = Talk(LEGACY[0])
        for sent, code in (
            (b"{", -32700),
            (b"\xff\xfe", -32700),
            (b"[" * 100_000, -32700),
            (b"7", -32600),
            ({"id": 1, "method": "ping"}, -32600),
            ({"jsonrpc": "1.0", "id": 1, "method": "ping"}, -32600),
            ({"jsonrpc": "2.0", "id": 1}, -32600),
            ({"jsonrpc": "2.0", "id": 1, "method": 5}, -32600),
            (message("ping", id=None), -32600),
            (message("ping", id=True), -32600),
            (message("ping", id=1.5), -32600),
            (message("ping", "no object", id=1), -32602),
        ):
            with self.subTest(sent=str(sent)[:60]):
                answer = talk.send(sent)
                self.assertEqual(answer["error"]["code"], code)
                known = isinstance(sent, dict) and type(sent.get("id")) is int
                self.assertEqual(answer.get("id"), 1 if known else None)
                self.assertEqual("id" in answer, known)

    def test_several_messages_at_once(self) -> None:
        ping, note = message("ping", id=1), message("notifications/initialized")
        for version in LEGACY[2:]:  # 2025-06-18 took them out again
            talk = Talk(version)
            self.assertEqual([one["id"] for one in talk.send([ping, note, {**ping, "id": "b"}])], [1, "b"])
            self.assertIsNone(talk.send([note, note]))
            self.assertEqual(talk.send([])["error"]["code"], -32600)
        for talk in (Talk(LEGACY[0]), Talk(LEGACY[1]), Talk()):
            self.assertEqual(talk.send([ping])["error"]["code"], -32600)

    def test_a_call_that_is_malformed(self) -> None:
        for talk in (Talk(), Talk(LEGACY[0])):
            self.assertEqual(talk.error("tools/call", {"name": "nothing"}), (-32602, "Unknown tool: nothing"))
            for params in ({}, {"name": 5}, {**CHECK, "arguments": "code"}, {**CHECK, "arguments": ["code"]}):
                self.assertEqual(talk.error("tools/call", params)[0], -32602, params)
            self.assertEqual(talk.error("tools/list", {"cursor": "2"})[0], -32602)  # there is one page

    def test_an_argument_that_does_not_fit_is_told_to_the_model(self) -> None:
        talk = Talk()
        for name, arguments, said in (
            ("check_bittensor_code", {}, "`code` is missing"),
            ("check_bittensor_code", {"code": 5}, "`code` must be a string"),
            ("check_bittensor_code", {"code": "x", "path": "y"}, "`path` is not an argument"),
            ("lookup_bittensor_name", {"names": "bt.Axon"}, "`names` must be a list"),
            ("lookup_bittensor_name", {"names": []}, "`names` must have at least 1"),
            ("lookup_bittensor_name", {"names": ["a"] * 99}, "`names` must have at most"),
            ("lookup_bittensor_name", {"names": [None]}, "`names[0]` must be a string"),
            ("plan_migration", {"path": ".", "mode": "all"}, "`mode` must be one of"),
            ("plan_migration", {"path": ".", "keep_pins": 1}, "`keep_pins` must be true or false"),
            ("list_migration_tasks", {"path": ".", "offset": -1}, "`offset` must be at least 0"),
            ("list_migration_tasks", {"path": ".", "offset": True}, "`offset` must be a whole number"),
            ("audit_launch_readiness", {"path": ".", "threshold": 101}, "`threshold` must be at most 100"),
        ):
            with self.subTest(said=said):
                self.assertIn(said, talk.refused(name, **arguments))

    def test_a_tool_that_fails_does_not_end_the_server(self) -> None:
        talk = Talk()
        broken = tools.Tool("broken", "", "", {"type": "object"}, lambda: 1 // 0)
        with (
            mock.patch.dict(tools.TOOLS, {"broken": broken}),
            contextlib.redirect_stderr(io.StringIO()) as log,
        ):
            said = talk.refused("broken")
        self.assertIn("ZeroDivisionError", said)
        self.assertIn("Traceback", log.getvalue())  # for whoever reads the log of the server
        self.assertTrue(talk.call("check_bittensor_code", code=OLD))

    def test_text_that_is_not_unicode_arrives(self) -> None:
        said = tools.Tool("odd", "", "", {"type": "object"}, lambda: "file \udcff\u2028 é")
        with mock.patch.dict(tools.TOOLS, {"odd": said}):
            self.assertEqual(Talk().call("odd"), "file ?\u2028 é")


CHECK = {"name": "check_bittensor_code", "arguments": {"code": OLD}}


class DescriptionTests(unittest.TestCase):
    """What a client shows, and what the model chooses by."""

    def setUp(self) -> None:
        self.tools = {tool["name"]: tool for tool in Talk().ask("tools/list")["result"]["tools"]}

    def test_each_tool_says_what_it_takes(self) -> None:
        self.assertEqual(list(self.tools), list(tools.TOOLS))
        for name, tool in self.tools.items():
            with self.subTest(tool=name):
                self.assertRegex(name, r"\A[a-z_]{1,64}\Z")
                self.assertTrue(tool["title"] and tool["description"])
                schema = tool["inputSchema"]
                self.assertEqual((schema["type"], schema["additionalProperties"]), ("object", False))
                self.assertLessEqual(set(schema["required"]), set(schema["properties"]))
                self.assertTrue(all(field["description"] for field in schema["properties"].values()))
        self.assertLess(len(json.dumps(list(self.tools.values()))), 13_500)  # every conversation pays for it

    def test_one_tool_writes(self) -> None:
        reading = {name for name, tool in self.tools.items() if tool["annotations"]["readOnlyHint"]}
        self.assertEqual(set(self.tools) - reading, {"apply_migration"})
        near = {name for name, tool in self.tools.items() if not tool["annotations"]["openWorldHint"]}
        self.assertEqual(near, {"lookup_bittensor_name", "check_bittensor_code", "apply_migration"})
        for name in (
            set(self.tools)
            - near
            - {
                "check_before_joining",
                "check_miner_rewards",
                "check_validators",
                "explain_miner_pay",
                "show_newcomers",
                "show_subnet_rules",
                "show_subnet_timeline",
            }
        ):  # the others take the address of a repository
            self.assertIn(
                "https://github.com/", self.tools[name]["inputSchema"]["properties"]["path"]["description"]
            )

    def test_its_numbers_are_right(self) -> None:
        self.assertEqual(set(re.findall(r"\b1[01]\.\d+\.\d+\b", json.dumps(self.tools))), {V10, V11})
        checks = run_audit(DEMO, 70.0).checks
        self.assertIn(f"{len(checks)} checks", self.tools["audit_launch_readiness"]["description"])

    def test_the_introduction_names_tools_that_exist(self) -> None:
        said = Talk().ask("server/discover")["result"]["instructions"]
        named = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", said))
        self.assertEqual(named, set(self.tools))


class ToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.talk = Talk()

    def write(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def commit(self) -> None:
        for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
            subprocess.run([*GIT, "-C", str(self.root), *step], check=True, capture_output=True)

    def test_what_a_name_is(self) -> None:
        said = self.talk.call(
            "lookup_bittensor_name", names=["subtensor.get_current_block()", "bt.SetWeights", "bt.Nope"]
        )
        self.assertIn("bittensor.Subtensor.get_current_block\n- bittensor 10.5.0: method", said)
        self.assertIn("class bittensor.SetWeights(netuid, uids=", said)
        self.assertIn("bt.Nope\n- Neither bittensor 10.5.0 nor 11.3.16 has this name.", said)

    def test_code_that_was_just_written(self) -> None:
        for code, expected in (
            (
                "import bittensor as bt\nbt.SetWeights(netuid=1, uid=[0], weights=[1.0])\nbt.Subtensor().subnet_price(1)\n",
                [
                    "Line 2: B-SIGNATURE",
                    "uid",
                    "class bittensor.SetWeights(netuid, uids=",
                    "Line 3: ",
                    "subnet_price",
                ],
            ),
            (OLD, ["Line 4: A-BLOCK `print(subtensor.get_current_block())`", "Instead: subtensor.block"]),
            (
                "import bittensor as bt\nprint(bt.Subtensor().block)\n",
                ["Nothing in this code breaks", "11.3.16"],
            ),
            ("print(subtensor.block)\n", ["does not import bittensor", "import lines"]),
            (
                "import bittensor as bt\nbt.SetWeights(netuid=1, uids=[0], weights=[1])\n",
                ["Note, line 2: No version_key"],
            ),
        ):
            with self.subTest(code=code):
                said = self.talk.call("check_bittensor_code", code=code)
                for text in expected:
                    self.assertIn(text, said)
        self.assertIn("line 2", self.talk.refused("check_bittensor_code", code="import bittensor\nx = (\n"))

    def test_a_scan_and_a_part_of_it(self) -> None:
        self.write({"a/one.py": OLD, "a/two.py": OLD, "b.py": OLD + "bt.logging.info('x')\n"})
        said = self.talk.call("scan_migration", path=str(self.root))
        self.assertIn("4 findings in 3 files", said)
        self.assertIn("`plan_migration` with mode `adapter`", said)
        for part in ("a", "a/", "./a", "a\\", str(self.root / "a")):
            said = self.talk.call("scan_migration", path=str(self.root), file=part)
            self.assertIn("2 of 4 findings are in `a`", said)
            self.assertIn("`a/two.py:4`", said)
            self.assertNotIn("b.py", said)
        said = self.talk.call("scan_migration", path=str(self.root), file="b.py", rule="A-LOG-CALL")
        self.assertIn("1 of 4 findings is A-LOG-CALL in `b.py`", said)
        self.assertNotIn("A-BLOCK", said)
        said = self.talk.call("scan_migration", path=str(self.root), rule="A-BLOCK")
        self.assertIn("3 of 4 findings are A-BLOCK.", said)
        self.assertIn("A-BLOCK", self.talk.refused("scan_migration", path=str(self.root), rule="A-NONE"))
        self.assertIn("no a/on in", self.talk.refused("scan_migration", path=str(self.root), file="a/on"))
        self.write({"c.py": "import bittensor as bt\nx = (\n"})
        said = self.talk.call("scan_migration", path=str(self.root), file="c.py")
        self.assertIn("0 of 4 findings are in `c.py`", said)
        self.assertIn("Not checked: `c.py:2` cannot parse", said)

    def test_a_plan_writes_nothing(self) -> None:
        self.write({"b.py": OLD, "c.py": "x = 1\n", "requirements.txt": "bittensor==10.5.0\n"})
        for mode, expected in (
            (None, [f"import {CORE.removesuffix('.py')}", "planned, nothing written", "| 2 | 0 | 2 | 1 |"]),
            ("adapter", [f"`{CORE}`: new"]),
            ("scaffold", ["subtensor.block"]),
            ("automatic", ["subtensor.block"]),
        ):
            with self.subTest(mode=mode):
                said = self.talk.call(
                    "plan_migration", path=str(self.root), **({"mode": mode} if mode else {})
                )
                for text in expected:
                    self.assertIn(text, said)
                self.assertNotIn("```diff", said)
        said = self.talk.call("plan_migration", path=str(self.root), file="b.py")
        self.assertIn("--- a/b.py\n+++ b/b.py\n", said)
        self.assertNotIn("requirements.txt", said)
        self.assertIn(
            "nothing changes in `c.py`", self.talk.call("plan_migration", path=str(self.root), file="c.py")
        )
        self.assertIn("no d.py in", self.talk.refused("plan_migration", path=str(self.root), file="d.py"))
        said = self.talk.call("plan_migration", path=str(self.root), keep_pins=True)
        self.assertIn("`keep_pins` leaves the versions as they are (1)", said)
        said = self.talk.call("plan_migration", path=str(self.root), keep_pins=True, file="requirements.txt")
        self.assertIn("nothing changes in `requirements.txt`", said)
        self.assertEqual((self.root / "b.py").read_text(encoding="utf-8"), OLD)
        self.assertEqual(
            sorted(path.name for path in self.root.iterdir()), ["b.py", "c.py", "requirements.txt"]
        )

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_the_change_is_made_only_where_git_can_undo_it(self) -> None:
        self.write({"b.py": OLD, "requirements.txt": "bittensor==10.5.0\n"})
        said = self.talk.refused("apply_migration", path=str(self.root))
        self.assertIn("not a git work tree", said)
        self.assertNotIn("--force", said)
        self.commit()
        self.write({"new.py": "x = 1\n"})
        said = self.talk.refused("apply_migration", path=str(self.root))
        self.assertIn("uncommitted", said)
        self.assertNotIn("--force", said)
        self.assertEqual((self.root / "b.py").read_text(encoding="utf-8"), OLD)
        (self.root / "new.py").unlink()
        said = self.talk.call("apply_migration", path=str(self.root))
        self.assertIn("written", said)
        self.assertIn("`git diff`", said)
        self.assertIn(CORE.removesuffix(".py"), (self.root / "b.py").read_text(encoding="utf-8"))
        self.assertTrue((self.root / CORE).is_file())
        self.assertIn("**Result: PASSED**", self.talk.call("verify_migration", path=str(self.root)))
        self.commit()
        self.assertIn("nothing to change", self.talk.call("apply_migration", path=str(self.root)))
        self.assertIn("https", self.talk.refused("apply_migration", path="https://github.com/owner/repo"))

    def test_what_the_migration_did_is_compared_with_the_code_before(self) -> None:
        self.write({"before/b.py": "x = 1\n", "after/b.py": OLD})
        said = self.talk.call(
            "verify_migration", path=str(self.root / "after"), baseline=str(self.root / "before")
        )
        self.assertIn("Introduced by the migration (1)", said)
        said = self.talk.refused(
            "verify_migration", path=str(self.root / "after"), baseline=str(self.root / "none")
        )
        self.assertIn("baseline is not a local directory", said)

    def test_tasks_come_in_parts(self) -> None:
        self.write({f"n{number:03}.py": OLD for number in range(150)})
        first = self.talk.call("list_migration_tasks", path=str(self.root))
        self.assertLessEqual(len(first), tools.LONGEST)
        shown, total, following = map(
            int, re.search(r"Tasks 1 to (\d+) of (\d+)\. .*`offset` (\d+)", first).groups()
        )
        self.assertEqual((shown, first.count("- [ ] **T")), (following, following))
        self.assertGreater(total, following)
        found, offset = shown, following
        while offset:
            said = self.talk.call("list_migration_tasks", path=str(self.root), offset=offset)
            self.assertIn(f"- [ ] **T{offset + 1}**", said)
            found += said.count("- [ ] **T")
            following = re.search(r"`offset` (\d+)", said)
            offset = int(following[1]) if following else 0
        self.assertEqual(found, total)
        self.assertIn("150", self.talk.refused("list_migration_tasks", path=str(self.root), offset=99999))

    def test_one_task_and_the_tasks_of_a_place(self) -> None:
        self.write({"a/one.py": OLD, "b.py": OLD + "bt.logging.info('x')\n"})
        said = self.talk.call("list_migration_tasks", path=str(self.root), task="T2")
        self.assertEqual(re.findall(r"\*\*(T\d+)\*\*", said), ["T2"])
        self.assertIn("Rules for every task", said)
        said = self.talk.call("list_migration_tasks", path=str(self.root), file="a")
        self.assertIn("a/one.py", said)
        self.assertNotIn("### `b.py`", said)
        said = self.talk.call("list_migration_tasks", path=str(self.root), phase="logging")
        self.assertNotIn("a/one.py", said)
        self.assertIn("T1", self.talk.refused("list_migration_tasks", path=str(self.root), task="T99"))

    def test_nothing_is_left(self) -> None:
        self.write({"b.py": "import bittensor as bt\nprint(bt.Subtensor().block)\n"})
        self.assertIn("No migration tasks", self.talk.call("list_migration_tasks", path=str(self.root)))
        self.assertIn("No Bittensor 10-only usage", self.talk.call("scan_migration", path=str(self.root)))

    def test_the_audit(self) -> None:
        folder = str(ROOT / "examples" / "fixtures" / "complete")
        said = self.talk.call("audit_launch_readiness", path=folder, threshold=80)
        self.assertIn("passed at threshold 80.00", said)
        said = self.talk.call("audit_launch_readiness", path=folder, miner_entrypoint="none")
        self.assertIn("WARN", said)
        self.assertIn(
            "not a Python file",
            self.talk.refused("audit_launch_readiness", path=folder, miner_entrypoint="x.py"),
        )

    def test_a_repository_on_github(self) -> None:
        self.write({"b.py": OLD})
        address = "https://github.com/owner/repo"
        for name in (
            "scan_migration",
            "plan_migration",
            "verify_migration",
            "list_migration_tasks",
            "audit_launch_readiness",
        ):
            with self.subTest(tool=name), mock.patch("auditor.tools.cloned_repo") as clone:
                clone.return_value.__enter__.return_value = self.root
                clone.return_value.__exit__.return_value = None
                said = self.talk.call(name, path=address)
                clone.assert_called_once_with(address)
                self.assertIn(address, said)
                self.assertNotIn(str(self.root), said)
        with mock.patch("auditor.tools.cloned_repo", side_effect=AuditError("Git clone failed")):
            self.assertIn("Git clone failed", self.talk.refused("scan_migration", path=address))

    def test_the_launch_board(self) -> None:
        folder = str(ROOT / "examples" / "fixtures" / "complete")
        chain = Chain(7, repository="https://github.com/owner/repo", version_key=5)
        with mock.patch("auditor.tools.node", return_value=chain) as node:
            said = self.talk.call("check_launch", netuid=7, path=folder, network="test")
            node.assert_called_once_with("test")
            self.assertIn("# Subnet 7 (Reverse): LOOK FIRST", said)
            self.assertIn("5 or higher", said)
            with mock.patch("auditor.tools.cloned_repo") as clone:
                clone.return_value.__enter__.return_value = Path(folder)
                clone.return_value.__exit__.return_value = None
                self.assertIn("https://github.com/owner/repo", self.talk.call("check_launch", netuid=7))
                clone.assert_called_once_with("https://github.com/owner/repo")
            self.assertIn("no subnet 8", self.talk.refused("check_launch", netuid=8))
        self.assertIn(
            "netuid must be a number from 0 to 65535", self.talk.refused("check_launch", netuid=65536)
        )
        self.assertIn("network must be one of", self.talk.refused("check_launch", netuid=1, network="x"))

    def test_the_rules_of_a_subnet(self) -> None:
        chain = Past((HEAD - 100, 7, "MinBurn", (3 * 10**9).to_bytes(8, "little")))
        with mock.patch("auditor.tools.node", return_value=chain) as node:
            said = self.talk.call("show_subnet_rules", netuid=7, days=2)
            node.assert_called_once_with(watch.HISTORY)
            self.assertIn("**Lowest price of a place**: 0.0005 TAO → **3 TAO**", said)
            self.assertIn("| Blocks between two payouts | 360 blocks (72 minutes) | the same (3 of 3)", said)
            self.assertNotIn(
                "Changed in", self.talk.call("show_subnet_rules", netuid=7, days=0, network="test")
            )
            node.assert_called_with("test")
            self.assertIn("there is no subnet 12", self.talk.refused("show_subnet_rules", netuid=12))

    def test_what_became_of_new_miners(self) -> None:
        with mock.patch("auditor.tools.node", return_value=Node({7: STEPS})) as node:
            said = self.talk.call("show_newcomers", netuid=7)
            node.assert_called_once_with(watch.HISTORY)
            self.assertIn("In the last 30 days miners took 3 places, for 2 accounts.", said)
            self.assertIn(
                "In the last 2 days", self.talk.call("show_newcomers", netuid=7, days=2, network="test")
            )
            node.assert_called_with("test")
            self.assertIn("there is no subnet 12", self.talk.refused("show_newcomers", netuid=12))
            self.assertIn("`days` must be at least 1", self.talk.refused("show_newcomers", netuid=7, days=0))

    def test_before_a_miner_takes_a_place(self) -> None:
        with mock.patch("auditor.tools.node", return_value=Node({7: STEPS})) as node:
            said = self.talk.call("check_before_joining", netuid=7)
            node.assert_called_once_with(watch.HISTORY)
            self.assertIn("# Before you join subnet 7", said)
            self.assertIn("Give it in TAO a day as `cost`.", said)
            self.assertNotIn("--", said)  # it names no command
            said = self.talk.call("check_before_joining", netuid=7, cost=0.5, network="test")
            node.assert_called_with("test")
            self.assertIn("No place gets more than 0.5 TAO a day now, the cost of the machine.", said)
            self.assertIn(
                "`cost` must be at least 0", self.talk.refused("check_before_joining", netuid=7, cost=-1)
            )
            for wrong in (float("nan"), float("inf")):
                self.assertIn(
                    "`cost` must be a number", self.talk.refused("check_before_joining", netuid=7, cost=wrong)
                )
            self.assertIn("at most 21000000", self.talk.refused("check_before_joining", netuid=7, cost=1e9))
            self.assertIn("there is no subnet 12", self.talk.refused("check_before_joining", netuid=12))

    def test_why_the_pay_of_a_miner_changed(self) -> None:
        def votes(part: int) -> Votes:
            return Votes(
                [1, 2, 3, 4], {0: 1.0}, {0: {2: part, 3: 100 - part}}, {2: part / 100, 3: 1 - part / 100}
            )

        steps = Steps({LAST - 7_400: (votes(60), 10**11), LAST - 210: (votes(30), 10**11)})
        with mock.patch("auditor.tools.node", return_value=steps) as node:
            said = self.talk.call("explain_miner_pay", netuid=7, miner="2")
            node.assert_called_once_with(watch.HISTORY)
            self.assertIn("**Miner 2 of subnet 7 gets ", said)
            self.assertIn("| The subnet's owner | 100 % | 60 % → 30 % | 60 % |", said)
            self.assertIn("there is no place 9", self.talk.refused("explain_miner_pay", netuid=7, miner="9"))

    def test_who_decides_the_pay(self) -> None:
        votes = Votes([1, 2, 3], {0: 0.2, 1: 0.8}, {0: {2: 1}, 1: {2: 1}}, {2: 1.0})
        with mock.patch("auditor.tools.node", return_value=votes) as node:
            said = self.talk.call("check_validators", netuid=7, days=2)
            node.assert_called_once_with(watch.HISTORY)
            self.assertIn("which is not the subnet's owner, with 80 % of the scoring power", said)
            self.assertIn("## The 2 days before", said)
            self.assertNotIn(
                "days before", self.talk.call("check_validators", netuid=7, days=0, network="test")
            )
            node.assert_called_with("test")
            self.assertIn("there is no subnet 8", self.talk.refused("check_validators", netuid=8))
        chain = Chain(7, votes={"accounts": [1, 2, 3], "powers": {0: 0.2, 1: 0.8}, "scores": {1: {2: 1}}})
        folder = str(ROOT / "examples" / "fixtures" / "complete")
        with mock.patch("auditor.tools.node", return_value=chain):
            said = self.talk.call("check_launch", netuid=7, path=folder)
        self.assertIn("`check_validators` shows who scores", said)
        self.assertIn("`show_subnet_rules` shows all its settings", said)
        self.assertNotIn("`validators 7`", said)

    def test_an_update_and_what_the_miners_get(self) -> None:
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "first", "--allow-empty"]):
            subprocess.run([*GIT, "-C", str(self.root), *args], check=True)
        self.write({"reward.py": "BURN_SHARE = 0.9\n"})
        for args in (["add", "-A"], ["commit", "-q", "-m", "Faster"]):
            subprocess.run([*GIT, "-C", str(self.root), *args], check=True)
        said = self.talk.call("explain_update", path=str(self.root), old="HEAD~1")
        self.assertIn("# Update leaflet: LOOK FIRST", said)
        self.assertIn("new: `BURN_SHARE` = `0.9`", said)
        with mock.patch("auditor.tools.node", side_effect=ChainError("offline")):
            partial = self.talk.refused("explain_update", path=str(self.root), old="HEAD~1", netuid=7)
        self.assertIn("Chain verification unavailable for subnet 7", partial)
        self.assertIn(said.strip(), partial)
        self.assertIn("`old` or `days`", self.talk.refused("explain_update", path=".", old="a", days=3))
        self.assertIn("does not go back 7 days", self.talk.refused("explain_update", path=str(self.root)))
        chain = Held({3: (5, "Three", lambda block: 0.25)})
        with (
            mock.patch("auditor.tools.node", return_value=chain) as node,
            mock.patch(FETCHED, side_effect=OSError),
            mock.patch.dict("os.environ", {"XDG_CACHE_HOME": str(self.root)}),
        ):
            said = self.talk.call("check_miner_rewards", netuids=[3])
            node.assert_called_once_with(watch.HISTORY)
            self.assertRegex(said, r"3 \| Three \| 25 %")
            with mock.patch("auditor.update.timeline.history", side_effect=AuditError("not there")):
                said = self.talk.call("show_subnet_timeline", netuid=3, days=20)
            self.assertIn("# Subnet 3, Three: 20 days", said)
            self.assertIn("could not be read", said)

            burn = timeline.Commit("c" * 40, 50, "Burn", (), True)
            step = timeline.Step(
                *(9, 100, 100, 0.0, 0.9, 0.0, 0.9, 0, True, (0.41, 0.04), None, 1, 0, (burn,), None),
                *("a" * 40, "c" * 40),
            )
            told = timeline.read(chain, 3, 14, str(self.root))
            told = replace(told, steps=(step,), repository="https://github.com/a/b")
            with mock.patch("auditor.update.timeline.read", return_value=told):
                said = self.talk.call("show_subnet_timeline", netuid=3)
            self.assertIn(
                f"`explain_update` with `path` `https://github.com/a/b`, `old` `{'a' * 40}` and `new` `{'c' * 40}`",
                said,
            )
            self.assertNotIn("update https", said)
            self.assertIn("must be at least 14", self.talk.refused("show_subnet_timeline", netuid=3, days=2))

    def test_a_path_that_is_not_there(self) -> None:
        for name in (
            "scan_migration",
            "plan_migration",
            "apply_migration",
            "verify_migration",
            "audit_launch_readiness",
        ):
            self.assertIn("does not exist", self.talk.refused(name, path=str(self.root / "no")), name)

    def test_a_path_in_the_home_folder(self) -> None:
        self.write({"subnet/b.py": OLD})
        with mock.patch.dict(os.environ, {"HOME": str(self.root), "USERPROFILE": str(self.root)}):
            self.assertIn(
                "1 of 1 findings", self.talk.call("scan_migration", path="~/subnet", file="~/subnet/b.py")
            )

    def test_an_argument_that_is_null_was_left_out(self) -> None:
        self.write({"b.py": OLD})
        said = self.talk.call("scan_migration", path=str(self.root), file=None, rule=None)
        self.assertIn("1 findings in 1 files", said)
        self.assertIn("`path` is missing", self.talk.refused("scan_migration", path=None))

    def test_answers_name_tools_and_not_commands(self) -> None:
        """Who asks here has the tools at hand; the commands may not even be on its path."""
        new, kept = self.root / "new", self.root / "kept"
        for folder, how in ((new, {"scaffold": True}), (kept, {"adapter": True})):
            shutil.copytree(DEMO, folder)
            apply_repo(folder, write=True, force=True, **how)
        (new / "reverse_subnet" / "protocol_v11_client.py").unlink()
        server = new / "reverse_subnet" / "protocol_v11_server.py"
        server.write_text(
            server.read_text(encoding="utf-8").replace("verify(", "verify_not("), encoding="utf-8"
        )
        (kept / "reverse_subnet" / CORE).unlink()
        said = [
            self.talk.call(name, path=str(folder), **more)
            for folder in (DEMO, new, kept)
            for name in ("scan_migration", "plan_migration", "verify_migration", "list_migration_tasks")
            for more in ({}, {"mode": "scaffold"} if name == "plan_migration" else {"baseline": str(DEMO)})
            if name != "scan_migration" or not more
        ]
        fixtures = ROOT / "examples" / "fixtures"
        said += [self.talk.call("audit_launch_readiness", path=str(folder)) for folder in fixtures.iterdir()]
        with mock.patch("auditor.tools.node", return_value=Chain(7, version_key=5)):
            said += [
                self.talk.call("check_launch", netuid=7, path=str(one)) for one in (DEMO, *fixtures.iterdir())
            ]
        command = r"--(?:json|diff|write|force|adapter|scaffold|baseline|keep-pins|out|archived|[a-z-]*entrypoint)\b"
        command += r"|-m auditor|subnet-auditor|\bmigrate (?:scan|apply|verify|tasks)\b|\bexits? \d"
        self.assertEqual(
            [line for text in said for line in text.splitlines() if re.search(command, line)], []
        )

    def test_long_answers_are_cut_and_say_so(self) -> None:
        line = "subtensor.get_current_block()"
        self.write({f"n{number:03}.py": OLD + f"{line}\n" * 40 for number in range(60)})
        for name in ("scan_migration", "plan_migration", "verify_migration"):
            with self.subTest(tool=name):
                said = self.talk.call(
                    name, path=str(self.root), **({"mode": "automatic"} if "plan" in name else {})
                )
                self.assertLessEqual(len(said), tools.LONGEST)
                self.assertNotIn("--json", said)
        self.assertRegex(
            self.talk.call("scan_migration", path=str(self.root)), r"and \d+ more \(ask for one `file` or"
        )
        said = self.talk.call("plan_migration", path=str(self.root), file=CORE, mode="adapter")
        self.assertLessEqual(len(said), tools.LONGEST)
        self.assertIn("cut here", said)

    def test_keys_in_code_are_not_shown(self) -> None:
        key = "0x" + "ab" * 32
        self.write({"b.py": OLD + f'bt.logging.info("{key}")\n'})
        for name, more in (
            ("scan_migration", {}),
            ("plan_migration", {"mode": "automatic", "file": "b.py"}),
            ("list_migration_tasks", {}),
        ):
            self.assertNotIn("ab" * 32, self.talk.call(name, path=str(self.root), **more), name)
        self.assertNotIn(
            "ab" * 32, self.talk.call("check_bittensor_code", code=OLD + f'bt.logging.info("{key}")\n')
        )


class ProcessTests(unittest.TestCase):
    """The program itself, as a client starts it: messages in, messages out, and nothing else."""

    def start(self, *arguments: str, sent: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        with tempfile.TemporaryDirectory() as elsewhere:
            env = {**os.environ, "PYTHONPATH": str(ROOT)}
            return subprocess.run(
                [sys.executable, "-m", "auditor.mcp", *arguments],
                input=sent,
                capture_output=True,
                env=env,
                cwd=elsewhere,
                timeout=120,
            )

    def test_a_conversation(self) -> None:
        sent = [
            message("initialize", Talk.greeting(LEGACY[0]), id=1),
            message("notifications/initialized"),
            message("tools/list", id=2),
            message("tools/call", {"name": "scan_migration", "arguments": {"path": str(DEMO)}}, id=3),
            message("tools/call", {"name": "scan_migration", "arguments": {"path": "nowhere"}}, id=4),
        ]
        done = self.start(sent=b"".join(json.dumps(one).encode() + b"\r\n" for one in sent) + b"\n")
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        answers = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([answer["id"] for answer in answers], [1, 2, 3, 4])
        self.assertIn("findings in", answers[2]["result"]["content"][0]["text"])
        self.assertIs(answers[3]["result"]["isError"], True)
        self.assertEqual(done.stdout.count(b"\r"), 0)

    def test_it_ends_when_the_client_is_gone(self) -> None:
        done = self.start()
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""))
        gone = mock.Mock(write=mock.Mock(side_effect=BrokenPipeError))
        mcp.serve(io.BytesIO(json.dumps(message("ping", id=1)).encode()), gone)

    def test_what_it_is(self) -> None:
        self.assertIn(__version__.encode(), self.start("--version").stdout)
        self.assertIn(b"claude mcp add", self.start("--help").stdout)
        self.assertEqual(self.start("what").returncode, 2)


if __name__ == "__main__":
    unittest.main()
