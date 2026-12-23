"""Tests for the adapter file (auditor.migrate.adapter).

The adapter is proven against both real SDKs on a chain (examples/chain-proof).
These tests need neither: they read the file, and run it over a stub SDK.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auditor.migrate import adapter
from auditor.migrate.sdkindex import SdkIndex

V10, V11 = SdkIndex.load("10.5.0"), SdkIndex.load("11.3.16")
# Names that bittensor 10 itself took from packages the index does not cover.
ELSEWHERE = ("bittensor_wallet", "async_substrate_interface")
MOVE_FUNDS = (
    "transfer add_stake add_stake_multiple unstake unstake_all unstake_multiple move_stake swap_stake "
    "transfer_stake burned_register register register_subnet root_register set_children add_liquidity "
    "contribute_crowdloan create_crowdloan add_proxy proxy announce_coldkey_swap sign_and_send_extrinsic compose_call"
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
    is_success, error_message, total_fee_amount = True, None, 7
class RpcSubstrate:
    """Answers from a table and remembers what it was asked."""
    asked, hooks, refuse = [], True, False
    def __init__(self, url, **options): self.url, self.options = url, options
    async def connect(self): pass
    async def close(self): pass
    async def block_number(self): return 100
    async def block_hash(self, block=None): return "0x" + format(block or 100, "064x")
    async def query(self, module, item, params, block_hash):
        self.asked.append((module, item, params, block_hash))
        return {"Tempo": 360, "NetworksAdded": True}[item]
    async def compose(self, call): return call
    async def submit(self, call, keypair, **options):
        self.asked.append((call, keypair, options))
        if self.refuse:
            result = types.SimpleNamespace(success=False, message="refused by the chain", error=ChainError(), data={})
            return self._failed_submit(Refusal("no"), "address") if self.hooks else result
        return self._result_from_report(Report(), True)
    def _result_from_report(self, report, waited):
        return types.SimpleNamespace(success=True, message="", fee=types.SimpleNamespace(rao=7), data={})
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
                if ours is None or symbol.kind != "method" or name == "AsyncSubtensor":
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

    def test_nothing_that_moves_funds_is_carried(self) -> None:
        left_out = self._table("_LEFT_OUT")
        for name in MOVE_FUNDS:
            self.assertIn(name, left_out)
            self.assertIsNone(self.surface.resolve(surface_of(f"Subtensor.{name}")), name)

    def test_the_only_calls_it_can_compose_are_weights_axon_info_and_commitments(self) -> None:
        composed = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Tuple) and len(node.elts) == 3 and isinstance(node.elts[0], ast.Constant):
                if node.elts[0].value in ("SubtensorModule", "Commitments"):
                    composed |= {n.value for n in ast.walk(node.elts[1]) if isinstance(n, ast.Constant)}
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
            [sys.executable, "-I", "-"],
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
        self.assertIn("mev_protection cannot be used", out["shielded"])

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
out["left out"] = error(lambda: s.transfer)
out["left out, awaiting"] = error(lambda: a.transfer)
out["no successor"] = error(lambda: s.get_proxies)
out["never existed"] = error(lambda: s.no_such_method)
out["module"] = error(lambda: bt.no_such_name)
out["bittensor 11"] = bt.Transfer
out["numpy"] = error(lambda: bt.Metagraph(2, network="ws://node", sync=False))
out["substrate"] = error(lambda: s.substrate)
out["parts"] = [hasattr(s, "transfer"), callable(getattr(s, "tempo", None))]
""")
        self.assertIn("bittensor 11 has bittensor.Transfer", out["left out"])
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
                [sys.executable, "-I", "-"],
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

    def test_two_copies_share_one_set_of_classes(self) -> None:
        second = Path(self.folder.name, "pkg", "bittensor_v10.py")
        second.parent.mkdir()
        second.write_text(adapter.text(adapter.CORE), encoding="utf-8")
        out = self.run_with_stub("""
from pkg import bittensor_v10 as other
out["same"] = [bt.Subtensor is other.Subtensor, bt.Balance is other.Balance, bt.logging is other.logging]
from pkg.bittensor_v10 import Balance
out["equal"] = Balance.from_tao(1) == bt.Balance.from_tao(1)
""")
        self.assertEqual(out, {"same": [True, True, True], "equal": True})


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
