"""Why a miner's pay changed: what all get, its part of it, and whose scores moved that."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from auditor import why
from auditor.accounts import account_in, address
from auditor.chain import RAO, ChainError, storage_key
from auditor.why import Pay, _jump, record
from tests.fake_votes import HEAD, Steps, Votes, account, key, many, payout, u16

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web"))
import job  # noqa: E402

#           neuron: 0  1  2  3  4  5
ACCOUNTS = [1, 2, 3, 4, 5, 6]  # account 1 owns the subnet; 3, 4 and 5 are miners
FIRST, SECOND, THIRD = HEAD - 7400, HEAD - 3000, HEAD - 210
POWERS = {0: 0.4, 1: 0.35, 2: 0.25}
MINER = address(account(103))


def votes(scores, booked, powers=POWERS, accounts=ACCOUNTS, **more) -> Votes:
    return Votes(
        accounts, powers, scores, booked, names={2: "Strong", 3: "Third"}, registered={4: 90}, **more
    )


def even(part: int = 50) -> dict:
    """All three give miner 3 so many of 100, and the rest to miner 4."""
    return {who: {3: part, 4: 100 - part} if part else {4: 100} for who in POWERS}


class WhyTests(unittest.TestCase):
    def look(self, steps, who=3, days=1, **more) -> why.Why:
        return why.look(Steps(steps, **more), 7, who, "finney", days)

    def test_the_scores_of_one_account(self) -> None:
        """Half of the power is needed: the two others keep the miner at 20 % until the owner follows the third."""
        before = {0: {3: 50, 4: 50}, 1: {3: 50, 4: 50}, 2: {3: 20, 4: 80}}
        after = {0: {3: 20, 4: 80}, 1: {3: 50, 4: 50}, 2: {3: 20, 4: 80}}
        found = self.look(
            {
                FIRST: (votes(before, {3: 0.425 / 0.925, 4: 0.5 / 0.925}), 100 * RAO),
                THIRD: (votes(after, {3: 0.2 / 0.895, 4: 0.695 / 0.895}), 100 * RAO),
            }
        )
        self.assertAlmostEqual(found.then.share, 0.4595, 3)
        self.assertAlmostEqual(found.now.share, 0.2235, 3)
        first, *others = found.shifts
        self.assertEqual(first.account.address, address(account(1)))
        self.assertEqual([round(one, 9) for one in first.gave], [0.5, 0.2])
        self.assertAlmostEqual(first.otherwise, found.then.share, 3)
        self.assertTrue(all(abs(one.otherwise - found.now.share) < 1e-4 for one in others))
        told = why.to_markdown(found)
        self.assertIn("**Miner 3 of subnet 7 gets ", told)
        self.assertIn("| The subnet's owner | 40 % | 50 % → 20 % | 45.9 % |", told)
        self.assertNotIn("| Strong |", told)
        self.assertIn("## Rules that were changed in between\n\nNone.", told)

    def test_no_account_did_it_alone(self) -> None:
        """All three go from 50 to 20: whichever had stayed, the two others would have moved the pay all the same."""
        found = self.look(
            {
                FIRST: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO),
                THIRD: (votes(even(20), {3: 0.2, 4: 0.8}), 100 * RAO),
            }
        )
        self.assertTrue(found.together)
        self.assertIn(f"\n\n{why.TOGETHER}\n", why.to_markdown(found))
        self.assertTrue(why.as_data(found)["together"])

    def test_one_account_did_it(self) -> None:
        before, after = even(), even() | {0: {3: 20, 4: 80}, 2: {3: 20, 4: 80}}
        before[2] = {3: 20, 4: 80}
        found = self.look(
            {
                FIRST: (votes(before, {3: 0.425 / 0.925, 4: 0.5 / 0.925}), 100 * RAO),
                THIRD: (votes(after, {3: 0.2 / 0.895, 4: 0.695 / 0.895}), 100 * RAO),
            }
        )
        self.assertFalse(found.together)
        self.assertNotIn(why.TOGETHER, why.to_markdown(found))
        same = self.look(
            {FIRST: (votes(even(), {3: 0.5, 4: 0.5}), RAO), THIRD: (votes(even(), {3: 0.5, 4: 0.5}), RAO)}
        )
        self.assertFalse(same.together)

    def test_the_power_moved_and_not_the_scores(self) -> None:
        """Nobody scores another way; the power went from who gives the miner all to who gives it nothing."""
        scores = {0: {3: 100}, 1: {4: 100}, 2: {4: 100}}
        found = self.look(
            {
                FIRST: (votes(scores, {3: 1.0}, {0: 0.6, 1: 0.2, 2: 0.2}), 100 * RAO),
                THIRD: (votes(scores, {4: 1.0}, {0: 0.2, 1: 0.4, 2: 0.4}), 100 * RAO),
            }
        )
        self.assertEqual((found.then.share, found.now.share), (1.0, 0.0))
        self.assertFalse(found.together)
        told = why.to_markdown(found)
        self.assertNotIn(why.TOGETHER, told)
        self.assertIn("The scoring power has moved too: with that of then it would be 100 %.", told)

    def test_many_times_as_much(self) -> None:
        self.assertEqual(why._change(20, 4000), "200 times as much as")

    def test_both_parts_make_the_change(self) -> None:
        found = self.look(
            {
                FIRST - 360: (votes(even(), {3: 0.5, 4: 0.5}), 60 * RAO),
                FIRST: (votes(even(), {3: 0.5, 4: 0.5}), 60 * RAO),
                THIRD - 360: (votes(even(20), {3: 0.2, 4: 0.8}), 30 * RAO),
                THIRD: (votes(even(20), {3: 0.2, 4: 0.8}), 30 * RAO),
            }
        )
        self.assertEqual((found.then.blocks, found.now.blocks), (360, 360))
        self.assertAlmostEqual(found.then.a_day, 600, 1)
        self.assertAlmostEqual(found.now.a_day, 120, 1)
        self.assertAlmostEqual(found.by_all + found.by_share, found.now.a_day - found.then.a_day, 6)
        self.assertAlmostEqual(found.by_all, -600 * 0.35, 0)
        self.assertAlmostEqual(found.by_share, -0.3 * 900, 0)
        told = why.to_markdown(found)
        self.assertIn("gets 80 % less than before: 600 → 120 alpha a day.**", told)
        self.assertIn("| All miners together, alpha a day | 1,200 | 600 | −210 |", told)
        self.assertIn(f"is at block {THIRD - 360:,}, ", told)

    def test_the_owner_changes_what_all_get(self) -> None:
        def parts(miners: float) -> bytes:
            return many("Q", [int(part * (2**64 - 1)) for part in (0.82 - miners, 0, 0.18, 0, miners)])

        steps = {
            FIRST: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO),
            THIRD: (votes(even(), {3: 0.5, 4: 0.5}), 50 * RAO),
        }
        for (one, _), miners in zip(steps.values(), (0.4, 0.2), strict=True):
            one.stored[storage_key("SubnetEmissionWeights", 7)] = parts(miners)
        told = why.to_markdown(self.look(steps))
        self.assertIn(
            f"the owner changed the miners' part of the new alpha from 40 % to 20 %. {why.PARTLY}\n", told
        )
        half = votes(even(), {3: 0.5, 4: 0.5})
        half.stored[storage_key("SubnetEmissionWeights", 7)] = parts(0.2)
        told = why.to_markdown(self.look({**steps, THIRD - 720: (half, 50 * RAO)}))
        self.assertIn("the owner changed the miners' part of the new alpha from 40 % to 20 %.\n", told)
        self.assertNotIn(why.PARTLY, told)
        self.assertIn("**Who gets the new alpha**", told)
        self.assertIn("No account's new scores made a difference that counts.", told)

    def test_a_change_too_small_for_a_sign(self) -> None:
        self.assertEqual(
            [why._more(one) for one in (-1e-9, 1e-9, 0, -0.5, 2)], ["almost 0", "almost 0", "0", "−0.5", "+2"]
        )

    def test_another_place(self) -> None:
        """A place that was lost and bought again begins anew."""
        before = votes(even(), {3: 0.5, 4: 0.5})
        after = Votes(ACCOUNTS, POWERS, even(), {3: 0.5, 4: 0.5}, registered={3: THIRD - 900})
        found = self.look({FIRST: (before, 100 * RAO), THIRD: (after, 100 * RAO)})
        self.assertFalse(found.same_place)
        self.assertEqual(found.shifts, ())
        told = why.to_markdown(found)
        self.assertIn(
            f"In between it lost its place, UID 3, and took it again in block {THIRD - 900:,}. Scores from",
            told,
        )
        self.assertIn(why.NOT_ONE_PLACE, told)

    def test_another_place_is_not_taken_apart(self) -> None:
        """What it got is said for both payouts, but not what made the difference: it began anew."""
        given = {who: {3: 80, 4: 20} for who in POWERS}
        after = Votes(ACCOUNTS, POWERS, given, {3: 0.8, 4: 0.2}, registered={3: THIRD - 900})
        found = self.look({FIRST: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO), THIRD: (after, 100 * RAO)})
        self.assertEqual((found.by_all, found.by_share), (None, None))
        told, data = why.to_markdown(found), why.as_data(found)
        self.assertRegex(told, r"\| This miner's part of it \| 50 % \| 80 % \| +\|\n")
        self.assertRegex(told, r"\| All miners together, alpha a day \| [\d.,]+ \| [\d.,]+ \| +\|\n")
        self.assertRegex(
            told, r"\| \*\*This miner, alpha a day\*\* \| [\d.,]+ \| [\d.,]+ \| \*\*.[\d.,]+\*\* \|\n"
        )
        self.assertEqual(
            [
                data[name]
                for name in ("alpha_a_day_by_what_all_get", "alpha_a_day_by_its_part", "part_by_the_scores")
            ],
            [None, None, None],
        )

    def test_nobody_got_anything_with_the_first_payout(self) -> None:
        """Then the miner had no part of it that could have grown: 0 of 0 is not 0 %."""
        found = self.look(
            {FIRST: (votes(even(), {3: 0.5, 4: 0.5}), 0), THIRD: (votes(even(), {3: 0.5, 4: 0.5}), 200 * RAO)}
        )
        self.assertEqual((found.then.share, found.by_all, found.by_share), (None, None, None))
        self.assertEqual(found.now.share, 0.5)
        told, data = why.to_markdown(found), why.as_data(found)
        self.assertIn(why.NOTHING_TO_SHARE, told)
        self.assertRegex(told, r"\| This miner's part of it \| none was paid \| 50 % \| +\|\n")
        self.assertEqual((data["then"]["part"], data["now"]["part"]), (None, 0.5))
        self.assertIn(why.NOTHING_TO_SHARE, data["said"])

    def test_it_got_nothing_of_what_was_paid(self) -> None:
        """0 of 100 is a part, and it grew."""
        found = self.look(
            {
                FIRST: (votes(even(0), {4: 1.0}), 100 * RAO),
                THIRD: (votes(even(20), {3: 0.2, 4: 0.8}), 100 * RAO),
            }
        )
        self.assertEqual(found.then.share, 0)
        self.assertAlmostEqual(found.by_all + found.by_share, found.now.a_day - found.then.a_day, 6)

    def test_since_when_it_has_its_place_is_not_known(self) -> None:
        """Two blocks that are missing are not the same block."""
        steps = {block: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO) for block in (FIRST, THIRD)}
        for one, _ in steps.values():
            del one.stored[key("BlockAtRegistration", u16(7), u16(3))]
        found = self.look(steps)
        self.assertFalse(found.same_place)
        self.assertIn(why.SINCE_WHEN, why.to_markdown(found))

    def test_the_first_payout_of_a_subnet(self) -> None:
        """Over how many blocks it was gathered is not written down anywhere, so there is no pay a day."""
        steps = {
            block: (votes(even(), {3: 0.5, 4: 0.5}, born=FIRST - 400), 100 * RAO) for block in (FIRST, THIRD)
        }
        self.assertEqual(self.look(steps).then.blocks, 360)
        for one, _ in steps.values():
            one.stored[storage_key("NetworkRegisteredAt", 7)] = (FIRST - 100).to_bytes(8, "little")
        with self.assertRaisesRegex(
            ChainError, f"the payout in block {FIRST:,} was the first one of subnet 7"
        ):
            self.look(steps)

    def test_a_validator_with_another_place(self) -> None:
        """The owner's validator came back under another number. Its earlier scores are still the owner's earlier scores."""
        owners, may = [1, 2, 3, 4, 5, 1], [0, 1, 5]
        before = votes(
            {0: {3: 50, 4: 50}, 1: {3: 20, 4: 80}},
            {3: 0.38 / 0.88, 4: 0.5 / 0.88},
            {0: 0.6, 1: 0.4},
            owners,
            permits=may,
        )
        after = votes(
            {5: {3: 20, 4: 80}, 1: {3: 20, 4: 80}}, {3: 0.2, 4: 0.8}, {5: 0.6, 1: 0.4}, owners, permits=may
        )
        found = self.look({FIRST: (before, 100 * RAO), THIRD: (after, 100 * RAO)})
        owner = next(one for one in found.shifts if one.account.mine)
        self.assertAlmostEqual(owner.otherwise, 0.38 / 0.88, 3)
        self.assertAlmostEqual(found.by_power, 0.2, 6)

    def test_the_mechanisms_have_other_parts(self) -> None:
        """Two mechanisms, the miner works for the first. The scores stay, the owner gives that one less."""

        def two(parts):
            one = votes(even(), {3: 0.5, 4: 0.5}, second={who: {4: 100} for who in POWERS}, parts=parts)
            one.stored[key("Incentive", u16(7 + 4096))] = many("H", [0, 0, 0, 0, 65535, 0])
            return one

        found = self.look(
            {FIRST: (two([49_151, 16_384]), 100 * RAO), THIRD: (two([16_384, 49_151]), 100 * RAO)}
        )
        self.assertAlmostEqual(found.then.share, 0.375, 3)
        self.assertAlmostEqual(found.now.share, 0.125, 3)
        self.assertIn("with those of then, its part would be 37.5 %", why.to_markdown(found))
        data = why.as_data(found)
        self.assertEqual([one["mechanism"] for one in data["now"]["mechanisms"]], [0, 1])
        self.assertEqual(data["now"]["mechanisms"][1]["rao_of_alpha"], 0)
        self.assertEqual(
            sum(one["rao_of_alpha"] for one in data["now"]["mechanisms"]), data["now"]["rao_of_alpha"]
        )

    def test_what_is_read_and_what_is_worked_out(self) -> None:
        steps = {block: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO) for block in (FIRST, THIRD)}
        data = why.as_data(self.look(steps))
        self.assertEqual(data["note"], why.NOTE)
        self.assertRegex(data["now"]["block_hash"], r"^0x[0-9a-f]{64}$")

    def test_it_lost_its_place(self) -> None:
        before = votes(even(), {3: 0.5, 4: 0.5})
        after = votes({who: {1: 1} for who in POWERS}, {1: 1.0}, accounts=ACCOUNTS[:3])
        steps = {FIRST: (before, 100 * RAO), THIRD: (after, 100 * RAO)}
        told = why.to_markdown(self.look(steps, MINER))
        self.assertIn("**This miner of subnet 7 has lost its place, UID 3: ", told)
        with self.assertRaisesRegex(ChainError, "there is no place 3 on subnet 7"):
            self.look(steps, 3)
        self.assertEqual(self.look(steps, MINER).now.uid, None)

    def test_paid_no_more_and_never_paid(self) -> None:
        steps = {
            FIRST: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO),
            THIRD: (votes(even(0), {4: 1.0}), 100 * RAO),
        }
        self.assertIn("is not paid any more: ", why.headline(self.look(steps)))
        self.assertEqual(
            why.headline(self.look(steps, 5)), "Miner 5 of subnet 7 got nothing with either payout."
        )
        self.assertNotIn("| This miner", why.to_markdown(self.look(steps, 5)))

    def test_the_owners_own_place(self) -> None:
        steps = {block: (votes({1: {0: 1}}, {0: 1.0}), 100 * RAO) for block in (FIRST, THIRD)}
        told = why.to_markdown(self.look(steps, 0))
        self.assertIn(
            "The place belongs to the subnet's owner. What is given to it is burned or recycled", told
        )

    def test_scores_that_do_not_give_what_the_chain_wrote(self) -> None:
        """Then nothing is said about whose scores moved the part."""
        steps = {
            FIRST: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO),
            THIRD: (votes(even(20), {3: 0.4, 4: 0.6}), 100 * RAO),
        }
        found = self.look(steps)
        self.assertEqual(found.shifts, ())
        self.assertIn(
            "Not said: what this tool works out from the scores is not what", why.to_markdown(found)
        )

    def test_the_power_moves(self) -> None:
        given = {0: {3: 50, 4: 50}, 1: {3: 20, 4: 80}}
        steps = {
            FIRST: (votes(given, {3: 0.5, 4: 0.5}, {0: 0.6, 1: 0.4}), 100 * RAO),
            THIRD: (votes(given, {3: 0.2, 4: 0.8}, {0: 0.4, 1: 0.6}), 100 * RAO),
        }
        with mock.patch.object(why, "SAME", 1):  # what the chain would pay is not the point here
            found = self.look(steps)
            self.assertIn("The scoring power has moved too: with that of then", why.to_markdown(found))

    def test_json_and_the_command(self) -> None:
        steps = {
            FIRST: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO),
            SECOND: (votes(even(40), {3: 0.4, 4: 0.6}), 100 * RAO),
            THIRD: (votes(even(40), {3: 0.4, 4: 0.6}), 100 * RAO),
        }
        told = io.StringIO()
        with mock.patch.object(why, "node", lambda network: Steps(steps)), redirect_stdout(told):
            self.assertEqual(why.main(["7", MINER, "--json"]), 0)
            found = json.loads(told.getvalue())
            self.assertEqual(why.main(["7", "3", "--from", str(FIRST), "--to", str(THIRD)]), 0)
        self.assertEqual((found["schema"], found["hotkey"], found["now"]["uid"]), (why.SCHEMA, MINER, 3))
        self.assertEqual(found["largest_step_at_block"], SECOND)
        self.assertEqual((found["then"]["block"], found["now"]["block"]), (FIRST, THIRD))
        self.assertEqual(len(found["scores"]), 3)
        self.assertEqual(len(found["payouts"]), 3)

    def test_nothing_to_compare(self) -> None:
        steps = {THIRD: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO)}
        ask = Steps({FIRST: steps[THIRD], THIRD: steps[THIRD]})
        with self.assertRaisesRegex(ChainError, "there is only one payout"):
            why.look(ask, 7, 3, first=THIRD + 5)
        with self.assertRaisesRegex(ChainError, "nobody is neither a number nor the address of a hotkey"):
            why.look(ask, 7, "nobody")


class PageTests(unittest.TestCase):
    """The same answer on the web page, where Python has no threads and the browser asks the node."""

    def setUp(self) -> None:
        self.ask, self.sent = (
            Steps(
                {
                    FIRST: (votes(even(), {3: 0.5, 4: 0.5}), 100 * RAO),
                    THIRD: (votes(even(20), {3: 0.2, 4: 0.8}), 100 * RAO),
                }
            ),
            [],
        )

    def send(self, address: str, text: str) -> str:
        asked = json.loads(text)
        self.sent.append((address, len(asked)))
        answers = [
            {"jsonrpc": "2.0", "id": one["id"], "result": self.ask(one["method"], one["params"])}
            for one in asked
        ]
        return json.dumps(answers[::-1])  # a node may answer in any order

    def asked(self, **more) -> str:
        given = {"netuid": 7, "who": "3", "network": "finney", "days": 1, "first": None, "last": None}
        return json.dumps(given | more)

    def test_the_page_says_what_the_command_says(self) -> None:
        with mock.patch("auditor.chain.ThreadPoolExecutor", side_effect=RuntimeError("no threads here")):
            found = json.loads(job.pay(self.asked(), self.send))
        self.assertEqual(found, why.as_data(why.look(self.ask, 7, "3", steps=job.STEPS)))
        self.assertEqual({address for address, _ in self.sent}, {why.HISTORY})
        self.assertLessEqual(max(count for _, count in self.sent), job.TOGETHER)
        self.assertLess(len(self.sent), 60)  # the public node takes about a hundred in a minute

    def test_why_there_is_no_answer(self) -> None:
        with self.assertRaisesRegex(job.Refused, r"^There is no place 9 on subnet 7\.$"):
            job.pay(self.asked(who="9"), self.send)

        def busy(address: str, text: str) -> str:
            raise OSError("429")

        with self.assertRaisesRegex(
            job.Refused, "^The chain could not be reached, or .* Wait a minute, then ask again"
        ):
            job.pay(self.asked(network="test"), busy)
        for wrong in (
            "busy",
            "[]",
            '{"error": {"message": "no"}}',
            '[{"id": 0, "error": {"message": "no"}}]',
        ):
            with self.assertRaisesRegex(job.Refused, "^The node gave no answer that can be read"):
                job.pay(self.asked(), lambda address, text, wrong=wrong: wrong)


class PartTests(unittest.TestCase):
    def test_the_largest_step_is_followed_to_its_payout(self) -> None:
        pays = {100 * n: 10.0 if n < 37 else 4.0 for n in range(101)}

        def look(block: int) -> Pay:
            at = block // 100 * 100
            return Pay(at, 0, 3, int(pays[at] * RAO), 20 * RAO, 7200)

        points = [look(block) for block in (0, 2500, 5000, 7500, 10_000)]
        one, other = _jump(points, look)
        self.assertEqual((one.block, other.block), (3600, 3700))
        self.assertIsNone(_jump(points[2:], look))

    def test_the_record_of_a_payout(self) -> None:
        got = [0, 5 * RAO, 0, 7 * RAO]
        shares = [0, 30_000, 0, 35_535]
        events = b"\1\2" + payout(7, [1, 2, 3, 4]) + b"\3" + payout(7, got) + b"\2\7"
        self.assertEqual(record(events, 7, shares), got)
        self.assertIsNone(record(events, 8, shares))
        self.assertIsNone(record(events, 7, [30_000, 0, 0, 35_535]))
        self.assertEqual(record(payout(7, [0, 0, 0, 0]), 7, shares), [0, 0, 0, 0], "a subnet not started yet")

    def test_bytes_that_only_look_like_a_record(self) -> None:
        """Nothing is taken for a payout that is not a whole event of the chain's own work at the start of a block."""
        shares, bare = [32_767, 32_768], u16(7) + many("Q", [1, 1])
        for other in ([0, 0], [999, 1]):
            self.assertIsNone(record(u16(7) + many("Q", other) + b"\3" + bare, 7, shares))
        self.assertEqual(record(u16(7) + many("Q", [0, 0]) + b"\3" + payout(7, [1, 1]), 7, shares), [1, 1])
        whole = payout(7, [1, 1])
        for wrong in (
            b"\0" + whole[1:],
            whole[:1] + b"\6" + whole[2:],
            whole[:-1] + b"\4",
            whole[:-1],
            whole[:-9],
        ):
            self.assertIsNone(record(b"\4" + wrong, 7, shares), wrong)

    def test_two_records_of_one_payout(self) -> None:
        """Which of them is right cannot be told, so neither is taken."""
        self.assertIsNone(record(payout(7, [1, 1]) + payout(7, [2, 2]), 7, [32_767, 32_768]))

    def test_an_address_is_read_as_it_is_written(self) -> None:
        self.assertEqual(account_in(address(account(9))), account(9))
        for wrong in ("", "5", MINER[:-1], MINER + "1", MINER.replace(MINER[7], "z", 1), "0" * 48):
            with self.assertRaises(ValueError):
                account_in(wrong)


if __name__ == "__main__":
    unittest.main()
