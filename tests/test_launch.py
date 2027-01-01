"""The launch board: a repository's code held against its subnet's settings on the chain (auditor/launch.py)."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor.__main__ import main
from auditor.chain import STANDARD, ChainError, Split, storage_key
from auditor.launch import (
    GO,
    GO_LOOK,
    LOOK,
    NO_GO,
    OK,
    OPEN,
    STOP,
    launch_board,
    to_dict,
    to_json,
    to_markdown,
)
from auditor.model import AuditError
from tests.fake_chain import Chain

FIXTURES = Path(__file__).resolve().parents[1] / "examples" / "fixtures"
SENDS = (
    "\n\ndef send(subtensor, w):\n    subtensor.set_weights(wallet=w, netuid=7, uids=[1], weights=[1.0]{})\n"
)


class BoardCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "subnet"
        shutil.copytree(FIXTURES / "complete", self.root)

    def sends(self, arguments: str) -> None:
        with (self.root / "weights.py").open("a", encoding="utf-8") as file:
            file.write(SENDS.format(arguments))

    def board(self, target: str | None = None, **settings: object):
        settings = {"repository": "https://github.com/owner/subnet"} | settings
        return launch_board(self.root, 7, ask=Chain(7, **settings), target=target)

    def point(self, board, name: str):
        (one,) = [one for one in board.points if one.id == name]
        return one


class VersionKeyTests(BoardCase):
    def test_a_key_that_is_too_low_stops_the_launch(self) -> None:
        self.sends(", version_key=1023")
        board = self.board(version_key=2000)
        one = self.point(board, "version-key")
        self.assertEqual((one.state, one.path), (STOP, "weights.py"))
        self.assertIn("sends version key 1,023, and the subnet asks for 2,000", one.detail)
        self.assertIn("nobody is told", one.detail)
        self.assertEqual((board.verdict, board.exit_code), (NO_GO, 2))

    def test_without_commit_and_reveal_the_chain_says_it(self) -> None:
        self.sends(", version_key=1023")
        one = self.point(self.board(version_key=2000, commit_reveal=0), "version-key")
        self.assertEqual(one.state, STOP)
        self.assertIn("IncorrectWeightVersionKey", one.detail)
        self.assertNotIn("nobody is told", one.detail)

    def test_the_same_key_or_a_higher_one_is_accepted(self) -> None:
        self.sends(", version_key=2000")
        for asked, state in ((2000, OK), (1999, OK), (2001, STOP), (0, OK)):
            with self.subTest(asked=asked):
                self.assertEqual(self.point(self.board(version_key=asked), "version-key").state, state)

    def test_a_key_that_is_left_out(self) -> None:
        self.sends("")
        board = self.board(version_key=2000)
        self.assertEqual(self.point(board, "version-key").state, OK)
        one = self.point(board, "version-key-11")
        self.assertEqual(one.state, LOOK)
        self.assertIn("bittensor 11 sends 0", one.detail)

    def test_a_setting_decides(self) -> None:
        self.sends(", version_key=int(__import__('os').environ.get('KEY', '9'))")
        self.sends(", version_key=what()")
        states = [one.state for one in self.board(version_key=5).points if one.id == "version-key"]
        self.assertEqual(states, [LOOK])  # the default is high enough, and the other call is unknown

    def test_a_default_that_a_setting_can_change(self) -> None:
        self.sends(", version_key=int(__import__('os').environ.get('KEY', '9'))")
        one = self.point(self.board(version_key=5), "version-key")
        self.assertEqual(one.state, OK)
        self.assertIn("unless the setting KEY changes it", one.detail)
        one = self.point(self.board(version_key=10), "version-key")
        self.assertEqual((one.state, one.title), (LOOK, "Check the setting KEY"))

    def test_no_call_was_found(self) -> None:
        for path in self.root.rglob("*.py"):
            path.write_text(path.read_text(encoding="utf-8").replace("set_weights", "put"), encoding="utf-8")
        board = self.board(version_key=5)
        self.assertEqual(self.point(board, "version-key").state, OPEN)
        self.assertNotEqual(board.verdict, GO)


class OtherPointTests(BoardCase):
    def test_a_go(self) -> None:
        self.sends(", version_key=3000")
        board = self.board("https://github.com/Owner/Subnet", version_key=2000)
        bad = [one for one in board.points if one.state != OK]
        self.assertEqual([one.id for one in bad], ["package"] if bad else [])
        shutil.rmtree(self.root)
        self.root.mkdir()
        self.assertEqual(self.board().verdict, NO_GO)  # nothing in it: the audit is a hard fail

    def test_a_subnet_that_is_not_there(self) -> None:
        board = launch_board(self.root, 8, ask=Chain(7))
        self.assertEqual((board.verdict, self.point(board, "exists").state), (NO_GO, STOP))
        self.assertNotIn("What the chain says", to_markdown(board))
        self.assertNotIn("`rules 8`", to_markdown(board))
        self.assertEqual(
            [one.id for one in board.points if one.id in ("version-key", "identity", "started")], []
        )

    def test_before_the_start(self) -> None:
        self.assertEqual(self.point(self.board(started_at=None), "started").state, LOOK)
        one = self.point(self.board(emission=0), "started")
        self.assertEqual(one.state, LOOK)
        # as the chain's own source has it: "alpha_out, owner cut, ... are intentionally left unchanged"
        self.assertIn("no TAO and no alpha go into the subnet's pool", one.detail)
        self.assertIn("are still paid", one.detail)
        self.assertEqual(self.point(self.board(), "started").state, OK)

    def test_a_split_that_leaves_the_miners_nothing(self) -> None:
        """Weights go in, the board said GO, and every miner got nothing: the owner had all of it burned."""
        one = self.point(self.board(split=Split(0.9446, 0.0, 0.0, 0.0554, 0.0)), "rewards")
        self.assertEqual(
            (one.state, one.title), (LOOK, "The subnet's split of all rewards gives the miners nothing")
        )
        self.assertIn("Of all rewards: miners 0 %, validators 6 %, burned 94 %. ", one.detail)
        self.assertIn("whatever weights the validators set", one.detail)
        self.assertIn("btcli subnets emission", one.next)
        board = self.board(split=Split(0.0, 0.21, 0.33, 0.28, 0.1))
        one = self.point(board, "rewards")
        self.assertEqual(
            (one.state, one.title), (LOOK, "21 % of all rewards are recycled before anybody gets a part")
        )
        self.assertIn("| Split of all rewards | miners 10 %, validators 28 %, owner 33 %, recycled 21 %, credits with other "
                      "subnets 8 % |", to_markdown(board))  # fmt: skip

    def test_the_usual_split(self) -> None:
        for split in (STANDARD, Split(0.0, 0.0, 0.0, 0.5, 0.5), None):
            board = self.board(split=split, withheld=0.75, recycles=True)
            self.assertEqual([one for one in board.points if one.id == "rewards"], [], split)
            text = to_markdown(board)
            self.assertIn("| Of the miners' part, held back at the last payout | 75 %, recycled |", text)
            self.assertEqual("| Split of all rewards |" in text, split is not None)
        text = to_markdown(self.board(withheld=0.0001))
        self.assertIn("| Of the miners' part, held back at the last payout | 0.01 %, burned |", text)

    def test_registration(self) -> None:
        self.assertEqual(self.point(self.board(registration=0), "registration").state, LOOK)
        one = self.point(self.board(neurons=256, price=1_500_000_000, immunity=300), "registration")
        self.assertIn("costs 1.5 TAO. It replaces the neuron", one.detail)
        self.assertIn("300 blocks (about 60 minutes)", one.detail)
        self.assertNotIn("replaces", self.point(self.board(neurons=9), "registration").detail)

    def test_mechanisms(self) -> None:
        self.sends(", version_key=1, mechid=1")
        self.assertEqual(self.point(self.board(mechanisms=1), "mechanism").state, STOP)
        self.sends(", version_key=1, mechid=0")
        self.assertEqual([one for one in self.board(mechanisms=2).points if one.id == "mechanism"], [])
        one = self.point(self.board(mechanisms=3), "mechanism")
        self.assertEqual((one.state, one.title), (LOOK, "No weights were found for mechanism 2"))

    def test_the_repository_that_the_chain_names(self) -> None:
        here = "https://github.com/owner/subnet.git"
        self.assertEqual(self.point(self.board(here), "identity").state, OK)
        self.assertEqual(self.point(self.board(here, repository="github.com/else/x"), "identity").state, LOOK)
        self.assertEqual(self.point(self.board(here, repository=""), "identity").state, LOOK)
        (self.root / ".git").mkdir()
        (self.root / ".git" / "config").write_text(
            '[remote "up"]\n\turl = git@github.com:a/b.git\n[remote "origin"]\n\turl = git@github.com:owner/subnet.git\n'
        )
        self.assertEqual(self.point(self.board(), "identity").title, "The chain names this repository")

    def test_a_newer_runtime_is_said(self) -> None:
        self.assertIn("checked against runtime 603", to_markdown(self.board(runtime=604)))
        self.assertNotIn("checked against runtime", to_markdown(self.board()))

    def test_it_leads_to_all_the_rules(self) -> None:
        self.assertIn("\n`rules 7` shows all its settings in plain words", to_markdown(self.board()))

    def test_reports(self) -> None:
        self.sends(", version_key=1")
        board = self.board(version_key=2, name="A|B")
        text = to_markdown(board)
        self.assertLess(text.index("## Stops the launch"), text.index("## Holds"))
        self.assertIn("# Subnet 7 (A/B): NO-GO", text)
        self.assertIn("read and not run", text)
        self.assertEqual(
            json.loads(to_json(board)),
            to_dict(board)
            | {
                "points": json.loads(to_json(board))["points"],
                "subnet": json.loads(to_json(board))["subnet"],
            },
        )
        self.assertEqual(to_dict(board)["schema"], "slra-launch/1")


class PayTests(BoardCase):
    """Who decides what the miners are paid (auditor/scores.py), as a point of the board."""

    def pay(self, powers: dict, scores: dict | None = None, **more: object):
        scores = scores or {0: {2: 1}, 1: {2: 1}}
        board = self.board(votes={"accounts": [1, 2, 3, 4], "powers": powers, "scores": scores} | more)
        return self.point(board, "pay")

    def test_the_owner_decides(self) -> None:
        one = self.pay({0: 0.8, 1: 0.2})
        self.assertEqual(
            (one.state, one.title), (OK, "The owner's validator decides what the miners are paid")
        )
        self.assertIn("with 80 % of the scoring power", one.detail)

    def test_the_others_would_pay_otherwise(self) -> None:
        one = self.pay({0: 0.8, 1: 0.2}, {0: {2: 1}, 1: {3: 1}})
        self.assertEqual(
            (one.state, one.title), (LOOK, "The other validators would pay the miners differently")
        )
        self.assertIn("100 % of the miners' pay to other neurons", one.detail)
        self.assertIn("whether they run your current validator", one.next)

    def test_another_account_decides(self) -> None:
        one = self.pay({0: 0.2, 1: 0.8}, names={2: "Two"})
        self.assertEqual(
            (one.state, one.title),
            (LOOK, "Another account than the owner's decides what the miners are paid"),
        )
        self.assertIn("Two, which is not the subnet's owner", one.detail)
        self.assertIn("`validators 7`", one.next)

    def test_the_owner_could_decide_and_does_not_score(self) -> None:
        one = self.pay({0: 0.8, 1: 0.2}, scored={0: 1})
        self.assertEqual(one.state, LOOK)
        self.assertIn("it would have 80 % of the power and decide alone", one.detail)
        self.assertIn("Let the owner's validator score", one.next)

    def test_several_decide(self) -> None:
        one = self.pay({0: 0.4, 1: 0.3, 2: 0.3}, {n: {3: 1} for n in range(3)})
        self.assertEqual((one.state, one.title), (OK, "No account decides alone what the miners are paid"))

    def test_nobody_has_scored(self) -> None:
        one = self.pay({0: 0.8, 1: 0.2}, {9: {}})
        self.assertEqual((one.state, one.title), (LOOK, "No validator's score counts yet"))

    def test_what_cannot_be_read_is_not_checked(self) -> None:
        chain = Chain(7)
        chain.stored = {key: value for key, value in chain.stored.items()}
        chain.stored[storage_key("StakeWeight", 7)] = b"\x08\1"  # says two, and holds less
        one = self.point(launch_board(self.root, 7, ask=chain), "pay")
        self.assertEqual((one.state, one.title), (OPEN, "Who decides what the miners are paid was not read"))

    def test_what_differs_from_the_chain_is_not_relied_on(self) -> None:
        one = self.pay({0: 0.8, 1: 0.2}, booked={3: 1.0})
        self.assertEqual(
            (one.state, one.title), (OPEN, "Who decides what the miners are paid could not be worked out")
        )


class CommandTests(BoardCase):
    def run_main(self, *arguments: str, chain: object = None, clone: object = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        chain = chain or Chain(7, repository="https://github.com/owner/subnet")
        with (
            mock.patch("auditor.chain.node", return_value=chain),
            mock.patch("auditor.__main__.cloned_repo") as cloned,
        ):
            cloned.return_value.__enter__.return_value = self.root
            cloned.return_value.__exit__.return_value = None
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(list(arguments))
            if clone:
                cloned.assert_called_once_with(clone)
            else:
                cloned.assert_not_called()
        return code, out.getvalue(), err.getvalue()

    def test_a_folder(self) -> None:
        code, out, _ = self.run_main(str(self.root), "--netuid", "7", "--json")
        self.assertEqual(code, 0)
        self.assertIn(json.loads(out)["verdict"], (GO, GO_LOOK))

    def test_without_a_path_the_chain_names_it(self) -> None:
        code, out, _ = self.run_main("--netuid", "7", clone="https://github.com/owner/subnet")
        self.assertEqual(code, 0)
        self.assertIn("- Code: `https://github.com/owner/subnet`", out)

    def test_a_name_that_is_no_repository(self) -> None:
        for named in ("", "https://example.com/a/b", "--upload-pack=x", "https://github.com/a"):
            code, _, err = self.run_main("--netuid", "7", chain=Chain(7, repository=named))
            self.assertEqual(code, 3)
            self.assertIn("names no repository on GitHub", err)

    def test_a_chain_that_does_not_answer_is_an_error_and_no_verdict(self) -> None:
        chain = mock.Mock(side_effect=ChainError("the chain cannot be reached"))
        code, out, err = self.run_main(str(self.root), "--netuid", "7", chain=chain)
        self.assertEqual((code, out), (3, ""))
        self.assertIn("cannot be reached", err)

    def test_options(self) -> None:
        self.assertIn("without --netuid", self.run_main(str(self.root), "--netuid", "7", "--lines")[2])
        self.assertIn("a repository is missing", self.run_main()[2])
        code, _, _ = self.run_main(str(self.root), "--netuid", "7", "--threshold", "100")
        self.assertEqual(code, 1)
        sarif, report = self.root.parent / "s.json", self.root.parent / "r.md"
        self.run_main(str(self.root), "--netuid", "7", "--sarif", str(sarif), "--output", str(report))
        self.assertIn("runs", json.loads(sarif.read_text(encoding="utf-8")))
        self.assertIn("# Subnet 7", report.read_text(encoding="utf-8"))

    def test_the_error_is_the_tool_s_own(self) -> None:
        self.assertTrue(issubclass(ChainError, AuditError))


if __name__ == "__main__":
    unittest.main()
