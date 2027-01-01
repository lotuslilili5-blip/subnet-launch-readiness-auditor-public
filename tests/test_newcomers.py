"""What became of the miners who took a place: followed from one reading of the chain to the next."""

from __future__ import annotations

import contextlib
import io
import json
import time
import unittest
from unittest import mock

from auditor import newcomers
from auditor.accounts import hashed
from auditor.chain import KNOWN_RUNTIME, RAO, ChainError, storage_key
from auditor.newcomers import EVERY, Newcomer, Reading, follow, summary
from auditor.update.receipt import TIME_KEY
from tests.fake_chain import five, text
from tests.fake_votes import account, key, many, u16

HEAD = 2_730 * EVERY + 500
LAST = HEAD - 500
DAY = 7200
OWNER = 99


def reading(block: int, entered, paid=(), permits=(), born=1) -> Reading:
    return Reading(block, born, tuple(entered), {uid: 10 for uid in paid}, frozenset(permits))


def one(uid=1, entered=1000, **more) -> Newcomer:
    return Newcomer(**({"uid": uid, "entered": entered, "last": 3600} | more))


class FollowTests(unittest.TestCase):
    def test_who_comes_is_paid_and_is_pushed_out(self) -> None:
        first = reading(3600, [10, 20, 30])
        found = follow([], first, reading(7200, [10, 5000, 30, 6000]))
        self.assertEqual([(one.uid, one.entered, one.paid, one.gone) for one in found],
                         [(1, 5000, None, False), (3, 6000, None, False)])  # fmt: skip
        found = follow(
            found, reading(7200, [10, 5000, 30, 6000]), reading(10800, [10, 5000, 9000, 6000], paid=[1, 2])
        )
        self.assertEqual([(one.uid, one.entered, one.paid) for one in found],
                         [(1, 5000, (7200, 10800)), (3, 6000, None), (2, 9000, (9000, 10800))])  # fmt: skip
        found = follow(
            found, reading(10800, [10, 5000, 9000, 6000]), reading(14400, [10, 12000, 9000, 13000])
        )
        gone = [one for one in found if one.gone]
        self.assertEqual([(one.uid, one.entered, one.paid, one.last) for one in gone],
                         [(1, 5000, (7200, 10800), 10800), (3, 6000, None, 10800)])  # fmt: skip
        self.assertEqual([one.entered for one in found if not one.gone], [9000, 12000, 13000])

    def test_a_place_taken_twice_between_two_readings_is_one_newcomer(self) -> None:
        self.assertEqual(len(follow([], reading(3600, [10]), reading(7200, [7000]))), 1)

    def test_the_first_pay_stays_the_first(self) -> None:
        some = [one(paid=(3600, 7200), last=7200)]
        (after,) = follow(some, reading(7200, [5, 1000]), reading(10800, [5, 1000], paid=[1]))
        self.assertEqual((after.paid, after.last), ((3600, 7200), 10800))

    def test_another_subnet_under_the_same_number(self) -> None:
        some = [one()]
        found = follow(some, reading(3600, [5, 1000]), reading(7200, [5000, 1000, 6000], born=4000))
        self.assertEqual([one.entered for one in found], [5000, 6000])

    def test_fewer_places_and_all_have_moved_up(self) -> None:
        some = [one(uid=2, entered=1000), one(uid=3, entered=1500), one(uid=4, entered=2000)]
        found = follow(
            some, reading(3600, [5, 6, 1000, 1500, 2000]), reading(7200, [5, 1000, 2000], paid=[2])
        )
        self.assertEqual([(one.uid, one.entered, one.gone, bool(one.paid)) for one in found],
                         [(1, 1000, False, False), (3, 1500, True, False), (2, 2000, False, True)])  # fmt: skip


class NumberTests(unittest.TestCase):
    def test_a_part_of_a_whole_is_never_all_nor_nothing(self) -> None:
        said = {part: newcomers.share(part, 1000) for part in (0, 1, 4, 5, 14, 500, 994, 996, 999, 1000)}
        self.assertEqual(
            said,
            {0: "0 %", 1: "under 1 %", 4: "under 1 %", 5: "1 %", 14: "1 %", 500: "50 %",
             994: "99 %", 996: "99 %", 999: "99 %", 1000: "100 %"},
        )  # fmt: skip

    def test_two_digits_that_count(self) -> None:
        for value, said in (
            (1234.5, "1,200"),
            (0.0123, "0.012"),
            (3, "3"),
            (0.000001, "0.000001"),
            (0.0000009, "almost 0"),
            (0, "almost 0"),
        ):
            self.assertEqual(newcomers._few(value), said)

    def test_the_blocks_are_the_same_ones_for_everybody(self) -> None:
        self.assertEqual(newcomers.grid(3 * DAY + 5, 1), [2 * DAY, 2 * DAY + EVERY, 3 * DAY])
        self.assertEqual(newcomers.grid(3 * DAY + EVERY - 1, 1), newcomers.grid(3 * DAY, 1))
        self.assertEqual(len(newcomers.grid(LAST)), 61)
        self.assertEqual(newcomers.grid(DAY, 30), [EVERY, DAY])  # there is no block 0 to ask for


class SummaryTests(unittest.TestCase):
    def test_every_newcomer_is_in_one_group(self) -> None:
        some = [
            one(1, 1000, paid=(3600, 7200), last=7200, account=b"a"),  # waited for 2,600 to 6,200 blocks
            one(2, 2000, paid=(2000, 3600), last=7200, account=b"a"),  # up to 1,600
            one(3, 3000, gone=True, account=b"b"),
            one(4, 4000, last=7200, account=b"c"),
            one(5, 5000, last=7200, voter=True, account=b"d"),  # only validates
        ]
        told = summary(some, protection=2500)
        self.assertEqual((told.came, told.paid, told.lost, told.waiting, told.accounts), (4, 2, 1, 1, 3))
        self.assertEqual(told.first_pay, (1600 + 6200) / 2)
        self.assertEqual(told.late, 1)
        self.assertEqual(
            summary(some, protection=2600).late, 0
        )  # lower bound must strictly exceed current protection
        self.assertEqual(summary(some, protection=14400).paid, told.paid)

    def test_nobody_came(self) -> None:
        told = summary([], protection=5000)
        self.assertEqual((told.came, told.paid, told.first_pay), (0, 0, None))


class Node:
    """``ask`` for some subnets. ``steps``: netuid -> [(block, [(entered, hotkey, paid in rao, permit)])]."""

    def __init__(
        self,
        steps,
        born=None,
        split=None,
        keeps=10**7,
        started=True,
        places=6,
        head=HEAD,
        price=3 * RAO // 100,
        dividends=(),
        alone=False,
        open_=True,
    ) -> None:
        self.price, self.dividends, self.alone, self.open = price, dividends, alone, open_
        self.steps, self.born, self.split, self.keeps, self.seen = steps, born or {}, split, keeps, set()
        self.started, self.places, self.head = started, places, head

    def stored(self, block: int) -> dict[str, bytes]:
        told = {}
        for netuid, steps in self.steps.items():
            here = next((places for at, places in reversed(steps) if at <= block), None)
            if here is None:
                continue
            told |= {
                storage_key("NetworksAdded", netuid): b"\1",
                storage_key("NetworkRegisteredAt", netuid): self.born.get(netuid, 100).to_bytes(8, "little"),
                storage_key("SubnetIdentitiesV3", netuid, "blake2"): text(f"Name {netuid}") + text(""),
                storage_key("SubnetworkN", netuid): len(here).to_bytes(2, "little"),
                storage_key("SubnetOwner", netuid): account(OWNER),
                storage_key("SubtokenEnabled", netuid): bytes([self.started]),
                storage_key("Emission", netuid): many("Q", [pay for _, _, pay, _ in here]),
                storage_key("Incentive", netuid): many("H", [pay and 65535 for _, _, pay, _ in here]),
                storage_key("Dividends", netuid): many("H", self.dividends),
                storage_key("SubnetEpochConsensus", netuid): bytes([self.alone]),
                storage_key("NetworkRegistrationAllowed", netuid): bytes([self.open]),
                storage_key("ValidatorPermit", netuid): many("?", [permit for *_, permit in here]),
                storage_key("ImmunityPeriod", netuid): u16(5000),
                storage_key("MaxAllowedUids", netuid): u16(self.places),
                storage_key("Burn", netuid): self.price.to_bytes(8, "little"),
                storage_key("SubnetTAO", netuid): (1000 * RAO).to_bytes(8, "little"),
                storage_key("SubnetAlphaIn", netuid): (100_000 * RAO).to_bytes(8, "little"),
            }
            if self.split:
                told[storage_key("SubnetEmissionWeights", netuid)] = five(*self.split)
            for uid, (entered, hot, _, _) in enumerate(here):
                told[key("BlockAtRegistration", u16(netuid), u16(uid))] = entered.to_bytes(8, "little")
                told[key("Keys", u16(netuid), u16(uid))] = account(hot)
                told[key("Owner", hashed(account(hot)))] = account(OWNER if hot >= 90 else hot // 10)
        return told

    def __call__(self, method: str, params: list) -> object:
        if method == "chain_getFinalizedHead":
            return hex(self.head)
        if method == "chain_getBlockHash":
            assert min(params[0]) > 0, "a node refuses this"
            return [hex(block) for block in params[0]]
        block = int(params[-1], 16)
        self.seen.add(block)
        if self.head - block > self.keeps:
            raise ChainError("the node gave no answer that can be read: State already discarded for BlockId")
        if method == "chain_getHeader":
            return {"number": hex(block)}
        if method == "state_getRuntimeVersion":
            return {"specVersion": KNOWN_RUNTIME}
        assert method == "state_queryStorageAt", method
        told = self.stored(block)
        told[TIME_KEY] = ((1_700_000_000 + block * 12) * 1000).to_bytes(8, "little")
        return [{"changes": [[k, "0x" + told[k].hex() if k in told else None] for k in params[0]]}]


OLD = [(100 + uid, 50 + uid, 0, True) for uid in range(2)]
STEPS = [
    (0, [*OLD, (200, 13, 5 * RAO, False), (300, 14, 0, False), (301, 15, 0, False)]),
    # two come on the same day, of one account; one of them is paid a day later, the other is pushed out after two
    (LAST - 10 * DAY + 100, [*OLD, (200, 13, 5 * RAO, False), (LAST - 10 * DAY + 90, 21, 0, False), (LAST - 10 * DAY + 95, 22, 0, False)]),
    (LAST - 9 * DAY + 100, [*OLD, (200, 13, 5 * RAO, False), (LAST - 10 * DAY + 90, 21, 2 * RAO, False), (LAST - 10 * DAY + 95, 22, 0, False)]),
    (LAST - 8 * DAY + 100, [*OLD, (200, 13, 5 * RAO, False), (LAST - 10 * DAY + 90, 21, 2 * RAO, False), (LAST - 8 * DAY + 50, 31, 0, False)]),
    # the owner's own, and one that only validates
    (LAST - 1 * DAY + 100, [*OLD, (LAST - DAY + 20, 90, 9 * RAO, False), (LAST - 10 * DAY + 90, 21, 2 * RAO, False), (LAST - 8 * DAY + 50, 31, 0, False),
                            (LAST - DAY + 30, 41, 0, True)]),
]  # fmt: skip


class MovedTests(unittest.TestCase):
    def test_places_were_taken_away_and_filled_again_between_two_readings(self) -> None:
        some = [one(uid=2, entered=1000), one(uid=3, entered=1500), one(uid=4, entered=2000)]
        found = follow(
            some,
            reading(3600, [5, 6, 1000, 1500, 2000]),
            reading(7200, [6, 1000, 2000, 5000, 5001], paid=[2]),
        )
        self.assertEqual([(one.uid, one.entered, one.gone, bool(one.paid)) for one in found],
                         [(1, 1000, False, False), (3, 1500, True, False), (2, 2000, False, True),
                          (3, 5000, False, False), (4, 5001, False, False)])  # fmt: skip


class WagesTests(unittest.TestCase):
    """What the chain writes down as pay, made as the chain makes it, and back to what each miner got."""

    def pays(self, won, earned, miners, validators, alone=False, sizes=(1,), whole=RAO):
        rows = won if isinstance(won[0], list) else [won]
        mine = [
            sum(size * row[uid] for size, row in zip(sizes, rows)) / sum(sizes) for uid in range(len(earned))
        ]
        got = [part / 65535 * miners * whole for part in mine]
        both = miners + validators
        if alone:
            stored = [one + part / 65535 * validators * whole for one, part in zip(got, earned)]
        else:
            stored = [(one + part) / 65535 / 2 * both * whole for one, part in zip(mine, earned)]
        found = newcomers.wages(
            [round(one) for one in stored], rows, sizes, earned, (miners, validators), alone
        )
        self.assertEqual(set(found), {uid for uid, one in enumerate(got) if one})
        for uid, pay in found.items():
            self.assertAlmostEqual(pay / got[uid], 1, 4)

    def test_every_kind_of_split(self) -> None:
        won, earned = [0, 40000, 20000, 5535], [30000, 0, 35535, 0]
        for alone in (False, True):
            for miners, validators in ((0.41, 0.41), (0.1, 0.28), (0.5, 0.3), (0.4, 0)):
                self.pays(won, earned, miners, validators, alone)

    def test_several_mechanisms(self) -> None:
        self.pays([[65535, 0, 0], [0, 30000, 35535]], [0, 40000, 25535], 0.2, 0.5, sizes=(3, 1))

    def test_without_a_part_there_is_no_pay(self) -> None:
        self.assertEqual(newcomers.wages([RAO, RAO], [[65535, 0]], [1], [0, 65535], (0, 0.5), False), {})
        self.assertEqual(newcomers.wages([RAO], [[0]], [1], [0], (0.5, 0.5), False), {})


class CommandTests(unittest.TestCase):
    def run_it(self, node: Node, *arguments: str) -> str:
        told = io.StringIO()
        with mock.patch("auditor.newcomers.node", lambda network: node), contextlib.redirect_stdout(told):
            self.assertEqual(newcomers.main(["7", *arguments]), 0)
        return " ".join(told.getvalue().split())

    def test_the_report(self) -> None:
        node = Node({7: STEPS})
        told = self.run_it(node)
        self.assertIn("# The newcomers of subnet 7 (Name 7)", told)
        self.assertIn("In the last 30 days miners took 3 places, for 2 accounts.", told)
        self.assertIn(
            "**1 (33 %) has been paid at least once.** First pay was observed within 36 hours. **At the last sample, it was paid.**",
            told,
        )
        self.assertIn("**1 (33 %) was replaced with no pay observed.**", told)
        self.assertIn("**1 (33 %) is still there, with no pay observed.**", told)
        self.assertIn(
            "A place (UID) costs 0.03 TAO now; that is not given back, and the price moves with every place that is taken. The "
            "place is protected for 5,000 blocks (17 hours).",
            told,
        )
        self.assertIn(
            "All 6 places are taken: whoever comes pushes out one that is no longer protected and is paid",
            told,
        )
        self.assertIn(
            "The newcomer that is paid gets 40 alpha a day, worth 0.4 TAO. A place costs less than one day of that.",
            told,
        )
        self.assertIn("others that are better, or a subnet that pays only the best few.", told)
        self.assertEqual(max(node.seen), HEAD)
        self.assertEqual({block % EVERY for block in node.seen}, {0, 500})
        self.assertEqual(min(node.seen), LAST - 30 * DAY)

    def test_late_pay_is_named_for_the_owner(self) -> None:
        self.assertIn("longer than today's protection", self.run_it(Node({7: STEPS})))

    def test_the_pay_is_the_miners_part_and_not_what_the_chain_stores(self) -> None:
        """It stores a place's part of both, as if miners and validators had the same."""
        for split, alone, said in (
            ((0.2, 0, 0, 0.6, 0.2), False, "gets 20 alpha a day"),
            ((0.0, 0, 0, 0.2, 0.6), False, "gets 60 alpha a day"),
            ((0.2, 0, 0, 0.6, 0.2), True, "gets 40 alpha a day"),
        ):
            self.assertIn(said, self.run_it(Node({7: STEPS}, split=split, alone=alone)))

    def test_without_a_miners_part_nobody_is_paid_whatever_is_stored(self) -> None:
        told = self.run_it(Node({7: STEPS}, split=(0.41, 0, 0.18, 0.41, 0)))
        self.assertIn("**No pay was observed for these newcomers.**", told)

    def test_no_place_can_be_bought(self) -> None:
        told = self.run_it(Node({7: STEPS}, open_=False))
        self.assertIn(
            "**The owner has closed the registration: no place can be bought now.** In the last", told
        )
        self.assertNotIn("whoever comes", told)
        self.assertIn("A place (UID) costs", self.run_it(Node({7: STEPS})))

    def test_nobody_was_paid(self) -> None:
        steps = [
            (at, [(entered, hot, 0, permit) for entered, hot, _, permit in places]) for at, places in STEPS
        ]
        told = self.run_it(Node({7: steps}))
        self.assertIn("**No pay was observed for these newcomers.**", told)
        self.assertNotIn("alpha a day", told)

    def test_the_miners_part_is_nothing(self) -> None:
        steps = [
            (at, [(entered, hot, 0, permit) for entered, hot, _, permit in places]) for at, places in STEPS
        ]
        nothing = "**The owner has set the miners' part of the new alpha to 0 %: miners get none of it.** In the last 30"
        asleep = (
            "**The subnet is not started yet: until its owner does that, nobody is paid.** In the last 30"
        )
        self.assertIn(
            nothing, self.run_it(Node({7: steps}, split=(0.41, 0, 0.18, 0.41, 0)))
        )  # before all else
        self.assertIn(asleep, self.run_it(Node({7: steps}, started=False)))
        self.assertIn("(Name 7) Pay is sampled every 12 hours.", self.run_it(Node({7: steps})))

    def test_who_was_paid_once_may_not_be_paid_now(self) -> None:
        came = LAST - 4 * DAY + 10
        some = [(came + n, 20 + 10 * n, RAO, False) for n in range(3)]
        for still, said in ((0, "none of them were"), (1, "one of them was"), (2, "2 (67 %) were")):
            after = [(entered, hot, (n < still) * RAO, no) for n, (entered, hot, _, no) in enumerate(some)]
            told = self.run_it(
                Node({7: [STEPS[0], (came + 5, [*OLD, *some]), (came + DAY, [*OLD, *after])]}, places=99)
            )
            self.assertIn(
                f"**3 (100 %) have been paid at least once.** Median time to first observed pay was 12 hours. **At the last sample, {said} "
                "paid.**",
                told,
            )
        gone = Node({7: [STEPS[0], (came + 5, [*OLD, some[0]]), (came + DAY, OLD)]}, places=99)
        self.assertIn("**At the last sample, it was not paid.**", self.run_it(gone))

    def test_the_price_beside_the_pay(self) -> None:
        came = LAST - 2 * DAY + 10
        for pay, said in ((RAO // 53, "A place costs as much as 8 days of that."), (RAO // 7, "A place costs as much as 1 day of that.")):  # fmt: skip
            told = self.run_it(Node({7: [STEPS[0], (came + 5, [*OLD, (came, 20, pay, False)])]}, places=99))
            self.assertIn(said, told)
        free = Node({7: [STEPS[0], (came + 5, [*OLD, (came, 20, RAO, False)])]}, places=99, price=0)
        self.assertNotIn("of that", self.run_it(free))

    def test_nobody_came(self) -> None:
        self.assertIn("In the last 30 days no miner took a place.", self.run_it(Node({7: STEPS[:1]})))

    def test_places_are_left(self) -> None:
        self.assertIn(
            "6 of 256 places are taken: nobody is pushed out now.", self.run_it(Node({7: STEPS}, places=256))
        )

    def test_a_subnet_that_is_younger(self) -> None:
        born = LAST - 9 * DAY
        node = Node(
            {
                7: [
                    (born, [(born, 50, 0, True)]),
                    (born + 20, [(born, 50, 0, True), (born + 10, 21, RAO, False)]),
                ]
            },
            born={7: born},
        )
        self.assertIn("**1 (100 %) has been paid at least once.**", self.run_it(node))

    def test_json(self) -> None:
        told = json.loads(self.run_it(Node({7: STEPS}), "--json"))
        self.assertEqual(
            told,
            {
                "schema": "slra-newcomers/1",
                "network": "finney",
                "netuid": 7,
                "name": "Name 7",
                "days": 30,
                "block": LAST,
                "time": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(1_700_000_000 + LAST * 12)),
                "terms_time": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(1_700_000_000 + HEAD * 12)),
                "sample_interval_blocks": EVERY,
                "protection_basis": "current",
                "started": True,
                "came": 3,
                "accounts": 2,
                "paid": 1,
                "pushed_out_without_pay": 1,
                "waiting": 1,
                "first_pay_within_blocks": DAY - 90 + EVERY,
                "first_pay_after_protection": 1,
                "paid_now": 1,
                "alpha_a_day": 40.0,
                "worth_tao_a_day": 0.4,
                "price_tao": 0.03,
                "protection_blocks": 5000,
                "places_taken": 6,
                "places": 6,
                "miners_part": 0.41,
            },
        )

    def test_several_of_each(self) -> None:
        more = [(LAST - 2 * DAY + n, 20 + 10 * n, (n > 1) * n * RAO, False) for n in range(1, 6)]
        told = self.run_it(Node({7: [STEPS[0], (LAST - 2 * DAY + 10, [*OLD, *more])]}, places=7))
        self.assertIn("miners took 5 places, for 5 accounts.", told)
        self.assertIn(
            "**4 (80 %) have been paid at least once.** Median time to first observed pay was 12 hours. **At the last sample, 4 (80 %) were paid.**",
            told,
        )
        self.assertIn("**1 (20 %) is still there, with no pay observed.**", told)
        self.assertIn(
            "The middle one of the 4 newcomers that are paid gets 70 alpha a day, worth 0.7 TAO.", told
        )
        self.assertNotIn("pushed out without", told)
        self.assertNotIn("beyond today's protection period", told)
        some = [(entered, hot, 0, permit) for entered, hot, _, permit in more[:2]]
        told = self.run_it(Node({7: [STEPS[0], (LAST - 2 * DAY + 10, [*OLD, *some])]}))
        self.assertIn("**2 (100 %) are still there, with no pay observed.**", told)
        told = self.run_it(
            Node({7: [STEPS[0], (LAST - 2 * DAY + 10, [*OLD, *some]), (LAST - DAY + 10, OLD)]})
        )
        self.assertIn("**2 (100 %) were replaced with no pay observed.**", told)
        told = self.run_it(Node({7: [STEPS[0], (LAST - 2 * DAY + 10, [*OLD, some[0]])]}))
        self.assertIn("miners took a place, for one account.", told)

    def test_who_came_in_the_very_block_of_the_first_reading_was_there(self) -> None:
        first = LAST - 30 * DAY
        self.assertIn("no miner took a place", self.run_it(Node({7: [(0, [*OLD, (first, 13, RAO, False)])]})))
        self.assertIn(
            "miners took a place",
            self.run_it(Node({7: [(0, OLD), (first + 1, [*OLD, (first + 1, 13, RAO, False)])]})),
        )

    def test_another_subnet_got_the_number_since_the_last_reading(self) -> None:
        node = Node({7: STEPS})
        node.born[7] = LAST + 1  # the readings before are of the other one
        self.assertIn("no miner took a place", self.run_it(node))
        node.born[7] = LAST - 8 * DAY + 50
        self.assertIn("miners took a place, for one account", self.run_it(node))

    def test_what_is_no_question(self) -> None:
        for wrong in (["0"], ["65536"], ["7", "--days", "0"], ["7", "--days", "91"], []):
            with self.assertRaises(SystemExit) as end, contextlib.redirect_stderr(io.StringIO()):
                newcomers.main(wrong)
            self.assertEqual(end.exception.code, 2, wrong)
        for days in (1, 90):
            self.assertIn(f"In the last {days} days", self.run_it(Node({7: STEPS}), "--days", str(days)))

    def test_several_were_paid_late(self) -> None:
        came = LAST - 4 * DAY + 10
        some = [(came + n, 20 + 10 * n, 0, False) for n in range(3)]
        paid = [(entered, hot, RAO, permit) for entered, hot, _, permit in some]
        steps = [STEPS[0], (came + 5, [*OLD, *some]), (came + DAY, [*OLD, *paid])]
        self.assertIn(
            "For 3 newcomers the first pay was seen only after a time longer than today's protection. In between, when all "
            "places are taken, one without pay is among the first to be pushed out. The protection may have been another "
            "one when they came, and the owner can set a longer one.",
            self.run_it(Node({7: steps}, places=5)),
        )

    def test_which_node_is_asked(self) -> None:
        asked = []

        def node(network):
            asked.append(network)
            return Node({7: STEPS})

        with mock.patch("auditor.newcomers.node", node), contextlib.redirect_stdout(io.StringIO()):
            newcomers.main(["7"])
            newcomers.main(["7", "--network", "test"])
        self.assertEqual(asked, [newcomers.HISTORY, "test"])

    def test_a_chain_of_yesterday(self) -> None:
        with self.assertRaisesRegex(ChainError, "younger than a day"):
            self.run_it(Node({7: [(0, OLD)]}, head=2 * EVERY - 1))
        self.assertIn("no miner took a place", self.run_it(Node({7: [(0, OLD)]}, head=2 * EVERY)))

    def test_a_node_without_the_past(self) -> None:
        with self.assertRaisesRegex(ChainError, "discarded"):
            self.run_it(Node({7: STEPS}, keeps=300))

    def test_no_such_subnet(self) -> None:
        with self.assertRaisesRegex(ChainError, "there is no subnet 7 on finney"):
            self.run_it(Node({8: STEPS}))

    def test_going_on_from_what_is_known_gives_the_same(self) -> None:
        node = Node({7: STEPS, 9: STEPS[1:]})
        blocks = newcomers.grid(HEAD)
        whole = newcomers.pursue(node, [7, 9], blocks)
        for cut in (1, 41, 43, 59):
            known = newcomers.pursue(node, [7, 9], blocks[:cut])
            more = newcomers.pursue(node, [7, 9], blocks[cut - 1 :], known)
            self.assertEqual(more, whole)
        self.assertEqual(
            {one.account for one in whole[7]}, {account(2), account(3), account(4), account(OWNER)}
        )
        self.assertGreater(
            len(whole[9]), len(whole[7])
        )  # it is younger: all who are there came in these days


if __name__ == "__main__":
    unittest.main()
