"""migrate ai: the task loop, with a scripted model in place of a provider."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor.migrate import aifix
from auditor.migrate.aifix import AnswerError, _keeps_functionality, _task_change, build_prompt, parse_answer, run_ai
from auditor.migrate.llm import ProviderError, Reply, endpoint_from
from auditor.migrate.report import ai_to_json, ai_to_markdown
from auditor.migrate.tasks import Task, TaskList, build_tasks
from auditor.model import AuditError
from tests.test_migrate_cli import ROOT, cli, run
from tests.test_migrate_llm import FakeServer, anthropic_reply, openai_reply

APP = (
    "import bittensor as bt\n"
    "from bittensor.core.chain_data import NeuronInfo\n"
    "from bittensor.utils.balance import Balance\n"
    "\n"
    "\n"
    "def stake(subtensor: bt.Subtensor, netuid: int) -> int:\n"
    "    meta = subtensor.metagraph(netuid)\n"
    "    return meta.n.item()\n"
)
OLD_CALL = "subtensor.metagraph(netuid)"
NEW_CALL = "subtensor.subnets.metagraph(netuid)"
ENDPOINT = endpoint_from("openai", "scripted", base_url="http://127.0.0.1:9", key_env="SLRA_UNUSED", environ={})


def answer(*edits: tuple[str, str], summary: str = "done") -> str:
    return json.dumps({"edits": [{"old": old, "new": new} for old, new in edits], "summary": summary})


RIGHT_T3 = answer((OLD_CALL, NEW_CALL), summary="calls the metagraph through subnets")
WRONG_T3 = answer((OLD_CALL, "subtensor.subnets.metagraph(netuid, lite=False)"))
RIGHT_T1 = answer(("from bittensor.core.chain_data import NeuronInfo", "from bittensor import Neuron as NeuronInfo"))


class Script:
    """Answers in turn (the last one repeats); an answer is text, (text, stopped) or an exception."""

    def __init__(self, *answers, on_call=None):
        self.answers = list(answers)
        self.prompts: list[str] = []
        self.systems: list[str] = []
        self.on_call = on_call

    def __call__(self, endpoint, system, prompt):
        self.systems.append(system)
        self.prompts.append(prompt)
        if self.on_call is not None:
            self.on_call()
        item = self.answers[min(len(self.prompts), len(self.answers)) - 1]
        if isinstance(item, Exception):
            raise item
        text, stopped = item if isinstance(item, tuple) else (item, "end")
        return Reply(text, stopped, 200, "a" * 64, "b" * 64, len(prompt), len(text), 0.01, 1)


class AiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="slra-ai-test-"))
        self.root = self.tmp / "repo"
        self.root.mkdir()
        (self.root / "requirements.txt").write_text("bittensor==10.5.0\n")
        (self.root / "app.py").write_text(APP)
        self.baseline = self.tmp / "before"
        shutil.copytree(self.root, self.baseline)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_ai(self, script, **options):
        return run_ai(self.root, self.baseline, ENDPOINT, ask=script, **options)

    def outcome(self, result, task_id):
        return next(outcome for outcome in result.outcomes if outcome.id == task_id)

    def test_one_task_done(self):
        script = Script(RIGHT_T3)
        result = self.run_ai(script, tasks=["T3"])
        t3 = self.outcome(result, "T3")
        self.assertEqual((t3.outcome, t3.attempts, t3.kind), ("done", 1, "B-SUBTENSOR"))
        self.assertEqual(t3.summary, "calls the metagraph through subnets")
        self.assertEqual((self.root / "app.py").read_text(), APP)  # a dry run writes nothing
        self.assertFalse(result.written)
        self.assertIn("+    meta = subtensor.subnets.metagraph(netuid)", result.diff())
        self.assertEqual([path for path, _before, _after in result.changed], ["app.py"])
        self.assertNotIn("B-SUBTENSOR", [task.kind for task in result.left.tasks])
        self.assertEqual(result.exit_code, 1)  # other tasks are left
        self.assertEqual(len(result.calls), 1)
        self.assertEqual((result.calls[0].task, result.calls[0].outcome), ("T3", "accepted"))
        prompt = script.prompts[0]
        for text in ("T3", "B-SUBTENSOR", "app.py", "line 7", "    meta = subtensor.metagraph(netuid)",
                     "bittensor.Subtensor.subnets.metagraph", "keep-functionality"):
            self.assertIn(text, prompt)
        self.assertIn('"edits"', script.systems[0])
        self.assertEqual(result.target, str(self.root))
        self.assertEqual((result.api, result.host, result.model), ("openai", "127.0.0.1:9", "scripted"))

    def test_rejected_then_accepted(self):
        script = Script(WRONG_T3, RIGHT_T3)
        result = self.run_ai(script, tasks=["T3"])
        t3 = self.outcome(result, "T3")
        self.assertEqual((t3.outcome, t3.attempts), ("done", 2))
        self.assertIn(WRONG_T3, script.prompts[1])
        self.assertIn("app.py:7", script.prompts[1])
        self.assertIn("lite", script.prompts[1])
        self.assertEqual([call.outcome for call in result.calls], ["rejected", "accepted"])

    def test_failed_task_leaves_the_file_as_it_was(self):
        script = Script(WRONG_T3)
        result = self.run_ai(script, tasks=["T3"])
        t3 = self.outcome(result, "T3")
        self.assertEqual((t3.outcome, t3.attempts), ("failed", 3))
        self.assertIn("app.py:7", t3.reason)
        self.assertEqual(result.changed, ())
        self.assertEqual(result.diff(), "")
        self.assertEqual(len(script.prompts), 3)
        self.assertIn("B-SUBTENSOR", [task.kind for task in result.left.tasks])

    def test_edit_must_match_exactly_once(self):
        script = Script(answer(("\tmeta = " + OLD_CALL, "\tmeta = " + NEW_CALL)), answer(("netuid", "uid")), RIGHT_T3)
        result = self.run_ai(script, tasks=["T3"])
        self.assertEqual(self.outcome(result, "T3").outcome, "done")
        self.assertIn("edit 1", script.prompts[1])
        self.assertIn("0 times", script.prompts[1])
        self.assertIn("2 times", script.prompts[2])

    def test_deleting_the_code_is_not_a_fix(self):
        whole = APP[APP.index("def stake"):]
        script = Script(
            answer((whole, "")),  # the function goes
            answer(("    meta = " + OLD_CALL + "\n", "")),  # the line goes
            answer(("    meta = " + OLD_CALL, "    pass  # " + NEW_CALL)),  # the line becomes nothing
            answer(("def stake(", "def stake_v11("), (OLD_CALL, NEW_CALL)),  # the function is renamed
        )
        result = self.run_ai(script, tasks=["T3"], max_tries=4)
        t3 = self.outcome(result, "T3")
        self.assertEqual((t3.outcome, t3.attempts), ("failed", 4))
        for prompt in script.prompts[1:]:
            self.assertIn("keep-functionality", prompt)
        self.assertIn("stake", t3.reason)
        self.assertEqual(result.changed, ())

    def test_deleting_a_line_beside_the_anchor_is_not_a_fix(self):
        head = "def stake(subtensor: bt.Subtensor, netuid: int) -> int:\n"
        script = Script(
            answer((head + "    meta = " + OLD_CALL + "\n", head)),  # anchored on the line above
            answer(("    meta = " + OLD_CALL + "\n    return meta.n.item()\n", "    return meta.n.item()\n")),  # below
            RIGHT_T3,
        )
        result = self.run_ai(script, tasks=["T3"])
        t3 = self.outcome(result, "T3")
        self.assertEqual((t3.outcome, t3.attempts), ("done", 3))
        for prompt in script.prompts[1:]:
            self.assertIn("keep-functionality", prompt)
            self.assertIn("app.py:7", prompt)

    def test_a_stub_in_place_of_the_call_is_not_a_fix(self):
        stub = answer(("    meta = " + OLD_CALL + "\n    return meta.n.item()", "    return 0"))
        script = Script(stub, RIGHT_T3)
        result = self.run_ai(script, tasks=["T3"])
        t3 = self.outcome(result, "T3")
        self.assertEqual((t3.outcome, t3.attempts), ("done", 2))
        self.assertIn("keep-functionality", script.prompts[1])
        self.assertIn("`metagraph`", script.prompts[1])

    def test_a_requirement_goes_only_when_the_task_says_so(self):
        pins = "bittensor==10.5.0\nbittensor-wallet==2.0.0\nnumpy\n"
        for root in (self.root, self.baseline):
            (root / "requirements.txt").write_text(pins, newline="\n")
        both = answer(("bittensor==10.5.0\nbittensor-wallet==2.0.0\n", ""))  # the pin goes with it
        own = answer(("bittensor-wallet==2.0.0\n", ""))
        script = Script(both, own)
        result = self.run_ai(script, tasks=["T6"])
        t6 = self.outcome(result, "T6")
        self.assertEqual((t6.kind, t6.outcome, t6.attempts), ("B-DEP-SUPERSEDED", "done", 2))
        self.assertIn("keep-functionality", script.prompts[1])
        self.assertIn("requirements.txt:1", script.prompts[1])
        changed = dict((path, after) for path, _before, after in result.changed)
        self.assertEqual(changed["requirements.txt"], b"bittensor==10.5.0\nnumpy\n")

    def test_a_change_that_leaves_the_task_is_rejected(self):
        script = Script(
            answer(("    meta = " + OLD_CALL, "    meta = " + OLD_CALL + "  # v11")),  # its line changes, it stays
            answer(("import bittensor as bt", "import bittensor as bt  # v11")),  # another line changes
            RIGHT_T3,
        )
        result = self.run_ai(script, tasks=["T3"])
        self.assertEqual((self.outcome(result, "T3").outcome, self.outcome(result, "T3").attempts), ("done", 3))
        self.assertIn("still listed", script.prompts[1])
        self.assertIn("still listed", script.prompts[2])

    def test_fixing_another_line_of_the_same_kind_is_rejected(self):
        extra = "\n\ndef size(subtensor: bt.Subtensor, netuid: int):\n    return subtensor.metagraph(netuid + 1)\n"
        for root in (self.root, self.baseline):
            (root / "app.py").write_text(APP + extra)
        other = answer(("subtensor.metagraph(netuid + 1)", "subtensor.subnets.metagraph(netuid + 1)"))
        script = Script(other, RIGHT_T3)
        result = self.run_ai(script, tasks=["T3"])
        t3 = self.outcome(result, "T3")
        self.assertEqual((t3.line, t3.kind, t3.outcome, t3.attempts), (7, "B-SUBTENSOR", "done", 2))
        self.assertIn("still listed", script.prompts[1])

    TWIN = "\n\ndef stake2(subtensor: bt.Subtensor, netuid: int) -> int:\n    meta = subtensor.metagraph(netuid)\n" \
           "    return meta.n.item()\n"  # T5 and T6 repeat T3 and T4 on lines 12 and 13

    def test_a_task_on_the_second_of_two_identical_lines_is_that_line(self):
        for root in (self.root, self.baseline):
            (root / "app.py").write_text(APP + self.TWIN, newline="\n")
        first = answer(("-> int:\n    meta = " + OLD_CALL + "\n    return meta.n.item()\n\n",
                        "-> int:\n    meta = " + NEW_CALL + "\n    return meta.n.item()\n\n"))
        second = answer(("def stake2(subtensor: bt.Subtensor, netuid: int) -> int:\n    meta = " + OLD_CALL,
                         "def stake2(subtensor: bt.Subtensor, netuid: int) -> int:\n    meta = " + NEW_CALL))
        script = Script(first, second)
        result = self.run_ai(script, tasks=["T5"])
        t5 = self.outcome(result, "T5")
        self.assertEqual((t5.line, t5.outcome, t5.attempts), (12, "done", 2))
        self.assertIn("Place: app.py line 12", script.prompts[0])
        self.assertIn("still listed", script.prompts[1])
        after = dict((path, after) for path, _before, after in result.changed)["app.py"].decode()
        self.assertEqual(after.count(OLD_CALL), 1)
        self.assertIn("def stake(subtensor: bt.Subtensor, netuid: int) -> int:\n    meta = " + OLD_CALL, after)

    def test_a_twin_left_failed_does_not_make_the_other_done_earlier(self):
        for root in (self.root, self.baseline):
            (root / "app.py").write_text(APP + self.TWIN)
        t4 = answer(("    return meta.n.item()\n\n\ndef stake2(subtensor: bt.Subtensor, netuid: int) -> int:\n"
                     "    meta = " + OLD_CALL + "\n",
                     "    return meta.num_uids.item()\n\n\ndef stake2(subtensor: bt.Subtensor, netuid: int) -> int:\n"
                     "    meta = " + OLD_CALL + "  # ported\n"))  # T4, and a comment on T5's line
        t5 = answer(("    meta = " + OLD_CALL + "  # ported", "    meta = " + NEW_CALL + "  # ported"))
        script = Script(WRONG_T3, WRONG_T3, WRONG_T3, t4, t5)
        result = self.run_ai(script, tasks=["T3", "T4", "T5"])
        self.assertEqual([(o.id, o.outcome) for o in result.outcomes], [("T3", "failed"), ("T4", "done"), ("T5", "done")])
        self.assertEqual(len(script.prompts), 5)
        self.assertIn("Place: app.py line 12", script.prompts[4])

    def test_the_prompt_keeps_the_id_the_user_selected(self):
        script = Script(RIGHT_T1, RIGHT_T3)
        result = self.run_ai(script, tasks=["T1", "T3"])  # once T1 is done the list renumbers T3 as T2
        self.assertEqual([(o.id, o.outcome) for o in result.outcomes], [("T1", "done"), ("T3", "done")])
        self.assertIn("Task T3:", script.prompts[1])
        self.assertNotIn("Task T2:", script.prompts[1])

    def test_done_earlier(self):
        script = Script(answer((OLD_CALL, NEW_CALL), ("meta.n.item()", "meta.num_uids.item()")))
        result = self.run_ai(script, tasks=["T3", "T4"])
        self.assertEqual([(o.id, o.outcome) for o in result.outcomes], [("T3", "done"), ("T4", "done-earlier")])
        self.assertEqual(len(script.prompts), 1)

    def test_key_material_is_not_sent(self):
        seed = "ab" * 32
        (self.root / "app.py").write_text(APP + f'SEED = "{seed}"\n')
        script = Script(RIGHT_T3)
        result = self.run_ai(script, tasks=["T3"])
        t3 = self.outcome(result, "T3")
        self.assertEqual(t3.outcome, "skipped")
        self.assertIn("key", t3.reason)
        self.assertNotIn(seed, t3.reason)
        self.assertEqual(script.prompts, [])

    def test_a_token_in_the_requirements_is_not_sent(self):
        token = "pypi" + "-AgEIcHlwaS5vcmc" + "Q1x2y3z4" * 8  # built at run time: no literal token in the file
        pins = f"--extra-index-url https://__token__:{token}@pypi.example.invalid/simple\nbittensor==10.5.0\n" \
               "bittensor-wallet==2.0.0\n"
        for root in (self.root, self.baseline):
            (root / "requirements.txt").write_text(pins)
        superseded = next(task.id for task in build_tasks(self.root, baseline=self.baseline).tasks
                          if task.kind == "B-DEP-SUPERSEDED")
        script = Script(answer(("bittensor-wallet==2.0.0\n", "")))
        result = self.run_ai(script, tasks=[superseded])
        skipped = self.outcome(result, superseded)
        self.assertEqual(skipped.outcome, "skipped")
        self.assertIn("key-shaped", skipped.reason)
        self.assertNotIn(token, skipped.reason)
        self.assertEqual(script.prompts, [])

    def test_tasks_migrate_apply_makes_are_not_sent(self):
        script = Script(answer(("bittensor==10.5.0", "bittensor>=11.1,<12")))
        result = self.run_ai(script, tasks=["T5"])
        t5 = self.outcome(result, "T5")
        self.assertEqual((t5.kind, t5.outcome), ("A-DEP-PIN", "skipped"))
        self.assertIn("migrate apply", t5.reason)
        self.assertEqual(script.prompts, [])

    def test_unreadable_files_are_skipped(self):
        for data, reason in ((APP.encode() + b"# caf\xe9\n", "UTF-8"), (APP.encode() + b"x = 1\ry = 2\n", "line break")):
            with self.subTest(reason=reason):
                (self.root / "app.py").write_bytes(data)
                script = Script(RIGHT_T3)
                result = self.run_ai(script, tasks=["T3"])
                t3 = self.outcome(result, "T3")
                self.assertEqual(t3.outcome, "skipped")
                self.assertIn(reason, t3.reason)
                self.assertEqual(script.prompts, [])

    def test_refusal_and_empty_edits_stop_the_task(self):
        script = Script(("I can't help with that.", "refusal"))
        result = self.run_ai(script, tasks=["T3"])
        t3 = self.outcome(result, "T3")
        self.assertEqual((t3.outcome, t3.attempts), ("failed", 1))
        self.assertIn("declined", t3.reason)
        self.assertEqual(len(script.prompts), 1)

        script = Script(answer(summary="needs the validator"))
        result = self.run_ai(script, tasks=["T3"])
        t3 = self.outcome(result, "T3")
        self.assertEqual((t3.outcome, t3.attempts), ("failed", 1))
        self.assertIn("needs the validator", t3.reason)
        self.assertEqual(len(script.prompts), 1)

    def test_cut_off_answer_is_retried(self):
        script = Script(('{"edits": [{"old": "subt', "length"), RIGHT_T3)
        result = self.run_ai(script, tasks=["T3"])
        self.assertEqual((self.outcome(result, "T3").outcome, self.outcome(result, "T3").attempts), ("done", 2))
        self.assertIn("cut off", script.prompts[1])

    def test_call_limit(self):
        script = Script(RIGHT_T1)
        result = self.run_ai(script, tasks=["T1", "T2"], max_calls=1)
        self.assertEqual([(o.id, o.outcome) for o in result.outcomes], [("T1", "done"), ("T2", "not-attempted")])
        self.assertIn("1 call", self.outcome(result, "T2").reason)
        self.assertEqual(len(script.prompts), 1)

    def test_check_phase_excluded_by_default_and_unknown_ids_refused(self):
        extra = "\n\ndef dyn(name):\n    return getattr(bt, name)\n"
        for root in (self.root, self.baseline):
            (root / "app.py").write_text(APP + extra)
        script = Script(answer(summary="cannot"))
        result = self.run_ai(script)
        self.assertTrue(result.outcomes)
        self.assertNotIn("check", [outcome.phase for outcome in result.outcomes])
        result = self.run_ai(Script(answer(summary="cannot")), phases=["check"])
        self.assertEqual([outcome.kind for outcome in result.outcomes], ["U-DYNAMIC"])
        with self.assertRaises(AuditError) as caught:
            self.run_ai(Script(RIGHT_T3), tasks=["T99"])
        self.assertIn("T99", str(caught.exception))
        with self.assertRaises(AuditError) as caught:
            self.run_ai(Script(RIGHT_T3), phases=["nope"])
        self.assertIn("nope", str(caught.exception))

    def test_before_steps_refuse(self):
        (self.root / "app.py").write_text(APP + 'bt.logging.info("x")\n')
        script = Script(RIGHT_T3)
        with self.assertRaises(AuditError) as caught:
            self.run_ai(script)
        self.assertIn("apply", str(caught.exception))
        self.assertEqual(script.prompts, [])

    def test_crlf_file_keeps_its_line_breaks(self):
        for root in (self.root, self.baseline):
            (root / "app.py").write_bytes(APP.replace("\n", "\r\n").encode())
        script = Script(RIGHT_T3)
        result = self.run_ai(script, tasks=["T3"], write=True, force=True)
        self.assertEqual(self.outcome(result, "T3").outcome, "done")
        self.assertNotIn("\r", script.prompts[0])
        data = (self.root / "app.py").read_bytes()
        self.assertIn(NEW_CALL.encode(), data)
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        self.assertEqual(data, APP.replace(OLD_CALL, NEW_CALL).replace("\n", "\r\n").encode())

    def test_provider_error_keeps_accepted_changes(self):
        script = Script(RIGHT_T1, ProviderError("HTTP 503 overloaded_error: x", 503))
        result = self.run_ai(script, tasks=["T1", "T3"])
        self.assertEqual(result.stopped, "HTTP 503 overloaded_error: x")
        self.assertEqual(result.exit_code, 3)
        self.assertEqual([(o.id, o.outcome) for o in result.outcomes], [("T1", "done"), ("T3", "not-attempted")])
        self.assertEqual([path for path, _before, _after in result.changed], ["app.py"])
        self.assertIn("+from bittensor import Neuron as NeuronInfo", result.diff())
        self.assertEqual(result.calls[-1].outcome, "provider-error")

    def test_write_writes_only_at_the_end_and_only_changed_files(self):
        seen = []
        script = Script(RIGHT_T1, RIGHT_T3, on_call=lambda: seen.append((self.root / "app.py").read_text()))
        pins = (self.root / "requirements.txt").stat()
        result = self.run_ai(script, tasks=["T1", "T3"], write=True, force=True)
        self.assertTrue(result.written)
        self.assertEqual(seen, [APP, APP])  # nothing written while the model works
        self.assertEqual(
            (self.root / "app.py").read_text(),
            APP.replace(OLD_CALL, NEW_CALL).replace(
                "from bittensor.core.chain_data import NeuronInfo", "from bittensor import Neuron as NeuronInfo"),
        )
        after = (self.root / "requirements.txt").stat()
        self.assertEqual((after.st_mtime_ns, after.st_ino), (pins.st_mtime_ns, pins.st_ino))

    def test_write_needs_a_clean_git_tree_before_any_call(self):
        script = Script(RIGHT_T3)
        with self.assertRaises(AuditError) as caught:
            self.run_ai(script, tasks=["T3"], write=True)
        self.assertIn("git", str(caught.exception))
        self.assertEqual(script.prompts, [])

    def test_original_changed_meanwhile_is_not_overwritten(self):
        edited = APP + "# edited by hand meanwhile\n"
        script = Script(RIGHT_T3, on_call=lambda: (self.root / "app.py").write_text(edited))
        result = self.run_ai(script, tasks=["T3"], write=True, force=True)
        self.assertEqual((self.root / "app.py").read_text(), edited)
        self.assertFalse(result.written)
        self.assertIn("app.py changed while migrate ai ran", result.write_error)
        self.assertEqual(result.exit_code, 3)
        self.assertEqual(self.outcome(result, "T3").outcome, "done")  # the paid work is kept in the result
        self.assertIn("+    meta = subtensor.subnets.metagraph(netuid)", result.diff())
        report = ai_to_markdown(result)
        self.assertIn("nothing was written", report)
        self.assertIn("+    meta = subtensor.subnets.metagraph(netuid)", report)
        self.assertIn("app.py changed while migrate ai ran", json.loads(ai_to_json(result))["write_error"])

    def test_write_skips_a_file_git_does_not_track_before_any_call(self):
        extra = "import bittensor as bt\n\n\ndef size(subtensor, netuid):\n    return subtensor.metagraph(netuid)\n"
        for root in (self.root, self.baseline):
            (root / "extra.py").write_text(extra)
        (self.root / ".gitignore").write_text("extra.py\n")
        subprocess.run([*GIT, "init", "-q", str(self.root)], check=True)
        subprocess.run([*GIT, "-C", str(self.root), "add", "-A"], check=True)
        subprocess.run([*GIT, "-C", str(self.root), "commit", "-qm", "v10"], check=True)
        ignored = next(task.id for task in build_tasks(self.root, baseline=self.baseline).tasks
                       if task.path == "extra.py")
        script = Script(RIGHT_T3)
        result = self.run_ai(script, tasks=["T3", ignored], write=True)
        skipped = self.outcome(result, ignored)
        self.assertEqual(skipped.outcome, "skipped")
        self.assertIn("not tracked by git", skipped.reason)
        self.assertEqual(len(script.prompts), 1)
        self.assertNotIn("def size", script.prompts[0])
        self.assertTrue(result.written)
        self.assertIsNone(result.write_error)
        self.assertIn(NEW_CALL, (self.root / "app.py").read_text())
        self.assertEqual((self.root / "extra.py").read_text(), extra)

    def test_a_symlink_is_not_edited(self):
        outside = self.tmp / "outside.py"
        outside.write_text(APP)
        (self.root / "app.py").unlink()
        (self.root / "app.py").symlink_to(outside)
        script = Script(RIGHT_T3)
        result = self.run_ai(script, write=True, force=True)  # the scan does not follow the link
        self.assertNotIn("app.py", [outcome.path for outcome in result.outcomes])
        self.assertFalse(any("stake" in prompt for prompt in script.prompts))
        self.assertEqual(outside.read_text(), APP)
        self.assertTrue((self.root / "app.py").is_symlink())


GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
TEST_KEY = "INVALID-TEST-ONLY-NOT-A-CREDENTIAL"


@mock.patch("auditor.migrate.llm._sleep", lambda seconds: None)
class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="slra-ai-cli-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "repo"
        self.root.mkdir()
        (self.root / "requirements.txt").write_text("bittensor==10.5.0\n")
        (self.root / "app.py").write_text(APP)
        self.baseline = self.tmp / "before"
        shutil.copytree(self.root, self.baseline)

    def args(self, *more, api="openai", base=None):
        return ["migrate", "ai", str(self.root), "--baseline", str(self.baseline), "--api", api,
                "--model", "test-model", *(["--base-url", base] if base else []), *more]

    def test_cli_dry_run_through_an_openai_compatible_server(self):
        with FakeServer(openai_reply(RIGHT_T3)) as server:
            result = run(self.args("--task", "T3", base=server.url + "/v1"))
        self.assertEqual(result.code, 1, result.err)
        self.assertIn("# Bittensor 11 migration: AI direct mode", result.out)
        self.assertIn("**Result: 1 of 1 tasks done**", result.out)
        self.assertIn("dry run: nothing was written (pass --write)", result.out)
        self.assertIn("+    meta = subtensor.subnets.metagraph(netuid)", result.out)
        self.assertIn("## Calls", result.out)
        self.assertIn("python3 -m auditor migrate tasks", result.out)
        self.assertEqual((self.root / "app.py").read_text(), APP)
        self.assertEqual(server.requests[0]["path"], "/v1/chat/completions")
        self.assertEqual(server.requests[0]["body"]["model"], "test-model")

    def test_cli_diff_file_holds_the_exact_patch(self):
        patch_file = self.tmp / "ai.patch"
        with FakeServer(openai_reply(RIGHT_T3)) as server:
            result = run(self.args("--task", "T3", "--diff", str(patch_file), base=server.url))
        self.assertEqual(result.code, 1, result.err)
        self.assertIn(f"Exact patch written to {patch_file}", result.out)
        self.assertIn("+    meta = subtensor.subnets.metagraph(netuid)", patch_file.read_text())
        done = subprocess.run(["git", "apply", "--check", "--directory", "", str(patch_file)], cwd=self.root,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_cli_json_has_no_code_and_no_key(self):
        with mock.patch.dict(os.environ, {"SLRA_TEST_KEY": TEST_KEY}), FakeServer(anthropic_reply(RIGHT_T3)) as server:
            result = run(self.args("--task", "T3", "--api-key-env", "SLRA_TEST_KEY", "--json", api="anthropic",
                                   base=server.url))
        self.assertEqual(result.code, 1, result.err)
        data = json.loads(result.out)
        self.assertEqual(data["schema"], "slra-migrate-ai/1")
        self.assertEqual(data["tasks"][0]["outcome"], "done")
        self.assertEqual((data["api"], data["model"], data["written"], data["stopped"]),
                         ("anthropic", "test-model", False, None))
        self.assertEqual(data["changed_files"], ["app.py"])
        self.assertEqual(data["left"], 4)  # T1, T2, T4, T5
        self.assertIn("migrate verify", data["acceptance"])
        self.assertEqual(data["calls"][0]["outcome"], "accepted")
        self.assertNotIn(TEST_KEY, result.out)
        self.assertNotIn("subtensor.subnets", result.out)
        self.assertEqual(server.requests[0]["headers"]["x-api-key"], TEST_KEY)

    def test_input_errors_exit_3(self):
        base = ["migrate", "ai", str(self.root), "--baseline", str(self.baseline), "--api", "openai"]
        cases = (
            base,  # no --model
            ["migrate", "ai", str(self.root), "--api", "openai", "--model", "m"],  # no --baseline
            ["migrate", "ai", str(self.root), "--baseline", str(self.baseline), "--model", "m"],  # no --api
            ["migrate", "ai", "https://github.com/example/demo", "--baseline", str(self.baseline), "--api", "openai",
             "--model", "m"],
            [*base, "--model", "m", "--force"],
            [*base, "--model", "m", "--api-key-env", "A B"],
            [*base, "--model", "m", "--max-tries", "0"],
            [*base, "--model", "m", "--max-tries", "11"],
            [*base, "--model", "m", "--max-calls", "0"],
            [*base, "--model", "m", "--base-url", "http://example.com"],
            ["migrate", "ai", str(self.root), "--baseline", str(self.tmp / "missing"), "--api", "openai",
             "--model", "m"],
        )
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": TEST_KEY}):
            for argv in cases:
                with self.subTest(argv=argv[2:]):
                    result = run(argv)
                    self.assertEqual((result.code, result.out), (3, ""))
                    self.assertTrue(result.err.startswith("error: "), result.err)
                    self.assertNotIn(TEST_KEY, result.err)
        result = run(["migrate", "ai", "https://github.com/example/demo", "--baseline", str(self.baseline),
                      "--api", "openai", "--model", "m"])
        self.assertIn("ai needs a local path", result.err)

    def test_write_refuses_a_dirty_tree_before_calling(self):
        subprocess.run([*GIT, "init", "-q", str(self.root)], check=True)
        subprocess.run([*GIT, "-C", str(self.root), "add", "-A"], check=True)
        subprocess.run([*GIT, "-C", str(self.root), "commit", "-qm", "v10"], check=True)
        (self.root / "notes.txt").write_text("untracked\n")
        with FakeServer(openai_reply(RIGHT_T3)) as server:
            result = run(self.args("--task", "T3", "--write", base=server.url))
        self.assertEqual((result.code, result.out), (3, ""))
        self.assertIn("uncommitted or untracked", result.err)
        self.assertEqual(server.requests, [])
        (self.root / "notes.txt").unlink()
        with FakeServer(openai_reply(RIGHT_T3)) as server:
            result = run(self.args("--task", "T3", "--write", base=server.url))
        self.assertEqual(result.code, 1, result.err)
        self.assertIn(NEW_CALL, (self.root / "app.py").read_text())
        self.assertIn("written", result.out)

    def test_refusal_to_write_at_the_end_exits_3_with_report_and_diff(self):
        patch_file = self.tmp / "ai.patch"
        edited = APP + "# edited by hand meanwhile\n"

        def scripted(*args, **options):
            script = Script(RIGHT_T3, on_call=lambda: (self.root / "app.py").write_text(edited))
            return aifix.run_ai(*args, **options, ask=script)

        with mock.patch("auditor.migrate.command.run_ai", scripted):
            result = run(self.args("--task", "T3", "--write", "--force", "--diff", str(patch_file),
                                   base="http://127.0.0.1:9"))
        self.assertEqual(result.code, 3)
        self.assertIn("**Result: 1 of 1 tasks done**", result.out)
        self.assertIn("nothing was written", result.out)
        self.assertIn("error: app.py changed while migrate ai ran", result.err)
        self.assertIn("+    meta = subtensor.subnets.metagraph(netuid)", patch_file.read_text())
        self.assertEqual((self.root / "app.py").read_text(), edited)

    def test_provider_error_exits_3_with_report(self):
        failure = (500, {"Content-Type": "application/json"},
                   {"type": "error", "error": {"type": "api_error", "message": "boom"}})
        with FakeServer(failure) as server:
            result = run(self.args("--task", "T3", "--task", "T4", base=server.url))
        self.assertEqual(result.code, 3)
        self.assertIn("# Bittensor 11 migration: AI direct mode", result.out)
        self.assertIn("not-attempted", result.out)
        self.assertIn("error:", result.err)
        self.assertIn("500", result.err)
        self.assertEqual(len(server.requests), 3)  # one call, retried twice, then the run stops

    def test_help_lists_ai(self):
        done = cli(["migrate", "-h"], ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ai", done.stdout.split("COMMAND", 1)[1])
        done = cli(["migrate", "ai", "--help"], ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        for text in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "dry run", "--api-key-env", "--baseline"):
            self.assertIn(text, " ".join(done.stdout.split()))


class TaskChangeTests(unittest.TestCase):
    def test_added_tasks_are_named(self):
        def task(kind, path, line, snippet):
            return Task(id="", phase="retire", kind=kind, path=path, line=line, snippet=snippet, change="", action="")

        def listed(*tasks):
            return TaskList("t", "b", tasks, (), "verify", False, "10.5.0", "11.3.16")

        done = task("B-SUBTENSOR", "app.py", 7, "meta = subtensor.metagraph(netuid)")
        other = task("retire-class", "protocol.py", 3, "class Dummy(bt.Synapse):")
        before = listed(done, other)
        self.assertEqual(_task_change(done, before, listed(other), (7, 7)), [])
        reasons = _task_change(done, before, listed(other, task("retire-class", "protocol.py", 9, "class Two(bt.Synapse):")),
                               (7, 7))
        self.assertEqual(reasons, ["the change adds tasks: retire-class at protocol.py:9"])
        self.assertIn("still listed", _task_change(done, before, before, (7, 7))[0])
        moved = task("B-SUBTENSOR", "app.py", 9, "meta = subtensor.metagraph(netuid)")  # a twin on another line
        self.assertIn("still listed", _task_change(done, listed(done, moved), listed(done), (7, 7))[0])


class KeepFunctionalityTests(unittest.TestCase):
    TASK = Task(id="T1", phase="chain", kind="B-SIGNATURE", path="app.py", line=2, snippet="", change="", action="",
                target="bittensor.Wallet", tier="B")
    BEFORE = (
        "import os  # paths\n"
        "wallet = bt.Wallet(\n"
        "    name,\n"
        "    lite=False,\n"
        ")\n"
        "print(wallet)\n"
    )

    def check(self, after):
        return _keeps_functionality(self.TASK, "app.py", self.BEFORE, after)

    def test_what_a_port_may_drop(self):
        self.assertEqual(self.check(self.BEFORE.replace("    lite=False,\n", "")), [])  # part of a call
        self.assertEqual(self.check(self.BEFORE.replace("  # paths", "")), [])  # a comment
        self.assertEqual(self.check(self.BEFORE.replace("import os  # paths\n", "")), [])  # an import

    def test_what_it_may_not(self):
        reasons = self.check(self.BEFORE.replace("print(wallet)\n", ""))
        self.assertEqual(len(reasons), 1)
        self.assertIn("app.py:6 is removed", reasons[0])
        reasons = self.check(self.BEFORE.replace("bt.Wallet(", "dict("))
        self.assertIn("`Wallet`", reasons[0])


class AnswerTests(unittest.TestCase):
    def test_answer_forms(self):
        bare = answer(("a", "b"), summary="s")
        self.assertEqual(parse_answer(bare), ([("a", "b")], "s"))
        self.assertEqual(parse_answer(f"```json\n{bare}\n```"), ([("a", "b")], "s"))
        self.assertEqual(parse_answer(f"Here it is:\n{bare}\nThat is all."), ([("a", "b")], "s"))
        self.assertEqual(parse_answer('{"edits": []}'), ([], ""))

    def test_bad_answers(self):
        for text in ("no json here", "[1, 2]", '{"edits": "x"}', '{"edits": [{"old": "a"}]}',
                     '{"edits": [{"old": 1, "new": "b"}]}'):
            with self.subTest(text=text), self.assertRaises(AnswerError):
                parse_answer(text)

    def test_file_fence_is_longer_than_any_backtick_run(self):
        task = Task(id="T1", phase="chain", kind="B-SUBTENSOR", path="app.py", line=1, snippet="x", change="c",
                    action="a")
        prompt = build_prompt(task, [("rule", "text")], "app.py", "doc = '````'\n", [], None)
        self.assertIn("`````", prompt)
        self.assertNotIn("``````", prompt)


if __name__ == "__main__":
    unittest.main()
