"""The receipt: how the split of the rewards moved after an update."""

import unittest
from dataclasses import replace

from auditor.chain import STANDARD, ChainError, Split, storage_key
from auditor.update import receipt
from tests.fake_chain import five

DAY = 7200  # blocks
START = 1_790_000_000  # the second of block 1,000,000


def vector(shares: dict[int, int], size: int = 8) -> str:
    body = b"".join(shares.get(uid, 0).to_bytes(2, "little") for uid in range(size))
    return "0x" + bytes([size << 2]).hex() + body.hex()


class Node:
    """Blocks of 12 seconds up to ``head``; ``split`` says who is paid at a block, ``kept`` which part nobody gets."""

    def __init__(
        self, split, head=1_000_000, forgotten=0, kept=lambda block: None, divided=lambda block: None, born=5
    ):
        self.split, self.head, self.forgotten, self.kept, self.divided = split, head, forgotten, kept, divided
        self.born = born

    def __call__(self, method, params):
        if method == "chain_getFinalizedHead":
            return hex(self.head)
        if method == "chain_getHeader":
            return {"number": hex(self.head)}
        if method == "chain_getBlockHash":
            return hex(params[0])
        keys, at = params
        block = int(at, 16)
        if block < self.forgotten:
            raise ChainError("the node gave no answer that can be read: State already discarded")
        time = ((START + (block - 1_000_000) * 12) * 1000).to_bytes(8, "little")
        kept, divided = self.kept(block), self.divided(block)
        stored = {
            storage_key("SubnetEmissionWeights", 11): divided and "0x" + five(*divided).hex(),
            storage_key("MinerBurned", 11): (
                None if kept is None else "0x" + round(kept * 2**32).to_bytes(16, "little").hex()
            ),
            storage_key("NetworkRegisteredAt", 11): "0x" + self.born.to_bytes(8, "little").hex(),
            receipt.TIME_KEY: "0x" + time.hex(),
            storage_key("Incentive", 11): vector(self.split(block)),
        }
        return [{"changes": [[key, stored[key]] for key in keys]}]


class ReceiptTests(unittest.TestCase):
    def test_an_update_after_which_the_pot_goes_elsewhere(self):
        turn = 1_000_000 - 5 * DAY
        node = Node(lambda block: {5: 65535} if block <= turn else {2: 65535})
        found = receipt.read(node, 11, START - 5 * 86400 + 5)
        self.assertEqual((found.block, found.usual, found.days), (turn, (0.0,) * 14, 3))
        self.assertEqual(found.moved, 1.0)
        self.assertEqual(found.shares, ((2, 0.0, 1.0, 1.0), (5, 1.0, 0.0, 0.0)))
        text = receipt.to_markdown(found)
        self.assertIn("In the day after it, 100 % of the miners' rewards went to other neurons", text)
        self.assertIn("On none of the 14 days before was it as much (median change 0 %)", text)
        self.assertIn("does not prove", text)
        self.assertIn("The chain has no note of what was held back on each of these days.", text)

    def test_a_subnet_that_always_moves_says_nothing_about_the_update(self):
        node = Node(lambda block: {(block // 3600) % 8: 65535})
        found = receipt.read(node, 11, START - 5 * 86400)
        self.assertIn("On 14 of the 14 days before it was as much or more", receipt.to_markdown(found))

    def test_the_part_that_no_miner_gets(self):
        turn = 1_000_000 - 5 * DAY
        node = Node(lambda block: {1: 9}, kept=lambda block: 0.25 if block <= turn else 1.0)
        found = receipt.read(node, 11, START - 5 * 86400 + 5)
        self.assertEqual((found.withheld_before, found.withheld_after), ((0.25,) * 15, (1.0,) * 3))
        text = receipt.to_markdown(found)
        self.assertIn(
            "**A day later 100 % of the miners' rewards were held back. On the 14 days before it was 25 %.**",
            text,
        )
        self.assertIn("goes to neurons of the subnet's owner", text)

    def test_a_part_that_stays_the_same_is_said_quietly(self):
        found = receipt.read(Node(lambda block: {1: 9}, kept=lambda block: 0.5), 11, START - 5 * 86400)
        self.assertIn("\nA day later 50 % of the miners' rewards were", receipt.to_markdown(found))
        turn = 1_000_000 - 8 * DAY
        found = receipt.read(
            Node(lambda block: {1: 9}, kept=lambda block: 0.1 if block < turn else 0.4), 11, START - 5 * 86400
        )
        self.assertIn(
            "On the 14 days before it was between 10 % and 40 %, on half of them 10 % or less.",
            receipt.to_markdown(found),
        )

        found = receipt.read(
            Node(lambda block: {1: 9}, kept=lambda block: 0.4 if block < turn else 1.0), 11, START - 5 * 86400
        )
        found = replace(found, withheld_before=(0.4, *(1.0,) * 14))
        self.assertIn(
            "On the 14 days before it was between 40 % and 100 %, on half of them or more 100 %.",
            receipt.to_markdown(found),
        )

    def test_the_owner_changed_the_split_in_that_day(self):
        """That is a call on the chain: the update has nothing to do with it."""
        turn = 1_000_000 - 5 * DAY
        node = Node(lambda block: {1: 9}, kept=lambda block: 0.3 if block <= turn else 0.0,
                    divided=lambda block: STANDARD if block <= turn + 99 else Split(0.9446, 0.0, 0.0, 0.0554, 0.0))  # fmt: skip
        found = receipt.read(node, 11, START - 5 * 86400 + 5)
        self.assertEqual((found.withheld_before, found.withheld_after), ((0.3,) * 15, (1.0,) * 3))
        text = receipt.to_markdown(found)
        self.assertIn(
            "A day later 100 % of the rewards that neither validators nor owner get were held back.", text
        )
        self.assertIn(
            "In that day the owner changed the split of all rewards: miners from 41 % to 0 %, ", text
        )
        self.assertIn("That is a call on the chain, and not a change of the code.", text)
        node.divided = lambda block: STANDARD
        self.assertNotIn(
            "a call on the chain", receipt.to_markdown(receipt.read(node, 11, START - 5 * 86400 + 5))
        )

    def test_a_young_subnet_is_not_compared_with_the_one_that_had_its_number(self):
        """The number of a subnet that is gone is given to a new one."""
        update = 1_000_000 - 5 * DAY
        node = Node(lambda block: {1: 9} if block > update - 4 * DAY else {2: 9},
                    kept=lambda block: 0.25 if block > update - 4 * DAY else 1.0, born=update - 4 * DAY + 1)  # fmt: skip
        found = receipt.read(node, 11, START - 5 * 86400 + 5)
        self.assertEqual((found.withheld_before, found.usual), ((0.25,) * 4, (0.0,) * 3))
        self.assertIn(
            "A day later 25 % of the miners' rewards were held back. On the 3 days before it was 25 %.",
            receipt.to_markdown(found),
        )
        node.born = update - 10
        text = receipt.to_markdown(receipt.read(node, 11, START - 5 * 86400 + 5))
        self.assertIn(
            "were held back. When it was committed it was 25 %; the subnet was not a day old.", text
        )
        self.assertIn("There are no days before to compare it with.", text)
        node.born = update + 1
        found = receipt.read(node, 11, START - 5 * 86400 + 5)
        text = receipt.to_markdown(found)
        self.assertEqual((found.moved, found.withheld_after, found.born), (None, (), update + 1))
        self.assertIn(
            "Subnet 11 was registered later, at block 964,001: there are no rewards to compare with.", text
        )
        self.assertNotIn("paid no miner", text)

    def test_an_update_of_today_has_no_receipt_yet(self):
        found = receipt.read(Node(lambda block: {1: 9}), 11, START - 3600)
        self.assertEqual((found.days, found.moved), (0, None))
        self.assertIn("less than a day old", receipt.to_markdown(found))

    def test_a_node_without_history_is_named(self):
        with self.assertRaisesRegex(ChainError, "history"):
            receipt.read(Node(lambda block: {1: 9}, forgotten=999_000), 11, START - 5 * 86400)

    def test_a_subnet_that_pays_nobody(self):
        found = receipt.read(Node(lambda block: {}), 11, START - 5 * 86400)
        self.assertEqual(found.moved, None)
        self.assertIn("all entries in the incentive vector were zero", receipt.to_markdown(found))

    def test_no_vector_does_not_hide_a_change_in_the_held_share(self):
        turn = 1_000_000 - 5 * DAY
        for empty_before in (True, False):
            node = Node(lambda b: {} if (b <= turn) == empty_before else {1: 3},
                        kept=lambda b: 0.10 if b <= turn else 1.0)
            found = receipt.read(node, 11, START - 5 * 86400)
            text = receipt.to_markdown(found)
            self.assertIn("A day later 100 %", text)
            self.assertIn("days before it was 10 %", text)
            self.assertIn("cannot be compared", text)
            self.assertIsNone(found.moved)

    def test_missing_is_not_an_all_zero_vector(self):
        node = Node(lambda b: {1: 1}, kept=lambda b: 0.5)
        def missing(method, params):
            answer = node(method, params)
            if isinstance(answer, list):
                for row in answer[0]["changes"]:
                    if row[0] == storage_key("Incentive", 11):
                        row[1] = None
            return answer
        found = receipt.read(missing, 11, START - 5 * 86400)
        self.assertEqual(found.incentive_samples, ("missing",) * 4)
        self.assertIn("vector was unavailable", receipt.to_markdown(found))
        self.assertNotIn("paid no miner", receipt.to_markdown(found))

    def test_omitted_storage_rows_are_independent(self):
        node = Node(lambda b: {1: 1}, kept=lambda b: 0.1)
        for name in ("Incentive", "MinerBurned", "SubnetEmissionWeights"):
            def omitted(method, params):
                answer = node(method, params)
                if isinstance(answer, list):
                    rows = answer[0]["changes"]
                    rows[:] = [row for row in rows if row[0] != storage_key(name, 11)]
                return answer

            found = receipt.read(omitted, 11, START - 5 * 86400)
            if name == "Incentive":
                self.assertIsNone(found.moved)
                self.assertEqual(found.withheld_after, (0.1,) * 3)
            else:
                self.assertEqual(found.moved, 0)
                self.assertIsNone(dict(found.partial_withheld)[1])

    def test_an_empty_last_vector_is_not_a_column_of_zero_percentages(self):
        turn = 1_000_000 - 5 * DAY
        node = Node(lambda b: {1: 1, 2: 65535} if b < turn + 3 * DAY else {})
        text = receipt.to_markdown(receipt.read(node, 11, START - 5 * 86400))
        self.assertIn("| 1 | under 0.01 % | under 0.01 % | all entries zero |", text)

    def test_commit_is_separate_from_the_fourteen_prior_days(self):
        turn = 1_000_000 - 5 * DAY
        node = Node(lambda b: {1: 1}, kept=lambda b: 0.0 if b < turn else 1.0)
        found = receipt.read(node, 11, START - 5 * 86400)
        w = receipt.window(found)
        self.assertEqual((w.expected, w.observed, w.low, w.median, w.high, w.at_commit), (14, 14, 0, 0, 0, 1))
        text = receipt.to_markdown(found)
        self.assertIn("On the 14 days before it was 0 %.", text)
        self.assertIn("| Day +1 | 100 % | 0 |", text)

    def test_two_distinct_readings_keep_their_precision_in_the_table(self):
        turn = 1_000_000 - 3 * DAY
        node = Node(lambda b: {1: 1}, kept=lambda b: 0.2176 if b <= turn else 0.22)
        text = receipt.to_markdown(receipt.read(node, 11, START - 3 * 86400))
        self.assertIn("On the 14 days before it was 21.76 %.", text)
        self.assertIn("| Commit | 21.76 % | — |", text)
        self.assertIn("| Day +1 | 22 % | +0.24 |", text)

    def test_reversal_and_a_missing_day_are_visible(self):
        turn = 1_000_000 - 5 * DAY
        node = Node(lambda b: {1: 1}, kept=lambda b: {1: 0.5, 2: None}.get((b - turn) // DAY, 0.2))
        found = receipt.read(node, 11, START - 5 * 86400)
        self.assertEqual(receipt.window(found).following, ((1, 0.5, 30), (2, None, None), (3, 0.2, 0)))
        text = receipt.to_markdown(found)
        self.assertIn("| Day +1 | 50 % | +30 |", text)
        self.assertIn("| Day +2 | unavailable | — |", text)
        self.assertIn("| Day +3 | 20 % | 0 |", text)

    def test_no_delta_without_commit_and_no_future_samples(self):
        turn = 1_000_000 - DAY
        node = Node(lambda b: {1: 1}, kept=lambda b: None if b == turn else 0.25)
        found = receipt.read(node, 11, START - 86400)
        self.assertEqual(receipt.window(found).following, ((1, 0.25, None),))
        text = receipt.to_markdown(found)
        self.assertIn("| Commit | unavailable | — |", text)
        self.assertIn("| Day +1 | 25 % | — |", text)
        self.assertNotIn("Day +2", text)

    def test_partial_days_keep_their_offsets(self):
        turn = 1_000_000 - 5 * DAY
        node = Node(lambda b: {1: 1}, kept=lambda b: None if b == turn - 12 * DAY else 0.1 if b <= turn else 1.0)
        found = receipt.read(node, 11, START - 5 * 86400)
        readings = dict(found.partial_withheld)
        self.assertEqual((readings[-12], readings[0], readings[1]), (None, 0.1, 1.0))
        text = receipt.to_markdown(found)
        self.assertIn("13 of 14 readings", text)
        self.assertIn("A day later 100 %", text)
        self.assertIn("-12", text)
        self.assertIn("| Day +3 | 100 % | +90 |", text)


if __name__ == "__main__":
    unittest.main()
