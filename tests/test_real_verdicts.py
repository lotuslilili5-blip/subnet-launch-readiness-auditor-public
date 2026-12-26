"""Verdicts that were wrong on live subnets, each as a small stand-in for the layout that showed it."""

import shutil
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

from auditor import run_audit

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples/fixtures"


class VerdictCase(unittest.TestCase):
    """A copy of the complete fixture that a test changes in one place."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(FIXTURES / "complete", self.root, dirs_exist_ok=True)

    def put(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def check(self, check_id):
        return run_audit(self.root).check(check_id)

    def assertVerdict(self, check_id, status, path=None, line=None):
        check = self.check(check_id)
        shown = f"{check.summary} {[(e.path, e.line, e.message) for e in check.evidence]}"
        self.assertEqual(check.status, status, shown)
        if path is not None:
            self.assertEqual(check.evidence[0].path, path, shown)
        if line is not None:
            self.assertEqual(check.evidence[0].line, line, shown)
        return check


class SetWeightsTests(VerdictCase):
    def setUp(self):
        super().setUp()
        shutil.rmtree(self.root / "neurons")
        for path in self.root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "set_weights" in text:
                path.write_text(text.replace("set_weights", "send"), encoding="utf-8")
        self.assertVerdict("set_weights", "warn")  # the README names it

    def test_a_mention_does_not_hide_the_call_in_a_later_file(self):
        self.put("a_settings.py", "# seconds between two set_weights calls\nPAUSE = 1200\n")
        self.assertVerdict("set_weights", "warn", "a_settings.py", 1)
        self.put(
            "validator/chain.py", "def send(subtensor, uids):\n    return subtensor.set_weights(uids=uids)\n"
        )
        self.assertVerdict("set_weights", "pass", "validator/chain.py", 2)

    def test_code_that_is_mostly_not_python(self):
        for index in range(8):
            self.put(f"internal/part{index}.go", "package internal\n")
        check = self.assertVerdict("set_weights", "warn", "internal/part0.go", 1)
        self.assertIn("8 Go source files", check.summary)
        self.put("app/chain.py", "def send(subtensor, uids):\n    return subtensor.set_weights(uids=uids)\n")
        self.assertVerdict("set_weights", "pass", "app/chain.py", 2)

    def test_the_way_bittensor_11_sets_weights(self):
        self.put(
            "validator/chain.py",
            "import bittensor as bt\ndef send(client, wallet, uids, weights):\n"
            "    return client.execute(bt.SetWeights(netuid=1, uids=uids, weights=weights), wallet)\n",
        )
        check = self.assertVerdict("set_weights", "pass", "validator/chain.py", 3)
        self.assertIn("SetWeights", check.evidence[0].message)

    def test_an_extrinsic_named_in_a_call_sets_weights(self):
        self.put(
            "validator/chain.py",
            "def send(substrate, params):\n    return substrate.compose_call(\n"
            "        call_module='SubtensorModule', call_function='commit_timelocked_weights', call_params=params)\n",
        )
        self.assertVerdict("set_weights", "pass", "validator/chain.py", 2)
        self.put(
            "validator/chain.py",
            "def read(substrate):\n    return substrate.query(\n"
            "        module='SubtensorModule', storage_function='Weights')\n",
        )
        self.assertVerdict("set_weights", "warn")

    def test_the_weights_of_a_model_are_not_a_mention(self):
        (self.root / "README.md").write_text("# Demo\nText\n", encoding="utf-8")
        (self.root / "docs/mechanism.md").unlink()
        self.put(
            "model.py",
            "def load(net, state):\n    net.set_model_weights(state)\n    net.load_weights(state)\n",
        )
        self.assertVerdict("set_weights", "fail")
        self.put(
            "validator/chain.py", "def send(subtensor, uids):\n    subtensor.commit_weights(uids=uids)\n"
        )
        self.assertVerdict("set_weights", "pass", "validator/chain.py", 2)

    def test_a_call_in_test_code_only_is_not_the_validator(self):
        self.put(
            "tests/test_chain.py", "def test_send(subtensor):\n    assert subtensor.set_weights(uids=[1])\n"
        )
        check = self.assertVerdict("set_weights", "warn", "tests/test_chain.py", 2)
        self.assertIn("test code", check.summary)

    def test_an_empty_definition_is_not_a_call(self):
        self.put("validator/chain.py", "def set_weights(uids):\n    raise NotImplementedError\n")
        self.assertVerdict("set_weights", "warn", "validator/chain.py", 1)
        self.put("validator/chain.py", "def set_weights(uids):\n    return submit(uids)\n")
        self.assertVerdict("set_weights", "pass", "validator/chain.py", 1)

    def test_the_call_that_reaches_the_chain_is_shown(self):
        self.put("app/burn.py", "class Burner:\n    def forward(self):\n        return self.set_weights()\n")
        self.assertVerdict("set_weights", "pass", "app/burn.py", 3)
        self.put(
            "app/loop.py",
            "from app import weights\n\n\ndef step(validator):\n    return weights.set_weights(validator)\n",
        )
        self.assertVerdict("set_weights", "pass", "app/loop.py", 5)
        self.put(
            "app/weights.py",
            "def set_weights(validator):\n    done = validator.subtensor.set_weights(uids=[1])\n    return done\n",
        )
        self.assertVerdict("set_weights", "pass", "app/weights.py", 2)

    def test_a_script_or_somebody_else_s_code_comes_last(self):
        self.put("vendor/sdk/chain.py", "def send(subtensor):\n    subtensor.set_weights(uids=[1])\n")
        self.assertVerdict("set_weights", "warn", "README.md")
        self.put("ops/burn.py", "def burn(subtensor):\n    subtensor.set_weights(uids=[0])\n")
        self.assertVerdict("set_weights", "pass", "ops/burn.py", 2)
        self.put("validator/chain.py", "def send(client):\n    client.set_weights(uids=[1])\n")
        self.assertVerdict("set_weights", "pass", "validator/chain.py", 2)


INTRO = "# Demo\n\nA demo subnet that scores the answers miners give to small riddles.\n\n"


def shell(*commands, language="bash"):
    return f"```{language}\n" + "\n".join(commands) + "\n```\n"


class ReadmeRoleTests(VerdictCase):
    """Whether a reader learns how to run a role: in the README or in a document that it leads to."""

    def test_a_command_in_a_document_that_the_readme_links_to(self):
        self.put("README.md", INTRO + "Miners: see the [guide](docs/miner.md).\n")
        self.put("docs/miner.md", "# Guide\n\n" + shell("python neurons/miner.py --netuid 1"))
        check = self.assertVerdict("readme_miner", "pass", "docs/miner.md", 4)
        self.assertIn("leads to", check.summary)

    def test_a_document_that_the_readme_does_not_lead_to(self):
        self.put("README.md", INTRO + "Miners answer riddles.\n")
        self.put("docs/miner.md", "# Guide\n\n" + shell("python neurons/miner.py --netuid 1"))
        check = self.assertVerdict("readme_miner", "warn", "docs/miner.md", 4)
        self.assertIn("does not link", check.summary)

    def test_ways_to_lead_to_a_document(self):
        self.put("docs/miner.md", "# Guide\n\n" + shell("python neurons/miner.py --netuid 1"))
        for way in (
            "All [guides](docs/README.md) are in one place.",
            "All [guides](docs) are in one folder.",
            "Miners read docs/miner.md first.",
            "Miners read `docs/miner.md` first.",
            "Miners: [guide](https://github.com/demo/demo-subnet/blob/main/docs/miner.md).",
        ):
            with self.subTest(way=way):
                self.put("README.md", f"{INTRO}{way}\n")
                if "docs/README.md" in way:
                    self.put("docs/README.md", "# Guides\n\n- [Mining](miner.md)\n")
                self.assertVerdict("readme_miner", "pass", "docs/miner.md")
                (self.root / "docs/README.md").unlink(missing_ok=True)

    def test_the_commands_that_subnets_use(self):
        self.put("start_validator.sh", "python neurons/validator.py\n")
        for command in (
            "python -m neurons.validator --netuid 1",
            "uv run python neurons/validator.py",
            "WALLET_NAME=me docker compose --profile validator up",
            "docker compose --env-file .env -f docker/compose.validator.yml up -d",
            "pm2 start my_validator.config.js",
            "democtl validator start",
            "democtl -vv validate --manifest path/to/manifest.yml",
            "demo-validator --netuid 1",
            "make up-validator",
            "./start_validator.sh",
        ):
            with self.subTest(command=command):
                self.put("README.md", INTRO + "## Usage\n\n" + shell(command))
                self.assertVerdict("readme_validator", "pass", "README.md", 8)

    def test_a_command_under_the_heading_of_a_role(self):
        self.put("README.md", INTRO + "## Deploy your miner\n\n" + shell("democtl deploy --size small"))
        self.assertVerdict("readme_miner", "pass", "README.md", 8)
        self.assertVerdict("readme_validator", "fail")

    def test_compose_in_the_document_of_a_role(self):
        self.put("README.md", INTRO + "Validators: [guide](docs/validator.md).\n")
        self.put("docs/validator.md", "# Guide\n\n" + shell("cp .env.example .env", "docker compose up -d"))
        self.assertVerdict("readme_validator", "pass", "docs/validator.md", 5)

    def test_a_command_inside_a_sentence(self):
        self.put("start_validator.sh", "python neurons/validator.py\n")
        self.put("README.md", INTRO + "Running the validator is as easy as `bash ./start_validator.sh`.\n")
        self.assertVerdict("readme_validator", "pass", "README.md", 5)

    def test_helpers_and_lines_that_start_nothing(self):
        for body in (
            shell("python scripts/check_miner.py"),
            shell("bash scripts/setup_miner.sh"),
            shell("python tests/mock_miner.py"),
            shell("uv run --extra dev ruff check core miner tests"),
            shell("uv run --frozen ruff check demo miner"),
            shell("neurons/", "  miner.py    # the miner", language=""),
            shell("wallet   miner    196    True   0.00000  0.00000", language=""),
            shell("kubectl annotate deployment miner note=1"),
            shell('{"role": "miner", "command": "start"}', language="json"),
            "The code of the miner is in `neurons/miner.py`.\n",
        ):
            with self.subTest(body=body):
                self.put("README.md", INTRO + "## Usage\n\n" + body)
                self.assertVerdict("readme_miner", "warn", "README.md")

    def test_a_command_for_a_file_that_is_not_here(self):
        self.put("README.md", INTRO + "## Miner\n\n" + shell("python neurons/old_miner.py --netuid 1"))
        check = self.assertVerdict("readme_miner", "warn", "README.md", 8)
        self.assertIn("neurons/old_miner.py", f"{check.summary} {check.evidence[0].message}")
        self.put(
            "README.md", INTRO + "## Miner\n\n" + shell("python old_miner.py", "python neurons/miner.py")
        )
        self.assertVerdict("readme_miner", "pass", "README.md", 9)

    def test_the_command_that_really_starts_the_role_is_shown(self):
        self.put(
            "README.md",
            INTRO
            + "`demo-miner rules` prints the rules.\n\n"
            + shell(
                "demo-miner configure --path x", "demo miner setup", "demo-miner bounds", "demo-miner submit"
            ),
        )
        self.assertVerdict("readme_miner", "pass", "README.md", 11)
        self.put("README.md", INTRO + "## Miner\n\n" + shell("democtl model test", "democtl model submit x"))
        self.assertVerdict("readme_miner", "pass", "README.md", 9)
        self.put("README.md", INTRO + shell("make logs-validator", "task validator", "demo-validator --help"))
        self.assertVerdict("readme_validator", "pass", "README.md", 7)

    def test_commands_that_only_prepare_or_look(self):
        for command in (
            "demo-miner configure",
            "demo miner status",
            "demo-miner --help",
            "demo miner register",
        ):
            with self.subTest(command=command):
                self.put("README.md", INTRO + shell(command))
                self.assertVerdict("readme_miner", "warn", "README.md", 3)

    def test_a_folder_that_the_readme_names(self):
        self.put("README.md", INTRO + "The details are in the `validator/` directory.\n")
        self.put("validator/README.md", "# Validator\n\n" + shell("docker compose up -d"))
        self.assertVerdict("readme_validator", "pass", "validator/README.md", 4)

    def test_a_readme_in_small_letters(self):
        text = (self.root / "README.md").read_text(encoding="utf-8")
        (self.root / "README.md").unlink()
        self.put("readme.md", text)
        self.assertVerdict("readme_miner", "pass", "readme.md")
        self.assertVerdict("readme_description", "pass", "readme.md")
        self.assertVerdict("readme_setup", "pass", "readme.md")

    def test_the_command_itself_is_not_shown(self):
        self.put("README.md", INTRO + shell("MINER_KEY=abc123 demo-miner --token hunter2"))
        check = self.assertVerdict("readme_miner", "pass", "README.md", 6)
        self.assertNotRegex(f"{check.summary}{check.evidence}", "abc123|hunter2")


class ReadmeSetupTests(VerdictCase):
    def test_the_commands_that_subnets_use(self):
        for command in (
            "uv sync --frozen --all-extras",
            "uv venv",
            "uv tool install demo",
            "pipx install demo",
            "python3.12 -m venv .venv",
            "python -m pip install -e .",
            "pdm sync",
            "poetry install --no-root",
            "conda env create -f environment.yml",
            "cargo build --release",
            "go build ./cmd/demo",
            "make install",
            "task setup",
            "npm ci",
            "docker build -t demo .",
            "docker compose up -d",
            "./install.sh",
            "bash scripts/setup_env.sh",
            "sudo -E ./bootstrap.sh",
            "./install_deps.sh cu126",
            "curl -LsSf https://github.com/demo/demo/releases/latest/download/democtl-installer.sh | sh",
            "docker run -d ghcr.io/demo/validator:latest",
        ):
            with self.subTest(command=command):
                self.put("README.md", INTRO + shell(command))
                self.assertVerdict("readme_setup", "pass", "README.md", 6)

    def test_a_command_inside_a_sentence(self):
        self.put("README.md", INTRO + "## Installation\n\n1. Run `bash setup.sh` and choose a role\n")
        self.assertVerdict("readme_setup", "pass", "README.md", 7)

    def test_commands_that_set_nothing_up(self):
        for command in (
            "npm install -g pm2",
            "pip install --upgrade pip uv",
            "sudo apt install -y docker-ce docker-compose-plugin",
            "install -d -m 700 /home/demo/.ssh",
            "git clone https://github.com/demo/demo-subnet",
            "python neurons/miner.py",
            "make test",
            "docker compose -f all.yml ps",
            "docker compose run test --all",
            "pip install bittensor-cli",
            "curl -LsSf https://astral.sh/uv/install.sh | sh",
            "curl -fsSL https://get.docker.com | bash",
        ):
            with self.subTest(command=command):
                self.put("README.md", INTRO + shell(command))
                self.assertVerdict("readme_setup", "fail")

    def test_a_sentence_about_compose(self):
        self.put("README.md", INTRO + "| `ops/` | Docker Compose template for the miner |\n")
        self.assertVerdict("readme_setup", "fail")

    def test_the_best_setup_command_is_shown(self):
        self.put(
            "docs/arena.md",
            "# Arena\n\nFast when `pip install speedup` was run.\n\n" + shell("uv pip install x"),
        )
        self.put("docs/validator.md", "# Guide\n\n" + shell("uv sync"))
        self.put(
            "README.md",
            INTRO
            + "The client: `pip install democlient`.\n\n[Arena](docs/arena.md), [guide](docs/validator.md)\n",
        )
        self.assertVerdict("readme_setup", "pass", "docs/validator.md", 4)

    def test_setting_up_the_repository_comes_before_installing_something_else(self):
        self.put(
            "README.md",
            INTRO
            + shell("docker run --rm hello-world", "pip install democlient", "python -m pip install -e ."),
        )
        self.assertVerdict("readme_setup", "pass", "README.md", 8)

    def test_a_build_of_another_project_comes_last(self):
        commands = ("git clone https://github.com/demo/chain", "cargo build --release", "pip install -e .")
        self.put("README.md", INTRO + shell(*commands))
        self.assertVerdict("readme_setup", "pass", "README.md", 8)
        self.put("vendor/node/Cargo.toml", "[package]\n")
        self.assertVerdict("readme_setup", "pass", "README.md", 8)
        self.put("node/Cargo.toml", "[package]\n")
        self.assertVerdict("readme_setup", "pass", "README.md", 7)

    def test_a_drawing_is_no_command(self):
        self.put("README.md", INTRO + shell("| box | docker compose up validator |", "+-----+", language=""))
        self.assertVerdict("readme_setup", "fail")
        self.assertVerdict("readme_validator", "warn", "README.md", 6)

    def test_a_heading_without_a_command(self):
        for heading in ("Validator setup", "Installing the demo", "Quickstart", "Getting started"):
            with self.subTest(heading=heading):
                self.put("README.md", f"{INTRO}## {heading}\n\nAsk the team.\n")
                self.assertVerdict("readme_setup", "warn", "README.md", 5)

    def test_setup_in_another_document(self):
        self.put("docs/validator.md", "# Guide\n\n" + shell("uv sync", "python neurons/validator.py"))
        self.put("README.md", INTRO + "Validators: [guide](docs/validator.md).\n")
        check = self.assertVerdict("readme_setup", "pass", "docs/validator.md", 4)
        self.assertIn("leads to", check.summary)
        self.put("README.md", INTRO)
        self.assertVerdict("readme_setup", "warn", "docs/validator.md", 4)


class ReadmeDescriptionTests(VerdictCase):
    LONG = "A demo subnet that scores the answers miners give to small riddles.\n"

    def test_what_stands_before_the_description(self):
        for before in (
            '<div align="center">\n\n<img src="logo.png" alt="A logo that is described with many words here">\n\n</div>\n\n',
            "[![CI](https://img.shields.io/badge/ci-passing)](https://ci.demo.dev) [![Docs](https://docs.demo.dev/b.svg)](https://docs.demo.dev)\n\n",
            "**Riddles on chain.**\n\n",
            "<!--\nA comment for maintainers that is long enough to look like a text.\n-->\n\n",
            "- [What this subnet is about](#about)\n- [How to run a miner on it](#miner)\n\n",
            '<p>\n  <a href="docs/a.md">How to run a miner</a> ·\n  <a href="b.md">How to run a validator</a>\n</p>\n\n',
            "| Network | Netuid | What it is for |\n|---|---|---|\n| finney | 1 | the main network of this demo |\n\n",
        ):
            with self.subTest(before=before):
                self.put("README.md", f"# Demo\n\n{before}{self.LONG}")
                line = 3 + before.count("\n")
                self.assertVerdict("readme_description", "pass", "README.md", line)

    def test_text_in_html(self):
        self.put("README.md", f'<h1>Demo</h1>\n\n<p align="center">\n  {self.LONG}</p>\n')
        self.assertVerdict("readme_description", "pass", "README.md", 4)

    def test_a_notice_or_a_policy_is_not_shown_as_the_description(self):
        for notice in (
            "> **The demo runs epochs now.** An epoch ends when every one of the answers is scored.\n",
            "# Policy for miners\n\nBy taking part you agree to all the rules in the document below.\n\n# About\n",
        ):
            with self.subTest(notice=notice):
                self.put("README.md", f"# Demo\n\n{notice}\n{self.LONG}")
                self.assertVerdict("readme_description", "pass", "README.md", 4 + notice.count("\n"))
        self.put("README.md", "# Demo\n\n> A demo subnet that scores the answers miners give to riddles.\n")
        self.assertVerdict("readme_description", "pass", "README.md", 3)

    def test_a_slogan_and_a_folded_text_come_after_the_text_itself(self):
        slogan = "Riddles change fast, and staying ahead takes work every day."
        folded = (
            "<details>\n  <summary>What is a subnet?</summary>\n\n"
            "A subnet is a small network in which miners and validators work.\n\n### Miners\n\n"
            "Miners answer the questions that the validators of the subnet ask.\n\n</details>\n\n# The demo\n\n"
        )
        for before in (
            f'<div align="center">\n<em>{slogan}</em><br>\n</div>\n\n',
            f"<p align='center'>{slogan}</p>\n\n",
            f"<center>\n\n<p>\n{slogan}\n</p>\n\n</center>\n\n",
            folded,
        ):
            with self.subTest(before=before):
                self.put("README.md", f"# Demo\n\n{before}{self.LONG}")
                self.assertVerdict("readme_description", "pass", "README.md", 3 + before.count("\n"))
        self.put("README.md", f"# Demo\n\n{folded}")
        self.assertVerdict("readme_description", "pass", "README.md", 6)

    def test_the_title_is_no_section(self):
        self.put("README.md", f"# Demo: running tests on riddles\n\n{self.LONG}")
        self.assertVerdict("readme_description", "pass", "README.md", 3)
        self.put("README.md", f"# Installation\n\n{self.LONG}")
        self.assertVerdict("readme_description", "warn", "README.md", 3)
        self.put("README.md", f"# Demo\n\n# Running the tests\n\n{self.LONG}")
        self.assertVerdict("readme_description", "warn", "README.md", 5)

    def test_only_short_texts(self):
        self.put("README.md", "# Demo\n\nRiddles on chain.\n\n## About\n\nMore soon.\n")
        self.assertVerdict("readme_description", "warn", "README.md", 3)

    def test_instructions_are_no_description(self):
        self.put(
            "README.md",
            "# Demo\n\n## Installation\n\nClone the repository first, then install every requirement with pip.\n",
        )
        self.assertVerdict("readme_description", "warn", "README.md", 5)

    def test_no_text_at_all(self):
        self.put("README.md", "# Demo\n\n" + shell("python neurons/miner.py"))
        self.assertVerdict("readme_description", "fail", "README.md")


class TestFileTests(VerdictCase):
    """Tests that check something, in Python and in the languages of native subnets."""

    def setUp(self):
        super().setUp()
        for path in sorted((self.root / "tests").rglob("*.py")):
            path.unlink()

    def test_no_tests(self):
        self.assertVerdict("tests", "fail")
        self.put("neurons/helpers.rs", "// #[test]\nfn add() -> i32 { 1 }\n")
        self.assertVerdict("tests", "fail")

    def test_places_of_python_tests(self):
        body = "def test_sum():\n    assert 1 + 1 == int('2')\n"
        for name in (
            "e2e/test_run.py",
            "unit_tests/sums.py",
            "app/tests.py",
            "app/sum_test.py",
            "x/integration_tests/a.py",
        ):
            with self.subTest(name=name):
                self.put(name, body)
                self.assertVerdict("tests", "pass", name, 1)
                (self.root / name).unlink()

    def test_a_file_that_the_runner_finds_comes_first(self):
        body = "def test_sum():\n    assert 1 + 1 == int('2')\n"
        for name in ("tests/a_service.py", "tests/broken/test_a.py", "archive/one/tests/test_a.py"):
            with self.subTest(name):
                self.put(name, body)
                self.assertVerdict("tests", "pass", name, 1)
                self.put("tests/unit/test_b.py", "import os\n" + body)
                check = self.assertVerdict("tests", "pass", "tests/unit/test_b.py", 2)
                self.assertIn("Found 1 test(s)", check.summary)
                (self.root / name).unlink()
                (self.root / "tests/unit/test_b.py").unlink()

    def test_the_tests_of_somebody_else(self):
        self.put("external_tools/fold/tests/test_a.py", "def test_sum():\n    assert int('1')\n")
        self.put("vendor/lib/src/lib.rs", "#[test]\nfn t() { assert_eq!(1, 1); }\n")
        check = self.assertVerdict("tests", "fail")
        self.assertIn("No test files found", check.summary)

    def test_a_test_that_is_always_skipped(self):
        self.put(
            "tests/test_a.py",
            "import pytest, unittest\n\n@pytest.mark.skip(reason='later')\ndef test_a():\n    assert int('1')\n\n"
            "@unittest.skip('later')\nclass TestB(unittest.TestCase):\n"
            "    def test_b(self):\n        self.assertTrue(int('1'))\n",
        )
        self.assertVerdict("tests", "warn", "tests/test_a.py", 4)
        self.put(
            "tests/test_c.py",
            "import pytest, sys\n\n@pytest.mark.skipif(sys.platform == 'win32', reason='no')\n"
            "def test_c():\n    assert int('1')\n",
        )
        check = self.assertVerdict("tests", "pass", "tests/test_c.py", 4)
        self.assertIn("Found 1 test(s)", check.summary)

    def test_a_helper_that_asserts(self):
        self.put(
            "tests/test_a.py",
            "def _same(a, b):\n    assert a == b\n\ndef test_sum():\n    _same(1 + 1, 2)\n\n"
            "def _assert_ok(x):\n    pass\n",
        )
        self.assertVerdict("tests", "pass", "tests/test_a.py", 4)
        self.put(
            "tests/test_a.py", "from tools import _assert_ok\n\ndef test_sum():\n    _assert_ok(1 + 1)\n"
        )
        self.assertVerdict("tests", "pass", "tests/test_a.py", 3)
        self.put("tests/test_a.py", "def _show(a):\n    print(a)\n\ndef test_sum():\n    _show(1 + 1)\n")
        self.assertVerdict("tests", "warn", "tests/test_a.py", 4)

    def test_other_languages(self):
        for name, body, line in (
            (
                "src/lib.rs",
                "fn a() {}\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() { assert_eq!(1, 1); }\n}\n",
                4,
            ),
            (
                "cli/tests/run.rs",
                '#[tokio::test(flavor = "multi_thread")]\nasync fn t() { assert!(true); }\n',
                1,
            ),
            ("pkg/sum_test.go", "package pkg\n\nfunc TestSum(t *testing.T) {\n\tt.Fatal(1)\n}\n", 3),
            ("web/sum.test.ts", "import x from 'y'\n\ntest('sum', () => {\n  expect(1).toBe(1)\n})\n", 3),
            ("web/__tests__/sum.js", "it('sums', () => { assert(1) })\n", 1),
        ):
            with self.subTest(name=name):
                self.put(name, body)
                self.assertVerdict("tests", "pass", name, line)
                self.put(
                    name, body.replace("assert", "log").replace("t.Fatal", "t.Log").replace("expect", "log")
                )
                self.assertVerdict("tests", "warn", name, line)
                (self.root / name).unlink()


class CiTests(VerdictCase):
    def workflow(self, *lines):
        steps = "\n".join(f"      {line}" for line in lines)
        text = f"name: CI\non: [push]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n{steps}\n"
        self.put(".github/workflows/ci.yml", text)

    def test_commands_that_run_tests(self):
        self.put("scripts/everything.sh", "set -e\nruff check .\npytest -q\n")
        self.put("Makefile", "lint:\n\truff check .\nall: lint\n\tpython -m pytest\n")
        for command in (
            "pytest tests/ -q",
            ".venv/bin/python -m pytest --ignore=tests/integration",
            "python3.12 -m unittest discover -s tests",
            "uv run --no-sync pytest tests/ -q",
            "uv run --frozen --extra dev pytest tests/unit",
            "uv run --with pytest --python 3.12 pytest",
            "uvx pytest",
            "coverage run -m pytest .",
            "uv run coverage run --branch -m unittest",
            "python -m coverage run -m pytest",
            "CI=1 poetry run pytest",
            "xvfb-run -a timeout 10m pytest",
            "python tests/test_run.py",
            "bash scripts/run_tests.sh --fast",
            "bash scripts/everything.sh",
            "make all",
            "make -C app unit-test",
            "just test",
            "npm ci && npm run test:unit",
            "pnpm --filter web test",
            "npx vitest run",
            "cargo test -p demo --lib --test '*'",
            "cargo +nightly nextest run",
            "go test ./...",
            "docker compose run --rm app pytest -q",
            "docker run demo python -m pytest",
            "bash -c 'cd app && pytest'",
            "cd app; ${{ matrix.python }} -m pytest",
            "pytest -m 'not slow' \\",
        ):
            with self.subTest(command=command):
                self.workflow("- run: true", f"- run: {command}")
                self.assertVerdict("ci", "pass", ".github/workflows/ci.yml", 8)
                self.workflow("- run: |", "    set -e", f"    {command}")
                self.assertVerdict("ci", "pass", ".github/workflows/ci.yml", 9)

    def test_commands_that_run_no_tests(self):
        for command in (
            "pip install pytest coverage",
            "uv run ruff check tests",
            "uv run python scripts/check_docs.py",
            "coverage xml -o coverage.xml",
            "echo pytest",
            "pytest --collect-only",
            "cargo test --no-run",
            "cargo build --tests",
            "docker build -t test .",
            "make lint",
            "npm run build",
            "# pytest",
        ):
            with self.subTest(command=command):
                self.workflow("- run: |", "    set -e", f"    {command}")
                self.assertVerdict("ci", "warn", ".github/workflows/ci.yml", 1)

    def test_a_command_over_several_lines(self):
        self.workflow("- run: |", "    uv run --frozen \\", "      --extra dev \\", "      pytest tests")
        self.assertVerdict("ci", "pass", ".github/workflows/ci.yml", 8)
        self.workflow("- run: >-", "    uv run --frozen", "    pytest tests")
        self.assertVerdict("ci", "pass", ".github/workflows/ci.yml", 8)

    def test_other_systems(self):
        (self.root / ".github/workflows/ci.yml").unlink()
        for name, body, line in (
            (".gitlab-ci.yml", "test:\n  script:\n  - pip install -e .\n  - pytest -q\n", 4),
            (".gitlab-ci.yml", "test:\n  script:\n    - |\n      set -e\n      pytest -q\n", 5),
            (".circleci/config.yml", "steps:\n  - run:\n      name: Tests\n      command: pytest -q\n", 4),
            (
                ".circleci/config.yml",
                "steps:\n  - run:\n      name: Tests\n      command: |\n        pytest\n",
                5,
            ),
            ("azure-pipelines.yml", "steps:\n- script: python -m pytest\n", 2),
            ("Jenkinsfile", "stage('t') {\n  sh 'python -m pytest'\n}\n", 2),
            (".woodpecker.yml", "steps:\n  t:\n    commands:\n      - make test\n", 4),
            ("bitbucket-pipelines.yml", "- step:\n    script: ['pip install .', 'pytest']\n", 2),
        ):
            with self.subTest(name=name, body=body):
                self.put(name, body)
                self.assertVerdict("ci", "pass", name, line)
                (self.root / name).unlink()

    def test_an_action_of_the_repository(self):
        self.workflow("- uses: ./.github/actions/check")
        self.put(
            ".github/actions/check/action.yml", "runs:\n  using: composite\n  steps:\n    - run: pytest\n"
        )
        self.assertVerdict("ci", "pass", ".github/actions/check/action.yml", 4)

    def test_a_script_counts_only_with_what_it_always_runs(self):
        body = 'while [ $# -gt 0 ]; do shift; done\nif [ "$TEST" = true ]; then\n  pytest -q\nfi\npython -m build\n'
        self.put("scripts/build.sh", body)
        self.workflow("- run: ./scripts/build.sh -c")
        self.assertVerdict("ci", "warn", ".github/workflows/ci.yml", 1)
        self.put("scripts/build.sh", body + "pytest -q\n")
        self.assertVerdict("ci", "pass", ".github/workflows/ci.yml", 7)

    def test_the_test_program_itself_is_the_better_evidence(self):
        self.workflow("- run: scripts/test-request.sh", "- run: make test", "- run: pytest")
        self.assertVerdict("ci", "pass", ".github/workflows/ci.yml", 9)


class LicenseTests(VerdictCase):
    TEXT = (
        "MIT License\n\nCopyright (c) 2026\n\nPermission is hereby granted, free of charge, to any person\n"
    )

    def setUp(self):
        super().setUp()
        (self.root / "LICENSE").unlink()

    def test_names_of_the_file(self):
        for name in (
            "LICENSE-MIT",
            "License.txt",
            "LICENSE.rst",
            "license",
            "UNLICENSE",
            "COPYING.md",
            "LICENCE-APACHE.txt",
        ):
            with self.subTest(name=name):
                self.put(name, self.TEXT)
                self.assertVerdict("license", "pass", name, 1)
                (self.root / name).unlink()
        self.put("LICENSE-MIT", "")
        self.assertVerdict("license", "warn", "LICENSE-MIT", 1)
        self.put("LICENSE-APACHE", self.TEXT)
        self.assertVerdict("license", "pass", "LICENSE-APACHE", 1)

    def test_the_licence_of_other_code_is_not_this_one(self):
        for name in (
            "vendor/tool/LICENSE",
            "website/Roboto-LICENSE.txt",
            "docs/license_check.py",
            "license_check.py",
        ):
            self.put(name, self.TEXT)
        self.assertVerdict("license", "fail")

    def test_a_licence_that_is_only_named(self):
        for name, body, line in (
            ("pyproject.toml", '[project]\nname = "demo"\nversion = "1"\nlicense = { text = "MIT" }\n', 4),
            ("pyproject.toml", '[project]\nname = "demo"\nversion = "1"\nlicense = "Apache-2.0"\n', 4),
            ("package.json", '{\n  "license": "MIT"\n}\n', 2),
        ):
            with self.subTest(name=name, body=body):
                self.put(name, body)
                check = self.assertVerdict("license", "warn", name, line)
                self.assertIn("no license file", check.summary)
                (self.root / name).unlink()
        self.put("pyproject.toml", '[project]\nname = "demo"\nversion = "1"\nlicense = { text = "" }\n')
        self.assertVerdict("license", "fail")
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        self.put("README.md", readme + "\n## License\n\nMIT\n")
        self.assertVerdict("license", "warn", "README.md", readme.count("\n") + 4)


class KeyCoverageTests(VerdictCase):
    KEY = "0x" + "4f" * 16 + "9c" * 16

    def test_a_binary_file_is_no_gap(self):
        (self.root / "model.pt").write_bytes(b"PK\x03\x04\x00\x00" + bytes(range(256)))
        check = self.assertVerdict("no_hardcoded_keys", "pass")
        self.assertIn("1 binary file not searched", check.evidence[0].message)

    def test_a_binary_file_that_holds_a_key(self):
        for name, data in (("certs/server.p12", b"0\x82\x00\x01"), ("deploy/leaf.pk8", b"0\x82\x00\x01")):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        check = self.assertVerdict("no_hardcoded_keys", "warn", "certs/server.p12")
        self.assertIn("private key file", check.evidence[0].message)
        self.assertFalse(check.hard_fail)

    def test_an_encrypted_wallet_file(self):
        (self.root / "wallets").mkdir()
        (self.root / "wallets/coldkey").write_bytes(b"$NACL" + bytes(range(1, 256)))
        check = self.assertVerdict("no_hardcoded_keys", "fail", "wallets/coldkey", 1)
        self.assertTrue(check.hard_fail)

    def test_large_text_files_are_searched_too(self):
        rows = "".join(f'{{"id": {number}, "value": "{number:032x}"}},\n' for number in range(24_000))
        self.assertGreater(len(rows), 1_000_000)
        self.put("data/rows.json", rows)
        check = self.assertVerdict("no_hardcoded_keys", "pass")
        self.assertNotIn("not searched", check.evidence[0].message)
        self.put("data/rows.json", rows + f'{{"secretSeed": "{self.KEY}"}}\n' + rows)
        check = self.assertVerdict("no_hardcoded_keys", "fail", "data/rows.json", 24_001)
        self.assertNotIn(self.KEY, repr(check))

    def test_a_file_beyond_every_limit_is_named(self):
        self.put("data/rows.json", "1\n" * 600_000)
        with mock.patch("auditor.files.SEARCH_BYTES", 1_100_000):
            check = self.assertVerdict("no_hardcoded_keys", "warn")
        self.assertIn("data/rows.json", check.evidence[0].message)

    def test_a_sentence_of_twelve_words_is_no_phrase(self):
        sentence = "the hotkey must match the one that was used for this request"
        for code in (
            f'def check(hotkey):\n    raise ValueError("{sentence}")\n',
            f'seed_phrase = "{sentence}"\n',
            f"HELP = {{'mnemonic': '{sentence}'}}\n",
        ):
            with self.subTest(code=code):
                self.put("neurons/helpers.py", code)
                self.assertVerdict("no_hardcoded_keys", "pass")
                self.put("neurons/helpers.py", code.replace(sentence, "zzinert " * 11 + "zzstop"))
                check = self.assertVerdict("no_hardcoded_keys", "fail", "neurons/helpers.py")
                self.assertTrue(check.hard_fail)

    def test_a_development_key_in_a_script_is_a_warning_and_no_leak(self):
        """Everybody knows it: nothing leaks, but a live subnet must not sign with it."""
        self.put(
            "local.py", 'from chain import Keypair\n\nhotkey = Keypair.create_from_uri("//' + 'Alice")\n'
        )
        check = self.assertVerdict("no_hardcoded_keys", "warn", "local.py", 3)
        self.assertFalse(check.hard_fail)
        self.assertIn("development key", check.summary)
        self.assertNotIn("Alice", str(check))
        self.put("real.py", 'secret_seed = "0x' + "a1b2" * 16 + '"\n')
        check = self.assertVerdict("no_hardcoded_keys", "fail", "real.py", 1)
        self.assertTrue(check.hard_fail)
        self.assertIn("in 1 place(s)", check.summary)

    def test_published_test_keys_are_no_leak_in_tests_and_documents(self):
        phrases = (
            " ".join(["abandon"] * 11 + ["about"]),
            " ".join(["test"] * 11 + ["junk"]),
            "bottom drive obey lake curtain smoke " + "basket hold race lonely fit walk",
        )
        bodies = [f'mnemonic = "{phrase}"\n' for phrase in phrases]
        bodies.append('from chain import Keypair\n\nhotkey = Keypair.create_from_uri("//' + 'Alice")\n')
        for body in bodies:
            for name in ("tests/test_sign.py", "examples/fixtures/keys.py", "docs/testing.md"):
                with self.subTest(name=name, body=body):
                    self.put(name, body)
                    check = self.assertVerdict("no_hardcoded_keys", "pass")
                    if name.endswith(".py"):
                        self.assertIn("1 published test key", check.evidence[0].message)
                    (self.root / name).unlink()
            with self.subTest(body=body):
                self.put("ops/run.py", body)
                self.assertFalse(self.assertVerdict("no_hardcoded_keys", "warn", "ops/run.py").hard_fail)
                (self.root / "ops/run.py").unlink()

    def test_one_word_repeated_is_no_phrase(self):
        self.put("ops/run.py", 'mnemonic = "' + " ".join(["word"] * 12) + '"\n')
        self.assertVerdict("no_hardcoded_keys", "pass")


class LinkTests(VerdictCase):
    def add(self, text, name="README.md"):
        """Puts text at the end of a document and returns the line it starts on."""
        path = self.root / name
        before = path.read_text(encoding="utf-8") if path.exists() else "# Notes\n"
        self.put(name, before + "\n" + text + "\n")
        return before.count("\n") + 2

    def assertIssue(self, line, message, name="README.md"):
        check = self.assertVerdict("links", "warn", name, line)
        self.assertIn(message, check.evidence[0].message)
        return check

    def test_an_address_on_this_machine_is_no_placeholder(self):
        self.add("Open [the dashboard](http://localhost:3000/d/miner) or http://127.0.0.1:8091/health.")
        self.add("```bash\ncurl http://0.0.0.0:8088/health\n```")
        self.assertVerdict("links", "pass")

    def test_example_addresses_in_code_are_no_links(self):
        self.add('```json\n{"endpoint": "https://your-domain.com:8088"}\n```')
        self.add("Run `python send.py https://example.com/hook`.")
        self.add("    curl https://example.com/hook")
        self.add("Your public address (say https://your-domain.com:8088) goes there.")
        self.assertVerdict("links", "pass")

    def test_an_example_address_in_the_text_is_a_placeholder(self):
        for text in (
            "Read [the guide](https://example.com/guide).",
            "Read [the guide](https://your-domain.com/guide).",
            "See <https://docs.example.org/guide>.",
            "Read [the guide](TODO).",
            "Read [the guide](https://TODO).",
            "Read [the guide](changeme).",
            "Read [the guide](url).",
        ):
            with self.subTest(text=text):
                before = (self.root / "README.md").read_text(encoding="utf-8")
                self.assertIssue(self.add(text), "placeholder link")
                self.put("README.md", before)

    def test_todo_is_a_word_not_a_part_of_one(self):
        self.put("docs/todo.md", "# Open work\n\nNothing.\n")
        self.add("[Open work](docs/todo.md), [their list](https://github.com/org/repo/blob/main/TODO.md).")
        self.add("[Method](https://host.org/methodology) and [Mastodon](https://mastodon.social/@one).")
        self.assertVerdict("links", "pass")

    def test_code_that_looks_like_a_link(self):
        self.add("`x + mixers[str(i)](_norm(x))` is one block.")
        self.add("```\nx = x + mixers[str(i)](_norm(x))\nCOC(=O)[C@@H](Cc1ccc(O)cc1)\n```")
        self.add("Each step is E[x](t) of the pool.")
        self.assertVerdict("links", "pass")

    def test_places_on_the_same_page(self):
        self.add("[1](#setup) [2](<#3.10-shard-schema-(v1.3)>) [3](#a-(b))")
        self.assertVerdict("links", "pass")

    def test_pages_of_the_hosting_site(self):
        self.add("[Issues](../../issues), [CI](../../actions/workflows/ci.yml), [new](../../releases/latest)")
        self.assertVerdict("links", "pass")
        line = self.add("The API is in [the other checkout](../other-api/README.md).")
        self.assertIssue(line, "escapes the repository")

    def test_targets_with_spaces_brackets_and_titles(self):
        self.put("docs/run (all).md", "# Run\n")
        self.put("docs/scores_(new).md", "# Scores\n")
        self.add('[a](<docs/run (all).md>) [b](docs/run%20(all).md) [c](docs/scores_(new).md "Scores (new)")')
        self.assertVerdict("links", "pass")
        self.assertIssue(self.add('[d](<docs/walk (all).md> "Walk")'), "missing docs/walk (all).md")

    def test_a_page_of_a_documentation_site(self):
        self.put("docs/setup.md", "# Setup\n")
        self.put("docs/mining/index.mdx", "# Mining\n")
        self.add("[Setup](./setup#install), [mining](mining), [mining](/mining/)", "docs/start.md")
        self.assertVerdict("links", "pass")
        self.assertIssue(self.add("[Validating](./validating)", "docs/start.md"), "missing", "docs/start.md")

    def test_html_links_and_pictures(self):
        self.put("docs/logo.svg", "<svg/>\n")
        self.add('<p align="center"><img src="docs/logo.svg" width="90"/></p>')
        self.assertVerdict("links", "pass")
        self.assertIssue(self.add('<a href="docs/nope.md"><b>Guide</b></a>'), "missing docs/nope.md")

    def test_the_target_of_a_badge(self):
        line = self.add("[![licence](https://img.shields.io/badge/licence-MIT-green)](docs/nope.md)")
        self.assertIssue(line, "missing docs/nope.md")

    def test_link_definitions(self):
        self.add("Read [the scores][scores].\n\n[scores]: docs/mechanism.md 'Scores'\n[^1]: docs/note.md\n")
        self.assertVerdict("links", "pass")
        self.assertIssue(self.add("[guide]: docs/nope.md"), "missing docs/nope.md")

    def test_a_file_on_the_writers_computer(self):
        for target in (
            "file:///home/me/secretname/lib.rs",
            "cci:1://file:///home/me/secretname/lib.rs:11:8-13:9",
            "vscode://file/home/me/secretname/lib.rs",
            "C:\\work\\secretname\\lib.rs",
        ):
            with self.subTest(target=target):
                before = (self.root / "README.md").read_text(encoding="utf-8")
                check = self.assertIssue(self.add(f"See [the pallet]({target})."), "on one computer")
                self.assertNotIn("secretname", repr(check))
                self.put("README.md", before)

    def test_an_address_without_its_scheme(self):
        check = self.assertIssue(self.add("Join [the chat](discord.gg/abc123)."), "without https://")
        self.assertNotIn("abc123", repr(check))

    def test_a_link_without_a_target(self):
        self.add("It runs handlers[name]() and [x](#) for each.")
        self.assertVerdict("links", "pass")
        self.assertIssue(self.add("Read [the guide]()."), "without a target")

    def test_forms_to_fill_in(self):
        self.put(".github/PULL_REQUEST_TEMPLATE.md", "Fixes [issue](link-to-issue).\n")
        self.put(".cursor/rules/style.md", "See [x](nope.md).\n")
        self.assertVerdict("links", "pass")

    def test_a_readme_in_restructured_text(self):
        (self.root / "README.md").unlink()
        self.put("README.rst", "Demo\n====\n\n`Guide <https://host.org/guide>`_ and ``x[a](b)``.\n")
        for path in (self.root / "docs").iterdir():
            path.write_text("# Notes\n", encoding="utf-8")
        self.assertVerdict("links", "pass", "README.rst", 4)

    def test_what_a_reader_cannot_see(self):
        self.add("<!-- [old guide](docs/nope.md) -->\n\n<!--\n[older guide](docs/none.md)\n-->")
        self.assertVerdict("links", "pass")

    def test_a_submodule_that_is_not_checked_out(self):
        self.put(
            ".gitmodules", '[submodule "chain"]\n\tpath = libs/chain\n\turl = https://host.org/chain.git\n'
        )
        self.add("[The chain's guide](libs/chain/docs/guide.md)")
        self.assertVerdict("links", "pass")

    def test_documents_that_are_not_this_projects_own(self):
        text = "[Guide](guides/nope.md), https://example.com\n"
        for name in ("tests/fixtures/one/README.md", "vendor/lib/README.md", "third_party/lib/docs/use.md"):
            self.put(name, text)
        self.put("requirements.txt", "bittensor==10.5.0  # https://example.com/simple\n")
        self.put("neurons/prompts/judge.txt", "Example: [x](docs/nope.md), https://example.com\n")
        self.assertVerdict("links", "pass")

    def test_text_files_that_a_website_serves(self):
        self.add("The site has [a page for programs](website/llms.txt).")
        self.put("website/llms.txt", "The state is in [status/now.json](./status/now.json).\n")
        self.assertVerdict("links", "pass")
        self.put("docs/notes.txt", "The state is in [status/now.json](./status/now.json).\n")
        self.assertIssue(1, "missing docs/status/now.json", "docs/notes.txt")

    def test_a_file_that_lies_elsewhere_is_named(self):
        self.put("net/client.py", "")
        line = self.add("See [net/client.py](net/client.py) and [client](client.py).", "docs/api.md")
        check = self.assertIssue(
            line, "missing docs/net/client.py; the repository has net/client.py", "docs/api.md"
        )
        self.assertIn("missing docs/client.py; the repository has net/client.py", check.evidence[1].message)
        self.put("app/client.py", "")
        check = self.assertIssue(
            line, "missing docs/net/client.py; the repository has net/client.py", "docs/api.md"
        )
        self.assertTrue(
            check.evidence[1].message.endswith("(missing docs/client.py)"), check.evidence[1].message
        )

    def test_the_readme_comes_first(self):
        for name in ("CHANGES.md", "docs/appendix.md"):
            self.put(name, "[a](one.md) [b](two.md) [c](three.md) [d](four.md)\n" * 3)
        line = self.add("[Guide](docs/nope.md)")
        self.assertIssue(line, "missing docs/nope.md")


class ProtocolTests(VerdictCase):
    """How miners and validators talk to each other, beyond Synapse classes and decorated routes."""

    def setUp(self):
        super().setUp()
        (self.root / "protocol.py").unlink()
        self.assertVerdict("protocol", "fail")

    def assertProtocol(self, body, message, line, name="net/talk.py"):
        self.put(name, body)
        check = self.assertVerdict("protocol", "pass", name, line)
        self.assertIn(message, check.evidence[0].message)
        (self.root / name).unlink()

    def assertNone(self, body, name="net/talk.py"):
        self.put(name, body)
        self.assertVerdict("protocol", "fail")
        (self.root / name).unlink()

    def test_commitments_on_the_chain(self):
        for line in (
            "subtensor.set_commitment(wallet=wallet, netuid=netuid, data=data)",
            "await state['subtensor'].set_commitment(wallet=wallet, netuid=netuid, data=data)",
            "await st.set_reveal_commitment(wallet, netuid, data, 360)",
            "rows = subtensor.get_all_commitments(netuid)",
            "rows = await sub.get_all_revealed_commitments(netuid)",
            "raw = subtensor.get_commitment_metadata(netuid=netuid, hotkey_ss58=hotkey)",
            "ok = subtensor.commit(wallet, netuid, data)",
            "call = bt.calls.Commitments.set_commitment(netuid=netuid, info=info)",
            "rows = client.subnets.commitments(netuid)",
            "rows = chain.query_map(module='Commitments', name='RevealedCommitments', params=[netuid])",
            "rows = chain.query_map(sdk.storage.Commitments.RevealedCommitments, [netuid])",
        ):
            with self.subTest(line=line):
                body = f"async def talk(wallet, netuid, data):\n    {line}\n"
                self.assertProtocol(body, "commitment on the chain", 2)

    def test_other_commits_are_none(self):
        self.assertNone("def save(db, repo):\n    db.commit()\n    repo.git.commit('-m', 'x')\n")
        self.assertNone("def save(pool, netuid):\n    pool.commit(netuid)\n    commitments = []\n")

    def test_a_signed_client_that_spreads_over_functions(self):
        self.assertProtocol(
            "import httpx\n\n\nclass Platform:\n"
            "    def sign_request(self, keypair, text):\n"
            "        return keypair.sign(text.encode()).hex()\n\n"
            "    def body(self, path, **fields):\n"
            "        body = {'timestamp': 1, **fields}\n"
            "        body['signature'] = self.sign_request(self.keypair, path)\n"
            "        return body\n\n"
            "    async def tasks(self):\n"
            "        body = self.body('/tasks', hotkey=self.keypair.ss58_address)\n"
            "        async with httpx.AsyncClient() as client:\n"
            "            return await client.post('/tasks', json=body)\n",
            "request signed with the hotkey",
            6,
        )
        self.assertProtocol(
            "import httpx\n\n\ndef headers(keypair, text):\n"
            "    return {\n        'X-Validator-Hotkey': keypair.ss58_address,\n"
            "        'X-Validator-Sig': keypair.sign(text.encode()).hex(),\n    }\n",
            "hotkey-signed request headers",
            5,
        )

    def test_a_signature_that_is_sent_nowhere(self):
        self.assertNone(
            "def seal(keypair, text):\n    return keypair.sign(text)\n\n\nFIELDS = ('signature', 'hotkey')\n"
        )
        self.assertNone(
            "import httpx\n\n\ndef load(s3, url):\n    s3.sign(url)\n    return httpx.get(url, headers={'signature': '1'})\n"
        )

    def test_routes_that_are_added_by_a_call(self):
        for line in (
            "app.add_api_route('/task', solve, methods=['POST'])",
            "self.axon.router.add_api_route('/task', solve)",
            "app.router.add_post('/task', solve)",
            "app.add_url_rule('/task', view_func=solve)",
            "app.add_routes([web.post('/task', solve)])",
            "app.add_api_websocket_route('/task', solve)",
            "server = websockets.serve(solve, '0.0.0.0', 80)",
        ):
            with self.subTest(line=line):
                body = f"def make(self, app, solve):\n    {line}\n"
                self.assertProtocol(body, "route" if "serve" not in line else "WebSocket server", 2)
        self.assertProtocol(
            "@app.websocket('/score')\nasync def score(ws):\n    await ws.accept()\n", "WebSocket route", 2
        )

    def test_remote_procedure_calls(self):
        self.assertProtocol(
            "import grpc\n\n\ndef serve(solver):\n"
            "    server = grpc.aio.server()\n    pb2_grpc.add_SolverServicer_to_server(solver, server)\n",
            "gRPC service",
            6,
        )
        self.put(
            "proto/solver.proto",
            'syntax = "proto3";\n\nservice Solver {\n  rpc Solve (Task) returns (Answer);\n}\n',
        )
        check = self.assertVerdict("protocol", "pass", "proto/solver.proto", 3)
        self.assertIn("gRPC service", check.evidence[0].message)

    def test_a_health_page_is_no_protocol(self):
        for body in (
            "@app.get('/healthz')\nasync def health():\n    return {'ok': True}\n",
            "@app.get('/')\ndef root():\n    return 'up'\n",
            "def make(app):\n    app.router.add_get(HEALTH_ENDPOINT, health_handler)\n",
            "@app.get('/metrics')\nasync def numbers():\n    return ''\n",
        ):
            with self.subTest(body=body):
                self.assertNone(body)

    def test_a_client_of_another_service_is_none(self):
        self.assertNone(
            "import websockets\n\n\nasync def prices(url):\n"
            "    async with websockets.connect(url) as ws:\n        return await ws.recv()\n"
        )

    def test_the_handlers_of_the_standard_library(self):
        handler = "class {}(http.server.BaseHTTPRequestHandler):\n    def do_{}(self):\n        self.send_response(200)\n"
        self.assertProtocol(handler.format("Proxy", "POST"), "HTTP server class Proxy", 1)
        self.assertNone(handler.format("Pages", "GET"))
        self.assertNone(handler.format("HealthHandler", "POST"))

    def test_pages_about_the_interface_are_none(self):
        self.assertNone(
            "def make(app):\n    app.add_api_route('/scalar', lambda: page(app), methods=['GET'])\n"
        )
        self.assertNone("@app.get('/openapi.json')\ndef described():\n    return {}\n")

    def test_a_file_signed_with_another_key(self):
        self.assertNone(
            "import httpx\n\n\ndef manifest(signing_key, hotkey, payload):\n"
            "    signature = signing_key.sign(payload).signature\n"
            "    return Manifest(hotkey=hotkey, signature=signature)\n"
        )

    def test_old_files_and_files_without_a_role_come_last(self):
        body = "class Task(bt.Synapse):\n    x: int = 0\n"
        self.put("common/old_protocol.py", body)
        self.assertVerdict("protocol", "pass", "common/old_protocol.py", 1)
        self.put("common/wire/protocol.py", "\n" + body)
        self.assertVerdict("protocol", "pass", "common/wire/protocol.py", 2)
        for name in ("common/old_protocol.py", "common/wire/protocol.py"):
            (self.root / name).unlink()
        route = "@app.post('/task')\ndef task(body):\n    return body\n"
        self.put("search/worlds.py", route)
        self.assertVerdict("protocol", "pass", "search/worlds.py", 2)
        self.put("subnet/validator/service.py", "\n" + route)
        self.assertVerdict("protocol", "pass", "subnet/validator/service.py", 3)

    def test_the_best_evidence_is_shown(self):
        self.put(
            "app/main.py",
            "@app.get('/health')\ndef health():\n    return 1\n\n\n@app.get('/prices')\ndef prices():\n    return 1\n",
        )
        self.put("examples/talk.py", "class Example(bt.Synapse):\n    x: int = 0\n")
        self.assertVerdict("protocol", "pass", "app/main.py", 7)
        self.put("net/protocol.py", "class Task(bt.Synapse):\n    x: int = 0\n")
        self.assertVerdict("protocol", "pass", "net/protocol.py", 1)

    def test_code_that_is_mostly_not_python(self):
        for name in ("miner", "chain"):
            self.put(f"crates/{name}/src/lib.rs", "pub fn run() {}\n")
        check = self.assertVerdict("protocol", "fail")
        for index in range(10):
            self.put(f"crates/net/src/part{index}.rs", "pub fn run() {}\n")
        check = self.assertVerdict("protocol", "warn", "crates/chain/src/lib.rs", 1)
        self.assertIn("12 Rust source files", check.summary)
        self.assertIn("not analysed", check.summary)
        self.assertFalse(check.hard_fail)


class TemplateTests(VerdictCase):
    """The official template's example is no subnet: it doubles a number and rewards the right double."""

    PROTOCOL = """import typing
import bittensor as bt


class {name}(bt.Synapse):
    {field}_input: int
    {field}_output: typing.Optional[int] = None

    def deserialize(self) -> int:
        return self.{field}_output
"""
    REWARD = """def reward(query: int, response: int) -> float:
    return 1.0 if response == query * 2 else 0


def get_rewards(self, query, responses):
    return [reward(query, response) for response in responses]
"""

    def setUp(self):
        super().setUp()
        (self.root / "reward.py").unlink()
        self.put("protocol.py", self.PROTOCOL.format(name="Dummy", field="dummy"))
        self.put("template/validator/reward.py", self.REWARD)
        self.put(
            "neurons/round.py", "from template.validator.reward import get_rewards\n\nprint(get_rewards)\n"
        )

    def test_the_untouched_example_stops_the_launch(self):
        check = self.assertVerdict("protocol", "fail", "protocol.py", 5)
        self.assertTrue(check.hard_fail)
        self.assertIn("official template's example", check.summary)
        check = self.assertVerdict("reward_logic", "fail", "template/validator/reward.py", 2)
        self.assertIn("official template's example", check.summary)
        self.assertEqual(run_audit(self.root).exit_code, 2)

    def test_a_tutorial_in_the_documents_is_no_protocol_of_the_subnet(self):
        self.put("docs/stream/protocol.py", self.PROTOCOL.format(name="Stream", field="text"))
        self.assertTrue(self.assertVerdict("protocol", "fail", "protocol.py", 5).hard_fail)

    def test_an_own_protocol_beside_a_leftover(self):
        self.put("app/protocol.py", self.PROTOCOL.format(name="Forecast", field="price"))
        self.assertVerdict("protocol", "pass", "app/protocol.py", 5)
        self.add_own_reward()
        self.assertVerdict("reward_logic", "pass", "app/scoring.py", 1)

    def test_the_name_dummy_alone_proves_nothing(self):
        self.put("protocol.py", self.PROTOCOL.format(name="Dummy", field="price"))
        self.assertVerdict("protocol", "pass", "protocol.py", 5)

    def test_own_scores_in_the_file_of_the_template(self):
        self.put("template/validator/reward.py", self.REWARD.replace("query * 2", "query"))
        self.assertVerdict("reward_logic", "pass", "template/validator/reward.py", 1)

    def add_own_reward(self):
        self.put(
            "app/scoring.py", "def score_miner(values, uid):\n    total = sum(values)\n    return total\n"
        )
        self.put("app/run.py", "from app.scoring import score_miner\n\nprint(score_miner([], 1))\n")


class MissingImportTests(VerdictCase):
    """A program that imports a file of its own repository that is not there cannot start."""

    def program(self, imports):
        path = self.root / "neurons/validator.py"
        self.original = getattr(self, "original", None) or path.read_text(encoding="utf-8")
        path.write_text(f"{imports}\n{self.original}", encoding="utf-8")
        self.put("app/__init__.py", "")
        self.put("app/scoring.py", "def total(values):\n    return sum(values)\n")
        alone = "def go():\n    pass\n\n\nif __name__ == '__main__':\n    from app.trial import run\n"
        self.put("app/runner.py", alone)

    def test_two_folders_of_one_name(self):
        self.put("tools/app/__init__.py", "")
        self.put("tools/app/rubrics.py", "QUESTIONS = []\n")
        self.program("from app.rubrics import QUESTIONS")
        self.assertVerdict("validator_entrypoint", "pass")

    def test_a_missing_file_of_an_own_package(self):
        self.program("from app.rubrics import QUESTIONS")
        check = self.assertVerdict("validator_entrypoint", "warn", "neurons/validator.py")
        self.assertFalse(check.hard_fail)
        self.assertIn("app.rubrics", check.summary)
        self.assertIn(("neurons/validator.py", 1), [(one.path, one.line) for one in check.evidence])

    def test_a_missing_file_behind_an_own_module(self):
        self.program("from app.scoring import total")
        self.put("app/scoring.py", "from .weights import W\n\n\ndef total(values):\n    return W\n")
        check = self.assertVerdict("validator_entrypoint", "warn")
        self.assertIn(("app/scoring.py", 1), [(one.path, one.line) for one in check.evidence])

    def test_imports_that_can_work(self):
        for imports in (
            "from app.scoring import total",
            "from app import scoring",
            "import app.scoring",
            "import json, numpy.linalg",
            "try:\n    from app.local import KEY\nexcept ImportError:\n    KEY = None",
            "def late():\n    from app.local import KEY\n    return KEY",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app.types import Kind",
            "from app.service_pb2 import Request",  # made when it is built
            "from app._version import version",
            "from app.runner import go",
        ):
            with self.subTest(imports=imports):
                self.program(imports)
                self.assertVerdict("validator_entrypoint", "pass")

    def test_an_installed_package_with_the_name_of_a_folder(self):
        self.put("alembic/env.py", "print(1)\n")
        self.program("from alembic.config import Config")
        self.assertVerdict("validator_entrypoint", "pass")  # the folder is no package
        self.put("alembic/__init__.py", "")
        self.assertVerdict("validator_entrypoint", "warn")
        self.put("requirements.txt", "bittensor==11.3.16\nalembic==1.13.0\n")
        self.assertVerdict("validator_entrypoint", "pass")


class RewardTests(VerdictCase):
    """The function that scores the miners, not one that only has the word in its name."""

    BODY = "    total = sum(values)\n    return total\n"

    def setUp(self):
        super().setUp()
        (self.root / "reward.py").unlink()
        self.put("README.md", "# Demo\n")
        (self.root / "docs/mechanism.md").unlink()
        self.assertVerdict("reward_logic", "fail")

    def add(self, name, *functions):
        self.put(name, "\n\n".join(f"def {function}:\n{self.BODY}" for function in functions))
        names = [function.split("(")[0] for function in functions]
        self.put("app/uses/" + name.replace("/", "_"), "\n".join(f"print(part.{one}([]))" for one in names))

    def test_a_function_that_nothing_uses_is_no_scoring(self):
        self.put("app/rewards.py", f"def compute_rewards(values):\n{self.BODY}")
        check = self.assertVerdict("reward_logic", "warn", "app/rewards.py", 1)
        self.assertIn("nothing in the repository uses", check.summary)
        self.put("tests/test_rewards.py", "from app.rewards import compute_rewards\n\ncompute_rewards([])\n")
        self.assertVerdict("reward_logic", "warn", "app/rewards.py", 1)
        self.put("app/round.py", "from app.rewards import compute_rewards\n\nprint(compute_rewards([]))\n")
        check = self.assertVerdict("reward_logic", "pass", "app/rewards.py", 1)
        self.assertNotIn("uses", check.summary)

    def test_a_function_in_use_comes_before_a_clearer_one_that_is_not(self):
        self.put("app/scoring/rewards.py", f"def compute_miner_rewards(values):\n{self.BODY}")
        self.add("app/part.py", "update_scores(values)")
        self.assertVerdict("reward_logic", "pass", "app/part.py", 1)

    def test_a_handler_is_used_by_its_framework(self):
        self.put("app/rewards.py", f"@celery.task\ndef compute_rewards(values):\n{self.BODY}")
        self.assertVerdict("reward_logic", "pass", "app/rewards.py", 2)

    def test_the_scoring_module_comes_first(self):
        self.add("app/cache/content.py", "refresh_rewarded(values)")
        self.add("app/validator.py", "update_scores(values, uids)")
        self.add("app/scripts/plots.py", "compute_scores(values, uids)")
        self.assertVerdict("reward_logic", "pass", "app/validator.py", 1)
        self.add("app/evaluation/rewards.py", "latest_payout(values)", "combine_miner_rewards(values)")
        self.assertVerdict("reward_logic", "pass", "app/evaluation/rewards.py", 6)

    def test_a_function_about_miners_comes_first(self):
        self.add("app/scoring/base.py", "score_batch(values)", "score_answers(values, hotkey)")
        check = self.assertVerdict("reward_logic", "pass", "app/scoring/base.py", 6)
        self.assertEqual(check.evidence[0].message, "function score_answers")

    def test_a_script_is_the_last_choice(self):
        self.add("scripts/bench.py", "score_miner(values)")
        self.assertVerdict("reward_logic", "pass", "scripts/bench.py", 1)
        self.add("app/koth.py", "compute_weights(values)")
        self.assertVerdict("reward_logic", "pass", "app/koth.py", 1)

    def test_words_that_do_not_score(self):
        for function in (
            "plot_penalties(values)",
            "mark_media_rewarded(values)",
            "_load_config_for_scoring(values)",
            "submit_benchmark_score(values)",
            "report_cycle_scores(values)",
            "get_cached_score(values)",
        ):
            with self.subTest(function=function):
                self.add("app/part.py", function)
                check = self.assertVerdict("reward_logic", "warn", "app/part.py", 1)
                self.assertIn("not confirmed", check.summary)

    def test_a_question_about_scores_is_no_candidate(self):
        for function in ("is_span_scoring(values)", "should_score(values)", "has_scores(values)"):
            self.add("app/part.py", function)
            self.assertVerdict("reward_logic", "fail")

    def test_the_total_of_a_score_class(self):
        self.put(
            "app/types.py",
            "class BenchmarkScore:\n    def compute_total(self, a, b):\n        return 0.4 * a + 0.6 * b\n",
        )
        self.put("app/round.py", "print(best.compute_total(1, 2))\n")
        self.assertVerdict("reward_logic", "pass", "app/types.py", 2)

    def test_the_code_of_the_template_comes_after_the_own(self):
        self.add("app/base/validator.py", "update_scores(values, uids)")
        self.assertVerdict("reward_logic", "pass", "app/base/validator.py", 1)
        self.add("app/scoring/cliques.py", "get_scores(values)")
        self.assertVerdict("reward_logic", "pass", "app/scoring/cliques.py", 1)

    def test_scores_that_are_only_handed_on(self):
        self.add("app/validator_api_client.py", "get_miner_scores(values)")
        self.assertVerdict("reward_logic", "warn", "app/validator_api_client.py", 1)
        (self.root / "app/validator_api_client.py").unlink()
        self.add("app/db/queries.py", "get_scores(values)")
        self.assertVerdict("reward_logic", "warn", "app/db/queries.py", 1)
        self.add("app/scoring.py", "get_scores(values)")
        self.assertVerdict("reward_logic", "pass", "app/scoring.py", 1)

    def test_a_property_or_a_helper_inside_a_function(self):
        self.put(
            "app/run.py",
            "class Run:\n    @property\n    def score(self):\n        total = self.a + self.b\n        return total\n\n\n"
            "def order(runs):\n    def score(run):\n        return run.a * run.b\n\n    return sorted(runs, key=score)\n",
        )
        self.assertNotEqual(run_audit(self.root).check("reward_logic").status, "pass")

    def test_the_weights_of_a_model_are_no_reward(self):
        for function in (
            "init_weights(values)",
            "apply_weights(values)",
            "build_weights_blob(values)",
            "compute_model_weights(values)",
            "set_weights(values)",
            "load_weights(values)",
        ):
            self.add("app/part.py", function)
            self.assertVerdict("reward_logic", "fail")

    def test_code_that_is_mostly_not_python(self):
        for index in range(8):
            self.put(f"internal/part{index}.go", "package internal\n")
        check = self.assertVerdict("reward_logic", "warn", "internal/part0.go", 1)
        self.assertIn("8 Go source files", check.summary)
        self.add("app/part.py", "submit_score(values)")
        self.assertVerdict("reward_logic", "warn", "internal/part0.go", 1)

    def test_a_mention_in_the_documentation(self):
        self.put("tests/fixtures/README.md", "The scoring is explained here.\n")
        self.assertVerdict("reward_logic", "fail")
        self.put("docs/mechanism.md", "# Mechanism\n\nThe scoring is explained here.\n")
        self.assertVerdict("reward_logic", "warn", "docs/mechanism.md", 3)


class MechanismTests(VerdictCase):
    """How miners are scored has to be explained in a document, not named in a drawing or in a log."""

    TEXT = "Validators score every answer of a miner and share the emission by the mean of the last ten rounds.\n"

    def setUp(self):
        super().setUp()
        self.put("README.md", "# Demo\n")
        (self.root / "docs/mechanism.md").unlink()
        self.assertVerdict("mechanism_docs", "fail")

    def test_a_drawing_a_command_or_a_requirement_explains_nothing(self):
        self.put(
            "README.md",
            "# Demo\n\n```mermaid\ngraph\n  C -->|emission to miners| M\n```\n\n"
            "```bash\n# the scoring pipeline\npytest tests/scoring/test_pipeline.py tests/scoring/test_weights.py -q\n```\n"
            + "\nThe service starts by itself and writes its state into the folder that the settings name. "
            * 2
            + "\n",
        )
        self.put(
            "agent/requirements.txt",
            "# listed to show the mechanism\nbittensor==10.5.0\nnumpy==2.0.0\npandas==2.2.0\ntorch==2.4.0\n"
            "requests==2.32.0\naiohttp==3.10.0\nfastapi==0.115.0\n",
        )
        self.assertVerdict("mechanism_docs", "fail")

    def test_the_words_that_headings_use(self):
        for heading in (
            "How incentives work",
            "Scoring &amp; Rewards",
            "Stage 5: Reward distribution",
            "Emissions",
            "Tokenomics",
        ):
            self.put("README.md", f"# Demo\n\n## {heading}\n\n{self.TEXT}")
            self.assertVerdict("mechanism_docs", "pass", "README.md", 3)

    def test_how_it_works_counts_when_it_names_the_scores(self):
        self.put(
            "README.md",
            "# Demo\n\n## How it works\n\n1. **Miners** hand in an agent\n2. **Validators** run it on hidden tasks\n"
            "3. **Scoring** gives 1 for a right answer and 0 for a wrong one\n4. The best agent earns the emission\n",
        )
        self.assertVerdict("mechanism_docs", "pass", "README.md", 3)
        steps = "The miner takes a layer of the model, trains it on its own data and uploads the result. " * 2
        self.put("README.md", f"# Demo\n\n## How it works\n\n{steps}\n")
        self.assertVerdict("mechanism_docs", "fail")

    def test_the_mechanism_of_something_else(self):
        price = (
            "You are charged the hourly rate of the machine that runs your program, and nothing for its start. "
            * 2
        )
        self.put("README.md", f"# Demo\n\n## Billable items and mechanism\n\n{price}\n")
        self.assertVerdict("mechanism_docs", "fail")

    def test_the_document_that_readers_are_led_to_comes_first(self):
        self.put("notes/scores.md", f"# Notes\n\n## Scoring\n\n{self.TEXT}")
        self.assertVerdict("mechanism_docs", "pass", "notes/scores.md", 3)
        self.put("docs/scoring.md", f"# How it is done\n\n{self.TEXT}")
        self.assertVerdict("mechanism_docs", "pass", "docs/scoring.md", 1)
        self.put("README.md", f"# Demo\n\n[Miners](docs/miner.md)\n\n## Rewards\n\n{self.TEXT}")
        self.assertVerdict("mechanism_docs", "pass", "README.md", 5)
        self.put("docs/overview.md", f"# Demo: protocol and incentive mechanism\n\n{self.TEXT}")
        self.put("README.md", f"# Demo\n\n[Read this](docs/overview.md)\n\n## Rewards\n\n{self.TEXT}")
        self.assertVerdict("mechanism_docs", "pass", "docs/overview.md", 1)

    def test_records_of_the_work_come_last(self):
        self.put("STATE.md", f"# Live reward launch\n\n{self.TEXT}")
        self.put("DEPLOY.md", f"# Deploy\n\n## Historical 13 November update: scoring\n\n{self.TEXT}")
        self.assertVerdict("mechanism_docs", "warn", "DEPLOY.md")
        self.put("decisions/0041-scoring.md", f"# Scoring by series\n\n{self.TEXT}")
        self.put("README.md", "# Demo\n\nSee [the decision](decisions/0041-scoring.md).\n")
        self.assertVerdict("mechanism_docs", "pass", "decisions/0041-scoring.md", 1)
        self.put("docs/guide.md", f"# Guide\n\n## Scoring\n\n{self.TEXT}")
        self.assertVerdict("mechanism_docs", "pass", "docs/guide.md", 3)

    def test_how_to_look_at_rewards_is_no_explanation(self):
        look = (
            "Open the dashboard, choose your key and read the two numbers in the table on the right side. "
            * 2
        )
        for heading in (
            "Step 6: Check your rewards",
            "8. Get emissions flowing",
            "15. Verify your incentive mechanism",
        ):
            with self.subTest(heading=heading):
                self.put("README.md", f"# Demo\n\n## {heading}\n\n{look}\n")
                self.assertVerdict("mechanism_docs", "warn", "README.md", 3)

    def test_how_to_write_one_is_no_explanation(self):
        for heading in ("Writing your own incentive mechanism", "3. Implement your reward function"):
            with self.subTest(heading=heading):
                self.put("README.md", f"# Demo\n\n## {heading}\n\n{self.TEXT}")
                self.assertVerdict("mechanism_docs", "warn", "README.md", 3)
        self.put("docs/scoring.md", f"# Write your own scoring\n\n{self.TEXT}")
        self.assertVerdict("mechanism_docs", "warn")
        self.put("README.md", f"# Demo\n\n## Design of the reward\n\n{self.TEXT}")
        self.assertVerdict("mechanism_docs", "pass", "README.md", 3)

    def test_the_header_of_a_documentation_page(self):
        self.put(
            "docs/pages/lifecycle.md",
            "---\ntitle: Lifecycle\ntags: [submission, scoring, incentives]\n---\n\n"
            + "The program is packed, uploaded and started by the service on the next day. " * 3
            + "\n",
        )
        self.assertVerdict("mechanism_docs", "fail")
        self.put(
            "docs/pages/lifecycle.md", f"---\ntitle: 'Incentive Mechanism'\ntags: [demo]\n---\n\n{self.TEXT}"
        )
        self.assertVerdict("mechanism_docs", "pass", "docs/pages/lifecycle.md", 1)

    def test_a_short_section_and_a_mention(self):
        self.put("README.md", "# Demo\n\nThe scoring is secret.\n\n## Scoring\n\nTo be written.\n")
        check = self.assertVerdict("mechanism_docs", "warn", "README.md", 5)
        self.assertIn("thin", check.summary)
        self.put("README.md", "# Demo\n\nThe store keeps counters and ranked scores.\n")
        self.assertVerdict("mechanism_docs", "fail")
        self.put("README.md", "# Demo\n\nThe agent is scored by the validator.\n")
        check = self.assertVerdict("mechanism_docs", "warn", "README.md", 3)
        self.assertIn("mentioned", check.summary)
        self.put("docs/scoring.md", "# Scoring\n\nTo be written.\n")
        check = self.assertVerdict("mechanism_docs", "warn", "docs/scoring.md", 1)
        self.assertIn("too short", check.summary)


class AntiGamingTests(VerdictCase):
    """A control is code that looks for cheating or decides by it, not a word in a comment or a log."""

    BODY = "    total = sum(values)\n    return total\n"

    def setUp(self):
        super().setUp()
        self.put("README.md", "# Demo\n")
        (self.root / "docs/mechanism.md").unlink()
        self.assertVerdict("anti_gaming", "fail")

    def add(self, name, *functions):
        self.put(name, "\n\n".join(f"def {function}:\n{self.BODY}" for function in functions))

    def test_the_same_words_about_other_things(self):
        self.put(
            "app/client.py",
            "import os\n\nRATE_LIMIT_RETRIES = 3  # the rate limit of the service\n\n\n"
            "def replay(journal):\n    '''Replays the journal; outliers are kept.'''\n"
            "    return [line for line in journal if line]\n\n\n"
            "def reject_duplicate_keys(pairs):\n    found = dict(pairs)\n    if len(found) < len(pairs):\n"
            "        raise ValueError('duplicate key')\n    return found\n\n\n"
            "def dedupe_batches(batches):\n    return list(dict.fromkeys(batches))\n\n\n"
            "def seal(cipher, text):\n    nonce = os.urandom(12)\n    return nonce + cipher.encrypt(nonce, text)\n\n\n"
            "def blacklist(synapse):\n    return synapse.dendrite.hotkey not in synapse.known\n\n\n"
            "def twin(model, folder):\n    if model.copied:\n        return model\n    return model.model_copy()\n\n\n"
            "def memory(extra_model_copies, size):\n    return size * extra_model_copies if extra_model_copies else size\n",
        )
        self.assertVerdict("anti_gaming", "fail")
        self.put(
            "app/status.py",
            "def show(status, blob):\n    if status.get('attestation_checked_at'):\n        print('checked')\n"
            "    if not blob:\n        raise AttestationPayloadDecodeError('no end')\n",
        )
        self.assertVerdict("anti_gaming", "fail")

    def test_functions_that_look_for_cheating(self):
        for function in (
            "find_duplicate_submissions(values)",
            "is_duplicate(values, miner_uid)",
            "detect_weight_copying(values)",
            "is_plagiarized(values)",
            "sybil_score(values)",
            "collusion_groups(values)",
            "reject_tampered(values)",
            "is_banned(values, hotkey)",
            "disqualify(values, miner)",
            "verify_attestation(values)",
            "validate_commit_reveal(values)",
            "check_nonce(values, nonce)",
        ):
            self.add("app/judge.py", function)
            check = self.assertVerdict("anti_gaming", "pass", "app/judge.py", 1)
            self.assertIn(function.split("(")[0], check.evidence[0].message)

    def test_a_condition_or_an_error_decides(self):
        for body, line in (
            (
                "class Judge:\n    MAX_DUPLICATE_RATE = 1.0\n\n    def judge(self, duplicate_rate):\n"
                "        if duplicate_rate > self.MAX_DUPLICATE_RATE:\n            return 0.0\n        return 1.0\n",
                5,
            ),
            (
                "def accept(script, known):\n    if script.digest in known:\n"
                "        raise DuplicateUploadError(script.name)\n    return script\n",
                3,
            ),
            (
                "def weigh(score, key, banned_hotkeys):\n    return 0.0 if key in banned_hotkeys else score\n",
                2,
            ),
            (
                "def fresh(request, seen):\n    if request.nonce in seen:\n        return False\n    return True\n",
                2,
            ),
        ):
            self.put("app/judge.py", body)
            self.assertVerdict("anti_gaming", "pass", "app/judge.py", line)

    def test_the_decision_comes_before_the_machinery(self):
        self.put(
            "app/dedup_pool.py",
            "class DedupPool:\n    def run(self, jobs):\n        done = [job() for job in jobs]\n        return done\n",
        )
        self.assertVerdict("anti_gaming", "pass", "app/dedup_pool.py", 1)
        self.put(
            "app/store.py",
            "MAX_DUPLICATE_RATE = 1.0\n\n\ndef judge(duplicate_rate):\n"
            "    if duplicate_rate > MAX_DUPLICATE_RATE:\n        return 0.0\n    return 1.0\n",
        )
        self.assertVerdict("anti_gaming", "pass", "app/store.py", 5)
        self.put(
            "app/plagiarism/manager.py",
            "def plagiarism_groups(store):\n    plagiarism_scores = store.latest\n    if plagiarism_scores is None:\n"
            "        return []\n    return sorted(plagiarism_scores)\n",
        )
        self.assertVerdict("anti_gaming", "pass", "app/plagiarism/manager.py", 1)

    def test_commit_reveal_through_the_chain(self):
        for call in (
            "set_reveal_commitment(wallet=wallet, data=text)",
            "get_all_revealed_commitments(netuid=1)",
            "commit_weights(wallet=wallet, salt=text)",
        ):
            self.put("app/chain.py", f"def hand_in(subtensor, wallet, text):\n    return subtensor.{call}\n")
            check = self.assertVerdict("anti_gaming", "pass", "app/chain.py", 2)
            self.assertIn("commit-reveal", check.summary)

    def test_empty_names_control_nothing(self):
        self.put(
            "app/judge.py",
            "def check_sybil(miners):\n    pass\n\n\nclass PlagiarismDetector:\n    '''Later.'''\n\n\n"
            "class DuplicateSubmissionError(ValueError):\n    pass\n\n\n"
            "class AttestationError(ValueError):\n    def __init__(self, text):\n        super().__init__(text)\n",
        )
        self.assertVerdict("anti_gaming", "warn", "app/judge.py", 1)

    def test_the_strongest_sign_comes_first(self):
        self.add("app/messages.py", "send_plagiarism_notice(values)")
        self.assertVerdict("anti_gaming", "pass", "app/messages.py", 1)
        self.add("scripts/plagiarism.py", "find_plagiarism(values)")
        self.add("tests/test_judge.py", "check_plagiarism(values)")
        self.assertVerdict("anti_gaming", "pass", "app/messages.py", 1)
        self.add("app/plagiarism/manager.py", "get_plagiarism_groups(values)", "plagiarism_scores(values)")
        self.add("app/requests.py", "check_nonce(values, nonce)")
        self.assertVerdict("anti_gaming", "pass", "app/plagiarism/manager.py", 6)

    def test_whom_a_miner_answers_is_the_miner_s_choice(self):
        self.put(
            "neurons/miner_filter.py",
            "def allowed(hotkey, blacklisted_hotkeys):\n    if hotkey in blacklisted_hotkeys:\n"
            "        return False\n    return True\n",
        )
        self.assertVerdict("anti_gaming", "fail")
        self.put(
            "validator/filter.py",
            "def allowed(hotkey, blacklisted_hotkeys):\n    if hotkey in blacklisted_hotkeys:\n"
            "        return False\n    return True\n",
        )
        self.assertVerdict("anti_gaming", "pass", "validator/filter.py", 2)

    def test_only_a_comment_or_a_document(self):
        self.put(
            "app/types.py", "LIMIT = 3\n# copies of a submission are rejected by the service (anti-gaming)\n"
        )
        check = self.assertVerdict("anti_gaming", "warn", "app/types.py", 2)
        self.assertIn("comment", check.summary)
        self.put("tests/fixtures/README.md", "Sybil attacks are handled.\n")
        self.assertVerdict("anti_gaming", "warn", "app/types.py", 2)
        self.put("docs/rules.md", "# Rules\n\nPlagiarism leads to a ban.\n")
        self.assertVerdict("anti_gaming", "warn", "docs/rules.md", 3)

    def test_code_that_is_mostly_not_python(self):
        for index in range(8):
            self.put(f"internal/part{index}.go", "package internal\n")
        check = self.assertVerdict("anti_gaming", "warn", "internal/part0.go", 1)
        self.assertIn("8 Go source files", check.summary)
        self.add("app/judge.py", "find_duplicate_submissions(values)")
        self.assertVerdict("anti_gaming", "pass", "app/judge.py", 1)


class NetuidTests(VerdictCase):
    """The NetUID is a number or an environment variable, and the line shown names it."""

    def setUp(self):
        super().setUp()
        self.put("README.md", "# Demo\n")
        (self.root / "docs/mechanism.md").unlink()
        self.assertVerdict("deployment_netuid", "fail")

    def assertEach(self, status, cases, message=""):
        for name, body, line in cases:
            with self.subTest(name=name, body=body):
                self.put(name, body)
                try:
                    check = self.assertVerdict("deployment_netuid", status, name, line)
                    self.assertIn(message, check.evidence[0].message)
                finally:
                    (self.root / name).unlink()

    def test_the_word_alone_is_no_value(self):
        run = "# Run\n\n```bash\npython neurons/miner.py --netuid {}\n```\n"
        cases = (
            ("app/config.py", "class Snapshot:\n    netuid: int\n", 2),
            (
                "app/chain.py",
                "def read(chain, config):\n    return chain.metagraph(netuid=config.netuid)\n",
                2,
            ),
            ("app/limits.py", "# wallet and netuid come from the command line\nLIMIT = 3\n", 1),
            (
                "app/options.py",
                "def add(parser):\n    parser.add_argument('--netuid', type=int, required=True)\n",
                2,
            ),
            ("app/unset.py", "WALLET = 'demo'\nnetuid: int = 0\n", 2),
            ("app/sync.py", "def start(sync, config):\n    return sync({config.netuid: 20 * 60})\n", 2),
            ("docs/run.md", "# Run\n\nThe netuid is the number of the subnet.\n", 3),
            ("docs/start.md", run.format("<your netuid>"), 4),
            ("docs/begin.md", run.format("YOUR_NETUID"), 4),
            ("tests/test_chain.py", "NETUID = 34\n", 1),
        )
        self.assertEach("warn", cases)

    def test_the_ways_to_give_the_number(self):
        compose = "services:\n  validator:\n    image: demo\n    environment:\n      - NETUID={}\n"
        cases = (
            (".env.example", "WALLET=demo\nBT_NETUID=34\n", 2),
            ("env.validator.example", "WALLET=demo\n#NETUID=34\n", 2),
            ("docker-compose.yml", compose.format("34"), 5),
            ("docker-compose.yml", compose.format("${NETUID:-34}"), 5),
            ("validator.yaml", "chain:\n  netuid: 34  # mainnet\n", 2),
            ("config.yaml", "bittensor:\n  subnet_id: 34\n", 2),
            ("chain.toml", 'network = "finney"\nnetuid = 34\n', 2),
            ("validator.service", "[Service]\nEnvironment=NETUID=34\n", 2),
            ("start.sh", "set -e\nexec python neurons/miner.py --netuid=34\n", 2),
            ("app/config.py", "WALLET = 'demo'\nDEFAULT_NETUID = 34\n", 2),
            ("app/config.py", "WALLET = 'demo'\nMAINNET_UID = 34\n", 2),
            ("app/config.py", "class Settings:\n    netuid: int = 34\n", 2),
            ("app/config.py", "import os\nNETUID = int(os.getenv('NETUID', '34'))\n", 2),
            ("app/config.py", "NETWORKS = {\n    'finney': {'netuid': 34},\n}\n", 2),
            ("app/config.py", "def fill(config):\n    config.netuid = 34\n", 2),
            (
                "app/config.py",
                "def add(parser):\n    parser.add_argument('--netuid', type=int, help='Subnet', default=34)\n",
                2,
            ),
            (
                "app/config.py",
                "def add(parser):\n    parser.add_argument(\n        '--netuid',\n        type=int,\n"
                "        default=34,\n    )\n",
                5,
            ),
            ("docs/run.md", "# Run\n\nRegister a hotkey on NetUID **34**.\n", 3),
            ("docs/run.md", "# Run\n\n- `--netuid`: the subnet (default: 34)\n", 3),
            ("docs/run.md", "# Run\n\n```bash\nbtcli subnet register --netuid 34\n```\n", 4),
        )
        self.assertEach("pass", cases, "NetUID 34")

    def test_an_environment_variable(self):
        cases = (
            ("app/config.py", "import os\n\nNETUID = os.environ['BT_NETUID']\n", 3),
            ("app/config.py", "import click\n\nLAST = click.option('--netuid', envvar='NETUID')\n", 3),
            ("start.sh", 'set -e\nexec python neurons/miner.py --netuid "$NETUID"\n', 2),
            ("start.sh", 'set -e\n: "${NETUID:?set NETUID in .env}"\n', 2),
            (".env.example", "WALLET=demo\nNETUID=\n", 2),
        )
        self.assertEach("pass", cases, "environment variable")

    def test_the_number_that_most_files_name(self):
        self.put(".env.miner.template", "BT_NETUID=379\n")
        self.assertVerdict("deployment_netuid", "pass", ".env.miner.template", 1)
        self.put("app/cli.py", "import click\n\nLAST = click.option('--netuid', default=34)\n")
        self.put("scripts/register.sh", "btcli subnet register --netuid 34\n")
        self.assertVerdict("deployment_netuid", "pass", "app/cli.py", 3)
        self.put("docs/plans/2026-08-06-bridge.md", "# Bridge\n\nThe emission of netuid 34 moves.\n")
        self.assertVerdict("deployment_netuid", "pass", "app/cli.py", 3)
        self.put(
            "docs/miner.md",
            "# Miner\n\nMainnet is netuid 34.\n\n```bash\nbtcli s register --netuid 34\n```\n",
        )
        self.assertVerdict("deployment_netuid", "pass", "docs/miner.md", 6)
        self.put("validator/.env.example", "NETUID=34\n")
        self.assertVerdict("deployment_netuid", "pass", "validator/.env.example", 1)

    def test_the_test_network_comes_last(self):
        self.put(
            "docs/miner.md",
            "# Miner\n\n```bash\nbtcli s register --network test --netuid 241   # testnet\n"
            "btcli s register --netuid 56                   # mainnet\n```\n",
        )
        self.put("tools/create.py", "def create(network):\n    netuid = 241 if network == 'test' else 56\n")
        self.put("chain.testnet.toml", "netuid = 241\n")
        self.assertVerdict("deployment_netuid", "pass", "docs/miner.md", 5)
        for name in ("cache", "queue"):  # called the test network's number in the document
            self.put(f"app/{name}.py", "def size(NETUID):\n    return 5 if NETUID == 241 else 9\n")
        self.assertVerdict("deployment_netuid", "pass", "docs/miner.md", 5)

    def test_the_best_place_of_the_number(self):
        self.put("app/config.py", "NETUID = 5\n")
        self.put(".env.example", "# The client of the service (Finney NETUID 5)\nTOKEN=\n")
        self.assertVerdict("deployment_netuid", "pass", "app/config.py", 1)
        self.put("miner/miner-example.env", "NETUID=5\n")
        self.assertVerdict("deployment_netuid", "pass", "miner/miner-example.env", 1)
        (self.root / "miner/miner-example.env").unlink()
        self.put("DEPLOY.md", "# Deploy\n\n```bash\npython deploy.py --netuid 5\n```\n")
        self.put("README.md", "# Demo\n\n```bash\nexport NETUID=5\n```\n")
        self.assertVerdict("deployment_netuid", "pass", "README.md", 4)

    def test_other_languages_come_last(self):
        self.put("cli/src/network.rs", "pub const TESTNET_NETUID: u16 = 482;\n")
        self.assertVerdict("deployment_netuid", "pass", "cli/src/network.rs", 1)
        self.put("docs/miner.md", "# Miner\n\nThe subnet (netuid 28 mainnet, 482 testnet).\n")
        self.assertVerdict("deployment_netuid", "pass", "docs/miner.md", 3)

    def test_only_the_name_of_the_subnet(self):
        for title in ("# Demo (SN34)\n", "# Demo\n\nDemo is Bittensor subnet 34.\n"):
            with self.subTest(title):
                self.put("README.md", title)
                check = self.assertVerdict("deployment_netuid", "warn", "README.md", title.count("\n"))
                self.assertIn("by its number", check.summary)


class DependencyTests(VerdictCase):
    """Whether every declared requirement says which version it needs, itself or in a lock file."""

    PROJECT = (
        '[project]\nname = "demo-net"\nversion = "1"\n'
        'dependencies = [\n  "bittensor>=10,<11",\n  "httpx",\n  "scikit_learn[extra]",\n]\n'
    )

    def lines(self, *rows):
        self.put("requirements.txt", "\n".join(("bittensor==10.5.0", *rows)) + "\n")

    def test_a_lock_file_fixes_the_versions(self):
        (self.root / "requirements.txt").unlink()
        self.put("services/validator/pyproject.toml", self.PROJECT)
        check = self.assertVerdict("deps_versioned", "warn", "services/validator/pyproject.toml", 6)
        self.assertIn("2 of 3 declared requirements", check.summary)
        locks = (
            ("uv.lock", '[[package]]\nname = "{}"\nversion = "1.0"\n'),
            ("services/validator/poetry.lock", '[[package]]\nname = "{}"\nversion = "1.0"\n'),
            ("services/pdm.lock", '[[package]]\nname = "{}"\nversion = "1.0"\n'),
            ("pylock.toml", '[[packages]]\nname = "{}"\nversion = "1.0"\n'),
            ("Pipfile.lock", '{{\n  "default": {{\n    "{}": {{"version": "==1.0"}}\n  }}\n}}\n'),
        )
        for name, entry in locks:
            with self.subTest(name):
                self.put(name, entry.format("httpx"))
                check = self.assertVerdict("deps_versioned", "warn", "services/validator/pyproject.toml", 7)
                self.assertIn("1 of 3 declared requirements", check.summary)
                both = entry.replace("{}", "httpx") + entry.replace("{}", "scikit-learn")
                if name == "Pipfile.lock":
                    both = '{"default": {"httpx": {"version": "==1"}, "Scikit.Learn": {"version": "==1"}}}'
                self.put(name, both)
                check = self.assertVerdict("deps_versioned", "pass", "services/validator/pyproject.toml", 5)
                self.assertIn(f"2 of them in {name}", check.summary)
                (self.root / name).unlink()
        large = "".join(f'[[package]]\nname = "filler{n}"\nversion = "1.0"\n' for n in range(25_000))
        names = "".join(f'[[package]]\nname = "{n}"\nversion = "1"\n' for n in ("httpx", "scikit-learn"))
        self.put("uv.lock", large + names)
        self.assertGreater((self.root / "uv.lock").stat().st_size, 1_000_000)
        self.assertVerdict("deps_versioned", "pass")
        (self.root / "uv.lock").unlink()
        self.put("services/miner/uv.lock", names)
        self.assertVerdict("deps_versioned", "warn")

    def test_somebody_else_s_manifest_does_not_count(self):
        for name in ("external_tools/fold/pyproject.toml", "tests/fixtures/agent/pyproject.toml"):
            self.put(name, self.PROJECT)
        self.assertVerdict("deps_versioned", "pass", "requirements.txt", 1)
        (self.root / "requirements.txt").unlink()
        check = self.assertVerdict("deps_versioned", "fail")
        self.assertIn("No requirements.txt", check.summary)

    def test_requirements_with_hashes(self):
        self.put(
            "requirements.txt",
            "\ufeffbittensor==10.5.0 \\\n    --hash=sha256:aaaa \\\n    --hash=sha256:bbbb\n"
            "requests==2.32.0 --hash=sha256:cccc\n",
        )
        check = self.assertVerdict("deps_versioned", "pass", "requirements.txt", 1)
        self.assertIn("All 2 declared requirements", check.summary)

    def test_requirements_that_are_addresses(self):
        repository = "https://example.com/org/demo.git"
        named = (
            f"demo @ git+{repository}@v1.2",
            f"demo @ git+{repository}@0123456789abcdef0123456789abcdef01234567#subdirectory=a",
            f"git+{repository}@1.0.13#egg=demo",
            f"-e git+{repository}@v1#egg=demo",
            "demo @ https://example.com/demo-1.2-py3-none-any.whl",
            "https://example.com/demo-1.2.tar.gz#sha256=0123",
            "demo @ https://example.com/org/demo/archive/refs/tags/v1.zip",
        )
        for row in named:
            with self.subTest(row):
                self.lines(row)
                check = self.assertVerdict("deps_versioned", "pass")
                self.assertIn("All 2 declared requirements", check.summary)
        for row, message in (
            (f"demo @ git+{repository}", "without version"),
            ("git+ssh://git@example.com/org/demo.git", "without version"),
            (f"demo @ git+{repository}@main", "follows a branch"),
            (f"git+{repository}@refs/heads/work#egg=demo", "follows a branch"),
        ):
            with self.subTest(row):
                self.lines(row)
                check = self.assertVerdict("deps_versioned", "warn", "requirements.txt", 2)
                self.assertIn("1 of 2 declared requirements", check.summary)
                self.assertIn(message, check.evidence[0].message)

    def test_a_lock_file_says_which_commit_of_a_branch(self):
        self.put("uv.lock", '[[package]]\nname = "demo"\nversion = "1.0"\n')
        self.lines("demo @ git+https://example.com/org/demo.git@main")
        self.assertVerdict("deps_versioned", "warn", "requirements.txt", 2)  # pip reads no uv.lock
        (self.root / "requirements.txt").unlink()
        self.put(
            "pyproject.toml",
            '[project]\nname = "x"\nversion = "1"\n'
            'dependencies = ["demo @ git+https://example.com/org/demo.git@main"]\n',
        )
        self.assertVerdict("deps_versioned", "pass", "pyproject.toml", 4)

    def test_the_project_s_own_packages_are_no_requirements(self):
        self.put(
            "pyproject.toml",
            '[project]\nname = "demo-net"\nversion = "1"\n'
            'dependencies = ["numpy (>=2.2,<3)", "common", "wire", "tool", "kit @ file:///${ROOT}/../kit"]\n'
            '[project.optional-dependencies]\nall = ["demo_net[dev,test]"]\n'
            '[tool.uv.sources]\ncommon = { workspace = true }\nwire = [{ path = "../wire" }]\n'
            'tool = { git = "https://example.com/org/tool", tag = "v1" }\n',
        )
        (self.root / "requirements.txt").unlink()
        check = self.assertVerdict("deps_versioned", "pass", "pyproject.toml", 4)
        self.assertIn("All 2 declared requirements", check.summary)
        self.lines("-e ../kit", "./packages/wire", "-e .")
        check = self.assertVerdict("deps_versioned", "pass")
        self.assertIn("All 3 declared requirements", check.summary)

    def test_an_included_file_counts_once_and_only_inside_the_repository(self):
        self.put("requirements-dev.txt", "-r requirements.txt\npytest==8.0\n")
        check = self.assertVerdict("deps_versioned", "pass", "requirements.txt", 1)
        count = int(check.summary.split()[1])
        (self.root / "requirements-dev.txt").unlink()
        self.assertIn(f"All {count - 1} ", self.check("deps_versioned").summary)
        with tempfile.TemporaryDirectory() as other:
            (Path(other) / "list.txt").write_text("outside\n", encoding="utf-8")
            up = "../" * (len(self.root.resolve().parts) + 1)
            self.lines(f"-r {up}{Path(other).resolve().as_posix().lstrip('/')}/list.txt")
            check = self.assertVerdict("deps_versioned", "pass")
            self.assertIn("All 1 declared requirements", check.summary)

    def test_a_long_chain_of_included_files(self):
        self.lines("-r more/list0.txt")
        for index in range(1500):
            self.put(f"more/list{index}.txt", f"-r list{index + 1}.txt\nalpha{index}==1\n")
        self.assertVerdict("deps_versioned", "pass", "requirements.txt", 1)

    def test_setup_py(self):
        (self.root / "requirements.txt").unlink()
        self.put(
            "setup.py",
            "import re\nfrom setuptools import setup\nPATTERN = '\\d'\nneeds = ['alpha==1.0', 'beta']\n"
            "setup(name='x', install_requires=needs)\n",
        )
        with warnings.catch_warnings(record=True) as heard:
            warnings.simplefilter("always")
            check = self.assertVerdict("deps_versioned", "warn", "setup.py", 4)
        self.assertEqual([str(one.message) for one in heard], [])
        self.assertIn("1 of 2 declared requirements", check.summary)
        self.put("setup.py", "from setuptools import setup\nsetup(install_requires=read('list.txt'))\n")
        self.assertVerdict("deps_versioned", "warn", "setup.py", 1)

    def test_a_requirement_named_twice_is_shown_where_it_stands(self):
        (self.root / "requirements.txt").unlink()
        self.put(
            "pyproject.toml",
            '[project]\nname = "x"\nversion = "1"\ndependencies = ["numpy>=2", "httpx>=1"]\n'
            "[project.optional-dependencies]\na = ['numpy>=2', 'httpx>=1']\n"
            'b = ["httpx>=1"]\nc = ["httpx", "numpy"]\n[tool.other]\nhttpx = 1\n',
        )
        check = self.assertVerdict("deps_versioned", "warn", "pyproject.toml", 8)
        self.assertIn("2 of 7 declared requirements", check.summary)
        self.put(
            "pyproject.toml", '[tool.poetry]\nname = "x"\n[tool.poetry.dependencies]\nnumpy = "*"\na = "1"\n'
        )
        self.assertVerdict("deps_versioned", "warn", "pyproject.toml", 4)

    def test_the_main_manifest_is_shown_first(self):
        self.put("benchmarks/requirements.txt", "alpha\n")
        self.put("app/requirements.txt", "beta\n")
        self.assertVerdict("deps_versioned", "warn", "app/requirements.txt", 1)
        self.lines("gamma")
        check = self.assertVerdict("deps_versioned", "warn", "requirements.txt", 2)
        self.assertIn("3 of 4 declared requirements", check.summary)

    def test_other_names_of_requirement_files(self):
        (self.root / "requirements.txt").unlink()
        for name in ("requirements-gpu.txt", "dev-requirements.txt", "docker/requirements_prod.txt"):
            with self.subTest(name):
                self.put(name, "alpha==1.0\n")
                self.assertVerdict("deps_versioned", "pass", name, 1)
                (self.root / name).unlink()

    def test_code_that_is_mostly_not_python(self):
        (self.root / "requirements.txt").unlink()
        for index in range(8):
            self.put(f"internal/part{index}.go", "package internal\n")
        check = self.assertVerdict("deps_versioned", "warn", "internal/part0.go", 1)
        self.assertIn("8 Go source files", check.summary)


class GitignoreTests(VerdictCase):
    """Whether Git would really keep wallet files out: the rules are read the way Git reads them."""

    def rules(self, *rows):
        self.put(".gitignore", "\n".join(rows) + "\n")

    def test_the_ways_to_ignore_wallets(self):
        for rows in (
            ("build/", ".bittensor/"),
            ("build/", "wallets"),
            ("build/", "/wallets/"),
            ("build/", "**/hotkeys/", "coldkey*"),
            ("build/", "wallets/**"),
            ("build/", "wallets/*/coldkey", "wallets/*/hotkeys/*"),
            ("*", "!src/", "!README.md"),
        ):
            with self.subTest(rows):
                self.rules(*rows)
                line = 1 if rows[0] == "*" else None
                check = self.assertVerdict("gitignore_wallet", "pass", ".gitignore", line)
                self.assertGreaterEqual(check.evidence[0].line, 1 if line else 2)

    def test_a_rule_without_effect(self):
        for rule in ("~/.bittensor/", "$HOME/.bittensor/wallets", "~/.bittensor/wallets/*"):
            with self.subTest(rule):
                self.rules("build/", rule, "*.wallet")
                check = self.assertVerdict("gitignore_wallet", "warn", ".gitignore", 2)
                self.assertIn("does not expand", check.summary)
        self.rules("~/.bittensor/", ".bittensor/")
        self.assertVerdict("gitignore_wallet", "pass", ".gitignore", 2)
        self.rules("wallets/", "!wallets/", "wallets/tmp")
        self.assertVerdict("gitignore_wallet", "warn", ".gitignore")

    def test_rules_for_a_part(self):
        for rows, line in (
            (("*.key", "wallet/"), 2),
            (("coldkey*",), 1),
            (("*.log", "*.hotkey"), 2),
            (("", "# bittensor test wallets", "demo_test/"), 3),
        ):
            with self.subTest(rows):
                self.rules(*rows)
                check = self.assertVerdict("gitignore_wallet", "warn", ".gitignore", line)
                self.assertIn("only part", check.summary)

    def test_lists_of_public_keys_are_no_wallets(self):
        self.rules(
            "# caches", "subnet_hotkeys_cache.json", "utils/registered_hotkeys.json", "hotkey_scores.csv"
        )
        self.assertVerdict("gitignore_wallet", "fail", ".gitignore")
        self.rules("*.json", "*.txt", "keys/")
        self.assertVerdict("gitignore_wallet", "fail", ".gitignore")
        self.rules("# wallets/", "#.bittensor", "", "build/")
        self.assertVerdict("gitignore_wallet", "fail", ".gitignore")

    def test_a_hostile_file_is_read_quickly(self):
        self.rules(
            "**/" * 60 + "x", "*?" * 90 + "z", "[" * 200, "[a-", "\\", "a\\", "*" * 5000 + "b", "wallets/"
        )
        started = time.monotonic()
        self.assertVerdict("gitignore_wallet", "pass", ".gitignore", 8)
        self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
