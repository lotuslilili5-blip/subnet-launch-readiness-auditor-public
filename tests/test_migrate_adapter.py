"""Tests for the adapter file (auditor.migrate.adapter).

The adapter is proven against both real SDKs on a chain (examples/chain-proof).
These tests need neither: they read the file, and run it over a stub SDK.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auditor.migrate import adapter
from auditor.migrate.sdkindex import SdkIndex

V10, V11 = SdkIndex.load("10.5.0"), SdkIndex.load("11.3.16")
# The adapter has to work on Python 3.10 too, which this tool itself does not. CI names that one here.
PYTHON = os.environ.get("ADAPTER_PYTHON", sys.executable)
# Names that bittensor 10 itself took from packages the index does not cover.
ELSEWHERE = ("bittensor_wallet", "async_substrate_interface")
# Payments that published subnets make, and what they build their own calls with.
PAYMENTS = "transfer burned_register register register_limit root_register get_transfer_fee".split()
RAW = "compose_call validate_extrinsic_params sign_and_send_extrinsic get_extrinsic_fee".split()
LEFT_OUT = (
    "add_stake add_stake_multiple unstake unstake_all unstake_multiple move_stake swap_stake transfer_stake "
    "register_subnet set_children add_liquidity contribute_crowdloan create_crowdloan add_proxy proxy "
    "announce_coldkey_swap mev_submit_encrypted"
).split()

STUB_SDK = {
    "yaml.py": "",
    "bittensor_core.py": "get_encrypted_commit_v2 = get_encrypted_commitment = None\n",
    "bittensor.py": '''
import types
__version__ = "11.3.16"
class BittensorError(Exception): pass
class RpcConnectionError(BittensorError): pass
class Client: pass
class SyncClient: pass
Transfer = "bittensor 11's own Transfer"
class ChainError(BittensorError):
    name = "NotRegistered"
class Refusal(Exception):
    """Named as the transport's own error is."""
    payload = {"error": {"code": 1010, "message": "Invalid Transaction", "data": "Custom error: 10"}}
Refusal.__name__ = "SubstrateRequestException"
class Report:
    is_success, error_message, total_fee_amount, block_number, extrinsic_idx = True, None, 7, 77, 3
    def __init__(self, cause, error):
        if error is None: return
        self.is_success, self.error_message = False, error
        failed = {"module_id": "System", "event_id": "ExtrinsicFailed", "attributes": {"dispatch_error": cause}}
        self.triggered_events = [{"event": failed}]
class SignedExtrinsic:
    def __init__(self, call): self.call = call
class Composed:
    """A call that is ready for the chain: only this can be sent, and only a plain one can be composed."""
    def __init__(self, call): self.call = call
class RpcSubstrate:
    """Answers from a table and remembers what it was asked."""
    asked, hooks, refuse = [], True, False
    failing = None, None  # what the chain says of a call that fails in its block, and bittensor 11's words for it
    table = {"Tempo": 360, "NetworksAdded": True, "Burn": 10**9, "Uids": None, "Account": {"data": {"free": 5 * 10**9}}}
    def __init__(self, url, **options): self.url, self.options = url, options
    async def connect(self): pass
    async def close(self): pass
    async def block_number(self): return 100
    async def block_hash(self, block=None): return "0x" + format(block or 100, "064x")
    async def query(self, module, item, params, block_hash):
        self.asked.append((module, item, params, block_hash))
        return self.table[item]
    async def constant(self, module, name, block_hash): return 500
    async def compose(self, call):
        if call[2].get("value", 0) < 0: raise ValueError("negative value for unsigned type")
        return Composed(call)
    async def estimate_fee(self, call, keypair, **options):
        self.asked.append(("fee", call.call, keypair, options))
        if self.refuse == "fee": raise Refusal("no")
        return types.SimpleNamespace(rao=1234)
    async def submit(self, call, keypair, **options):
        call = call.call
        self.asked.append((call, keypair, options))
        refused = self.refuse not in (False, "fee")
        if refused and not self.hooks:
            return types.SimpleNamespace(success=False, message="refused by the chain", error=ChainError(), data={})
        if self.refuse == "before signing": return self._failed_submit(Refusal("no"), "address")
        return await self._submit_and_report(SignedExtrinsic(call), signer_address="address",
            **{name: value for name, value in options.items() if name.startswith("wait")})
    async def _submit_and_report(self, extrinsic, *, signer_address, wait_for_inclusion, wait_for_finalization):
        if self.refuse == "lost": raise RpcConnectionError("the connection is gone")
        if self.refuse not in (False, "fee"): return self._failed_submit(Refusal("no"), signer_address)
        if "register" in extrinsic.call[1]: self.table["Uids"] = 9
        return self._result_from_report(Report(*self.failing), wait_for_inclusion or wait_for_finalization)
    def _result_from_report(self, report, waited):
        return types.SimpleNamespace(
            success=report.is_success, message="", fee=types.SimpleNamespace(rao=7), data={}, error=None)
    def _failed_submit(self, error, signer): return types.SimpleNamespace(success=False, data={}, error=error)
''',
}


def _bound(node: ast.stmt) -> list[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return [alias.asname or alias.name for alias in node.names]
    if isinstance(node, (ast.If, ast.Try)):
        return [name for child in node.body for name in _bound(child)]
    return [n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]


def surface_of(name: str) -> str:
    return f"{adapter.CORE.removesuffix('.py')}.{name}"


class AdapterSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = adapter.text(adapter.CORE)
        cls.net = adapter.text(adapter.NET)
        cls.tree = ast.parse(cls.text)
        cls.names = adapter.name_table()
        cls.surface = adapter.surface()

    def _table(self, name: str) -> dict:
        for node in self.tree.body:
            if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == name:
                return ast.literal_eval(node.value)
        self.fail(f"no {name} in the adapter")

    def test_starts_with_its_marker_and_carries_the_licences(self) -> None:
        for name in adapter.FILES:
            text = adapter.text(name)
            self.assertEqual(text.partition("\n")[0], adapter.MARKER)
            for notice in (
                "Copyright © 2025 The Opentensor Foundation",
                "Copyright © 2025 Yuma Rao",
            ):
                self.assertIn(notice, text)
            self.assertRegex(adapter.sha256(name), r"\A[0-9a-f]{64}\Z")
        # The thread pool goes back to Python's own.
        self.assertIn("Copyright 2009 Brian Quinlan", self.net)
        self.assertIn("Python Software Foundation", self.net)

    def test_parses_as_python_3_10(self) -> None:
        for name in adapter.FILES:
            ast.parse(adapter.text(name), feature_version=(3, 10))

    def test_the_network_names_come_from_their_own_file(self) -> None:
        self.assertLessEqual(
            {
                "Axon",
                "Dendrite",
                "Synapse",
                "StreamingSynapse",
                "TerminalInfo",
                "Tensor",
                "SubnetsAPI",
            },
            adapter.net_names(),
        )
        self.assertLessEqual(adapter.net_names(), set(self.names))
        for name in adapter.net_names():
            self.assertEqual(
                self.surface.resolve(surface_of(name)).qualname.split(".")[0],
                "bittensor_v10_net",
            )
        # A Synapse's annotations must be real types there: `Axon.attach` compares them.
        self.assertNotIn("from __future__ import annotations", self.net)

    def test_the_network_file_takes_only_names_the_core_has(self) -> None:
        core = {n for node in self.tree.body for n in _bound(node)}
        taken = [
            alias.name
            for node in ast.walk(ast.parse(self.net))
            if isinstance(node, ast.ImportFrom) and node.module == "_slra_adapter_1"
            for alias in node.names
        ]
        self.assertIn("AxonInfo", taken)
        self.assertEqual(set(taken) - core, set())

    def test_it_says_which_packages_each_file_needs(self) -> None:
        for name in adapter.FILES:
            tree = ast.parse(adapter.text(name))
            imported = {
                a.name.split(".")[0]
                for n in tree.body
                for m in ast.walk(n)
                if isinstance(m, ast.Import)
                for a in m.names
            }
            imported |= {
                n.module.split(".")[0]
                for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom) and n.module and not n.level
            }
            third_party = (
                imported - set(sys.stdlib_module_names) - {"bittensor", "bittensor_core", "_slra_adapter_1"}
            )
            later = {adapter.CORE: "substrate", adapter.NET: "Tensor"}[name]
            needed = {**adapter.REQUIRES[name], **adapter.REQUIRES_LATER[later]}
            named = set(needed)
            for module, requirement in needed.items():
                self.assertRegex(requirement, f"\\A{module.replace('_', '-')}")
            # bittensor 11 brings yaml and pydantic; fastapi brings starlette, msgpack-numpy brings msgpack.
            carried = {"yaml", "typing_extensions", "pydantic", "starlette", "msgpack"}
            self.assertEqual(third_party - carried, named, name)

    def test_every_name_is_where_bittensor_10_defines_it(self) -> None:
        self.assertGreater(len(self.names), 200)
        for name, module in self.names.items():
            if not module.startswith(ELSEWHERE):
                self.assertIsNotNone(V10.resolve(f"{module}.{name}"), f"{module}.{name}")
                self.assertIsNotNone(self.surface.resolve(surface_of(name)), name)

    def test_the_top_level_names_of_bittensor_10_are_the_same_things(self) -> None:
        # Under bittensor 10 a name is read from the top level first, where tests patch it.
        for name, module in adapter.name_table().items():
            top = V10.resolve(f"bittensor.{name}")
            if top is not None and module.startswith("bittensor."):
                self.assertEqual(top.qualname, V10.resolve(f"{module}.{name}").qualname, name)

    def test_methods_keep_bittensor_10s_parameters(self) -> None:
        compared = 0
        for name, module in self.names.items():
            v10 = V10.resolve(f"{module}.{name}")
            if v10 is None or v10.kind != "class":
                continue
            members = self.surface.members(surface_of(name))
            for method, symbol in V10.members(v10.qualname).items():
                ours = members.get(method)
                own = method.startswith("_") and not method.startswith("__")
                if ours is None or own or symbol.kind != "method" or name == "AsyncSubtensor":
                    continue  # AsyncSubtensor's extra parameters come from its driver; see below
                self.assertEqual(ours.params, symbol.params, f"{name}.{method}")
                compared += 1
        self.assertGreater(compared, 200)

    def test_every_client_method_is_carried_or_listed_as_left_out(self) -> None:
        left_out = set(self._table("_LEFT_OUT"))
        for client in ("Subtensor", "AsyncSubtensor"):
            v10 = {
                n for n in V10.members(V10.resolve(f"bittensor.{client}").qualname) if not n.startswith("_")
            }
            ours = set(self.surface.members(surface_of(client)))
            self.assertEqual(v10 - ours - left_out, set(), client)
            self.assertEqual(ours & left_out, set(), client)

    def test_payments_are_carried_and_staking_is_not(self) -> None:
        left_out = self._table("_LEFT_OUT")
        for name in LEFT_OUT:
            self.assertIn(name, left_out)
            self.assertIsNone(self.surface.resolve(surface_of(f"Subtensor.{name}")), name)
        for name in (*PAYMENTS, *RAW):
            for client in ("Subtensor", "AsyncSubtensor"):
                self.assertIsNotNone(self.surface.resolve(surface_of(f"{client}.{name}")), name)

    def test_the_calls_it_makes_itself(self) -> None:
        composed, names = set(), set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == "get_transfer_fn_params":
                names = {n.value for n in ast.walk(node) if isinstance(n, ast.Constant)}
            if isinstance(node, ast.Tuple) and len(node.elts) == 3 and isinstance(node.elts[0], ast.Constant):
                if node.elts[0].value == "Balances":
                    self.assertEqual(
                        ast.unparse(node.elts[1]), "call_function"
                    )  # from get_transfer_fn_params
                elif node.elts[0].value in ("SubtensorModule", "Commitments"):
                    composed |= {n.value for n in ast.walk(node.elts[1]) if isinstance(n, ast.Constant)}
        self.assertEqual(
            {name for name in names if isinstance(name, str) and name.startswith("transfer")},
            {"transfer_keep_alive", "transfer_allow_death", "transfer_all"},
        )
        self.assertEqual(
            composed,
            {
                "set_mechanism_weights",
                "commit_mechanism_weights",
                "commit_timelocked_mechanism_weights",
                "reveal_mechanism_weights",
                "serve_axon",
                "serve_axon_tls",
                "set_commitment",
                "burned_register",
                "register_limit",
                "root_register",
            },
        )

    def test_the_bittensor_11_names_it_mentions_exist(self) -> None:
        for name, target in self._table("_LEFT_OUT").items():
            if target is not None:
                self.assertIsNotNone(V11.resolve(target), f"{name} -> {target}")
        used = {
            node.attr
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "_sdk"
        }
        self.assertIn("SyncClient", used)
        for name in used | {"RpcSubstrate"}:
            self.assertIsNotNone(V11.resolve(f"bittensor.{name}"), name)


class OnTheStub(unittest.TestCase):
    """The file itself, on a stub of bittensor 11."""

    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        for name, text in {**STUB_SDK, "bittensor_v10.py": adapter.text(adapter.CORE)}.items():
            Path(cls.folder.name, name).write_text(text, encoding="utf-8")

    def run_with_stub(self, code: str, folder: Path | None = None) -> dict:
        folder = folder or Path(self.folder.name)
        head = (
            f"import sys, json, asyncio\nsys.path.insert(0, {str(folder)!r})\nsys.modules['numpy'] = None\n"
        )
        head += (
            "import bittensor, bittensor_v10 as bt\nout = {}\n"
            "def error(call):\n    try: call()\n    except Exception as e: return f'{type(e).__name__}: {e}'\n"
        )
        done = subprocess.run(
            [PYTHON, "-I", "-"],
            input=head + code + "\nprint('RESULT', json.dumps(out, default=str))",
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        # The adapter's logger writes to the same stream.
        return json.loads(next(line[7:] for line in done.stdout.splitlines() if line.startswith("RESULT ")))


class AdapterAtWorkTests(OnTheStub):
    """What the subnet's code meets, on Python 3.10 as well."""

    def test_one_recipe_serves_both_clients(self) -> None:
        out = self.run_with_stub("""
s = bt.Subtensor("ws://node")
out["blocking"] = [s.tempo(2), s.tempo(netuid=2, block=7), s.block, s.subnet_exists(2)]
async def main():
    async with bt.AsyncSubtensor("ws://node") as a:
        return [await a.tempo(2), await a.tempo(2, 7), await a.block, await a.tempo(2, block_hash="0xabc")]
out["awaiting"] = asyncio.run(main())
out["asked"] = bittensor.RpcSubstrate.asked
""")
        at_7 = "0x" + format(7, "064x")
        self.assertEqual(out["blocking"], [360, 360, 100, True])
        self.assertEqual(out["awaiting"], [360, 360, 100, 360])
        tempo = [asked[3] for asked in out["asked"] if asked[1] == "Tempo"]
        self.assertEqual(tempo, [None, at_7, None, at_7, "0xabc"])

    def test_the_mock_chain_as_the_official_template_uses_it(self) -> None:
        """Its miner and validator load this class on every start, also without `--mock`."""
        out = self.run_with_stub("""
class MockSubtensor(bt.MockSubtensor):
    def __init__(self, netuid, network="mock"):
        super().__init__(network=network)
        self.create_subnet(netuid)
s = MockSubtensor(7)
out["uids"] = [s.force_register_neuron(7, name, "coldkey", stake=5, balance=9) for name in ("a", "b")]
s.do_block_step()
out["neurons"] = [[n.uid, n.hotkey, n.stake.rao] for n in s.neurons(7)]
out["block"] = [s.block, bt.MockSubtensor().block]  # one chain for the whole program, as in bittensor 10
out["balance"], out["text"] = s.get_balance("coldkey").rao, str(s)
s.substrate.query.return_value = 0  # tests put the chain's answers there
out["exists"] = [s.subnet_exists(7), isinstance(s, bt.Subtensor)]
s.close()
bt.MockSubtensor.reset()
out["after"] = bt.MockSubtensor().block
out["asked"] = bittensor.RpcSubstrate.asked
""")
        self.assertEqual(out["uids"], [0, 1])
        self.assertEqual(out["neurons"], [[0, "a", 5], [1, "b", 5]])
        self.assertEqual((out["block"], out["balance"], out["after"]), ([1, 1], 9, 0))
        self.assertEqual(out["text"], "Network: mock, Chain: ws://mock_endpoint.bt")
        self.assertEqual(out["exists"], [0, True])
        self.assertEqual(out["asked"], [])  # nothing went to a real chain

    def test_a_text_that_starts_with_0x_stays_a_text(self) -> None:
        out = self.run_with_stub("""
def hexed(text): return "0x" + text.encode().hex()  # how bittensor 11 hands out such a text
stored = {"url": hexed("0x41"), "name": "plain", "image": "0xff004d", "of": [(hexed("0xzz"), 1)], hexed("0x1"): 2}
raw = {"info": {"fields": [[{"Raw4": hexed("0x41")}]]}, "to": {"Raw": hexed("0x41")}}  # Raw4: a fixed number of bytes
async def query(self, module, item, params, block_hash): return raw if item == "CommitmentOf" else stored
async def query_map(self, module, item, params, block_hash): return [(hexed("0xkey"), stored)]
async def runtime_call(self, api, method, params, block_hash): return [stored, None, 5]
async def constant(self, pallet, name, block_hash): return hexed("0xconstant")
async def get_block(self, number, block_hash):
    extrinsic = {"call": {"call_module": "System", "call_args": [{"value": hexed("0x remark")}]}}
    return {"header": {"number": 7, "hash": "0x3078", "digest": {"logs": []}}, "extrinsics": [extrinsic]}
for answer in (query, query_map, runtime_call, constant, get_block): setattr(bittensor.RpcSubstrate, answer.__name__, answer)
s = bt.Subtensor("ws://node")
out["stored"] = s.query_subtensor("IdentitiesV2").value
out["commitment"] = s.query_module("Commitments", "CommitmentOf").value
out["map"] = [[key, value] for key, value in s.query_map_subtensor("IdentitiesV2")]
out["constant"] = s.query_constant("System", "Version").value
out["runtime"] = s.query_runtime_api("Api", "method")
block = s.get_block_info(block=7)
out["block"] = [block.hash, block.extrinsics[0].value["call"]["call_args"][0]["value"]]
""")
        stored = {"url": "0x41", "name": "plain", "image": "0xff004d", "of": [["0xzz", 1]], "0x1": 2}
        self.assertEqual(out["stored"], stored)
        hexed = "0x" + b"0x41".hex()  # as in bittensor 10
        self.assertEqual(out["commitment"], {"info": {"fields": [[{"Raw4": hexed}]]}, "to": {"Raw": "0x41"}})
        self.assertEqual(out["map"], [["0xkey", stored]])
        self.assertEqual(out["constant"], "0xconstant")
        self.assertEqual(out["runtime"], [stored, None, 5])
        self.assertEqual(out["block"], ["0x3078", "0x remark"])

    def test_entries_of_a_block_header_are_as_bittensor_10_shows_them(self) -> None:
        """Its data is text if the bytes can be read as text, which a slot number can by chance."""
        shown = {
            "0x066175726120f2bdacac01000000": {"PreRuntime": ["0x61757261", "\U000bdb2c\x01\0\0\0"]},
            "0x066175726120d5c1e61100000000": {"PreRuntime": ["0x61757261", "0xd5c1e61100000000"]},
            "0x04617572611030783431": {"Consensus": ["0x61757261", "0x41"]},
            "0x056175726100": {"Seal": ["0x61757261", ""]},
            "0x001468656c6c6f": {"Other": "hello"},
            "0x0008fffe": {"Other": "0xfffe"},
            "0x08": "RuntimeEnvironmentUpdated",
        }
        out = self.run_with_stub(f"for log in {list(shown)}: out[log] = bt._block_log(log).value")
        self.assertEqual(out, shown)

    def test_a_constant_without_a_value_is_there_and_a_missing_one_is_not(self) -> None:
        out = self.run_with_stub("""
from types import SimpleNamespace as of
pallet = of(name="System", storage=[], calls=[], constants=["Five", "Delay"])
async def constant(self, pallet, name, block_hash): return 5 if name == "Five" else None
async def spec_version(self, block_hash): return 1
async def metadata_ir(block_hash): return of(pallets=[pallet], runtime_apis=[])
rpc = bittensor.RpcSubstrate
rpc.constant, rpc.spec_version, rpc.raw = constant, spec_version, of(metadata_ir=metadata_ir)
s = bt.Subtensor("ws://node")
out["five"], out["delay"] = s.query_constant("System", "Five").value, s.query_constant("System", "Delay").value
out["missing"] = [s.query_constant("System", "Nope"), s.query_constant("Nope", "Delay")]
""")
        self.assertEqual(out, {"five": 5, "delay": None, "missing": [None, None]})

    def test_an_identity_bittensor_10_cannot_read_has_its_texts_as_they_are(self) -> None:
        out = self.run_with_stub("""
def hexed(text): return "0x" + text.encode().hex()
def identity(**own):
    names = "name url github_repo image discord description additional".split()
    return {**dict.fromkeys(names, ""), **own}
stored = identity(name="Me", url=hexed("0x41"), image=hexed("0xdeadbeef"), discord=hexed("0xzz"), additional="0xff00")
async def query(self, module, item, params, block_hash): return stored
async def query_map(self, module, item, params, block_hash): return [("5One", stored), ("5Two", identity(name="You"))]
bittensor.RpcSubstrate.query, bittensor.RpcSubstrate.query_map = query, query_map
s = bt.Subtensor("ws://node")
out["one"] = vars(s.query_identity("5One"))
out["all"] = {key: value.name for key, value in s.get_delegate_identities().items()}
out["helper"] = error(lambda: bt.utils.decode_hex_identity_dict({"image": "0xdeadbeef"}))
""")
        one = out["one"]
        self.assertEqual(one["name"], "Me")
        self.assertEqual(one["url"], "A", "bittensor 10 reads a text that looks like hex as hex")
        self.assertEqual([one["image"], one["discord"], one["additional"]], ["0xdeadbeef", "0xzz", "0xff00"])
        self.assertEqual(out["all"], {"5One": "Me", "5Two": "You"})
        self.assertIn("UnicodeDecodeError", out["helper"])

    def test_the_awaiting_client_takes_every_call_bittensor_10_takes(self) -> None:
        out = self.run_with_stub("""
import inspect
for name, member in inspect.getmembers(bt.AsyncSubtensor):
    if inspect.isfunction(member) and not name.startswith("_"):
        own = 0 if isinstance(inspect.getattr_static(bt.AsyncSubtensor, name), staticmethod) else 1
        out[name] = [[p.name, p.kind.name.lower(), p.default is not p.empty]
                     for p in list(inspect.signature(member).parameters.values())[own:]]
""")
        v10 = V10.members(V10.resolve("bittensor.AsyncSubtensor").qualname)
        same = [name for name in out if name in v10 and v10[name].kind == "method"]
        self.assertGreater(len(same), 90)
        for name in same:
            ours = out[name]
            expected = [[p.name, p.kind, p.has_default] for p in v10[name].params]
            if [p[0] for p in expected] == ["args", "kwargs"]:
                continue
            self.assertEqual([p[:2] for p in ours[: len(expected)]], [p[:2] for p in expected], name)
            required = {p[0] for p in ours if not p[2]} - {p[0] for p in expected if not p[2]}
            if name == "get_revealed_commitment_by_hotkey":
                required.discard("hotkey_ss58")  # bittensor 10 gave it a default that it then refused
            self.assertEqual(required, set(), name)

    def test_writes_report_like_bittensor_10(self) -> None:
        out = self.run_with_stub("""
from types import SimpleNamespace as NS
wallet = bt.Wallet.__new__(bt.Wallet)
bt.ExtrinsicResponse.unlock_wallet = classmethod(lambda cls, *a, **k: bt.ExtrinsicResponse(True))
wallet = NS(hotkey="the hotkey", coldkey="the coldkey")
s = bt.Subtensor("ws://node")
def shown(r): return [r.success, r.message, None if r.extrinsic_fee is None else r.extrinsic_fee.rao,
                      type(r.error).__name__, str(r.error), r.extrinsic_function, r.extrinsic_receipt is not None]
out["sent"] = shown(s.set_commitment(wallet, 2, "hi"))
out["asked"] = bittensor.RpcSubstrate.asked[-1]
bittensor.RpcSubstrate.refuse = True
out["refused"] = shown(s.set_commitment(wallet, 2, "hi"))
out["raised"] = error(lambda: s.set_commitment(wallet, 2, "hi", raise_error=True))
bittensor.RpcSubstrate.hooks = False
out["without hooks"] = shown(s.set_commitment(wallet, 2, "hi"))
out["shielded"] = error(lambda: s.set_commitment(wallet, 2, "hi", mev_protection=True, raise_error=True))
""")
        self.assertEqual(
            out["sent"], [True, "Success", 7, "NoneType", "None", "publish_metadata_extrinsic", True]
        )
        call, signer, options = out["asked"]
        self.assertEqual(call[:2], ["Commitments", "set_commitment"])
        self.assertEqual((signer, options["period"]), ("the hotkey", 128))
        self.assertEqual(out["refused"][0], False)
        self.assertIn("Custom error: 10", out["refused"][1])
        self.assertTrue(out["raised"].startswith("SubstrateRequestException: "), out["raised"])
        # Should bittensor 11 stop calling the two hooks, the result still says what happened.
        self.assertEqual(out["without hooks"][0], False)
        self.assertIn("NotRegistered", out["without hooks"][1])
        self.assertIn("does not carry mev_protection over", out["shielded"])

    def test_a_salted_commitment_takes_only_whole_numbers(self) -> None:
        """bittensor 10 refuses shares there; cut down to 0 they would be committed as no weights at all."""
        out = self.run_with_stub("""
bt.Keypair = lambda ss58_address: type("Key", (), {"public_key": bytes(32)})
make = bt.utils.weight_utils.generate_weight_hash
out["whole"] = make("5F", 2, [0, 1], [1, 65535], 1, [7])
out["shares"] = error(lambda: make("5F", 2, [0, 1], [0.5, 0.5], 1, [7]))
out["too large"] = error(lambda: make("5F", 2, [0, 1], [1, 65536], 1, [7]))
""")
        self.assertRegex(out["whole"], "^0x[0-9a-f]{64}$")
        self.assertEqual(out["shares"], "AttributeError: 'float' object has no attribute 'to_bytes'")
        self.assertEqual(out["too large"], "OverflowError: int too big to convert")

    def test_missing_names_say_what_to_do(self) -> None:
        out = self.run_with_stub("""
s, a = bt.Subtensor("ws://node"), bt.AsyncSubtensor("ws://node")
out["left out"] = error(lambda: s.add_stake)
out["left out, awaiting"] = error(lambda: a.add_stake)
out["no successor"] = error(lambda: s.get_proxies)
out["never existed"] = error(lambda: s.no_such_method)
out["module"] = error(lambda: bt.no_such_name)
out["bittensor 11"] = bt.Transfer
out["numpy"] = error(lambda: bt.Metagraph(2, network="ws://node", sync=False))
out["substrate"] = error(lambda: s.substrate)
out["parts"] = [hasattr(s, "add_stake"), callable(getattr(s, "tempo", None))]
""")
        self.assertIn("bittensor 11 has bittensor.AddStake", out["left out"])
        self.assertIn("`subtensor.v11`", out["left out"])
        self.assertIn("`async with subtensor.v11 as client:`", out["left out, awaiting"])
        self.assertIn("does not carry Subtensor.get_proxies over", out["no successor"])
        # A name that bittensor 10 never had fails as it did there.
        self.assertEqual(
            out["never existed"], "AttributeError: 'Subtensor' object has no attribute 'no_such_method'"
        )
        self.assertIn("migrate scan", out["module"])
        self.assertEqual(out["bittensor 11"], "bittensor 11's own Transfer")
        self.assertIn("pip install numpy", out["numpy"])
        self.assertIn("async-substrate-interface", out["substrate"])
        self.assertEqual(out["parts"], [False, True])

    def _copy(self, *places: str, net: dict[str, str]) -> Path:
        """A folder with the stub SDK, the core file in each of `places` and what stands in for the network file."""
        folder = Path(tempfile.mkdtemp(dir=self.folder.name))
        for name, text in STUB_SDK.items():
            (folder / name).write_text(text, encoding="utf-8")
        for place in places:
            (folder / place).mkdir(exist_ok=True)
            (folder / place / adapter.CORE).write_text(adapter.text(adapter.CORE), encoding="utf-8")
        for place, text in net.items():
            (folder / place / adapter.NET).write_text(text, encoding="utf-8")
        return folder

    def test_the_network_file_is_loaded_on_first_use(self) -> None:
        net = "from _slra_adapter_1 import AxonInfo\nclass Axon: info = AxonInfo\nclass Synapse: pass\n"
        out = self.run_with_stub(
            """
out["before"] = "bittensor_v10_net" in sys.modules
out["axon"] = [bt.Axon.info is bt.AxonInfo, bt.Axon is bt.core.axon.Axon, "Axon" in vars(bt)]
from bittensor_v10 import Synapse
out["synapse"] = Synapse is bt.core.synapse.Synapse is bt.synapse
out["not there"] = error(lambda: bt.Dendrite)
""",
            self._copy(".", net={".": net}),
        )
        self.assertEqual(out["before"], False)
        self.assertEqual((out["axon"], out["synapse"]), ([True, True, True], True))

    def test_a_missing_network_file_or_package_says_what_to_do(self) -> None:
        for net, expected in (
            ({}, ("bittensor_v10_net.py", "migrate apply --adapter")),
            (
                {".": "import fastapi_that_is_not_there\n"},
                ("pip install", "fastapi", "fastapi_that_is_not_there"),
            ),
        ):
            out = self.run_with_stub('out["axon"] = error(lambda: bt.Axon)', self._copy(".", net=net))
            self.assertTrue(out["axon"].startswith("ImportError: "), out["axon"])
            for part in expected:
                self.assertIn(part, out["axon"])

    def test_the_network_file_of_any_copy_serves_all(self) -> None:
        folder = self._copy(".", "pkg", net={"pkg": "class Axon: pass\n"})
        out = self.run_with_stub(
            """
from pkg import bittensor_v10 as other
out["same"] = [bt.Axon is other.Axon, bt.Axon.__module__]
""",
            folder,
        )
        self.assertEqual(out["same"], [True, "pkg.bittensor_v10_net"])

    def run_alone(self, code: str) -> dict:
        """Run ``code`` where the only `bittensor` is the one that it puts into sys.modules."""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "bittensor_v10.py").write_bytes(adapter.data(adapter.CORE))
            Path(tmp, "yaml.py").touch()  # brought by every bittensor
            done = subprocess.run(
                [PYTHON, "-I", "-"],
                input=f"import sys, json, types\nsys.path.insert(0, {tmp!r})\nout = {{}}\n{code}"
                "\nprint(json.dumps(out))",
                capture_output=True,
                text=True,
                timeout=60,
            )
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return json.loads(done.stdout)

    def test_a_stand_in_for_the_sdk_is_used_as_it_is(self) -> None:
        # Tests of real subnets put a stub into sys.modules before they import the subnet's code.
        out = self.run_alone("""
from unittest.mock import MagicMock
sys.modules["bittensor"] = types.SimpleNamespace(Subtensor="fake", wallet="old name")
sys.modules["bittensor_wallet"] = types.SimpleNamespace(Keypair="key")
import bittensor_v10 as bt
from bittensor_v10 import Keypair
out["names"] = [bt.Subtensor, bt.subtensor, bt.wallet, Keypair]
out["missing"] = [hasattr(bt, "Metagraph"), hasattr(bt, "nothing"), hasattr(bt, "utils")]
sys.modules["bittensor"] = mock = MagicMock()
out["replaced"] = [bt.Subtensor is mock.Subtensor, bt.logging.info is mock.logging.info]
""")
        self.assertEqual(out["names"], ["fake", "fake", "old name", "key"])
        self.assertEqual(out["missing"], [False, False, False])
        self.assertEqual(out["replaced"], [True, True])

    def test_a_stand_in_counts_as_long_as_it_is_there(self) -> None:
        """Tests of real subnets replace bittensor after the adapter was imported, and put it back."""
        out = self.run_with_stub("""
import types
from unittest.mock import MagicMock
real = bt.Subtensor
key = bt.Keypair
sys.modules["bittensor"] = fake = types.ModuleType("bittensor")
fake.Subtensor, fake.__version__ = "fake", "10.3.0"
import bittensor_v10
from bittensor_v10 import Subtensor
out["names"] = [Subtensor, hasattr(bt, "subtensor"), bt.__version__, bittensor_v10 is bt, bt.Keypair is key]
out["missing"] = [hasattr(bt, "Balance"), hasattr(bt, "logging"), hasattr(bt, "nothing")]
bt.wallet = "set"
out["set"] = [fake.wallet, "wallet" in vars(bt)]
del bt.wallet
out["deleted"] = hasattr(fake, "wallet")
sys.modules["bittensor"] = mock = MagicMock()
out["mock"] = bt.Balance is mock.Balance
sys.modules["bittensor"] = None
out["none"] = bt.Subtensor is real
del sys.modules["bittensor"]
out["gone"] = bt.Subtensor is real
import bittensor as again
out["again"] = [again is bittensor, bt.Subtensor is real]
sys.modules["bittensor"] = bittensor
out["back"] = [bt.Subtensor is real, bt.__version__ == bittensor.__version__]
""")
        self.assertEqual(out["names"], ["fake", False, "10.3.0", True, True])
        self.assertEqual(out["missing"], [False, False, False])
        self.assertEqual((out["set"], out["deleted"]), (["set", False], False))
        self.assertEqual([out["mock"], out["none"], out["gone"]], [True, True, True])
        self.assertEqual((out["again"], out["back"]), ([False, True], [True, True]))

    def test_loaded_first_while_a_stand_in_is_there(self) -> None:
        """What one test puts there must not decide what the adapter is for the tests after it."""
        out = self.run_with_stub("""
import types
for name in [name for name in sys.modules if name.startswith(("bittensor", "_slra"))]:
    del sys.modules[name]
sys.modules["bittensor"] = fake = types.ModuleType("bittensor")
fake.Subtensor = "fake"
import bittensor_v10 as bt
out["first"] = [bt.Subtensor, sys.modules["bittensor"] is fake, hasattr(bt, "Balance")]
del sys.modules["bittensor"]
out["then"] = [bt.Subtensor("ws://node").tempo(2), str(bt.Balance.from_tao(1).rao)]
""")
        self.assertEqual(out["first"], ["fake", True, False])
        self.assertEqual(out["then"], [360, "1000000000"])

    def test_a_client_that_was_never_set_up_can_be_closed(self) -> None:
        out = self.run_with_stub("""
class Raw:
    async def close(self): out["closed"] = True
client = bt.AsyncSubtensor.__new__(bt.AsyncSubtensor)
client.substrate = Raw()
asyncio.run(client.close())
bt.Subtensor.__new__(bt.Subtensor).close()
""")
        self.assertTrue(out["closed"])

    def test_under_bittensor_10_a_patched_name_is_seen(self) -> None:
        out = self.run_alone("""
sdk = types.ModuleType("bittensor"); sdk.__path__ = []; sdk.__version__ = "10.5.0"
chain = types.ModuleType("bittensor.core.subtensor")
sdk.Subtensor = chain.Subtensor = "real"
sys.modules.update({"bittensor": sdk, "bittensor.core": types.ModuleType("bittensor.core"),
                    "bittensor.core.subtensor": chain})
import bittensor_v10 as bt
out["seen"] = [bt.Subtensor, bt.core.subtensor.Subtensor if hasattr(bt.core, "subtensor") else None]
sdk.Subtensor = "patched"
out["seen"].append(bt.Subtensor)
del sdk.Subtensor
out["seen"].append(bt.Subtensor)
""")
        self.assertEqual([out["seen"][0], *out["seen"][2:]], ["real", "patched", "real"])

    def test_a_wallet_for_tests(self) -> None:
        """As bittensor_wallet.mock makes it: the keys it is given, or new ones, stored where that puts them."""
        out = self.run_with_stub("""
stored = []
for method in ("set_coldkey", "set_coldkeypub", "set_hotkey"):
    setattr(bt.Wallet, method, lambda self, key, method=method, **how: stored.append([method, key, how]))
bt.Keypair.generate_mnemonic = staticmethod(lambda: "new words")
bt.Keypair.create_from_mnemonic = staticmethod(lambda words: f"key from {words}")
out["wallet"] = str(bt.get_mock_wallet("cold", hotkey="hot"))
out["given"], stored = stored, []
bt.get_mock_wallet()
out["new"] = [key for _, key, _ in stored]
""")
        plain = {"encrypt": False, "overwrite": True}
        self.assertEqual(
            out["wallet"], "Wallet (Name: 'mock_wallet', Hotkey: 'mock', Path: '/tmp/mock_wallet')"
        )
        self.assertEqual(
            out["given"],
            [["set_coldkey", "cold", plain], ["set_coldkeypub", "cold", plain], ["set_hotkey", "hot", plain]],
        )
        self.assertEqual(out["new"], ["key from new words"] * 3)

    def test_a_wallet_keeps_a_key_only_once_it_is_unlocked_or_set(self) -> None:
        """As bittensor 10's does: until then each use reads the file, which may hold a new key by now."""
        out = self.run_with_stub("""
class File:
    keys = ["first", "second", "third"]
    def get_keypair(self, password=None):
        return self.keys.pop(0)
    _open = get_keypair
    def set_keypair(self, *more):
        pass
for kind in ("hotkey", "coldkey", "hotkeypub"):
    setattr(bt.Wallet, kind + "_file", property(lambda self: self.file))
    wallet = bt.Wallet()
    wallet.file = File()
    wallet.file.keys = ["first", "second", "third", "fourth"]
    used = lambda: getattr(wallet, kind)
    out[kind] = [used(), used(), getattr(wallet, "unlock_" + kind)(), used()]
    bt._native_keypair = bt.Keypair._of = lambda key: key
    wallet._set(kind, "mine", False, True, False, None)
    wallet.file.keys = ["fifth"]
    out[kind].append(used())
""")
        kept = ["first", "second", "third", "third", "mine"]
        self.assertEqual(
            out,
            {"hotkey": kept, "coldkey": kept, "hotkeypub": ["first", "second", "third", "fourth", "fifth"]},
        )

    def test_a_password_taken_out_of_the_environment_is_gone(self) -> None:
        """bittensor 11 puts it where `os.environ` does not see it, and then looks only there to take it out."""
        out = self.run_with_stub("""
import os, subprocess
class Native:
    env_var_name = lambda self: "BT_PW_TEST"
    remove_password_from_env = lambda self: os.environ.pop("BT_PW_TEST", None) and None
file = object.__new__(bt.Keyfile)
file._native = Native()
ask = [sys.executable, "-c", "import os; print('BT_PW_TEST' in os.environ)"]
seen = lambda: subprocess.run(ask, capture_output=True, text=True).stdout.strip()
os.putenv("BT_PW_TEST", "x")
out["saved"] = [seen(), file.remove_password_from_env(), seen(), file.remove_password_from_env()]
os.environ["BT_PW_TEST"] = "x"
out["given"] = [seen(), file.remove_password_from_env(), seen(), file.remove_password_from_env()]
""")
        # On Windows, where bittensor does not run, it is taken out too, and only the answer is that of `os.environ`.
        self.assertEqual(out["saved"], ["True", os.name != "nt", "False", False])
        self.assertEqual(out["given"], ["True", True, "False", False])

    def test_two_copies_are_one_module_in_a_program(self) -> None:
        # as there is one `bittensor`: what a test replaces in it is replaced for every file
        second = Path(self.folder.name, "pkg", "bittensor_v10.py")
        second.parent.mkdir()
        second.write_text(adapter.text(adapter.CORE), encoding="utf-8")
        code = """
import importlib.util
from pkg import bittensor_v10 as other
import pkg.bittensor_v10
from pkg.bittensor_v10 import Balance
out["same"] = [bt is other, bt is pkg.bittensor_v10, bt is importlib.import_module("pkg.bittensor_v10")]
out["same"].append(Balance is bt.Balance)
from unittest.mock import patch
with patch("pkg.bittensor_v10.Subtensor", "fake"), patch("pkg.bittensor_v10.logging.warning") as warned:
    out["seen"] = [bt.Subtensor, bt.logging.warning is warned]
out["after"] = isinstance(bt.Subtensor, type)
# loaded without the import system, which then keeps the module it made
spec = importlib.util.spec_from_file_location("loose", pkg.bittensor_v10.__file__)
sys.modules["loose"] = loose = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loose)
out["loose"] = loose.Balance is bt.Balance
"""
        found = {"same": [True] * 4, "seen": ["fake", True], "after": True, "loose": True}
        self.assertEqual(self.run_with_stub(code), found)


class PaymentTests(OnTheStub):
    """Calls that cost something: signed with the coldkey, and never lost from sight once signed."""

    HEAD = """
from types import SimpleNamespace as NS
class Key:
    def __init__(self, name): self.ss58_address = name
    __repr__ = __str__ = lambda self: self.ss58_address
Rpc, TAO = bittensor.RpcSubstrate, bt.Balance.from_tao
bt.ExtrinsicResponse.unlock_wallet = classmethod(lambda cls, *a, **k: bt.ExtrinsicResponse(True))
wallet = NS(hotkey=Key("hot"), coldkey=Key("cold"), coldkeypub=Key("coldpub"))
you = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"
s, a = bt.Subtensor("ws://node"), bt.AsyncSubtensor("ws://node")
async def awaited(call): return await call(a)
SIDES = {"blocking": lambda call: call(s), "awaiting": lambda call: asyncio.run(awaited(call))}
def rao(balance): return None if balance is None else balance.rao
def shown(r): return {"success": r.success, "message": r.message, "function": r.extrinsic_function,
    "fee": rao(r.extrinsic_fee), "tao fee": rao(r.transaction_tao_fee), "signed": r.extrinsic is not None}
def sent():
    found = [one for one in Rpc.asked if len(one) == 3 or one[0] == "fee"]
    Rpc.asked.clear()
    return found
"""

    def test_a_transfer(self) -> None:
        out = self.run_with_stub(self.HEAD + """
for side, run in SIDES.items():
    r = run(lambda client: client.transfer(wallet, you, TAO(1)))
    out[side] = {"response": shown(r), "data": {k: v.rao for k, v in r.data.items()}, "sent": sent()}
    run(lambda client: client.transfer(wallet, you, None, transfer_all=True, keep_alive=False, period=64))
    out[side]["all"] = sent()
    r = run(lambda client: client.transfer(wallet, you, TAO(1), wait_for_inclusion=False))
    out[side]["without waiting"] = [shown(r), sent()[-1]]
""")
        to = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"
        call = ["Balances", "transfer_keep_alive", {"dest": to, "value": 10**9}]
        everything = ["Balances", "transfer_all", {"dest": to, "keep_alive": False}]
        waits = {"wait_for_inclusion": True, "wait_for_finalization": False}
        response = {"success": True, "message": "Success", "function": "transfer_extrinsic", "signed": True}
        for side in ("blocking", "awaiting"):
            self.assertEqual(out[side]["response"], {**response, "fee": 7, "tao fee": 1234})
            self.assertEqual(out[side]["data"], {"balance_before": 5 * 10**9, "balance_after": 5 * 10**9})
            # bittensor 10 asks for the price of a call that never expires, which is a byte shorter.
            self.assertEqual(
                out[side]["sent"],
                [["fee", call, "coldpub", {"period": None}], [call, "cold", {"period": 128, **waits}]],
            )
            self.assertEqual(out[side]["all"][-1], [everything, "cold", {"period": 64, **waits}])
            shown, last = out[side]["without waiting"]
            self.assertEqual(shown["message"], "Not waiting for finalization or inclusion.")
            self.assertEqual((shown["fee"], shown["signed"]), (1234, True))
            self.assertEqual(last, ["fee", call, "cold", {"period": None}])

    def test_a_payment_that_is_refused_here_is_not_sent(self) -> None:
        out = self.run_with_stub(self.HEAD + """
for side, run in SIDES.items():
    pay = lambda **more: run(lambda client: client.transfer(wallet, **{"destination_ss58": you, "amount": TAO(1), **more}))
    out[side] = {
        "too much": shown(pay(amount=TAO(5))),
        "to nobody": shown(pay(destination_ss58="nobody")),
        "shielded": shown(pay(mev_protection=True)),
        "shielded, raising": error(lambda: pay(mev_protection=True, raise_error=True)),
        "less than nothing": shown(pay(amount=TAO(-1))),
        "less than nothing, raising": error(lambda: pay(amount=TAO(-1), raise_error=True)),
        "register, shielded": shown(run(lambda client: client.burned_register(wallet, 2, mev_protection=True))),
    }
    out[side]["sent"] = [one for one in sent() if one[0] != "fee"]
    Rpc.refuse = "fee"
    out[side]["no price"] = run(lambda client: client.get_transfer_fee(wallet, you, TAO(1))).rao
    Rpc.refuse = False
""")
        for side in ("blocking", "awaiting"):
            found = out[side]
            self.assertIn("Not enough balance for transfer", found["too much"]["message"])
            self.assertIn("Invalid destination SS58 address: nobody", found["to nobody"]["message"])
            for name in ("shielded", "register, shielded"):
                self.assertIn("does not carry mev_protection over", found[name]["message"])
            self.assertIn("shielded=True", found["shielded, raising"])
            v10 = "can't convert negative int to unsigned"
            self.assertEqual(found["less than nothing"]["message"], f"Subtensor returned: {v10}")
            self.assertEqual(found["less than nothing, raising"], f"OverflowError: {v10}")
            for name in ("too much", "to nobody", "shielded", "register, shielded", "less than nothing"):
                self.assertEqual((found[name]["success"], found[name]["signed"]), (False, False), name)
            self.assertEqual(found["sent"], [])
            self.assertEqual(found["no price"], 20_000_000)  # what bittensor 10 assumes then

    def test_a_payment_that_may_have_been_sent_is_not_forgotten(self) -> None:
        """Code that must not pay twice looks whether the response holds a signed call."""
        out = self.run_with_stub(self.HEAD + """
for side, run in SIDES.items():
    out[side] = {}
    for how in ("before signing", True, "lost"):
        Rpc.refuse = how
        r = run(lambda client: client.transfer(wallet, you, TAO(1)))
        out[side][str(how)] = [r.success, type(r.extrinsic).__name__, type(r.error).__name__]
    out[side]["raising"] = error(lambda: run(lambda client: client.transfer(wallet, you, TAO(1), raise_error=True)))
    Rpc.refuse = "fee"  # sent without waiting, and then the chain does not say what it cost
    r = run(lambda client: client.transfer(wallet, you, TAO(1), wait_for_inclusion=False))
    out[side]["no price"] = [r.success, type(r.extrinsic).__name__, type(r.error).__name__]
    Rpc.refuse, Rpc.hooks = True, False
    r = run(lambda client: client.transfer(wallet, you, TAO(1)))
    out[side]["unknown"] = [r.success, r.extrinsic is not None]
    Rpc.hooks = True
""")
        for side in ("blocking", "awaiting"):
            self.assertEqual(
                out[side],
                {
                    "before signing": [False, "NoneType", "SubstrateRequestException"],
                    "True": [False, "SignedExtrinsic", "SubstrateRequestException"],
                    "lost": [False, "SignedExtrinsic", "_ConnectionFailed"],
                    "raising": "_ConnectionFailed: the connection is gone",
                    "no price": [False, "SignedExtrinsic", "SubstrateRequestException"],
                    "unknown": [False, True],
                },
            )

    def test_registrations(self) -> None:
        out = self.run_with_stub(self.HEAD + """
bt.time.sleep = lambda seconds: out.setdefault("slept", []).append(seconds)
calls = {
    "burned": lambda client: client.burned_register(wallet, 2),
    "at a price": lambda client: client.register(wallet, 2),
    "at my price": lambda client: client.register(wallet, 2, bt.Balance.from_rao(77)),
    "limit": lambda client: client.register_limit(wallet, 2, bt.Balance.from_rao(88)),
    "root": lambda client: client.root_register(wallet),
    "subnet 0": lambda client: client.burned_register(wallet, 0),
}
for side, run in SIDES.items():
    out[side] = {}
    for name, call in calls.items():
        Rpc.table["Uids"] = None
        r = run(call)
        out[side][name] = [shown(r), sent()]
    out[side]["again"] = [shown(run(calls["root"])), sent()]
    Rpc.table["Uids"], Rpc.refuse = None, True
    out[side]["refused"] = shown(run(calls["burned"]))
    sent()
    Rpc.refuse = False
""")
        final = {"period": 128, "wait_for_inclusion": True, "wait_for_finalization": True}
        limit = "register_limit"
        expected = {
            "burned": ("burned_register", {"netuid": 2, "hotkey": "hot"}, "burned_register_extrinsic"),
            "at a price": (
                limit,
                {"netuid": 2, "hotkey": "hot", "limit_price": 1_005_000_000},
                f"{limit}_extrinsic",
            ),
            "at my price": (limit, {"netuid": 2, "hotkey": "hot", "limit_price": 77}, f"{limit}_extrinsic"),
            "limit": (limit, {"netuid": 2, "hotkey": "hot", "limit_price": 88}, f"{limit}_extrinsic"),
            "root": ("root_register", {"hotkey": "hot"}, "root_register_extrinsic"),
            "subnet 0": ("root_register", {"hotkey": "hot"}, "root_register_extrinsic"),
        }
        for side in ("blocking", "awaiting"):
            for name, (function, params, by) in expected.items():
                response, calls = out[side][name]
                self.assertEqual(calls, [[["SubtensorModule", function, params], "cold", final]], name)
                self.assertEqual((response["success"], response["function"]), (True, by), name)
            response, calls = out[side]["again"]
            self.assertEqual((response["message"], calls), ("Already registered on root network.", []))
            self.assertEqual((out[side]["refused"]["success"], out[side]["refused"]["signed"]), (False, True))
        # The awaiting client leaves the event loop running while it pauses after a failure.
        self.assertEqual(out["slept"], [0.5])

    RAW = """
class Raw:
    \"\"\"async-substrate-interface's client, plain or awaiting.\"\"\"
    def __init__(self, awaits): self.awaits, self.asked, self.refuse = awaits, [], None
    def give(self, value):
        async def later(): return value
        return later() if self.awaits else value
    def note(self, what, given): self.asked.append([what, given])
    def get_metadata_call_function(self, **given):
        known = {"hotkey": "AccountId", "amount": "u64"} if given["call_function_name"] == "burn_alpha" else None
        return self.give(known and NS(get_param_info=lambda: known))
    def compose_call(self, **given): self.note("compose", given); return self.give("composed")
    def get_account_next_index(self, address): self.note("nonce", address); return self.give(41)
    def create_signed_extrinsic(self, **given): self.note("sign", given); return self.give("signed")
    def get_payment_info(self, **given): self.note("price", given); return self.give({"partial_fee": 99})
    def submit_extrinsic(self, **given):
        self.note("submit", given)
        if self.refuse == "node": raise bt.SubstrateRequestException("Invalid Transaction")
        error = {"type": "Module", "name": "NotEnough", "docs": ["Not enough."]} if self.refuse else None
        receipt = {"is_success": not error, "total_fee_amount": 7, "error_message": error}
        return self.give(type("Receipt", (), {k: property(lambda _, v=v: self.give(v)) for k, v in receipt.items()})())
    def clear_nonce_cache_for_account(self, address): self.note("forget the nonce", address)
s.substrate, a.substrate = Raw(False), Raw(True)
"""

    def test_calls_a_subnet_builds_itself(self) -> None:
        out = self.run_with_stub(self.HEAD + self.RAW + """
def pay(**more): return s.sign_and_send_extrinsic(s.compose_call("SubtensorModule", "burn_alpha", PARAMS), wallet, **more)
async def pay_later(**more):
    return await a.sign_and_send_extrinsic(await a.compose_call("SubtensorModule", "burn_alpha", PARAMS), wallet, **more)
PARAMS = {"hotkey": "5Hot", "amount": 5, "more": 1}
for side, run, client in (("blocking", pay, s), ("awaiting", lambda **more: asyncio.run(pay_later(**more)), a)):
    raw = client.substrate
    def asked():
        found, raw.asked = raw.asked, []
        return found
    out[side] = {"sent": shown(run()), "asked": asked()}
    run(sign_with="hotkey", use_nonce=True, nonce_key="hotkey", period=None, wait_for_finalization=True)
    out[side]["with the hotkey"] = asked()
    out[side]["not waiting"] = shown(run(wait_for_inclusion=False))
    out[side]["price"] = SIDES[side](lambda client: client.get_extrinsic_fee("composed", wallet.coldkeypub)).rao
    asked()
    raw.refuse = "chain"
    r = run()
    out[side]["failed"] = [shown(r), r.error["name"], r.extrinsic_receipt is not None, error(lambda: run(raise_error=True))]
    raw.refuse = "node"
    asked()
    r = run()
    out[side]["refused"] = [shown(r), str(r.error), asked()[-1]]
    out[side]["unknown key"] = error(lambda: run(sign_with="someone"))
    compose = lambda name, given: SIDES[side](lambda client: client.compose_call("SubtensorModule", name, given))
    out[side]["not found"] = error(lambda: compose("nothing", {}))
    out[side]["missing"] = error(lambda: compose("burn_alpha", {"hotkey": "5Hot"}))
""")
        for side, function in (("blocking", "pay"), ("awaiting", "pay_later")):
            found = out[side]
            self.assertEqual(
                found["sent"],
                {
                    "success": True,
                    "message": "Success",
                    "function": function,
                    "fee": 7,
                    "tao fee": None,
                    "signed": True,
                },
            )
            compose, sign, submit = found["asked"]
            self.assertEqual(compose[1]["call_params"], {"hotkey": "5Hot", "amount": 5})
            self.assertEqual(sign[1], {"call": "composed", "keypair": "cold", "era": {"period": 128}})
            waits = {"wait_for_inclusion": True, "wait_for_finalization": False}
            self.assertEqual(submit[1], {"extrinsic": "signed", **waits})
            _, nonce, sign, submit = found["with the hotkey"]
            self.assertEqual((nonce, sign[1]["nonce"]), (["nonce", "hot"], 41))
            self.assertNotIn("era", sign[1])
            self.assertEqual((found["not waiting"]["fee"], found["price"]), (99, 99))
            response, name, receipt, raised = found["failed"]
            self.assertEqual((response["success"], name, receipt), (False, "NotEnough", True))
            self.assertIn("NotEnough", raised)
            response, text, last = found["refused"]
            self.assertEqual(
                (response["success"], response["signed"], text), (False, True, "Invalid Transaction")
            )
            self.assertIn("'sign_with' must be either", found["unknown key"])
            self.assertIn("ValueError: Call SubtensorModule.nothing not found", found["not found"])
            self.assertIn("KeyError: ", found["missing"])
        # Only the awaiting client counts its transactions itself, so only it has a number to forget.
        self.assertEqual(out["blocking"]["refused"][2][0], "submit")
        self.assertEqual(out["awaiting"]["refused"][2], ["forget the nonce", "cold"])

    def test_the_raw_client_hears_of_calls_that_bittensor_11_sent(self) -> None:
        """The awaiting raw client counts a key's transactions; one it did not send itself upsets that."""
        out = self.run_with_stub(self.HEAD + self.RAW + """
asyncio.run(awaited(lambda client: client.transfer(wallet, you, TAO(1))))
out["asked"] = a.substrate.asked
""")
        self.assertEqual(out["asked"], [["forget the nonce", "cold"]])

    def test_a_receipt_names_its_place_on_the_chain(self) -> None:
        out = self.run_with_stub(self.HEAD + """
import copy
def place(client): return client.transfer(wallet, you, TAO(1)).extrinsic_receipt.get_extrinsic_identifier()
async def place_later(client):
    receipt = (await client.transfer(wallet, you, TAO(1))).extrinsic_receipt
    return [await receipt.get_extrinsic_identifier(), await receipt.extrinsic_idx, receipt.block_number]
out["places"] = [place(s), asyncio.run(awaited(place_later))]
receipt = s.transfer(wallet, you, TAO(1)).extrinsic_receipt
out["fields"] = [receipt.block_number, receipt.extrinsic_idx, receipt.is_success, copy.copy(receipt).block_number]
out["nothing"] = error(lambda: receipt.nothing)
""")
        self.assertEqual(out["places"], ["77-3", ["77-3", 3, 77]])
        self.assertEqual(out["fields"], [77, 3, True, 77])
        self.assertIn("AttributeError", out["nothing"])

    def test_a_call_that_fails_in_its_block_has_bittensor_10s_words(self) -> None:
        out = self.run_with_stub(self.HEAD + """
CAUSES = {
    "token": ({"Token": "BelowMinimum"}, {"type": "System", "name": "BelowMinimum", "docs": "Too little."}),
    "origin": ("BadOrigin", {"type": "System", "name": "BadOrigin", "docs": "Not allowed to."}),
    "lookup": ({"CannotLookup": None}, {"type": "System", "name": "CannotLookup", "docs": "Who?"}),
    "sum": ({"Arithmetic": "Underflow"}, {"type": "System", "name": "Arithmetic", "docs": "Below zero."}),
    "module": ({"Module": {"index": 7, "error": "0x02"}}, {"type": "Module", "name": "NotEnough", "docs": ["No."]}),
}
for side, run in SIDES.items():
    for name, Rpc.failing in CAUSES.items():
        r = run(lambda client: client.transfer(wallet, you, TAO(1)))
        told = r.extrinsic_receipt.error_message
        told = asyncio.run(told) if side == "awaiting" else told
        raising = lambda: run(lambda client: client.transfer(wallet, you, TAO(1), raise_error=True))
        out[f"{name}, {side}"] = [r.success, r.error, told == r.error, r.message, error(raising)]
""")
        v10 = {
            "token": {"type": "System", "name": "Token", "docs": "BelowMinimum"},
            "origin": {"type": "System", "name": "BadOrigin", "docs": "Bad origin"},
            "lookup": {"type": "System", "name": "CannotLookup", "docs": "Cannot lookup"},
            "sum": {
                "type": "System",
                "name": "Arithmetic",
                "docs": "Below zero.",
            },  # bittensor 10 says nothing here
            "module": {"type": "Module", "name": "NotEnough", "docs": ["No."]},
        }
        for side in ("blocking", "awaiting"):
            for name, words in v10.items():
                success, found, same, _message, raised = out[f"{name}, {side}"]
                self.assertEqual((success, found, same), (False, words, True), f"{name}, {side}")
                self.assertIn(str(words["name"] if name == "module" else words), raised)
        self.assertEqual(
            out["token, blocking"][3],
            "Subtensor returned `Token(System)` error. This means: `BelowMinimum | Please consult "
            "https://docs.bittensor.com/subtensor-api/errors#token`.",
        )

    def test_the_type_registry_for_the_raw_client(self) -> None:
        out = self.run_with_stub("""
from bittensor_v10 import TYPE_REGISTRY
out["same"] = [TYPE_REGISTRY, bt.core.settings.TYPE_REGISTRY is TYPE_REGISTRY]
""")
        self.assertEqual(out["same"], [{"types": {"Balance": "u64"}}, True])


class GroupedClientTests(OnTheStub):
    """`SubtensorApi`: bittensor 10's client with its methods sorted into groups."""

    def test_every_group_has_bittensor_10s_methods(self) -> None:
        out = self.run_with_stub("""
out["same"] = bt.extras.subtensor_api.SubtensorApi is bt.extras.SubtensorApi is bt.SubtensorApi
groups = "chain commitments crowdloans delegates extrinsics metagraphs mev_shield neurons proxies queries staking subnets wallets"
api = bt.SubtensorApi("ws://node")
out["names"], out["neither"] = {}, []
for group in groups.split():
    names = bt._GROUPS[getattr(api, group)._group].split()
    out["names"][group] = len(names)
    for name in names:
        if name in bt._LEFT_OUT:
            if hasattr(getattr(api, group), name): out["neither"].append(name)
        elif getattr(getattr(api, group), name) != getattr(api.inner_subtensor, name): out["neither"].append(name)
""")
        self.assertTrue(out["same"])
        self.assertEqual(out["neither"], [])
        self.assertEqual(
            out["names"],
            {
                "chain": 21,
                "commitments": 12,
                "crowdloans": 14,
                "delegates": 7,
                "extrinsics": 55,
                "metagraphs": 3,
                "mev_shield": 3,
                "neurons": 6,
                "proxies": 18,
                "queries": 6,
                "staking": 41,
                "subnets": 53,
                "wallets": 36,
            },
        )

    def test_at_work(self) -> None:
        out = self.run_with_stub("""
api = bt.SubtensorApi(network="ws://node")
out["reads"] = [api.subnets.tempo(netuid=1), api.chain.get_current_block(), api.block, api.determine_block_hash(None)]
out["text"] = repr(api)
out["left out"] = [error(lambda: api.staking.add_stake), error(lambda: api.start_call), error(lambda: api.queries.tempo)]
out["parts"] = [hasattr(api, "tempo"), hasattr(api, "add_stake"), hasattr(api.extrinsics, "transfer")]
api.neurons = "mine"
out["settable"] = api.neurons
with bt.SubtensorApi("ws://node", legacy_methods=True) as old:
    out["legacy"] = [old.tempo(1), hasattr(old, "add_stake"), old.compose_call == old.inner_subtensor.compose_call]
out["nothing opened"] = [api.inner_subtensor._substrate, old.inner_subtensor._substrate, old.inner_subtensor._native]
old.substrate = "a stand-in"
out["raw"] = [old.substrate, old.inner_subtensor.substrate]
async def later():
    later = bt.SubtensorApi("ws://node", async_subtensor=True, legacy_methods=True)
    out["wrong"] = error(later.__enter__)
    async with later:
        return [await later.subnets.tempo(netuid=1), await later.block, await later.tempo(1), repr(later)]
out["awaiting"] = asyncio.run(later())
out["mock"] = repr(bt.SubtensorApi("ws://node", mock=True))
""")
        self.assertEqual(out["reads"], [360, 100, 100, None])
        self.assertEqual(out["text"], "<Network: ws://node, Chain: ws://node, Sync version>")
        added, start, elsewhere = out["left out"]
        self.assertIn("bittensor 11 has bittensor.AddStake; `subtensor.v11` is its client", added)
        self.assertIn("bittensor_v10 does not carry Subtensor.start_call over", start)
        self.assertEqual(elsewhere, "AttributeError: 'Queries' object has no attribute 'tempo'")
        self.assertEqual(out["parts"], [False, False, True])
        self.assertEqual(out["settable"], "mine")
        self.assertEqual(out["legacy"], [360, False, True])
        self.assertEqual(out["nothing opened"], [None, None, None])
        self.assertEqual(out["raw"], ["a stand-in", "a stand-in"])
        self.assertIn("cannot be used with sync context manager", out["wrong"])
        self.assertEqual(
            out["awaiting"], [360, 100, 360, "<Network: ws://node, Chain: ws://node, Async version>"]
        )
        self.assertEqual(out["mock"], "<Network: ws://node, Chain: Mock, Sync version>")


class ToolKnowsTheFileTests(OnTheStub):
    """What the tool says about the file is what the file does."""

    def test_the_lower_case_names_of_bittensor_9(self) -> None:
        # bittensor 9.12.2, utils/easy_imports.py: "Backwards compatibility with previous bittensor versions."
        old = {
            "async_subtensor": "AsyncSubtensor",
            "axon": "Axon",
            "config": "Config",
            "dendrite": "Dendrite",
            "keyfile": "Keyfile",
            "metagraph": "Metagraph",
            "subtensor": "Subtensor",
            "synapse": "Synapse",
            "wallet": "Wallet",
        }
        self.assertEqual(adapter.old_names(), old)
        for lower, name in old.items():
            self.assertEqual(adapter.resolve([lower]), adapter.resolve([name]))
        out = self.run_with_stub("""
from bittensor_v10 import metagraph
out["same"] = [bt.subtensor is bt.Subtensor, metagraph is bt.Metagraph, bt.wallet is bt.Wallet]
out["modules"] = [bt.core.subtensor.Subtensor is bt.Subtensor, bt.core.config.Config is bt.config]
""")
        self.assertEqual(out, {"same": [True] * 3, "modules": [True] * 2})

    def test_the_tool_knows_every_path_that_the_file_answers(self) -> None:
        paths = sorted(
            {
                f"{module}.{name}".partition(".")[2]
                for module, names in V10._modules.items()
                for name in ("", *names)
            }
        )
        paths = [path.rstrip(".") for path in paths if path.strip(".")]
        names = adapter.name_table()
        tails = {name: module.rpartition(".")[2] for name, module in names.items()}
        # `from bittensor.utils import balance` becomes `from bittensor_v10 import balance`.
        hidden = {*names, *adapter.old_names()}
        paths += [f"{t}.{n}" for n, t in tails.items() if t in adapter.modules() and t not in hidden]
        paths += [
            "Transfer",
            "nothing",
            "Balance.from_tao",
            "Balance.nothing",
            "logging.info",
            "NETWORKS.index",
        ]
        out = self.run_with_stub(f"""
for path in {paths!r}:
    found = bt
    try:
        for part in path.split("."):
            found = getattr(found, part)
        out[path] = "module" if isinstance(found, type(sys)) else "found"
    except AttributeError:
        out[path] = None
    except ImportError:  # in the network file, which is not there
        out[path] = "found"
""")
        self.assertGreater(len(out), 1000)
        ours = {path: adapter.resolve(path.split(".")) for path in out}
        ours = {
            path: found and ("module" if found.kind == "module" else "found") for path, found in ours.items()
        }
        out["Transfer"] = None  # handed on to the installed SDK, not the file's own
        # Without the network file nothing above looks inside its classes.
        for path, kind in (
            ("Tensor.serialize", "method"),
            ("Axon.attach", "method"),
            ("core.dendrite.Dendrite.query", "method"),
            ("Synapse.axon", "attribute"),
            ("Synapse.model_fields", "class"),  # pydantic's: the class is all that is known
            ("Axon.nothing", None),
        ):
            found = adapter.resolve(path.split("."))
            self.assertEqual(found and found.kind, kind, path)
        self.assertEqual({p: (ours[p], out[p]) for p in out if ours[p] != out[p]}, {})


if __name__ == "__main__":
    unittest.main()
