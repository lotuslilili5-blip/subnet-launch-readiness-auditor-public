"""tools/check_payback.py: who earned the price of the place back, by the chain's record of every payout."""

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor.chain import RAO, ChainError, storage_key
from auditor.newcomers import Newcomer
from auditor.why import EVENTS
from tests.fake_votes import payout

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_payback", ROOT / "tools" / "check_payback.py")
tool = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tool  # dataclasses look it up
spec.loader.exec_module(tool)


def one(
    uid: int, entered: int, *, back: bool = False, cost: float | None = 1, got: float = 0, **more
) -> Newcomer:
    cost = None if cost is None else round(cost * RAO)
    given = {
        "last": 90_000,
        "cost": cost,
        "got": round(got * RAO),
        "back": (1, 2) if back else None,
        "seat": uid,
    }
    return Newcomer(uid, entered, **(given | more))


class JudgeTests(unittest.TestCase):
    def judge(self, some, paid, prices, last=90_000):
        every = [newcomer for newcomer in some]
        return tool.judge(some, every, paid, {at: round(price * RAO) for at, price in prices.items()}, last)

    def test_what_came_after_it_took_the_place_is_added_up(self) -> None:
        paid = {100: (1.0, [5 * RAO]), 460: (0.5, [RAO]), 820: (0.5, [RAO]), 1180: (2.0, [RAO])}
        same = self.judge(
            [one(0, 100, back=True)], paid, {100: 1}
        )  # the payout of its own block is not its own
        self.assertEqual(
            [(a.by_samples, a.by_record, a.got, a.block) for a in same], [(True, True, 3 * RAO, 820)]
        )
        short = self.judge([one(0, 100, back=True)], paid, {100: 3.5})
        self.assertEqual([(a.by_samples, a.by_record, a.block) for a in short], [(True, False, None)])

    def test_the_next_one_at_the_place_gets_what_comes_later(self) -> None:
        paid = {200: (1.0, [0, RAO]), 560: (1.0, [0, RAO]), 920: (1.0, [0, 3 * RAO])}
        first, second = self.judge([one(1, 100), one(1, 600)], paid, {100: 2.5, 600: 2.5})
        self.assertEqual((first.got, first.by_record), (2 * RAO, False))
        self.assertEqual((second.got, second.by_record, second.block), (3 * RAO, True, 920))

    def test_a_payout_of_the_block_in_which_it_is_replaced_goes_to_the_next(self) -> None:
        # Payouts are made at the beginning of a block and places are sold after it: the one before gets this one.
        first, second = self.judge([one(0, 100), one(0, 560)], {560: (1.0, [RAO])}, {100: 1, 560: 1})
        self.assertEqual((first.got, second.got), (RAO, 0))

    def test_places_that_moved_or_have_no_price_are_left_out(self) -> None:
        self.assertEqual(self.judge([one(0, 100, seat=3), one(1, 200)], {}, {100: 1}), [])

    def test_nothing_is_not_earned_back(self) -> None:
        (free,) = self.judge([one(0, 100, cost=0)], {460: (1.0, [0])}, {100: 0})
        self.assertFalse(free.by_record)

    def test_paid_without_being_seen_paid(self) -> None:
        """Less than 1/65,535 of the miners' part, or pay that came and went between two samples."""
        some = [one(0, 100), one(1, 100, got=0.5)]
        found = self.judge(some, {460: (1.0, [RAO // 1000, RAO // 2])}, {100: 1})
        self.assertEqual(
            [(a.seen, a.by_record, a.got) for a in found],
            [(False, False, RAO // 1000), (True, False, RAO // 2)],
        )


class BetweenTests(unittest.TestCase):
    """Two took the place between two samples, and only the second of them was seen: the first has had payouts, too."""

    def compared(self, holders, price, pays, got=1):
        """``holders``: who has the place from which block on. The one of block 50,000 is seen last in block 54,000."""
        first = one(0, 50_000, last=54_000, gone=True, got=got)
        next_ = one(0, 57_000, last=90_000)
        asked = []

        def ask(method, params):
            if method == "chain_getBlockHash":
                return [hex(block) for block in params[0]]
            asked.append(int(params[1], 16))
            has = max(block for block in holders if block <= asked[-1])
            name = tool.key_of("BlockAtRegistration", tool.u16(7), tool.u16(0))
            return [{"block": params[1], "changes": [[name, "0x" + has.to_bytes(8, "little").hex()]]}]

        paid = {block: (1.0, [round(pay * RAO)]) for block, pay in pays.items()}
        found = tool.settled(
            ask, 7, [first, next_], [first, next_], paid, {50_000: price * RAO, 57_000: 10**15}, 90_000
        )
        return [(a.by_record, a.block, round(a.got / RAO, 2)) for a in found], asked

    PAYS = {50_400: 1, 54_360: 1, 55_000: 1, 56_000: 1, 57_000: 1, 57_400: 1}

    def test_it_kept_the_place_to_the_end(self) -> None:
        found, asked = self.compared([50_000, 57_000], 4, self.PAYS)
        self.assertEqual(found, [(True, 56_000, 5), (False, None, 1)])
        self.assertEqual(
            sorted(asked),
            [54_359, 54_999, 55_999, 56_999],
            "who had it when the payout was made, at the beginning of the block",
        )

    def test_somebody_else_had_it_in_between(self) -> None:
        found, _ = self.compared([50_000, 55_000, 57_000], 4, self.PAYS)
        self.assertEqual(
            found,
            [(False, None, 3), (False, None, 1)],
            "the payout of block 55,000 came before the change in that block",
        )

    def test_nothing_is_asked_where_it_makes_no_difference(self) -> None:
        for price in (1, 6):
            self.assertEqual(self.compared([50_000, 57_000], price, self.PAYS)[1], [])

    def test_how_little_it_was_if_it_was_not_seen_paid(self) -> None:
        found, asked = self.compared([50_000, 55_000, 57_000], 9, self.PAYS, got=0)
        self.assertEqual(found[0], (False, None, 3))
        self.assertTrue(asked)
        early = {50_400: 1, 54_360: 0, 55_000: 0}
        self.assertEqual(
            self.compared([50_000, 57_000], 9, early, got=0), ([(False, None, 1), (False, None, 0)], [])
        )


class Chain:
    """Payouts of subnet 7 at ``steps``, 2 TAO for 4 alpha in its pool, and places sold in ``sold``: block -> (count, rao)."""

    def __init__(self, steps, sold=None, locked=0, tempo=360) -> None:
        self.steps, self.sold, self.locked, self.tempo = steps, sold or {}, locked, tempo
        self.asked, self.shares, self.pays = 0, b"\x08\xff\xff\0\0", None

    def __call__(self, method, params):
        if method == "chain_getBlockHash":
            return [hex(block) for block in params[0]]
        assert method == "state_queryStorageAt", method
        self.asked += 1
        keys, at = params
        block = int(at, 16)
        number = lambda value, size=8: value.to_bytes(size, "little")  # noqa: E731
        burned = 10**12 + sum(rao for when, (_, rao) in self.sold.items() if when <= block)
        told = {
            storage_key("LastMechansimStepBlock", 7): number(
                max((s for s in self.steps if s <= block), default=0)
            ),
            storage_key("Tempo", 7): number(self.tempo, 2),
            storage_key("SubnetTAO", 7): number(2 * RAO),
            storage_key("SubnetAlphaIn", 7): number(4 * RAO),
            storage_key("RAORecycledForRegistration", 7): number(burned),
            storage_key("CollateralLockShare", 7): number(self.locked, 2),
            storage_key("RegistrationsThisBlock", 7): number(self.sold.get(block, (0, 0))[0], 2),
            tool.key_of("Incentive", tool.u16(7)): self.shares,
        }
        if block in self.steps:
            told[EVENTS] = b"\0\0\0" + payout(7, self.pays or [block * 10, 0]) + b"more"
        return [
            {
                "block": at,
                "changes": [
                    [key, told[key] and "0x" + told[key].hex()] if key in told else [key, None]
                    for key in keys
                ],
            }
        ]


class ReadingTests(unittest.TestCase):
    def test_every_payout_of_the_window(self) -> None:
        steps = [1_000, 1_360, 1_720, 2_080]
        found = tool.payouts(Chain(steps), 7, 1_000, 2_300)
        self.assertEqual(found, {step: (0.5, [step * 10, 0]) for step in steps[1:]})

    def test_the_payouts_came_at_other_times(self) -> None:
        steps = [1_000, 1_350, 1_725, 2_080]  # the owner started a round early
        self.assertEqual(list(tool.payouts(Chain(steps), 7, 900, 2_300)), steps)

    def test_no_clear_record(self) -> None:
        chain = Chain([1_000, 1_360])
        with (
            mock.patch.object(tool, "record", return_value=None),
            self.assertRaisesRegex(ChainError, "1,360"),
        ):
            tool.payouts(chain, 7, 1_000, 1_500)

    def test_a_place_was_taken_right_after_the_payout(self) -> None:
        """Subnet 105, block 9,766,082: the chain wipes the share of the one before, who was paid all the same."""
        chain = Chain([1_000, 1_360], sold={1_360: (1, RAO)})
        chain.shares = b"\x08\0\0\xff\xff"  # of the second place alone; the first one is paid too
        chain.pays = [500, 900]
        self.assertEqual(tool.payouts(chain, 7, 1_000, 1_500), {1_360: (0.5, [500, 900])})
        chain.sold = {}
        with self.assertRaisesRegex(ChainError, "no clear record"):
            tool.payouts(chain, 7, 1_000, 1_500)

    def test_the_exact_price(self) -> None:
        sold = {500: (1, 3 * RAO), 700: (2, 4 * RAO), 800: (0, RAO)}
        self.assertEqual(tool.prices(Chain([], sold), 7, [500, 700, 800]), {500: 3 * RAO, 700: 2 * RAO})
        half = tool.prices(Chain([], sold, locked=32768), 7, [500])
        self.assertAlmostEqual(half[500] / RAO, 6, 3)


class CommandTests(unittest.TestCase):
    def run_it(self, judged, *more):
        out = io.StringIO()
        with (
            mock.patch.object(tool, "node"),
            mock.patch.object(tool, "compared", side_effect=lambda ask, netuid, most: judged),
            contextlib.redirect_stdout(out),
        ):
            return tool.main([*more, "7", "9"]), out.getvalue()

    def found(self, yes, no, *wrong):
        each = [tool.Judged(1, 2, True, True, RAO, RAO, RAO, 3, True)] * yes
        each += [tool.Judged(1, 2, False, False, 0, RAO, RAO, None, False)] * no
        each += [tool.Judged(1, 2, one, not one, 0, RAO, RAO, None, one) for one in wrong]
        return tool.Compared(9_000, 600, len(each) + 5, each)

    def test_the_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            code, said = self.run_it(self.found(60, 37, True, False, False), "--report", str(place))
            report = json.loads(place.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertIn(
            "subnet 7: 97 of 100 newcomers the same, by 600 payouts; earned back: 61 by samples, 62 by the record; "
            "the price right for 100 of 100",
            said,
        )
        self.assertIn("194 of 200", said)
        self.assertEqual(
            {
                key: report[key]
                for key in ("newcomers", "same", "back_by_samples_only", "back_by_the_record_only")
            },
            {"newcomers": 200, "same": 194, "back_by_samples_only": 2, "back_by_the_record_only": 4},
        )
        self.assertEqual((report["subnets"][0]["of"], report["subnets"][1]["netuid"]), (105, 9))

    def test_what_is_read_is_kept_when_the_node_goes_away(self) -> None:
        told = iter([self.found(3, 2)])

        def compared(ask, netuid, most):
            for one in told:
                return one
            raise ChainError("the node is away")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(tool, "node"):
            place = Path(tmp, "report.json")
            with (
                mock.patch.object(tool, "compared", compared),
                contextlib.redirect_stdout(io.StringIO()),
                self.assertRaises(ChainError),
            ):
                tool.main(["--report", str(place), "7", "9"])
            self.assertEqual(json.loads(place.read_text(encoding="utf-8"))["newcomers"], 5)

    def test_how_many_prices_are_right(self) -> None:
        """Right is within one part of a hundred. A price that is not known is neither right nor wrong."""
        some = [(RAO, RAO), (1000, 1010), (1000, 990), (1000, 1011), (1000, 989), (0, 0), (0, 5), (RAO, None)]
        each = [tool.Judged(1, 2, True, True, RAO, price, said, 3, True) for price, said in some]
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            said = self.run_it(tool.Compared(9_000, 600, 8, each), "--report", str(place))[1]
            report = json.loads(place.read_text(encoding="utf-8"))
        self.assertEqual((report["prices"], report["prices_right"]), (14, 8))
        self.assertEqual([(one["prices"], one["prices_right"]) for one in report["subnets"]], [(7, 4)] * 2)
        self.assertIn("by the record; the price right for 4 of 7", said)

    def test_no_pay_by_samples_is_not_no_pay(self) -> None:
        """What the record says of those who were not seen paid at any sample."""
        some = [
            (0, False, False),
            (5, False, False),
            (10, False, False),
            (11, False, False),
            (2000, True, False),
        ]
        some += [(5, False, True), (2000, True, True)]
        each = [tool.Judged(1, 2, seen, back, got, 1000, 1000, 3, seen) for got, back, seen in some]
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            said = self.run_it(tool.Compared(9_000, 600, 7, each), "--report", str(place))[1]
            one = json.loads(place.read_text(encoding="utf-8"))["subnets"][0]
        self.assertEqual(
            {key: one[key] for key in tool.SUMS if key.startswith("not_seen_paid")},
            {
                "not_seen_paid": 5,
                "not_seen_paid_but_back": 1,
                "not_seen_paid_but_less": 3,
                "not_seen_paid_but_less_above_a_hundredth": 1,
            },
        )
        self.assertIn("not seen paid: 5, of them by the record 1 back and 3 with less", said)

    def test_too_many_differ(self) -> None:
        self.assertEqual(self.run_it(self.found(60, 34, *[True] * 6))[0], 1)
        self.assertEqual(self.run_it(self.found(0, 0))[0], 1)  # nothing was compared


if __name__ == "__main__":
    unittest.main()
