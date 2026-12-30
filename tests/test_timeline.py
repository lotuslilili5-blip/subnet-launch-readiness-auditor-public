"""One subnet over months: what it held back of the miners' rewards, and what its main branch did."""

import io
import json
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from auditor.__main__ import main
from auditor.chain import STANDARD, Split
from auditor.invocation import quoted
from auditor.model import AuditError
from auditor.update import timeline
from auditor.update.memory import Memory, usual_place
from auditor.update.rewards import Shares
from tests.test_update import Versions, git
from tests.test_watch import FETCHED, DAY, HEAD, START, Node

HOUR = 3600
URL = "https://github.com/a/b"


def second(block: int) -> int:
    return START - (HEAD - block) * 12


def steps(shares, least=timeline.WIDTH):
    return timeline.steps(shares, 4, least)


class StepTests(unittest.TestCase):
    def test_a_step_counts_when_it_lasts(self):
        self.assertEqual(steps([0.0] * 40 + [0.8] * 40), [(40, 0.8)])
        self.assertEqual(steps([0.8] * 40 + [0.0] * 40), [(40, -0.8)])
        self.assertEqual(steps([0.0] * 40 + [1.0] * 5 + [0.0] * 40), [])  # gone after a day
        self.assertEqual(steps([0.5] * 40 + [0.65] * 40), [])  # small
        self.assertEqual(steps([None] * 40 + [1.0] * 40), [])  # the subnet begins like that

    def test_two_steps_of_one_subnet(self):
        found = steps([0.0] * 60 + [0.4] * 60 + [1.0] * 60)
        self.assertEqual([at for at, _ in found], [60, 120])

    def test_the_place_is_the_largest_jump_near_it(self):
        self.assertEqual(steps([0.0] * 40 + [0.1, 0.1, 0.1, 0.9] + [1.0] * 40)[0][0], 43)

    def test_a_short_stay_has_two_ends(self):
        self.assertEqual(steps([0.0] * 40 + [0.9] * 10 + [0.0] * 40), [(40, 0.9), (50, -0.9)])
        self.assertEqual(steps([0.9] * 40 + [0.0] * 10 + [0.5] * 40), [(40, -0.9), (50, 0.5)])

    def test_what_goes_to_and_fro_is_not_counted_at_each_turn(self):
        self.assertLessEqual(len(steps(([0.0] * 7 + [1.0] * 7) * 12)), 21)  # 23 turns in 42 days
        self.assertEqual(steps(([0.0] * 2 + [1.0] * 2) * 40), [])

    def test_a_blink_before_the_step_is_not_the_step(self):
        shares = [0.6] * 3 + [1.0] + [0.6] * 4 + [1.0] * 20
        self.assertEqual(timeline.steps(shares), [(8, 0.4)])
        for shares in (shares, [0.6] * 20 + [1.0] * 5 + [0.6] * 2 + [1.0] * 4 + [0.6] * 9):
            for at, size in timeline.steps(shares):
                before, after = timeline.levels(shares, at)
                self.assertAlmostEqual(after - before, size)

    def test_a_level_is_one_that_was_read(self):
        """Three readings of six are not a level, and half of two levels is none."""
        self.assertEqual(timeline.steps([0.0] * 8 + [1.0] * 3 + [0.0] * 8), [])
        shares = [1.0] * 9 + [0.0] * 3 + [0.9] * 3 + [0.0] * 9
        for at, _ in timeline.steps(shares):
            self.assertLessEqual({round(one, 2) for one in timeline.levels(shares, at)}, {0.0, 0.9, 1.0})
        self.assertEqual(len(set(timeline.levels([0.0, 1.0] * 6, 6))), 1)  # neither up nor down

    def test_a_step_in_the_first_days_stands_where_it_was(self):
        """It was put at the first place that could be named, and that was a day too late."""
        self.assertEqual(timeline.steps([1.0, 1.0, 0.74] + [0.69] * 20), [(2, -0.31)])
        self.assertEqual(timeline.steps([1.0] + [0.6] * 20), [])  # one reading before it is too little
        for unknown in (0, 1, 7):  # and a subnet that was registered in this time has its first days too
            begins = [None] * unknown + [0.0, 0.0, 1.0, 0.0] + [1.0] * 20
            self.assertEqual(timeline.steps(begins), [(unknown + 2, 1.0)])

    def test_a_ramp_is_one_step(self):
        self.assertEqual(len(steps([0.0] * 40 + [0.05 * one for one in range(12)] + [0.6] * 40)), 1)

    def test_the_last_days_count_only_where_that_is_asked_for(self):
        fresh = [0.0] * 40 + [1.0] * 5
        self.assertEqual(steps(fresh), [])
        self.assertEqual(steps(fresh, 1), [(40, 1.0)])
        self.assertEqual(steps([0.0] * 40 + [1.0] * 3, 1), [])


UP, DOWN = HEAD - 60 * DAY - 77, HEAD - 30 * DAY - 5


class TimelineTests(Versions):
    def setUp(self):
        super().setUp()
        self.node = Node(
            {
                7: (5, "Seven | <b>", lambda block: 0.9 if UP <= block < DOWN else 0.0),
                8: (HEAD - 40 * DAY, "Fresh", lambda block: 1.0 if block >= HEAD - 2 * DAY else 0.0),
                9: (5, "Even", lambda block: 0.5),
            }
        )
        self.asked = []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        kept = patch.dict("os.environ", {"XDG_CACHE_HOME": folder.name})
        kept.start()
        self.addCleanup(kept.stop)
        self.kept = Path(folder.name, "slra", "held-back.json")

    def at(self, moment: int, message: str, files: dict) -> str:
        with patch.dict("os.environ", {"GIT_COMMITTER_DATE": f"@{moment} +0000"}):
            return self.say(message, files)

    def grown(self):
        self.first = self.at(second(HEAD - 80 * DAY), "Begin", {"a.py": "1", "sub/reward.py": "1"})
        self.burn = self.at(second(UP) - 2 * HOUR, "Burn <all>", {"sub/reward.py": "2", "a.py": "2"})
        self.docs = self.at(second(UP) + 5 * HOUR, "Tell why", {"a.md": "1"})
        git(self.root, "checkout", "-q", "-b", "side")
        self.at(second(DOWN) - 3 * HOUR, "Not on the main branch", {"b.py": "1"})
        git(self.root, "checkout", "-q", "-")

    @contextmanager
    def history(self, url):
        self.asked.append(url)
        yield self.root

    def read(self, netuid=7, days=90, repository=None):
        with patch("auditor.update.timeline.history", self.history):
            return timeline.read(self.node, netuid, days, repository)

    def test_the_steps_and_what_the_code_did_before_them(self):
        self.grown()
        found = self.read()
        self.assertEqual((found.netuid, found.name, found.repository), (7, "Seven / (b)", URL))
        self.assertEqual((found.block, found.moment, len(found.shares)), (HEAD, START, 180))
        self.assertEqual((found.code, self.asked), ("read", [URL]))
        up, down = found.steps
        self.assertEqual((up.block, up.moment), (UP, second(UP)))
        self.assertEqual((up.before, up.after, up.lasts), (0.0, 0.9, True))
        self.assertEqual([(one.id, one.said) for one in up.week], [(self.burn, "Burn <all>")])
        self.assertEqual((up.commits, up.week[0].pay, up.next.id), (1, ("sub/reward.py",), self.docs))
        self.assertEqual((up.old, up.new), (self.first, self.burn))
        self.assertEqual((down.block, down.before, down.after), (DOWN, 0.9, 0.0))
        self.assertEqual((down.commits, down.week, down.next), (0, (), None))
        self.assertEqual([one.said for one in found.commits], ["Begin", "Burn <all>", "Tell why"])
        self.assertEqual((down.aside, up.aside), (0, 0))  # of a branch that was never merged nobody is told

    def test_a_branch_that_was_merged_after_the_step(self):
        self.grown()
        git(self.root, "checkout", "-q", "side")
        self.at(second(DOWN) - 2 * HOUR, "one more", {"b.py": "2"})
        git(self.root, "checkout", "-q", "-")
        with patch.dict("os.environ", {"GIT_COMMITTER_DATE": f"@{second(DOWN) + 5 * HOUR} +0000"}):
            git(
                self.root,
                "merge",
                "-q",
                "--no-ff",
                "-m",
                "Merge branch 'side'\n\n# Conflicts:\n#\ta.py",
                "side",
            )
        found = self.read()
        down = found.steps[1]
        self.assertEqual((down.commits, down.aside), (0, 2))
        self.assertEqual(down.next.said, "Merge branch 'side'")
        text = timeline.to_markdown(found)
        self.assertNotIn("**No commit", text)
        self.assertIn("No commit on the main branch in the week before. 2 commits that carry a date of that week came in "
                      "with a merge later.", text)  # fmt: skip

    def test_a_clock_that_was_wrong(self):
        """The two versions of the command are an older and a newer one, whatever times they carry."""
        self.grown()
        self.at(second(UP) - 20 * DAY * 12, "Late, with an old date", {"a.py": "9"})
        order = git(self.root, "rev-list", "--first-parent", "HEAD").split()
        for one in self.read().steps:
            self.assertLessEqual(order.index(one.new), order.index(one.old), one)

    def test_a_merge_speaks_with_the_title_of_what_it_brought(self):
        self.grown()
        git(self.root, "checkout", "-q", "side")
        self.at(second(DOWN) - 2 * HOUR, "one", {"scoring/x.py": "1"})
        git(self.root, "checkout", "-q", "-")
        with patch.dict("os.environ", {"GIT_COMMITTER_DATE": f"@{second(DOWN) - HOUR} +0000"}):
            message = "Merge pull request #3 from a/side\n\nPay everybody again"
            git(self.root, "merge", "-q", "--no-ff", "-m", message, "side")
        down = self.read().steps[1]
        self.assertEqual((down.commits, down.week[0].said), (1, "Pay everybody again"))
        self.assertEqual(down.week[0].pay, ("scoring/x.py",))

    def test_a_message_can_speak_of_pay_where_no_file_does(self):
        self.at(second(UP) - HOUR, "burn 22% of miner emission (#341)", {"validator/forward.py": "1"})
        self.at(second(UP) + 48 * HOUR, "Bump pyasn1", {"uv.lock": "1"})
        found = self.read()
        self.assertEqual([one.speaks for one in found.commits], [True, False])
        self.assertEqual(found.commits[0].pay, ())

    def test_of_a_busy_week_the_last_one_is_shown_and_those_that_speak_of_pay(self):
        for hours in range(60, 0, -5):
            said = f"burn {hours}" if hours in (55, 35, 20) else f"Tidy {hours}"
            self.at(second(UP) - hours * HOUR, said, {"a.py": str(hours)})
        step = self.read().steps[0]
        self.assertEqual(step.commits, 12)
        self.assertEqual([one.said for one in step.week], ["Tidy 5", "burn 20", "burn 35", "burn 55"])
        text = timeline.to_markdown(self.read())
        self.assertIn(
            "12 commits on the main branch in the week before; the newest, and 3 picked by their words:", text
        )
        self.assertIn("- 5 hours before", text)
        self.assertIn("- and 8 more, not listed", text)
        self.assertNotIn("The public history begins there", text.split("## 2")[1])

    def test_a_message_with_control_characters_stays_one_message(self):
        self.at(second(UP) - 9 * HOUR, "Tidy", {"a.py": "2"})
        self.at(second(UP) - 5 * HOUR, "Burn \x1e\x1f all \x1e", {"reward.py": "3"})
        week = self.read().steps[0].week
        self.assertEqual([one.pay for one in week], [("reward.py",), ()])
        self.assertRegex(week[0].said, r"^Burn .*all")
        self.assertTrue(week[0].said.isprintable(), week[0].said)

    def test_a_message_that_holds_a_key_is_not_repeated(self):
        self.at(second(HEAD - 5 * DAY), "key 0x" + "ab" * 32, {"a.py": "1"})
        self.assertNotIn("abab", repr(self.read()))

    def test_a_step_of_yesterday_may_not_last(self):
        found = self.read(8)
        self.assertEqual([(one.after, one.lasts) for one in found.steps], [(1.0, False)])
        self.assertEqual(found.shares[0], None)
        self.assertIn("It is less than three days old", timeline.to_markdown(found))

    def test_what_is_not_known_about_the_code(self):
        self.at(second(HEAD - 3 * DAY), "Begin", {"a.py": "1"})  # after both steps
        found = self.read()
        self.assertEqual([one.commits for one in found.steps], [None, None])
        text = timeline.to_markdown(found)
        self.assertRegex(
            text, r"The public history begins 57 days after it\.\n\nIts first commit: `Begin` \(`"
        )
        self.assertNotIn("next one", text)
        with patch("auditor.update.timeline.history", side_effect=AuditError("no")):
            found = timeline.read(self.node, 7)
        self.assertEqual((found.code, found.steps[0].commits), ("unread", None))
        self.assertIn("could not be read", timeline.to_markdown(found))
        with patch("auditor.update.watch._identity", lambda value: ("A", "ask us")):
            found = self.read()
        self.assertEqual((found.code, found.repository), ("none", None))
        self.assertIn("names no repository on GitHub", timeline.to_markdown(found))

    def test_another_repository_or_a_folder(self):
        self.grown()
        self.assertEqual(self.read(repository="https://github.com/c/d").code, "read")
        self.assertEqual(self.asked, ["https://github.com/c/d"])
        self.assertIn(
            "update https://github.com/c/d --from ",
            timeline.to_markdown(self.read(repository="https://github.com/c/d")),
        )
        found = self.read(repository=str(self.root))
        branch = git(self.root, "branch", "--show-current")
        self.assertEqual((len(self.asked), found.steps[0].commits, found.branch), (2, 1, branch))
        text = timeline.to_markdown(found)
        self.assertIn(f"update {quoted(str(self.root))} --from ", text)
        self.assertNotIn(URL, text)

    def test_a_folder_says_which_branch_is_read(self):
        self.grown()
        git(self.root, "checkout", "-q", "-b", "try/this")
        text = timeline.to_markdown(self.read(repository=str(self.root)))
        self.assertIn("One commit on the branch `try/this` in the week before", text)
        self.assertIn("The branch `try/this` had commits on", text)
        self.assertNotIn("the main branch", text)
        git(self.root, "checkout", "-q", "--detach")
        self.assertIn(
            "One commit on the version that is checked out",
            timeline.to_markdown(self.read(repository=str(self.root))),
        )

    def test_a_folder_that_cannot_tell_is_refused_before_the_chain_is_asked(self):
        self.grown()
        with tempfile.TemporaryDirectory() as folder:
            git(self.root, "clone", "-q", "--depth", "1", f"file://{self.root}", f"{folder}/shallow")
            for wrong, why in (
                (f"{folder}/shallow", "git fetch --unshallow"),
                (folder, "could not read"),
                (f"{folder}/none", ""),
            ):
                before = self.node.asked
                with self.assertRaisesRegex(AuditError, why):
                    self.read(repository=wrong)
                self.assertEqual(self.node.asked, before)

    def test_a_message_cannot_leave_its_place_on_the_page(self):
        hostile = (
            '[Fine](https://evil.example/x) ![p](https://evil.example/t.png)" (abc). **No commit** `x` "'
        )
        self.at(second(UP) - HOUR, hostile, {"a.py": "1"})
        text = timeline.to_markdown(self.read())
        line = next(one for one in text.splitlines() if "evil" in one)
        self.assertRegex(line, r"^- 60 minutes before: `[^`]*evil[^`]*` \(`[0-9a-f]{12}`\)\.$")

    def test_the_time_before_the_chain_kept_this_note(self):
        """MinerBurned is younger than some subnets."""
        self.grown()
        self.node.subnets = {7: (5, "Seven", lambda block: None if block < HEAD - 40 * DAY else 0.5)}
        before = self.node.asked
        found = self.read(days=130)
        self.assertLess(self.node.asked - before, 130)  # and not one question for each half day
        self.assertNotIn(None, found.shares)
        self.assertEqual((len(found.shares) // 2, found.short), (40, True))
        text = timeline.to_markdown(found)
        self.assertIn(": 40 days\n", text)
        self.assertIn("So it was in all 40 days.", text)
        self.assertIn("The chain keeps this note only since ", text)
        self.assertNotIn("registered", text)

    def test_a_step_that_the_owner_made_with_a_call_on_the_chain(self):
        """The split of all rewards changes at any block, and no commit has to do with it."""
        burning, less = Split(0.9446, 0.0, 0.0, 0.0554, 0.0), Split(0.0, 0.0, 0.2, 0.6, 0.2)
        self.node.subnets[7] = (5, "Seven", lambda block: 0.3 if block < UP + 300 else 0.0,
                                lambda block: burning if UP <= block < DOWN else STANDARD if block < UP else less)  # fmt: skip
        self.grown()
        found = self.read()
        up, down = found.steps
        self.assertEqual((up.block, up.before, up.after), (UP, 0.3, 1.0))
        self.assertEqual(
            up.split, (Shares(0.41, 0.41, 0.18, 0.0, 0.0, 0.0), Shares(0.0, 0.0554, 0.0, 0.9446, 0.0, 0.0))
        )
        self.assertEqual((up.miners, down.miners), ((0.287, 0.0), (0.0, 0.2)))  # of all rewards
        self.assertEqual(found.paid, Shares(0.2, 0.6, 0.2, 0.0, 0.0, 0.0))
        self.assertEqual([one.after.miners for one in found.splits], [0.0, 0.2])
        text = timeline.to_markdown(found)
        self.assertIn("## 1. From 30 % to 100 %: the miners get less", text)
        self.assertIn("At this block its owner's split of all rewards changed: miners from 41 % to 0 %, validators from 41 % "
                      "to 6 %, owner from 18 % to 0 %, burned from 0 % to 94 %. That is a call on the chain, and not a "
                      "change of the code.", text)  # fmt: skip
        self.assertIn("Of all its rewards now: miners 20 %, validators 60 %, owner 20 %.", text)
        self.assertIn("## The owner's split of all rewards", text)
        self.assertRegex(
            text,
            r"\n\| \d{4}-\d\d-\d\d \d\d:\d\d UTC \| \d{4}-\d\d-\d\d \d\d:\d\d UTC \| 41 % → 0 % \| 41 % → 6 % \|",
        )
        self.assertRegex(text, "The chain has such a split only since 20..-..-..")

    def test_more_is_held_back_and_the_miners_get_no_less(self):
        """The owner burns his own part: that is not "the miners get less"."""
        self.node.subnets[7] = (5, "Seven", lambda block: 0.0,
                                lambda block: Split(0.18, 0.0, 0.0, 0.41, 0.41) if block >= UP else STANDARD)  # fmt: skip
        found = self.read()
        self.assertEqual(
            [(one.before, one.after, one.miners) for one in found.steps], [(0.0, 0.3051, (0.41, 0.41))]
        )
        self.assertIn(
            "## 1. From 0 % to 31 %: the miners get as much of all as before", timeline.to_markdown(found)
        )

    def test_the_drawing_is_not_of_the_miners_part_alone(self):
        text = timeline.to_markdown(self.read())
        self.assertIn(
            "Held back: up to █ where no miner gets any of what neither validators nor owner get", text
        )

    def test_what_is_said_of_now(self):
        def now(noted, divided=STANDARD, **more):
            self.node.subnets[7] = (5, "Seven", lambda block: noted, lambda block: divided)
            self.node.recycling, self.node.idle, self.node.silent = (
                more.get(one, ()) for one in ("recycling", "idle", "silent")
            )
            return timeline.state(self.read())[0]

        self.assertEqual(now(0.5), "Now 50 % of the miners' rewards are held back (burned)")
        self.assertEqual(now(0.5, recycling=(7,)), "Now 50 % of the miners' rewards are held back (recycled)")
        self.assertEqual(now(0.5, Split(0.0, 0.3, 0.0, 0.4, 0.3)), "Now 75 % of the rewards that neither validators nor "
                         "owner get are held back (burned and recycled)")  # fmt: skip
        self.assertIn("Now 0.1 %", now(0.001))
        self.assertIn("Now 99.98 %", now(0.9998))
        self.assertEqual(now(0.0), "Now the recorded share held back is 0 %")
        self.assertEqual(
            now(0.0, Split(0.0, 0.0, 0.5, 0.5, 0.0)), "The recorded miner share of all rewards is now 0 %"
        )
        self.assertEqual(
            now(0.0, idle=(7,)),
            "The recorded miner share is 0 %. Validators receive that allocation",
        )
        self.assertEqual(
            now(0.0, Split(0.45, 0.0, 0.0, 0.12, 0.43), idle=(7,)),
            "The recorded miner share is 0 %. Validators receive that allocation",
        )
        self.assertEqual(now(0.0, silent=(7,)), "The subnet pays no rewards now")

    def test_the_page(self):
        self.grown()
        text = timeline.to_markdown(self.read())
        self.assertIn("# Subnet 7, Seven / (b): 90 days", text)
        held = next(one for one in text.splitlines() if one.startswith("held back"))
        self.assertEqual((held.count("▇"), held.count("▒")), (29, 2))  # the days of the steps have both
        code = next(one for one in text.splitlines() if one.startswith("commits"))
        self.assertEqual("".join(code[11:].split()), "oo.")
        marks = next(one for one in text.splitlines() if one.startswith("steps"))
        self.assertEqual(marks.split(), ["steps", "1", "2"])
        self.assertIn("## 1. From 0 % to 90 %: the miners get less", text)
        self.assertIn(f"At block {UP:,}, ", text)
        self.assertIn("- 2 hours before: `Burn <all>` (`", text)
        self.assertIn("`sub/reward.py`", text)
        self.assertIn(
            f"update {URL} --from {self.first} --to {self.burn}`", text
        )  # GitHub takes only whole ids
        self.assertIn("## 2. From 90 % to 0 %: the miners get more", text)
        self.assertIn("**No commit on the main branch in the week before.**", text)
        self.assertIn("commits on 3 of the 90 days", text)
        self.assertIn("does not prove", text)

    def test_of_two_commits_the_one_that_speaks_of_burning_comes_first(self):
        for hours, said in (
            (30, "Recycle a tenth"),
            (20, "score 1"),
            (15, "score 2"),
            (12, "score 3"),
            (2, "Tidy"),
        ):
            self.at(second(UP) - hours * HOUR, said, {"a.py": said})
        week = [one.said for one in self.read().steps[0].week]
        self.assertEqual(week, ["Tidy", "score 3", "score 2", "Recycle a tenth"])

    def test_steps_whose_block_was_not_looked_up(self):
        """The page for all subnets looks up a few with each reading."""
        self.grown()
        memory = Memory()
        past = timeline.past(self.node, 90, memory)
        ask, asked = self.node, self.node.asked
        found = timeline.moved(ask, past, 7, memory, look_up=False)
        self.assertEqual(self.node.asked, asked)
        up = found.steps[0]
        self.assertEqual((up.block, up.earliest < second(UP) <= up.moment), (None, True))
        self.assertEqual(timeline.beside(found, self.root).steps[0].commits, None)
        self.assertIn(" and ", timeline.to_markdown(timeline.beside(found, self.root)))
        self.assertEqual(timeline.look_up(ask, past, memory, [7, 8, 9], most=2), 1)  # one is left
        found = timeline.moved(ask, past, 7, memory, look_up=False)
        self.assertEqual([one.block for one in found.steps], [None, DOWN])  # the newest go first
        self.assertEqual(timeline.look_up(ask, past, memory, [7, 8, 9], most=2), 0)
        self.assertEqual(timeline.moved(ask, past, 7, memory), self.chain_only())

    def chain_only(self):
        return timeline.moved(self.node, timeline.past(self.node, 90, Memory()), 7, Memory())

    def test_what_was_read_once_is_not_asked_again(self):
        def read(netuid):
            before = self.node.asked
            with patch("auditor.update.timeline.history", self.history):
                found = timeline.read(self.node, netuid, memory=Memory(usual_place()))
            return found, self.node.asked - before

        first, asked = read(7)
        self.assertGreater(asked, 180)
        again, asked = read(7)
        self.assertEqual((again, asked < 10), (first, True))
        self.assertEqual(
            len(Memory(usual_place()).blocks), 179
        )  # not the newest one, which nobody asks for again
        other, asked = read(8)
        self.assertEqual((other, asked < 25), (self.read(8), True))
        self.node.subnets[7] = (
            HEAD - 20 * DAY,
            "New owner",
            lambda block: 0.5,
        )  # the number went to somebody else
        renewed, _ = read(7)
        self.assertEqual((renewed.steps, renewed.shares[0], renewed.shares[-3]), ((), None, 0.0))
        beside = self.kept.with_name("as usual")
        beside.write_text("", "utf-8")
        self.assertEqual(self.kept.stat().st_mode, beside.stat().st_mode)  # a web server can read it
        self.assertEqual(len(list(self.kept.parent.iterdir())), 2)
        whole = json.loads(self.kept.read_text("utf-8"))
        for damage in ("{", "[]", '{"schema": "slra-past/1", "blocks": 3}'):
            self.kept.write_text(damage, "utf-8")
            self.assertEqual(read(9)[0].shares[0], 0.5)
        for wrong in (
            5,
            [],
            ["x", {"9": 0.5}],
            [1, {"9": "0.5"}],
            [1, {"9": float("nan")}],
            [1, {"9": 7}],
            [1, []],
        ):
            blocks = dict.fromkeys(whole["blocks"], wrong)
            self.kept.write_text(json.dumps(whole | {"blocks": blocks}), "utf-8")
            self.assertEqual(read(9)[0].shares[0], 0.5, wrong)
        for wrong in ([1], 3, ["a", "b"], None):
            self.kept.write_text(json.dumps(whole | {"turns": dict.fromkeys(whole["turns"], wrong)}), "utf-8")
            self.assertEqual(read(8)[0].steps, other.steps, wrong)

    def test_a_place_that_cannot_be_written(self):
        self.at(second(HEAD - 3 * DAY), "Begin", {"a.py": "1"})
        self.kept.parent.write_text("a file", "utf-8")
        with patch("auditor.update.timeline.history", self.history):
            found = timeline.read(self.node, 9, memory=Memory(usual_place()))
            self.assertEqual(found.shares[0], 0.5)
            self.kept.parent.unlink()
            with patch("auditor.update.memory.os.replace", side_effect=PermissionError):
                timeline.read(self.node, 9, memory=Memory(usual_place()))
            self.assertEqual(list(self.kept.parent.iterdir()), [])  # nothing half done stays
            with (
                patch.dict("os.environ", {"XDG_CACHE_HOME": ""}),
                patch("pathlib.Path.home", side_effect=RuntimeError),
            ):
                self.assertEqual(timeline.read(self.node, 9, memory=Memory(usual_place())).shares[0], 0.5)

    def test_what_is_said_of_a_block_is_what_was_there(self):
        """The middle of three days is no value of a block."""
        begin = UP - UP % 3600
        parts = {0: 0.9, 1: 0.15, 2: 0.5}  # at the step, for a day and a half after it, and then
        self.node.subnets[7] = (
            5,
            "Dips",
            lambda block: parts[0 if block < UP else 1 if block < begin + 3 * 3600 else 2],
        )
        found = self.read()
        one = found.steps[0]
        self.assertEqual((one.block, one.before, one.after), (UP, 0.9, 0.15))
        self.assertEqual((one.days_before, one.days_after, one.others), (0.9, 0.5, 1))
        text = timeline.to_markdown(found)
        self.assertIn("## 1. From 90 % to 15 %: the miners get more", text)
        self.assertIn("The middle of the readings of the three days after it is 50 %.", text)
        self.assertNotIn("to and fro", text)

    def test_what_moves_in_small_parts_is_no_step_at_one_block(self):
        """It said "from 40 % to 37 %" of a part that went from 58 % to 26 % within days."""
        self.node.subnets[7] = (5, "Slides", lambda block: min(0.6, 0.05 * max(0, (block - UP) // 360 + 1)))
        found = self.read()
        one = found.steps[0]
        self.assertAlmostEqual(one.after - one.before, 0.05)
        self.assertEqual(timeline.ends(one), (0.0, 0.6))
        text = timeline.to_markdown(found)
        self.assertIn("## 1. From 0 % to 60 %: the miners get less", text)
        self.assertRegex(text, r"UTC\. It moved in several parts: at this block from \d\d % to \d\d %\.\n")
        self.assertNotIn("The middle of", text)

    def test_what_goes_to_and_fro_is_called_so(self):
        flips = [UP + one * 3600 for one in range(1, 5)]
        self.node.subnets[7] = (
            5,
            "Flips",
            lambda block: float(block >= UP and sum(block >= one for one in flips) % 2 == 0),
        )
        found = self.read()
        self.assertGreater(found.steps[0].others, 3)
        self.assertRegex(
            timeline.to_markdown(found),
            r"It went to and fro: \d more moves of a fifth or more within three days",
        )

    def test_what_is_held_back_now_and_since_when(self):
        def state(part, netuid=7):
            self.node.subnets[7] = (5, "Seven", part)
            return " ".join(timeline.state(self.read(netuid)))

        self.assertRegex(
            state(self.node.subnets[7][2]),
            r"^Now the recorded share held back is 0 % So it is since 2026-08-22, step 2\. In 90 days there were 2 steps ",
        )
        self.assertRegex(state(lambda block: 0.35 if block > HEAD - 400 else 0.0),
                         r"^Now 35 % of the miners' rewards are held back \(burned\) That is new: on 2026-09-21 \d\d:\d\d UTC it was 0 %\.$")  # fmt: skip
        self.assertRegex(
            state(lambda block: 0.35 if block > HEAD - 9 * DAY else 0.2), r"\) So it is since 2026-09-12\.$"
        )
        self.assertRegex(state(lambda block: 0.35), r"\) So it was in all 90 days\.$")
        self.node.subnets[8] = (HEAD - 40 * DAY, "Fresh", lambda block: 0.5)
        self.assertRegex(state(lambda block: 0.35, 8), r"\) So it was since the chain has a note of it\.$")

    def test_many_numbers_do_not_run_into_each_other(self):
        self.node.subnets[7] = (5, "Often", lambda block: float(block // (3 * DAY) % 2))
        text = timeline.to_markdown(self.read())
        rows = text.split("```")[1].splitlines()
        rows = [
            one[11:] for one in rows[next(at for at, one in enumerate(rows) if one.startswith("steps")) : -1]
        ]
        numbers = sorted(int(one) for row in rows for one in row.split())
        self.assertGreater(len(numbers), 10)
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))

    def test_what_a_message_speaks_of(self):
        for said, burn in (("MINER_BURN = 0.3", True), ("Burned less", True), ("an unburned part", False), ("recycle", True),
                           ("withholds 20 snapshots", False), ("hold back half", True)):  # fmt: skip
            self.assertEqual(bool(timeline._BURN.search(said)), burn, said)
        digest = f"king sync: vault/direct@sha256:{'ab' * 32}"
        self.at(second(UP) - HOUR, digest, {"a.py": "1"})
        self.at(second(DOWN) - HOUR, "stay <= half, ( < -50% )", {"a.py": "2"})
        found = self.read()
        self.assertEqual(
            [one.week[0].said for one in found.steps],
            ["king sync: vault/direct@sha256:...", "stay <= half, ( < -50% )"],
        )
        text = timeline.to_markdown(found)
        self.assertIn("The next one came 30 days later", text)
        self.assertIn("None came since.", text)

    def test_nothing_happened(self):
        found = self.read(9)
        self.assertEqual(found.steps, ())
        self.assertIn("No step of a fifth of the rewards or more that lasted.", timeline.to_markdown(found))

    def test_the_command(self):
        self.grown()
        with (
            patch("auditor.update.timeline.node", lambda network: self.node),
            patch(FETCHED, side_effect=OSError),
            redirect_stderr(io.StringIO()),
            patch("auditor.update.timeline.history", self.history),
        ):
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["timeline", "7", "--days", "70", "--json"]), 0)
            told = json.loads(out.getvalue())
            self.assertEqual((told["schema"], len(told["shares"])), ("slra-timeline/1", 140))
            self.assertEqual(told["steps"][0]["week"][0]["said"], "Burn <all>")
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["timeline", "9"]), 0)
            self.assertIn("# Subnet 9, Even", out.getvalue())
            with redirect_stderr(io.StringIO()) as said:
                self.assertEqual(main(["timeline", "4"]), 3)
            self.assertIn("no subnet 4", said.getvalue())
            for wrong in (
                ["timeline", "0"],
                ["timeline", "7", "--days", "3"],
                ["timeline", "7", "--days", "900"],
            ):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    main(wrong)


if __name__ == "__main__":
    unittest.main()
