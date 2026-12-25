"""The plan of `migrate apply --adapter`: which files change and where the copies stand. Offline."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from auditor.files import load_repo
from auditor.migrate import adapter
from auditor.migrate.adopt import ALONE, SETUP, Adoption, plan_adoption
from auditor.migrate.scan import SourceScan, load_sdk, scan_loaded

SDK = load_sdk()
CORE, NET = adapter.text(adapter.CORE), adapter.text(adapter.NET)
PIN = "bittensor==10.5.0\n"
CHAIN = "import bittensor as bt\n\nprint(bt.Subtensor().metagraph(1))\n"  # one finding
SERVER = "import bittensor as bt\n\naxon = bt.Axon()\n"  # one finding, on a network class
QUIET = "import bittensor as bt\n\nprint(bt.Balance.from_tao(1))\n"  # none: 11 has it too
WALLET = "from bittensor_wallet import Keypair\n\nKeypair.create_from_uri('//Alice')\n"


def plan(files: dict[str, str]) -> Adoption:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        repo, known = load_repo(root), dict[str, SourceScan]()
        before = scan_loaded(SDK, repo, str(root), known)
        return plan_adoption(SDK, repo, before, known)


class PlanCase(unittest.TestCase):
    maxDiff = None

    def assertPlan(
        self, found: Adoption, copies: list[str], changed: list[str], rules: list[str] | None = None
    ) -> None:
        self.assertEqual([copy.path for copy in found.copies], copies)
        self.assertEqual([one.path for one in found.plans], changed)
        self.assertEqual(sorted(found.homes), changed)
        if rules is not None:
            self.assertEqual([finding.rule for finding in found.after.findings], rules)
        self.assertEqual(found.after.adapter.problems if found.after.adapter else (), ())
        self.assertLessEqual({*copies}, {*(found.after.adapter.files if found.after.adapter else ())})
        self.assertEqual(found.after.unparseable, ())


class PlanTests(PlanCase):
    def test_a_subnet_gets_one_copy(self) -> None:
        found = plan(
            {
                "requirements.txt": PIN,
                "template/__init__.py": "",
                "template/protocol.py": "import bittensor as bt\n\n\nclass Ping(bt.Synapse):\n    x: int = 0\n",
                "neurons/validator.py": "import bittensor as bt\n\nfrom template.protocol import Ping\n\n"
                "print(bt.Subtensor().metagraph(1), Ping)\n",
            }
        )
        self.assertPlan(
            found,
            ["template/bittensor_v10.py", "template/bittensor_v10_net.py"],
            ["neurons/validator.py", "template/protocol.py"],
            ["A-DEP-PIN"],
        )
        self.assertEqual(found.homes["neurons/validator.py"].module, "template.bittensor_v10")
        self.assertEqual([copy.text for copy in found.copies], [CORE, NET])
        self.assertEqual(sum(len(one.applied) for one in found.plans), 2)
        self.assertEqual(found.left, {})

    def test_a_script_called_setup_is_a_script(self) -> None:
        self.assertPlan(plan({"setup.py": CHAIN}), ["bittensor_v10.py"], ["setup.py"], [])

    def test_what_a_file_that_stays_uses_is_still_reported(self) -> None:
        # it is written for 11, at least in part, and nothing says whose the client is that it is given
        mixed = (
            "import bittensor as bt\n\nbt.SetWeights\n\n\ndef f(subtensor):\n    subtensor.metagraph(1).S\n"
        )
        found = plan({"pkg/__init__.py": "", "pkg/chain.py": CHAIN, "pkg/mixed.py": mixed})
        self.assertEqual([one.path for one in found.plans], ["pkg/chain.py"])
        self.assertEqual(
            [(finding.path, finding.line) for finding in found.after.findings],
            [("pkg/mixed.py", 7), ("pkg/mixed.py", 7)],
        )

    def test_no_copy_that_takes_no_finding_off(self) -> None:
        found = plan({"requirements.txt": PIN, "pkg/__init__.py": "", "pkg/units.py": QUIET})
        self.assertPlan(found, [], [], ["A-DEP-PIN"])
        self.assertEqual(found.left, {"pkg/units.py": ALONE})

    def test_an_unclear_access_needs_no_copy(self) -> None:
        # nothing says that it breaks
        unclear = "import bittensor as bt\n\n\ndef find(name):\n    return getattr(bt, name, None)\n"
        self.assertPlan(plan({"a.py": unclear}), [], [], ["U-DYNAMIC"])
        self.assertEqual(plan({"a.py": unclear}).left, {"a.py": ALONE})
        found = plan({"a.py": unclear, "b.py": CHAIN})
        self.assertPlan(found, ["bittensor_v10.py"], ["a.py", "b.py"], [])

    def test_a_file_without_a_finding_takes_the_copy_that_is_there_for_others(self) -> None:
        # a Balance of one kind given to a client of the other is what the change must not lead to
        found = plan({"pkg/__init__.py": "", "pkg/chain.py": CHAIN, "pkg/units.py": QUIET})
        self.assertPlan(found, ["pkg/bittensor_v10.py"], ["pkg/chain.py", "pkg/units.py"], [])
        self.assertEqual(found.left, {})

    def test_the_network_file_goes_where_its_names_are_used(self) -> None:
        files = {
            "a/__init__.py": "",
            "a/m.py": SERVER,
            "b/__init__.py": "",
            "b/m.py": CHAIN,
        }
        self.assertPlan(
            plan(files),
            ["a/bittensor_v10.py", "a/bittensor_v10_net.py", "b/bittensor_v10.py"],
            ["a/m.py", "b/m.py"],
            [],
        )
        # a file that has the SDK from another module may ask any copy for them
        files["b/n.py"] = "from .m import bt\n\n\ndef serve():\n    return bt.Axon()\n"
        self.assertEqual(
            [copy.path for copy in plan(files).copies],
            ["a/bittensor_v10.py", "a/bittensor_v10_net.py", "b/bittensor_v10.py", "b/bittensor_v10_net.py"],
        )

    def test_a_script_of_a_package_whose_start_is_not_known(self) -> None:
        # it finds a copy whether it is started as a file or with `python -m`, and so do the network classes
        started = "\n\nif __name__ == '__main__':\n    print(bt)\n"
        found = plan({"pkg/__init__.py": "", "pkg/run.py": SERVER + started, "notes.py": QUIET})
        self.assertPlan(
            found,
            ["bittensor_v10.py", "bittensor_v10_net.py", "pkg/bittensor_v10.py", "pkg/bittensor_v10_net.py"],
            ["notes.py", "pkg/run.py"],
            [],
        )
        self.assertEqual(found.homes["pkg/run.py"].whole("bt"), "import bittensor_v10 as bt")

    REPLACES = "from unittest.mock import patch\n\n{}\n\ndef test_it():\n    with patch('bittensor.logging.info'):\n        pass\n"

    def test_a_test_that_replaces_a_name_by_its_path(self) -> None:
        log = "import bittensor as bt\n\n\ndef say():\n    bt.logging.info('x')\n"
        files = {
            "pkg/__init__.py": "",
            "pkg/say.py": log,
            "tests/test_say.py": self.REPLACES.format("from pkg.say import say"),
            "tests/test_late.py": self.REPLACES.format("def f():\n    from pkg import say\n"),
            "tests/test_other.py": self.REPLACES.format("import json"),
            "tests/test_text.py": self.REPLACES.format(
                "import importlib\nsay = importlib.import_module('pkg.say').say"
            ),
        }
        found = plan(files)
        self.assertEqual([copy.path for copy in found.copies], ["pkg/bittensor_v10.py"])
        self.assertEqual(
            [one.path for one in found.plans],
            ["pkg/say.py", "tests/test_late.py", "tests/test_say.py", "tests/test_text.py"],
        )
        self.assertIn(b"patch('pkg.bittensor_v10.logging.info')", found.plans[1].updated)
        self.assertEqual(
            [(finding.path, finding.rule) for finding in found.after.findings],
            [("tests/test_other.py", "B-UNKNOWN")],  # nothing says what it tests
        )
        # nor is a copy made for a path alone, or a path changed where the code stays as it is
        alone = {"tests/test_say.py": self.REPLACES.format("import json")}
        self.assertEqual((plan(alone).copies, plan(alone).plans), ((), ()))
        ahead = "import bittensor as bt\n\n\ndef new(c):\n    bt.Client().subnets.metagraph(1)\n"
        mixed = {
            **files,
            "tests/test_say.py": self.REPLACES.format("from pkg.say import say\nimport ahead"),
            "ahead.py": ahead,
        }
        self.assertNotIn("tests/test_say.py", [one.path for one in plan(mixed).plans])

    def test_what_is_no_candidate_is_left_with_the_reason(self) -> None:
        found = plan(
            {
                "pkg/__init__.py": "",
                "pkg/chain.py": CHAIN,
                "pkg/new.py": "import bittensor as bt\n\nbt.SetWeights\nbt.logging\n",
                "pkg/star.py": "from bittensor import *\n",
                "setup.py": "from setuptools import setup\n\nimport bittensor as bt\n\nbt.logging.info('x')\n",
                "pkg/none.py": "import json\n\nprint(json)\n",
            }
        )
        self.assertEqual([one.path for one in found.plans], ["pkg/chain.py"])
        self.assertEqual(sorted(found.left), ["pkg/new.py", "pkg/star.py", "setup.py"])
        self.assertIn("SetWeights (line 3)", found.left["pkg/new.py"])
        self.assertEqual(found.left["setup.py"], SETUP)
        self.assertEqual(
            sorted((finding.path, finding.rule) for finding in found.after.findings),
            [("pkg/new.py", "B-LOG-CONFIG"), ("pkg/star.py", "U-DYNAMIC"), ("setup.py", "A-LOG-CALL")],
        )


class WrittenFor11Tests(PlanCase):
    """In a program that was moved to bittensor 11, a file must not get a client of the old kind."""

    READ = (
        "import bittensor as bt\n\n\ndef read(client):\n    return client.subnets.metagraph(1), bt.Balance\n"
    )
    OPEN = "import bittensor as bt\n\nfrom .read import read\n\nwith bt.Subtensor() as c:\n    read(c)\n"
    ALONE = "import bittensor as bt\n\nwith bt.Subtensor() as c:\n    print(c.finalized_block, run(c))\n"
    PACKAGE = {"pkg/__init__.py": ""}

    def test_a_program_that_uses_its_client_as_in_11_takes_no_adapter(self) -> None:
        # open.py has no finding, and with a client of the adapter it would hand read.py the wrong one
        files = {**self.PACKAGE, "pkg/read.py": self.READ, "pkg/open.py": self.OPEN, "pkg/keys.py": WALLET}
        files["pkg/__main__.py"] = "from . import keys, open\n"
        found = plan(files)
        self.assertPlan(found, [], [], ["B-WALLET"])
        self.assertEqual(sorted(found.left), ["pkg/keys.py", "pkg/open.py", "pkg/read.py"])
        self.assertIn(
            "written for bittensor 11 already: pkg/read.py uses subnets.metagraph (line 5)",
            found.left["pkg/open.py"],
        )
        self.assertEqual(found.left["pkg/keys.py"], found.left["pkg/open.py"])

    def test_files_that_nothing_connects_follow_the_others(self) -> None:
        # what the client is used for in open.py cannot be seen
        files = {"keys.py": WALLET, "open.py": self.ALONE.replace("c.finalized_block, ", "")}
        self.assertEqual([one.path for one in plan(files).plans], ["keys.py", "open.py"])
        self.assertPlan(plan({**files, "read.py": self.READ}), [], [], ["B-WALLET"])
        # for 10 as many as for 11: nothing is decided
        found = plan({**files, "read.py": self.READ, "chain.py": CHAIN})
        self.assertEqual([one.path for one in found.plans], ["chain.py", "keys.py", "open.py"])

    def test_requirements_decide_where_the_code_does_not(self) -> None:
        files = {"keys.py": WALLET, "open.py": self.ALONE.replace("c.finalized_block, ", "")}
        for pin, changed in (("==11.3.7", []), (">=11.0", []), ("", [*files]), ("==10.5.0", [*files])):
            with self.subTest(pin):
                found = plan({**files, "requirements.txt": f"bittensor{pin}\n"})
                self.assertEqual([one.path for one in found.plans], changed)
        found = plan({**files, "requirements.txt": "bittensor==11.3.7\n"})
        self.assertIn("requirements.txt asks for bittensor==11.3.7", found.left["open.py"])

    def test_a_requirement_that_was_changed_before_the_code(self) -> None:
        files = {"requirements.txt": "bittensor>=11.3.16,<11.4\n", "chain.py": CHAIN, "units.py": QUIET}
        self.assertEqual([one.path for one in plan(files).plans], ["chain.py", "units.py"])

    def test_a_program_for_10_with_a_function_for_11(self) -> None:
        old = "import bittensor as bt\n\nfrom . import {}\n\nbt.Subtensor().get_current_block()\n"
        files = {**self.PACKAGE, "pkg/read.py": self.READ, "pkg/units.py": QUIET}
        files |= {"pkg/a.py": old.format("read"), "pkg/b.py": old.format("a, units")}
        found = plan(files)
        self.assertEqual([one.path for one in found.plans], ["pkg/a.py", "pkg/b.py", "pkg/units.py"])
        self.assertIn("it uses subnets.metagraph (line 5)", found.left["pkg/read.py"])

    def test_as_many_files_for_10_as_for_11(self) -> None:
        old = "import bittensor as bt\n\nfrom .read import read\n\nbt.Subtensor().get_current_block()\n"
        files = {**self.PACKAGE, "pkg/read.py": self.READ, "pkg/a.py": old}
        for pin, changed in (("==11.3.7", []), ("==10.5.0", ["pkg/a.py"]), ("", ["pkg/a.py"])):
            with self.subTest(pin):
                found = plan({**files, "requirements.txt": f"bittensor{pin}\n"})
                self.assertEqual([one.path for one in found.plans if one.path.endswith(".py")], changed)

    def test_code_that_takes_the_adapter_is_written_for_10(self) -> None:
        # though it asks for 11, and uses the adapter's way to bittensor 11's client
        swapped = CHAIN.replace("import bittensor as bt", "import bittensor_v10 as bt")
        files = {
            "requirements.txt": "bittensor>=11.3.16,<11.4\nnumpy>=2.0.1,<3.0.0\n",
            "bittensor_v10.py": CORE,
            "chain.py": swapped + "bt.Subtensor().v11.subnets.metagraph(1)\n",
        }
        self.assertPlan(plan({**files, "units.py": QUIET}), [], ["units.py"], [])

    def test_each_service_is_decided_by_itself(self) -> None:
        found = plan(
            {
                "new/requirements.txt": "bittensor==11.3.7\n",
                "new/read.py": self.READ,
                "new/keys.py": WALLET,
                "old/requirements.txt": PIN,
                "old/chain.py": CHAIN,
                "old/keys.py": WALLET,
            }
        )
        self.assertEqual([one.path for one in found.plans], ["old/chain.py", "old/keys.py"])
        self.assertIn("new/read.py uses subnets.metagraph", found.left["new/keys.py"])


class WalletTests(PlanCase):
    """The adapter imports bittensor, so it may only go where that is installed."""

    MINER = {"miner/requirements.txt": PIN, "miner/m.py": CHAIN, "miner/w.py": WALLET}

    def test_a_service_with_bittensor(self) -> None:
        self.assertPlan(plan(self.MINER), ["miner/bittensor_v10.py"], ["miner/m.py", "miner/w.py"])

    def test_a_service_that_installs_only_the_wallet_package(self) -> None:
        found = plan(
            {**self.MINER, "executor/requirements.txt": "bittensor-wallet==3.1.0\n", "executor/w.py": WALLET}
        )
        self.assertPlan(found, ["miner/bittensor_v10.py"], ["miner/m.py", "miner/w.py"], ["A-DEP-PIN"])
        self.assertEqual(found.left, {})  # there is nothing to migrate in it

    def test_code_that_such_a_service_may_load(self) -> None:
        found = plan(
            {
                **self.MINER,
                "executor/pyproject.toml": '[project]\nname = "e"\ndependencies = ["bittensor-wallet==3.1.0"]\n',
                "shared/pyproject.toml": '[project]\nname = "shared"\ndependencies = []\n',
                "shared/shared/w.py": WALLET,
                "shared/shared/m.py": CHAIN,
            }
        )
        self.assertEqual(
            [one.path for one in found.plans], ["miner/m.py", "miner/w.py", "shared/shared/m.py"]
        )
        self.assertIn("executor/pyproject.toml", found.left["shared/shared/w.py"])
        self.assertIn("without bittensor", found.left["shared/shared/w.py"])
        self.assertIn(("shared/shared/w.py", "B-WALLET"), [(f.path, f.rule) for f in found.after.findings])

    def test_a_repository_without_bittensor(self) -> None:
        for declared in ({}, {"requirements.txt": "bittensor-wallet\n"}):
            self.assertPlan(plan({**declared, "w.py": WALLET}), [], [], [])


class ExistingTests(PlanCase):
    def test_a_copy_that_is_there_is_used(self) -> None:
        swapped = CHAIN.replace("import bittensor as bt", "from . import bittensor_v10 as bt")
        found = plan(
            {"pkg/__init__.py": "", "pkg/bittensor_v10.py": CORE, "pkg/a.py": swapped, "pkg/b.py": CHAIN}
        )
        self.assertPlan(found, [], ["pkg/b.py"], [])
        self.assertEqual(found.homes["pkg/b.py"].module, ".bittensor_v10")  # as the file beside it does

    def test_an_edited_copy_is_put_back(self) -> None:
        found = plan({"pkg/__init__.py": "", "pkg/bittensor_v10.py": CORE + "x = 1\n", "pkg/b.py": CHAIN})
        self.assertPlan(found, ["pkg/bittensor_v10.py"], ["pkg/b.py"], [])
        self.assertEqual([copy.restored for copy in found.copies], [True])

    def test_the_network_file_comes_later(self) -> None:
        swapped = SERVER.replace("import bittensor as bt", "from pkg import bittensor_v10 as bt")
        found = plan({"pkg/__init__.py": "", "pkg/bittensor_v10.py": CORE, "run.py": swapped})
        self.assertPlan(found, ["pkg/bittensor_v10_net.py"], [], [])
        self.assertEqual([copy.restored for copy in found.copies], [False])

    def test_an_import_that_finds_no_copy_gets_one(self) -> None:
        use = "\n\nbt.Subtensor()\n"
        for path, statement, folder in (
            ("pkg/sub/m.py", "from . import bittensor_v10 as bt", "pkg/sub/"),
            ("pkg/sub/m.py", "from .. import bittensor_v10 as bt", "pkg/"),
            ("pkg/sub/m.py", "from ..bittensor_v10 import logging as bt", "pkg/"),
            ("pkg/sub/m.py", "import bittensor_v10 as bt", ""),  # the folder that pkg is found in
            ("run/m.py", "import bittensor_v10 as bt", "run/"),  # a script's own
            ("run/m.py", "from pkg.sub import bittensor_v10 as bt", "pkg/sub/"),
            ("run/m.py", "from bittensor_v10 import Subtensor as bt", "run/"),
        ):
            with self.subTest(path=path, statement=statement):
                files = {"pkg/__init__.py": "", "pkg/sub/__init__.py": "", "pkg/sub/o.py": ""}
                found = plan({**files, path: statement + use})
                self.assertPlan(found, [f"{folder}bittensor_v10.py"], [])

    def test_an_import_whose_folder_is_not_clear_gets_none(self) -> None:
        files = {
            "a/pkg/__init__.py": "",
            "b/pkg/__init__.py": "",
            "m.py": "from pkg import bittensor_v10 as bt\n",
        }
        found = plan(files)
        self.assertEqual(found.copies, ())
        self.assertIn("finds no bittensor_v10.py", found.after.adapter.problems[0].message)
        gone = plan({"m.py": "from nowhere import bittensor_v10 as bt\n"})
        self.assertEqual((gone.copies, len(gone.after.adapter.problems)), ((), 1))

    def test_another_module_with_the_name(self) -> None:
        found = plan({"pkg/__init__.py": "", "pkg/bittensor_v10.py": "x = 1\n", "pkg/b.py": CHAIN})
        self.assertEqual(found.copies, ())
        self.assertIn("another module", found.left["pkg/b.py"])


if __name__ == "__main__":
    unittest.main()
