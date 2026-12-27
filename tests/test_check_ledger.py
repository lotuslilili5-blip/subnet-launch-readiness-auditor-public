"""tools/check_ledger.py: what the tool says is burned and recycled, against what the chain has booked."""

import importlib.util
import unittest
from pathlib import Path
from unittest import mock

from auditor.chain import STANDARD, ChainError, storage_key
from auditor.update import watch
from tests.fake_chain import five

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_ledger", ROOT / "tools" / "check_ledger.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

HEAD, PAYS = 9_800_000, 10**9
BURNS = (0.9, 0.0, 0.0, 0.1, 0.0)
FIRST = HEAD - tool.TIMES * tool.SPAN
DUE = 100  # a subnet is paid at each block with this rest


class Chain:
    """``subnets``: netuid -> (the split of all rewards, the noted part of the miners' part), and after that, where the
    chain does something else than that says, what it burns and recycles beside it of all, with every block. What goes to
    neurons of the owner is booked when the subnet is paid, and the rest with every block. ``calls``: netuid -> the blocks
    where somebody burns alpha of his own. ``changed``: netuid -> the split before the last of the spans."""

    def __init__(self, subnets, silent=(), slow=(), recycling=(), calls=None, changed=None, tax=0.25):
        self.subnets, self.silent, self.slow, self.recycling = subnets, silent, slow, recycling
        self.calls, self.changed, self.tax, self.asked = calls or {}, changed or {}, tax, 0

    def __call__(self, method, params):
        self.asked += 1
        if method == "chain_getFinalizedHead":
            return hex(HEAD)
        if method == "chain_getHeader":
            return {"number": hex(HEAD)}
        if method == "chain_getBlockHash":
            return [hex(one) for one in params[0]] if isinstance(params[0], list) else hex(params[0])
        keys, at = params
        block = int(at, 16)
        last = block - (block - DUE) % tool.SPAN  # the last payout
        blocks, paid_ = block - FIRST + 10**6, (last - DUE) // tool.SPAN
        stored = {}
        for netuid, (split, noted, *beside) in self.subnets.items():
            burned, recycled = beside or (0.0, 0.0)
            owner = split[4] * noted * PAYS * tool.SPAN * paid_
            own = 400 * PAYS * sum(one <= block for one in self.calls.get(netuid, ()))
            recycles = netuid in self.recycling
            books = [
                (split[0] + burned) * PAYS * blocks + (0 if recycles else owner) + own,
                (split[1] + recycled + self.tax) * PAYS * blocks + (owner if recycles else 0),
            ]
            pending = [last, 77, round(self.tax * PAYS * (block - last + 1))]
            now = self.changed.get(netuid, split) if block < HEAD - tool.SPAN else split
            stored |= {
                storage_key("NetworksAdded", netuid): b"\1",
                storage_key("SubnetEmissionWeights", netuid): five(*now),
                storage_key("MinerBurned", netuid): round(noted * 2**32).to_bytes(16, "little"),
                storage_key("SubnetAlphaOutEmission", netuid): (0 if netuid in self.silent else PAYS).to_bytes(8, "little"),
                storage_key("FirstEmissionBlockNumber", netuid): (5).to_bytes(8, "little"),
                storage_key("SubtokenEnabled", netuid): b"\1",
                storage_key("RecycleOrBurn", netuid): bytes([recycles]),
                storage_key("Tempo", netuid): (7200 if netuid in self.slow else 360).to_bytes(2, "little"),
                storage_key("LastEpochBlock", netuid): last.to_bytes(8, "little"),
                storage_key("PendingPoolLiquidityTax", netuid): b"".join(one.to_bytes(8, "little") for one in pending),
                storage_key("Incentive", netuid): bytes([4, 1, 0]),
                tool.booked("AlphaBurned", netuid): round(books[0]).to_bytes(8, "little"),
                tool.booked("AlphaRecycled", netuid): round(books[1]).to_bytes(8, "little"),
            }  # fmt: skip
        return [{"changes": [[key, "0x" + stored[key].hex() if key in stored else None] for key in keys]}]


class LedgerTests(unittest.TestCase):
    def compare(self, subnets, **more):
        self.chain = Chain(subnets, **more)
        return tool.compare(self.chain)

    def test_the_key_is_the_one_on_the_chain(self):
        """As read at block 9,814,913: AlphaAssets::AlphaBurned of subnet 3, whose hasher is another one."""
        key = tool.booked("AlphaBurned", 3)
        self.assertEqual(len(key), 2 + 2 * (16 + 16 + 8 + 2))
        self.assertTrue(key.endswith("0300"))

    def test_the_same_in_both(self):
        some = {1: (STANDARD, 0.5), 2: (BURNS, 0.0), 3: ((0.0, 0.2, 0.18, 0.41, 0.21), 1.0)}
        found = self.compare(some, recycling=(3,))
        self.assertEqual((found.block, [one.netuid for one in found.lines]), (HEAD, [1, 2, 3]))
        for one in found.lines:
            self.assertAlmostEqual(one.said, one.burned, places=3)
            self.assertAlmostEqual(one.recycles, one.recycled, places=3)
        self.assertFalse(any(map(tool.off, found.lines)))
        self.assertAlmostEqual(found.lines[2].recycles, 0.41, places=3)
        self.assertEqual((found.closer, found.left_out), (0, {}))

    def test_what_the_tool_does_not_read_is_seen(self):
        """This was the fault of December 2026: the split of the owner burned, and the tool said that nothing was."""
        for split, recycling in (
            (BURNS, ()),
            ((0.0, 0.9, 0.0, 0.1, 0.0), ()),
            (STANDARD, (1,)),
            (STANDARD, ()),
        ):
            chain = Chain({1: (split, 0.8), 2: (STANDARD, 0.0)}, recycling=recycling)
            self.assertEqual(tool.verdict(tool.compare(chain)), 0)
            read = watch._row
            blind = lambda *given: [*read(*given)[:1], {"1": 0.0, "2": 0.0}, {}]  # noqa: E731
            with mock.patch.object(watch, "_row", blind):
                found = tool.compare(chain)
            self.assertEqual([one.netuid for one in found.lines if tool.off(one)], [1], (split, recycling))
            self.assertEqual(tool.verdict(found), 1)  # one is enough

    def test_another_way_to_burn_or_to_recycle(self):
        for more in ((0.02, 0.0), (0.0, 0.02)):
            found = self.compare({1: (STANDARD, 0.0), 2: (STANDARD, 0.3, *more)})
            self.assertEqual([one.netuid for one in found.lines if tool.off(one)], [2])

    def test_burned_and_not_recycled(self):
        """Where what goes to neurons of the owner ends is one more thing to be read right."""
        chain = Chain({1: (STANDARD, 0.8)}, recycling=(1,))
        paid = watch._paid
        burning = lambda *given: {
            one: tool.watch.shared(tool.watch.STANDARD, 0.8) for one in paid(*given)
        }  # noqa: E731
        with mock.patch.object(watch, "_paid", burning):
            self.assertEqual(tool.verdict(tool.compare(chain)), 1)

    def test_who_burns_alpha_of_his_own_holds_nothing_back(self):
        """Seen on 27 December 2026: a call after every payout, and small ones in every tenth block, to pay for a service.
        Then the blocks of a payout and before it are read alone."""
        after = [FIRST + DUE + 1 + tool.SPAN * at for at in range(tool.TIMES + 1)]
        often = range(FIRST - 5, HEAD, 10)
        found = self.compare(
            {1: (BURNS, 0.0), 2: (STANDARD, 0.4), 3: (STANDARD, 0.0)}, calls={1: after, 2: often}
        )
        self.assertFalse(any(map(tool.off, found.lines)))
        self.assertEqual(found.closer, 2)
        self.assertEqual(tool.verdict(found), 0)
        self.assertLess(self.chain.asked, 40)

    def test_such_a_call_in_the_very_block_of_a_payout(self):
        """Seen as well, at block 9,810,000 or so. Then another payout is read."""
        paid = [at for at in range(FIRST + 1, HEAD) if at % tool.SPAN == DUE % tool.SPAN]
        self.assertEqual(len(paid), tool.TIMES)
        found = self.compare({1: (STANDARD, 0.4), 2: (STANDARD, 0.0)}, calls={1: paid[-1:], 2: [paid[1] - 1]})
        self.assertEqual((found.closer, tool.verdict(found)), (2, 0))
        found = self.compare({1: (STANDARD, 0.4)}, calls={1: paid})  # with each payout: that is no chance
        self.assertEqual(tool.verdict(found), 1)

    def test_the_report_holds_totals_only(self):
        found = self.compare(
            {1: (STANDARD, 0.0), 2: (STANDARD, 0.0, 0.4, 0.0), 3: (STANDARD, 0.0)}, silent=(3,)
        )
        told = {
            "schema": "slra-ledger-check/2",
            "network": "finney",
            "from_block": HEAD - 1440,
            "to_block": HEAD,
        }
        self.assertEqual(tool.report(found), told | {"subnets": 2, "same": 1, "points": 1, "closer": 1,
                                                     "left_out": {"pays nobody": 1}})  # fmt: skip

    def test_what_cannot_be_compared(self):
        some = {1: (STANDARD, 0.0), 2: (BURNS, 0.0), 3: (STANDARD, 0.0), 4: (STANDARD, 1.0)}
        found = self.compare(some, silent=(3,), slow=(4,), changed={2: STANDARD})
        self.assertEqual([one.netuid for one in found.lines], [1])
        told = {"pays nobody": 1, "paid less often": 1, "another split than before": 1}
        self.assertEqual(found.left_out, told)
        with self.assertRaisesRegex(ChainError, "nothing could be compared"):
            tool.verdict(tool.Found(HEAD, [], 0, {}))


if __name__ == "__main__":
    unittest.main()
