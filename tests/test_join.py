"""Before somebody takes a place on a subnet: what it cost others, what they got, and what a place gets today."""

from __future__ import annotations

import contextlib
import io
import json
import re
import threading
import unittest
from unittest import mock

from auditor import __main__ as program
from auditor import join, newcomers
from auditor.chain import RAO, ChainError, storage_key
from auditor.join import SEASONED, worth
from auditor.newcomers import EVERY, Newcomer
from auditor.rulebook import Change
from tests.fake_votes import many
from tests.test_newcomers import DAY, HEAD, LAST, OLD, Node

NOW = 30 * DAY


def one(ago: int, cost: float | None, got: float = 0, back: int | None = None, **more) -> Newcomer:
    """Came so many days ago, paid and got so many TAO, and had it back within so many blocks."""
    entered = NOW - ago * DAY
    given = {
        "last": NOW,
        "cost": None if cost is None else round(cost * RAO),
        "got": round(got * RAO),
        "paid": (entered, entered + 10) if got else None,
        "back": None if back is None else (entered + back - EVERY, entered + back),
    }
    return Newcomer(1, entered, **(given | more))


class WorthTests(unittest.TestCase):
    def test_everybody_who_had_ten_days_is_in_one_group(self) -> None:
        told = worth(
            [
                one(10, 0.5, 1.5, back=2 * DAY),
                one(20, 0.5, 4.5, back=4 * DAY),
                one(20, 2, 1),
                one(11, 0.5),
                one(12, None, 1),
                one(13, None),
                one(9, 0.5, 90, back=DAY),  # it has not had its ten days
                one(20, 0.5, voter=True),  # it only validates
            ],
            NOW,
        )
        self.assertEqual((told.came, told.back, told.less, told.none, told.unknown), (6, 2, 1, 2, 1))
        self.assertEqual(told.came, told.back + told.less + told.none + told.unknown)
        self.assertEqual((told.within, told.cost), (3 * DAY, 0.5))

    def test_what_is_left_a_day_after_the_price_of_the_place(self) -> None:
        told = worth([one(10, 0.5, 1.5, back=5), one(20, 0.5, 4.5, back=5), one(20, 2, 1), one(10, 1)], NOW)
        self.assertEqual([round(rate, 6) for rate in told.rates], [0.2, 0.1])
        self.assertEqual([told.above(cost) for cost in (0, 0.1, 0.15, 0.2, 5)], [2, 1, 1, 0, 0])

    def test_who_was_there_for_a_moment_is_counted_with_half_a_day(self) -> None:
        told = worth([one(10, 0, 1, back=5, gone=True, end=NOW - 10 * DAY + 20)], NOW)
        self.assertEqual(told.rates, (2.0,))

    def test_who_still_has_the_place(self) -> None:
        who = [dict(account=bytes([number])) for number in (1, 1, 1, 2, 3)]
        told = worth(
            [
                one(20, 0.5, 1, back=DAY, gone=True, end=NOW - 18 * DAY, **who[0]),
                one(20, 0.5, 1, back=DAY, gone=True, end=NOW - 16 * DAY, **who[1]),
                one(20, 0.5, 1, back=DAY, pay=5, **who[2]),
                one(15, 0.5, gone=True, end=NOW - 15 * DAY, **who[3]),
                one(12, 0.5, **who[4]),
                one(3, 0.5, gone=True, end=NOW - 2 * DAY, account=b"another"),
            ],
            NOW,
        )
        self.assertEqual((told.came, told.whose, told.lost, told.stay), (5, 3, 3, 1))
        self.assertEqual((told.lasted, told.back, told.back_lost, told.back_whose), (2 * DAY, 3, 2, 1))

    def test_who_had_it_back_and_was_seen_paid_at_one_sample_only(self) -> None:
        """Of what began at the last sample nobody knows how long it is, and who was paid twice was seen twice."""
        some = [
            one(20, 1, 1, back=DAY, times=1, once=1),
            one(20, 1, 1, back=DAY, times=1, once=1, gone=True),
            one(20, 1, 1, back=DAY, times=1, once=0, run=1, pay=7),
            one(20, 1, 1, back=DAY, times=2, once=2),
            one(20, 2, 1, times=1, once=1),  # not back
            one(3, 1, 1, back=DAY, times=1, once=1),  # not ten days
        ]
        told = worth(some, NOW)
        self.assertEqual((told.back, told.single), (4, 2))

    def test_nobody_has_had_ten_days(self) -> None:
        told = worth([one(9, 0.5, 1)], NOW)
        self.assertEqual((told.came, told.within, told.cost, told.rates), (0, None, None, ()))
        self.assertEqual(SEASONED, 10 * DAY)

    def test_the_owner_of_a_cost_of_nothing(self) -> None:
        """A place that was free is paid back with the first pay, and not before."""
        told = worth([one(10, 0), one(10, 0, 0.1, back=5)], NOW)
        self.assertEqual((told.back, told.none), (1, 1))


class WordTests(unittest.TestCase):
    def told(self, some, days=30) -> str:
        return " ".join(join.earned_back(worth(some, NOW), len(some), days))

    def test_the_four_groups_in_words(self) -> None:
        some = [one(10, 0.5, 1, back=2 * DAY)] * 2 + [one(10, 2, 1), one(10, 1), one(10, None, 1)]
        self.assertEqual(
            self.told(some),
            "Miners took 5 places here 10 to 30 days ago, for 1 account. **2 of them (40 %), all of one account, have earned back what the place had cost**, half "
            "of these within 2 days. 1 (20 %) was paid, but less than the place had cost. **For 1 (20 %) no pay was observed.** "
            "1 (20 %) was paid, but what the place had cost is not known.",
        )

    def test_one_and_none(self) -> None:
        self.assertEqual(
            self.told([one(10, 0.5, 1, back=2 * DAY)]),
            "A miner took a place here 10 to 30 days ago. **It has earned back what the place had cost**, within 2 days.",
        )
        self.assertEqual(
            self.told([one(10, 0.5)]),
            "A miner took a place here 10 to 30 days ago. **No pay was observed for it.**",
        )
        self.assertEqual(
            self.told([one(10, 0.5), one(10, 0.5, 0.1)]),
            "Miners took 2 places here 10 to 30 days ago, for 1 account. **None of them was seen to earn back what the place had cost.** "
            "1 (50 %) was paid, but less than the place had cost. **For 1 (50 %) no pay was observed.**",
        )

    def test_where_pay_is_short_the_samples_see_too_little(self) -> None:
        """On such a subnet somebody can be paid, and have the price back, between two samples and have nothing at both."""

        def said(back: int, single: int, others: int = 1) -> str:
            short = [one(10, 1, 2, back=DAY, times=1, once=1)] * single
            return self.told(
                [*short, *[one(10, 1, 2, back=DAY, times=1, run=9)] * (back - single), *[one(10, 1)] * others]
            )

        words = (
            " Pay is often short here: 15 (30 %) of those who earned it back were seen paid at one sample only, and no more "
            "12 hours later. So others will have been paid between two samples, and more of them may have earned the place back "
            "than is seen here."
        )
        self.assertTrue(said(50, 15).endswith(words), said(50, 15))
        self.assertIn("Pay is often short", said(10, 3))
        for back, single in ((50, 14), (9, 9), (0, 0)):
            self.assertNotIn("Pay is often short", said(back, single))
        self.assertNotIn(
            "Pay is often short", said(50, 50, others=0)
        )  # all had it back: nothing more can be missing

    def test_a_price_that_is_not_known_says_nothing_against_the_place(self) -> None:
        """Who came before the first reading of a young subnet: paid, and perhaps much, but for how much nobody knows."""
        some = [one(10, None, 400), one(11, None, 300, account=b"b")]
        self.assertEqual(
            self.told(some),
            "Miners took 2 places here 10 to 30 days ago, for 2 accounts. 2 (100 %) were paid, but what the place had cost is not known.",
        )
        nobody = join.Places(256, (), 0, 0.0, 0.0)
        self.assertEqual(join.with_a_machine(worth(some, NOW), nobody, 0), ["No place is paid now."])
        self.assertEqual(join.with_a_machine(worth(some[:1], NOW), nobody, 0), ["No place is paid now."])
        self.assertEqual(join.left_over(worth(some, NOW)), [])
        some = [*some, one(10, 0.5, 1), one(10, 0.5), one(10, None)]
        self.assertIn(
            "**None of the 3 that can be judged was seen to earn back what the place had cost.** 1 (20 %) was paid, but less",
            self.told(some),
        )
        some = [*some, one(10, 0.5, 2.5, back=5)]
        self.assertIn("**1 of them (17 %) has earned back what the place had cost**", self.told(some))
        self.assertIn(
            "1 of the 4 that can be judged (25 %) would have earned more than place and machine cost, for the days that they had "
            "the place.**",
            join.with_a_machine(worth(some, NOW), nobody, 0.1)[0],
        )
        self.assertIn(
            "none of the 4 that can be judged would", join.with_a_machine(worth(some, NOW), nobody, 3)[0]
        )
        self.assertEqual(
            join.left_over(worth([*some[-1:] * 3, *some[:2]], NOW)),
            [
                "Half of them had paid 0.5 TAO or less for the place. When that is taken off, the middle one of all that can be "
                "judged had 0.2 TAO left for each day that it had the place."
            ],
        )

    def test_at_the_price_of_today(self) -> None:
        def said(some, price: int) -> str:
            here = mock.Mock(open=True, price=price)
            return " ".join(join.the_price_of_today(worth(some, NOW, price), here))

        two = [one(10, 0.5, 1), one(10, 0.5, 2)]
        self.assertEqual(
            said(two, RAO),
            "A place costs 1 TAO today. At that price 2 (100 %) of these 2 would have earned it back.",
        )
        self.assertEqual(
            said(two[:1], RAO), "A place costs 1 TAO today. At that price this one would have earned it back."
        )
        dear = one(10, 0.5, 1, back=DAY)
        self.assertEqual(
            said([dear], 9 * RAO),
            "A place costs 9 TAO today. At that price not even this one would have earned it back.",
        )
        self.assertEqual(
            said([dear, dear], 9 * RAO),
            "A place costs 9 TAO today. At that price none of these 2 would have earned it back.",
        )
        self.assertEqual(
            said(two, 0),
            "A place costs nothing today. At that price 2 (100 %) of these 2 would have earned it back.",
        )
        free = [one(10, 0, 1, back=5), one(10, 0)]
        self.assertEqual(said(free, 0), "", "who got nothing has not earned back a place that is free")

    def test_too_early_to_tell(self) -> None:
        self.assertIn(
            "2 places, all of them less than 10 days ago: too early", self.told([one(2, 1), one(3, 1)])
        )
        self.assertIn("a place, less than 10 days ago: too early", self.told([one(2, 1)]))
        self.assertEqual(
            "In the last 30 days no miner took a place, so nobody can tell whether it pays.", self.told([])
        )

    def test_how_many_accounts(self) -> None:
        some = [one(10, 1, 2, back=DAY, account=who) for who in (b"a", b"b")]
        said = self.told([*some, one(10, 1, account=b"c")])
        self.assertIn("ago, for 3 accounts. **2 of them (67 %), of 2 accounts, have earned back", said)

    def test_did_they_keep_the_place(self) -> None:
        def told(*some) -> str:
            return " ".join(join.kept_it(worth(some, NOW)))

        gone = one(20, 0.5, 1, back=DAY, gone=True, end=NOW - 16 * DAY + EVERY)
        paid, quiet = one(20, 0.5, 1, back=DAY, pay=5), one(20, 0.5)
        pays = "Who wants to go on has to pay for a new one."
        for some, said in (
            (
                (gone, gone, gone, paid, quiet),
                f"**3 of these 5 (60 %) have lost the place since**, half of these within 4.5 days. {pays} Of the 2 that are "
                "still there, one was paid at the last sample.",
            ),
            (
                (gone, paid, paid),
                f"**1 of these 3 (33 %) has lost the place since**, within 4.5 days. {pays} The 2 that are still there were "
                "all paid at the last sample.",
            ),
            (
                (gone, paid, paid, paid, quiet),
                f"**1 of these 5 (20 %) has lost the place since**, within 4.5 days. {pays} Of the 4 that are still there, 3 "
                "were paid at the last sample.",
            ),
            (
                (gone, quiet, quiet),
                f"**1 of these 3 (33 %) has lost the place since**, within 4.5 days. {pays} Of the 2 that are still there, "
                "none was paid at the last sample.",
            ),
            (
                (gone, paid),
                f"**1 of these 2 (50 %) has lost the place since**, within 4.5 days. {pays} The one that is still there was "
                "paid at the last sample.",
            ),
            (
                (gone, quiet),
                f"**1 of these 2 (50 %) has lost the place since**, within 4.5 days. {pays} The one that is still there was "
                "not paid at the last sample.",
            ),
            (
                (gone, gone),
                f"**All of these have lost the place since**, half of them within 4.5 days. {pays}",
            ),
            ((gone,), f"**It has lost the place since**, within 4.5 days. {pays}"),
            ((paid,), "It still has the place, and was paid at the last sample."),
            ((quiet,), "It still has the place, but was not paid at the last sample."),
            ((paid, paid), "All of these still have the place, and all were paid at the last sample."),
            ((paid, paid, quiet), "All of these still have the place, and 2 were paid at the last sample."),
            ((quiet, quiet), "All of these still have the place, and none was paid at the last sample."),
            ((), ""),
        ):
            with self.subTest(said):
                self.assertEqual(told(*some), said)

    def test_what_was_left(self) -> None:
        some = [one(10, 0.5, 20.5, back=5)] + [one(10, 0.5, 2.5, back=5)] * 5 + [one(10, 0.5)] * 4
        self.assertEqual(
            join.left_over(worth(some, NOW)),
            [
                "Half of them had paid 0.5 TAO or less for the place. When that is taken off, the middle one of all had 0.2 "
                "TAO left for each day that it had the place, and the best tenth 2 TAO or more."
            ],
        )
        self.assertEqual(
            join.left_over(worth([one(10, 0.5)] * 3, NOW)),
            [
                "Half of them had paid 0.5 TAO or less for the place. When that is taken off, the middle one of all had "
                "nothing left."
            ],
        )
        nine = join.left_over(worth([one(10, 0.5, 2.5, back=5)] * 9, NOW))
        self.assertTrue(
            nine[0].endswith("the middle one of all had 0.2 TAO left for each day that it had the place.")
        )
        two = join.left_over(worth([one(10, 0.5, 2.5, back=5)] * 2 + [one(10, 0.5)] * 9, NOW))
        self.assertTrue(
            two[0].endswith(
                "nothing left, and the best tenth 0.2 TAO for each day that they had it, or more."
            )
        )
        for cost in (0, 0.0000001):
            said = join.left_over(worth([one(10, cost)] * 3, NOW))
            self.assertEqual(
                said,
                [
                    "Half of them had paid nothing or next to nothing for the place. The middle one of all had nothing left."
                ],
            )
        self.assertEqual(join.left_over(worth([one(2, 0.5)], NOW)), [])

    def places(self, *pays: float, accounts=2, top=0.5, held=0.0) -> join.Places:
        return join.Places(256, pays, accounts, top, held)

    def test_what_places_get_today(self) -> None:
        self.assertEqual(
            join.now_paid(self.places(3, 2, 1)),
            [
                "Of the 256 taken places **3 are paid as miners now**, those of 2 accounts. By the last payout alone the middle one of "
                "these gets 2 TAO a day, the best one 3. The account that gets most has 50 % of it."
            ],
        )
        self.assertEqual(
            join.now_paid(self.places(3, accounts=1, top=1)),
            [
                "Of the 256 taken places **one is paid as a miner now**: 3 TAO a day, by the last payout alone."
            ],
        )
        self.assertIn("all of them of one account", join.now_paid(self.places(3, 1, accounts=1, top=1))[0])
        self.assertEqual(
            join.now_paid(self.places(accounts=0, top=0, held=1.0)),
            [
                "Of the 256 taken places **none is paid as a miner now**.",
                "100 % of the miners' pay falls to places of the subnet's owner: the chain gives that to nobody.",
            ],
        )

    def test_where_hardly_a_place_is_taken(self) -> None:
        for taken, said in (
            (0, "No place is taken yet."),
            (1, "One place is taken, and it is **not paid as a miner now**."),
        ):
            self.assertEqual(join.now_paid(join.Places(taken, (), 0, 0.0, 0.0)), [said])
        self.assertEqual(
            join.now_paid(join.Places(1, (3.0,), 1, 1.0, 0.0)),
            ["One place is taken, and it is **paid as a miner now**: 3 TAO a day, by the last payout alone."],
        )

    def test_the_account_that_gets_most(self) -> None:
        """Two of one account get 1 and 2, one of another gets 5, and the owner's place 8 rao of alpha with each payout."""
        node = Node(
            {7: [(0, [(100, 21, 1, False), (101, 22, 2, False), (102, 31, 5, False), (103, 90, 8, False)])]}
        )
        node.stored = (lambda real: lambda block: real(block) | {
            storage_key("Incentive", 7): many("H", [4096, 8192, 20480, 32767]),
            storage_key("Emission", 7): many("Q", [1 * RAO, 2 * RAO, 5 * RAO, 8 * RAO]),
        })(node.stored)  # fmt: skip
        found = join.places(node, [7], HEAD, hex(HEAD), newcomers.terms(node, [7], hex(HEAD)))[7]
        self.assertEqual((found.taken, found.accounts, found.pays), (4, 2, (1.0, 0.4, 0.2)))
        self.assertAlmostEqual(found.top, 5 / 8)
        self.assertAlmostEqual(found.held, 0.5)
        self.assertIn("the middle one of these gets 0.4 TAO", join.now_paid(found)[0])

    def test_the_middle_one_of_many(self) -> None:
        self.assertIn(
            "the middle one of these gets 4 TAO a day, the best one 9",
            join.now_paid(self.places(9, 8, 4, 2, 1))[0],
        )

    def test_a_part_is_never_rounded_to_nothing_or_all(self) -> None:
        for held, said in ((0.0003, "under 1 % of"), (0.9999, "99 % of"), (0.5, "50 % of")):
            self.assertTrue(join.now_paid(self.places(3, held=held))[1].startswith(said), said)
        self.assertIn("gets most has 99 % of it", join.now_paid(self.places(3, 1, top=0.9999))[0])

    def test_with_a_machine_that_costs_nothing(self) -> None:
        some = worth([one(10, 0.5, 2.5, back=5)] * 3 + [one(10, 0.5)], NOW)
        said = join.with_a_machine(some, self.places(3, 2), 0)
        self.assertIn("**With a machine that costs nothing, 3 of these 4", said[0])
        self.assertEqual(
            join.with_a_machine(worth([], NOW), self.places(3), 0),
            ["Of the places that are paid now one gets more than nothing, the cost of the machine."],
        )

    def test_with_a_machine(self) -> None:
        some = worth([one(10, 0.5, 2.5, back=5)] * 3 + [one(10, 0.5)], NOW)
        self.assertEqual(
            join.with_a_machine(some, self.places(3, 2, 0.1), 0.15),
            [
                "**With a machine that costs 0.15 TAO a day, 3 of these 4 (75 %) would have earned more than place and machine "
                "cost, for the days that they had the place.**",
                "Of the places that are paid now 2 get more than the machine costs.",
            ],
        )
        said = join.with_a_machine(some, self.places(3, 2, 0.1), 2.5)
        self.assertIn("none of these 4 would", said[0])
        self.assertIn("one gets more", said[1])
        self.assertEqual(
            join.with_a_machine(worth([], NOW), self.places(3), 4),
            ["No place gets more than 4 TAO a day now, the cost of the machine."],
        )
        self.assertIn("place", join.with_a_machine(worth([], NOW), self.places(5), 4)[0])
        for cost in (0, 4):
            self.assertEqual(
                join.with_a_machine(worth([], NOW), self.places(), cost), ["No place is paid now."]
            )


CAME = LAST - 11 * DAY
STEPS = [
    (0, [*OLD, (200, 90, 9 * RAO, False), (300, 14, 0, False), (301, 15, 0, False)]),
    (CAME + 100, [*OLD, (200, 90, 9 * RAO, False), (CAME + 90, 21, 0, False), (CAME + 95, 22, 0, False)]),
    (CAME + DAY + 100, [*OLD, (200, 90, 9 * RAO, False), (CAME + 90, 21, 2 * RAO, False), (CAME + 95, 22, 0, False)]),
    (CAME + 2 * DAY + 100, [*OLD, (200, 90, 9 * RAO, False), (CAME + 90, 21, 2 * RAO, False), (CAME + 2 * DAY, 31, 0, False)]),
]  # fmt: skip
DECIDES = "One account decides alone: the subnet's owner, with 90 % of the scoring power."


class CommandTests(unittest.TestCase):
    """The whole report, with a chain that is not there. Who decides and what was changed is read by others, tested there."""

    def setUp(self) -> None:
        self.changes: object = []
        self.voters: object = mock.Mock()
        for target, answer in (
            ("auditor.join.scores.read", lambda *_: self.answer(self.voters)),
            ("auditor.join.scores.told", lambda _: {"decides": DECIDES}),
            ("auditor.join.rulebook.history", self.history),
        ):
            patch = mock.patch(target, answer)
            patch.start()
            self.addCleanup(patch.stop)

    def history(self, *asked) -> object:
        self.asked = asked
        return self.answer(self.changes)

    def answer(self, what: object) -> object:
        if isinstance(what, Exception):
            raise what
        return what

    def run_it(self, node: Node, *arguments: str) -> str:
        said = io.StringIO()
        with mock.patch("auditor.join.node", return_value=node), contextlib.redirect_stdout(said):
            self.assertEqual(join.main([*arguments]), 0)
        return said.getvalue()

    def paid(self) -> Node:
        """One came for 0.03 TAO and got 0.02 TAO with a payout 20 times a day ever since; the other was pushed out."""
        return Node({7: STEPS}, fees=lambda block: (block > CAME) * 6 * RAO // 100, price=RAO // 20)

    def test_the_parts_are_read_side_by_side(self) -> None:
        """Each waits for the node many times; one after the other, it would take the sum of all."""
        together = threading.Barrier(3, timeout=5)
        real = newcomers.pursue

        def waits(answer):
            def part(*given, **more):
                together.wait()
                return answer(*given, **more)

            return part

        with (
            mock.patch("auditor.join.pursue", waits(real)),
            mock.patch("auditor.join.scores.read", waits(lambda *_: None)),
            mock.patch("auditor.join.scores.told", return_value={"decides": DECIDES}),
            mock.patch("auditor.join.rulebook.history", waits(lambda *_: [])),
        ):
            text = self.run_it(self.paid(), "7")
        self.assertIn(DECIDES, text)
        self.assertIn("none of the 42 rules that are compared was changed", text)

    def test_that_it_is_not_started_is_said_once(self) -> None:
        said = "The subnet is not started yet: until its owner does that, nobody is paid. One account decides alone."
        with (
            mock.patch("auditor.join.scores.read"),
            mock.patch("auditor.join.scores.told", return_value={"decides": said}),
        ):
            text = self.run_it(Node({7: STEPS}, started=False), "7")
        self.assertEqual(text.count("The subnet is not started yet"), 1)
        self.assertIn("## Who decides what you get\n\nOne account decides alone.\n", text)

    def test_the_report(self) -> None:
        text = self.run_it(self.paid(), "7", "--cost", "0.1")
        self.assertTrue(text.startswith("# Before you join subnet 7"), text[:80])
        heads = [line for line in text.splitlines() if line.startswith("## ")]
        self.assertEqual(
            heads,
            [
                "## What a place costs",
                "## Did it pay for those who came?",
                "## What places get today",
                "## Who decides what you get",
                "## Do the rules stay as they are?",
                "## What this cannot tell",
            ],
        )
        self.assertIn("A place (UID) costs 0.05 TAO now", text)
        self.assertIn("**1 of them (50 %) has earned back what the place had cost**", text)
        self.assertIn("**With a machine that costs 0.1 TAO a day, 1 of these 2 (50 %) would have", text)
        self.assertIn(DECIDES, text)
        self.assertIn("In the last 30 days none of the 42 rules that are compared was changed.", text)
        self.assertIn(
            "No pay observed is not the same as none: less than 1/65,535 of what all miners get reads as 0",
            text,
        )

    def test_the_rules_that_were_changed(self) -> None:
        """The newest first, and not more than eight."""
        self.changes = [
            Change(
                7,
                "Tempo",
                HEAD - 100 * n,
                1_790_000_000 - n * 86_400,
                (300 + n).to_bytes(2, "little"),
                (301 + n).to_bytes(2, "little"),
            )
            for n in range(9)
        ]
        text = self.run_it(self.paid(), "7")
        self.assertIn(
            "**In the last 30 days a rule was changed 9 times**, the last time on 2026-09-21 14:13 UTC:", text
        )
        self.assertEqual(re.findall(r"→ \*\*(\d+) blocks", text), [str(301 + n) for n in range(8)])
        self.assertRegex(text, r"\n- and 1 before these: `[^`]+ rules 7 --days 30`\n")
        self.assertEqual(self.asked[1:], ([7], HEAD - 30 * DAY, HEAD))
        self.changes = [Change(7, "MaxRegistrationsPerBlock", HEAD - 9, 1_790_000_000, b"\1\0", b"\2\0")]
        text = self.run_it(self.paid(), "7")
        self.assertRegex(
            text, r": \*\*[^*]+\*\*: 1 → \*\*2\*\*, not an owner's setting\n"
        )  # and no star without its meaning
        self.changes = [Change(7, "Tempo", HEAD - 9, 1_790_000_000, b"\1\0", b"\2\0")]
        self.assertIn(
            "**In the last 30 days a rule was changed once**, the last time", self.run_it(self.paid(), "7")
        )

    def test_without_a_cost_the_reader_is_told_how_to_give_one(self) -> None:
        text = self.run_it(self.paid(), "7")
        self.assertNotIn("With a machine that costs", text)
        self.assertIn("`--cost`", text)

    def test_json(self) -> None:
        data = json.loads(self.run_it(self.paid(), "7", "--json", "--cost", "0.1"))
        self.assertEqual(data["had_ten_days"], 2)
        self.assertEqual(data["earned_back"], 1)
        self.assertEqual(data["no_pay_observed"], 1)
        self.assertEqual(data["price_tao"], 0.05)
        self.assertEqual(data["machine_tao_a_day"], 0.1)
        self.assertEqual(data["newcomers_above_the_machine"], 1)
        self.assertEqual(data["who_decides"], DECIDES)
        self.assertEqual(data["rules_changed"], [])
        self.assertEqual(
            {key: data[key] for key in ("accounts", "lost_the_place_since", "earned_back_and_lost_the_place_since", "still_there_and_paid", "repository")},
            {"accounts": 1, "lost_the_place_since": 1, "earned_back_and_lost_the_place_since": 0, "still_there_and_paid": 1, "repository": None},
        )  # fmt: skip
        self.assertEqual(data["lost_the_place_within_blocks"] % 10, 5)

    def test_what_a_program_can_count_on(self) -> None:
        """Whoever reads the JSON reads these names: none of them goes or changes without a new schema."""
        data = json.loads(self.run_it(self.paid(), "7", "--json"))
        self.assertEqual(data["schema"], "subnet-auditor/join/1")
        self.assertEqual(
            " ".join(data),
            "schema network netuid name repository block time days last_sample_block sample_interval_blocks started open "
            "price_tao part_of_the_price_locked for_computing_work protection_blocks places_taken places came had_ten_days "
            "accounts earned_back paid_less_than_the_price no_pay_observed price_not_known earned_back_within_blocks "
            "earned_back_accounts earned_back_seen_paid_at_one_sample_only lost_the_place_since lost_the_place_within_blocks earned_back_and_lost_the_place_since "
            "still_there_and_paid middle_price_paid_tao got_as_much_as_a_place_costs_today left_over_tao_a_day "
            "paid_places_tao_a_day paid_accounts part_of_the_largest_account part_of_the_owners_places machine_tao_a_day "
            "newcomers_above_the_machine places_above_the_machine who_decides rules_changed not_read",
        )
        self.assertEqual((data["came"], data["part_of_the_owners_places"]), (2, 0.818182))

    def test_a_chain_that_has_no_day_behind_it(self) -> None:
        with self.assertRaisesRegex(ChainError, "too young for this question"):
            self.run_it(Node({7: [(0, OLD)]}, head=EVERY + 5), "7", "--network", "local")

    def test_where_the_code_of_the_subnet_is(self) -> None:
        """What the owner wrote on the chain can be anything: only an address of a repository on GitHub is passed on."""
        given = {
            "https://github.com/Some-Team/its.subnet/tree/main": "https://github.com/some-team/its.subnet",
            "https://evil.example/github": None,
            "": None,
        }
        for wrote, told in given.items():
            node = self.paid()
            node.repository = wrote
            text = self.run_it(node, "7")
            self.assertEqual(json.loads(self.run_it(node, "7", "--json"))["repository"], told)
            self.assertNotIn("evil", text)
            if told:
                self.assertIn(f"The owner names this code on the chain: {told}\n", text)
            else:
                self.assertIn("The owner names no repository on GitHub on the chain.", text)

    def test_what_could_not_be_read_is_said_and_the_rest_stays(self) -> None:
        self.voters, self.changes = ChainError("the node is away"), ChainError("the node is tired")
        text = self.run_it(self.paid(), "7")
        self.assertIn("Not read: the node is away.", text)
        self.assertIn("Not read: the node is tired.", text)
        self.assertIn("has earned back", text)
        data = json.loads(self.run_it(self.paid(), "7", "--json"))
        self.assertEqual((data["who_decides"], data["rules_changed"]), (None, None))
        self.assertEqual(data["not_read"], ["the node is away", "the node is tired"])

    def test_what_is_no_question(self) -> None:
        for given in (
            ["0"],
            ["65536"],
            ["7", "--cost", "-1"],
            ["7", "--cost", "nan"],
            ["7", "--cost", "inf"],
            ["7", "--cost", "21000001"],
        ):
            with self.subTest(given), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as end:
                    join.main(given)
                self.assertEqual(end.exception.code, 2)

    def test_the_sample_and_the_newest_block_are_two_moments(self) -> None:
        """Who came is followed to the last sample, and what places get is read now: 500 blocks later another one is paid."""
        ten = (
            LAST - SEASONED
        )  # the last block in which one could come to have had ten days at the last sample
        late = [*STEPS, (ten + 300, [*STEPS[-1][1][:3], (ten + 200, 51, 0, False), STEPS[-1][1][4]]), (LAST + 10, [*OLD, (200, 90, 0, False), (ten + 200, 51, 5 * RAO, False), (CAME + 2 * DAY, 31, 7 * RAO, False)])]  # fmt: skip
        data = json.loads(self.run_it(Node({7: late}, fees=self.paid().fees), "7", "--json"))
        self.assertEqual((data["block"], data["last_sample_block"]), (HEAD, LAST))
        self.assertEqual((data["places_taken"], data["paid_places_tao_a_day"]), (5, [1.4, 1.0]))
        self.assertEqual(
            (data["came"], data["had_ten_days"]),
            (4, 2),
            "200 blocks short of ten days at the sample, though not now",
        )

    def test_who_only_validates_did_not_come_as_a_miner(self) -> None:
        steps = [STEPS[0], (CAME + 100, [*STEPS[1][1][:4], (CAME + 95, 22, 0, True)])]
        data = json.loads(self.run_it(Node({7: steps}, fees=self.paid().fees), "7", "--json"))
        self.assertEqual((data["came"], data["had_ten_days"]), (1, 1))

    def test_a_place_for_computing_work(self) -> None:
        said = "A place can be had for computing work (proof of work), too: that one costs no TAO."
        for more, there in (((), False), ([(storage_key("NetworkPowRegistrationAllowed", 7), b"\1")], True)):
            node = self.paid()
            node.stored = (lambda real, more: lambda block: real(block) | dict(more))(node.stored, more)
            self.assertEqual(said in self.run_it(node, "7"), there)

    def test_which_node_is_asked(self) -> None:
        asked = []

        def node(network):
            asked.append(network)
            return self.paid()

        with mock.patch("auditor.join.node", node), contextlib.redirect_stdout(io.StringIO()):
            join.main(["7"])
            join.main(["7", "--network", "test"])
        self.assertEqual(asked, [newcomers.HISTORY, "test"])

    def test_it_is_a_command_of_the_program(self) -> None:
        with mock.patch("auditor.join.main", return_value=0) as started:
            self.assertEqual(program.main(["join", "67", "--cost", "0.02"]), 0)
        started.assert_called_once_with(["67", "--cost", "0.02"])

    def test_no_such_subnet(self) -> None:
        with self.assertRaisesRegex(ChainError, "there is no subnet 9"):
            self.run_it(self.paid(), "9")

    def test_the_owners_places_get_nothing(self) -> None:
        text = self.run_it(self.paid(), "7")
        self.assertIn(
            "Of the 5 taken places **one is paid as a miner now**: 0.4 TAO a day, by the last payout alone.",
            text,
        )
        self.assertIn("82 % of the miners' pay falls to places of the subnet's owner", text)

    def test_at_the_price_of_today(self) -> None:
        node = self.paid()
        node.price = 100 * RAO
        text = self.run_it(node, "7")
        self.assertIn(
            "A place costs 100 TAO today. At that price none of these 2 would have earned it back.", text
        )
        self.assertNotIn("At that price", self.run_it(self.paid(), "7"))


if __name__ == "__main__":
    unittest.main()
