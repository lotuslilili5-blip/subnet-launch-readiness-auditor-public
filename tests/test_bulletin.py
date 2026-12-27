"""The public bulletin: what the chain withholds, beside what the public code of a subnet says."""

import io
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))

import bulletin  # noqa: E402

from auditor.chain import ChainError  # noqa: E402
from auditor.model import AuditError  # noqa: E402
from auditor.update import watch  # noqa: E402
from auditor.update.memory import Memory  # noqa: E402
from tests.test_update import Versions  # noqa: E402
from tests.test_watch import DAY, HEAD, Node  # noqa: E402


def subnet(netuid: int, now: float, name: str = "A", repository: str = "https://github.com/a/b", turned=None):
    before = turned.before if turned else now
    return watch.Subnet(netuid, name, repository, now, now, before, before, turned, (None, before, now))


class BulletinTests(Versions):
    def setUp(self):
        super().setUp()
        self.old = self.say("start", {"pay.py": "SHARE = 0.4\n", "a.py": "def load():\n    return 1\n"})
        self.new = self.say(
            "Faster <b>start</b>", {"pay.py": "SHARE = 0.2\n", "a.py": "def load():\n    return 2\n"}
        )

    @contextmanager
    def fetched(self, url, old, new, days):
        self.asked = (url, old, new, days)
        if "missing" in url:
            raise AuditError("git could not fetch these versions")
        yield self.root, self.old if "still" not in url else self.new, self.new, self.root

    def code(self, url: str) -> dict:
        with patch("bulletin.versions.fetched", self.fetched):
            return bulletin.code(url)

    def test_what_the_code_says(self):
        found = self.code("https://github.com/a/b")
        self.assertEqual(self.asked, ("https://github.com/a/b", "", "HEAD", bulletin.DAYS))
        self.assertEqual((found["commits"], found["files"], found["weighty"]), (1, 2, 1))
        self.assertEqual(found["compare"], f"https://github.com/a/b/compare/{self.old}...{self.new}")
        self.assertEqual(found["said"], ["Faster (b)start(/b)"])
        first = found["sections"][0]
        self.assertEqual(first["lines"], [{"text": "`SHARE`: `0.4` -> `0.2` (`pay.py:1`)", "told": False}])
        self.assertEqual(self.code("https://github.com/a/still"), {"commits": 0})
        self.assertEqual(self.code("https://github.com/a/missing"), {"unread": True})

    def test_the_timelines(self):
        chain = Node(
            {
                1: (5, "One", lambda block: 1.0 if block >= HEAD - 30 * DAY else 0.0),
                2: (5, "Two <b>", lambda block: 0.0 if block >= HEAD - 9 * DAY else 0.7004),
                3: (5, "Three", lambda block: 0.5),
                44: (5, "Left out", lambda block: 1.0),
            }
        )

        @contextmanager
        def history(url):
            if history.gone:
                raise AuditError("not there")
            yield self.root

        history.gone = False
        memory = Memory()
        with patch("bulletin.timeline.history", history):
            found = bulletin.timelines(chain, [1, 2, 3], memory, most=1, workers=1)
            history.gone = True
            later = bulletin.timelines(chain, [1, 2, 3], memory, most=1, workers=1)
        self.assertEqual(list(found), [1, 2, 3])
        # that file is what others start from, for any subnet
        self.assertIn("44", next(iter(memory.blocks.values()))[1])
        one, two = found[1], found[2]
        self.assertEqual((one["schema"], one["netuid"], one["code"]), ("slra-timeline/1", 1, "read"))
        self.assertEqual((one["steps"][0]["block"], two["steps"][0]["block"]), (None, HEAD - 9 * DAY))
        self.assertEqual((later[1]["steps"][0]["block"], later[1]["code"]), (HEAD - 30 * DAY, "unread"))
        self.assertEqual((two["name"], two["shares"][0], len(two["moments"])), ("Two (b)", 0.7, 180))
        self.assertEqual(set(two), {"schema", "netuid", "name", "repository", "block", "moments", "shares", "steps",
                                    "code", "commits", "short", "now", "since", "about"})  # fmt: skip
        self.assertEqual(two["now"], "Now nothing is held back (burned)")
        self.assertRegex(
            two["since"], r"^So it is since 2026-09-12, step 1\. In 90 days there was one step of "
        )
        self.assertIn("could not be read", later[1]["about"])
        self.assertEqual(one["steps"][0]["around"], [])
        self.assertEqual((two["steps"][0]["from"], two["steps"][0]["to"]), (0.7004, 0.0))
        self.assertIn("does not reach back", two["steps"][0]["listed"])
        self.assertEqual(two["commits"], [])  # those of today are younger than this chain
        self.assertLess(len(json.dumps(found)), 12_000)

    def test_the_whole_bulletin(self):
        turn = watch.Turn(100, 1_790_000_000, 0.0, 1.0)
        seen = watch.Watch(200, 1_790_100_000, 1800, (
            subnet(1, 1.0, "One & <two>", turned=turn),
            subnet(2, 0.5, repository="github.com/A/B"),
            subnet(3, 0.0, repository="https://github.com/orgs/x/repositories"),
            subnet(44, 1.0, turned=turn),
        ))  # fmt: skip
        with (
            patch("bulletin.watch.read", lambda *_: seen),
            patch("bulletin.code", lambda url: {"commits": 0}),
        ):
            found = bulletin.gather(None, [], workers=0)
        self.assertEqual([one["netuid"] for one in found["subnets"]], [1, 2, 3])
        self.assertEqual(found["left_out"], 1)
        self.assertEqual([one["code"] for one in found["subnets"]], [{"commits": 0}, {"commits": 0}, None])
        self.assertEqual([one["change"] for one in found["subnets"]], [1, 0, 0])
        with tempfile.TemporaryDirectory() as folder:
            bulletin.write(found, Path(folder), {7: {"netuid": 7}})
            self.assertEqual(Path(folder, "timeline", "7.json").read_text("utf-8"), '{"netuid":7}')
            self.assertEqual(json.loads(Path(folder, "bulletin.json").read_text("utf-8")), found)
            feed = ElementTree.fromstring(Path(folder, "bulletin.xml").read_text("utf-8"))
        atom = "{http://www.w3.org/2005/Atom}"
        entries = feed.findall(f"{atom}entry")
        self.assertEqual(len(entries), 1)
        self.assertEqual(
            entries[0].find(f"{atom}title").text,
            "Subnet 1, One & (two): 100 % of the miners' rewards held back, before 0 %",
        )
        self.assertIn("subnet-1-block-100", entries[0].find(f"{atom}id").text)

    def test_it_goes_on_from_what_was_read_before(self):
        """A page of one's own, or one whose data is lost, would never be ready: the node does not answer that much."""
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder, "past.json")
            brought = bulletin.remembered(place)
            self.assertGreater(len(brought.blocks), 360)
            self.assertGreater(len(brought.turns), 370)
            at, of = next(iter(brought.blocks)), next(iter(brought.turns))
            brought.blocks = {"0x1": [5, {"1": 0.5}], at: [6, {"1": 0.25}]}
            brought.turns = {of: [7, 8, 0.0, 1.0]}
            brought.keep()
            again = bulletin.remembered(place)
        self.assertEqual((again.blocks["0x1"], again.blocks[at]), ([5, {"1": 0.5}], [6, {"1": 0.25}]))
        self.assertEqual(again.turns[of], [7, 8, 0.0, 1.0])  # what the page read itself is newer
        self.assertGreater(len(again.turns), 370)

    def test_a_node_that_gives_out_no_more_does_not_cost_the_bulletin(self):
        seen = watch.Watch(200, 1_790_100_000, 1800, (subnet(1, 1.0, "One"),))

        def half(ask, past, memory, *_):
            memory.turns["1 0x1 0x2"] = [5, 6, 0.0, 1.0]
            raise ChainError("the node gave no answer that can be read: rate limit exceeded")

        with (
            tempfile.TemporaryDirectory() as folder,
            patch("bulletin.watch.read", lambda *_: seen),
            patch("bulletin.node", lambda network: Node({1: (5, "One", lambda block: 1.0)})),
            patch("bulletin.timeline.look_up", half),
            redirect_stdout(io.StringIO()) as said,
        ):
            self.assertEqual(bulletin.main([folder]), 0)
            self.assertTrue(Path(folder, "bulletin.json").exists())
            self.assertEqual(list(Path(folder, "timeline").iterdir()), [])
            self.assertEqual(Memory(Path(folder, "past.json")).turns["1 0x1 0x2"], [5, 6, 0.0, 1.0])
        self.assertIn("no timelines this time: the node gave no answer", said.getvalue())


if __name__ == "__main__":
    unittest.main()
