"""Import statements that take bittensor 10's names from the adapter instead: nothing else changes."""

from __future__ import annotations

import unittest
from dataclasses import replace
from unittest.mock import patch

from auditor.migrate.adapted import Copies
from auditor.migrate.placement import Home
from auditor.migrate.scan import Sdk, SourceScan, load_sdk, scan_source
from auditor.migrate.swap import NOTHING, Swap, carried, swap_imports

SDK = load_sdk()
TEMPLATE = Home("template", "template", 0, "own", "")
COPIES = Copies(
    ["template/bittensor_v10.py", "template/bittensor_v10_net.py"], ["pkg/m.py", "template/__init__.py"]
)


def swap(src: str | bytes, home: Home | None = TEMPLATE, copies: Copies = COPIES, called: str = "") -> Swap:
    data = src if isinstance(src, bytes) else src.encode()
    before = scan_source(SDK, "pkg/m.py", data.decode(errors="replace").removeprefix("\ufeff"), copies)
    return swap_imports(SDK, "pkg/m.py", data, home, copies, before, called)


class CarriedTests(unittest.TestCase):
    """The name under which the adapter has an object of bittensor 10."""

    def test_the_same_object_under_the_same_name(self) -> None:
        for path, name in {
            "bittensor": "",
            "bittensor.Subtensor": "Subtensor",
            "bittensor.core.subtensor.Subtensor": "Subtensor",
            "bittensor.logging": "logging",
            "bittensor.utils.btlogging.logging": "logging",
            "bittensor.utils.balance.Balance": "Balance",
            "bittensor.utils.networking": "networking",
            "bittensor.core.chain_data": "chain_data",
            "bittensor.core.errors.SubstrateRequestException": "SubstrateRequestException",
            "bittensor.Keypair": "Keypair",
            "bittensor.wallet": "wallet",  # bittensor 9's name for the class
            "bittensor.SubtensorApi": "SubtensorApi",
            "bittensor.extras.SubtensorApi": "SubtensorApi",
            "bittensor.extras.subtensor_api.SubtensorApi": "SubtensorApi",
            "bittensor.core.settings.TYPE_REGISTRY": "TYPE_REGISTRY",
            "bittensor.core.extrinsics.transfer.transfer_extrinsic": "transfer_extrinsic",
            "bittensor_wallet": "",
            "bittensor_wallet.Wallet": "Wallet",
            "bittensor_wallet.keypair.Keypair": "Keypair",
            "bittensor_wallet.errors.KeyFileError": "KeyFileError",
            "bittensor_wallet.bittensor_wallet": "",  # the native module, with the same classes
            "bittensor_wallet.utils.SS58_FORMAT": "SS58_FORMAT",
            "bittensor_wallet.mock.get_mock_wallet": "get_mock_wallet",
            "async_substrate_interface.errors.SubstrateRequestException": "SubstrateRequestException",
        }.items():
            with self.subTest(path=path):
                self.assertEqual(carried(SDK, path), name)

    def test_what_it_does_not_have_or_has_as_something_else(self) -> None:
        for path in (
            "bittensor.MockSubtensor",
            "bittensor.SetWeights",
            "bittensor.core.subtensor",  # the module; the adapter's name of that spelling is the class
            "bittensor.core.nothing",
            "bittensor_wallet.wallet",
            "bittensor_wallet.mock.MockWallet",
            "bittensor_wallet.utils.is_valid_ss58_address",  # accepts other chains' addresses, bittensor's does not
            "async_substrate_interface",
            "async_substrate_interface.SubstrateInterface",
            "numpy.Balance",
        ):
            with self.subTest(path=path):
                self.assertIsNone(carried(SDK, path))


class SwapCase(unittest.TestCase):
    maxDiff = None

    def assertSwapped(self, before: str, after: str, home: Home = TEMPLATE) -> Swap:
        result = swap(before, home)
        self.assertEqual((result.reason, result.plan.updated and result.plan.updated.decode()), ("", after))
        return result

    def assertLeft(
        self, src: str | bytes, words: str, home: Home = TEMPLATE, copies: Copies = COPIES
    ) -> None:
        result = swap(src, home, copies)
        self.assertIsNone(result.plan.updated)
        self.assertIn(words, result.reason)


class SwapTests(SwapCase):

    def test_the_whole_sdk(self) -> None:
        use = "\n\ndef f(netuid):\n    return bt.Subtensor().metagraph(netuid).S\n"
        self.assertSwapped("import bittensor as bt" + use, "from template import bittensor_v10 as bt" + use)
        use = use.replace("bt.", "bittensor.")
        self.assertSwapped("import bittensor" + use, "from template import bittensor_v10 as bittensor" + use)
        use = "\nx = bittensor.core.subtensor.Subtensor\n"
        self.assertSwapped(
            "import bittensor.core.subtensor" + use, "from template import bittensor_v10 as bittensor" + use
        )

    def test_the_place_of_the_adapter(self) -> None:
        for home, whole, names in (
            (Home("", "", 0, "own", ""), "import bittensor_v10 as bt", "from bittensor_v10 import Wallet"),
            (
                Home("pkg", ".", 0, "own", ""),
                "from . import bittensor_v10 as bt",
                "from .bittensor_v10 import Wallet",
            ),
        ):
            before = "import bittensor as bt\nfrom bittensor_wallet import Wallet\nw = Wallet()\n"
            copies = Copies([f"{home.folder}/bittensor_v10.py".strip("/")], ["pkg/m.py"])
            result = swap(before, home, copies)
            self.assertEqual(result.reason, "")
            self.assertEqual(result.plan.updated, f"{whole}\n{names}\nw = Wallet()\n".encode())

    def test_names_keep_their_layout(self) -> None:
        self.assertSwapped(
            "from bittensor import (\n    Subtensor,  # the chain\n    logging as log,\n)\n",
            "from template.bittensor_v10 import (\n    Subtensor,  # the chain\n    logging as log,\n)\n",
        )
        self.assertSwapped(
            "from   bittensor.utils.balance  import Balance   # noqa: F401\n",
            "from   template.bittensor_v10  import Balance   # noqa: F401\n",
        )
        self.assertSwapped(
            "from bittensor.core.errors import SubstrateRequestException\n"
            "from async_substrate_interface.errors import SubstrateRequestException\n",
            "from template.bittensor_v10 import SubstrateRequestException\n" * 2,
        )

    def test_a_module_of_the_sdk(self) -> None:
        self.assertSwapped(
            "import bittensor.utils.networking as net\nfrom bittensor.utils import networking\nnet.get_external_ip()\n",
            "from template.bittensor_v10 import networking as net\nfrom template.bittensor_v10 import networking\n"
            "net.get_external_ip()\n",
        )

    def test_what_the_sdk_only_imported_comes_from_where_it_is(self) -> None:
        self.assertSwapped(
            "from bittensor.core.axon import traceback, uvicorn\nuvicorn.run(traceback)\n",
            "import traceback\nimport uvicorn\nuvicorn.run(traceback)\n",
        )
        self.assertSwapped(
            "from bittensor.core.axon import Axon, FastAPI as Web, Signature\n",
            "from template.bittensor_v10 import Axon\nfrom fastapi import FastAPI as Web\nfrom inspect import Signature\n",
        )
        self.assertSwapped(
            "from bittensor.core.metagraph import np\n",
            "import numpy as np\n",
        )

    def test_the_wallet_package(self) -> None:
        use = "def f(w: bittensor_wallet.Wallet): ...\n"
        for statement in ("import bittensor_wallet\n", "from bittensor_wallet import bittensor_wallet\n"):
            self.assertSwapped(
                statement + use, "from template import bittensor_v10 as bittensor_wallet\n" + use
            )
            self.assertLeft(
                statement + use + "bittensor_wallet.mock.get_mock_wallet()\n", "none of the names"
            )

    def test_a_module_of_the_wallet_package_in_which_a_test_replaces_a_name(self) -> None:
        before, after = "import bittensor_wallet.wallet as w\n", "from template import bittensor_v10 as w\n"
        for use in (
            "monkeypatch.setattr(w, 'Wallet', fake)\n",
            "patch.object(w, 'Wallet')\n",
            "w.Wallet()\n",
        ):
            self.assertSwapped(before + use, after + use)
        for use in ("monkeypatch.setattr(w, 'other', fake)\n", "print(w, 'Wallet')\n", "w.other\n"):
            self.assertLeft(before + use, "none of the names")

    def test_names_that_the_adapter_lacks_stay(self) -> None:
        self.assertSwapped(
            "from bittensor import Subtensor, MockSubtensor, Balance as B  # sdk\n",
            "from template.bittensor_v10 import Subtensor, Balance as B\nfrom bittensor import MockSubtensor  # sdk\n",
        )
        self.assertSwapped(
            "try:\n    from bittensor.core import settings, subtensor\nexcept ImportError:\n    pass\n",
            "try:\n    from template.bittensor_v10 import settings\n    from bittensor.core import subtensor\n"
            "except ImportError:\n    pass\n",
        )
        self.assertLeft("from bittensor import MockSubtensor\n", "none of the names")
        self.assertLeft(
            "from bittensor import (\n    Subtensor,\n    MockSubtensor,  # for tests\n)\n", "comment"
        )

    def test_a_long_list_that_is_split(self) -> None:
        names = ["NeuronInfoLite", "SubnetHyperparameters", "MetagraphInfo", "DelegateInfo", "PrometheusInfo"]
        result = swap(f"from bittensor.core.chain_data import {', '.join(names)}, ProposalVoteData\n")
        self.assertEqual(result.reason, "")
        lines = result.plan.updated.decode().splitlines()
        self.assertEqual(lines[:2], ["from template.bittensor_v10 import (", "    NeuronInfoLite,"])
        self.assertEqual(lines[-1], "from bittensor.core.chain_data import ProposalVoteData")

    def test_several_modules_or_statements_in_one_line(self) -> None:
        self.assertSwapped(
            "import os, bittensor as bt, sys\nprint(os, bt.Wallet, sys)\n",
            "from template import bittensor_v10 as bt\nimport os, sys\nprint(os, bt.Wallet, sys)\n",
        )
        self.assertSwapped(
            "import os; import bittensor as bt; x = bt.Wallet\n",
            "import os; from template import bittensor_v10 as bt; x = bt.Wallet\n",
        )
        self.assertSwapped(
            "if True: from bittensor import Wallet, MockSubtensor\n",
            "if True: from template.bittensor_v10 import Wallet; from bittensor import MockSubtensor\n",
        )

    def test_imports_inside_blocks(self) -> None:
        self.assertSwapped(
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from bittensor import Metagraph\n\n"
            "def f():\n    import bittensor as bt\n    return bt.Wallet()\n",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from template.bittensor_v10 import Metagraph\n\n"
            "def f():\n    from template import bittensor_v10 as bt\n    return bt.Wallet()\n",
        )

    def test_line_ends_and_the_byte_order_mark_stay(self) -> None:
        before = "\ufeff# é\r\nfrom bittensor import Wallet, MockSubtensor\r\nx = 'ü'\r\n"
        result = swap(before)
        self.assertEqual(result.reason, "")
        self.assertEqual(
            result.plan.updated.decode(),
            "\ufeff# é\r\nfrom template.bittensor_v10 import Wallet\r\nfrom bittensor import MockSubtensor\r\nx = 'ü'\r\n",
        )
        self.assertLeft(b"import bittensor as bt\n# \xff\n", "UTF-8")

    def test_files_that_are_left(self) -> None:
        self.assertLeft("from bittensor import *\nimport bittensor as bt\n", "star import")
        self.assertLeft("import bittensor as bt\nbt.SetWeights\nbt.Wallet\n", "SetWeights (line 2)")
        self.assertLeft("import bittensor as bt\nif hasattr(bt, 'Client'): pass\n", "Client (line 2)")
        self.assertLeft(
            "from bittensor.http_auth import verify\nfrom bittensor import Wallet\n", "verify (line 1)"
        )
        self.assertLeft(
            "import bittensor as bt\ns = bt.Subtensor()\ns.execute(1)\n", "Subtensor.execute (line 3)"
        )
        self.assertLeft("import os\n", "none of the names")
        self.assertLeft("def (:\n", "parse")

    def test_a_name_of_11_that_the_adapter_hands_on(self) -> None:
        # a file for 10 with one function that was written for 11
        ahead = (
            "import bittensor as bt\n\n\n"
            "async def send(intent, wallet):\n"
            "    async with bt.Client('finney') as client:\n"
            "        return await client.execute(intent, wallet)\n\n\n"
        )
        behind = "def uid(key):\n    return bt.Subtensor().get_uid_for_hotkey_on_subnet(key, 1)\n"
        done = self.assertSwapped(
            ahead + behind,
            (ahead + behind).replace("import bittensor as bt", "from template import bittensor_v10 as bt"),
        )
        self.assertEqual([finding.rule for finding in done.plan.applied], ["B-SUBTENSOR"])
        self.assertEqual(done.after.findings, ())
        self.assertLeft(ahead, "Client (line 5)")  # nothing in it is for 10 only

    def test_a_file_that_may_choose_by_a_name_of_11_works_as_it_is(self) -> None:
        old = "    sub = bt.Subtensor()\n    print(sub.get_uid_for_hotkey_on_subnet('k', 1))\n"
        for new in (
            "if hasattr(bt, 'Client'):\n    print(bt.Client)\nelse:\n",
            "if CLIENT := getattr(bt, 'Client', None):\n    print(CLIENT)\nelse:\n",
            "try:\n    from bittensor import Client\nexcept ImportError:\n",
            "try:\n    print(bt.Client)\nexcept AttributeError:\n",
        ):
            with self.subTest(new):
                self.assertLeft(f"import bittensor as bt\n{new}{old}", "Client (line")

    def test_what_the_file_already_takes_from_the_adapter_stays(self) -> None:
        self.assertSwapped(
            "from template import bittensor_v10 as bt\nfrom bittensor_wallet import Wallet\n",
            "from template import bittensor_v10 as bt\nfrom template.bittensor_v10 import Wallet\n",
        )

    def test_what_was_broken_before_is_no_reason_to_leave_a_file(self) -> None:
        # the import hides it: neither release's class has the name, whose place says so before and after
        for name in ("_neuron_dict_to_namespace", "from_vec_u8"):
            for source in ("bittensor", "bittensor.core.chain_data"):
                with self.subTest(name=name, source=source):
                    self.assertSwapped(
                        f"from {source} import NeuronInfo\n\nx = NeuronInfo.{name}({{}})\n",
                        "from template.bittensor_v10 import NeuronInfo\n\n" f"x = NeuronInfo.{name}({{}})\n",
                    )
        plan = swap("from bittensor.core.chain_data import AxonInfo\n\nx = AxonInfo.from_vec_u8(b'')\n").plan
        self.assertEqual([(finding.rule, finding.line) for finding in plan.applied], [("B-MODULE", 1)])

    def test_a_finding_that_was_not_there(self) -> None:
        # none of the cases we know leads to one, so the scan of the changed file gets one added here
        def with_one_more(sdk: Sdk, rel: str, text: str, copies: Copies) -> SourceScan:
            known = scan_source(sdk, rel, "import bittensor as bt\n\nx = bt.Axon\n", copies).findings
            return replace(scan_source(sdk, rel, text, copies), findings=known)

        with patch("auditor.migrate.swap.scan_source", with_one_more):
            self.assertLeft(
                "import bittensor as bt\n\nx = bt.Subtensor\n",
                "line 3 would have a new finding: bittensor.Axon",
            )

    def test_the_findings_of_the_repository_as_it_is_now_are_what_goes(self) -> None:
        # a client known only by its name counts as bittensor's as long as no copy is there
        src = "import bittensor as bt\n\ndef f(subtensor):\n    return subtensor.metagraph(1)\n"
        now = scan_source(SDK, "pkg/m.py", src, Copies([], ["pkg/m.py"]))
        plan = swap_imports(SDK, "pkg/m.py", src.encode(), TEMPLATE, COPIES, now).plan
        self.assertEqual([(finding.rule, finding.line) for finding in plan.applied], [("B-SUBTENSOR", 4)])

    def test_no_copy_where_the_import_looks(self) -> None:
        self.assertLeft("import bittensor as bt\n", "finds no", copies=Copies([], ["pkg/m.py"]))

    def test_the_report_names_each_import(self) -> None:
        plan = swap("import bittensor as bt\nx = bt.Subtensor().get_uid_for_hotkey_on_subnet('k', 1)\n").plan
        self.assertEqual(
            [(c.line, c.old, c.new) for c in plan.changes],
            [(1, "import bittensor as bt", "from template import bittensor_v10 as bt")],
        )
        self.assertEqual([finding.rule for finding in plan.applied], ["B-SUBTENSOR"])


class ReplacedTests(SwapCase):
    """A test that replaces a name of bittensor by its path has to replace it in the adapter."""

    SOURCE = (
        "from unittest.mock import patch\n{}\n\n"
        "def test_it(monkeypatch):\n"
        "    with patch('bittensor.logging.warning') as é, patch(r\"bittensor.Subtensor.get_block_hash\"):\n"
        "        pass\n"
        "    monkeypatch.setattr('bittensor.subtensor', é, raising=False)\n"
        "    monkeypatch.delattr(\n        target='x', name='y')\n"
        "    monkeypatch.setattr('bittensor.http_auth.sign', 1)\n"  # bittensor 11's own
        "    monkeypatch.setattr('bittensor.utils.balance.Balance', 1)\n"  # one module of several with it
        "    monkeypatch.setattr('bittensor_wallet.wallet.Wallet', 1)\n"
        "    monkeypatch.setattr('bittensor.' 'Wallet', 1)\n"
        "    print('bittensor.Subtensor', patch('bittensor'))\n"
    )

    def expected(self, called: str) -> str:
        text = self.SOURCE.replace("bittensor_wallet.wallet.Wallet", f"{called}.Wallet")
        for path in ("logging.warning", "Subtensor.get_block_hash", "subtensor"):
            for quote in "'\"":
                text = text.replace(f"({quote}bittensor.{path}{quote}", f"({quote}{called}.{path}{quote}")
        text = text.replace(f'r"bittensor.Subtensor.get_block_hash', f'r"{called}.Subtensor.get_block_hash')
        return text.replace("print('" + called, "print('bittensor")

    def test_with_the_import(self) -> None:
        called = "template.bittensor_v10"
        done = swap(self.SOURCE.format("import bittensor as bt"), called=called)
        self.assertEqual(done.reason, "")
        self.assertEqual(
            done.plan.updated.decode(),
            self.expected(called).format("from template import bittensor_v10 as bt"),
        )
        self.assertEqual([change.line for change in done.plan.changes], [2, 5, 5, 7, 12])
        self.assertEqual(done.plan.changes[1].new, "'template.bittensor_v10.logging.warning'")
        self.assertIn(("B-UNKNOWN", 5), [(finding.rule, finding.line) for finding in done.plan.applied])
        self.assertEqual([note for note in done.after.notes if note.line in (5, 7)], [])

    def test_a_test_that_does_not_import_it(self) -> None:
        done = swap(self.SOURCE.format(""), home=None, called="bittensor_v10")
        self.assertEqual(
            (done.reason, done.plan.updated.decode()), ("", self.expected("bittensor_v10").format(""))
        )
        self.assertEqual(swap("import os\n", home=None, called="bittensor_v10").reason, NOTHING)

    def test_no_full_name_for_the_adapter(self) -> None:
        done = swap(self.SOURCE.format("import bittensor as bt"))
        self.assertEqual([change.line for change in done.plan.changes], [2])


class MoveTests(SwapCase):
    """The import may only work below a line that changes sys.path."""

    def below(self, line: int) -> Home:
        return Home("template", "template", line, "own", "it imports template.protocol on line 9")

    def test_below_the_change(self) -> None:
        self.assertSwapped(
            "import os\nimport bittensor as bt  # sdk\nfrom bittensor_wallet import Wallet\nimport sys\n"
            "sys.path.append('..')\nfrom template import x\nbt.Wallet\n",
            "import os\nimport sys\nsys.path.append('..')\nfrom template import bittensor_v10 as bt  # sdk\n"
            "from template.bittensor_v10 import Wallet\nfrom template import x\nbt.Wallet\n",
            self.below(5),
        )

    def test_what_is_below_it_already_stays(self) -> None:
        self.assertSwapped(
            "import sys\nsys.path.append('..')\nimport bittensor as bt\n",
            "import sys\nsys.path.append('..')\nfrom template import bittensor_v10 as bt\n",
            self.below(2),
        )
        self.assertSwapped(
            "def f():\n    import bittensor as bt\nimport sys\nsys.path.append('..')\n",
            "def f():\n    from template import bittensor_v10 as bt\nimport sys\nsys.path.append('..')\n",
            self.below(4),
        )

    def test_what_only_a_type_checker_reads(self) -> None:
        head = "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from bittensor import Wallet\n"
        tail = "import sys\nsys.path.append('..')\n"
        swapped = head.replace("from bittensor", "from template.bittensor_v10")
        self.assertSwapped(head + tail, swapped + tail, self.below(5))
        both = head + "else:\n    from bittensor import Wallet\n" + tail
        self.assertLeft(both, "the import on line 5 cannot be moved", self.below(7))

    def test_at_the_end_of_a_file_without_a_line_break(self) -> None:
        self.assertSwapped(
            "import bittensor as bt\nimport sys\nsys.path.append('..')",
            "import sys\nsys.path.append('..')\nfrom template import bittensor_v10 as bt",
            self.below(3),
        )

    def test_a_name_that_is_needed_before(self) -> None:
        words = "line 4"
        for use in (
            "w = bt.Wallet",
            "class A(bt.Synapse): pass",
            "def f(w=bt.Wallet): pass",
            "def f(w: bt.Wallet): pass",
            "@bt.x\ndef f(): pass",
        ):
            with self.subTest(use=use):
                self.assertLeft(
                    f"import bittensor as bt\nimport sys\n{use}\nsys.path.append('.')\n",
                    "sys.path",
                    self.below(3 + use.count("\n") + 1),
                )
        self.assertLeft(
            "import bittensor as bt\nimport sys\ndef f(): return bt.Wallet\nf(); sys.path.append('.')\n",
            words,
            self.below(4),
        )
        self.assertSwapped(
            "import bittensor as bt\nimport sys\ndef f(): return bt.Wallet\nsys.path.append('.')\nf()\n",
            "import sys\ndef f(): return bt.Wallet\nsys.path.append('.')\nfrom template import bittensor_v10 as bt\nf()\n",
            self.below(4),
        )

    def test_an_import_that_cannot_be_moved(self) -> None:
        for before in (
            "try:\n    import bittensor as bt\nexcept ImportError:\n    bt = None\nimport sys\nsys.path.append('.')\n",
            "import bittensor as bt; import os\nimport json\nimport re\nimport time\nimport sys\nsys.path.append('.')\n",
        ):
            with self.subTest(before=before):
                self.assertLeft(before, "sys.path is right only below line 6", self.below(6))


if __name__ == "__main__":
    unittest.main()
