"""The trial of the official template: what counts as the same, and what its report says.

The trial itself runs the template's code, so it has a workflow of its own (template-trial.yml).
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "examples" / "template-trial"
WORKFLOW = (ROOT / ".github" / "workflows" / "template-trial.yml").read_text(encoding="utf-8")
KEYS = {"val10": "5Val10", "val11": "5Val11", "miner10": "5Min10", "miner11": "5Min11", "silent": "5Sil"}


def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("template_trial", FOLDER / "run.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["template_trial"] = module
    spec.loader.exec_module(module)
    return module


trial = script()
GOOD = {name: {side: right for side in ("v10", "v11")} for name, right in trial.EXPECTED.items()}
ABOUT = {
    "template": {"repository": trial.REPOSITORY, "commit": trial.COMMIT},
    "sdks": {
        "v10": {"bittensor": "10.5.0", "python": "3.12.1"},
        "v11": {"bittensor": "11.3.16", "python": "3.12.1"},
    },
    "chain": {"image": "local", "runtime": 1},
    "as_it_is": trial.AS_IT_IS,
    "migration": {
        "before": 262,
        "after": 1,
        "files": 21,
        "changes": ["neurons/miner.py: - import bittensor as bt", "neurons/miner.py: + import other as bt"],
        "left": ["template/mock.py:10 C-MOCK"],
    },
    "shadow": {**trial.SHADOW, "transactions of the working validator before that": 3},
    "logs": {},
}


def line(arrow: str, key: str, status: int, middle: str = "12 B | Dummy") -> str:
    return f"2026 |  TRACE  | bittensor:axon.py:1 | axon     | {arrow} | {middle} | {key} | 1.2.3.4:5  | {status} | x"


class JudgeTests(unittest.TestCase):
    def test_everything_as_expected_is_the_same(self) -> None:
        checks = trial.judge(GOOD)
        self.assertEqual({check["status"] for check in checks}, {"same"})
        self.assertEqual([check["name"] for check in checks], list(trial.EXPECTED))

    def test_two_equal_failures_are_not_the_same(self) -> None:
        for name in trial.EXPECTED:
            for wrong in (None, [], {}, "nothing", 0):
                if wrong == trial.EXPECTED[name]:  # no errors is what is right
                    continue
                found = {**GOOD, name: {"v10": wrong, "v11": wrong}}
                (bad,) = [check for check in trial.judge(found) if check["status"] != "same"]
                self.assertEqual((bad["name"], bad["expected"]), (name, trial.EXPECTED[name]))

    def test_one_side_off_is_different_and_one_side_missing_is_not_compared(self) -> None:
        name = "weights of the validator on the chain"
        for wrong, status in (({"miner10": 65535}, "different"), (None, "not compared")):
            for side, other in (("v10", "v11"), ("v11", "v10")):
                found = {**GOOD, name: {side: wrong, other: trial.EXPECTED[name]}}
                self.assertIn(status, [check["status"] for check in trial.judge(found)])

    def test_what_was_never_found_counts(self) -> None:
        self.assertEqual({check["status"] for check in trial.judge({})}, {"not compared"})


class ShadowTests(unittest.TestCase):
    """The migrated validator that may send nothing, through `migrate shadow`."""

    def test_a_shadow_that_does_the_same_and_sends_nothing(self) -> None:
        checks = trial.judge_shadow(ABOUT["shadow"])
        self.assertEqual({check["status"] for check in checks}, {"same"})
        text = trial.to_markdown(trial.to_dict(trial.judge(GOOD), ABOUT))
        self.assertIn("## The migrated validator as a shadow", text)

    def test_every_other_answer_fails_the_trial(self) -> None:
        wrong = dict.fromkeys(ABOUT["shadow"]) | {"requests stopped, at least one": False}
        wrong |= {"transactions of the hotkey, by the chain, while the shadow ran": 1}
        wrong |= {"transactions of the working validator before that": 0}
        for name, value in wrong.items():
            with self.subTest(name):
                about = {**ABOUT, "shadow": {**ABOUT["shadow"], name: value}}
                report = trial.to_dict(trial.judge(GOOD), about)
                self.assertEqual((report["verdict"], trial.exit_code(report)), ("NOT THE SAME", 1))
        self.assertEqual(trial.exit_code(trial.to_dict(trial.judge(GOOD), {**ABOUT, "shadow": {}})), 1)

    def test_what_the_chain_and_the_command_said(self) -> None:
        def ran(command, **more):
            report = Path(command[command.index("--output") + 1])
            said = {"verdict": "COMPARED", "requests_refused": 4, "weights": [{"agreement": 0.99999}]}
            report.write_text(json.dumps(said))
            self.assertEqual(command[-3:], ["neurons/validator.py", "--netuid", "4"])

        counts = iter((3, 5))
        with tempfile.TemporaryDirectory() as made:
            with mock.patch.object(trial, "transactions", lambda *_: next(counts)):
                with mock.patch.object(trial.subprocess, "run", ran):
                    found = trial.shadow("py", Path(made), ["--netuid", "4"], "5F", "ws://x", Path(made))
        self.assertEqual(found["part of the weight that is the same"], 1.0)
        self.assertEqual(found["transactions of the hotkey, by the chain, while the shadow ran"], 2)


class LogTests(unittest.TestCase):
    def test_who_was_answered(self) -> None:
        log = "\n".join(
            [
                line("<--", "5Val10", 200),
                line("-->", "5Val10", 100),
                line("-->", "5Val10", 100),
                line("-->", "5Val11", 403),
                line("<--", "5Val11", 200),
            ]
        )
        self.assertEqual(trial.answered(log, KEYS), ["val10"])
        self.assertEqual(trial.answered(log + "\n" + line("-->", "5Val11", 100), KEYS), ["val10", "val11"])
        self.assertEqual(trial.answered("", KEYS), [])

    def test_the_first_scores_by_name(self) -> None:
        uids = {"val10": 1, "val11": 2, "miner10": 3, "miner11": 4, "silent": 5}
        log = (
            "x | Updated moving avg scores: [0.  0.  0.  0.1 0.1 0. ]\n"
            "x | Updated moving avg scores: [0.   0.   0.\n 0.19000001 0.19 0.  ]\n"
            "x | Updated moving avg scores: [0.    0.    0.    0.271 0.271 0.   ]\n"
            "x | Updated moving avg scores: [0. 0. 0. 0.3439 0.3439 0.]\n"
        )
        right = trial.EXPECTED["first scores of the validator"]
        self.assertEqual(trial.scores(log, uids), right)
        self.assertEqual(trial.scores(log.partition("0.271")[0], uids), right[:2])
        # a score for somebody who was never asked is shown too
        self.assertEqual(
            trial.scores("Updated moving avg scores: [0. 0.5 0. 0. 0. 0.]", uids)[0]["val10"], 0.5
        )

    def test_errors_that_the_template_only_writes_down(self) -> None:
        self.assertEqual(trial.troubles("all fine\n"), [])
        log = "a |  ERROR  | b | Error during validation: no such thing\nb | msg - set_weights failed\n"
        self.assertEqual(len(trial.troubles(log)), 2)

    def test_why_it_ended(self) -> None:
        log = (
            "Traceback (most recent call last):\n  File\nAttributeError: module 'x' has no attribute 'y'\n\n"
        )
        self.assertEqual(trial.last_line(log), "AttributeError: module 'x' has no attribute 'y'")
        self.assertEqual(trial.last_line(""), "")


class ReportTests(unittest.TestCase):
    def test_a_good_trial(self) -> None:
        report = trial.to_dict(trial.judge(GOOD), ABOUT)
        self.assertEqual((report["verdict"], trial.exit_code(report)), ("THE SAME", 0))
        text = trial.to_markdown(report)
        for part in (
            "**Result: THE SAME.**",
            trial.COMMIT,
            "262",
            "+ import other as bt",
            "template/mock.py:10",
        ):
            self.assertIn(part, text)
        self.assertNotIn("## Logs", text)

    def test_it_says_what_it_is_not(self) -> None:
        text = " ".join(trial.to_markdown(trial.to_dict(trial.judge(GOOD), ABOUT)).split())
        self.assertIn("not a subnet that somebody operates", text)
        self.assertIn("does not start on bittensor 10.5.0 as it is", text)

    def test_a_bad_trial_does_not_pass_and_shows_both_sides_and_the_log(self) -> None:
        found = {**GOOD, "first scores of the validator": {"v10": [{"miner10": 0.1}], "v11": None}}
        report = trial.to_dict(trial.judge(found), {**ABOUT, "logs": {"val11": "the reason"}})
        self.assertEqual((report["verdict"], trial.exit_code(report)), ("NOT THE SAME", 1))
        text = trial.to_markdown(report)
        self.assertIn("the reason", text)
        self.assertIn("nothing came", text)

    def test_a_template_that_starts_as_it_is_would_make_the_text_wrong(self) -> None:
        for other in ("", "ImportError: something else"):
            report = trial.to_dict(trial.judge(GOOD), {**ABOUT, "as_it_is": other})
            self.assertEqual(trial.exit_code(report), 1)
            self.assertNotIn("does not start on bittensor 10.5.0 as it is", trial.to_markdown(report))


FAKE = """import pathlib, sys, time
folder, wallet = pathlib.Path.cwd().name, sys.argv[sys.argv.index("--wallet.name") + 1]
if folder == "as-it-is":
    import types
    types.ModuleType("bittensor").metagraph
print("Miner starting at block: 7")
if wallet.startswith("miner"):
    for key in ("5Val10", "5Val11"):
        print(f"x | axon     | --> | 9 B | Dummy | {key} | 1.2.3.4:5  | 100 | None")
else:
    for score in (0.1, 0.19, 0.271):
        print(f"x | Updated moving avg scores: [0. 0. 0. {score} {score} 0.]")
    print("x | set_weights on chain successfully!")
if wallet != "BROKEN":
    time.sleep(60)
"""


class WholeTrialTests(unittest.TestCase):
    """With scripts that only print what the template's miner and validator would."""

    def run_it(self, fake: str) -> tuple[dict, dict]:
        weights = [[3, 65535], [4, 65535]]
        chain = {
            "keys": KEYS,
            "uids": {name: number for number, name in enumerate(KEYS, 1)},
            "weights": {"v10": weights, "v11": weights},
            "axons": dict.fromkeys(
                ("v10", "v11"), {**trial.EXPECTED["address of the miner on the chain"], "port": 1, "block": 2}
            ),
        }
        reader = mock.Mock(return_value=mock.Mock(result=lambda _seconds: chain))
        pythons = dict.fromkeys(("v10", "v11"), sys.executable)
        with tempfile.TemporaryDirectory() as made:
            (Path(made) / "neurons").mkdir()
            for kind in ("miner", "validator"):
                (Path(made) / "neurons" / f"{kind}.py").write_text(fake)
            parts = {"Child": reader, "migrate": lambda *_: ABOUT["migration"]}
            parts |= {"transactions": lambda *_: 3, "shadow": lambda *_: dict(trial.SHADOW)}
            with mock.patch.multiple(trial, **parts):
                with contextlib.redirect_stderr(io.StringIO()):
                    return trial.trial(pythons, Path(made), Path(made), "ws://x")

    def test_all_goes_well(self) -> None:
        found, about = self.run_it(FAKE)
        report = trial.to_dict(trial.judge(found), {**ABOUT, **about})
        self.assertEqual([check for check in report["checks"] if check["status"] != "same"], [])
        self.assertEqual((trial.exit_code(report), report["logs"]), (0, {}))

    def test_a_miner_that_does_not_start_is_reported(self) -> None:
        found, about = self.run_it(
            FAKE.replace('print("Miner', 'wallet == "miner11" and sys.exit("no")\nprint("Miner')
        )
        report = trial.to_dict(trial.judge(found), {**ABOUT, **about})
        self.assertEqual({check["status"] for check in report["checks"]}, {"not compared"})
        self.assertEqual(trial.exit_code(report), 1)
        self.assertIn("no", report["logs"]["miner11"])

    def test_a_validator_that_ends_early_is_reported(self) -> None:
        found, about = self.run_it(FAKE.replace("BROKEN", "val11"))
        bad = [check["name"] for check in trial.judge(found) if check["status"] != "same"]
        self.assertEqual(bad, ["neurons that still run at the end"])


class GroundTests(unittest.TestCase):
    def test_only_the_pinned_commit_is_run(self) -> None:
        with tempfile.TemporaryDirectory() as made:
            for command in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
                who = ["-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false"]
                subprocess.run(["git", "-C", made, *who, *command], check=True)
            with self.assertRaisesRegex(SystemExit, trial.COMMIT):
                trial.check_commit(Path(made))
        self.assertIn(trial.COMMIT, WORKFLOW)
        self.assertIn(trial.REPOSITORY, WORKFLOW)

    def test_the_command_migrates_a_copy_and_keeps_every_other_line(self) -> None:
        with tempfile.TemporaryDirectory() as made:
            source, copy = Path(made, "source"), Path(made, "copy")
            for folder in (source, copy):
                (folder / "template").mkdir(parents=True)
                (folder / "template" / "__init__.py").write_text("")
                (folder / "template" / "base.py").write_text(
                    "import bittensor as bt\n\nbt.Subtensor().get_current_block()\n"
                )
            done = trial.migrate(source, copy)
            self.assertTrue((copy / "template" / "bittensor_v10.py").is_file())
        self.assertEqual(
            done["changes"],
            [
                "template/base.py: - import bittensor as bt",
                "template/base.py: + from . import bittensor_v10 as bt",
            ],
        )
        self.assertEqual((done["after"], done["files"], done["left"]), (0, 1, []))

    def test_options_differ_only_where_they_must(self) -> None:
        wallets, logs = Path("/w"), Path("/l")
        old, new = (trial.options("miner", name, 5000, "ws://x", wallets, logs) for name in ("a", "b"))
        self.assertEqual([pair for pair in zip(old, new) if pair[0] != pair[1]], [("a", "b")])
        self.assertIn("--neuron.axon_off", trial.options("validator", "a", 0, "ws://x", wallets, logs))

    def test_waiting_ends_with_what_there_is(self) -> None:
        text = "one 1\none 2\n"
        running = SimpleNamespace(text=lambda: text, process=SimpleNamespace(poll=lambda: None))
        self.assertTrue(trial.has(running, r"one \d", 2, 5))
        self.assertFalse(trial.has(running, r"one \d", 3, 0.1))
        ended = SimpleNamespace(text=lambda: text, process=SimpleNamespace(poll=lambda: 1))
        self.assertFalse(trial.has(ended, r"one \d", 3, 60))

    def test_the_job_that_runs_their_code_may_do_nothing(self) -> None:
        self.assertRegex(WORKFLOW, r"(?m)^permissions: \{\}$")
        theirs = WORKFLOW.partition("\n  trial:\n")[2]
        self.assertTrue(theirs)
        for word in ("permissions:", "secrets.", "GITHUB_TOKEN", "github.token"):
            self.assertNotIn(word, theirs)
        self.assertEqual(
            len(re.findall("actions/checkout", WORKFLOW)), WORKFLOW.count("persist-credentials: false")
        )
        self.assertIn("env -i", theirs)
        self.assertIn("unshare --pid", theirs)

    def test_without_an_interpreter_it_says_so(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
            trial.main(["somewhere"])
        self.assertIn("--v10-python", said.getvalue())

    def test_the_report_is_plain_json(self) -> None:
        json.dumps(trial.to_dict(trial.judge(GOOD), ABOUT))


class PublishedTests(unittest.TestCase):
    def test_the_published_report_is_about_this_adapter_and_went_well(self) -> None:
        folder = ROOT / "demo-reports"
        report = json.loads((folder / "template-trial.json").read_text(encoding="utf-8"))
        self.assertEqual(trial.exit_code(report), 0)
        self.assertEqual({c["name"]: c["expected"] for c in report["checks"]}, trial.EXPECTED)
        self.assertTrue(all(c["v10"] == c["v11"] == c["expected"] for c in report["checks"]))
        self.assertEqual(report["template"], {"repository": trial.REPOSITORY, "commit": trial.COMMIT})
        files = trial.proof.adapter.FILES
        self.assertEqual(report["adapter"], {name: trial.proof.adapter.sha256(name) for name in files})
        self.assertIn(trial.to_markdown(report), (folder / "template-trial.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
