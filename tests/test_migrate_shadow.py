"""`migrate shadow`: nothing gets to the chain, what was asked for is written down, and it is compared."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from auditor import chain
from auditor.migrate import command, shadow
from auditor.model import AuditError

ALICE = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"
KEY = bytes.fromhex("d43593c715fdd31c61141abd04a99fd6822c8558854ccde39a5684e7a56da27d")
# Libraries with the names and the methods of the real ones; what gets to the wire is a line in $WIRE.
LIBRARIES = {
    "websockets/__init__.py": "",
    "websockets/asyncio/__init__.py": "",
    "websockets/asyncio/connection.py": """
        import os
        class Connection:
            async def send(self, message, text=None):
                with open(os.environ["WIRE"], "a") as wire:
                    wire.write((message if isinstance(message, str) else bytes(message).decode()) + "\\n")
    """,
    "websockets/sync/__init__.py": "",
    "websockets/sync/connection.py": """
        import os
        class Connection:
            def send(self, message, text=None):
                with open(os.environ["WIRE"], "a") as wire:
                    wire.write((message if isinstance(message, str) else bytes(message).decode()) + "\\n")
    """,
    "bittensor-10.5.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: bittensor\nVersion: 10.5.0\n",
    "own/__init__.py": "",
    "own/bittensor_v10.py": """
        import json
        from websockets.sync.connection import Connection
        class Subtensor:
            chain_endpoint = "ws://node:9944"
            def set_weights(self, wallet, netuid, uids, weights, mechid=0, version_key=10005000, **more):
                Connection().send(json.dumps({"id": 1, "method": "author_submitExtrinsic", "params": ["0xAA"]}))
                return "refused"
    """,
}
PROGRAM = """
    import sys
    from types import SimpleNamespace as New
    from own.bittensor_v10 import Subtensor
    wallet = New(hotkey=New(ss58_address="%s"))
    print(Subtensor().set_weights(wallet, 7, uids=(0, 1, 2), weights=[0.5, 0.5, 0.0]))
    print(Subtensor().set_weights(wallet, 7, [0, 1], [3, 1], version_key=5))
""" % ALICE


class ShadowCase(unittest.TestCase):
    def setUp(self) -> None:
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.folder = Path(made.name).resolve()
        for name, text in LIBRARIES.items():
            file = self.folder / "lib" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(textwrap.dedent(text), encoding="utf-8")
        self.wire = self.folder / "wire"
        self.wire.touch()
        kept = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(kept)))
        os.environ |= {"PYTHONPATH": str(self.folder / "lib"), "WIRE": str(self.wire)}

    def script(self, text: str) -> str:
        file = self.folder / "validator.py"
        file.write_text(textwrap.dedent(text), encoding="utf-8")
        return str(file)

    def on_the_wire(self) -> list[str]:
        return [json.loads(line)["method"] for line in self.wire.read_text().splitlines()]


@unittest.skipIf(os.name == "nt", "shadow needs Linux or macOS")
class GuardTests(ShadowCase):
    def guarded(self, text: str) -> tuple[subprocess.CompletedProcess, list[dict]]:
        record, home = self.folder / "record", self.folder / "guard"
        home.mkdir()
        command = [sys.executable, self.script(text)]
        done = subprocess.run(
            command, env=shadow.guarded(record, home), capture_output=True, text=True, timeout=60
        )
        lines = record.read_text().splitlines() if record.exists() else []
        return done, [json.loads(line) for line in lines]

    def test_a_request_that_writes_does_not_leave(self) -> None:
        done, record = self.guarded("""
            import asyncio, json
            from websockets.sync.connection import Connection as Sync
            from websockets.asyncio.connection import Connection as Async
            def ask(method): return json.dumps({"jsonrpc": "2.0", "id": 4, "method": method, "params": ["0xAA"]})
            for method in ("chain_getHeader", "author_submitExtrinsic", "author_pendingExtrinsics"):
                Sync().send(ask(method))
            for method in ("author_submitAndWatchExtrinsic", "transactionWatch_v1_submitAndWatch", "state_call"):
                asyncio.run(Async().send(ask(method).encode()))
            Sync().send(ask("eth_sendRawTransaction").replace("eth", "\\\\u0065th"))
            Sync().send(iter([ask("author_submitExtrinsic")[:40], ask("author_submitExtrinsic")[40:]]))
        """)
        self.assertEqual(done.returncode, 0, done.stderr)
        none = "slra_shadow_sends_nothing"
        self.assertEqual(
            self.on_the_wire(),
            ["chain_getHeader", none, "author_pendingExtrinsics", none, none, "state_call", none, none],
        )
        self.assertNotIn("0xAA", [json.loads(x)["params"] for x in self.wire.read_text().splitlines()][1])
        self.assertEqual(sum("refused" in one for one in record), 5)

    def test_several_requests_in_one_message_lose_only_the_one_that_writes(self) -> None:
        self.guarded("""
            import json
            from websockets.sync.connection import Connection
            Connection().send(json.dumps([{"id": 1, "method": "state_getStorage", "params": ["0x01"]},
                                          {"id": 2, "method": "author_submitExtrinsic", "params": ["0xAA"]}]))
        """)
        sent = json.loads(self.wire.read_text())
        self.assertEqual([one["id"] for one in sent], [1, 2])
        self.assertEqual(sent[0]["params"], ["0x01"])
        self.assertEqual((sent[1]["method"], sent[1]["params"]), ("slra_shadow_sends_nothing", []))

    def test_other_messages_pass_untouched(self) -> None:
        text = '{"kind":  "score", "method": "mean"}'
        self.guarded(f"from websockets.sync.connection import Connection\nConnection().send({text!r})")
        self.assertEqual(self.wire.read_text(), text + "\n")

    def test_http_is_guarded_too(self) -> None:
        done, record = self.guarded("""
            import http.server, json, threading, urllib.request
            got = []
            class Node(http.server.BaseHTTPRequestHandler):
                def do_POST(self):
                    got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["method"])
                    self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
                def log_message(self, *a): pass
            node = http.server.HTTPServer(("127.0.0.1", 0), Node)
            threading.Thread(target=node.serve_forever, daemon=True).start()
            for method in ("chain_getHeader", "author_submitExtrinsic"):
                body = json.dumps({"id": 1, "method": method, "params": ["0x" + "AA" * 50]}).encode()
                urllib.request.urlopen(f"http://127.0.0.1:{node.server_port}", body, timeout=10).read()
            print(got)
        """)
        self.assertIn("['chain_getHeader', 'slra_shadow_sends_nothing']", done.stdout, done.stderr)

    def test_children_are_guarded_even_with_an_environment_of_their_own(self) -> None:
        child = (
            "from websockets.sync.connection import Connection as C; "
            'C().send(\'{\\"id\\": 1, \\"method\\": \\"author_submitExtrinsic\\", \\"params\\": []}\')'
        )
        done, _ = self.guarded(f"""
            import os, subprocess, sys
            child = "{child}"
            lib = os.environ["PYTHONPATH"].split(os.pathsep)[-1]
            subprocess.run([sys.executable, "-c", child], check=True)
            subprocess.run([sys.executable, "-c", child], check=True,
                           env={{"WIRE": os.environ["WIRE"], "PYTHONPATH": lib}})
        """)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.on_the_wire(), ["slra_shadow_sends_nothing"] * 2)

    def test_without_the_guard_the_program_does_not_start(self) -> None:
        (self.folder / "lib/websockets/sync/connection.py").write_text("class Other: pass\n")
        done, _ = self.guarded("print('started')")
        self.assertEqual((done.returncode, done.stdout), (shadow.NOT_OURS, ""))
        self.assertIn("nothing is started", done.stderr)
        with self.assertRaisesRegex(AuditError, "the guard is not in place"):
            shadow.shadow_run(sys.executable, [self.script("print('started')")])


class Node:
    """Subnet 7: Alice is neuron 3, and her weights change once."""

    def __init__(self, *weights: dict[int, int], key: int = 0, uid: int | None = 3) -> None:
        self.weights, self.key, self.uid = list(weights), key, uid

    def __call__(self, address: str) -> chain.Ask:
        self.address = address
        return self.ask

    def ask(self, method: str, params: list) -> object:
        if method != "state_getStorage":
            raise chain.ChainError("not asked here")
        (place,) = params
        if place.startswith(chain.storage_key("Uids", 7)):
            assert place.endswith(KEY.hex())
            return None if self.uid is None else "0x" + self.uid.to_bytes(2, "little").hex()
        assert place == chain.storage_key("Weights", 7) + "0300", place
        now = self.weights.pop(0) if len(self.weights) > 1 else self.weights[0]
        pairs = b"".join(a.to_bytes(2, "little") + b.to_bytes(2, "little") for a, b in now.items())
        return "0x" + (bytes([len(now) << 2]) + pairs).hex()


@unittest.skipIf(os.name == "nt", "shadow needs Linux or macOS")
class RunTests(ShadowCase):
    def run_it(self, node: Node, text: str = PROGRAM, **more: object) -> shadow.Shadow:
        with contextlib.redirect_stdout(io.StringIO()):
            return shadow.shadow_run(sys.executable, [self.script(text)], ask_of=node, pause=0.05, **more)

    def test_its_last_weights_against_those_on_the_chain(self) -> None:
        result = self.run_it(Node({0: 65535, 1: 65535}))
        self.assertEqual((result.verdict, result.exit_code, result.refused), ("COMPARED", 0, 2))
        (one,) = result.compared
        self.assertEqual((one.times, one.uid, one.asked.version_key), (2, 3, 5))
        self.assertEqual(one.asked.weights, {0: 0.75, 1: 0.25})
        self.assertAlmostEqual(one.shared, 0.75)
        self.assertEqual(self.on_the_wire(), ["slra_shadow_sends_nothing"] * 2)
        text = result.to_markdown()
        self.assertIn("**75.0% of the weight is the same**", text)
        self.assertIn("| 0 | 50.00% | 75.00% |", text)
        self.assertEqual(json.loads(result.to_json())["weights"][0]["agreement"], one.shared)

    def test_how_far_the_working_validator_agrees_with_itself(self) -> None:
        slow = PROGRAM + "    import time; time.sleep(1)\n"
        (one,) = self.run_it(Node({0: 1, 1: 1}, {0: 3, 1: 1}), slow).compared
        self.assertEqual((one.shared, one.moved), (1.0, 0.75))

    def test_what_cannot_be_compared_is_not_called_the_same(self) -> None:
        for node, why in (
            (Node({}), "no weights on the chain"),
            (Node({}, uid=None), "not registered"),
        ):
            with self.subTest(why):
                result = self.run_it(node)
                self.assertEqual((result.verdict, result.exit_code), ("NOT COMPARED", 1))
                self.assertIn(why, result.to_markdown())

    def test_a_program_that_never_sets_weights(self) -> None:
        result = self.run_it(Node({}), "print('hello')")
        self.assertEqual((result.verdict, result.exit_code, result.ended), ("NO WEIGHTS", 1, 0))

    def test_a_program_that_breaks_off_is_no_success(self) -> None:
        result = self.run_it(Node({0: 1}), PROGRAM + "    sys.exit(4)\n")
        self.assertEqual((result.verdict, result.ended, result.exit_code), ("COMPARED", 4, 1))

    def test_it_is_stopped_after_the_time(self) -> None:
        started = time.monotonic()
        result = self.run_it(Node({0: 1}), PROGRAM + "    import time; time.sleep(60)\n", minutes=0.02)
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual((result.ended, result.exit_code), (None, 0))

    def test_a_version_key_below_the_subnets(self) -> None:
        asked = shadow.Asked(7, 0, ALICE, {0: 1.0}, None, "")
        for sent, wanted, lost in ((None, 1, True), (4, 5, True), (5, 5, False), (None, 0, False)):
            one = shadow.Compared(shadow.Asked(7, 0, ALICE, {0: 1.0}, sent, ""), 1, 3, {}, {0: 1.0}, wanted)
            self.assertEqual(one.lost, lost)
        bad = shadow.Shadow(
            "v.py", "11.3.16", "3.13", 60, None, 1, (shadow.Compared(asked, 1, 3, {}, {0: 1.0}, 1),)
        )
        self.assertEqual((bad.verdict, bad.exit_code), ("WOULD NOT COUNT", 1))

    def test_what_it_does_not_take(self) -> None:
        for program in ([], ["-I", "x.py"], ["-c", "x"]):
            with self.assertRaisesRegex(AuditError, "after --"):
                shadow.shadow_run(sys.executable, program)
        with self.assertRaisesRegex(AuditError, "there is no Python"):
            shadow.shadow_run("no-such-python", ["x.py"])

    def test_the_address_of_a_hotkey(self) -> None:
        self.assertEqual(shadow.public_key(ALICE), KEY)
        for wrong in (ALICE[:-1] + "X", "0", "", ALICE * 3):
            with self.assertRaises(AuditError):
                shadow.public_key(wrong)


@unittest.skipIf(os.name == "nt", "shadow needs Linux or macOS")
class CommandTests(ShadowCase):
    def test_from_the_command_line(self) -> None:
        said, errors = io.StringIO(), io.StringIO()
        script = self.script("import sys; print(sys.argv[1:], file=sys.stderr)")
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(errors):
            code = command.main(["shadow", "--python", sys.executable, "--", script, "--netuid", "7"])
        self.assertEqual(code, 1, errors.getvalue())
        self.assertIn("**Result: NO WEIGHTS.**", said.getvalue())
        self.assertIn("with your wallet", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
