"""web/rules.py: the data of the page about the rules of every subnet, and its feed."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from unittest import mock

from tests.fake_chain import five
from tests.test_rulebook import DAY, HEAD, Past, one

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import rules as page  # noqa: E402

ATOM = "{http://www.w3.org/2005/Atom}"
STEPS = (
    (HEAD - 40 * DAY - 5, 7, "Tempo", one(720, 2)),
    (HEAD - 2 * DAY - 300, 7, "MinBurn", one(10**9, 8)),
    (HEAD - 2 * DAY - 300, 7, "ImmunityPeriod", one(7200, 2)),
    (HEAD - 100, 8, "MinBurn", one(2 * 10**9, 8)),
)


def kept(block: int = HEAD - 60 * DAY, *changes) -> str:
    rules = [rule.item for rule in page.RULES]
    return json.dumps(
        {"schema": page.KEPT, "rules": rules, "first": block, "block": block, "changes": list(changes)}
    )


class PageTests(unittest.TestCase):
    def run_it(self, node, before: str = "", brought: str | None = None):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            if before:
                (out / "rules-kept.json").write_text(before, encoding="utf-8")
            with (
                mock.patch.object(page, "node", return_value=node),
                mock.patch.object(page, "brought", return_value=page.Kept(brought or kept())),
                contextlib.redirect_stdout(io.StringIO()) as said,
            ):
                self.assertEqual(page.main([tmp]), 0)
            files = {one.name: one.read_text(encoding="utf-8") for one in out.iterdir()}
        return json.loads(files["rules.json"]), files, said.getvalue()

    def test_the_changes_and_how_every_subnet_stands(self) -> None:
        told, files, said = self.run_it(Past(*STEPS, names={8: "Eight <b>"}))
        names = [rule["item"] for rule in told["rules"]]
        self.assertEqual(
            [
                (some["netuid"], names[some["rule"]], some["block"], some["before"], some["after"])
                for some in told["changes"]
            ],
            [
                (8, "MinBurn", HEAD - 100, "0.0005 TAO", "2 TAO"),
                (7, "MinBurn", HEAD - 2 * DAY - 300, "0.0005 TAO", "1 TAO"),
                (
                    7,
                    "ImmunityPeriod",
                    HEAD - 2 * DAY - 300,
                    "4,096 blocks (14 hours)",
                    "7,200 blocks (24 hours)",
                ),
                (7, "Tempo", HEAD - 40 * DAY - 5, "360 blocks (72 minutes)", "720 blocks (2 hours)"),
            ],
        )
        self.assertEqual(told["changes"][0]["moment"], 1_700_000_000 + (HEAD - 100) * 12)
        self.assertEqual((told["block"], told["first"], told["left_out"]), (HEAD, HEAD - 60 * DAY, 0))
        lowest = told["rules"][names.index("MinBurn")]
        self.assertEqual(
            sorted(map(tuple, lowest["values"])), [("0.0005 TAO", 1), ("1 TAO", 1), ("2 TAO", 1)]
        )
        eight = next(some for some in told["subnets"] if some["netuid"] == 8)
        self.assertEqual(lowest["values"][eight["here"][names.index("MinBurn")]][0], "2 TAO")
        self.assertEqual(
            told["rules"][names.index("Tempo")]["values"],
            [["360 blocks (72 minutes)", 2], ["720 blocks (2 hours)", 1]],
        )
        self.assertIn("4 changes", said)

    def test_of_a_split_the_page_and_the_feed_show_what_moved(self) -> None:
        step = (HEAD - 100, 8, "SubnetEmissionWeights", five(0.41, 0, 0.18, 0.41, 0))
        told, files, _ = self.run_it(Past(*STEPS[:3], step))
        self.assertEqual(told["changes"][0]["moved"], [["burned", "0 %", "41 %"], ["miners", "41 %", "0 %"]])
        self.assertEqual(told["changes"][0]["after"], "burned 41 %, owner 18 %, validators 41 %")
        self.assertNotIn("moved", told["changes"][1])
        self.assertIn("Who gets the new alpha: burned 0 % → 41 %, miners 41 % → 0 %.", files["rules.xml"])

    def test_it_goes_on_from_the_last_time(self) -> None:
        first, files, _ = self.run_it(Past(*STEPS))
        node = Past(*STEPS, (HEAD, 9, "Tempo", one(99, 2)))
        again = json.loads(files["rules-kept.json"])
        again["block"] = HEAD - 50
        second, _, _ = self.run_it(node, json.dumps(again))
        self.assertEqual(len(second["changes"]), 5)
        self.assertEqual(second["changes"][1:], first["changes"])
        self.assertEqual(second["changes"][0]["netuid"], 9)
        self.assertGreaterEqual(min(node.seen), HEAD - 50)  # the past is not read again

    def test_nothing_new_since_the_last_time(self) -> None:
        _, files, _ = self.run_it(Past(*STEPS))
        told, again, _ = self.run_it(Past(*STEPS), files["rules-kept.json"])
        self.assertEqual(len(told["changes"]), 4)
        self.assertEqual(json.loads(again["rules-kept.json"]), json.loads(files["rules-kept.json"]))

    def test_what_the_repository_brings_along_is_newer(self) -> None:
        """A page that was not made for long, and a repository with a longer history: the newer one is taken."""
        node = Past(*STEPS)
        told, _, _ = self.run_it(node, kept(HEAD - 80 * DAY), kept(HEAD - 3 * DAY))
        self.assertEqual(told["first"], HEAD - 3 * DAY)
        self.assertGreaterEqual(min(node.seen), HEAD - 3 * DAY)

    def test_spoiled_words_of_the_last_time_are_not_used(self) -> None:
        other = json.loads(kept(HEAD - DAY))
        fewer = json.dumps(
            other | {"rules": other["rules"][1:]}
        )  # nobody has looked for changes of the first one
        for text in ("<html>not found</html>", "[]", '{"schema": "other"}', kept(HEAD - DAY, [7]), fewer):
            with self.subTest(text[:20]):
                self.assertEqual(self.run_it(Past(*STEPS), text)[0]["first"], HEAD - 60 * DAY)

    def test_what_is_not_shown_is_not_read(self) -> None:
        for before in (kept(HEAD - 200 * DAY), kept(0)):
            node = Past(*STEPS)
            told, _, _ = self.run_it(node, brought=before)
            self.assertEqual((told["first"], len(told["changes"])), (HEAD - 90 * DAY, 4))
            self.assertGreaterEqual(min(node.seen), HEAD - 90 * DAY)

    def test_older_than_90_days_is_forgotten_and_so_is_a_subnet_that_was_there_before(self) -> None:
        old = [7, "Tempo", HEAD - 95 * DAY, 1, None, "0100"]
        other = [9, "Tempo", HEAD - 30 * DAY, 1, None, "0100"]
        gone = [55, "Tempo", HEAD - 30 * DAY, 1, None, "0100"]
        node = Past(born={9: HEAD - 20 * DAY})
        told, files, _ = self.run_it(node, brought=kept(HEAD - DAY, old, other, gone))
        self.assertEqual(told["changes"], [])
        text = json.loads(files["rules-kept.json"])
        self.assertEqual((text["changes"], text["first"]), ([], HEAD - DAY))
        long_ago = json.loads(kept(HEAD - DAY)) | {"first": HEAD - 200 * DAY}
        self.assertEqual(self.run_it(Past(), brought=json.dumps(long_ago))[0]["first"], HEAD - 90 * DAY)

    def test_the_subnets_that_are_left_out(self) -> None:
        with mock.patch.object(page, "LEFT_OUT", (8,)):
            told, files, _ = self.run_it(Past(*STEPS))
        self.assertEqual(told["left_out"], 1)
        self.assertNotIn(
            8, [some["netuid"] for some in told["subnets"]] + [some["netuid"] for some in told["changes"]]
        )
        self.assertEqual(told["rules"][0]["values"][0][1], 2)
        self.assertNotIn("Subnet 8", files["rules.xml"])
        self.assertNotIn(8, [some[0] for some in json.loads(files["rules-kept.json"])["changes"]])

    def test_the_feed_has_one_entry_for_each_subnet_and_block(self) -> None:
        """So an entry that somebody has read never changes: what comes later the same day has an entry of its own."""
        _, files, _ = self.run_it(Past(*STEPS, (HEAD - 90, 8, "Tempo", one(99, 2)), names={7: "Seven"}))
        entries = ElementTree.fromstring(files["rules.xml"]).findall(f"{ATOM}entry")
        self.assertEqual(
            [some.findtext(f"{ATOM}title") for some in entries],
            [
                "Subnet 8, Subnet 8: 1 rule changed",
                "Subnet 8, Subnet 8: 1 rule changed",
                "Subnet 7, Seven: 2 rules changed",
            ],
        )
        self.assertEqual(
            entries[2].findtext(f"{ATOM}id"),
            f"{page.PAGE}rules.html#subnet-7-block-{HEAD - 2 * DAY - 300}",
        )
        self.assertIn("Lowest price of a place: 0.0005 TAO → 1 TAO.", entries[2].findtext(f"{ATOM}summary"))

    def test_the_feed_says_what_no_owner_can_set(self) -> None:
        _, files, _ = self.run_it(Past((HEAD - 90, 7, "MaxAllowedValidators", one(1, 2))))
        (entry,) = ElementTree.fromstring(files["rules.xml"]).findall(f"{ATOM}entry")
        self.assertIn(
            "Validators, at most: 128 → 1 (not an owner's setting).", entry.findtext(f"{ATOM}summary")
        )
        switch = (
            (HEAD - 90, 7, "MaxAllowedValidators", one(1, 2)),
            (HEAD - 90, 7, "SubnetEpochConsensus", b"\1"),
        )
        told, files, _ = self.run_it(Past(*switch))
        (entry,) = ElementTree.fromstring(files["rules.xml"]).findall(f"{ATOM}entry")
        said = 'which the chain did with the owner\'s change of "Whose scores decide the pay"'
        self.assertIn(f"Validators, at most: 128 → 1 ({said}).", entry.findtext(f"{ATOM}summary"))
        self.assertEqual([some.get("note") for some in told["changes"] if "note" in some], [said])

    def test_a_change_from_before_the_chain_stored_it_in_another_way(self) -> None:
        told = json.loads(self.run_it(Past(*STEPS))[1]["rules-kept.json"])
        changes = len(told["changes"])
        netuid, _, block, moment, _, after = told["changes"][0]
        told["changes"].append([netuid, "Tempo", block, moment, "01", "02"])
        again = self.run_it(Past(*STEPS), json.dumps(told))[0]
        self.assertEqual(len(again["changes"]), changes)

    def test_what_the_repository_brings_along_can_be_read(self) -> None:
        kept = page.brought()
        self.assertGreater(kept.block - kept.first, 60 * DAY)
        self.assertGreater(len(kept.changes), 100)
        self.assertTrue(all(some.said[0] != some.said[1] for some in kept.changes))
        self.assertFalse({some.netuid for some in kept.changes} & set(page.LEFT_OUT))


if __name__ == "__main__":
    unittest.main()
