"""Whose miners get less than before: read from the chain for all subnets at once."""

import gzip
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from auditor.__main__ import main
from auditor.chain import STANDARD, ChainError, Split, storage_key
from auditor.update import timeline, watch
from auditor.update.memory import COPY, SCHEMA, Memory, usual
from auditor.update.receipt import TIME_KEY
from auditor.update.rewards import Shares
from tests.fake_chain import five

DAY = 7200
HEAD = 1_000_000
START = 1_790_000_000


def text(words: str) -> bytes:
    return bytes([len(words) << 2]) + words.encode()


SINCE = HEAD - 69 * DAY  # the chain has the split of all rewards only since then


class Node:
    """``subnets``: netuid -> (block of its registration, name, block -> the part that is withheld), and after that, where
    it is not the standard one, block -> the split of all rewards: burned, recycled, owner, validators, miners.
    ``recycling``: what goes to neurons of the owner is recycled there. ``silent``: they pay nothing at all. ``idle``: no
    miner has a part. ``stopped``: nobody may register there, and so they are paid no more, whatever they were paid last.
    """

    recycling = silent = idle = stopped = ()

    def __init__(self, subnets: dict, forgotten: int = 0):
        self.subnets, self.forgotten, self.asked = subnets, forgotten, 0

    def __call__(self, method, params):
        self.asked += 1
        if method == "chain_getFinalizedHead":
            return hex(HEAD)
        if method == "chain_getHeader":
            return {"number": hex(HEAD)}
        if method == "chain_getBlockHash":
            return [hex(one) for one in params[0]]
        keys, at = params
        block = int(at, 16)
        if block < self.forgotten:
            raise ChainError("the node gave no answer that can be read: State already discarded")
        stored = {TIME_KEY: ((START - (HEAD - block) * 12) * 1000).to_bytes(8, "little")}
        for netuid, (born, name, kept, *divided) in self.subnets.items():
            if block >= SINCE:
                parts = divided[0](block) if divided else STANDARD
                stored[storage_key("SubnetEmissionWeights", netuid)] = five(*parts)
            if netuid not in self.silent:
                stored[storage_key("SubnetAlphaOutEmission", netuid)] = (10**9).to_bytes(8, "little")
            stored[storage_key("Incentive", netuid)] = bytes([2 << 2, 0, 0]) + bytes(
                [netuid not in self.idle, 0]
            )
            stored[storage_key("RecycleOrBurn", netuid)] = bytes([netuid in self.recycling])
            stored[storage_key("NetworksAdded", netuid)] = b"\1"
            stored[storage_key("FirstEmissionBlockNumber", netuid)] = (born + 9).to_bytes(8, "little")
            stored[storage_key("SubtokenEnabled", netuid)] = b"\1"
            stored[storage_key("NetworkRegistrationAllowed", netuid)] = bytes([netuid not in self.stopped])
            stored[storage_key("NetworkRegisteredAt", netuid)] = born.to_bytes(8, "little")
            stored[storage_key("SubnetIdentitiesV3", netuid, "blake2")] = (
                text(name) + text("github.com/a/b") + bytes(6)
            )
            if (share := kept(block)) is not None:
                stored[storage_key("MinerBurned", netuid)] = round(share * 2**32).to_bytes(16, "little")
        return [{"changes": [[key, "0x" + stored[key].hex() if key in stored else None] for key in keys]}]


TURN = HEAD - 3 * DAY - 77
FETCHED = "auditor.update.memory._fetched"  # the published copy: no test asks for the real one


class WatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        kept = patch.dict("os.environ", {"XDG_CACHE_HOME": folder.name})
        kept.start()
        self.addCleanup(kept.stop)
        self.place = Path(folder.name, "slra", "held-back.json")
        self.node = Node(
            {
                1: (5, "Even | [a](b)", lambda block: 0.3),
                2: (5, "Less", lambda block: 0.0 if block < TURN else 0.8757),
                3: (5, "Moves daily", lambda block: 0.9 if block // DAY % 2 else 0.1),
                5: (5, "More", lambda block: 1.0 if block < TURN else 0.0),
                300: (HEAD - 5 * DAY, "Young", lambda block: 1.0),
            }
        )

    def test_a_change_that_lasts(self):
        found = watch.read(self.node)
        self.assertEqual([one.netuid for one in found.subnets], [1, 2, 3, 5, 300])
        self.assertEqual(
            [one.turned and one.turned.block for one in found.subnets], [None, TURN, None, TURN, None]
        )
        less = found.subnets[1]
        self.assertEqual((less.now, less.day, less.low, less.high), (0.8757, 0.8757, 0.0, 0.0))
        self.assertEqual((less.turned.before, less.turned.after), (0.0, 0.8757))
        self.assertEqual(less.turned.moment, START - (HEAD - TURN) * 12)
        self.assertEqual((less.name, less.repository), ("Less", "github.com/a/b"))
        self.assertEqual((found.block, found.moment, len(less.shares)), (HEAD, START, 56))
        self.assertEqual(found.moments[-3:], (START - 12 * (2800 + 3600), START - 12 * 2800, START))

    def test_now_is_the_last_block_and_not_the_middle_of_a_day(self):
        """A page that said "nothing held back" of a subnet with 35 % at that block was wrong."""
        self.node.subnets = {
            1: (5, "Again", lambda block: 0.5 if block < TURN else 0.35 if block > HEAD - 400 else 0.0),
        }
        found = watch.read(self.node).subnets[0]
        self.assertEqual((found.now, found.day, found.turned.block), (0.35, 0.0, TURN))
        self.assertEqual((found.turned.before, found.turned.after), (0.5, 0.0))
        text = watch.to_markdown(watch.read(self.node))
        self.assertIn("| 1 | Again | 35 %, most of the last day 0 % | 50 % | block ", text)
        self.assertIn("On 0 of 1 subnets the recorded share held back is 0 %. On 0 the recorded miner share is 0 %.", text)

    def test_a_turn_is_looked_for_where_payouts_are_due(self):
        def turn(block, netuid=9, beat=None, blink=0):
            part = lambda one: 0.7 if one == blink else 0.2 if one < block else 0.9  # noqa: E731
            node = Node({netuid: (5, "A", part)})
            after = HEAD - HEAD % 3600
            found = watch.as_turn(watch._turn(node, netuid, after - 3600, after, 0.2, 0.9, beat))
            self.assertEqual((found.block, found.before, found.after), (block, 0.2, 0.9))
            self.assertEqual(found.moment, START - (HEAD - block) * 12)
            return node.asked

        after = HEAD - HEAD % 3600
        due = next(one for one in range(after - 1500, after) if (one + 9) % 360 == 107)
        self.assertLess(turn(due), 8)
        self.assertLess(turn(due + 5, beat=due + 5 - 720), 8)  # what is known of this subnet goes first
        self.assertLess(turn(due + 5), 18)  # where the rhythm is another one it takes longer, and is as right
        for block in (after, after - 1, after - 3599, after - 3598, due + 1, due - 1):
            turn(block)

    def test_a_number_that_was_given_to_another_subnet(self):
        """What stood there before the registration was somebody else's."""
        young = watch.read(self.node, [300]).subnets[0]
        self.assertEqual((young.low, young.turned), (None, None))
        self.assertEqual([one for one in young.shares if one is not None], [1.0] * 11)
        self.assertEqual(young.shares[0], None)

    def test_the_page(self):
        text = watch.to_markdown(watch.read(self.node))
        self.assertIn(
            "| 2 | Less | 88 % | 0 % | block 978,323, 2026-09-18 13:57 UTC | miners 5 %, validators 41 %, owner 18 %, burned 36 % |",
            text,
        )
        self.assertLess(text.index("## More than before"), text.index("## Less than before"))
        self.assertNotIn("Moves daily", text)
        self.assertIn("On 1 of 5 subnets the recorded share held back is 0 %. On 1 the recorded miner share is 0 %.", text)
        self.assertIn("does not say why", text)

    def test_what_the_owner_burns_before_anybody_gets_a_part(self):
        """The page said "nothing held back" of a subnet that burned 94 % of all, since it read only the chain's note of
        the miners' part."""
        gone = Split(0.9446, 0.0, 0.0, 0.0554, 0.0)
        noted = lambda block: 0.3002 if block < TURN + 399 else 0.0  # noqa: E731 - the payout after it
        self.node.subnets = {
            22: (5, "Burns", noted, lambda block: STANDARD if block < TURN else gone),
            50: (5, "Half", lambda block: 0.0, lambda block: Split(0.0, 0.0, 0.0, 0.5, 0.5)),
            76: (5, "Recycles", lambda block: 0.0, lambda block: Split(0.0, 0.21, 0.33, 0.28, 0.1)),
        }
        found = watch.read(self.node)
        burns, half, recycles = found.subnets
        self.assertEqual((burns.now, burns.day, burns.low, burns.high), (1.0, 1.0, 0.3002, 0.3002))
        self.assertEqual((burns.turned.block, burns.turned.before, burns.turned.after), (TURN, 0.3002, 1.0))
        self.assertEqual(burns.turned.split[1], Shares(0.0, 0.0554, 0.0, 0.9446, 0.0, 0.0))
        self.assertEqual(burns.paid, burns.turned.split[1])
        self.assertEqual((half.now, half.turned, half.paid.miners), (0.0, None, 0.5))
        self.assertEqual((recycles.now, recycles.paid.recycled, recycles.paid.others), (0.6774, 0.21, 0.08))
        text = watch.to_markdown(found)
        self.assertIn("| 22 | Burns | 100 % | 30 % | block 978,323, 2026-09-18 13:57 UTC | miners 0 %, validators 6 %, "
                      "burned 94 % |", text)  # fmt: skip
        self.assertIn("On 1 of 3 subnets the recorded share held back is 0 %. On 1 the recorded miner share is 0 %.", text)
        text = watch.to_markdown(watch.read(self.node, [22]), True)
        self.assertIn(
            "- Subnet 22, Burns: at block 978,323 its owner's split of all rewards changed: miners from 41 % to 0 %",
            text,
        )
        self.assertNotIn("Over the whole week", text)

    def test_burned_or_recycled(self):
        self.node.recycling = (2,)
        found = {one.netuid: one.paid for one in watch.read(self.node).subnets}
        self.assertEqual((found[1].burned, found[1].recycled), (0.123, 0.0))
        self.assertEqual((found[2].burned, found[2].recycled), (0.0, 0.359))

    def test_a_subnet_that_pays_nothing_and_one_where_no_miner_earns(self):
        """The chain notes a zero for both, and that is not "the miners get all"."""
        self.node.subnets = {one: (5, "A", lambda block: 0.0) for one in (1, 2, 3)}
        self.node.silent, self.node.idle = (2,), (3,)
        found = watch.read(self.node)
        self.assertEqual([one.paid and one.paid.miners for one in found.subnets], [0.41, None, 0.0])
        self.assertEqual(found.subnets[2].paid.validators, 0.82)
        text = watch.to_markdown(found)
        self.assertIn(
            "On 1 of 3 subnets the recorded share held back is 0 %. On 1 the recorded miner share is 0 %. 1 pays no rewards now.",
            text,
        )
        self.assertIn("| none are paid now |", watch.to_markdown(watch.read(self.node, [2]), True))
        self.node.silent, self.node.stopped = (), (1,)
        self.assertIsNone(watch.read(self.node, [1]).subnets[0].paid)

    def test_the_owner_takes_from_the_miners_and_burns_nothing(self):
        """Seen on two subnets in December 2026: the miners' part of all was halved, and since nothing of it was held back
        the tool said "no change that lasts"."""
        less, twice, back = Split(0.0, 0.0, 0.3, 0.5, 0.2), HEAD - 2 * DAY - 5, HEAD - 5 * DAY
        burning = Split(0.0, 0.3, 0.18, 0.41, 0.11)
        since = lambda block, *some: next((one for at, one in some if block >= at), STANDARD)  # noqa: E731
        self.node.subnets = {
            31: (5, "Cut", lambda block: 0.0, lambda block: since(block, (TURN, less))),
            50: (5, "Same", lambda block: 0.0),
            111: (5, "Undone", lambda block: 0.0, lambda block: since(block, (TURN, STANDARD), (back, less))),
            118: (
                5,
                "Twice",
                lambda block: 0.0,
                lambda block: since(block, (twice, Split(0.45, 0.0, 0.18, 0.12, 0.25)), (back, burning)),
            ),
        }
        found = watch.read(self.node)
        cut, same, undone, two = found.subnets
        self.assertEqual((cut.turned, watch.change(cut), cut.split.miners), (None, 0, 0.2))
        self.assertEqual((cut.recut.before.miners, cut.recut.after), (0.41, cut.split))
        self.assertLess(cut.recut.earliest, START - (HEAD - TURN) * 12)
        self.assertGreaterEqual(cut.recut.moment, START - (HEAD - TURN) * 12)
        self.assertEqual(cut.recut.moment - cut.recut.earliest, 43200)
        self.assertEqual((same.recut, undone.recut, undone.turned), (None, None, None))
        self.assertEqual((two.recut.before.burned, two.recut.after.burned), (0.0, 0.45))
        text = watch.to_markdown(found)
        said = "in the last week its owner changed the split of all rewards, last between 2026-09-18 "
        self.assertIn(f"- Subnet 31, Cut: {said}", text)
        self.assertIn(
            "UTC: miners from 41 % to 20 %, validators from 41 % to 50 %, owner from 18 % to 30 %.", text
        )
        self.assertNotIn("Undone", text)
        self.assertRegex(text, r"- Subnet 118, Twice: at block \d{3},\d{3} its owner's split of all rewards changed: .* "
                         r"Over the whole week, with the last change between .* UTC: miners from 41 % to 25 %, .*"
                         r"burned from 0 % to 45 %\.")  # fmt: skip
        self.assertEqual(text.count("That is a call on the chain"), 1)
        with (
            patch("auditor.update.watch.node", lambda network: self.node),
            patch(FETCHED, side_effect=OSError),
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(
                [main(["watch", "--netuid", one]) for one in ("31", "50", "111", "118")], [1, 0, 0, 1]
            )
        self.assertIn("Subnet 31, Cut: in the last week its owner changed", out.getvalue())

    def test_what_an_older_version_kept_is_read_again(self):
        """It holds only the note of the miners' part."""
        self.place.parent.mkdir()
        self.place.write_text(
            json.dumps({"schema": "slra-past/1", "blocks": {"0x1": [5, {"1": 0.0}]}, "turns": {}})
        )
        self.assertEqual(Memory(self.place).blocks, {})
        for wrong in (
            [5, {"1": 0.0}],
            [5, {"1": 0.0}, {"1": [0.5, 0.5]}],
            [5, {"1": 0.0}, {"1": [0, 0, 0, 0, 2]}],
            [5, {}, []],
        ):
            kept = json.dumps({"schema": SCHEMA, "blocks": {"0x1": wrong}, "turns": {}})
            self.assertEqual(Memory(text=kept).blocks, {}, wrong)
        for right in ([5, {"1": 0.0}, None], [5, {"1": 0.0}, {"1": [0.5, 0, 0, 0, 0.5]}]):
            kept = json.dumps({"schema": SCHEMA, "blocks": {"0x1": right}, "turns": {}})
            self.assertEqual(Memory(text=kept).blocks, {"0x1": right})

    def test_one_subnet(self):
        with (
            patch("auditor.update.watch.node", lambda network: self.node),
            patch(FETCHED, side_effect=OSError),
            redirect_stderr(io.StringIO()),
        ):
            for asked, code in (("2", 1), ("1", 0), ("300", 0)):
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(["watch", "--netuid", asked]), code)
            self.assertIn("too young", out.getvalue())
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["watch", "--netuid", "1", "--netuid", "3"]), 0)
            self.assertIn(
                "| 1 | Even / (a) (b) | 30 % | 30 % | no change that lasts | miners 29 %, ", out.getvalue()
            )
            self.assertIn("| 3 | Moves daily | 10 % | between 10 % and 90 % |", out.getvalue())
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["watch", "--json"]), 0)
            self.assertEqual(json.loads(out.getvalue())["subnets"][1]["turned"]["block"], TURN)
            with redirect_stderr(io.StringIO()) as said:
                self.assertEqual(main(["watch", "--netuid", "4"]), 3)
            self.assertIn("no subnet 4", said.getvalue())

    def lent(self, change=lambda kept: kept, **more):
        """What another computer read before, as it is published."""
        there = Memory()
        timeline.read(self.node, 2, memory=there)
        watch.read(self.node, memory=there)
        kept = {"schema": SCHEMA, "blocks": there.blocks, "turns": there.turns}
        packed = gzip.compress(json.dumps(change(json.loads(json.dumps(kept)))).encode())
        self.node.asked = 0
        return patch("urllib.request.urlopen", return_value=io.BytesIO(packed), **more)

    def test_the_first_run_borrows_what_is_published(self):
        """The public node answers ninety questions about the past, and then four in a minute."""
        alone, months = watch.read(self.node), timeline.read(self.node, 2)
        for read, own in ((lambda memory: watch.read(self.node, (), memory), alone),
                          (lambda memory: timeline.read(self.node, 2, memory=memory), months)):  # fmt: skip
            with self.lent() as opened:
                memory = usual()
            self.assertEqual(opened.call_args.args[0].full_url, COPY)
            found = read(memory)
            self.assertEqual(replace(found, origin=""), own)
            self.assertLess(self.node.asked, 20)
            self.assertRegex(
                found.origin, r"^\d+ of the readings come from the copy .* \d of them, picked at random"
            )
            kept = json.loads(self.place.read_text("utf-8"))
            self.assertEqual(
                (kept["blocks"], kept["turns"]), ({}, {})
            )  # what is lent does not become one's own
            self.assertEqual(own.origin, "")
        self.assertIn("picked at random", watch.to_markdown(watch.read(self.node, (), memory)))
        self.assertIn("picked at random", timeline.to_markdown(found))

    def test_a_copy_that_says_something_else_than_the_chain(self):
        def blocks(kept):
            for one in kept["blocks"].values():
                one[1]["3"] = 0.123
            return kept

        def turns(kept):
            for one in kept["turns"].values():
                one[0] -= 5
            return kept

        for change in (blocks, turns):
            with self.lent(change):
                memory = usual()
            with self.assertRaisesRegex(ChainError, "does not agree with the chain: use --fresh"):
                watch.read(self.node, (), memory)
            self.assertFalse(self.place.exists())  # and nothing that was worked out from it stays

    def test_a_copy_that_lacks_a_subnet(self):
        def without(kept):
            for one in kept["blocks"].values():
                del one[1]["3"]
            return kept

        with self.lent(without):
            memory = usual()
        self.assertEqual(watch.read(self.node, (), memory).subnets, watch.read(self.node).subnets)
        self.assertEqual(memory.lent[0], set())

    def test_without_a_copy_everything_is_asked_of_the_chain(self):
        for reply in (
            OSError(),
            io.BytesIO(b"<html>"),
            io.BytesIO(b"\x1f\x8bbroken"),
            io.BytesIO(gzip.compress(b"{}")[:10] + b"\xff" * 20),
            io.BytesIO(b"\xff\xfe"),
        ):
            with patch("urllib.request.urlopen", side_effect=[reply]), redirect_stderr(io.StringIO()) as said:
                self.assertIsNone(watch.remembered(False).copy)
            self.assertIn("cannot be had. What was not read before is asked", said.getvalue())
        with patch("urllib.request.urlopen") as opened, redirect_stderr(io.StringIO()) as said:
            self.assertIsNone(watch.remembered(True).copy)
        opened.assert_not_called()
        self.assertTrue(said.getvalue().startswith("What was not read before is asked of the chain."))

    def test_a_node_without_history_is_named(self):
        with self.assertRaisesRegex(ChainError, "history"):
            watch.read(Node(self.node.subnets, forgotten=HEAD - 500))


if __name__ == "__main__":
    unittest.main()
