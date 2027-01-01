"""tools/check_rules.py: a subnet's rules as the tool reads them, against the node's own list."""

import contextlib
import importlib.util
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor.rulebook import RULES
from tests.test_rulebook import HEAD, Past, one

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_rules", ROOT / "tools" / "check_rules.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def compact(number: int) -> bytes:
    for size, most in ((1, 6), (2, 14), (4, 30)):
        if number < 1 << most:
            return ((number << 2) | {1: 0, 2: 1, 4: 2}[size]).to_bytes(size, "little")
    size = max(4, (number.bit_length() + 7) // 8)
    return bytes([((size - 4) << 2) | 3]) + number.to_bytes(size, "little")


def entry(name: str, value) -> bytes:
    head = compact(len(name)) + name.encode()
    if isinstance(value, bool):
        return head + b"\0" + bytes([value])
    if name in ("burn_increase_mult", "collateral_drain_ratio"):
        return head + b"\7" + value.to_bytes(16, "little")
    return head + b"\3" + compact(value)


STANDARD = [3320329489486196244, 7563207292111677685, 7563207292111677686]
DEFAULTS = {
    "epoch_consensus": 0,
    "kappa": 32767,
    "immunity_period": 4096,
    "min_allowed_weights": 1024,
    "tempo": 360,
    "weights_version": 0,
    "weights_rate_limit": 100,
    "activity_cutoff_factor": 13889,
    "registration_allowed": True,
    "min_burn": 500_000,
    "max_burn": 100 * 10**9,
    "burn_half_life": 360,
    "burn_increase_mult": round(1.26 * 2**64),
    "bonds_moving_avg": 900_000,
    "max_regs_per_block": 1,
    "serving_rate_limit": 50,
    "max_validators": 128,
    "commit_reveal_period": 1,
    "commit_reveal_weights_enabled": True,
    "alpha_high": 58982,
    "alpha_low": 45875,
    "liquid_alpha_enabled": False,
    "yuma_version": 2,
    "subnet_is_active": False,
    "transfers_enabled": True,
    "bonds_reset_enabled": False,
    "owner_emission": STANDARD[0],
    "validator_emission": STANDARD[1],
    "miner_emission": STANDARD[2],
    "owner_cut_auto_lock_enabled": False,
    "min_childkey_take": 0,
    "collateral_lock_share": 0,
    "collateral_drain_ratio": 2**64,
    "gamma_enabled": False,
    "something_new": 5,  # a later runtime can add more
}


def described(rule, name=None, hasher=None, default=None) -> bytes:
    """An item as the chain's own catalogue has it."""
    known = {"identity": 6, "twox64": 5, "blake2": 2}[hasher or rule.hasher]
    head = compact(len(name or rule.item)) + (name or rule.item).encode()
    raw = default or stored(rule)
    return (
        head
        + bytes([raw is not None, 1, 4, known])
        + compact(40)
        + compact(1234)
        + compact(len(raw or b"\0"))
        + (raw or b"\0")
    )


def stored(rule) -> bytes | None:
    size = {"u8": 1, "flag": 1, "u16": 2, "u32": 4, "u64": 8, "fixed": 16}.get(rule.kind)
    if size:
        return int(rule.default).to_bytes(size, "little")
    if rule.kind == "who":
        return bytes(32)
    if rule.kind == "pair":
        return struct.pack("<2H", *rule.default)
    return b"\x14" + struct.pack("<5Q", *rule.default) if rule.kind == "split" else None


class Node(Past):
    def __init__(self, *steps, theirs=None, catalogue=None, **more):
        super().__init__(*steps, subnets=(7,), **more)
        self.theirs, self.catalogue = DEFAULTS | (theirs or {}), catalogue or {}

    def __call__(self, method, params):
        if method == "state_getMetadata":
            assert params == [hex(HEAD)]
            items = [described(rule, **self.catalogue.get(rule.item, {})) for rule in RULES]
            return (
                "0x"
                + (
                    b"meta\x0eTempo" + compact(5) + b"Tempo\x09" + b"..".join(items) + compact(5) + b"Kappa"
                ).hex()
            )
        if method != "state_call":
            return super().__call__(method, params)
        name, given, at = params
        assert (name, given, at) == (tool.API, "0x" + struct.pack("<H", 7).hex(), hex(HEAD)), params
        told = [entry(*some) for some in self.theirs.items()]
        return "0x" + (b"\1" + compact(len(told)) + b"".join(told)).hex()


class CheckTests(unittest.TestCase):
    def run_it(self, node, *arguments):
        said = io.StringIO()
        with mock.patch.object(tool, "node", return_value=node), contextlib.redirect_stdout(said):
            code = tool.main(list(arguments))
        return code, said.getvalue()

    def test_the_same_answer(self):
        node = Node((HEAD - 9, 7, "MinBurn", one(10**9, 8)), theirs={"min_burn": 10**9})
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            code, said = self.run_it(node, str(place))
            told = json.loads(place.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(
            (told["block"], told["subnets"], told["values"], told["same"]),
            (HEAD, 1, len(tool.THEIRS), len(tool.THEIRS)),
        )
        self.assertIn(f"{len(tool.THEIRS)} of {len(tool.THEIRS)}", said)
        self.assertEqual(told["not_compared"], sorted({rule.item for rule in RULES} - set(tool.THEIRS)))

    def test_another_value(self):
        code, said = self.run_it(Node(theirs={"tempo": 361}))
        self.assertEqual(code, 1)
        self.assertNotIn("subnet 7", said)
        self.assertIn(
            "subnet 7, Tempo: 360 here, 361 from the node",
            self.run_it(Node(theirs={"tempo": 361}), "--names")[1],
        )

    def test_a_default_that_the_chain_has_changed(self):
        self.assertEqual(self.run_it(Node(theirs={"immunity_period": 5000}))[0], 1)

    def test_the_catalogue_of_the_chain(self):
        code, said = self.run_it(Node())
        self.assertEqual(code, 0)
        self.assertIn(f"{len(RULES)} of {len(RULES)} rules have the name, the key and the default", said)
        for item, wrong in (
            ("MaxAllowedUids", {"name": "MaxUids"}),
            ("MechanismCountCurrent", {"hasher": "identity"}),
            ("ImmuneOwnerUidsLimit", {"default": b"\2\0"}),
            (
                "SubnetEmissionWeights",
                {"default": b"\x14" + struct.pack("<5Q", 0, 0, 1 << 62, 1 << 62, 1 << 62)},
            ),
            ("SubnetOwner", {"default": bytes(31) + b"\1"}),
            ("MechanismEmissionSplit", {"default": b"\4\1\0"}),
        ):
            with self.subTest(item):
                code, said = self.run_it(Node(catalogue={item: wrong}))
                self.assertEqual(code, 1)
                self.assertIn(f"{len(RULES) - 1} of {len(RULES)} rules have the name", said)
                self.assertIn(f"Not so: {item}\n", said)

    def test_a_name_that_is_gone(self):
        node = Node()
        del node.theirs["tempo"]
        self.assertEqual(self.run_it(node)[0], 1)


if __name__ == "__main__":
    unittest.main()
