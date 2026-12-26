"""The scan, verify and the audit in a repository that carries the adapter. Offline."""

from __future__ import annotations

import json
import tempfile
import tomllib
import unittest
from pathlib import Path

from auditor.audit import run_audit
from auditor.migrate import adapter
from auditor.model import AuditError
from auditor.migrate.apply import apply_repo
from auditor.migrate.report import apply_to_markdown, to_dict, to_markdown, verify_to_dict, verify_to_markdown
from auditor.migrate.rules import RULES
from auditor.migrate.scan import DEP_SPEC, ScanResult, scan_repo
from auditor.migrate.tasks import build_tasks
from auditor.migrate.verify import VerifyResult, verify_repo

CORE, NET = adapter.data(adapter.CORE), adapter.data(adapter.NET)
PINS = "bittensor>=11.3.16,<11.4\nnumpy\naiohttp\nfastapi\nuvicorn\n"


def write(root: Path, files: dict[str, str | bytes]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


def scan(files: dict[str, str | bytes]) -> ScanResult:
    with tempfile.TemporaryDirectory() as tmp:
        write(Path(tmp), files)
        return scan_repo(Path(tmp))


def verify(files: dict[str, str | bytes], before: dict[str, str | bytes] | None = None) -> VerifyResult:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root / "now", files)
        write(root / "before", before or {})
        (root / "before").mkdir(exist_ok=True)
        return verify_repo(root / "now", baseline=root / "before" if before is not None else None)


def flat(code: str, **more: str | bytes) -> dict[str, str | bytes]:
    """A script next to the adapter, which it imports as `bt`."""
    return {"miner.py": f"import bittensor_v10 as bt\n{code}", adapter.CORE: CORE, **more}


def found(result: ScanResult) -> list[tuple[str, int, str | None]]:
    return [(finding.rule, finding.line, finding.v11_ref) for finding in result.findings]


def problems(result: ScanResult) -> list[tuple[str, int]]:
    assert result.adapter is not None
    return [(item.path, item.line) for item in result.adapter.problems]


class ScanTests(unittest.TestCase):
    def test_code_that_only_uses_what_the_adapter_carries_has_no_finding(self) -> None:
        result = scan(
            flat(
                'sub = bt.Subtensor("finney")\n'
                'bt.logging.success("a", prefix="b")\n'
                "logger = bt.logging\n"
                'getattr(logger, "info")("x")\n'
                "graph = sub.metagraph(1)\n"
                "print(sub.get_current_block(), graph.hotkeys, graph.S, graph.block.item())\n"
                "bt.utils.balance.Balance.from_tao(1)\n"
                "utils = bt.utils\n"
                "utils.weight_utils.process_weights(1, 2, 3)\n"
                "sub.substrate.query('System', 'Account')\n"
            )
        )
        self.assertEqual(found(result), [])
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.adapter.files, (adapter.CORE,))
        self.assertEqual(result.adapter.importers, ("miner.py",))
        self.assertEqual(result.adapter.problems, ())

    def test_payments_are_carried_and_staking_is_not(self) -> None:
        result = scan(
            flat(
                "sub = bt.Subtensor()\n"
                "sub.transfer(wallet, destination_ss58=you, amount=bt.Balance.from_tao(1))\n"
                "sub.burned_register(wallet, 1)\n"
                "call = sub.compose_call('SubtensorModule', 'burn_alpha', {})\n"
                "sub.sign_and_send_extrinsic(call, wallet, sign_with='hotkey')\n"
                "sub.add_stake(wallet, netuid=1, hotkey_ss58=hot, amount=amount)\n"
            )
        )
        self.assertEqual(found(result), [("B-SUBTENSOR", 7, "bittensor.AddStake")])

    def test_the_grouped_client(self) -> None:
        result = scan(
            flat(
                "api = bt.SubtensorApi('finney')\n"
                "api.queries.query_subtensor('Owner', [hot])\n"
                "print(api.block, api.is_async, api.network, api.inner_subtensor.tempo(1), api.neurons.neurons(1))\n"
                "api.staking.add_stake(wallet, netuid=1, hotkey_ss58=hot, amount=amount)\n"
                "api.start_call(wallet, 1)\n"
                "class Miner:\n"
                "    def __init__(self):\n"
                "        self.chain = bt.extras.subtensor_api.SubtensorApi(async_subtensor=True)\n"
                "    async def pay(self):\n"
                "        await self.chain.extrinsics.transfer(wallet, you, amount)\n"
                "        await self.chain.staking.add_stake(wallet, netuid=1, hotkey_ss58=hot, amount=amount)\n"
            )
        )
        self.assertEqual(
            found(result),
            [
                ("B-SUBTENSOR", 5, "bittensor.AddStake"),
                ("B-SUBTENSOR", 6, "bittensor.StartCall"),
                ("B-SUBTENSOR", 12, "bittensor.AddStake"),
            ],
        )
        # Without the adapter the class is gone, and that says it all.
        plain = scan({"m.py": "import bittensor as bt\napi = bt.SubtensorApi()\napi.staking.add_stake(wallet)\n"})
        self.assertEqual([finding.line for finding in plain.findings], [2])

    def test_every_form_of_the_import(self) -> None:
        use = {"bt": "bt.Subtensor().get_current_block()", "Subtensor": "Subtensor().get_current_block()"}
        for line, name in (
            ("from pkg import bittensor_v10 as bt", "bt"),
            ("from . import bittensor_v10 as bt", "bt"),
            ("from .. pkg import bittensor_v10 as bt", "bt"),
            ("import pkg.bittensor_v10 as bt", "bt"),
            ("from pkg.bittensor_v10 import Subtensor", "Subtensor"),
            ("from .bittensor_v10 import Subtensor", "Subtensor"),
            ("from .bittensor_v10 import Subtensor as bt_sub, logging", None),
        ):
            with self.subTest(line):
                code = f"{line}\n{use.get(name, 'bt_sub().get_current_block(); logging.info(1)')}\n"
                result = scan({f"pkg/{adapter.CORE}": CORE, "pkg/__init__.py": "", "pkg/a.py": code})
                self.assertEqual((found(result), problems(result)), ([], []))
                self.assertEqual(result.adapter.importers, ("pkg/a.py",))

    def test_a_call_the_adapter_leaves_out_keeps_its_finding(self) -> None:
        code = (
            "class V:\n"
            "    def __init__(self):\n"
            "        self.sub = bt.Subtensor()\n"
            "    def pay(self):\n"
            "        self.sub.add_stake(w, 1, h, 1)\n"
            "        bt.ProxyType()\n"
        )
        after = scan(flat(code))
        before = scan({"miner.py": f"import bittensor as bt\n{code}"})
        self.assertEqual(found(after), [("B-SUBTENSOR", 6, "bittensor.AddStake"), ("B-UNKNOWN", 7, "bittensor.AddProxy")])
        # word for word the finding of the code before, or verify would call it introduced
        messages = {finding.message for finding in before.findings}
        self.assertLessEqual({finding.message for finding in after.findings}, messages)

    def test_an_import_of_a_name_the_adapter_leaves_out(self) -> None:
        code = "from bittensor_v10 import Subtensor, ProxyType\n"
        self.assertEqual(found(scan({"a.py": code, adapter.CORE: CORE})), [("B-UNKNOWN", 1, "bittensor.AddProxy")])

    def test_objects_known_by_name_are_the_adapters(self) -> None:
        code = (
            "def run(subtensor, metagraph):\n"
            "    subtensor.get_current_block()\n"
            "    print(metagraph.S)\n"
            "    subtensor.add_stake(w, 1, h, 1)\n"
        )
        # one file imports the adapter, the other still bittensor itself: whose its objects are is not known
        result = scan(flat(code, **{"own.py": f"import bittensor\n{code}"}))
        self.assertEqual(
            [(finding.path, finding.line, finding.confidence) for finding in result.findings],
            [("miner.py", 5, "name"), *(("own.py", line, "name") for line in (3, 4, 5))],
        )

    def test_the_sdks_own_objects_are_still_checked(self) -> None:
        result = scan(
            {
                "a.py": "import bittensor as bt\nsub = bt.Subtensor()\nsub.get_current_block()\n",
                "b.py": "import bittensor_v10 as bt\nsub = bt.Subtensor()\nsub.v11.subnets.metagraph(1)\n"
                "sub.v11.get_current_block()\nsub.subnets.metagraph(1)\nbt.SetWeights(1, [0], [1.0])\n",
                adapter.CORE: CORE,
            }
        )
        self.assertEqual(
            [(finding.path, finding.rule, finding.line) for finding in result.findings],
            [("a.py", "A-BLOCK", 3), ("b.py", "A-BLOCK", 4), ("b.py", "B-SUBTENSOR", 5)],
        )
        self.assertIn("sub.v11.subnets", result.findings[2].suggestion)

    def test_the_lower_case_names_of_bittensor_9(self) -> None:
        code = "sub = bt.subtensor()\nsub.metagraph(1).S\nbt.axon(port=1)\nbt.metagraph(1).S\nbt.config(p).netuid\n"
        self.assertEqual(found(scan(flat(code, **{adapter.NET: NET}))), [])

    def test_what_the_adapters_classes_inherit_is_no_finding(self) -> None:
        code = (
            "bt.Synapse.model_fields\nbt.Synapse.model_construct()\nbt.Config.fromkeys([1])\nbt.ChainError.args\n"
            "bt.__file__\nbt.Balance.__name__\nbt.Subtensor.nothing\n"
        )
        self.assertEqual(found(scan(flat(code, **{adapter.NET: NET}))), [("B-UNKNOWN", 8, None)])

    def test_a_member_that_a_class_of_the_adapter_lacks_is_what_the_finding_names(self) -> None:
        code = (
            "bt.NeuronInfo._neuron_dict_to_namespace({})\n"
            "bt.NeuronInfo.nothing\n"
            "bt.Axon.nothing()\n"
            "bt.NeuronInfo.get_null_neuron()\n"
            "bt.Dendrite._get_endpoint_url\n"
            "bt.AsyncSubtensor._get_block_hash.cache_info()\n"
        )
        result = scan(flat(code, **{adapter.NET: NET}))
        self.assertEqual(
            [(finding.rule, finding.line, finding.message) for finding in result.findings],
            [
                (
                    "B-UNKNOWN",
                    2,
                    "bittensor_v10.NeuronInfo has no _neuron_dict_to_namespace, and bittensor 10.5.0's has "
                    "none either.",
                ),
                (
                    "B-UNKNOWN",
                    3,
                    "bittensor_v10.NeuronInfo has no nothing, and bittensor 10.5.0's has none either.",
                ),
                (
                    "B-UNKNOWN",
                    4,
                    "bittensor_v10.Axon has no nothing, and bittensor 10.5.0's has none either.",
                ),
                ("B-UNKNOWN", 7, "bittensor_v10.AsyncSubtensor._get_block_hash has no cache_info."),
            ],
        )

    def test_a_name_that_hides_what_bittensor_11_has_there(self) -> None:
        code = (
            "bt.metagraph.fetch(1, 2)\n"  # a module in 11.3, bittensor 10's class in the adapter
            "bt.settings.NETWORKS\n"
            "bt.balance(1)\n"
            "bt.balance.Balance.from_tao(1)\n"
            "bt.balance.nothing\n"
        )
        result = scan(flat(code))
        self.assertEqual(
            [(finding.rule, finding.line) for finding in result.findings],
            [("B-UNKNOWN", 2), ("B-SIGNATURE", 4), ("B-UNKNOWN", 6)],
        )
        self.assertIn("bittensor 10's", result.findings[0].message)

    def test_a_private_name_that_neither_has(self) -> None:
        (one,) = scan(flat("bt.Metagraph._apply_metagraph_info = print\n")).findings  # one of bittensor 9
        self.assertEqual(one.message, "bittensor_v10.Metagraph has no _apply_metagraph_info.")
        self.assertEqual(one.suggestion, RULES["B-UNKNOWN"].suggestion)

    def test_bittensor_11_members_of_the_adapters_own_objects(self) -> None:
        code = (
            "sub = bt.AsyncSubtensor()\n"
            "async def f():\n"
            "    graph = await sub.metagraph(1)\n"
            "    graph.validators\n"
            "    await sub.identity('x')\n"
            "    async with bt.AsyncSubtensor() as client:\n"
            "        await client.get_current_block()\n"
            "        await client.v11.block()\n"
            "        await client.v11.get_current_block()\n"
        )
        self.assertEqual(
            [(finding.rule, finding.line, finding.v11_ref) for finding in scan(flat(code)).findings],
            [
                ("B-METAGRAPH", 5, "bittensor.Metagraph.validators"),
                ("B-SUBTENSOR", 6, "bittensor.Client.identity"),
                ("B-SUBTENSOR", 10, "bittensor.Client.block"),
            ],
        )

    def test_a_property_that_is_called(self) -> None:
        # block is one in bittensor 10 as well, so the adapter does not settle it
        code = (
            "sub = bt.Subtensor()\n"
            "def e():\n"
            "    sub.block()\n"
            "def f(subtensor):\n"
            "    subtensor.block()\n"
            "    return sub.block, subtensor.block\n"
            "async def g(subtensor):\n"
            "    subtensor.block(), await sub.block()\n"  # it may be 11's, whose block is a method
            "def h():\n"
            "    return sub.block() if callable(sub.block) else sub.block\n"
        )
        after, before = scan(flat(code)), scan({"miner.py": f"import bittensor as bt\n{code}"})
        self.assertEqual(
            [(finding.rule, finding.line, finding.confidence) for finding in after.findings],
            [("B-SIGNATURE", 4, "certain"), ("B-SIGNATURE", 6, "name")],
        )
        self.assertEqual(
            [(f.rule, f.line, f.code) for f in after.findings],
            [(f.rule, f.line, f.code) for f in before.findings],
        )
        self.assertIn("bittensor_v10.Subtensor.block is a property", after.findings[0].message)
        self.assertEqual(after.findings[0].v11_ref, "bittensor.Subtensor.block")
        (own,) = scan(flat("def f():\n    bt.Subtensor().v11()\n")).findings  # which 11.3 has no name for
        self.assertEqual((own.rule, own.v11_ref), ("B-SIGNATURE", None))

    def test_names_chosen_at_run_time(self) -> None:
        for line, rules in (
            ("getattr(bt.logging, level)", []),
            ("getattr(bt.Balance, name)", []),
            ("getattr(bt, 'Subtensor')", []),
            ("hasattr(bt.utils, 'balance')", []),
            ("getattr(bt, name)", []),  # a note: see the next test
            ("getattr(bt.utils, name)", []),
            ("getattr(bt, 'ProxyType')", ["B-UNKNOWN"]),
            ("getattr(bt, 'ProxyType', None)", ["B-UNKNOWN"]),
            ("hasattr(bt, 'nonsense')", []),
        ):
            with self.subTest(line):
                self.assertEqual([finding.rule for finding in scan(flat(f"{line}\n")).findings], rules)

    def test_a_name_chosen_at_run_time_is_a_note(self) -> None:
        result = scan(flat("getattr(bt, name, None)\nsetattr(bt, name, 1)\ngetattr(bt.logging, name)\n"))
        self.assertEqual(found(result), [])
        asked, changed = (note for note in result.notes if note.kind == "name-at-run-time")
        self.assertEqual((asked.line, changed.line), (2, 3))
        self.assertIn("ProxyType", asked.message)
        self.assertNotIn(" Subtensor,", asked.message)
        self.assertIn("setattr() changes the adapter", changed.message)

    def test_the_adapter_reached_through_another_module(self) -> None:
        files = {
            f"pkg/{adapter.CORE}": CORE,
            "pkg/__init__.py": "",
            "pkg/sdk.py": "from . import bittensor_v10\nfrom . import bittensor_v10 as bt\n",
            "a.py": "from pkg.sdk import bittensor_v10 as bt\nbt.Subtensor().get_current_block()\nbt.ProxyType()\n",
            "b.py": "import pkg.bittensor_v10\npkg.bittensor_v10.logging.info(1)\npkg.bittensor_v10.ProxyType()\n",
        }
        result = scan(files)
        self.assertEqual(
            [(finding.path, finding.rule, finding.line) for finding in result.findings],
            [("a.py", "B-UNKNOWN", 3), ("b.py", "B-UNKNOWN", 3)],
        )
        self.assertEqual(problems(result), [])

    def test_the_adapter_file_is_not_scanned(self) -> None:
        result = scan(flat("", **{f"a/{adapter.CORE}": CORE, f"a/{adapter.NET}": NET}))
        self.assertEqual((found(result), result.files_scanned), ([], 1))
        self.assertEqual(result.adapter.files, (f"a/{adapter.CORE}", f"a/{adapter.NET}", adapter.CORE))
        self.assertEqual(result.adapter.problems, ())

    def test_a_module_of_the_same_name_that_is_not_the_adapter(self) -> None:
        result = scan({"miner.py": "import bittensor_v10 as bt\nbt.Subtensor()\n", adapter.CORE: "x = 1\n"})
        self.assertIsNone(result.adapter)
        self.assertEqual((found(result), result.files_scanned), ([], 2))


class PackageTests(unittest.TestCase):
    """`apply --adapter --package`: one requirement line in place of a copy."""

    CODE = "import bittensor as bt\n\nsub = bt.Subtensor()\nbt.logging.info(sub.get_current_block())\n"
    LINE = f"{adapter.PACKAGE} @ {adapter.PACKAGE_URL}"

    def folder(self, files: dict[str, str]) -> Path:
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        for name, text in files.items():
            path = Path(kept.name, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return Path(kept.name)

    def test_one_line_in_place_of_a_copy(self) -> None:
        test = "from unittest.mock import patch\nimport main\n\n@patch('bittensor.Subtensor')\ndef test_a(a): main\n"
        root = self.folder({
            "main.py": self.CODE, "deep/er/worker.py": self.CODE + "bt.Dendrite()\n", "tests/test_a.py": test,
            "requirements.txt": "bittensor==10.5.0\nrich\n",
        })
        done = apply_repo(root, adapter=True, package=True, write=True, force=True)
        self.assertEqual((done.remaining, done.problems, done.by_hand), ((), (), ()))
        for name in ("main.py", "deep/er/worker.py"):
            self.assertIn(self.CODE.replace("import bittensor as", "import bittensor_v10 as"), (root / name).read_text())
        self.assertIn("'bittensor_v10.Subtensor'", (root / "tests/test_a.py").read_text())
        self.assertEqual(
            (root / "requirements.txt").read_text(), f"bittensor{DEP_SPEC}\n{self.LINE}\nrich\n")
        self.assertEqual([*root.rglob("bittensor_v10*.py")], [])
        self.assertIn(adapter.PACKAGE, apply_to_markdown(done))
        # looked at again, it is whole, and there is nothing more to do
        checked = verify_repo(root)
        self.assertEqual((checked.scan.findings, checked.scan.adapter.problems, checked.scan.notes), ((), (), ()))
        again = apply_repo(root, adapter=True)
        self.assertEqual((again.changed, again.adapter.copies), ((), ()))

    def test_a_pyproject(self) -> None:
        text = '[project]\nname = "x"\nversion = "1"\ndependencies = [\n    "bittensor==10.5.0",\n]\n'
        root = self.folder({"main.py": self.CODE, "pyproject.toml": text})
        apply_repo(root, adapter=True, package=True, write=True, force=True)
        self.assertEqual(
            tomllib.loads((root / "pyproject.toml").read_text())["project"]["dependencies"],
            [f"bittensor{DEP_SPEC}", self.LINE],
        )
        hatch = text + '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        for more, by_hand in (("", 1), ("[tool.hatch.metadata]\nallow-direct-references = true\n", 0)):
            root = self.folder({"main.py": self.CODE, "pyproject.toml": hatch + more})
            done = apply_repo(root, adapter=True, package=True, write=True, force=True)
            self.assertEqual(len(done.by_hand), by_hand)
            self.assertEqual(self.LINE in (root / "pyproject.toml").read_text(), not by_hand)

    def test_places_that_are_left_hold_the_line_back_with_the_pin(self) -> None:
        root = self.folder({"main.py": self.CODE + "bt.nothing_like_this\n", "requirements.txt": "bittensor==10.5.0\n"})
        done = apply_repo(root, adapter=True, package=True, write=True, force=True)
        self.assertEqual((root / "requirements.txt").read_text(), "bittensor==10.5.0\n")
        self.assertEqual([one.needs[0].requirement for one in done.by_hand], [self.LINE])
        (root / "main.py").write_text((root / "main.py").read_text().replace("bt.nothing_like_this\n", ""))
        done = apply_repo(root, adapter=True, package=True, write=True, force=True)
        self.assertEqual((root / "requirements.txt").read_text(), f"bittensor{DEP_SPEC}\n{self.LINE}\n")
        self.assertEqual((done.remaining, done.problems), ((), ()))

    def test_another_commit_and_a_missing_line_are_problems(self) -> None:
        code = self.CODE.replace("import bittensor as", "import bittensor_v10 as")
        other = self.LINE.replace(adapter.PACKAGE_COMMIT, "0" * 40)
        for line, words in ((other, "names another"), ("", "finds no bittensor_v10.py")):
            root = self.folder({"main.py": code, "requirements.txt": f"bittensor{DEP_SPEC}\n{line}\n"})
            with self.subTest(line=line):
                self.assertIn(words, scan_repo(root).adapter.problems[0].message)
                self.assertNotEqual(verify_repo(root).exit_code, 0)

    def test_nothing_to_take_is_not_called_in_place(self) -> None:
        done = apply_repo(self.folder({"main.py": "x = 1\n"}), adapter=True, package=True)
        self.assertIn("Not needed", apply_to_markdown(done))

    def test_what_stands_in_the_way(self) -> None:
        copy = {"main.py": self.CODE, "bittensor_v10.py": adapter.text(adapter.CORE)}
        for files, words in ((copy, "holds the adapter already"), ({"a/bittensor_v10.py": "x = 1\n"}, "hides")):
            with self.subTest(words), self.assertRaisesRegex(AuditError, words):
                apply_repo(self.folder(files), adapter=True, package=True)
        with self.assertRaisesRegex(AuditError, "pass both"):
            apply_repo(self.folder({}), package=True)
        with self.assertRaisesRegex(AuditError, "keeps the version you have"):
            apply_repo(self.folder({}), adapter=True, package=True, keep_pins=True)

    def test_the_package_brings_what_the_two_files_need(self) -> None:
        told = tomllib.loads((adapter.HERE / "pyproject.toml").read_text(encoding="utf-8"))
        needed = {*adapter.REQUIRES[adapter.CORE].values(), *adapter.REQUIRES[adapter.NET].values()}
        needed |= {one for later in adapter.REQUIRES_LATER.values() for one in later.values()}
        self.assertEqual(set(told["project"]["dependencies"]), needed | {f"bittensor{DEP_SPEC}"})
        self.assertEqual([f"{one}.py" for one in told["tool"]["setuptools"]["py-modules"]], list(adapter.FILES))


class ProblemTests(unittest.TestCase):
    def test_an_edited_file(self) -> None:
        header = b"# Copyright of somebody else\n"
        for name, data in (("edited", CORE + b"\n"), ("shorter", CORE[:5000]), ("header", header + CORE)):
            with self.subTest(name):
                result = scan({"miner.py": "import bittensor_v10 as bt\n", adapter.CORE: data})
                self.assertEqual((problems(result), result.exit_code), ([(adapter.CORE, 1)], 1))
                self.assertIn("SHA-256", result.adapter.problems[0].message)

    def test_another_file_name(self) -> None:
        result = scan({"miner.py": "import compat as bt\nbt.Subtensor()\n", "compat.py": CORE})
        self.assertEqual(problems(result), [("compat.py", 1)])
        self.assertIn("another name", result.adapter.problems[0].message)

    def test_line_endings_of_a_checkout_are_no_edit(self) -> None:
        self.assertEqual(problems(scan(flat("", **{adapter.CORE: CORE.replace(b"\n", b"\r\n")}))), [])

    def test_an_import_that_finds_no_file(self) -> None:
        for files, where in (
            ({"miner.py": "import os\nimport bittensor_v10 as bt\n"}, [("miner.py", 2)]),
            ({"a/m.py": "from . import bittensor_v10\n", f"b/{adapter.CORE}": CORE}, [("a/m.py", 1)]),
            ({"a/m.py": "from .bittensor_v10 import Balance\n", adapter.CORE: CORE}, [("a/m.py", 1)]),
            ({"a/m.py": "from x.bittensor_v10 import Balance\n", f"b/{adapter.CORE}": CORE}, [("a/m.py", 1)]),
            ({"a/m.py": "from b.bittensor_v10 import Balance\n", f"src/b/{adapter.CORE}": CORE}, []),
            ({"a/m.py": "import bittensor_v10\n", f"b/{adapter.CORE}": CORE}, []),
        ):
            with self.subTest(files["a/m.py" if "a/m.py" in files else "miner.py"]):
                self.assertEqual(problems(scan(files)), where)

    def test_the_adapter_is_one_file_not_a_package(self) -> None:
        for line in ("from bittensor_v10.utils import balance", "import bittensor_v10.utils.balance as b"):
            with self.subTest(line):
                self.assertEqual(problems(scan({"m.py": f"{line}\n", adapter.CORE: CORE})), [("m.py", 1)])

    def test_the_network_classes_need_the_second_file(self) -> None:
        code = "axon = bt.Axon()\nclass Ping(bt.Synapse): pass\n"
        self.assertEqual(problems(scan(flat(code))), [("miner.py", 2)])
        self.assertEqual(problems(scan(flat(code, **{adapter.NET: NET}))), [])
        self.assertEqual(problems(scan(flat("bt.Subtensor()\n"))), [])

    def test_the_network_classes_under_the_names_of_bittensor_9(self) -> None:
        for use in ("bt.axon()\n", "bt.synapse\n", "from bittensor_v10 import dendrite\n"):
            with self.subTest(use=use):
                self.assertEqual(problems(scan(flat(use))), [("miner.py", 2)])
                self.assertEqual(problems(scan(flat(use, **{adapter.NET: NET}))), [])

    def test_packages_that_the_adapter_needs_and_nothing_declares(self) -> None:
        def undeclared(code: str, declared: str) -> list[str]:
            files = flat(code, **{adapter.NET: NET, "requirements.txt": f"bittensor==11.3.16\n{declared}"})
            notes = [note for note in scan(files).notes if note.kind == "undeclared-package"]
            return [note.message.split(" also installed ")[1].split(";")[0] for note in notes]

        self.assertEqual(undeclared("bt.Subtensor()\n", ""), ["numpy"])
        self.assertEqual(undeclared("bt.Subtensor()\n", "numpy\n"), [])
        self.assertEqual(undeclared("bt.Dendrite()\n", "numpy\n"), ["aiohttp", "fastapi", "uvicorn"])
        self.assertEqual(
            undeclared("bt.Subtensor().substrate.query('A', 'B')\n", "numpy\n"),
            ["async-substrate-interface (imported as async_substrate_interface)"],
        )
        for use in (  # calls that a subnet builds itself go through that package too
            "bt.Subtensor().compose_call('A', 'b', {})\n",
            "bt.Subtensor().sign_and_send_extrinsic(call, wallet)\n",
            "bt.Subtensor().get_extrinsic_fee(call, wallet.coldkeypub)\n",
            "async def pay(): await bt.AsyncSubtensor().validate_extrinsic_params('A', 'b', {})\n",
            "bt.SubtensorApi().compose_call('A', 'b', {})\n",
            "bt.SubtensorApi().inner_subtensor.substrate.close()\n",
        ):
            with self.subTest(use):
                self.assertEqual(
                    undeclared(use, "numpy\n"),
                    ["async-substrate-interface (imported as async_substrate_interface)"],
                )
        self.assertEqual(undeclared("bt.Subtensor().transfer(wallet, you, amount)\n", "numpy\n"), [])
        self.assertEqual(
            undeclared("bt.Tensor.serialize(1)\n", "numpy\naiohttp\nfastapi\nuvicorn\n"),
            ["msgpack-numpy-opentensor (imported as msgpack_numpy)"],
        )


class ReplacedNamesTests(unittest.TestCase):
    """Tests that replace a name in bittensor itself: on 11 the adapter has names of its own."""

    CODE = """import sys
monkeypatch.setattr("bittensor.Subtensor", fake)
patch("bittensor.logging.warning")
monkeypatch.setattr("bittensor.http_auth.sign", fake)
monkeypatch.setattr("bittensor_wallet.wallet.Wallet", fake)
saved = sys.modules.get("bittensor")
monkeypatch.setitem(sys.modules, "bittensor", fake)
sys.modules["bittensor"] = saved
"""

    def test_each_is_pointed_out(self) -> None:
        result = scan(flat("", **{"test_a.py": self.CODE}))
        self.assertEqual(found(result), [("B-UNKNOWN", 3, None)])
        self.assertIn(adapter.CORE, result.findings[0].suggestion)
        self.assertEqual(
            [(note.kind, note.line) for note in result.notes],
            [("replaced-name", 2), ("replaced-name", 5), ("stand-in", 7)],
        )
        self.assertIn("Subtensor", result.notes[0].message)
        self.assertEqual(result.exit_code, 1)

    def test_a_test_that_asks_for_the_installed_sdk(self) -> None:
        result = scan(flat("", **{"test_a.py": 'import pytest\nbt = pytest.importorskip("bittensor", reason="x")\n'}))
        self.assertEqual([(note.kind, note.line) for note in result.notes], [("installed-sdk", 2)])
        self.assertIn(adapter.CORE, result.notes[0].message)

    def test_other_ways_to_put_a_stand_in_in_place(self) -> None:
        for line in (
            "sys.modules['bittensor'] = None",
            "sys.modules.setdefault('bittensor', fake)",
            "patch.dict('sys.modules', {'bittensor': fake})",
            "patch.dict(sys.modules, bittensor=fake)",
            "sys.modules.update({'bittensor': fake})",
        ):
            with self.subTest(line):
                result = scan(flat("", **{"test_a.py": f"import sys\n{line}\n"}))
                self.assertEqual([note.kind for note in result.notes], ["stand-in"])
        for line in (
            "sys.modules.pop('bittensor', None)",
            "sys.modules['bittensor_wallet'] = fake",
            "x['bittensor'] = 1",
        ):
            with self.subTest(line):
                self.assertEqual(scan(flat("", **{"test_a.py": f"import sys\n{line}\n"})).notes, ())

    def test_nothing_is_said_without_the_adapter(self) -> None:
        result = scan({"test_a.py": self.CODE})
        self.assertEqual((found(result), result.notes), ([("B-UNKNOWN", 3, None)], ()))


PROTOCOL = """import bittensor as bt


class Ping(bt.Synapse):
    text: str = ""
"""
MINER = """import bittensor as bt

from protocol import Ping


def forward(synapse: Ping) -> Ping:
    return synapse


bt.Axon().attach(forward_fn=forward)
"""


class VerifyTests(unittest.TestCase):
    def test_a_protocol_that_stays_needs_no_generated_server(self) -> None:
        before = {"protocol.py": PROTOCOL, "miner.py": MINER}
        after = {
            path: text.replace("import bittensor as", "import bittensor_v10 as")
            for path, text in before.items()
        }
        copies = {adapter.CORE: CORE, adapter.NET: NET}
        result = verify({**after, **copies}, before)
        self.assertEqual((result.missing, result.exit_code), ((), 0))
        result = verify({"miner.py": after["miner.py"], "protocol.py": "class Ping: ...\n", **copies}, before)
        self.assertEqual(len(result.missing), 3)  # it is no Synapse any more, and nothing replaces it

    CODE = 'bt.logging.info("x")\nsub = bt.Subtensor()\nsub.get_current_block()\n'

    def test_the_swapped_import_passes(self) -> None:
        before = {
            "miner.py": f"import bittensor as bt\n{self.CODE}",
            "requirements.txt": "bittensor==10.5.0\n",
        }
        result = verify(flat(self.CODE, **{"requirements.txt": PINS}), before)
        self.assertEqual((result.exit_code, result.verdict), (0, "passed"))
        # the adapter brings bittensor 10's own logging along
        self.assertEqual(result.logging_status, "not required")

    def test_code_that_moved_on_to_standard_logging_still_needs_its_setup(self) -> None:
        before = {name: 'import bittensor as bt\nbt.logging.info("x")\n' for name in ("miner.py", "b.py")}
        moved = "import logging\nlogging.getLogger(__name__).info(1)\n"
        result = verify(flat('bt.logging.info("x")\n', **{"b.py": moved}), before)
        self.assertEqual((result.exit_code, result.logging_status), (1, "missing"))
        # one file that logs both ways needs it too
        partly = f"bt.logging.set_trace(True)\n{moved}"
        result = verify(flat(partly), {"miner.py": before["miner.py"]})
        self.assertEqual((result.exit_code, result.logging_status), (1, "missing"))

    def test_an_edited_adapter_fails(self) -> None:
        for before in (None, {}):
            result = verify({"m.py": "import bittensor_v10\n", adapter.CORE: CORE + b"x = 1\n"}, before)
            self.assertEqual(result.exit_code, 2)
        self.assertIn(f"`{adapter.CORE}:1`", verify_to_markdown(result))
        self.assertEqual(
            [item["path"] for item in verify_to_dict(result)["adapter"]["problems"]], [adapter.CORE]
        )

    def test_its_problems_are_tasks_to_fix_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), {"m.py": "import bittensor_v10 as bt\nbt.Axon()\n", adapter.CORE: CORE})
            tasks = build_tasks(Path(tmp)).tasks
        self.assertEqual([(task.phase, task.path, task.line) for task in tasks], [("fix", "m.py", 2)])

    def test_its_synapse_is_not_the_subnets_protocol(self) -> None:
        code = "class Ping(bt.Synapse):\n    x: int = 0\naxon = bt.Axon()\naxon.attach(forward_fn=f)\n"
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), flat(code, **{adapter.NET: NET, "requirements.txt": PINS}))
            self.assertEqual(build_tasks(Path(tmp)).tasks, ())
            planned = apply_repo(Path(tmp), scaffold=True)
        self.assertEqual((planned.scaffold.files, planned.scaffold.tasks), ((), ()))

    def test_a_service_still_on_bittensor_10_keeps_its_tasks(self) -> None:
        old = (
            "import bittensor as bt\nclass Ask(bt.Synapse):\n    x: int = 0\n"
            "def forward(synapse: Ask) -> Ask:\n    return synapse\n"
            "axon = bt.Axon()\naxon.attach(forward_fn=forward)\n"
        )
        new = (
            "class Ping(bt.Synapse):\n    x: int = 0\naxon = bt.Axon()\naxon.attach(forward_fn=f)\n"
            "bt.Dendrite()(axons=[], synapse=Ping())\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), flat(new, **{adapter.NET: NET, "old/serve.py": old, "requirements.txt": PINS}))
            tasks = build_tasks(Path(tmp)).tasks
        self.assertIn("forward", {task.kind for task in tasks})
        self.assertNotIn("miner.py", {task.path for task in tasks})


class ReportTests(unittest.TestCase):
    def test_the_scan_says_what_carries_the_code(self) -> None:
        result = scan(flat("bt.Subtensor()\n", **{"requirements.txt": PINS}))
        text = to_markdown(result)
        self.assertIn("## Adapter", text)
        self.assertIn("1 file imports `bittensor_v10`", text)
        self.assertEqual(
            to_dict(result)["adapter"], {"files": [adapter.CORE], "importers": ["miner.py"], "problems": []}
        )
        json.dumps(to_dict(result))

    def test_without_the_adapter_nothing_is_said(self) -> None:
        result = scan({"a.py": "import bittensor as bt\nbt.logging.info(1)\n"})
        self.assertIsNone(to_dict(result)["adapter"])
        self.assertNotIn("Adapter", to_markdown(result))


class AuditTests(unittest.TestCase):
    """The adapter is not the subnet's own code: it proves nothing about the subnet."""

    FILES = {"README.md": "# A subnet\n", "main.py": "import os\n"}

    def audit(self, files: dict[str, str | bytes]) -> list[tuple[str, str, float]]:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), files)
            return [(check.id, check.status, check.points) for check in run_audit(tmp).checks]

    def test_it_is_no_evidence(self) -> None:
        with_it = {**self.FILES, f"pkg/{adapter.CORE}": CORE, f"pkg/{adapter.NET}": NET}
        self.assertEqual(self.audit(with_it), self.audit(self.FILES))

    def test_an_edited_copy_is_audited_like_any_file(self) -> None:
        edited = CORE + b"\neval(input())\n"
        self.assertNotEqual(self.audit({**self.FILES, adapter.CORE: edited}), self.audit(self.FILES))


if __name__ == "__main__":
    unittest.main()
