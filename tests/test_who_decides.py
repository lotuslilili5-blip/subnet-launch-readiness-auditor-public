"""The public page about validators: who decides what the miners are paid, on each subnet and day by day."""

import io
import json
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ElementTree
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))

import validators as page  # noqa: E402

from auditor import scores  # noqa: E402
from auditor.chain import ChainError  # noqa: E402
from tests.fake_votes import HEAD, PAID_AT, Together, Votes, account  # noqa: E402

OWNER, OTHER, THIRD = (scores.address(account(who)) for who in (1, 2, 3))
#           neuron: 0  1  2  3  4
ACCOUNTS = [1, 2, 3, 4, 4]
TODAY = PAID_AT // scores.DAY
ALONE, EVEN = {0: 0.6, 1: 0.3, 2: 0.1}, {0: 0.4, 1: 0.35, 2: 0.25}
SAME = {who: {3: 1} for who in (0, 1, 2)}


def subnet(netuid: int, powers=ALONE, given=SAME, booked=None, strong="Strong <b>", **more) -> Votes:
    return Votes(
        ACCOUNTS,
        powers,
        given,
        {3: 1.0} if booked is None else booked,
        netuid=netuid,
        name=f"N{netuid}",
        names={2: strong, 3: "Third"},
        **more,
    )


def gather(*subnets, only=(), kept=None, left_out=(44,)):
    kept = page.Kept() if kept is None else kept
    with patch.object(page, "LEFT_OUT", left_out):
        return page.gather(Together(*subnets), only, kept)


def days(kept, netuid: int, who: dict[int, object], otherwise=0.0) -> None:
    """``who``: so many days ago -> the address, None if nobody decided alone, "" if no score counted."""
    for ago, one in who.items():
        kept.days.setdefault(TODAY - ago, {})[netuid] = (one, otherwise)


class PageTests(unittest.TestCase):
    def test_each_subnet_stands_with_who_decides(self):
        found = gather(
            subnet(1),
            subnet(2, {0: 0.2, 1: 0.8}, {0: {3: 1}, 1: {4: 1}}, {4: 1.0}),
            subnet(3, EVEN),
            subnet(4, single=True),
            subnet(5, given={}, booked={}),
            subnet(44),
        )
        self.assertEqual((found["schema"], found["block"], found["left_out"]), (page.SCHEMA, HEAD, 1))
        told = {one["netuid"]: one for one in found["subnets"]}
        self.assertEqual(
            {netuid: one["who"] for netuid, one in told.items()},
            {1: "owner", 2: "other", 3: "several", 4: "single", 5: "none"},
        )
        self.assertEqual(
            {netuid: one["short"] for netuid, one in told.items()},
            {
                1: "The owner, 60 %. The others would pay the same.",
                2: "Strong (b), 80 %. The others would send all of the pay elsewhere.",
                3: "It takes 2 accounts together. The strongest has 40 %.",
                4: "The owner chose that only the strongest validator counts: the owner's own.",
                5: "No score counts yet.",
            },
        )
        self.assertEqual(
            [round(one["share"], 2) for one in told[3]["accounts"]], [0.4, 0.35, 0.25]
        )  # the strongest first
        self.assertEqual(told[1]["accounts"][0]["owner"], True)
        self.assertEqual((found["compared"], found["same"]), (4, 4))  # nobody was paid on 5
        json.dumps(found)

    def test_only_these(self):
        found = gather(subnet(1), subnet(2), subnet(3), only=[2, 3])
        self.assertEqual([one["netuid"] for one in found["subnets"]], [2, 3])

    def test_a_reading_of_each_day_is_kept(self):
        kept = page.Kept()
        days(kept, 1, {3: OWNER, 2: OTHER}, 0.25)
        found = gather(subnet(1), kept=kept)
        self.assertEqual(kept.days[TODAY][1], (OWNER, 0.0))
        again = page.Kept(kept.text())
        self.assertEqual(again.days, kept.days)
        self.assertEqual(again.names, {OWNER: "", OTHER: "Strong (b)"})  # of those who decided, not of all
        one = found["subnets"][0]
        self.assertEqual(
            one["spells"],
            [
                {"first": TODAY - 3, "last": TODAY - 3, "who": "The owner", "kind": "now"},
                {"first": TODAY - 2, "last": TODAY - 2, "who": "Strong (b)", "kind": "other"},
                {"first": TODAY, "last": TODAY, "who": "The owner", "kind": "now"},
            ],
        )
        self.assertEqual(one["often"], [2, 3])  # of the last week's readings, those with a difference

    def test_a_day_without_a_refresh_is_read_later(self):
        kept = page.Kept()
        days(kept, 1, dict.fromkeys((9, 8, 6, 4, 3), OTHER))
        chain = Together(subnet(1), subnet(44))
        with patch.object(page, "LEFT_OUT", (44,)):
            page.fill(chain, kept, HEAD // scores.DAY)
        self.assertEqual(sorted(TODAY - day for day in kept.days), [1, 3, 4, 6, 8, 9])  # one at a time
        self.assertEqual(kept.days[TODAY - 1], {1: (OWNER, 0.0)})
        with patch.object(page, "LEFT_OUT", (44,)):
            page.fill(chain, kept, HEAD // scores.DAY)
            page.fill(chain, kept, HEAD // scores.DAY)
            page.fill(chain, kept, HEAD // scores.DAY)
        self.assertEqual(
            sorted(TODAY - day for day in kept.days), [1, 2, 3, 4, 5, 6, 8, 9]
        )  # of the last week
        empty = page.Kept()
        page.fill(chain, empty, HEAD // scores.DAY)
        self.assertEqual(empty.days, {})  # it began just now

    def test_the_reading_of_a_day_is_from_its_last_block(self):
        kept = page.Kept()
        days(kept, 1, {3: OTHER})
        with patch.object(page.scores, "every", return_value=[]) as every:
            page.fill("ask", kept, TODAY)
        every.assert_called_once_with("ask", newest=TODAY * scores.DAY - 1)

    def test_a_missing_day_has_a_run_of_its_own(self):
        """That takes minutes, and may fail: by then the page of today is written."""
        kept = page.Kept()
        days(kept, 1, {3: OTHER})
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(page, "node", return_value=Together(subnet(1))),
            patch.object(page, "brought", return_value=kept),
            redirect_stdout(io.StringIO()),
        ):
            votes = lambda: sorted(page.Kept(Path(tmp, "votes.json").read_text()).days)  # noqa: E731
            with patch.object(page, "fill") as fill:
                self.assertEqual(page.main([tmp]), 0)
            fill.assert_not_called()
            self.assertEqual(votes(), [TODAY - 3, TODAY])
            page_of_today = Path(tmp, "validators.json").read_bytes()
            self.assertEqual(page.main([tmp, "--day-before"]), 0)
            self.assertEqual(votes(), [TODAY - 3, TODAY - 1, TODAY])
            self.assertEqual(Path(tmp, "validators.json").read_bytes(), page_of_today)

    def test_a_node_that_does_not_answer_for_the_past(self):
        kept = page.Kept()
        days(kept, 1, {3: OTHER})
        with redirect_stdout(io.StringIO()) as said:
            page.fill(Together(subnet(1, keeps=300)), kept, HEAD // scores.DAY)
        self.assertEqual(sorted(kept.days), [TODAY - 3])
        self.assertIn("was not read", said.getvalue())

    def test_the_first_reading_of_a_day_stays(self):
        kept = page.Kept()
        days(kept, 1, {0: OTHER})
        gather(subnet(1), kept=kept)
        self.assertEqual(kept.days[TODAY][1], (OTHER, 0.0))

    def test_what_is_older_is_dropped(self):
        kept = page.Kept()
        days(kept, 1, {page.DAYS + 5: OTHER, page.DAYS: OTHER, page.DAYS - 1: OTHER})
        found = gather(subnet(1), kept=kept)
        self.assertEqual(sorted(kept.days), [TODAY - page.DAYS + 1, TODAY])
        self.assertEqual(found["first"], TODAY - page.DAYS + 1)

    def test_days_of_another_subnet_with_the_same_number(self):
        kept = page.Kept()
        days(kept, 1, {9: OTHER, 8: OTHER, 2: OWNER})
        found = gather(subnet(1, born=PAID_AT - 5 * scores.DAY), kept=kept)
        self.assertEqual([one["kind"] for one in found["subnets"][0]["spells"]], ["now", "now"])

    def test_days_in_a_row_with_the_same_answer_are_one_spell(self):
        kept = page.Kept()
        days(kept, 1, dict.fromkeys((9, 8, 7, 5, 4), OTHER) | dict.fromkeys((3, 2, 1), None))
        spells = gather(subnet(1), kept=kept)["subnets"][0]["spells"]
        self.assertEqual(
            [(TODAY - one["first"], TODAY - one["last"], one["kind"]) for one in spells],
            [(9, 7, "other"), (5, 4, "other"), (3, 1, "several"), (0, 0, "now")],
        )

    def test_a_change_is_news_for_a_week(self):
        for ago, news in ((page.WEEK - 1, True), (page.WEEK, False)):
            kept = page.Kept()
            days(kept, 1, dict.fromkeys(range(ago + 1, 30), OTHER) | dict.fromkeys(range(1, ago + 1), OWNER))
            self.assertEqual(bool(gather(subnet(1), kept=kept)["subnets"][0]["changed"]), news, ago)

    def test_a_change_that_lasts(self):
        kept = page.Kept()
        days(kept, 1, dict.fromkeys(range(2, 30), OTHER) | {1: OWNER})
        days(kept, 2, dict.fromkeys(range(1, 30), OTHER))  # only since today: it may not last
        days(kept, 3, dict.fromkeys(range(20, 30), OTHER) | dict.fromkeys(range(1, 20), OWNER))  # long ago
        days(kept, 4, dict.fromkeys(range(2, 30), OTHER) | {5: OWNER, 1: OWNER})  # to and fro
        days(kept, 5, dict.fromkeys(range(2, 30), None) | {1: OWNER})
        days(kept, 6, dict.fromkeys(range(2, 30), "") | {1: OWNER})
        days(kept, 7, dict.fromkeys(range(1, 6), OWNER))  # never otherwise
        found = {
            one["netuid"]: one["changed"] for one in gather(*map(subnet, range(1, 8)), kept=kept)["subnets"]
        }
        self.assertEqual(
            found,
            {
                1: {"day": TODAY - 1, "said": "The owner decides now. In the week before: Strong (b)."},
                2: None,
                3: None,
                4: None,
                5: {"day": TODAY - 1, "said": "The owner decides now. In the week before: nobody alone."},
                6: {"day": TODAY - 1, "said": "The owner decides now. In the week before: no score counted."},
                7: None,
            },
        )

    def test_the_week_before_has_seven_readings(self):
        kept = page.Kept()
        days(kept, 1, dict.fromkeys(range(6, 12), THIRD) | dict.fromkeys(range(2, 6), OTHER) | {1: OWNER})
        found = gather(subnet(1), kept=kept)["subnets"][0]["changed"]
        self.assertEqual(found["said"], "The owner decides now. In the week before: Strong (b).")  # 4 of 7

    def test_what_differed_counts_for_a_week(self):
        kept = page.Kept()
        days(kept, 1, {page.WEEK: OWNER, page.WEEK - 1: OWNER}, 0.5)
        self.assertEqual(gather(subnet(1), kept=kept)["subnets"][0]["often"], [1, 2])

    def test_somebody_who_scores_alone_and_somebody_who_does_not_score(self):
        (one,) = gather(subnet(1, {0: 0.6, 1: 0.4}, {0: {3: 1}}))["subnets"]
        self.assertEqual(one["short"], "The owner, 60 %. Nobody else gives a score.")
        self.assertEqual([some["scores"] for some in one["accounts"]], [True, False])

    def test_nobody_alone_any_more_is_a_change_too(self):
        kept = page.Kept()
        days(kept, 1, dict.fromkeys(range(2, 30), OWNER) | {1: None})
        found = gather(subnet(1, EVEN), kept=kept)["subnets"][0]["changed"]
        self.assertEqual(found["said"], "Nobody decides alone now. In the week before: the owner.")

    def test_a_name_stands_as_its_owner_wrote_it(self):
        kept = page.Kept()
        days(kept, 1, dict.fromkeys(range(2, 30), OWNER) | {1: OTHER})
        (found,) = gather(subnet(1, {0: 0.3, 1: 0.6, 2: 0.1}, strong="tao.bot"), kept=kept)["subnets"]
        self.assertEqual(found["changed"]["said"], "tao.bot decides now. In the week before: the owner.")
        self.assertEqual([some["who"] for some in found["spells"]], ["The owner", "tao.bot"])

    def test_the_feed(self):
        kept = page.Kept()
        days(kept, 2, dict.fromkeys(range(2, 30), OTHER) | {1: OWNER})
        found = gather(subnet(1), subnet(2), kept=kept)
        top = ElementTree.fromstring(page.feed(found))
        name = "{http://www.w3.org/2005/Atom}"
        (entry,) = top.findall(f"{name}entry")
        self.assertEqual(
            entry.find(f"{name}title").text, "Subnet 2, N2: another account decides what the miners are paid"
        )
        self.assertTrue(entry.find(f"{name}id").text.endswith(f"validators.html#subnet-2-day-{TODAY - 1}"))
        self.assertIn("The owner decides now.", entry.find(f"{name}summary").text)
        since = found["moment"] - (HEAD - (TODAY - 1) * scores.DAY) * 12  # the first moment of that day
        self.assertEqual(
            entry.find(f"{name}updated").text, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(since))
        )
        self.assertEqual(
            top.find(f"{name}title").text, "Bittensor subnets: who decides what the miners are paid"
        )
        self.assertIn("does not show why", entry.find(f"{name}summary").text)
        self.assertIn("can stand for many people", entry.find(f"{name}summary").text)
        self.assertEqual(top.find(f"{name}link[@rel='self']").get("href"), f"{page.PAGE}validators.xml")

    def test_one_that_is_about_to_get_another_owner(self):
        kept = page.Kept()
        soon, never = subnet(1, locked={102: 250_000}), subnet(2, locked={102: 170_000})
        late = subnet(3, locked={102: 190_000})  # it takes longer than this page looks ahead
        found = gather(soon, never, late, kept=kept)
        told = {one["netuid"]: one["heir"] for one in found["subnets"]}
        self.assertEqual((told[2], told[3]), (None, None))
        self.assertEqual(told[1]["since"], found["last"])
        self.assertRegex(
            told[1]["said"], r"^Third becomes the owner around \d+ \w+ 2027, if nothing else changes\.$"
        )
        self.assertIn("Third", found["subnets"][0]["told"]["seat"])
        self.assertEqual(kept.heirs, {1: (THIRD, found["last"])})
        self.assertEqual(page.Kept(kept.text()).heirs, kept.heirs)
        # the day on which it was seen first stays, and so does the entry of the feed
        kept.heirs = {1: (THIRD, TODAY - 5), 2: (THIRD, TODAY - 5)}
        again = gather(soon, never, late, kept=kept)
        self.assertEqual(again["subnets"][0]["heir"]["since"], TODAY - 5)
        self.assertEqual(kept.heirs, {1: (THIRD, TODAY - 5)})
        (entry,) = ElementTree.fromstring(page.feed(again)).findall("{http://www.w3.org/2005/Atom}entry")
        said = {one.tag.split("}")[1]: one.text for one in entry}
        self.assertEqual(said["title"], "Subnet 1, N1: it is about to get another owner")
        self.assertTrue(said["id"].endswith(f"#subnet-1-owner-{THIRD}"))
        self.assertIn("becomes the owner around", said["summary"])
        # the first moment of the day on which it was seen first
        since = again["moment"] - (HEAD - (TODAY - 5) * scores.DAY) * 12
        self.assertEqual(said["updated"], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(since)))

    def test_an_owner_who_has_announced_to_move(self):
        kept, day = page.Kept(), scores.DAY
        soon, past, old = (Votes(ACCOUNTS, ALONE, SAME, {3: 1.0}, netuid=one, name="N", moves=HEAD + ago * day)
                           for one, ago in ((1, 3), (2, -35), (3, -91)))  # fmt: skip
        found = {}
        for one in (soon, past, old):  # each by itself: here they would all have the same owner
            found |= {some["netuid"]: some for some in gather(one, kept=kept)["subnets"]}
        self.assertRegex(
            found[1]["heir"]["said"], r"^The owner has announced .* to another one, from \d+ \w+ 20\d\d on\.$"
        )
        self.assertRegex(found[2]["heir"]["said"], r"It can do so since \d+ \w+ 20\d\d\.$")
        self.assertIsNone(found[3]["heir"])  # possible for long and not done: no news
        self.assertIn("The owner has announced", found[3]["told"]["seat"])
        self.assertEqual(kept.heirs[1], (f"move-{HEAD + 3 * day}", HEAD // day))
        entry = ElementTree.fromstring(page.feed(gather(soon, kept=kept))).find(
            "{http://www.w3.org/2005/Atom}entry"
        )
        said = {one.tag.split("}")[1]: one.text for one in entry}
        self.assertEqual(said["title"], "Subnet 1, N: its owner has announced to move to another account")

    def test_only_some_subnets_do_not_forget_the_others(self):
        kept = page.Kept()
        kept.heirs = {9: (THIRD, TODAY - 5)}
        gather(subnet(1), only=[1], kept=kept)
        self.assertEqual(kept.heirs, {9: (THIRD, TODAY - 5)})

    def test_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "votes.json").write_text("{broken", encoding="utf-8")
            brought = page.Kept()
            days(brought, 1, {4: OTHER})
            with (
                patch.object(page, "node", return_value=Together(subnet(1), subnet(2))) as node,
                patch.object(page, "brought", return_value=brought),
                redirect_stdout(io.StringIO()) as said,
            ):
                self.assertEqual(page.main([str(out)]), 0)
            self.assertEqual([one.args for one in node.call_args_list], [(scores.HISTORY,), ("finney",)])
            found = json.loads((out / "validators.json").read_text(encoding="utf-8"))
            self.assertEqual(len(found["subnets"]), 2)
            self.assertEqual(found["subnets"][0]["spells"][0]["kind"], "other")
            self.assertEqual(sorted(page.Kept((out / "votes.json").read_text()).days), [TODAY - 4, TODAY])
            self.assertIn("<feed", (out / "validators.xml").read_text(encoding="utf-8"))
            self.assertIn("2 subnets", said.getvalue())

    def test_a_corrected_past_wins_over_what_the_page_kept(self):
        mine, brought = page.Kept(), page.Kept()
        mine.days = {TODAY - 5: {1: (OTHER, 0.5), 2: (THIRD, None)}, TODAY - 1: {1: (OTHER, 0.1)}}
        mine.names, mine.heirs = {OTHER: "Other", THIRD: "Third"}, {2: (THIRD, TODAY - 5)}
        brought.days, brought.names = {TODAY - 5: {1: (None, None)}}, {THIRD: ""}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "votes.json").write_text(mine.text(), encoding="utf-8")
            with (
                patch.object(page, "node", return_value=Together(subnet(1), subnet(2))),
                patch.object(page, "brought", return_value=brought),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(page.main([str(out), "--only", "1"]), 0)
            kept = page.Kept((out / "votes.json").read_text(encoding="utf-8"))
        self.assertEqual(kept.days[TODAY - 5], {1: (None, None), 2: (THIRD, None)})
        self.assertEqual(kept.days[TODAY - 1], {1: (OTHER, 0.1)})
        self.assertEqual((kept.names[THIRD], kept.heirs), ("Third", {2: (THIRD, TODAY - 5)}))

    def test_what_the_repository_brings_along_can_be_read(self):
        kept = page.brought()
        self.assertGreaterEqual(len(kept.days), 80)
        told = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"{sum(map(len, kept.days.values())):,} readings, one for each subnet and day", told)
        self.assertEqual(
            sorted(kept.days), list(range(min(kept.days), max(kept.days) + 1))
        )  # no day is missing
        self.assertFalse(
            [day for day, some in kept.days.items() if len(some) < 100 or set(page.LEFT_OUT) & set(some)]
        )
        self.assertTrue(
            all(who in kept.names for day in kept.days.values() for who, _ in day.values() if who)
        )


class EveryTests(unittest.TestCase):
    def test_all_at_one_block(self):
        found = scores.every(Together(subnet(1), subnet(3)))
        self.assertEqual([(one.netuid, one.latest) for one in found], [(1, HEAD), (3, HEAD)])

    def test_one_that_is_not_there(self):
        with self.assertRaisesRegex(ChainError, "there is no subnet 2"):
            scores.every(Together(subnet(1)), [1, 2])


if __name__ == "__main__":
    unittest.main()
