"""tools/daily.py: a node that does not answer is another thing than a check that finds a difference."""

import contextlib
import importlib.util
import io
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("daily", ROOT / "tools" / "daily.py")
daily = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daily)


class DailyTests(unittest.TestCase):
    def run_it(self, *codes, names=("check_scores",)):
        told = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(Path(tmp) / "out")}),
            mock.patch.object(
                daily.subprocess, "run", side_effect=[mock.Mock(returncode=one) for one in codes]
            ) as ran,
            mock.patch.object(daily.time, "sleep") as slept,
            contextlib.redirect_stdout(told),
        ):
            code = daily.main(list(names))
            self.assertEqual(ran.call_count, len(codes))
            self.slept = [one.args[0] for one in slept.call_args_list]
            return code, (Path(tmp) / "out").read_text(encoding="utf-8"), told.getvalue()

    def test_all_is_well(self) -> None:
        code, out, told = self.run_it(0, 0, names=("check_scores", "check_owners"))
        self.assertEqual((code, out, self.slept), (0, "differs=false\n", []))
        self.assertIn("check_owners: nothing differs", told)

    def test_the_node_comes_back(self) -> None:
        code, out, _ = self.run_it(3, 3, 0)
        self.assertEqual((code, out, self.slept), (0, "differs=false\n", [90, 300]))

    def test_the_node_stays_away(self) -> None:
        code, out, told = self.run_it(3, 3, 3, 3)
        self.assertEqual((code, out), (3, "differs=false\n"))
        self.assertIn("check_scores: not checked to the end", told)

    def test_what_differs_twice(self) -> None:
        code, out, told = self.run_it(1, 1, 0, names=("check_scores", "check_owners"))
        self.assertEqual((code, out, self.slept), (1, "differs=true\n", [90]))
        self.assertIn("check_scores: SOMETHING DIFFERS", told)
        self.assertEqual(self.run_it(1, 3, 1)[0], 1)

    def test_what_differs_once_was_between_two_blocks(self) -> None:
        self.assertEqual(self.run_it(1, 0)[0], 0)
        self.assertEqual(self.run_it(2, 2)[0], 1, "a check that breaks is no check that passes")

    def test_what_went_wrong_in_a_past_block_is_not_looked_at_again(self) -> None:
        """Somebody else went than the line said: in a minute the check would look at newer places, and find nothing."""
        code, out, told = self.run_it(1, names=("check_line",))
        self.assertEqual((code, out, self.slept), (1, "differs=true\n", []))
        self.assertIn("check_line: SOMETHING DIFFERS", told)
        self.assertEqual(self.run_it(3, 0, names=("check_line",))[0], 0)

    def test_each_check_says_when_the_node_was_away(self) -> None:
        """With exit code 3, and not with the 1 of a difference."""
        daily_check = (ROOT / ".github" / "workflows" / "early-warning.yml").read_text(encoding="utf-8")
        names = re.search(r"tools/daily\.py ([\w ]+)", daily_check)[1].split()
        self.assertEqual(len(names), 6)
        for name in names:
            text = (ROOT / "tools" / f"{name}.py").read_text(encoding="utf-8")
            self.assertIn("raise SystemExit(3) from None", text, name)


if __name__ == "__main__":
    unittest.main()
