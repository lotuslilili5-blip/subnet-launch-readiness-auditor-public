"""The study of three months: which steps it counts, and what it looks up in the repositories."""

import importlib.util
import json
import unittest
from pathlib import Path
from unittest import mock

from auditor.chain import STANDARD, Split
from auditor.model import AuditError
from auditor.update import rewards
from auditor.update.rewards import shared
from tests.test_update import Versions, git

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("held_back", ROOT / "examples" / "held-back" / "study.py")
study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(study)


class RepositoryTests(Versions):
    def commit_at(self, moment: int, name: str = "a.py") -> None:
        with mock.patch.dict("os.environ", {"GIT_COMMITTER_DATE": f"@{moment} +0000"}):
            self.commit({name: str(moment)})

    def test_what_the_main_branch_did_in_the_week_before(self):
        day = 86400
        for moment in (1_700_000_000, 1_700_000_000 + 20 * day):
            self.commit_at(moment)
        git(self.root, "checkout", "-q", "-b", "other")
        self.commit_at(1_700_000_000 + 40 * day)
        git(self.root, "checkout", "-q", "-")

        def asked(moment):
            return study.before(self.root, moment - 1800, moment)

        self.assertEqual(asked(1_700_000_000 + 22 * day), study.SOME)
        self.assertEqual(asked(1_700_000_000 + 41 * day), study.NONE)  # the other branch does not count
        self.assertEqual(asked(1_700_000_000 + day), study.YOUNG)

    def test_the_report_holds_totals_only(self):
        rows = [
            study.Step(7, "https://github.com/a/secret", 0.9, 1_700_000_000, 1_700_021_600),
            study.Step(8, None, 0.5, 1_700_000_000, 1_700_021_600, True, True),
            study.Step(8, None, -0.5, 1_700_000_000, 1_700_021_600),
        ]
        with mock.patch.object(study, "history", side_effect=AuditError("no")):
            kinds = study.looked_up(rows, workers=1)
        burning = Split(0.9, 0.0, 0.0, 0.1, 0.0)
        now = [
            study.Now(0.0, STANDARD, shared(STANDARD)),
            study.Now(0.7, STANDARD, shared(STANDARD, 0.7)),
            study.Now(1.0, burning, shared(burning)),
            study.Now(0.0, STANDARD, None),
        ]
        found = study.totals(9_000_000, 1_700_000_000, 90, now, rows, kinds)
        moved = {
            "up": 2,
            "up_subnets": 2,
            "down": 1,
            "down_subnets": 1,
            "up_by_split": 1,
            "up_by_split_subnets": 1,
            "up_same_for_miners": 1,
        }
        self.assertEqual(found["steps"], moved)
        self.assertEqual(found["week_before"], {study.UNREAD: 1, study.HIDDEN: 1})
        self.assertEqual(
            found["without_a_commit"], {"steps": 0, "of": 0, "subnets": 0, "of_subnets": 0, "most": 0}
        )
        self.assertEqual(
            found["now"], {"subnets": 4, "silent": 1, "nothing": 1, "half": 2, "no_miner": 1, "by_split": 1}
        )
        text = study.to_markdown(found)
        self.assertNotIn("secret", text + json.dumps(found))
        self.assertIn("| Not known: on a subnet that names no public repository on GitHub | 1 |", text)
        self.assertIn(
            "| ... that came with a split that burns or recycles more, a call of the owner that no repository shows | 1, on 1 subnets |",
            text,
        )

        self.assertIn("| ... where the miners got no less of all rewards than before | 1 |", text)

    def test_what_a_step_came_with(self):
        """On three subnets the owner set another split in the same hours, and what no miner gets came from the weights."""
        half = Split(0.0, 0.0, 0.0, 0.5, 0.5)
        burning = Split(
            0.41, 0.0, 0.18, 0.0, 0.41
        )  # what was the validators' is burned, and the miners get as much
        for new, noted, by_split, same in (
            (half, 1.0, False, False),
            (burning, 0.0, True, True),
            (STANDARD, 1.0, False, False),
        ):
            splits = [STANDARD] * 10 + [new] * 10
            shares = [rewards.held_back(0.0 if at < 10 else noted, one) for at, one in enumerate(splits)]
            with self.subTest(new=new):
                self.assertEqual([at for at, _ in study.timeline.steps(shares)], [10])
                self.assertEqual(study.came_with(shares, splits, 10), (by_split, same))

    def test_a_subnet_that_goes_to_and_fro_is_told(self):
        kinds = [(7, study.NONE)] * 5 + [
            (7, study.SOME),
            (8, study.NONE),
            (9, study.SOME),
            (10, study.HIDDEN),
        ]
        rows = [study.Step(netuid, None, 0.5, 1, 2) for netuid, _ in kinds]
        now = [study.Now(0.0, STANDARD, shared(STANDARD))]
        found = study.totals(9_000_000, 1_700_000_000, 90, now, rows, kinds)
        self.assertEqual(
            found["without_a_commit"], {"steps": 6, "of": 8, "subnets": 2, "of_subnets": 3, "most": 5}
        )
        text = study.to_markdown(found)
        self.assertIn(
            "| ... **of these subnets, had at least one step without a commit on the main branch in the week before** | **2 of 3** |",
            text,
        )
        self.assertIn("| ... of these steps, had no commit in that week | 6 of 8 |", text)
        self.assertIn("One subnet that went to and fro makes 5 of the 6", text)


if __name__ == "__main__":
    unittest.main()
