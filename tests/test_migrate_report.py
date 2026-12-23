"""Tests for migration scan reports (auditor.migrate.report)."""

from __future__ import annotations

import json
import unittest

from auditor.invocation import quoted
from auditor.migrate.adapted import AdapterUse
from auditor.migrate.deps import DependencyPin
from auditor.migrate.report import NOTICE, SCHEMA, to_dict, to_json, to_markdown
from auditor.migrate.scan import Finding, ScanResult
from auditor.migrate.sdkindex import PINNED
from auditor.model import Evidence


def finding(rule: str, tier: str, path: str, line: int, **extra: object) -> Finding:
    fields: dict = {
        "rule": rule, "tier": tier, "path": path, "line": line, "col": 0, "end_line": line,
        "end_col": 1, "code": "x", "message": "m", "suggestion": "y", "confidence": "certain",
        "in_tests": False,
    }
    fields.update(extra)
    return Finding(**fields)


def result(findings: list[Finding], **extra: object) -> ScanResult:
    fields: dict = {
        "target": "repo", "sdk_from": "10.5.0", "sdk_to": "11.3.16", "files_scanned": 4,
        "findings": tuple(findings), "unparseable": (), "skipped": (), "dependencies": (),
    }
    fields.update(extra)
    return ScanResult(**fields)


MIXED = result(
    [
        finding("A-LOG-CALL", "A", "a.py", 2, code='bt.logging.info("hi")', suggestion='logger.info("hi")'),
        finding("A-LOG-CALL", "A", "a.py", 3),
        finding("A-BLOCK", "A", "b.py", 7),
        finding("B-SUBTENSOR", "B", "b.py", 9, message="Subtensor.set_weights is gone."),
        finding("C-NEURON", "C", "c.py", 1),
    ],
    dependencies=(DependencyPin("requirements.txt", 1, "bittensor==10.5.0", "==10.5.0", True, False),),
    unparseable=(Evidence("bad.py", 1, "cannot parse: invalid syntax"),),
    skipped=("vendor/bittensor",),
)


class ReportTests(unittest.TestCase):
    def test_what_next_names_both_ways_to_11(self) -> None:
        text = to_markdown(result([finding("C-NEURON", "C", "c.py", 1)], target="my subnet"))
        section = text[text.index("## What next"):]
        subnet = quoted("my subnet")
        self.assertIn(f"`python3 -m auditor migrate apply {subnet} --adapter`", section)
        self.assertIn(f"`python3 -m auditor migrate apply {subnet} --scaffold`", section)
        self.assertIn(f"`python3 -m auditor migrate tasks {subnet}`", section)

    def test_what_next_is_the_task_list_once_the_adapter_is_there(self) -> None:
        use = AdapterUse(("bittensor_v10.py",), ("a.py",), (), ())
        text = to_markdown(result([finding("B-WALLET", "B", "a.py", 1)], adapter=use))
        self.assertIn("`python3 -m auditor migrate tasks repo`", text[text.index("## What next"):])
        self.assertNotIn("--scaffold", text)

    def test_what_next_needs_no_adapter(self) -> None:
        wallet, block = finding("B-WALLET", "B", "a.py", 1), finding("A-BLOCK", "A", "a.py", 2)
        for scanned, commands, said in (
            (result([wallet], for_11=True), ["tasks"], True),
            (result([wallet, block], for_11=True), ["apply", "tasks"], True),
            (result([finding("U-DYNAMIC", "U", "a.py", 1)]), ["tasks"], False),  # nothing says that it breaks
        ):
            text = to_markdown(scanned)
            section = text[text.index("## What next"):]
            self.assertEqual([word for word in ("apply", "tasks") if f"migrate {word} repo`" in section], commands)
            self.assertIs("written for bittensor 11 already" in section, said)
            self.assertNotIn("--", section)

    def test_what_next_is_the_pin_when_only_the_pin_is_left(self) -> None:
        text = to_markdown(result([finding("A-DEP-PIN", "A", "requirements.txt", 1)]))
        section = text[text.index("## What next"):]
        self.assertIn("`python3 -m auditor migrate apply repo`", section)
        self.assertNotIn("--adapter", section)

    def test_nothing_next_when_nothing_is_found(self) -> None:
        self.assertNotIn("## What next", to_markdown(result([])))

    def test_dict_shape_and_summary(self) -> None:
        data = to_dict(MIXED)
        self.assertEqual(
            set(data),
            {"schema", "target", "sdk_from", "sdk_to", "index_sha256", "notice", "summary",
             "dependencies", "findings", "notes", "adapter", "unparseable", "skipped", "exit_code"},
        )
        summary = data["summary"]
        self.assertEqual(summary["by_tier"], {"A": 3, "B": 1, "C": 1, "U": 0})
        self.assertEqual(summary["automatic_share"], 0.6)
        self.assertEqual(
            (summary["files_scanned"], summary["files_with_findings"], summary["findings"]), (4, 3, 5)
        )
        self.assertEqual(data["index_sha256"], {"from": PINNED["10.5.0"][0], "to": PINNED["11.3.16"][0]})
        self.assertEqual(data["exit_code"], 1)
        self.assertEqual(data["findings"][0]["suggestion"], 'logger.info("hi")')
        self.assertIs(data["dependencies"][0]["admits_v11"], False)
        self.assertEqual(
            data["unparseable"], [{"path": "bad.py", "line": 1, "message": "cannot parse: invalid syntax"}]
        )
        self.assertEqual(data["skipped"], ["vendor/bittensor"])

    def test_json_is_sorted_indented_and_ends_with_a_newline(self) -> None:
        text = to_json(MIXED)
        self.assertEqual(json.loads(text)["schema"], SCHEMA)
        self.assertEqual(text, json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n")

    def test_markdown_sections_follow_the_catalogue(self) -> None:
        text = to_markdown(MIXED)
        self.assertIn("| A |", text)
        self.assertIn("### A-LOG-CALL — bittensor logging call with one message (2)", text)
        self.assertLess(text.index("### A-LOG-CALL"), text.index("### A-BLOCK"))
        self.assertLess(text.index("### A-BLOCK"), text.index("### B-SUBTENSOR"))
        self.assertIn('- `a.py:2` `bt.logging.info("hi")` → `logger.info("hi")`', text)
        self.assertIn("Subtensor.set_weights is gone.", text)
        self.assertIn("`requirements.txt:1` `bittensor==10.5.0` — admits 10.5.0, excludes 11.3.16", text)
        self.assertIn("`bad.py:1` cannot parse: invalid syntax", text)
        self.assertIn("`vendor/bittensor`", text)

    def test_markdown_caps_each_rule(self) -> None:
        many = result([finding("A-LOG-CALL", "A", "a.py", n) for n in range(1, 26)])
        text = to_markdown(many)
        self.assertIn("… and 5 more (see --json)", text)
        self.assertIn("`a.py:20`", text)
        self.assertNotIn("`a.py:21`", text)
        self.assertEqual(text.count("\n  m\n"), 1)  # a repeated message is printed once

    def test_empty_result(self) -> None:
        empty = result([])
        self.assertIn("No Bittensor 10-only usage found.", to_markdown(empty))
        self.assertNotIn("| Tier |", to_markdown(empty))
        data = to_dict(empty)
        self.assertEqual((data["exit_code"], data["summary"]["automatic_share"]), (0, 0.0))

    def test_a_clean_verdict_names_the_files_it_could_not_analyse(self) -> None:
        # e.g. Python 3.12 f-string syntax read by Python 3.11: the scan saw no usage in
        # the other files, which is not the same as a clean repository
        partial = result([], unparseable=(Evidence("bad.py", 3, "cannot parse: invalid syntax"),))
        text = to_markdown(partial)
        self.assertIn(
            "No Bittensor 10-only usage found in the files that could be analysed; "
            "1 Python file could not be analysed (listed below).",
            text,
        )
        self.assertNotIn("\nNo Bittensor 10-only usage found.\n", text)
        self.assertIn("(4 Python files scanned, 1 not analysed)", text)
        self.assertIn("(4 Python files scanned)", to_markdown(result([])))

    def test_guide_notice_in_both_renderings(self) -> None:
        self.assertEqual(
            NOTICE,
            "Mappings come from the bittensor 10.5.0 and 11.3.16 sources and were checked "
            "against the official migration guide (docs/migration.mdx in RaoFoundation/subtensor "
            "at commit a6f6ac7f, 2026-12-21); where the two disagree, findings follow "
            "the source. A finding that says \"The migration guide maps it to\" repeats the "
            "guide's target, which 11.3.16 has, without comparing its arguments or result "
            "with 10.x.",
        )
        for scan in (MIXED, result([])):
            self.assertIn(NOTICE, to_markdown(scan))
            self.assertEqual(json.loads(to_json(scan))["notice"], NOTICE)

    def test_markdown_marks_name_matches_and_tests_and_survives_backticks(self) -> None:
        tricky = result(
            [finding("B-SUBTENSOR", "B", "t.py", 1, code="x = `y`", confidence="name", in_tests=True)]
        )
        text = to_markdown(tricky)
        self.assertIn("`` x = `y` ``", text)
        self.assertIn("(matched by name, test file)", text)


from auditor.migrate.report import TASKS_SCHEMA, tasks_to_dict, tasks_to_json, tasks_to_markdown  # noqa: E402
from auditor.migrate.tasks import PROHIBITIONS, Task, TaskList  # noqa: E402


def task(id_: str, phase: str, kind: str, path: str, line: int, **extra: object) -> Task:
    fields: dict = {"id": id_, "phase": phase, "kind": kind, "path": path, "line": line, "snippet": "x = 1",
                    "change": "what changes", "action": "what to do"}
    fields.update(extra)
    return Task(**fields)


def task_list(tasks: list[Task], **extra: object) -> TaskList:
    fields: dict = {
        "target": "work", "baseline": "before", "tasks": tuple(tasks), "before": (),
        "acceptance": "python3 -m auditor migrate verify work --baseline before", "scaffold": False,
        "sdk_from": "10.5.0", "sdk_to": "11.3.16",
    }
    fields.update(extra)
    return TaskList(**fields)


WORK = task_list(
    [
        task("T1", "fix", "broken", "a.py", 3, snippet="x = (", action="Fix it so it compiles again."),
        task("T2", "server", "forward", "neurons/miner.py", 6, target="pkg/protocol_v11_server.py:Handlers.ping",
             signature="async def ping(self, request: PingRequest, caller: bittensor.http_auth.Caller) -> PingResponse"),
        task("T3", "server", "wire-server", "pkg/base.py", 9, tier="C"),
        task("T4", "dependencies", "A-DEP-PIN", "requirements.txt", 1, tier="A", snippet="bittensor==10.5.0"),
    ],
    before=("Run `python3 -m auditor migrate apply work --write --scaffold` first.",),
    scaffold=True,
)


class TaskReportTests(unittest.TestCase):
    def test_markdown_lists_the_phases_in_order_with_their_tasks(self) -> None:
        text = tasks_to_markdown(WORK)
        self.assertTrue(text.startswith("# Bittensor 11 migration tasks: "), text[:80])
        self.assertIn("4 tasks in 4 files · baseline `before` · bittensor 10.5.0 -> 11.3.16", text)
        headings = [line for line in text.splitlines() if line.startswith("## ")]
        self.assertEqual(
            headings,
            ["## Rules for every task", "## Acceptance", "## Before you start",
             "## 1. Fix what verify rejects (1)", "## 2. Serve requests with the generated server (2)",
             "## 3. Dependencies (1)"],
        )
        self.assertEqual(text.count("- [ ] **T"), 4)
        self.assertIn("- [ ] **T2** line 6 · ", text)
        self.assertIn("### `neurons/miner.py`", text)
        self.assertIn("  - Code: `x = (`", text)
        self.assertIn("  - Do: Fix it so it compiles again.", text)
        self.assertIn("  - 11.3 target: `pkg/protocol_v11_server.py:Handlers.ping`", text)
        self.assertIn("    async def ping(self, request: PingRequest, caller: bittensor.http_auth.Caller) -> PingResponse", text)
        self.assertIn("  - What changes: what changes", text)
        for number, (_pid, rule) in enumerate(PROHIBITIONS, start=1):
            self.assertIn(f"{number}. {rule}", text)
        self.assertIn("`python3 -m auditor migrate verify work --baseline before`", text)
        self.assertIn("`python3 -m auditor migrate tasks work --baseline before`", text)
        self.assertLess(text.index("**T1**"), text.index("**T2**"))

    def test_json_carries_every_task_with_its_rules_and_acceptance(self) -> None:
        data = tasks_to_dict(WORK)
        self.assertEqual(
            set(data),
            {"schema", "target", "baseline", "sdk_from", "sdk_to", "acceptance", "prohibitions", "instead", "before",
             "summary", "tasks", "exit_code"},
        )
        self.assertEqual(data["schema"], TASKS_SCHEMA)
        self.assertEqual(TASKS_SCHEMA, "slra-migrate-tasks/1")
        self.assertEqual(data["summary"], {"tasks": 4, "files": 4, "by_phase": {"fix": 1, "server": 2, "dependencies": 1}})
        self.assertEqual([p["id"] for p in data["prohibitions"]], [pid for pid, _text in PROHIBITIONS])
        first = data["tasks"][0]
        self.assertEqual(
            set(first),
            {"id", "phase", "kind", "tier", "path", "line", "snippet", "change", "action", "target", "signature",
             "in_tests", "prohibitions", "done_when"},
        )
        self.assertEqual(first["prohibitions"], [pid for pid, _text in PROHIBITIONS])
        self.assertIn("python3 -m auditor migrate tasks work --baseline before", first["done_when"])
        self.assertEqual(data["exit_code"], 1)
        text = tasks_to_json(WORK)
        self.assertEqual(text, json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n")

    def test_without_a_scaffold_the_scaffold_rule_is_left_out(self) -> None:
        plain = task_list([task("T1", "chain", "B-SUBTENSOR", "a.py", 3)], baseline=None,
                          acceptance="python3 -m auditor migrate verify work")
        text = tasks_to_markdown(plain)
        self.assertNotIn(PROHIBITIONS[-1][1], text)
        self.assertNotIn("## Before you start", text)
        self.assertIn("· no baseline ·", text)
        self.assertEqual(len(tasks_to_dict(plain)["prohibitions"]), len(PROHIBITIONS) - 1)

    def test_key_shaped_text_is_redacted_in_markdown_and_json(self) -> None:
        secret = "0x" + "a1" * 32  # the shape safe_snippet hides: a 0x-prefixed 32-byte hex key
        leaky = task_list(
            [task("T1", "chain", "B-SUBTENSOR", "a.py", 3, snippet=f'KEY = "{secret}"',
                  change=f"uses {secret}", action=f"Replace {secret}", target=f"x.{secret}", signature=secret)],
            before=(f"Run it with {secret}",),
        )
        for text in (tasks_to_markdown(leaky), tasks_to_json(leaky)):
            self.assertNotIn(secret, text)
            self.assertIn("<redacted>", text)

    def test_an_empty_list_says_there_is_no_task(self) -> None:
        empty = task_list([])
        text = tasks_to_markdown(empty)
        self.assertIn("No migration tasks:", text)
        self.assertNotIn("- [ ]", text)
        data = tasks_to_dict(empty)
        self.assertEqual((data["tasks"], data["exit_code"], data["summary"]["tasks"]), ([], 0, 0))
