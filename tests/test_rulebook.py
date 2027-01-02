"""The rules of a subnet: read, said in plain words, compared with the others', and when each was changed."""

from __future__ import annotations

import contextlib
import io
import json
import random
import struct
import unittest
from unittest import mock

from auditor import rulebook
from auditor.chain import KNOWN_RUNTIME, ChainError, storage_key, twox
from auditor.rulebook import RULES, Change, changes, common, history, read, said
from tests.fake_chain import five, text

HEAD = 9_830_000
DAY = 7200
UPGRADE = "0x" + (twox(b"System", 2) + twox(b"LastRuntimeUpgrade", 2)).hex()
BY = {rule.item: rule for rule in RULES}


def one(number: int, size: int) -> bytes:
    return number.to_bytes(size, "little")


class Past:
    """``ask`` for some subnets. ``steps``: (block, netuid, item, value): what is stored from that block on."""

    def __init__(self, *steps, born=None, upgrades=(), names=None, keeps=10**6, subnets=(7, 8, 9)) -> None:
        self.asked, self.keeps, self.upgrades, self.seen = [], keeps, upgrades, set()
        self.steps: dict[str, list[tuple[int, bytes | None]]] = {}
        born = {netuid: 1_000_000 for netuid in subnets} | dict(born or {})
        for netuid, block in born.items():
            self._put(block, storage_key("NetworksAdded", netuid), b"\1")
            self._put(block, storage_key("NetworkRegisteredAt", netuid), one(block, 8))
            name = (names or {}).get(netuid, f"Subnet {netuid}")
            self._put(block, storage_key("SubnetIdentitiesV3", netuid, "blake2"), text(name) + text(""))
        for block, netuid, item, value in steps:
            self._put(block, storage_key(item, netuid, BY[item].hasher), value)

    def _put(self, block: int, key: str, value: bytes | None) -> None:
        self.steps.setdefault(key, []).append((block, value))

    def at(self, key: str, block: int) -> bytes | None:
        if key == UPGRADE:
            return one(sum(up <= block for up in self.upgrades), 2)
        if key == rulebook.TIME_KEY:
            return one((1_700_000_000 + block * 12) * 1000, 8)
        return next((v for b, v in sorted(self.steps.get(key, []), key=lambda s: -s[0]) if b <= block), None)

    def __call__(self, method: str, params: list) -> object:
        self.asked.append(method)
        if method == "chain_getFinalizedHead":
            return hex(HEAD)
        if method == "chain_getBlockHash":
            blocks = params[0] if isinstance(params[0], list) else [params[0]]
            assert min(blocks) >= 0, "a node refuses this"
            return [hex(b) for b in blocks] if isinstance(params[0], list) else hex(params[0])
        block = int(params[-1], 16)
        self.seen.add(block)
        if HEAD - block > self.keeps:
            raise ChainError("the node gave no answer that can be read: State already discarded for BlockId")
        if method == "chain_getHeader":
            return {"number": hex(block)}
        if method == "state_getRuntimeVersion":
            return {"specVersion": KNOWN_RUNTIME}
        assert method == "state_queryStorageAt", method
        found = [(key, self.at(key, block)) for key in params[0]]
        return [{"changes": [[key, None if v is None else "0x" + v.hex()] for key, v in found]}]


class WordTests(unittest.TestCase):
    def test_every_rule_can_be_said_with_its_default(self) -> None:
        for rule in RULES:
            with self.subTest(rule.item):
                self.assertTrue(said(rule, read(rule, None)))
                self.assertIn(rule.whom, ("all", "miners", "validators", "both", "holders"))
                self.assertTrue(rule.means.endswith("."))
        self.assertEqual(len({rule.item for rule in RULES}), len(RULES))
        self.assertEqual(len({rule.name for rule in RULES}), len(RULES))

    def test_values_in_plain_words(self) -> None:
        for item, stored, words in (
            ("MinBurn", one(500_000, 8), "0.0005 TAO"),
            ("MinBurn", one(0, 8), "0 TAO"),
            ("MinBurn", one(999_999_999, 8), "1 TAO"),  # the last digit is the chain's own rounding
            ("MinBurn", one(7, 8), "0.000000007 TAO"),
            ("MaxBurn", one(2**64 - 1, 8), "no limit"),
            ("MaxBurn", one(3_000 * 10**9, 8), "3,000 TAO"),
            ("NetworkRegistrationAllowed", b"\0", "closed"),
            ("ImmunityPeriod", one(4096, 2), "4,096 blocks (14 hours)"),
            ("ImmunityPeriod", one(65535, 2), "65,535 blocks (9.1 days)"),
            ("BurnHalfLife", one(1, 2), "1 block (12 seconds)"),
            ("BurnHalfLife", one(120, 2), "120 blocks (24 minutes)"),
            ("BurnIncreaseMult", one(int(1.05 * 2**64), 16), "1.05"),
            ("CollateralLockShare", one(32768, 2), "50 %"),
            (
                "SubnetEmissionWeights",
                five(0, 0, 0.18, 0.41, 0.41),
                "owner 18 %, validators 41 %, miners 41 %",
            ),
            (
                "SubnetEmissionWeights",
                five(0.7, 0, 0, 0.05, 0.25),
                "burned 70 %, validators 5 %, miners 25 %",
            ),
            (
                "SubnetEmissionWeights",
                five(0, 0, 0.18, 0.41, 0.31),
                "owner 18 %, validators 41 %, miners 31 %, gamma of other subnets 10 %",
            ),
            ("MechanismEmissionSplit", bytes([8]) + struct.pack("<2H", 13107, 52428), "20 % and 80 %"),
            ("MechanismEmissionSplit", None, "in equal parts"),
            ("SubnetEpochConsensus", b"\1", "the validator with the most stake"),
            ("ActivityCutoffFactorMilli", one(13889, 4), "13.889 payout periods"),
            ("RevealPeriodEpochs", one(1, 8), "1 payout period"),
            ("WeightsVersionKey", one(0, 8), "any"),
            ("WeightsVersionKey", one(4000, 8), "4000"),
            ("AlphaValues", struct.pack("<2H", 45875, 58982), "0.7 to 0.9"),
            ("BondsMovingAverage", one(900_000, 8), "90 %"),
            ("BondsPenalty", one(65535, 2), "100 %"),
            ("SubnetOwner", b"\1" * 32, "5C62Ck4UrFPiBtoCmeSrgF7x9yv9mn38446dhCpsi2mLHiFT"),
        ):
            with self.subTest(item=item, words=words):
                self.assertEqual(said(BY[item], read(BY[item], stored)), words)

    def test_another_shape_is_an_error_and_no_wrong_number(self) -> None:
        for item, stored in (
            ("MinBurn", b"\1"),
            ("SubnetEmissionWeights", b"\1" * 41),
            ("RecycleOrBurn", b"\7"),
        ):
            with self.subTest(item), self.assertRaisesRegex(ChainError, f"{item} has another shape"):
                said(BY[item], read(BY[item], stored))


class ChangeTests(unittest.TestCase):
    def test_the_exact_block_of_each_change(self) -> None:
        ask = Past(
            (2_000_000, 7, "MinBurn", one(10**9, 8)),
            (HEAD - 50_123, 7, "MinBurn", one(2 * 10**9, 8)),
            (HEAD - 1_001, 7, "MinBurn", one(3 * 10**9, 8)),
            (HEAD - 50_123, 7, "ImmunityPeriod", one(7200, 2)),
        )
        found = history(ask, [7, 8], HEAD - 30 * DAY, HEAD)
        self.assertEqual(
            [(one.netuid, one.item, one.block, one.before, one.after) for one in found],
            [
                (7, "MinBurn", HEAD - 1_001, one(2 * 10**9, 8), one(3 * 10**9, 8)),
                (7, "MinBurn", HEAD - 50_123, one(10**9, 8), one(2 * 10**9, 8)),
                (7, "ImmunityPeriod", HEAD - 50_123, None, one(7200, 2)),
            ],
        )
        self.assertEqual(found[0].moment, 1_700_000_000 + (HEAD - 1_001) * 12)

    def test_two_changes_between_two_readings(self) -> None:
        ask = Past(
            (HEAD - 900, 7, "Tempo", one(100, 2)),
            (HEAD - 300, 7, "Tempo", one(200, 2)),
        )
        found = changes(ask, [((7, "Tempo"), HEAD - 1000, None, HEAD, one(200, 2))])
        self.assertEqual([one.block for one in found], [HEAD - 300, HEAD - 900])

    def test_one_change_is_found_in_few_rounds(self) -> None:
        """Each round waits for the node, and it counts how much of the past is looked up."""
        for ago in (1, 2, 1_001, 3_600, 7_199, 7_200):
            ask = Past((HEAD - DAY + ago, 7, "Tempo", one(200, 2)))
            found = changes(ask, [((7, "Tempo"), HEAD - DAY, None, HEAD, one(200, 2))])
            self.assertEqual([one.block for one in found], [HEAD - DAY + ago])
            # seven rounds of three questions, and two about the block itself and the one before
            self.assertLessEqual(ask.asked.count("state_queryStorageAt"), 7 * 3 + 2)
            self.assertLessEqual(ask.asked.count("chain_getBlockHash"), 4)

    def test_every_change_is_found_however_many_there_are(self) -> None:
        for seed in range(30):
            draw = random.Random(seed)
            steps = []
            for netuid in (7, 8, 9):
                for block in draw.sample(range(HEAD - 3 * DAY + 1, HEAD + 1), draw.choice((0, 1, 2, 9, 40))):
                    steps.append((block, netuid))
            # a value that was there before never comes back
            told = [
                (block, netuid, "Tempo", one(1_000 + n, 2)) for n, (block, netuid) in enumerate(sorted(steps))
            ]
            found = history(Past(*told), [7, 8, 9], HEAD - 3 * DAY, HEAD)
            self.assertEqual(
                [(one.block, one.netuid) for one in found], sorted(steps, key=lambda s: (-s[0], s[1]))
            )

    def test_many_changes_do_not_ask_for_more_than_they_need(self) -> None:
        """A public node counts the questions: with many changes at a time each is halved, as no wait is saved."""
        steps = [
            (HEAD - 40 * DAY + 5 + number * 7_211, 7, "Tempo", one(1_000 + number, 2)) for number in range(39)
        ]
        ask = Past(*steps)
        self.assertEqual(len(history(ask, [7], HEAD - 40 * DAY, HEAD)), 39)
        self.assertLessEqual(ask.asked.count("state_queryStorageAt"), 41 + 39 * 14 + 2 * 39 + 1)

    def test_the_default_written_down_is_no_change(self) -> None:
        ask = Past(
            (HEAD - 500, 7, "Tempo", one(360, 2)),
            (HEAD - 500, 7, "SubnetEmissionWeights", five(0, 0, 0.18, 0.41, 0.41)),
        )
        self.assertEqual(history(ask, [7], HEAD - DAY, HEAD), [])

    def test_of_a_split_only_the_parts_that_moved(self) -> None:
        before, after = five(0.7, 0, 0, 0.05, 0.25), five(0.65, 0, 0, 0.05, 0.2)
        split = Change(7, "SubnetEmissionWeights", HEAD, 1, before, after)
        gamma = ("gamma of other subnets", "0 %", "10 %")
        self.assertEqual(split.moved, [("burned", "70 %", "65 %"), ("miners", "25 %", "20 %"), gamma])
        first = Change(7, "SubnetEmissionWeights", HEAD, 1, None, before)
        self.assertEqual([part for part, _, _ in first.moved], ["burned", "owner", "validators", "miners"])
        whole = Change(7, "Tempo", HEAD, 1, None, one(720, 2))
        self.assertEqual(whole.moved, [("", "360 blocks (72 minutes)", "720 blocks (2 hours)")])
        told = rulebook.words(split, "**")
        self.assertEqual(
            told, "burned 70 % → **65 %**, miners 25 % → **20 %**, gamma of other subnets 0 % → **10 %**"
        )
        self.assertEqual(rulebook.words(whole), "360 blocks (72 minutes) → 720 blocks (2 hours)")

    def test_what_an_upgrade_of_the_chain_writes_is_nobodys_change(self) -> None:
        ask = Past((HEAD - 500, 7, "SubnetEmissionWeights", five(0, 0, 0, 0.5, 0.5)), upgrades=(HEAD - 500,))
        self.assertEqual(history(ask, [7], HEAD - DAY, HEAD), [])

    def test_an_upgrade_that_stores_a_rule_in_another_way(self) -> None:
        """The old bytes cannot be read any more: that is no reason to say nothing about all the others."""
        ask = Past(
            (HEAD - 900, 7, "Tempo", b"\1"),
            (HEAD - 500, 7, "Tempo", one(100, 2)),
            (HEAD - 300, 7, "MinBurn", one(10**9, 8)),
            upgrades=(HEAD - 500,),
        )
        self.assertEqual([one.item for one in history(ask, [7], HEAD - DAY, HEAD)], ["MinBurn"])
        self.assertFalse(Change(7, "Tempo", HEAD, 1, b"\1", one(100, 2)).readable)
        self.assertTrue(Change(7, "Tempo", HEAD, 1, None, one(100, 2)).readable)

    def test_a_subnet_begins_with_its_registration(self) -> None:
        born = HEAD - 3 * DAY - 17
        ask = Past(
            (2_000_000, 7, "MinBurn", one(10**9, 8)),  # of the subnet that had the number before
            (born, 7, "MinBurn", one(5 * 10**8, 8)),
            (born, 7, "ImmunityPeriod", one(5000, 2)),
            (born + 40, 7, "ImmunityPeriod", one(9000, 2)),
            born={7: born},
        )
        found = history(ask, [7], HEAD - 30 * DAY, HEAD)
        self.assertEqual([(one.item, one.block) for one in found], [("ImmunityPeriod", born + 40)])

    def test_nothing_changed_costs_no_search(self) -> None:
        ask = Past()
        self.assertEqual(changes(ask, [((7, "Tempo"), HEAD - 1000, None, HEAD, None)]), [])
        self.assertEqual(ask.asked, [])


class CommonTests(unittest.TestCase):
    def test_what_most_subnets_have(self) -> None:
        book = {7: {"Tempo": one(100, 2)}, 8: {"Tempo": None}, 9: {"Tempo": one(360, 2)}}
        self.assertEqual(
            common(BY["Tempo"], book), [("360 blocks (72 minutes)", 2), ("100 blocks (20 minutes)", 1)]
        )


class CommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ask = Past(
            (2_000_000, 7, "ImmunityPeriod", one(7200, 2)),
            (HEAD - 1_001, 7, "MinBurn", one(3 * 10**9, 8)),
            (2_000_000, 8, "WeightsSetRateLimit", one(300, 8)),
            names={7: "Seven | <b>"},
        )
        self.patched = mock.patch("auditor.rulebook.node", lambda network: self.ask)
        self.patched.start()
        self.addCleanup(self.patched.stop)

    def run_it(self, *arguments: str) -> str:
        told = io.StringIO()
        with contextlib.redirect_stdout(told):
            self.assertEqual(rulebook.main(["7", *arguments]), 0)
        return told.getvalue()

    def test_the_report(self) -> None:
        told = self.run_it()
        self.assertIn("# The rules of subnet 7 (Seven / (b))", told)
        self.assertIn("**Lowest price of a place**: 0.0005 TAO → **3 TAO**", told)
        self.assertIn(f"block {HEAD - 1_001:,}", told)
        self.assertIn(
            "| A newcomer cannot be pushed out for | **7,200 blocks (24 hours)** | 4,096 blocks (14 hours) (2 of 3) |",
            told,
        )
        self.assertIn("| Blocks between two payouts | 360 blocks (72 minutes) | the same (3 of 3) |", told)
        self.assertRegex(
            told, r"\| Blocks between two payouts \|.*\. `Tempo` \|\n"
        )  # what the chain calls it
        self.assertIn("came and went between two readings", told)

    def test_what_no_owner_can_set_has_a_star(self) -> None:
        self.ask = Past((HEAD - 1_001, 7, "MaxAllowedValidators", one(1, 2)))
        self.assertIn("**Validators, at most** *: 128 → **1**", self.run_it())
        # with the switch to a single validator, which is the owner's, the chain itself writes the 1
        self.ask = Past(
            (HEAD - 1_001, 7, "MaxAllowedValidators", one(1, 2)),
            (HEAD - 1_001, 7, "SubnetEpochConsensus", b"\1"),
        )
        self.assertIn(
            "**Validators, at most**: 128 → **1**, which the chain did with the owner's change of ",
            self.run_it(),
        )

    def test_no_change(self) -> None:
        self.ask = Past()
        self.assertIn("No rule was changed in the last 30 days.", self.run_it())

    def test_a_node_without_the_past(self) -> None:
        self.ask = Past(keeps=300)
        self.assertIn("The node does not know the days before", self.run_it())

    def test_a_chain_that_is_younger_than_the_days(self) -> None:
        self.ask = Past((40, 7, "Tempo", one(100, 2)), born={7: 10, 8: 10, 9: 0})
        with mock.patch(f"{__name__}.HEAD", 5_000):
            told = self.run_it("--days", "90")
        self.assertIn(
            "**Blocks between two payouts**: 360 blocks (72 minutes) → **100 blocks (20 minutes)**", told
        )

    def test_without_the_past(self) -> None:
        self.assertNotIn("last", self.run_it("--days", "0").split("##")[0])
        self.assertEqual({block for block in self.ask.seen}, {HEAD})

    def test_which_node_is_asked(self) -> None:
        for arguments, network in (
            ((), rulebook.HISTORY),
            (("--days", "0"), "finney"),
            (("--network", "test"), "test"),
        ):
            with mock.patch("auditor.rulebook.node", mock.Mock(return_value=self.ask)) as node:
                self.run_it(*arguments)
            node.assert_called_once_with(network)

    def test_json(self) -> None:
        told = json.loads(self.run_it("--json"))
        self.assertEqual(told["schema"], "slra-rules/1")
        (change,) = told["changes"]
        self.assertEqual(
            (change["rule"], change["before"], change["after"]), ("MinBurn", "0.0005 TAO", "3 TAO")
        )
        rule = next(one for one in told["rules"] if one["rule"] == "ImmunityPeriod")
        self.assertEqual((rule["here"], rule["same"], rule["subnets"]), ("7,200 blocks (24 hours)", 1, 3))

    def test_no_such_subnet(self) -> None:
        with self.assertRaisesRegex(ChainError, "there is no subnet 12 on finney"):
            rulebook.main(["12"])


if __name__ == "__main__":
    unittest.main()
