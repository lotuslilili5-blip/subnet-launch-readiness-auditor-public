"""README.md, docs/, PITCH.md and the migration-report issue template agree with what was measured."""

import ast
import gzip
import json
import re
import time
import unittest
from collections import Counter
from pathlib import Path

from auditor.migrate.command import SUBCOMMANDS
from auditor.rulebook import RULES
from auditor.tools import TOOLS

ROOT = Path(__file__).resolve().parents[1]
PITCH = ROOT / "PITCH.md"
TEMPLATE = ROOT / ".github" / "ISSUE_TEMPLATE" / "migration-report.md"
DOCS = [ROOT / "docs" / name for name in ("migration.md", "audit.md", "integrations.md", "updates.md", "validators.md", "rules.md", "newcomers.md", "why.md")]
TOTALS = json.loads((ROOT / "demo-reports" / "real-subnets.json").read_text(encoding="utf-8"))["totals"]
PROOF = json.loads((ROOT / "demo-reports" / "chain-proof.json").read_text(encoding="utf-8"))


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _flat(text: str) -> str:
    return " ".join(text.split())


def _anchors(text: str) -> set[str]:
    """The anchors GitHub gives the headings of a Markdown text."""
    prose = re.sub(r"```.*?```", "", text, flags=re.S)
    headings = re.findall(r"^#{1,6} +(.+?) *$", prose, re.M)
    return {re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings}


def _test_methods() -> int:
    return sum(len(re.findall(r"^\s+def test_", _text(path), re.M)) for path in (ROOT / "tests").glob("test_*.py"))


def _pin_problems(text: str) -> list[str]:
    """What is wrong with the action's `uses:` references in text (empty when all are pinned)."""
    refs = re.findall(r"uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@(<commit SHA>\S*|\S+)", text)
    if not refs:
        return ["no uses: line"]
    return [ref for ref in refs if not re.fullmatch(r"<commit SHA>|[0-9a-f]{40}", ref)]


def bittensor_v10_left_out() -> dict:
    """The adapter's own table of the calls that it does not carry, read and not run."""
    for node in ast.parse(_text(ROOT / "auditor" / "migrate" / "adapter" / "bittensor_v10.py")).body:
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "_LEFT_OUT":
            return ast.literal_eval(node.value)
    raise AssertionError("no _LEFT_OUT")


class DocsTests(unittest.TestCase):
    def setUp(self):
        self.readme = _text(ROOT / "README.md")
        self.pitch = _text(PITCH)

    def test_readme_first_screen_names_the_three_moments(self):
        self.assertNotIn("payouts the same", self.readme)
        head = "\n".join(self.readme.splitlines()[:45])
        for text in ("GO, LOOK FIRST or", "path/to/subnet --netuid N", "update path/to/subnet", "watch", "bittensor 11", "migrate apply path/to/subnet --adapter",
                     "migrate prove", "demo-reports/real-subnets.md", "https://youtu.be/4z9DBwQQQ78"):
            self.assertIn(text, head)

    def test_readme_and_pitch_totals_match_measurement(self):
        for done in (TOTALS["rewritten"], TOTALS["adapter"]["gone"]):
            count = f"{done:,} of {TOTALS['findings']:,} ({100 * done / TOTALS['findings']:.1f}%)"
            for name, text in (("README.md", self.readme), ("PITCH.md", self.pitch)):
                with self.subTest(name, count=count):
                    self.assertIn(count, _flat(text))
        adapter = TOTALS["adapter"]
        self.assertIn(f"| {adapter['tasks']:,} | {TOTALS['tasks']:,} |", self.readme)
        self.assertIn(f"{adapter['lines']} lines in {adapter['files']} files changed", _flat(_text(DOCS[0])))
        self.assertEqual([TOTALS["introduced"], TOTALS["broken"], adapter["introduced"], adapter["broken"]], [0] * 4)
        self.assertIn("| 0 / 0 | 0 / 0 |", self.readme)

    def test_readme_and_pitch_quote_the_chain_proof_as_it_ran(self):
        counts, total = PROOF["counts"], f"{PROOF['total']:,} comparisons"
        self.assertEqual((counts["different"], counts["not compared"]), (0, 0))
        self.assertIn(
            f"{total}: {counts['same']:,} the same, {counts['same error, other words']} the same error in other words, "
            f"{counts['known difference']} with a known difference, 0 different, 0 not compared",
            self.readme,
        )
        for name, text in (("README.md", self.readme), ("PITCH.md", self.pitch)):
            with self.subTest(name):
                self.assertIn(total, _flat(text))
                self.assertIn(f"{counts['known difference']} known", _flat(text))

    def test_the_docs_quote_the_study_and_the_exam_as_they_ran(self):
        study = json.loads(_text(ROOT / "demo-reports" / "held-back.json"))
        silent = study["without_a_commit"]
        exam = json.loads(_text(ROOT / "demo-reports" / "update-exam.json"))
        most = exam["second"]["changes"]["most important"]
        for name, text in (("README.md", self.readme), ("PITCH.md", self.pitch), ("docs/updates.md", _text(DOCS[3]))):
            with self.subTest(name):
                self.assertRegex(_flat(text), rf"\b{study['steps']['up']} steps up")
                self.assertRegex(_flat(text).replace("*", ""), rf"{silent['of_subnets']} subnets with such a step whose public history could be read, {silent['subnets']} had one without a commit")
                self.assertRegex(_flat(text), rf"{most['missed']} of (the )?{sum(most.values())}\b")
                wrong = exam["third"]
                self.assertIn(f"{wrong['leaflets with a wrong statement']} of {wrong['updates']} leaflets", _flat(text))
        books = json.loads(_text(ROOT / "demo-reports" / "ledger-check.json"))
        for name in ("README.md", "docs/updates.md"):
            text = _flat(_text(ROOT / name))
            self.assertIn(f"on {books['same']} of {books['subnets']} subnets", text)
            self.assertIn(f"to {books['points']} % of all rewards", text)
            self.assertRegex(text, rf"\b{study['steps']['up_by_split']} (of the )?steps came with")
        scored = json.loads(_text(ROOT / "demo-reports" / "score-check.json"))
        self.assertEqual(scored["same"], scored["compared"])
        same, who = f"{scored['same']} of {scored['compared']} mechanisms", scored["who_decides"]
        for name in ("README.md", "docs/validators.md", "PITCH.md"):
            text = _flat(_text(ROOT / name))
            self.assertIn(f"{same} on {scored['subnets']} subnets", text)
            self.assertIn(f"passed the {scored['points']} % tolerance check", text)
            self.assertIn(f"{100 * scored['largest_difference']:.3f} percentage points", text)
            self.assertIn(f"block {scored['block']:,}", text)
        self.assertIn(f"on {who['owner'] + who['other']} of {scored['subnets']} subnets: on {who['owner']} it was the owner, on {who['other']} another account. On {who['single']} more", _flat(self.readme))
        owners = json.loads(_text(ROOT / "demo-reports" / "owner-check.json"))
        self.assertIn(f"on {owners['same']} of {owners['subnets']} subnets", _flat(_text(DOCS[4])))
        self.assertIn(f"on {owners['with_locks']} of {owners['subnets']} subnets, somebody else than the owner on {owners['others_have_locked']}, and on one of them", _flat(_text(DOCS[4])))
        self.assertEqual(owners["about_to_change"], 1)
        real = json.loads(_text(ROOT / "demo-reports" / "owner-changes.json"))
        seen = Counter(one["seen_at_the_block_before"] for one in real["changes"])
        times, on = sum(seen.values()), len({one["subnet"] for one in real["changes"]})
        self.assertEqual((seen["locks"], set(seen)), (1, {"locks", "announced", None}))
        told = _flat(_text(DOCS[4]))
        self.assertIn(f"the owner changed {times} times, on {on} of {real['subnets']} subnets", told)
        self.assertIn(f"The other {times - 1} were moves: {seen['announced']} of them had been announced on the chain, and {seen[None]} had not", told)
        self.assertIn(f"So it tells of {times - seen[None]} of {times} beforehand", told)
        self.assertRegex(_flat(self.readme), rf"\[{times} real changes of owner\]\S+ in 90 days it would have told {times - seen[None]} beforehand")
        every = json.loads(gzip.decompress((ROOT / "web" / "rules.json.gz").read_bytes()))["changes"]
        self.assertEqual(sorted((one["subnet"], one["block"]) for one in real["changes"]), sorted((one[0], one[2]) for one in every if one[1] == "SubnetOwner"))
        rules = json.loads(_text(ROOT / "demo-reports" / "rule-check.json"))
        self.assertEqual(rules["same"], rules["values"])
        same = f"{rules['same']:,} of {rules['values']:,} values"
        for name in ("README.md", "PITCH.md", "docs/rules.md"):
            self.assertIn(same, _flat(_text(ROOT / name)))
        self.assertIn(f"{same} on {rules['subnets']} subnets the same", self.readme)
        left = len(rules["not_compared"])
        self.assertIn(f"{rules['rules']} rules on each of {rules['subnets']} subnets. The other {left} are", _flat(_text(ROOT / "docs" / "rules.md")))
        self.assertEqual(rules["rules"] + left, len(RULES))
        self.assertEqual(rules["as_in_the_catalogue"], len(RULES))
        self.assertIn(f"{len(RULES)} of {len(RULES)} have the name, the key and the default", _flat(_text(ROOT / "docs" / "rules.md")))
        self.assertIn(f"which of its {len(RULES)} rules", _flat(_text(PITCH)))
        places = json.loads(_text(ROOT / "demo-reports" / "newcomer-check.json"))
        self.assertEqual(places["same"], places["places"])
        for name in ("README.md", "docs/newcomers.md"):
            self.assertIn(f"{places['same']:,} of {places['places']:,} places", _flat(_text(ROOT / name)))
        came = json.loads(_text(ROOT / "demo-reports" / "newcomers.json"))
        paid, lost = (f"{100 * came[kind] / came['came']:.0f} %" for kind in ("paid", "pushed_out_without_pay"))
        now = f"{100 * came['paid_at_the_last_reading'] / came['came']:.0f} %"
        self.assertEqual(came["came"], came["paid"] + came["pushed_out_without_pay"] + came["waiting"])
        nobody, ten, asleep = came["of_these_were_paid"]["nobody"], came["ten_or_more_came"], came["nobody_paid_and_not_started"]
        self.assertIn(f"miners took {came['came']:,} places: {paid} were paid at least once, {now} were paid at the last sample, and {lost} were replaced without observed pay. On {nobody} of the {ten} subnets where ten or more came, no newcomer pay was observed. {asleep} of these", _flat(self.readme))
        self.assertIn(f"of {came['came']:,} places taken in {came['days']} days, {now} were paid at the last sample", _flat(_text(ROOT / "PITCH.md")))
        told = _flat(_text(ROOT / "docs" / "newcomers.md"))
        self.assertIn(f"miners took {came['came']:,} places, on {came['with_newcomers']} of the {came['subnets']} subnets", told)
        self.assertIn(f"{paid} of these newcomers were paid at least once, but only {now} were paid at the last reading. {lost} were replaced with no pay observed", told)
        for words, number in came["of_these_were_paid"].items():
            self.assertIn(f"| {words} | {number}", told)
        self.assertIn(f"first observed pay within {came['first_pay_on_the_middle_subnet_within_hours']} hours. For {100 * came['paid_after_protection'] / came['paid']:.0f} % of all who were paid, on {came['paid_after_protection_on']} subnets", told)
        kept = json.loads(gzip.decompress((ROOT / "web" / "rules.json.gz").read_bytes()))
        changes, names = kept["changes"], {rule.item: rule.name for rule in RULES}
        self.assertEqual(round((kept["block"] - kept["first"]) / 7200), 90)
        often = f"{len(changes):,} times, on {len({one[0] for one in changes})} of"
        for name in ("README.md", "docs/rules.md"):
            self.assertIn(often, _flat(_text(ROOT / name)))
        told = _text(ROOT / "docs" / "rules.md")
        owner_cannot = Counter(one[1] for one in changes if one[1] in {rule.item for rule in RULES if rule.root} - {"SubnetOwner"})
        self.assertEqual(set(owner_cannot), {"SubnetEmissionEnabled", "MaxAllowedValidators"})
        self.assertIn(f"{owner_cannot.total()} of these changes no owner can make directly: {owner_cannot['SubnetEmissionEnabled']} times the network decided whether it adds TAO to a pool, and {owner_cannot['MaxAllowedValidators']} times the", _flat(told))
        self.assertIn(f"{owner_cannot.total()} of these changes no owner can make directly", _flat(self.readme))
        switched = {(one[0], one[2]) for one in changes if one[1] == "SubnetEpochConsensus"}
        self.assertTrue(all((one[0], one[2]) in switched for one in changes if one[1] == "MaxAllowedValidators"))
        for item, number in Counter(one[1] for one in changes).most_common(8):
            self.assertIn(f"| {names[item]} | {number:,} | {len({one[0] for one in changes if one[1] == item})} |", told)
        began = {one[0]: one[2] for one in changes if one[1] == "SubtokenEnabled" and one[5] == "01"}
        first = [one for one in sorted(changes, key=lambda one: one[2]) if one[1] != "SubtokenEnabled" and one[2] <= began.get(one[0], 0) + 14 * 7200]
        self.assertIn(f"{len(began)} subnets were started in the 90 days", _flat(told))
        self.assertIn(f"Only one of the {len(began)} had changed nothing", _flat(told))
        self.assertEqual(len(began) - len({one[0] for one in first}), 1)
        for item, number in Counter(item for _, item in {(one[0], one[1]) for one in first}).most_common(4):
            self.assertIn(f"| {names[item]} | {number} |", told)
        price = {one[0]: int.from_bytes(bytes.fromhex(one[5]), "little") / 10**9 for one in first if one[1] == "MinBurn"}
        self.assertIn(f"{sum(value >= 0.99 for value in price.values())} of the {len(price)} had set 0.99 TAO or more", _flat(told))
        on_the_day = [one for one in changes if one[0] == 3 and "2026-12-20" == time.strftime("%Y-%m-%d", time.gmtime(one[3]))]
        self.assertEqual(sorted(re.findall(r"block ([\d,]+): \*\*([^*]+)\*\*", told)), sorted((f"{one[2]:,}", names[one[1]]) for one in on_the_day))
        for name, words in (
            ("README.md", "each of {} rules"),
            ("CHANGELOG.md", "says {} of them"),
            ("docs/rules.md", "{} rules are not all"),
            ("web/rules.html", "Here {} rules are read"),
        ):
            self.assertIn(words.format(len(RULES)), _flat(_text(ROOT / name)))
        text = _text(ROOT / "demo-reports" / "held-back.md")
        self.assertIn(f"**{silent['subnets']} of {silent['of_subnets']}**", text)

    def test_the_docs_quote_the_audits_as_they_ran(self):
        page = _text(ROOT / "demo-reports" / "real-audits.md")
        audits = re.findall(r"^\| \[([\w.-]+/[\w.-]+)\]\S+ \((SN\d+)\) \| `[0-9a-f]{40}` \| ([\d.]+) \|", page, re.M)
        self.assertEqual(len(audits), 3)
        for name, subnet, score in audits:
            with self.subTest(name):
                self.assertIn(f"| {name} ({subnet}) | {score} |", _text(ROOT / "docs" / "audit.md"))
        scores = [round(float(score)) for _name, _subnet, score in audits]
        self.assertIn(f"score {min(scores)} to {max(scores)}", self.readme)
        template = json.loads(_text(ROOT / "demo-reports" / "rao-template-539b77c-audit.json"))
        gate = f"exit={template['exit_code']}, hard_fail={str(template['hard_fail']).lower()}"
        self.assertIn(f"# {template['percent']:.2f}, {gate}", self.readme)
        self.assertIn(f"**{template['percent']:.2f}/100**", _text(ROOT / "demo-reports" / "README.md"))

    def test_action_usage_is_pinned(self):
        for text in (self.readme, _text(DOCS[2])):
            self.assertEqual(_pin_problems(text), [])
        self.assertIn("rev: <commit SHA>" if "@<commit SHA>" in self.readme else "rev: ", _text(DOCS[2]))

    def test_everything_that_a_tool_can_be_given_is_described(self):
        page = _text(DOCS[2])
        action = _text(ROOT / "action.yml")
        inputs, outputs = action.split("\ninputs:\n")[1].split("\nruns:\n")[0].split("\noutputs:\n")
        for kind, block in (("input", inputs), ("output", outputs)):
            names = re.findall(r"^  ([\w-]+):$", block, re.M)
            self.assertGreater(len(names), 3)
            for name in names:
                with self.subTest(kind, name=name):
                    self.assertIn(f"| `{name}` |", page)
        self.assertEqual(re.findall(r"^\| `(\w+)` \| .*\|$", page.split("| Tool of the server |")[1].split("\n\n")[0], re.M),
                         list(TOOLS))
        for hook in re.findall(r"^- id: (\S+)", _text(ROOT / ".pre-commit-hooks.yaml"), re.M):
            self.assertIn(f"- id: {hook}", page)
        for command in SUBCOMMANDS:
            self.assertIn(f"\n## {command}", _text(DOCS[0]))

    def test_pin_check_accepts_any_full_sha(self):
        line = "- uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@{}\n"
        for sha in ("3d9f0c1e" + "0" * 32, "ad9f0c1e" + "0" * 32):
            with self.subTest(sha=sha):
                self.assertEqual(_pin_problems(line.format(sha)), [])
        for ref in ("v1", "main", "3d9f0c1", "1.2.3", "<commit SHA>x"):
            with self.subTest(ref=ref):
                self.assertTrue(_pin_problems(line.format(ref)))

    def test_pitch_sections(self):
        # Rival projects are not named: the public snapshot's build refuses their names in any file.
        for heading in ("## Problem", "## Proof", "## Go-to-market", "## Status"):
            self.assertIn(heading, self.pitch)

    def test_pitch_length(self):
        words = len(self.pitch.split())
        self.assertTrue(600 <= words <= 900, words)

    def test_pitch_test_count_is_not_overstated(self):
        for name, text in (("README.md", self.readme), ("PITCH.md", self.pitch)):
            counts = re.findall(r"[Mm]ore than (\d+) (?:unit )?tests", text)
            with self.subTest(name):
                self.assertTrue(counts)
                self.assertLessEqual(max(map(int, counts)), _test_methods())

    def test_docs_have_no_local_urls(self):
        for path in (ROOT / "README.md", PITCH, TEMPLATE, *DOCS):
            text = _text(path)
            with self.subTest(path.name):
                self.assertTrue(text)
                for local in ("localhost", "127.0.0.1", "example.com"):
                    self.assertNotIn(local, text)

    def test_claims_stay_within_the_evidence(self):
        # Phrases that said more than was shown (final review of stage 6); whitespace-insensitive.
        demo = _text(ROOT / "examples" / "v10-subnet-demo" / "README.md")
        overclaims = {
            "README.md": (self.readme, ("broke nothing", "first 50 findings", "every bittensor 10 usage",
                                        "in the other six the findings go")),
            "PITCH.md": (self.pitch, ("nothing broke", "broke something", "every bittensor 10 usage",
                                      "(11.2, 12)", "requests (15 of 15 cases)", "for the other six")),
            "examples/v10-subnet-demo/README.md": (demo, ("call is valid in 11.3",)),
        }
        for name, (text, phrases) in overclaims.items():
            for phrase in phrases:
                with self.subTest(name, phrase=phrase):
                    self.assertNotIn(phrase, _flat(text))

    def test_limits_are_disclosed(self):
        logging_share = f"{TOTALS['logging_rewrites']:,} of the {TOTALS['rewritten']:,}"
        required = {
            "docs/integrations.md": (_text(DOCS[2]), ("first 10 findings", "only Linux runners are tested")),
            "README.md": (self.readme, ("11.3", "No outside team has used it yet",
                                        "leaves out calls that hardly any published subnet makes")),
            "PITCH.md": (self.pitch, (logging_share, "11.3", "No outside team has used it yet")),
            "docs/migration.md": (_text(DOCS[0]), (logging_share, "configure_verifier", "What the adapter leaves out",
                                                   "A clean scan means that no usage of bittensor 10 was found")),
        }
        for name, (text, phrases) in required.items():
            for phrase in phrases:
                with self.subTest(name, phrase=phrase):
                    self.assertIn(phrase, _flat(text))

    def test_action_section_says_whether_cross_repo_use_was_checked(self):
        start = self.readme.index("### With the GitHub Action")
        self.assertIn("ci-crossrepo-check.md", self.readme[start:self.readme.index("\n## ", start)])

    def test_relative_links_point_to_files(self):
        docs = [ROOT / "README.md", PITCH, *DOCS, *sorted((ROOT / "demo-reports").rglob("*.md")),
                ROOT / "examples" / "chain-proof" / "README.md", ROOT / "examples" / "v10-subnet" / "README.md",
                ROOT / "examples" / "v10-subnet-demo" / "README.md",
                ROOT / "examples" / "rehearsal" / "README.md"]
        for doc in docs:
            self.assertTrue(_text(doc), doc)
            prose = re.sub(r"`[^`\n]*`", "", re.sub(r"```.*?```", "", _text(doc), flags=re.S))
            for target in re.findall(r"\]\(([^)\s]+)\)", prose):
                if re.match(r"[a-z]+:", target):
                    continue
                path, _, anchor = target.partition("#")
                file = doc.parent / path if path else doc
                with self.subTest(doc=doc.name, link=target):
                    self.assertTrue(file.exists())
                    if anchor and file.suffix == ".md":
                        self.assertIn(anchor, _anchors(_text(file)))

    def test_issue_template_front_matter(self):
        text = _text(TEMPLATE)
        self.assertTrue(text.startswith("---\nname: Migration report\n"), text[:80])
        front = text.split("---", 2)[1]
        self.assertIn("about: Tried the migration on your subnet? Tell us what worked", front)
        self.assertIn("labels: feedback", front)

    def test_the_calls_that_the_adapter_leaves_out_are_counted(self):
        told = json.loads(_text(ROOT / "demo-reports" / "left-out-calls.json"))
        left_out = set(bittensor_v10_left_out())
        self.assertLessEqual(set(told["names"]), left_out)
        self.assertEqual(sum(told["names"].values()), told["calls"])
        self.assertIn(f"Of {told['repositories']} public subnet repositories, {told['with_such_a_call']} make such a call "
                      f"outside their tests, [{told['calls']} calls in all]", _flat(self.readme))

    def test_the_links_to_the_short_form_lead_to_it(self):
        link = "https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/issues/new?template="
        for path in (ROOT / "README.md", ROOT / "web" / "index.html"):
            names = re.findall(re.escape(link) + r"([a-z-]+\.md)", _text(path))
            with self.subTest(path.name):
                self.assertTrue(names)
                for name in names:
                    front = _text(TEMPLATE.parent / name).split("---", 2)[1]
                    self.assertTrue(re.search(r"(?m)^name: .+$", front) and re.search(r"(?m)^about: .+$", front), front)


if __name__ == "__main__":
    unittest.main()
