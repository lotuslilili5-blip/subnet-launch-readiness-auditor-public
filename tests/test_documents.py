"""What the README and the documents behind it say: sections, commands, links. Nothing is run."""

import tempfile
import time
import unittest
from pathlib import Path

from auditor.documents import companion, documents, led_to, read, readme, submission
from auditor.files import load_repo

MAIN = "def main():\n    pass\nif __name__ == '__main__':\n    main()\n"


class DocumentCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    @property
    def repo(self):
        return load_repo(self.root)

    def commands(self, name="README.md"):
        """(line, role, what names it, program or its Python file) of the starts in one document."""
        return [
            (s.line, s.role, s.by, s.target.as_posix() if s.target else s.missing or s.program)
            for s in read(self.repo, Path(name)).starts(self.repo)
        ]


class StructureTests(DocumentCase):
    def test_headings_code_and_prose(self):
        self.put(
            "README.md",
            "# Demo\n\nText\n\nUsage\n-----\n\n```bash\n# a comment\nmake it\n```\n\n"
            "<h3 align='center'>For <b>Miners</b></h3>\n\n~~~~\n~~~\nstill code\n~~~~\n\n    indented code\n\n## Last ##\nend\n",
        )
        lines = {line.number: (line.kind, line.headings) for line in read(self.repo, Path("README.md")).lines}
        self.assertEqual(lines[3], ("prose", ("Demo",)))
        self.assertEqual(lines[5], ("heading", ("Demo", "Usage")))
        self.assertEqual(lines[9], ("code", ("Demo", "Usage")))
        self.assertEqual(lines[10], ("code", ("Demo", "Usage")))
        self.assertEqual(lines[13], ("heading", ("Demo", "Usage", "For Miners")))
        self.assertEqual(lines[17], ("code", ("Demo", "Usage", "For Miners")))
        self.assertEqual(lines[20], ("code", ("Demo", "Usage", "For Miners")))
        self.assertEqual(lines[23], ("prose", ("Demo", "Last")))

    def test_the_name_of_a_guide_does_not_make_its_programs_helpers(self):
        self.put("app/run.py", MAIN)
        self.put("docs/validator-setup.md", "```bash\npython app/run.py --role validator\n```\n")
        (start,) = read(self.repo, Path("docs/validator-setup.md")).starts(self.repo)
        self.assertEqual((start.role, start.by, start.helper), ("validator", "argument", False))

    def test_the_readme_is_found_as_github_finds_it(self):
        self.put("docs/README.md", "docs")
        self.assertIsNone(readme(self.repo))
        self.put("readme.MD", "# x")
        self.assertEqual(readme(self.repo), Path("readme.MD"))


class CommandTests(DocumentCase):
    def test_the_role_comes_from_the_command_or_the_heading_above(self):
        self.put("neurons/miner.py", MAIN)
        self.put("app/serve.py", MAIN)
        self.put(
            "README.md",
            "# Demo\n\n## Validator\n\n### Running\n\n```bash\n$ python app/serve.py --netuid 1\n```\n\n"
            "## Notes\n\n```bash\npython app/serve.py\npython neurons/miner.py --wallet.name <your wallet>\n```\n",
        )
        self.assertEqual(
            self.commands(),
            [
                (8, "validator", "name", "app/serve.py"),
                (14, None, "", "app/serve.py"),
                (15, "miner", "program", "neurons/miner.py"),
            ],
        )

    def test_a_heading_about_something_of_the_miner_does_not_start_it(self):
        self.put("app/replay.py", MAIN)
        for heading, role in (
            ("Why did a miner's pay change?", None),
            ("A validator’s day", None),
            ("How the miners' rewards are split", None),
            ("The validator's view of a miner's pay", None),
            ("Run the miner's server", "miner"),
            ("Setting up your validator’s node", "validator"),
            ("For miners", "miner"),
            ("Miner: the validator's questions", None),
        ):
            with self.subTest(heading=heading):
                self.put("README.md", f"# Demo\n\n## {heading}\n\n```sh\npython app/replay.py\n```\n")
                self.assertEqual([one[1] for one in self.commands()], [role])
        self.put(
            "README.md",
            "# Demo\n\n## Validator\n\n### The validator's settings\n\n```sh\npython app/replay.py\n```\n",
        )
        self.assertEqual([one[1] for one in self.commands()], ["validator"])

    def test_an_indented_command_over_several_lines(self):
        self.put("miner/engine.py", MAIN)
        self.put(
            "README.md",
            "Run it:\n\n    python miner/engine.py \\\n      --url wss://localhost \\\n      --key X\n",
        )
        self.assertEqual(self.commands(), [(3, "miner", "program", "miner/engine.py")])

    def test_what_is_no_command(self):
        self.put("neurons/miner.py", MAIN)
        self.put(
            "README.md",
            "```\nneurons/\n  miner.py\n  validator.py\n├── validator.py  # the validator\n```\n\n"
            "```\nvalidator checks what the miner sends\nminer -> validator\n```\n\n"
            '```json\n{"cmd": "python neurons/miner.py"}\n```\n\n```mermaid\nminer --> validator\n```\n\n'
            "```env\nMINER_HOTKEY=x\n```\n\n```python\nvalidator.run()\n```\n\nThe miner is `neurons/miner.py`.\n",
        )
        self.assertEqual(self.commands(), [])

    def test_what_a_command_prints_and_tools_that_start_nothing(self):
        self.put("Makefile", "up-miner:\n\tdocker compose up miner\n")
        self.put(
            "README.md",
            "## Miner\n\n```bash\nuv sync --extra miner\nmake down-miner\nvalidator  default  197  True\n"
            "docker build -t miner .\ndemo login\nmake up-miner\ndocker exec -it box python neurons/miner.py\ndemo deploy --now\n```\n",
        )
        self.put("neurons/miner.py", MAIN)
        self.assertEqual(
            self.commands(),
            [
                (9, "miner", "argument", "make"),
                (10, "miner", "program", "neurons/miner.py"),
                (11, "miner", "name", "demo"),
            ],
        )

    def test_programs_from_elsewhere_need_a_shell_block_or_a_prompt(self):
        self.put(
            "README.md",
            "```bash\ndemo-miner upload --file x\ndemo miner run-local\n```\n\n```\n$ demo-validator start\ndemo-validator start\n```\n",
        )
        self.assertEqual(
            self.commands(),
            [
                (2, "miner", "program", "demo-miner"),
                (3, "miner", "argument", "demo"),
                (7, "validator", "program", "demo-validator"),
            ],
        )

    def test_commands_inside_sentences(self):
        self.put("neurons/miner.py", MAIN)
        self.put("ops/start_validator.sh", "python neurons/vali.py\n")
        self.put(
            "README.md",
            "# Demo\n\nStart it with `python neurons/miner.py --netuid 1`; the code is in `neurons/miner.py`.\n"
            "Running a validator is as easy as `bash ./start_validator.sh`.\n\n"
            "Not `miner start`, nor `./notes/miner.md`, nor ``docker compose up`` for `miner`.\n",
        )
        self.assertEqual(
            self.commands(),
            [
                (3, "miner", "program", "neurons/miner.py"),
                (4, "validator", "program", "start_validator.sh"),
            ],
        )

    def test_compose_under_the_heading_of_a_role(self):
        self.put(
            "README.md", "## Miners\n```bash\ndocker compose up -d\ndocker compose run test --all\n```\n"
        )
        self.put("docs/validator.md", "```bash\ncd ops\ndocker compose -f all.yml up -d\n```\n")
        self.assertEqual(self.commands(), [(3, "miner", "name", "docker compose")])
        self.assertEqual(
            self.commands("docs/validator.md"), [(3, "validator", "launch file", "docker compose")]
        )

    def test_a_table_that_a_command_prints(self):
        self.put(
            "README.md",
            "```bash\nbtcli wallet overview\nwallet  miner  196  True  0.00000  0.00000\n```\n"
            "```bash\nkubectl annotate deployment miner note=1\nkubectl apply -f miner.yaml\n```\n",
        )
        self.assertEqual(self.commands(), [(7, "miner", "argument", "kubectl")])

    def test_the_words_of_each_command(self):
        self.put(
            "README.md",
            "Run `uv sync` first, or see `setup.sh`.\n\n```bash\n# comment\nA=1 pip install \\\n  -e .\n```\n"
            "```python\nimport pip\n```\n```\n$ make install\ndone\n```\n",
        )
        found = list(read(self.repo, Path("README.md")).commands())
        self.assertEqual(
            found,
            [
                (1, ["uv", "sync"], False),
                (5, ["A=1", "pip", "install", "-e", "."], True),
                (12, ["make", "install"], True),
                (13, ["done"], False),
            ],
        )


class LinkedDocumentTests(DocumentCase):
    def test_where_a_reader_gets_from_the_readme(self):
        self.put(
            "README.md",
            "# Demo\n\nSee [guides](guides/README.md), [all docs](docs/) and `notes/plan.md`.\n"
            "```\nother/tree.md\n```\n[gone](docs/gone.md)\n",
        )
        for name in ("guides/miner.md", "docs/a.md", "docs/deep/b.md", "notes/plan.md", "other/tree.md"):
            self.put(name, "# Text\n")
        self.put("guides/README.md", "- [Mining](miner.md)\n- [Home](../README.md)\n")
        self.assertEqual(
            sorted(rel.as_posix() for rel in led_to(self.repo)),
            ["README.md", "docs/a.md", "guides/README.md", "guides/miner.md", "notes/plan.md"],
        )

    def test_documents_behind_the_readme(self):
        self.put(
            "README.md",
            "[Run a validator](docs/run.md#start) and [mine](https://github.com/demo/net/blob/main/docs/mining.md?x=1),\n"
            "[elsewhere](https://github.com/demo/other/blob/main/docs/none.md), [gone](docs/gone.md), `[no](docs/code.md)`\n",
        )
        for name in ("run", "mining", "code", "unlinked"):
            self.put(f"docs/{name}.md", f"# {name}\n")
        self.put("validator/README.md", "# setup of the validator\n")
        found = [(doc.rel.as_posix(), doc.role) for doc in documents(self.repo)]
        self.assertEqual(
            found,
            [
                ("README.md", None),
                ("docs/run.md", "validator"),
                ("docs/mining.md", "miner"),
                ("validator/README.md", "validator"),
            ],
        )

    def test_a_command_in_a_document_of_the_role(self):
        self.put("docs/miner/setup.md", "## Start\n\n```sh\npython serve.py\n```\n")
        self.put("serve.py", MAIN)
        self.assertEqual(self.commands("docs/miner/setup.md"), [(4, "miner", "launch file", "serve.py")])


class ElsewhereTests(DocumentCase):
    def assertCompanions(self, text, *roles):
        self.put("README.md", text)
        found = [role for role in ("miner", "validator") if companion(self.repo, role)]
        self.assertEqual(found, list(roles), text)

    def test_a_repository_of_its_own_for_a_role(self):
        self.assertCompanions("## Miners\n\nhttps://github.com/demo/net-miner\n", "miner")
        self.assertCompanions(
            "The miner code is available [here](https://github.com/demo/a), and validator/API code [here](https://github.com/demo/b).\n",
            "miner",
            "validator",
        )
        self.assertCompanions("**Validator node repository**: <https://github.com/demo/node>\n", "validator")
        self.put("docs/miner/README.md", "**Miner node repository**: <https://github.com/demo/node>\n")
        self.assertCompanions("nothing\n", "miner")

    def test_a_labelled_link(self):
        self.assertCompanions(
            "- **Miner:** https://github.com/demo/node\n- Docs: https://github.com/demo/docs\n", "miner"
        )
        self.assertCompanions(
            "The source of the validator is [here](https://github.com/demo/node).\n", "validator"
        )

    def test_links_that_are_no_repository_for_a_role(self):
        self.put(".git/config", '[remote "origin"]\n\turl = https://github.com/demo/my-miner.git\n')
        self.assertCompanions("[issues](https://github.com/demo/my-miner/issues)\n")
        self.assertCompanions("```\ngit clone https://github.com/demo/other-miner\n```\n")
        self.assertCompanions(
            "The miner uses [vllm](https://github.com/demo/vllm) and the validator checks it.\n"
        )
        self.assertCompanions(
            "## Miners\n\nMiners answer. See [the template](https://github.com/demo/template).\n"
        )
        self.assertCompanions(
            "Validators vote in the repository called [Votes](https://github.com/demo/votes/tree/main).\n"
        )
        self.assertCompanions(
            "Reviewed as [demo/net-miner PR 4](https://github.com/demo/net-miner/pull/4).\n"
        )
        self.assertCompanions(
            "## Validator\n\nOne exists.\n[net-check](https://github.com/demo/net-check) instead of a second one.\n"
        )
        self.assertCompanions(
            "# Miner\n\nAll goes through the tool\n[source](https://github.com/demo/tool) \u00b7\n[docs](https://demo.dev).\n"
        )
        self.assertCompanions(
            "Inspired by [net-validator](https://github.com/demo/net-validator), but faster.\n"
        )

    def test_the_address_is_not_in_the_evidence(self):
        self.put("README.md", "## Miners\n\nhttps://github.com/demo/net-miner\n")
        found = companion(self.repo, "miner")
        self.assertEqual((found.path, found.line), ("README.md", 3))
        self.assertNotIn("demo", found.message)

    def test_miners_who_hand_in_their_work(self):
        for text in (
            "Miners submit Python agents that shop.",
            "The subnet rewards miners. Every miner uploads a trained\nmodel to the hub.",
            "Agents submitted by miners run in a sandbox.",
            "Miners can submit code solutions to challenges.",
            "Each miner enters a tournament with a GitHub repository at a pinned commit.",
        ):
            self.put("README.md", text + "\n")
            self.assertEqual((submission(self.repo) or submission).__class__.__name__, "Evidence", text)

    def test_answers_are_no_work_handed_in(self):
        for text in (
            "Miners submit predictions every hour.",
            "Miners submit responses, and the validator scores the model.",
            "Miners can submit LONG or SHORT signals.",
            "Validators submit weights and miners serve a model.",
            "Miners upload logs. The agent is ours.",
        ):
            self.put("README.md", text + "\n")
            self.assertIsNone(submission(self.repo), text)


class RobustnessTests(DocumentCase):
    def test_broken_and_huge_documents_cost_nothing(self):
        self.put(
            "README.md",
            "# "
            + "#" * 50_000
            + "\n"
            + "[" * 50_000
            + "\n"
            + "<h1>" * 20_000
            + "\n```\n"
            + "miner " * 50_000
            + "\n",
        )
        self.put("docs/miner.md", "    " * 50_000 + "\n" + "| miner | submit " * 20_000)
        began = time.perf_counter()
        for document in documents(self.repo):
            document.starts(self.repo)
        companion(self.repo, "miner")
        submission(self.repo)
        self.assertLess(time.perf_counter() - began, 5)


if __name__ == "__main__":
    unittest.main()
