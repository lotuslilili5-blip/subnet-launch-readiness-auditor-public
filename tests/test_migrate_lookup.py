"""`migrate lookup NAME`: what a name of bittensor 10 is in bittensor 11. Offline, from the indexes of both."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from auditor.__main__ import main
from auditor.migrate.lookup import look_up, to_text
from auditor.migrate.rules import RULES
from auditor.migrate.scan import load_sdk

SDK = load_sdk()
GENERAL = {RULES[rule].suggestion for rule in ("B-UNKNOWN", "B-MODULE")}


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(["migrate", "lookup", *argv])
    return code, out.getvalue(), err.getvalue()


class MessageTests(unittest.TestCase):
    """The errors that bittensor 11.3 gives to code for 10, as Python prints them."""

    def test_the_name_that_an_error_is_about(self) -> None:
        cases = {
            "AttributeError: 'Subtensor' object has no attribute 'get_current_block'": "Subtensor.get_current_block",
            "AttributeError: type object 'Subtensor' has no attribute 'add_args'": "Subtensor.add_args",
            "AttributeError: 'Metagraph' object has no attribute 'axons'": "Metagraph.axons",
            "AttributeError: bittensor.Synapse was removed in v11 — v11 has no miner/validator networking": "Synapse",
            "module 'bittensor' has no attribute 'metagraph'": "metagraph",
            "ModuleNotFoundError: No module named 'bittensor.utils'": "utils",
            "ImportError: cannot import name 'Synapse' from 'bittensor' (/x/bittensor/__init__.py)": "Synapse",
            "ModuleNotFoundError: No module named 'bittensor_wallet'": "wallet",
            "TypeError: SyncClient.__init__() got an unexpected keyword argument 'config'": "Subtensor",
            "TypeError: Metagraph.__init__() missing 19 required positional arguments: 'mechid', 'name'": "Metagraph",
        }
        for asked, name in cases.items():
            with self.subTest(asked=asked):
                self.assertEqual(look_up(SDK, asked).name, look_up(SDK, f"bittensor.{name}").name)
                self.assertIn(name.rpartition(".")[2], look_up(SDK, asked).name)

    def test_a_whole_traceback(self) -> None:
        head = "Traceback (most recent call last):\n" + '  File "/x/a.py", line 3, in f\n    g()\n' * 200
        cases = {
            "from bittensor.core.chain_data import AxonInfo": "ModuleNotFoundError: No module named 'bittensor.core'",
            "bt.config(parser)": "TypeError: 'module' object is not callable",
            "from bittensor_wallet import Keypair": "ModuleNotFoundError: No module named 'bittensor_wallet'",
        }
        for (code, error), name in zip(
            cases.items(), ("bittensor.core.chain_data.AxonInfo", "bittensor.config", "bittensor.Keypair")
        ):
            asked = f'{head}  File "/x/a.py", line 9, in <module>\n    {code}\n    ~~~~^^^^\n{error}\n'
            with self.subTest(error=error):
                self.assertEqual(look_up(SDK, asked).name, name)

    def test_what_the_chain_says(self) -> None:
        found = look_up(SDK, "ChainError: SubtensorModule.IncorrectWeightVersionKey: ...")
        self.assertEqual(found.name, "bittensor.Subtensor.set_weights")
        self.assertIn("10005000", found.notes[0])

    def test_an_error_about_something_else(self) -> None:
        for asked in (
            "AttributeError: 'NoneType' object has no attribute 'block'",
            "ModuleNotFoundError: No module named 'torch'",
            "ImportError: cannot import name 'Synapse' from 'mine.protocol' (/x/protocol.py)",
            "TypeError: 'module' object is not callable",
            "ZeroDivisionError: division by zero",
        ):
            with self.subTest(asked=asked):
                found = look_up(SDK, asked)
                self.assertIsNone(found.name)
                self.assertIn("not about a name of bittensor", to_text(found))


class NameTests(unittest.TestCase):
    def test_every_spelling_of_a_name_is_understood(self) -> None:
        for asked in (
            "bittensor.Subtensor.get_current_block",
            "bt.Subtensor.get_current_block",
            "Subtensor.get_current_block",
            "subtensor.get_current_block()",
            "self.subtensor.get_current_block()",
            "await self.config.subtensor.get_current_block()",
            "bt.subtensor(network='finney', config=f(x)).get_current_block()",
            "bittensor_v10.Subtensor.get_current_block",
            "client.get_current_block",
            "get_current_block",
            " `get_current_block` ",
        ):
            with self.subTest(asked=asked):
                self.assertEqual(look_up(SDK, asked).name, "bittensor.Subtensor.get_current_block")

    def test_an_import_is_understood(self) -> None:
        for asked in (
            "from bittensor.utils.weight_utils import process_weights_for_netuid",
            "from bittensor.utils.weight_utils import process_weights_for_netuid as process",
            "bittensor.utils.weight_utils.process_weights_for_netuid",
            "process_weights_for_netuid",
        ):
            with self.subTest(asked=asked):
                found = look_up(SDK, asked)
                self.assertEqual(found.name, "bittensor.utils.weight_utils.process_weights_for_netuid")
        self.assertEqual(
            look_up(SDK, "import bittensor.core.chain_data as data").name, "bittensor.core.chain_data"
        )

    def test_what_took_the_place_of_a_name(self) -> None:
        found = look_up(SDK, "subtensor.get_current_block")
        self.assertEqual(found.in_10, "method bittensor.Subtensor.get_current_block()")
        self.assertIsNone(found.in_11)
        self.assertEqual(found.advice[0].suggestion, "subtensor.block")
        self.assertEqual(found.target, "property bittensor.Subtensor.block")
        self.assertTrue(found.in_adapter)

    def test_a_name_that_both_have(self) -> None:
        found = look_up(SDK, "Balance.from_tao")
        self.assertTrue(found.in_10 and found.in_11)
        self.assertEqual(found.advice, ())

    def test_a_name_that_both_have_with_other_arguments(self) -> None:
        found = look_up(SDK, "bt.Subtensor")
        self.assertIn("config", found.in_10)
        self.assertNotIn("config", found.in_11)
        self.assertIn("does not accept", found.advice[0].message)

    def test_a_name_that_only_11_has_comes_with_its_fields(self) -> None:
        found = look_up(SDK, "SetWeights")
        self.assertIsNone(found.in_10)
        self.assertRegex(found.in_11, r"^class bittensor\.SetWeights\(.*netuid.*uids.*weights")
        self.assertFalse(found.in_adapter)

    def test_a_name_that_neither_has(self) -> None:
        found = look_up(SDK, "subtensor.get_curent_block")
        self.assertIsNone(found.name)
        self.assertIn("bittensor.Subtensor.get_current_block", found.near)
        self.assertIsNone(look_up(SDK, "numpy.array").name)
        for nothing in ("", "()", "...", "bt.", "import", "1 + 1", "a" * 5000):
            self.assertIsNone(look_up(SDK, nothing).name, nothing)

    def test_no_name_of_10_is_left_without_a_word(self) -> None:
        names = [f"bittensor.{name}" for name in SDK.v10.names("bittensor") if not name.startswith("__")]
        for owner in ("Subtensor", "AsyncSubtensor", "Metagraph", "Axon", "Dendrite", "Synapse"):
            of_10 = SDK.r10(f"bittensor.{owner}")
            names += [
                f"bittensor.{owner}.{name}" for name in SDK.v10.members(of_10.qualname) if name[0] != "_"
            ]
        self.assertGreater(len(names), 500)
        silent, vague = [], []
        for name in names:
            found = look_up(SDK, name)
            self.assertEqual(found.name, name)
            self.assertTrue(found.in_10, name)
            if not found.in_11 and not found.advice:
                silent.append(name)
            if any(finding.suggestion in GENERAL for finding in found.advice):
                vague.append(name)
        self.assertEqual((silent, vague), ([], []))

    def test_what_stands_for_the_same_gets_the_same_advice(self) -> None:
        for names in (
            (
                "bt.AxonInfo",
                "bittensor.core.chain_data.AxonInfo",
                "bittensor.core.chain_data.axon_info.AxonInfo",
            ),
            ("bt.NeuronInfo", "bittensor.core.chain_data.NeuronInfo"),
            ("bt.SubnetNotExists", "bittensor.core.errors.SubnetNotExists"),
            ("bt.mock", "bittensor.utils.mock"),
        ):
            first, *others = (look_up(SDK, name) for name in names)
            for other in others:
                self.assertEqual(
                    (other.target, other.advice[0].v11_ref), (first.target, first.advice[0].v11_ref)
                )
                if (
                    first.advice[0].rule != "B-MOVED"
                ):  # an import line and a use are rewritten in different ways
                    self.assertEqual(other.advice[0].suggestion, first.advice[0].suggestion)

    def test_a_module_is_listed_without_what_it_imports_itself(self) -> None:
        members = look_up(SDK, "bittensor.settings").members
        self.assertIn("BLOCKTIME", members)
        self.assertFalse({"os", "Optional", "annotations"} & set(members), members)
        self.assertIn("ss58_decode", look_up(SDK, "bittensor.sp_core").members)  # bittensor-core's is its own

    def test_what_a_class_or_a_group_of_calls_has(self) -> None:
        self.assertIn("block", look_up(SDK, "Subtensor").members)
        self.assertIn("neurons", look_up(SDK, "subtensor.neurons").members)
        self.assertIn("sign", look_up(SDK, "bittensor.http_auth").members)
        self.assertEqual(look_up(SDK, "subtensor.block").members, ())


class TextTests(unittest.TestCase):
    def test_the_answer_reads_as_a_whole(self) -> None:
        text = to_text(look_up(SDK, "subtensor.get_current_block"))
        self.assertEqual(
            text.splitlines(),
            [
                "bittensor.Subtensor.get_current_block",
                "- bittensor 10.5.0: method bittensor.Subtensor.get_current_block()",
                "- bittensor 11.3.16: not there",
                "- Subtensor.get_current_block() is not in 11.3; the current block is the property Subtensor.block.",
                "- Instead: subtensor.block",
                "- In 11.3.16 that is: property bittensor.Subtensor.block",
                "- The adapter bittensor_v10.py has it, as it was in bittensor 10.",
            ],
        )

    def test_nothing_is_said_twice(self) -> None:
        text = to_text(look_up(SDK, "bt.u16_normalized_float"))
        self.assertEqual(
            text.splitlines()[1:4],
            [
                "- bittensor 10.5.0: function bittensor.u16_normalized_float(x)",
                "- bittensor 11.3.16: not there",
                "- Instead: It is x / 65535.",
            ],
        )

    def test_a_name_that_neither_has_is_not_guessed(self) -> None:
        text = to_text(look_up(SDK, "subtensor.get_curent_block"))
        self.assertIn("Neither bittensor 10.5.0 nor 11.3.16 has this name.", text)
        self.assertIn("bittensor.Subtensor.get_current_block", text)


class CommandTests(unittest.TestCase):
    def test_one_answer_for_each_name(self) -> None:
        code, out, err = run("subtensor.get_current_block", "bt.Axon")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("bittensor.Subtensor.get_current_block\n", out)
        self.assertIn("\n\nbittensor.Axon\n", out)

    def test_a_name_that_neither_has_is_exit_1(self) -> None:
        self.assertEqual(run("bt.Axon", "bt.NoSuchThing")[0], 1)

    def test_json(self) -> None:
        code, out, _err = run("bt.Axon", "--json")
        (answer,) = json.loads(out)["names"]
        self.assertEqual((code, answer["name"], answer["in_11"]), (0, "bittensor.Axon", None))
        self.assertEqual(answer["advice"][0]["rule"], "C-NEURON")

    def test_a_name_is_needed(self) -> None:
        self.assertEqual(run()[0], 3)


if __name__ == "__main__":
    unittest.main()
