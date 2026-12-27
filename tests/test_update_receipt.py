"""The receipt: how the split of the rewards moved after an update."""

import unittest

from auditor.chain import ChainError, storage_key
from auditor.update import receipt

DAY = 7200  # blocks
START = 1_790_000_000  # the second of block 1,000,000


def vector(shares: dict[int, int], size: int = 8) -> str:
    body = b"".join(shares.get(uid, 0).to_bytes(2, "little") for uid in range(size))
    return "0x" + bytes([size << 2]).hex() + body.hex()


class Node:
    """Blocks of 12 seconds up to ``head``; ``split`` says who is paid at a block, ``kept`` which part nobody gets."""

    def __init__(self, split, head=1_000_000, forgotten=0, kept=lambda block: None):
        self.split, self.head, self.forgotten, self.kept = split, head, forgotten, kept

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
        kept = self.kept(block)
        stored = {
            storage_key("MinerBurned", 11): (
                None if kept is None else "0x" + round(kept * 2**32).to_bytes(16, "little").hex()
            ),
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
        self.assertIn("On none of the 14 days before was it as much", text)
        self.assertIn("does not prove", text)
        self.assertNotIn("held back", text)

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
        self.assertIn("paid no miner", receipt.to_markdown(found))


if __name__ == "__main__":
    unittest.main()
