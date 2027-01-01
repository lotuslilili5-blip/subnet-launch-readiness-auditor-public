"""Tests for the Bittensor 10 → 11 scanner (auditor.migrate.scan).

Each test writes a tiny repository and checks which rule fires on which line.
"""

from __future__ import annotations

import tempfile
import unittest
import warnings
from pathlib import Path

from auditor.migrate import adapter
from auditor.migrate.report import to_dict
from auditor.migrate.rules import RULES
from auditor.migrate.scan import GROUPED, ScanResult, load_sdk, scan_repo, scan_source

SDK = load_sdk()


def scan(files: dict[str, str | bytes]) -> ScanResult:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return scan_repo(root)


def pairs(result: ScanResult) -> list[tuple[str, int]]:
    return [(finding.rule, finding.line) for finding in result.findings]


class HandedClientTests(unittest.TestCase):
    """The client under another name, or in a file that does not import bittensor itself."""

    MAIN = {"main.py": "import bittensor as bt\n"}

    def found(self, code: str, **more: str) -> list[tuple[str, int, str]]:
        result = scan({**self.MAIN, **{f"{name}.py": text for name, text in more.items()}, "pkg/a.py": code})
        return [(f.rule, f.line, f.confidence) for f in result.findings if f.path == "pkg/a.py"]

    def test_a_client_known_by_its_method(self) -> None:
        code = (
            "import bittensor as bt\n"
            "async def f(chain, make):\n"
            "    st = await make()\n"
            "    await st.get_current_block()\n"
            "    await st.metagraph(1, mechid=0)\n"
            "    await chain.call(lambda c: c.get_all_revealed_commitments(1))\n"
            "    make().set_reveal_commitment(1)\n"
        )
        self.assertEqual(self.found(code), [("B-SUBTENSOR", line, "name") for line in (4, 5, 6, 7)])

    def test_awaited_through_asyncio(self) -> None:
        code = (
            "import asyncio\n"
            "async def f(st):\n"
            "    await asyncio.wait_for(st.get_current_block(), timeout=5)\n"
            "    await asyncio.gather(st.get_current_block(), st.tempo(1))\n"
            "    await asyncio.to_thread(print, st.get_current_block())\n"
        )
        self.assertEqual(self.found(code), [(rule, line, "name") for rule, line in (
            ("B-SUBTENSOR", 3), ("B-SUBTENSOR", 4), ("A-BLOCK", 5))])

    def test_a_static_method_of_the_repository(self) -> None:
        own = "class Chain:\n    @staticmethod\n    def set_weights(view, wallet):\n        pass\n"
        self.assertEqual(self.found("def f(chain):\n    chain.set_weights(1, 2)\n", own=own), [])

    def test_a_file_that_is_handed_the_client(self) -> None:
        code = (
            "import asyncio\n"
            "def f(validator, subtensor):\n"
            "    validator.subtensor.set_weights(netuid=1)\n"
            "    asyncio.to_thread(subtensor.get_current_block)\n"
            "    subtensor.neurons.all(1)\n"
        )
        self.assertEqual(self.found(code), [("B-SUBTENSOR", 3, "name"), ("B-SUBTENSOR", 4, "name")])

    def test_only_where_the_repository_uses_bittensor(self) -> None:
        self.assertEqual(scan({"a.py": "def f(subtensor):\n    subtensor.get_current_block()\n"}).findings, ())

    def test_what_may_be_the_repository_s_own(self) -> None:
        code = "def f(chain, subtensor, metagraph):\n    chain.get_current_block()\n    subtensor.tempo(1)\n"
        own = "class Chain:\n    async def get_current_block(\n        self,\n    ):\n        return 1\n"
        self.assertEqual(self.found(code, own=own), [("B-SUBTENSOR", 3, "name")])
        own += "class SubtensorPool:\n    def tempo(self, netuid):\n        return 1\n"
        self.assertEqual(self.found(code, own=own), [])
        code = "def f(subtensor):\n    return subtensor.chain_endpoint\n"
        for sets in ("self.chain_endpoint = url", "self.name, self.chain_endpoint = url", "self.chain_endpoint: str = url"):
            with self.subTest(sets=sets):
                self.assertEqual(self.found(code, own=f"class Neuron:\n    def __init__(self, url):\n        {sets}\n"),
                                 [("B-SUBTENSOR", 2, "name")])
                own = f"class Subtensor:\n    def __init__(self, url):\n        {sets}\n"
                self.assertEqual(self.found(code, own=own), [])
        code = "def f(chain, subtensor, metagraph):\n    chain.get_current_block()\n    subtensor.tempo(1)\n"
        double = "class FakeChain:\n    def get_current_block(self):\n        return 1\n"
        self.assertEqual(self.found(code, **{"tests/conftest": double})[0], ("A-BLOCK", 2, "name"))

    def test_other_objects_are_left_alone(self) -> None:
        code = (
            "import helpers\n"
            "def f(self, node, web3, mock_chain, subtensor):\n"
            "    self.get_current_block()\n"
            "    helpers.get_current_block()\n"
            "    node.get_block_hash(1)\n"
            "    web3.get_balance('x')\n"
            "    mock_chain.get_current_block()\n"
            "    return node.state.metagraph\n"
            "    subtensor.subnets.metagraph(1)\n"
            "    sdk.runtime_api.StakeInfoRuntimeApi.get_stake_availability_for_coldkeys([])\n"
        )
        self.assertEqual(self.found(code), [])

    def test_tests_that_only_stand_in_for_it(self) -> None:
        result = scan({**self.MAIN, "tests/test_a.py": "def f(st):\n    st.get_current_block()\n"})
        self.assertEqual(result.findings, ())

    def test_with_the_adapter_it_is_the_adapter_s_client(self) -> None:
        core = "bittensor_v10.py"
        files = {"main.py": "import bittensor_v10 as bt\n", core: adapter.text(core),
                 "a.py": "def f(st, subtensor):\n    st.get_current_block()\n    subtensor.tempo(1)\n"}
        self.assertEqual(scan(files).findings, ())


class LoggingTests(unittest.TestCase):
    def test_logging_call_shapes(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    'bt.logging.info("hi")\n'
                    'bt.logging.success(f"ok {x}")\n'
                    'bt.logging.debug("a", "p")\n'
                    "bt.logging.set_debug(True)\n"
                    "bt.logging(config=cfg)\n"
                )
            }
        )
        self.assertEqual(
            pairs(result),
            [
                ("A-LOG-CALL", 2),
                ("A-LOG-LEVEL", 3),
                ("B-LOG-ARGS", 4),
                ("B-LOG-CONFIG", 5),
                ("B-LOG-CONFIG", 6),
            ],
        )
        self.assertEqual(result.findings[0].suggestion, 'logger.info("hi")')
        self.assertEqual(result.findings[1].suggestion, 'logger.info(f"ok {x}")')
        self.assertEqual(result.findings[0].tier, "A")

    def test_from_import_logging_alias(self) -> None:
        result = scan(
            {
                "a.py": (
                    "from bittensor import logging as btlog\n"
                    "import logging\n"
                    'btlog.warning("x")\n'
                    'logging.info("std")\n'
                )
            }
        )
        self.assertEqual(pairs(result), [("A-LOG-IMPORT", 1), ("A-LOG-CALL", 3)])

    def test_logger_bound_to_bittensor_logging(self) -> None:
        result = scan({"a.py": 'import bittensor as bt\nlogger = bt.logging\nlogger.info("x")\n'})
        self.assertEqual(pairs(result), [("B-LOG-CONFIG", 2), ("A-LOG-CALL", 3)])

    def test_core_paths_to_removed_names(self) -> None:
        result = scan(
            {
                "a.py": (
                    "from bittensor.core.synapse import Synapse\n"
                    "from bittensor.utils.btlogging import logging\n"
                    'logging.info("x")\n'
                )
            }
        )
        self.assertEqual(
            pairs(result), [("C-NEURON", 1), ("A-LOG-IMPORT", 2), ("A-LOG-CALL", 3)]
        )


class RemovedAndMovedTests(unittest.TestCase):
    def test_neuron_stack_async_mock_config(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "class Ping(bt.Synapse): pass\n"
                    "ax = bt.axon(wallet=w)\n"
                    'st = bt.AsyncSubtensor(network="finney")\n'
                    "m = bt.MockSubtensor()\n"
                    "c = bt.config(p)\n"
                )
            }
        )
        self.assertEqual(
            pairs(result),
            [("C-NEURON", 2), ("C-NEURON", 3), ("B-ASYNC", 4), ("C-MOCK", 5), ("C-CONFIG", 6)],
        )
        self.assertIn("bittensor.http_auth", result.findings[1].message)

    def test_each_imported_name_is_its_own_finding(self) -> None:
        result = scan({"a.py": "from bittensor import axon, dendrite\n"})
        self.assertEqual(pairs(result), [("C-NEURON", 1), ("C-NEURON", 1)])
        self.assertLess(result.findings[0].col, result.findings[1].col)

    def test_module_paths(self) -> None:
        result = scan(
            {
                "a.py": (
                    "from bittensor.core.subtensor import Subtensor\n"
                    "from bittensor.utils.balance import Balance\n"
                    "import bittensor.utils.networking as net\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-MOVED", 1), ("B-MOVED", 2), ("B-MODULE", 3)])
        self.assertEqual(result.findings[0].suggestion, "from bittensor import Subtensor")

    def test_moved_import_is_flagged_once_and_still_tracked(self) -> None:
        result = scan(
            {
                "a.py": (
                    "from bittensor.core.subtensor import Subtensor\n"
                    'st = Subtensor(network="x")\n'
                    "st.get_current_block()\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-MOVED", 1), ("A-BLOCK", 3)])


class TrackedObjectTests(unittest.TestCase):
    def test_tracked_objects(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "class V:\n"
                    "    def __init__(self):\n"
                    '        self.st = bt.subtensor(network="finney")\n'
                    "        self.mg = self.st.metagraph(1)\n"
                    "    def step(self):\n"
                    "        self.st.get_current_block()\n"
                    "        self.mg.hotkeys\n"
                    "        self.mg.S\n"
                    "        self.mg.block.item()\n"
                    "        self.st.block\n"
                )
            }
        )
        self.assertEqual(
            pairs(result),
            [("B-SUBTENSOR", 5), ("A-BLOCK", 7), ("B-METAGRAPH", 9), ("B-METAGRAPH", 10)],
        )
        self.assertEqual({f.confidence for f in result.findings}, {"certain"})
        self.assertEqual(result.findings[1].suggestion, "self.st.block")
        self.assertIn("subnets.metagraph", result.findings[0].suggestion)

    def test_name_fallback(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "def f(subtensor, metagraph):\n"
                    "    subtensor.set_weights(netuid=1, wallet=w, uids=u, weights=x)\n"
                    "    return metagraph.uids\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-SUBTENSOR", 3), ("B-METAGRAPH", 4)])
        self.assertEqual([f.confidence for f in result.findings], ["name", "name"])

    def test_name_fallback_needs_a_known_10_member(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "def f(subtensor, config):\n"
                    "    subtensor.my_helper()\n"
                    "    subtensor._private_call()\n"
                    "    url = config.subtensor.chain_endpoint\n"
                    "    st = bt.subtensor(network=config.subtensor.network)\n"
                    "    st.my_helper()\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-SUBTENSOR", 7)])
        self.assertEqual(result.findings[0].confidence, "certain")

    def test_async_client_is_not_an_automatic_block_rewrite(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "async def main():\n"
                    '    async with bt.AsyncSubtensor(network="finney") as sub:\n'
                    "        await sub.get_current_block()\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-ASYNC", 3), ("B-SUBTENSOR", 4)])

    def test_objects_bound_several_at_once(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "sub, graph = bt.Subtensor(), None\n"
                    "sub.get_current_block()\n"
                    "class V:\n"
                    "    def __init__(self, uid):\n"
                    "        self.uid, (self.st, self.mg) = uid, (bt.Subtensor(), sub.metagraph(1))\n"
                    "    def step(self):\n"
                    "        self.st.get_current_block()\n"
                    "        self.mg.S\n"
                    "sub, graph = again(sub)\n"  # what comes back is not known, so nothing changes
                    "sub.get_current_block()\n"
                )
            }
        )
        self.assertEqual(
            pairs(result),
            [("A-BLOCK", 3), ("B-SUBTENSOR", 6), ("A-BLOCK", 8), ("B-METAGRAPH", 9), ("A-BLOCK", 11)],
        )
        self.assertEqual({f.confidence for f in result.findings}, {"certain"})

    def test_metagraph_constructor(self) -> None:
        result = scan({"a.py": "import bittensor as bt\nm = bt.metagraph(1)\nm.S\n"})
        self.assertEqual(pairs(result), [("B-METAGRAPH", 2), ("B-METAGRAPH", 3)])


class ResolutionTests(unittest.TestCase):
    def test_signature_and_unknown(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "w = bt.wallet(config=c)\n"
                    "s = bt.subtensor(config=c)\n"
                    "m = bt.Nonexistent(1)\n"
                    'ok = bt.wallet(name="a", hotkey="b")\n'
                )
            }
        )
        self.assertEqual(
            pairs(result), [("B-SIGNATURE", 2), ("B-SIGNATURE", 3), ("B-UNKNOWN", 4)]
        )

    def test_unknown_only_where_the_index_knows_the_container(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    'v = bt.__version__.split(".")\n'
                    "bt.wallet.regenerate_everything(p)\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-UNKNOWN", 3)])

    def test_names_that_python_or_a_base_class_gives_are_no_findings(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "import bittensor.cli\n"
                    "from bittensor.cli.main import app\n"
                    "from bittensor.emission_weights import BURN, MINER\n"
                    "print(bt.__file__, bt.__path__, bt.__name__, bt.__doc__, bt.http_auth.__file__)\n"
                    "print(bt.Subtensor.__name__, bt.SetWeights.__dataclass_fields__, bt.Balance.__mro__)\n"
                    "print(bt.http_auth.AuthError.args, bt.error_map.ErrorCode.upper)\n"
                    "print(bt.__ss58_format__)\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-UNKNOWN", 8)])

    def test_a_name_that_bittensor_10_did_not_have_either_says_so(self) -> None:
        result = scan(
            {
                "a.py": "import bittensor as bt\nbt.defaults.wallet.name\nfrom bittensor.subnets import SubnetsAPI\n"
                "bt.AxonInfo\nfrom bittensor.mock.wallet_mock import MockWallet\nbt.AxonInfo.from_string(1)\n"
            }
        )
        self.assertEqual(
            [finding.message for finding in result.findings],
            [
                "bittensor.defaults is not in bittensor 11.3.16, and not in 10.5.0 either.",
                "bittensor.subnets is not in bittensor 11.3.16, and not in 10.5.0 either.",
                "bittensor.AxonInfo is not in bittensor 11.3.16.",
                "bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.",
                "bittensor.AxonInfo is not in bittensor 11.3.16.",
            ],
        )

    def test_argparse_helpers_are_config_work(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "bt.wallet.add_args(p)\n"
                    "bt.subtensor.add_args(p)\n"
                    "bt.logging.add_args(p)\n"
                    "bt.axon.add_args(p)\n"
                )
            }
        )
        self.assertEqual(
            pairs(result),
            [("C-CONFIG", 2), ("C-CONFIG", 3), ("B-LOG-CONFIG", 4), ("C-NEURON", 5)],
        )

    def test_star_imports(self) -> None:
        result = scan(
            {"a.py": "from bittensor import *\nfrom bittensor.utils.balance import *\n"}
        )
        self.assertEqual(pairs(result), [("U-DYNAMIC", 1), ("B-MODULE", 2)])

    def test_dynamic_access(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt, importlib\n"
                    "getattr(bt, n)\n"
                    'importlib.import_module("bittensor.core.axon")\n'
                )
            }
        )
        self.assertEqual(pairs(result), [("U-DYNAMIC", 2), ("U-DYNAMIC", 3)])

    def test_a_name_that_is_given_as_text_is_checked_as_that_name(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    'client = getattr(bt, "Subtensor", None)\n'
                    'version = getattr(bt, "__version__", "?")\n'
                    'config = getattr(bt, "Config", None)\n'
                    'if hasattr(bt, "logging"):\n'
                    "    pass\n"
                    'balance = getattr(bt.utils, "balance")\n'
                    'if hasattr(bt.Subtensor, "get_subnet_price"):\n'
                    "    pass\n"
                )
            }
        )
        self.assertEqual(
            pairs(result), [("C-CONFIG", 4), ("B-LOG-CONFIG", 5), ("B-MODULE", 7), ("B-UNKNOWN", 8)]
        )
        config, logging, balance, price = (finding.message for finding in result.findings)
        self.assertTrue(config.startswith("bittensor.Config is not in 11.3"), config)
        self.assertTrue(config.endswith("getattr() then gives the default."), config)
        self.assertTrue(logging.endswith("hasattr() then answers False."), logging)
        self.assertNotIn("getattr()", balance)  # it raises, like bt.utils.balance
        self.assertTrue(price.endswith("hasattr() then answers False."), price)

    def test_a_question_that_both_releases_answer_with_no_is_no_finding(self) -> None:
        code = 'import bittensor as bt\n{}\n'
        for asked, found in (
            ('hasattr(bt, "nonsense")', []),
            ('getattr(bt, "nonsense", None)', []),
            ('getattr(bt.Subtensor, "nonsense", None)', []),
            ('getattr(bt, "nonsense")', [("B-UNKNOWN", 2)]),  # raises with both, like bt.nonsense
        ):
            with self.subTest(asked):
                self.assertEqual(pairs(scan({"a.py": code.format(asked)})), found)

    def test_a_name_that_is_set_at_run_time(self) -> None:
        result = scan({"a.py": 'import bittensor as bt\nsetattr(bt, "wallet", bt.Wallet)\n'})
        self.assertEqual(pairs(result), [("U-DYNAMIC", 2)])
        self.assertEqual(result.findings[0].message, "setattr() changes the installed bittensor package.")

    def test_names_that_a_test_replaces_by_their_path(self) -> None:
        result = scan(
            {
                "tests/test_a.py": (
                    "from unittest.mock import patch\n"
                    'with patch("bittensor.logging.warning"): pass\n'
                    'monkeypatch.setattr("bittensor.Subtensor", fake)\n'
                    'monkeypatch.setattr("bittensor.core.subtensor.Subtensor", fake)\n'
                    '@patch("bittensor.Subtensor.get_current_block")\n'
                    "def test(mock): pass\n"
                    'monkeypatch.setattr("bittensor.nothing", fake, raising=False)\n'
                    'patch("bittensor.Balance.__eq__"); patch("bittensor.http_auth.AuthError.args")\n'
                    'log("bittensor.nothing")\n'
                    'patch("bittensor")\n'
                )
            }
        )
        self.assertEqual(pairs(result), [("B-UNKNOWN", 2), ("B-UNKNOWN", 4), ("B-UNKNOWN", 5)])
        self.assertEqual(
            result.findings[0].message,
            "patch('bittensor.logging.warning') raises an error with 11.3: bittensor has no logging.",
        )
        self.assertEqual(result.notes, ())  # nothing here takes its names from the adapter


class RepositoryTests(unittest.TestCase):
    V10_CODE = "import bittensor as bt\nbt.logging.info('x')\n"

    def test_dependencies(self) -> None:
        pinned = scan({"requirements.txt": "bittensor==10.5.0\n", "a.py": self.V10_CODE})
        self.assertIn(("A-DEP-PIN", 1), pairs(pinned))
        self.assertEqual(
            [f.path for f in pinned.findings if f.rule == "A-DEP-PIN"], ["requirements.txt"]
        )
        open_range = scan({"requirements.txt": "bittensor>=9.7\n", "a.py": self.V10_CODE})
        self.assertIn(("B-DEP-OPEN", 1), pairs(open_range))
        clean = scan(
            {"requirements.txt": "bittensor>=9.7\n", "a.py": "import bittensor as bt\nbt.Subtensor('x')\n"}
        )
        self.assertEqual(pairs(clean), [])
        self.assertEqual(len(clean.dependencies), 1)

    def test_in_tests_flag(self) -> None:
        result = scan({"tests/test_x.py": self.V10_CODE, "pkg/mod.py": self.V10_CODE})
        self.assertEqual(
            [(f.path, f.in_tests) for f in result.findings],
            [("pkg/mod.py", False), ("tests/test_x.py", True)],
        )

    def test_snippet_redaction(self) -> None:
        line = (
            'bt.logging.info("abandon ability able about above absent absorb abstract '
            'absurd abuse access accident")\n'
        )
        result = scan({"a.py": "import bittensor as bt\n" + line})
        finding = result.findings[0]
        self.assertEqual(finding.code, "<redacted>")
        self.assertNotIn("abandon", finding.message + finding.suggestion)

    def test_counts_and_exit_code(self) -> None:
        result = scan({"a.py": "import bittensor as bt\nbt.logging.info('x')\nbt.axon()\n", "b.py": "x = 1\n"})
        self.assertEqual((result.count("A"), result.count("C"), result.count("B")), (1, 1, 0))
        self.assertEqual((result.files_scanned, result.files_with_findings(), result.exit_code), (2, 1, 1))
        self.assertEqual((result.sdk_from, result.sdk_to), ("10.5.0", "11.3.16"))


class ReviewFocusTests(unittest.TestCase):
    def test_unparseable_file_is_listed(self) -> None:
        result = scan({"bad.py": "def f(:\n", "good.py": "import bittensor as bt\nbt.logging.info('x')\n"})
        self.assertEqual([(e.path, e.line) for e in result.unparseable], [("bad.py", 1)])
        self.assertEqual(pairs(result), [("A-LOG-CALL", 2)])
        self.assertEqual(result.files_scanned, 2)

    def test_unreadable_file_is_listed(self) -> None:
        result = scan({"huge.py": "#" * 1_000_001 + "\n", "a.py": "import bittensor as bt\n"})
        self.assertEqual([(e.path, e.line) for e in result.unparseable], [("huge.py", 0)])
        self.assertEqual(result.files_scanned, 1)

    def test_target_files_cannot_print_warnings(self) -> None:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = scan({"a.py": 'import bittensor as bt\npattern = "\\d+"\n'})
        noisy = [w for w in caught if issubclass(w.category, (SyntaxWarning, DeprecationWarning))]
        self.assertEqual(noisy, [])
        self.assertEqual(result.unparseable, ())

    def test_bom_and_crlf_line_numbers(self) -> None:
        text = "\ufeffimport bittensor as bt\r\n\r\nbt.logging.info('x')\r\nx = 1\rbt.logging.info('y')\n"
        result = scan({"a.py": text.encode("utf-8")})
        self.assertEqual(pairs(result), [("A-LOG-CALL", 3), ("A-LOG-CALL", 5)])
        self.assertEqual(result.findings[1].code, "bt.logging.info('y')")

    def test_unrelated_names_untouched(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import logging\n"
                    "bt = Tree()\n"
                    'bt.logging.info("x")\n'
                    "subtensor.metagraph(1)\n"
                    'logging.info("y")\n'
                )
            }
        )
        self.assertEqual(pairs(result), [])

    def test_v11_code_is_clean(self) -> None:
        result = scan(
            {
                "requirements.txt": "bittensor==11.3.16\n",
                "a.py": (
                    "import bittensor as bt\n"
                    "import bittensor\n"
                    'bt.Subtensor("finney").subnets.metagraph(1)\n'
                    'st = bt.Subtensor("finney")\n'
                    "mg = st.subnets.metagraph(1)\n"
                    'bt.set_weights(1, {0: 1.0}, wallet="w")\n'
                    "intent = bt.SetWeights(netuid=1, uids=u, weights=w, version_key=v)\n"
                    'bittensor.http_auth.verify(h, b, method="POST", path="/", self_hotkey_ss58=k)\n'
                    "print(metagraph.hotkeys, mg.hotkeys, st.block)\n"
                ),
            }
        )
        self.assertEqual(pairs(result), [])
        self.assertEqual(result.exit_code, 0)

    def test_vendored_sdk_skipped(self) -> None:
        result = scan(
            {
                "vendor/bittensor/__init__.py": "",
                "vendor/bittensor/core/axon.py": self.v10(),
                "app.py": "import bittensor as bt\n",
            }
        )
        self.assertEqual(result.skipped, ("vendor/bittensor",))
        self.assertEqual([f for f in result.findings if f.path.startswith("vendor/")], [])

    @staticmethod
    def v10() -> str:
        return "import bittensor as bt\nbt.logging.info('x')\n"


class LiveSubnetTests(unittest.TestCase):
    """Cases found by scanning live subnet repositories (Task 8)."""

    def test_a_parameter_or_local_that_reuses_the_name_is_not_the_sdk(self) -> None:
        # ComputeHorde: async def f(bittensor: "turbobt.Bittensor"): bittensor.subnet(netuid)
        result = scan(
            {
                "a.py": (
                    "import bittensor\n"
                    "import bittensor as bt\n"
                    'async def validators(bittensor: "turbobt.Bittensor"):\n'
                    "    subnet = bittensor.subnet(12)\n"
                    "    async with bittensor.blocks[None]:\n"
                    "        return getattr(bittensor, 'x')\n"
                    "def local():\n"
                    "    bt = make_client()\n"
                    "    return bt.anything()\n"
                    "def outer(bt):\n"
                    "    return lambda: bt.subnet(1)\n"
                    "def default(log=bt.logging):\n"
                    "    return log\n"
                    "def alias():\n"
                    "    sdk = bittensor\n"
                    '    sdk.logging.info("x")\n'
                    "def inner_import():\n"
                    "    import bittensor as bt\n"
                    '    bt.logging.info("y")\n'
                    'bittensor.logging.info("still the SDK")\n'
                )
            }
        )
        self.assertEqual(
            pairs(result),
            [("B-LOG-CONFIG", 12), ("A-LOG-CALL", 16), ("A-LOG-CALL", 19), ("A-LOG-CALL", 20)],
        )

    def test_raw_substrate_and_chain_endpoint_name_their_11_replacements(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "sub = bt.Subtensor('finney')\n"
                    "call = sub.substrate.compose_call('Balances', 'transfer', {})\n"
                    "url = sub.chain_endpoint\n"
                    "async def f():\n"
                    "    client = bt.AsyncSubtensor('finney')\n"
                    "    return client.chain_endpoint, client.network, client.endpoint\n"
                )
            }
        )
        self.assertEqual(
            pairs(result),
            [("B-SUBTENSOR", 3), ("B-SUBTENSOR", 4), ("B-ASYNC", 6), ("B-SUBTENSOR", 7)],
        )
        substrate, endpoint, _async, async_endpoint = result.findings
        self.assertIn("subtensor.submit_call(call, wallet)", substrate.message)
        self.assertEqual(substrate.suggestion, RULES["B-SUBTENSOR"].suggestion)
        self.assertEqual(endpoint.suggestion, "sub.endpoint")
        self.assertEqual(async_endpoint.suggestion, "use bittensor.Subtensor.endpoint")

    def test_a_name_from_a_dead_module_is_reported_at_its_import_only(self) -> None:
        # ridges: SelectiveMetagraphIndex.Hotkeys after importing it from bittensor.core;
        # targon: uvicorn.run(app) after `from bittensor.core.axon import uvicorn`.
        # Helpers reached through an imported module are still reported at each use.
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "from bittensor.core.chain_data.metagraph_info import SelectiveMetagraphIndex\n"
                    "from bittensor.core.axon import uvicorn\n"
                    "from bittensor.utils import weight_utils as wu\n"
                    "fields = [SelectiveMetagraphIndex.Hotkeys, SelectiveMetagraphIndex.Emission]\n"
                    "uvicorn.run(app)\n"
                    "wu.process_weights(w)\n"
                    "bt.utils.weight_utils.process_weights(w)\n"
                )
            }
        )
        self.assertEqual(
            pairs(result),
            [("B-MODULE", 2), ("B-MODULE", 3), ("B-MODULE", 4), ("B-MODULE", 7), ("B-MODULE", 8)],
        )


class GuideCheckTests(unittest.TestCase):
    """Cases found by checking the rules against the official migration guide
    (docs/migration.mdx in RaoFoundation/subtensor at commit a6f6ac7f, 2026-12-21)."""

    def test_the_guides_wallet_import_is_valid_11_code(self) -> None:
        # 11.3.16 rebinds `wallet = Wallet` after `from .wallet import Wallet`; the import
        # statement still reaches the module. bt.wallet(...) is the class alias in both
        # versions, and its argparse helper is still config work.
        result = scan(
            {
                "a.py": (
                    "from bittensor.wallet import Wallet\n"
                    "import bittensor as bt\n"
                    'w = Wallet(name="a", hotkey="b")\n'
                    'v = bt.wallet(name="a")\n'
                    "bt.wallet.add_args(parser)\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("C-CONFIG", 5)])

    def test_set_weights_points_at_the_intent_on_the_same_client(self) -> None:
        # 11.3.16's top-level bittensor.set_weights connects to its own `network`
        # argument (finney by default), so it is not a drop-in for subtensor.set_weights
        # on a testnet or local client; the guide maps the call to SetWeights + execute.
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    'st = bt.Subtensor(network="test")\n'
                    "st.set_weights(wallet=w, netuid=1, uids=u, weights=x, wait_for_inclusion=True)\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-SUBTENSOR", 3)])
        finding = result.findings[0]
        self.assertEqual(finding.suggestion, "use bittensor.SetWeights")
        for text in (
            "subtensor.execute(bittensor.SetWeights(",
            "wait_for_inclusion, wait_for_finalization and period move to execute()",
            "version_key now defaults to 0",
            "finney by default",
        ):
            self.assertIn(text, finding.message)

    def test_hints_keep_the_value_10_returned(self) -> None:
        # each difference was seen by reading one block of one chain with 10.5.0 and 11.3.16
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "st = bt.Subtensor()\n"
                    "a = st.get_hotkey_owner(hk)\n"
                    "b = st.does_hotkey_exist(hk, block=5)\n"
                    "c = st.get_delegate_take(hk)\n"
                    "d = st.get_all_commitments(7)\n"
                    "e = st.get_mechanism_emission_split(7)\n"
                    "mg = st.metagraph(7)\n"
                    "f = mg.Tv\n"
                )
            }
        )
        found = {finding.line: finding for finding in result.findings}
        zero = "5C4hrfjw9DjXZTzV3MwzrrAr9P1MJhSrvWGWqi1eSuyUpnhM"
        self.assertEqual(found[3].suggestion, "st.neurons.hotkey_owner(hk)")
        self.assertIn(f"all-zero account {zero}", found[3].message)
        self.assertEqual(found[4].suggestion, f'st.neurons.hotkey_owner(hk, block=5) != "{zero}"')
        self.assertEqual(found[5].suggestion, 'st.delegation.delegate_take(hk)["take"]')
        self.assertEqual(found[6].suggestion, "{hotkey: c.data for hotkey, c in st.subnets.commitments(7).items()}")
        # 10.x turned the raw shares into percentages; the chain with no split set did not show it
        self.assertIn("[round(share / sum(split) * 100) for share in split] or None", found[7].message)
        self.assertIn("bittensor.storage.SubtensorModule.ValidatorTrust", found[9].suggestion)
        self.assertIn("/ 65535", found[9].suggestion)
        self.assertEqual(found[9].v11_ref, "bittensor.storage.SubtensorModule.ValidatorTrust")

    WALLET_CODE = (
        "import bittensor_wallet\n"
        "from bittensor_wallet import Keypair, Wallet\n"
        "from bittensor_wallet.keypair import Keypair as KP\n"
        "from bittensor_wallet.errors import KeyFileError, PasswordError\n"
        "from bittensor_wallet.mock import get_mock_wallet\n"
        'w = bittensor_wallet.Wallet(name="a")\n'
        "k = bittensor_wallet.Keypair.create_from_mnemonic(m)\n"
        'kp = KP.create_from_uri("//Alice")\n'
        "e = bittensor_wallet.something_new\n"
    )

    def test_wallet_package_imports_and_uses_name_their_11_targets(self) -> None:
        # bittensor 11.3 does not install bittensor-wallet; the guide replaces it with
        # bittensor.wallet. A name imported directly is reported at its import only.
        result = scan({"requirements.txt": "bittensor>=10,<11\n", "a.py": self.WALLET_CODE})
        found = [(f.line, f.suggestion) for f in result.findings if f.rule == "B-WALLET"]
        self.assertEqual(
            found,
            [
                (1, "import bittensor"),
                (2, "from bittensor.sp_core import Keypair"),
                (2, "from bittensor import Wallet"),
                (3, "from bittensor.sp_core import Keypair as KP"),
                (4, "from bittensor.sp_core import KeyfileError as KeyFileError"),
                (4, "from bittensor.sp_core import WrongPasswordError as PasswordError"),
                (5, RULES["B-WALLET"].suggestion),
                (6, "bittensor.Wallet"),
                (7, "bittensor.sp_core.Keypair.create_from_mnemonic"),
                (9, RULES["B-WALLET"].suggestion),
            ],
        )
        self.assertEqual(result.findings[0].tier, "B")
        by_line = {f.line: f for f in result.findings if f.rule == "B-WALLET"}
        self.assertIn("no longer installs", by_line[1].message)
        self.assertIn("verify() takes bytes only", by_line[3].message)
        self.assertIn("subclass of KeyfileError", by_line[4].message)
        self.assertIn("no mock wallet", by_line[5].message)
        self.assertIn("create_new_coldkey", by_line[6].message)
        self.assertIn("A-DEP-PIN", [f.rule for f in result.findings])

    def test_wallet_module_is_not_an_import_target(self) -> None:
        # In 11.3 the name bittensor.wallet is the Wallet class, so
        # `import bittensor.wallet as m` binds the class, not the module.
        result = scan(
            {
                "requirements.txt": "bittensor==10.5.0\n",
                "t.py": (
                    "import bittensor_wallet.wallet as wallet_module\n"
                    "from bittensor_wallet import wallet\n"
                    "x = wallet_module.Wallet()\n"
                ),
            }
        )
        found = [(f.line, f.suggestion) for f in result.findings if f.rule == "B-WALLET"]
        generic = RULES["B-WALLET"].suggestion
        self.assertEqual(found, [(1, generic), (2, generic), (3, "bittensor.Wallet")])
        wallet = [f for f in result.findings if f.rule == "B-WALLET"]
        self.assertIn("binds the Wallet class", wallet[0].message)

    def test_wallet_package_counts_only_where_the_project_uses_bittensor(self) -> None:
        # a project that uses bittensor-wallet without bittensor has nothing to migrate
        alone = scan({"pyproject.toml": '[project]\ndependencies = ["bittensor-wallet"]\n', "a.py": self.WALLET_CODE})
        self.assertEqual(pairs(alone), [])
        # a file that imports only bittensor_wallet still counts when another file uses bittensor
        other_file = scan({"a.py": self.WALLET_CODE, "b.py": "import bittensor as bt\nbt.Subtensor('x')\n"})
        self.assertEqual({f.path for f in other_file.findings}, {"a.py"})
        self.assertEqual(len(other_file.findings), 10)

    def test_a_service_that_has_only_the_wallet_package_has_nothing_to_migrate(self) -> None:
        # one repository, two environments: the executor never installs bittensor
        files = {
            "miner/requirements.txt": "bittensor==10.5.0\nbittensor-wallet==4.1.0\n",
            "miner/m.py": "import bittensor as bt\nbt.Subtensor('x')\n",
            "miner/w.py": "from bittensor_wallet import Keypair\n",
            "executor/requirements.txt": "bittensor-wallet==3.1.0\nbittensor-cli\n",
            "executor/src/w.py": "from bittensor_wallet import Keypair\n",
            "shared/w.py": "from bittensor_wallet import Keypair\n",
        }
        self.assertEqual(
            [(f.rule, f.path) for f in scan(files).findings],
            [
                ("A-DEP-PIN", "miner/requirements.txt"),
                ("B-DEP-SUPERSEDED", "miner/requirements.txt"),
                ("B-WALLET", "miner/w.py"),
                ("B-WALLET", "shared/w.py"),  # the miner may load it
            ],
        )
        files["executor/src/w.py"] += "import bittensor\n"  # so it is installed there after all
        self.assertIn(("B-WALLET", "executor/src/w.py"), [(f.rule, f.path) for f in scan(files).findings])

    def test_what_every_class_has_is_no_finding(self) -> None:
        # Subtensor.__name__ is Python's, not a member that an SDK can lack
        use = "Subtensor.__name__\nSubtensor.__init__\nBalance.__doc__\nBalance.from_tao.__name__\ntype(Subtensor.__mro__)\n"
        for start in ("from bittensor import Balance, Subtensor\n", "import bittensor\nfrom bittensor import Balance, Subtensor\n"):
            self.assertEqual(pairs(scan({"a.py": start + use})), [])
        gone = scan({"a.py": "import bittensor as bt\nbt.Axon.__name__\nbt.nothing.__name__\nbt.__version__\n"})
        self.assertEqual(pairs(gone), [("C-NEURON", 2), ("B-UNKNOWN", 3)])

    def test_superseded_requirements(self) -> None:
        result = scan(
            {
                "requirements.txt": (
                    "bittensor==10.5.0\nbittensor-wallet>=4.0.0\nbittensor-cli==9.22.0\n"
                ),
                "a.py": "import bittensor as bt\nbt.Subtensor('x')\n",
            }
        )
        self.assertEqual(
            pairs(result), [("A-DEP-PIN", 1), ("B-DEP-SUPERSEDED", 2), ("B-DEP-SUPERSEDED", 3)]
        )
        wallet, cli = result.findings[1], result.findings[2]
        self.assertIn("bittensor.wallet", wallet.message)
        self.assertIn("btcli", cli.message)
        for finding in (wallet, cli):
            self.assertEqual(finding.tier, "B")
            self.assertIn("pip uninstall -y bittensor-cli bittensor-wallet", finding.suggestion)
            self.assertEqual(finding.path, "requirements.txt")

    def test_a_package_from_git_may_still_need_the_wallet_package(self) -> None:
        """Its code was not read, so nobody can say that the requirement is no longer needed."""
        files = {
            "requirements.txt": (
                "bittensor==10.5.0\nbittensor-wallet>=4.0.0\n"
                "git+https://user:pw@github.com/x/some-shared.git@main\n"
                "other @ git+https://github.com/x/other.git@v1#subdirectory=py\n"
                "-e git+ssh://git@github.com/x/y.git#egg=third\n"
            ),
            "worker/pyproject.toml": (
                "[tool.poetry.dependencies]\nfourth = { git = 'https://github.com/x/fourth', rev = '1' }\n"
            ),
            "tests/requirements.txt": "git+https://github.com/x/for-tests.git\n",
            "a.py": "import bittensor as bt\nbt.Subtensor('x')\n",
        }
        result = scan(files)
        self.assertEqual(pairs(result), [("A-DEP-PIN", 1)])
        unread = [(n.path, n.line, n.message.split()[0]) for n in result.notes if n.kind == "unread-package"]
        self.assertEqual(
            unread,
            [("requirements.txt", 3, "some-shared"), ("requirements.txt", 4, "other"), ("requirements.txt", 5, "third"),
             ("worker/pyproject.toml", 2, "fourth")],
        )
        kept = [n for n in result.notes if n.kind == "superseded-package"]
        self.assertEqual([(n.path, n.line) for n in kept], [("requirements.txt", 2)])
        self.assertIn("some-shared", kept[0].message)
        self.assertNotIn("pw@", str(result.notes))
        self.assertEqual(scan({"requirements.txt": files["requirements.txt"].split("\n", 1)[1]}).notes, ())

    def test_lock_files_behind_the_pin(self) -> None:
        stale = '[[package]]\nname = "bittensor"\nversion = "10.5.0"\n'
        result = scan(
            {
                "pyproject.toml": '[project]\ndependencies = ["bittensor==10.5.0"]\n',
                "uv.lock": stale,
                "tools/uv.lock": '[[package]]\nname = "bittensor"\nversion = "11.3.17"\n',
                "a.py": "import bittensor as bt\nbt.Subtensor('x')\n",
            }
        )
        locks = [f for f in result.findings if f.rule == "B-DEP-LOCK"]
        self.assertEqual([(f.path, f.line, f.tier) for f in locks], [("uv.lock", 2, "B")])
        self.assertIn("10.5.0", locks[0].message)
        self.assertIn("uv lock", locks[0].suggestion)
        # a lock in a project that neither imports nor pins bittensor has nothing to migrate
        self.assertEqual(pairs(scan({"uv.lock": stale})), [])

    def test_lock_on_an_older_11_is_outside_the_target(self) -> None:
        # the generated code and the adapter were checked with 11.3.16, not with 11.1
        result = scan(
            {
                "requirements.txt": "bittensor==10.5.0\n",
                "uv.lock": '[[package]]\nname = "bittensor"\nversion = "11.1.0"\n',
                "a.py": "import bittensor as bt\nbt.Subtensor('x')\n",
            }
        )
        locks = [f for f in result.findings if f.rule == "B-DEP-LOCK"]
        self.assertEqual([(f.path, f.line) for f in locks], [("uv.lock", 2)])
        self.assertIn("11.1.0", locks[0].message)
        self.assertIn("bittensor>=11.3.16,<11.4", locks[0].suggestion)

    def test_a_pin_that_already_excludes_10_is_not_reopened(self) -> None:
        # a project already pinned to 11 has nothing to cap: its findings are breakages
        result = scan(
            {
                "requirements.txt": "bittensor==11.3.16\n",
                "a.py": "import bittensor as bt\nbt.logging.info('x')\n",
            }
        )
        self.assertEqual(pairs(result), [("A-LOG-CALL", 2)])

    def test_dead_modules_the_guide_covers_get_its_advice(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "from bittensor.utils.weight_utils import process_weights_for_netuid\n"
                    "from bittensor.core.errors import SubstrateRequestException\n"
                    "from bittensor.core.extrinsics.serving import serve_extrinsic\n"
                    "from bittensor.core.chain_data.metagraph_info import SelectiveMetagraphIndex\n"
                    "from bittensor.utils.networking import ip__str__\n"
                    "w = bt.utils.weight_utils.process_weights_for_netuid(u, w, 1, st, mg)\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-MODULE", line) for line in range(2, 8)])
        advice = [f.suggestion for f in result.findings]
        self.assertIn("SetWeights", advice[0])
        self.assertIn("clips, normalizes and quantizes", advice[0])
        self.assertIn("result.error.code", advice[1])
        self.assertIn("bittensor.RpcConnectionError", advice[1])
        self.assertIn("subtensor.execute(intent, wallet)", advice[2])
        self.assertIn("no field selection", advice[3])
        self.assertEqual(advice[4], RULES["B-MODULE"].suggestion)  # no specific advice: keep a copy
        self.assertEqual(advice[5], advice[0])

    def test_names_the_guide_moves(self) -> None:
        # a renamed class keeps the file's own name, so its uses still work
        result = scan(
            {
                "a.py": (
                    "from bittensor.core.types import ExtrinsicResponse, BlockInfo\n"
                    "from bittensor.core.errors import BalanceUnitMismatchError\n"
                    "from bittensor.core.chain_data import NeuronInfo\n"
                )
            }
        )
        self.assertEqual(
            [(f.rule, f.line, f.suggestion) for f in result.findings],
            [
                ("B-MOVED", 1, "from bittensor import ExtrinsicResult as ExtrinsicResponse"),
                ("B-MOVED", 1, "from bittensor import BlockInfo"),
                ("B-MOVED", 2, "from bittensor import UnitMismatchError as BalanceUnitMismatchError"),
                ("B-MOVED", 3, "from bittensor import Neuron as NeuronInfo"),
            ],
        )
        self.assertIn("raise_for_failure()", result.findings[0].message)
        self.assertIn("explorer_url", result.findings[1].message)

    def test_a_name_at_the_top_that_moved_says_where(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "from bittensor import NeuronInfo, Balance\n"
                    "def of(neuron: bt.NeuronInfo, amount: bt.Balance) -> None: ...\n"
                    "bt.StakeInfo\n"
                )
            }
        )
        self.assertEqual(
            [(f.rule, f.line, f.suggestion, f.v11_ref) for f in result.findings],
            [
                ("B-MOVED", 2, "from bittensor import Neuron as NeuronInfo", "bittensor.Neuron"),
                ("B-MOVED", 3, "bittensor.Neuron", "bittensor.Neuron"),
                ("B-MOVED", 4, "bittensor.StakePosition", "bittensor.StakePosition"),
            ],
        )

    def test_what_the_new_place_of_a_name_lacks(self) -> None:
        # the import is one break; what stands below the name is another, which a new import does not mend
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "from bittensor.core.chain_data import NeuronInfo, AxonInfo\n"
                    "from bittensor.core.subtensor import Subtensor\n"
                    "from bittensor.utils.balance import Balance\n"
                    "NeuronInfo.get_null_neuron()\n"
                    "NeuronInfo.from_vec_u8(b'')\n"
                    "NeuronInfo._neuron_dict_to_namespace({})\n"
                    "Subtensor(config=None)\n"
                    "Balance.from_float(1.0)\n"
                    "Balance.from_tao(1.0)\n"  # has it
                    "bt.StakeInfo.from_dict({})\n"
                    "bt.core.subtensor.Subtensor(config=None)\n"
                    "AxonInfo.from_string('')\n"  # the import says it
                    "AxonInfo.from_vec_u8(b'')\n"  # bittensor 10 had none either
                    "Subtensor.add_args(None)\n"
                    "bt.core.subtensor.Subtensor.add_args(None)\n"
                )
            }
        )
        found = {f.line: (f.rule, f.message, f.suggestion) for f in result.findings if f.line > 4}
        old, new = "bittensor.core.chain_data.NeuronInfo", "bittensor.Neuron"
        unknown = RULES["B-UNKNOWN"].suggestion
        self.assertEqual(
            {line: found[line] for line in (5, 6, 7, 9, 14)},
            {
                5: ("B-UNKNOWN", f"{old} moved to {new} in 11.3, which has no get_null_neuron.", unknown),
                6: (
                    "B-UNKNOWN",
                    f"{old} moved to {new} in 11.3, which has no from_vec_u8, and 10.5.0's has none either.",
                    unknown,
                ),
                7: (
                    "B-UNKNOWN",
                    f"{old} moved to {new} in 11.3, which has no _neuron_dict_to_namespace, and 10.5.0's has "
                    "none either.",
                    unknown,
                ),
                9: (
                    "B-UNKNOWN",
                    "bittensor.utils.balance.Balance moved to bittensor.Balance in 11.3, which has no from_float.",
                    unknown,
                ),
                14: (
                    "B-UNKNOWN",
                    "bittensor.core.chain_data.AxonInfo.from_vec_u8 is not in bittensor 11.3.16, and not in "
                    "10.5.0 either.",
                    unknown,
                ),
            },
        )
        self.assertEqual(found[8][0], "B-SIGNATURE")
        self.assertIn("bittensor.Subtensor(", found[8][1])
        self.assertIn("config", found[8][1])
        rule, message, suggestion = found[11]  # in one finding, and the advice names nothing that is not there
        self.assertEqual((rule, suggestion), ("B-MOVED", "bittensor.StakePosition"))
        self.assertTrue(message.endswith(" are gone. There it has no from_dict."), message)
        rule, message, suggestion = found[12]
        self.assertEqual((rule, suggestion), ("B-MOVED", "bittensor.Subtensor"))
        self.assertRegex(message, r" In 11\.3 bittensor\.Subtensor\(.+\) does not accept config=\.$")
        self.assertEqual([found[line][0] for line in (15, 16)], ["C-CONFIG"] * 2)
        self.assertEqual(set(found), {5, 6, 7, 8, 9, 11, 12, 14, 15, 16})

    def test_a_name_without_a_new_name_says_what_does_its_job(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "from bittensor.core.chain_data import AxonInfo, MetagraphInfo\n"
                    "from bittensor.core.axon import FastAPIThreadedServer\n"
                    "def of(axon: bt.AxonInfo) -> None: ...\n"
                    "from bittensor.mock.wallet_mock import get_mock_wallet\n"
                    "from bittensor.utils import nothing_known_of_this\n"
                )
            }
        )
        self.assertEqual(
            [(f.rule, f.line, f.v11_ref) for f in result.findings],
            [
                ("B-MODULE", 2, "bittensor.MetagraphNeuron.axon"),
                ("B-MODULE", 2, None),
                ("B-MODULE", 3, None),
                ("B-UNKNOWN", 4, "bittensor.MetagraphNeuron.axon"),
                ("B-UNKNOWN", 5, None),
                ("B-MODULE", 6, None),
            ],
        )
        axon, metagraph, server, same_axon, mock, other = (f.suggestion for f in result.findings)
        self.assertEqual(axon, same_axon)
        self.assertIn("ip:port", axon)
        self.assertIn("subtensor.subnets.metagraph(netuid)", metagraph)
        self.assertEqual(server, RULES["C-NEURON"].suggestion)
        self.assertIn("unittest.mock", mock)
        self.assertEqual(other, RULES["B-MODULE"].suggestion)

    def test_a_template_is_offered_only_when_the_call_fits_the_11_signature(self) -> None:
        # 11.3.16 namespace reads take block by keyword only, and neurons.uid needs a netuid:
        # copying such a call's arguments into the template would give code that fails.
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "st = bt.Subtensor()\n"
                    "a = st.get_hotkey_owner(hk, block=100)\n"
                    "b = st.get_hotkey_owner(hk, 100)\n"
                    "c = st.is_hotkey_registered(hk)\n"
                    "d = st.is_hotkey_registered(hotkey_ss58=hk, netuid=1)\n"
                    "e = st.get_balance(*args)\n"
                )
            }
        )
        self.assertEqual(
            [(f.line, f.suggestion) for f in result.findings],
            [
                (3, "st.neurons.hotkey_owner(hk, block=100)"),
                (4, "use bittensor.Subtensor.neurons.hotkey_owner"),
                (5, "use bittensor.Subtensor.neurons.uid"),
                (6, "st.neurons.uid(hotkey_ss58=hk, netuid=1) is not None"),
                (7, "st.balances.get(*args)"),  # unpacked arguments: cannot tell, keep the template
            ],
        )

    def test_members_whose_meaning_changed_in_11(self) -> None:
        # subtensor.neurons and subtensor.weights are 10.x methods but 11.3.16 namespaces, and
        # query_map takes one (pallet, item) pair where 10.x took module and name. The names
        # exist in both versions, so only a 10.x-style use is reported.
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "st = bt.Subtensor()\n"
                    "a = st.neurons(netuid=1)\n"
                    "b = st.weights(1, mechid=0)\n"
                    'c = st.query_map("SubtensorModule", "Keys", [1])\n'
                    'd = st.query_map(module="SubtensorModule", name="Keys")\n'
                    "e = st.neurons.all(1)\n"
                    "f = st.weights.weights(1)\n"
                    "g = st.query_map(bt.storage.SubtensorModule.Keys, [1])\n"
                    'h = st.query_map(("SubtensorModule", "Keys"), [1])\n'
                    "i = st.neurons\n"
                )
            }
        )
        self.assertEqual(
            [(f.rule, f.line, f.suggestion) for f in result.findings],
            [
                ("B-SUBTENSOR", 3, "st.neurons.all(netuid=1, lite=False)"),
                ("B-SUBTENSOR", 4, "st.weights.weights(1, mechid=0)"),
                ("B-SUBTENSOR", 5, "use bittensor.Subtensor.query_map"),
                ("B-SUBTENSOR", 6, "use bittensor.Subtensor.query_map"),
            ],
        )
        neurons, weights, query_map = (f.message for f in result.findings[:3])
        self.assertIn("Subtensor.neurons changed in bittensor 11.3", neurons)
        self.assertIn(".raw", neurons)
        self.assertIn("sum to 1", weights)
        self.assertIn('("SubtensorModule", name)', query_map)

    def test_the_guides_read_and_transaction_rows(self) -> None:
        # rows of the guide's read and transaction tables, with the differences the 11.3.16
        # source shows: return types and units, and unstake_all's wider reach
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "st = bt.Subtensor()\n"
                    "p = st.get_subnet_price(1)\n"
                    "e = st.subnet_exists(netuid=1)\n"
                    "m = st.max_weight_limit(netuid=1)\n"
                    "n = st.min_allowed_weights(netuid)\n"
                    "t = st.tempo(1)\n"
                    "b = st.get_block_info(block_hash=h)\n"
                    "c = st.get_children(hk, 1)\n"
                    "st.serve_axon(netuid=1, axon=axon)\n"
                    "st.unstake_all(wallet, 1, hk)\n"
                    "st.commit_weights(wallet, 1, salt, uids, w)\n"
                    "x = st.get_total_subnets()\n"
                    "u = st.get_neuron_for_pubkey_and_subnet(hotkey_ss58=hk, netuid=1)\n"
                )
            }
        )
        self.assertEqual(
            [(f.line, f.suggestion) for f in result.findings],
            [
                (3, "st.prices.alpha_price(1)"),
                (4, "use bittensor.Subtensor.query"),
                (5, "st.hyperparameters.max_weight_limit(netuid=1) / 65535"),
                (6, "st.hyperparameters.min_allowed_weights(netuid)"),
                (7, "st.subnets.info(1).tempo"),
                (8, "use bittensor.Subtensor.block_info"),
                (9, "st.delegation.children(hk, 1)"),
                (10, "use bittensor.ServeAxon"),
                (11, "use bittensor.RemoveStake"),
                (12, "use bittensor.CommitWeights"),
                (13, "len(st.subnets.all())"),
                (14, "use bittensor.Subtensor.neurons.uid"),
            ],
        )
        notes = {f.line: f.message for f in result.findings}
        for line, text in (
            (3, "tao_per_alpha"),
            (4, "bittensor.storage.SubtensorModule.NetworksAdded"),
            (4, "subtensor.subnets.subnet(netuid) returns an object for every number"),
            (5, "dividing by 65535 gives the fraction 10.x returned"),
            (8, "no block_hash argument"),
            (9, "raw u64"),
            (10, "ip=ip, port=port"),
            (11, "every subnet"),
            (11, 'amount_alpha="all"'),
            (12, "no salt"),
            (14, "subtensor.subnets.metagraph(netuid).neuron(uid)"),
        ):
            self.assertIn(text, notes[line], line)

    def test_the_guides_connect_row_for_initialize(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import asyncio\n"
                    "from bittensor import AsyncSubtensor\n"
                    "async def main():\n"
                    "    sub = AsyncSubtensor(network='test')\n"
                    "    await asyncio.wait_for(sub.initialize(), timeout=5)\n"
                )
            }
        )
        finding = [f for f in result.findings if f.line == 5][0]
        self.assertEqual(finding.suggestion, "use bittensor.Subtensor")
        self.assertIn("async with bittensor.Subtensor(network) as client:", finding.message)

    def test_rows_quoted_from_the_guide_say_so(self) -> None:
        # rows whose 11.3.16 target the source confirms get a template; the rest repeat the
        # guide's target and say that the guide is the source
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "st = bt.Subtensor()\n"
                    "a = st.get_stake_info_for_coldkey(ck)\n"
                    "b = st.is_hotkey_registered_on_subnet(hk, 1)\n"
                    "c = st.is_hotkey_registered_any(hk)\n"
                    "d = st.get_existential_deposit(block=5)\n"
                    "st.add_liquidity(wallet, 1, 10, 0, 1)\n"
                    "st.update_cap_crowdloan(wallet, 3, 100)\n"
                    "st.announce_coldkey_swap(wallet, new)\n"
                )
            }
        )
        self.assertEqual(
            [(f.line, f.suggestion) for f in result.findings],
            [
                (3, "use bittensor.Subtensor.staking.stake_for_coldkey"),
                (4, "st.neurons.uid(hk, 1) is not None"),
                (5, "bool(st.neurons.netuids_for_hotkey(hk))"),
                (6, "use bittensor.Subtensor.balances.existential_deposit"),
                (7, "Remove the call: the chain no longer has this feature."),
                (8, "use bittensor.UpdateCrowdloanCap"),
                (9, "use bittensor.SwapColdkey"),
            ],
        )
        notes = {f.line: f.message for f in result.findings}
        self.assertIn(
            "The migration guide maps it to subtensor.staking.stake_for_coldkey(coldkey_ss58=...)",
            notes[3],
        )
        self.assertIn("takes no block argument", notes[6])
        self.assertIn("The migration guide lists it as removed", notes[7])
        self.assertIn("no longer takes new announcements", notes[9])

    def test_a_call_that_does_not_fit_its_11_target_says_why(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "st = bt.Subtensor()\n"
                    "a = st.get_hotkey_owner(hk, block_hash=h)\n"
                    "b = st.is_hotkey_registered(hk)\n"
                    "c = st.get_hotkey_owner(hk, 100)\n"
                    "d = st.get_hotkey_owner(hk, block=100)\n"
                )
            }
        )
        messages = [f.message for f in result.findings]
        owner = "In 11.3 bittensor.Subtensor.neurons.hotkey_owner(hotkey_ss58, *, block)"
        self.assertTrue(messages[0].endswith(f"{owner} does not accept block_hash=."), messages[0])
        self.assertTrue(
            messages[1].endswith(
                "In 11.3 bittensor.Subtensor.neurons.uid(hotkey_ss58, netuid, *, block) needs "
                "netuid, which this call leaves out."
            ),
            messages[1],
        )
        self.assertTrue(
            messages[2].endswith(
                f"{owner} takes at most 1 positional argument(s); this call passes 2."
            ),
            messages[2],
        )
        self.assertNotIn("In 11.3", messages[3])  # it fits: the template is the suggestion


class V11CodeTests(unittest.TestCase):
    """Code already written for 11.3.16 is checked too, one level into the client's namespaces."""

    def test_an_invented_namespace_method_is_unknown(self) -> None:
        result = scan(
            {"a.py": 'import bittensor as bt\nsub = bt.Subtensor("finney")\nsub.subnets.metagraf(1)\n'}
        )
        self.assertEqual(pairs(result), [("B-UNKNOWN", 3)])
        self.assertEqual(
            result.findings[0].message,
            "bittensor.Subtensor.subnets.metagraf is not in bittensor 11.3.16, and not in 10.5.0 either.",
        )
        self.assertEqual(result.findings[0].confidence, "certain")

    def test_a_namespace_call_that_does_not_fit_its_signature(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    'sub = bt.Subtensor("finney")\n'
                    'sub.subnets.metagraph(1, colour="red")\n'
                )
            }
        )
        self.assertEqual(pairs(result), [("B-SIGNATURE", 3)])
        self.assertEqual(
            result.findings[0].message,
            "In 11.3 bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding) "
            "does not accept colour=.",
        )

    def test_correct_v11_code_has_no_findings(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    'sub = bt.Subtensor("finney")\n'
                    "graph = sub.subnets.metagraph(1)\n"
                    'uid = sub.neurons.uid("hk", 1)\n'
                    "now = sub.block\n"
                    "view = sub.subnets._view\n"
                    "async def main():\n"
                    '    async with bt.Subtensor("finney") as c:\n'
                    "        await c.subnets.metagraph(1)\n"
                    "        await c.block()\n"
                ),
                "requirements.txt": "bittensor>=11.1,<12\n",
            }
        )
        self.assertEqual(pairs(result), [])

    def test_the_async_client_is_checked_as_client(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "async def main():\n"
                    '    async with bt.Subtensor("finney") as c:\n'
                    "        await c.subnets.metagraf(1)\n"
                    '    d = await bt.Subtensor("finney")\n'
                    "    await d.subnets.metagraf(2)\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-UNKNOWN", 4), ("B-UNKNOWN", 6)])
        self.assertEqual(
            [finding.message for finding in result.findings],
            ["bittensor.Client.subnets.metagraf is not in bittensor 11.3.16, and not in 10.5.0 either."] * 2,
        )

    def test_a_member_called_directly_gets_the_signature_check_once(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    'sub = bt.Subtensor("finney")\n'
                    "sub.close(1)\n"
                    'sub.query_map("SubtensorModule", "Uids", [1])\n'
                )
            }
        )
        self.assertEqual(pairs(result), [("B-SIGNATURE", 3), ("B-SUBTENSOR", 4)])
        self.assertEqual(
            result.findings[0].message,
            "In 11.3 bittensor.Subtensor.close() takes at most 0 positional argument(s); "
            "this call passes 1.",
        )

    def test_a_namespace_call_that_leaves_out_a_required_argument(self) -> None:
        result = scan(
            {"a.py": 'import bittensor as bt\nsub = bt.Subtensor("finney")\nuid = sub.neurons.uid("hk")\n'}
        )
        self.assertEqual(pairs(result), [("B-SIGNATURE", 3)])
        self.assertEqual(
            result.findings[0].message,
            "In 11.3 bittensor.Subtensor.neurons.uid(hotkey_ss58, netuid, *, block) needs netuid, "
            "which this call leaves out.",
        )

    def test_a_client_known_by_name_reports_with_name_confidence(self) -> None:
        result = scan(
            {"a.py": "import bittensor as bt\ndef f(subtensor):\n    return subtensor.subnets.metagraf(1)\n"}
        )
        self.assertEqual(pairs(result), [("B-UNKNOWN", 3)])
        self.assertEqual(result.findings[0].confidence, "name")

    def test_calling_the_block_property(self) -> None:
        # `block` is a property on the blocking client and a method on the async one
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "sub = bt.Subtensor()\n"
                    "now = sub.block()\n"
                    "ok = sub.block\n"
                )
            }
        )
        self.assertEqual(pairs(result), [("B-SIGNATURE", 3)])
        finding = result.findings[0]
        self.assertEqual((finding.suggestion, finding.v11_ref), ("sub.block", "bittensor.Subtensor.block"))
        self.assertIn("is a property", finding.message)

    def test_a_block_call_in_code_that_asks_first_is_not_reported(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import asyncio\n"
                    "import bittensor as bt\n"
                    "def head(sub: bt.Subtensor):\n"
                    "    if not callable(sub.block):\n"
                    "        return sub.block\n"
                    "    return sub.block()\n"
                    "async def wait(subtensor):\n"
                    "    return await asyncio.wait_for(subtensor.block(), 5)\n"
                    "def plain(subtensor):\n"
                    "    return subtensor.block()\n"
                    "def fake(subtensor):\n"  # known by its name only, and nothing 10.x had
                    "    return subtensor.finalized_block()\n"
                )
            }
        )
        self.assertEqual([p for p in pairs(result) if p[0] == "B-SIGNATURE"], [("B-SIGNATURE", 10)])

    def test_a_guarded_or_awaited_block_call_is_not_reported(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "sub = bt.Subtensor()\n"
                    "a = sub.block() if callable(sub.block) else sub.block\n"
                    "b = sub.block if isinstance(sub.block, int) else sub.block()\n"
                    "if callable(getattr(sub, 'block', None)):\n"
                    "    c = sub.block()\n"
                    "async def head(subtensor):\n"
                    "    async with bt.Subtensor() as client:\n"
                    "        d = await client.block()\n"
                    "    return await subtensor.block()\n"
                )
            }
        )
        self.assertEqual([p for p in pairs(result) if p[0] == "B-SIGNATURE"], [])

    def test_a_constant_of_the_native_package_is_checked(self) -> None:
        # bittensor.CRYPTO_SR25519 comes from bittensor-core. The index has the name, and a
        # constant read whole has nothing else to check; what is reached through it does.
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "from bittensor import CRYPTO_ED25519\n"
                    "kind = bt.CRYPTO_SR25519\n"
                    "bits = bt.CRYPTO_SR25519.bit_length()\n"
                )
            }
        )
        self.assertEqual(pairs(result), [])
        self.assertEqual([item.line for item in result.unchecked], [4])

    def test_native_references_are_listed_as_unchecked(self) -> None:
        result = scan(
            {"a.py": 'from bittensor.sp_core import Keypair\npair = Keypair.create_from_uri("x")\n'}
        )
        self.assertEqual(pairs(result), [])
        self.assertEqual(
            [(item.path, item.line, item.message) for item in result.unchecked],
            [
                ("a.py", 1, "bittensor.sp_core.Keypair"),
                ("a.py", 2, "bittensor.sp_core.Keypair.create_from_uri"),
            ],
        )
        self.assertNotIn("unchecked", to_dict(result))


class WrittenFor11Tests(unittest.TestCase):
    """What a file uses that only bittensor 11 has: such a file must not get bittensor 10's names back."""

    def newer(self, code: str) -> dict[str, int]:
        return scan_source(SDK, "a.py", f"import bittensor as bt\n{code}").newer

    def test_names_and_members_of_a_client_from_here(self) -> None:
        self.assertEqual(self.newer("bt.SetWeights\nbt.Subtensor().finalized_block\n"),
                         {"SetWeights": 2, "Subtensor.finalized_block": 3})
        self.assertEqual(self.newer("bt.Balance.from_tao(1)\nbt.Subtensor().block\nbt.logging\n"), {})

    def test_what_a_namespace_of_the_client_has(self) -> None:
        # bittensor 10's client has none, so whose the object is does not matter
        code = (
            "def run(sub, self):\n"
            "    sub.subnets.metagraph(1)\n"
            "    self.chain_client.prices.alpha_prices()\n"
            "    await_me(self.sub.weights.weights)\n"
        )
        self.assertEqual(
            self.newer(code),
            {"subnets.metagraph": 3, "prices.alpha_prices": 4, "weights.weights": 5},
        )
        self.assertEqual(self.newer("bt.Subtensor().subnets.metagraph(1)\n")["subnets.metagraph"], 2)

    def test_what_may_be_something_else(self) -> None:
        for code in (
            "settings.subtensor.endpoint",  # an object known by nothing but its name
            "subtensor.finalized_block",
            "client.finalized_block",
            "state.balances.get(uid)",  # a dictionary
            "api.subnets.subnet(1)",  # bittensor 10's own grouped client had these
            "api.chain.tx_rate_limit()",
            "x.subnets.metagraph = 1",
            "x.subnets.nothing",
            "x.subnets",
        ):
            with self.subTest(code):
                self.assertEqual(self.newer(f"{code}\n"), {})

    def test_a_repository_with_findings_in_such_code_only(self) -> None:
        new = "import bittensor as bt\nbt.SetWeights\nfrom bittensor_wallet import Keypair\n"
        old = "import bittensor as bt\nbt.Subtensor().get_current_block()\n"
        for expected, files in (
            (True, {"a.py": new}),
            (False, {"a.py": old}),
            (False, {"a.py": new.replace("from bittensor_wallet import Keypair\n", "")}),  # no finding at all
            (False, {"a.py": new, "b.py": old}),
            (True, {"a.py": new, "b.py": old, "requirements.txt": "bittensor==11.3.7\n"}),
            (False, {"a.py": new, "b.py": old, "requirements.txt": "bittensor==10.5.0\n"}),
            (False, {"n/a.py": new, "n/requirements.txt": "x\n", "o/b.py": old, "o/requirements.txt": "x\n"}),
            (True, {"n/a.py": new, "n/requirements.txt": "x\n", "o/b.py": "import bittensor\n", "o/setup.py": ""}),
        ):
            with self.subTest(files):
                self.assertIs(scan(files).for_11, expected)

    def test_the_grouped_client_of_10_is_named_as_11_names_it(self) -> None:
        for path in GROUPED:
            self.assertIsNotNone(SDK.r11(f"bittensor.Subtensor.{path}"), path)


class MovedAlreadyTests(unittest.TestCase):
    """Repositories on bittensor 11 that keep bittensor 10's names for themselves: their code works as it is."""

    PIN = {"requirements.txt": "bittensor>=11.3.16,<12\n"}

    def test_a_name_that_the_repository_puts_into_the_package(self) -> None:
        compat = (
            "import bittensor as bt; from bittensor.wallet import Wallet\n"
            "class Log: ...\n"
            "class Synapse: ...\n"
            "def install():\n"
            "    bt.logging = Log()\n"
            "    if not hasattr(bt, 'Synapse'):\n"
            "        bt.Synapse = Synapse\n"
            "    bt.Subtensor.add_args = staticmethod(print)\n"
            "    Wallet.add_args = staticmethod(print)\n"
        )
        use = (
            "import bittensor as bt\nfrom bittensor import Synapse\nbt.logging.info('x')\nbt.Subtensor.add_args(1); bt.Wallet.add_args(1)\n"
            "class P(bt.Synapse): ...\nbt.Axon()\n"
        )
        result = scan({"pkg/compat.py": compat, "pkg/use.py": use})
        self.assertEqual([(f.path, f.rule, f.line) for f in result.findings], [("pkg/use.py", "C-NEURON", 6)])
        notes = [note for note in result.notes if note.kind == "own-name"]
        self.assertEqual([(note.path, note.line) for note in notes], [("pkg/compat.py", line) for line in (5, 7, 8, 9)])
        self.assertIn("bittensor.logging", notes[0].message)

    def test_what_is_no_such_name(self) -> None:
        use = "import bittensor as bt\nbt.logging.info('x')\n"
        for path, code in (
            ("tests/conftest.py", "import bittensor as bt\nbt.logging = None\n"),  # only while the tests run
            ("a.py", "import bittensor as bt\nbt.logging.level = 3\n"),  # there is no bt.logging to set it on
            ("a.py", "import other as bt\nbt.logging = 3\n"),
        ):
            with self.subTest(code):
                result = scan({path: code, "use.py": use})
                self.assertIn(("use.py", 2), [(f.path, f.line) for f in result.findings])

    def test_what_a_namespace_of_11_has(self) -> None:
        code = (
            "import bittensor as bt\n"
            "class C:\n"
            "    def go(self, n):\n"
            "        self.client.hyperparameters.weights_rate_limit(n)\n"
            "        self.client.epochs.blocks_since_last_update(n, 1)\n"
        )
        self.assertEqual(pairs(scan({"a.py": code})), [])

    def test_a_field_of_the_repository_s_own_class(self) -> None:
        own = "class Hyper:\n    tempo: int\n    weights_rate_limit: int = 0\n"
        use = "import bittensor as bt\ndef f(hp):\n    return hp.weights_rate_limit\n"
        self.assertEqual(pairs(scan({"own.py": own, "a.py": use})), [])
        self.assertEqual(pairs(scan({"a.py": use})), [("B-SUBTENSOR", 3)])
        called = use.replace("rate_limit\n", "rate_limit(1)\n")
        self.assertEqual(pairs(scan({"own.py": own, "a.py": called})), [("B-SUBTENSOR", 3)])

    def test_a_view_that_has_the_old_names(self) -> None:
        code = (
            "import bittensor as bt\n"
            "class View:\n"
            "    @property\n"
            "    def n(self): ...\n"
            "def f(self):\n"
            "    return self.metagraph.n\n"
        )
        self.assertEqual(pairs(scan({**self.PIN, "a.py": code})), [])
        kept = code.replace("class View", "class MetagraphView").replace("def n(self): ...", "def m(self): ...")
        self.assertEqual(pairs(scan({**self.PIN, "a.py": kept})), [])
        # without a requirement on 11 it may as well be bittensor 10's
        self.assertEqual(pairs(scan({"a.py": code})), [("B-METAGRAPH", 6)])

    def test_both_packages_are_asked_for(self) -> None:
        code = "import bittensor\nfrom bittensor_wallet import Keypair\n"
        both = "bittensor>=11.3.16,<12\nbittensor-wallet>=4.1\n"
        self.assertEqual(pairs(scan({"requirements.txt": both, "a.py": code})), [])
        self.assertEqual(pairs(scan({**self.PIN, "a.py": code})), [("B-WALLET", 2)])
        old = both.replace(">=11.3.16,<12", "==10.5.0")
        self.assertIn(("B-WALLET", 2), pairs(scan({"requirements.txt": old, "a.py": code})))

    def test_an_import_with_a_way_out(self) -> None:
        new, old = "from bittensor.sp_core import Keypair", "from bittensor import Keypair"
        wallet = "from bittensor_wallet import Keypair"
        for first, second, expected in (
            (new, old, []), (old, new, []), (wallet, new, []), (new, wallet, []),
            (old, "Keypair = None", [("B-MOVED", 2)]),
            (old, wallet, [("B-MOVED", 2), ("B-WALLET", 4)]),
            ("from bittensor.sp_core import Nothing", old, [("B-MOVED", 4), ("B-UNKNOWN", 2)]),
        ):
            with self.subTest(first=first, second=second):
                code = f"try:\n    {first}\nexcept ImportError:\n    {second}\n"
                self.assertEqual(sorted(pairs(scan({"b.py": "import bittensor\n", "a.py": code}))), expected)
        code = f"try:\n    {new}\nexcept KeyError:\n    {old}\n"
        self.assertEqual(pairs(scan({"a.py": code})), [("B-MOVED", 4)])
        code = "try:\n    {}\nexcept ImportError:\n    try:\n        {}\n    except ImportError:\n        raise\n"
        self.assertEqual(pairs(scan({"b.py": "import bittensor\n", "a.py": code.format(new, wallet)})), [])
        self.assertEqual(pairs(scan({"a.py": code.format(old, wallet)})), [("B-MOVED", 2), ("B-WALLET", 5)])

    def test_nothing_but_an_earlier_release_of_11(self) -> None:
        lock = '[[package]]\nname = "bittensor"\nversion = "11.3.0"\n'
        files = {"requirements.txt": "bittensor==11.3.7\n", "uv.lock": lock, "a.py": "import bittensor\n"}
        result = scan(files)
        self.assertEqual((pairs(result), result.exit_code), ([], 0))
        notes = [(note.path, note.line) for note in result.notes if note.kind == "earlier-11"]
        self.assertEqual(notes, [("requirements.txt", 1), ("uv.lock", 2)])
        result = scan({**files, "b.py": "import bittensor as bt\nbt.logging.info('x')\n"})
        self.assertEqual({f.rule for f in result.findings}, {"A-DEP-PIN", "B-DEP-LOCK", "A-LOG-CALL"})


class AdaptedClientElsewhereTests(unittest.TestCase):
    def test_a_file_that_takes_only_a_helper_from_the_package(self) -> None:
        """Its client is made by the files that have the adapter by now."""
        code = (
            "def f(self):\n"
            "    from bittensor.core.extrinsics.pallets import SubtensorModule\n"
            "    return self.subtensor.get_current_block()\n"
        )
        files = {"main.py": "from bittensor_v10 import Subtensor\n", "a.py": code}
        files["bittensor_v10.py"] = adapter.text(adapter.CORE)
        self.assertEqual(pairs(scan(files)), [("B-MODULE", 2)])
        files["a.py"] = code.replace("def f", "from bittensor import Subtensor\ndef f")
        self.assertIn(("A-BLOCK", 4), pairs(scan(files)))


class V11RefTests(unittest.TestCase):
    """Each finding names the 11.3 replacement it points at (the task list's target)."""

    SOURCE = (
        "import bittensor as bt\n"  # 1
        "from bittensor import AsyncSubtensor\n"  # 2
        "sub = bt.Subtensor(network='finney')\n"  # 3
        "mg = sub.metagraph(1)\n"  # 4
        "b = sub.get_current_block()\n"  # 5
        "s = mg.S\n"  # 6
        "mg.sync(subtensor=sub)\n"  # 7
        "n = mg.n\n"  # 8
        "w = bt.Wallet(config=cfg)\n"  # 9
        "axon = bt.Axon(wallet=w)\n"  # 10
        "dendrite = bt.Dendrite(wallet=w)\n"  # 11
        "class X(bt.Synapse):\n"  # 12
        "    pass\n"  # 13
        "from bittensor.utils.balance import Balance\n"  # 14
        "g = bt.Metagraph(netuid=1)\n"  # 15
        "async def f():\n"  # 16
        "    async with bt.AsyncSubtensor(network='finney') as st:\n"  # 17
        "        await st.get_current_block()\n"  # 18
        "        await st.set_weights(wallet=w, netuid=1, uids=[], weights=[])\n"  # 19
    )
    EXPECTED = {
        ("B-ASYNC", 2): "bittensor.Subtensor",
        ("B-SUBTENSOR", 4): "bittensor.Subtensor.subnets.metagraph",
        ("A-BLOCK", 5): "bittensor.Subtensor.block",
        ("B-METAGRAPH", 6): "bittensor.MetagraphNeuron.total_stake",
        ("B-METAGRAPH", 7): "bittensor.Subtensor.subnets.metagraph",
        ("B-METAGRAPH", 8): "bittensor.Metagraph.num_uids",
        ("B-SIGNATURE", 9): "bittensor.Wallet",
        ("C-NEURON", 10): "bittensor.ServeAxon",
        ("C-NEURON", 11): "bittensor.http_auth.sign",
        ("C-NEURON", 12): "bittensor.http_auth.verify",
        ("B-MOVED", 14): "bittensor.Balance",
        ("B-METAGRAPH", 15): "bittensor.Subtensor.subnets.metagraph",
        ("B-ASYNC", 17): "bittensor.Subtensor",
        ("B-SUBTENSOR", 18): "bittensor.Client.block",
        ("B-SUBTENSOR", 19): "bittensor.SetWeights",
    }

    def test_findings_name_their_v11_target(self) -> None:
        from auditor.migrate.scan import load_sdk

        sdk = load_sdk()
        result = scan({"a.py": self.SOURCE})
        found = {(f.rule, f.line): f.v11_ref for f in result.findings}
        for key, ref in self.EXPECTED.items():
            self.assertIn(key, found)
            self.assertEqual(found[key], ref, key)
            self.assertIsNotNone(sdk.r11(ref), ref)
        self.assertIn("v11_ref", to_dict(result)["findings"][0])

    def test_v11_ref_none_without_target(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "bt.logging.set_debug(True)\n"
                    "cfg = bt.Config(parser)\n"
                    "getattr(bt, name)\n"
                    'bt.logging.info("hi")\n'
                )
            }
        )
        self.assertEqual(
            [(f.rule, f.v11_ref) for f in result.findings],
            [("B-LOG-CONFIG", None), ("C-CONFIG", None), ("U-DYNAMIC", None), ("A-LOG-CALL", None)],
        )
