"""How live subnets start their miner and validator, each as a small stand-in of our own. Nothing is run."""

import json
import shutil
import unittest

from auditor import run_audit
from auditor.audit import AuditError
from auditor.report import to_json
from tests.test_real_verdicts import VerdictCase

WALLET = (
    "def main():\n    wallet = make()\n    print(wallet)\n\n\ndef make():\n    return 1\n\n\n"
    "if __name__ == '__main__':\n    main()\n"
)
IDLE = "def main():\n    print('hello')\n\n\nif __name__ == '__main__':\n    main()\n"
SOCKET = (
    "import asyncio\n\nimport websockets\n\n\nasync def run(url):\n    async with websockets.connect(url) as ws:\n"
    "        await ws.send('ready')\n\n\nif __name__ == '__main__':\n    asyncio.run(run('wss://demo.invalid'))\n"
)


class StartCase(VerdictCase):
    """The complete fixture without its neurons/ folder and without the README's run commands."""

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.root / "neurons")
        lines = (self.root / "README.md").read_text(encoding="utf-8").splitlines()
        self.base = "\n".join(line for line in lines if "python neurons/" not in line) + "\n"
        self.readme("")

    def readme(self, more):
        self.put("README.md", self.base + "\n" + more)

    def assertStart(self, role, status, path=None, line=None):
        """The verdict, and that a hard fail goes with "fail" only."""
        check = self.assertVerdict(f"{role}_entrypoint", status, path, line)
        self.assertEqual(check.hard_fail, status == "fail", check.summary)
        return check

    def assertNamed(self, check, path, line):
        """The evidence also points at this line of a launch file or document."""
        self.assertIn((path, line), [(item.path, item.line) for item in check.evidence])


class FileTests(StartCase):
    """The program's own file or folder names the role."""

    def test_without_any_sign_it_is_a_hard_fail(self):
        for role in ("miner", "validator"):
            check = self.assertStart(role, "fail", ".")
            self.assertIn(f"--{role}-entrypoint", check.summary)

    def test_role_folders_in_a_package_in_src_and_in_neurons(self):
        for name in (
            "demo/miner/cli.py",
            "src/miner/main.py",
            "src/demo/miner/service.py",
            "neurons/miners/src/miner.py",
            "neurons/miner/start.py",
        ):
            with self.subTest(name=name):
                self.put("demo/__init__.py", "")
                self.put("src/demo/__init__.py", "")
                self.put(name, WALLET)
                self.assertStart("miner", "pass", name)
                (self.root / name).unlink()
                self.assertStart("miner", "fail")

    def test_the_file_named_after_the_role_goes_before_a_shared_one(self):
        self.put("demo/__init__.py", "")
        self.put(
            "demo/funding/main.py",
            "import argparse\n\n\ndef main():\n    parser = argparse.ArgumentParser()\n"
            "    parser.add_argument('kind', choices=['miner', 'validator'])\n    wallet = parser.parse_args()\n"
            "    print(wallet)\n",
        )
        self.put("demo/miner/cli.py", WALLET)
        self.assertStart("miner", "pass", "demo/miner/cli.py")

    def test_the_line_that_makes_the_object_is_shown(self):
        self.put(
            "neurons/miner.py",
            "import time\n\nimport bittensor as bt\n\n\nclass Miner:\n    def __init__(self):\n"
            "        self.wallet_start = time.time()\n        self.wallet = self.mock_wallet()\n"
            "        self.wallet = bt.Wallet(name='a')\n\n    def mock_wallet(self):\n        return object()\n\n\n"
            "if __name__ == '__main__':\n    Miner()\n",
        )
        check = self.assertStart("miner", "pass", "neurons/miner.py", 16)
        self.assertNamed(check, "neurons/miner.py", 10)
        self.put(
            "neurons/miner.py", (self.root / "neurons/miner.py").read_text().replace("bt.Wallet(", "bt.make(")
        )
        self.assertNamed(self.assertStart("miner", "pass"), "neurons/miner.py", 9)

    def test_a_package_that_only_hands_a_function_on(self):
        self.put("demo/__init__.py", "")
        self.put(
            "demo/miner/cli.py", "from demo.engine import run\n\nif __name__ == '__main__':\n    run()\n"
        )
        self.put("demo/engine/__init__.py", "from .loop import start as run\n")
        self.put("demo/engine/loop.py", "def start():\n    metagraph = object()\n    print(metagraph)\n")
        check = self.assertStart("miner", "pass", "demo/miner/cli.py")
        self.assertEqual(check.evidence[1].path, "demo/engine/loop.py")

    def test_role_folders_that_are_projects_of_their_own(self):
        for role in ("miner", "validator"):
            self.put(f"neurons/{role}s/pyproject.toml", f'[project]\nname = "{role}"\n')
            self.put(f"neurons/{role}s/src/core/__init__.py", "")
            self.put(
                f"neurons/{role}s/src/core/chain.py",
                "def connect():\n    metagraph = object()\n    return metagraph\n",
            )
            self.put(
                f"neurons/{role}s/src/{role}.py",
                "from core.chain import connect\n\nif __name__ == '__main__':\n    connect()\n",
            )
            check = self.assertStart(role, "pass", f"neurons/{role}s/src/{role}.py")
            self.assertEqual(check.evidence[1].path, f"neurons/{role}s/src/core/chain.py")

    def test_members_of_one_workspace_belong_together(self):
        self.put("parts/score/pyproject.toml", '[project]\nname = "score"\n')
        self.put("parts/score/src/score/__init__.py", "")
        self.put("parts/score/src/score/validator.py", WALLET)
        self.assertStart("validator", "fail")
        self.put("pyproject.toml", '[project]\nname = "x"\n[tool.uv.workspace]\nmembers = ["parts/*"]\n')
        self.assertStart("validator", "pass", "parts/score/src/score/validator.py")

    def test_a_console_command_named_after_the_role(self):
        self.put("demo/__init__.py", "")
        self.put("demo/loop.py", WALLET.replace("main", "go"))
        self.put("setup.py", "setup(entry_points={'console_scripts': ['demo-validator=demo.loop:go']})\n")
        check = self.assertStart("validator", "pass", "demo/loop.py")
        self.assertIn("demo-validator", check.evidence[0].message)

    def test_a_stand_in_is_never_the_program(self):
        both = (
            "import argparse\n\n\ndef main():\n    parser = argparse.ArgumentParser()\n"
            "    parser.add_argument('kind', choices=['miner', 'validator'])\n    wallet = parser.parse_args()\n"
            "    print(wallet)\n"
        )
        self.put("demo/__init__.py", "")
        self.put("demo/mock.py", both)
        self.put("demo/mock_validator.py", WALLET)
        self.put("pyproject.toml", '[project]\nname = "x"\n[project.scripts]\ndemo-mock = "demo.mock:main"\n')
        self.put("start_miner.sh", "python demo/mock.py miner\n")
        self.put("start_validator.sh", "python demo/mock_validator.py\n")
        self.assertStart("miner", "fail")
        self.assertStart("validator", "fail")


class LaunchFileTests(StartCase):
    """A launch file or a documented command says which program it is."""

    def test_a_program_that_only_its_launch_file_names(self):
        self.put("scripts/run_demo.py", WALLET)
        self.put("start_miner.sh", "set -e\nexec python scripts/run_demo.py --netuid 1\n")
        check = self.assertStart("miner", "pass", "scripts/run_demo.py", 1)
        self.assertNamed(check, "start_miner.sh", 2)
        self.assertStart("validator", "fail")

    def test_a_pm2_app_named_after_the_role(self):
        self.put("app/loop.py", WALLET)
        self.put(
            "ecosystem.config.js",
            "module.exports = {apps: [\n  {name: 'demo-validator', script: 'app/loop.py'}\n]};\n",
        )
        self.assertNamed(self.assertStart("validator", "pass", "app/loop.py"), "ecosystem.config.js", 2)

    def test_the_function_that_a_server_is_given(self):
        self.put(
            "validator/validator.py",
            "from fastapi import FastAPI\n\nwallet = str('name')\napp = FastAPI()\n\n\n@app.get('/run')\n"
            "def run():\n    print(wallet)\n",
        )
        self.put("run_validator.sh", "uvicorn validator.validator:app --port 9000\n")
        self.assertStart("validator", "pass", "validator/validator.py", 4)

    def test_a_documented_command(self):
        self.put("v2/pyproject.toml", '[project]\nname = "v2"\n')
        self.put("v2/tool/demo_miner.py", WALLET)
        self.readme("See [the guide](docs/start.md).\n")
        self.put("docs/start.md", "# Start\n\n```bash\npython v2/tool/demo_miner.py check\n```\n")
        self.assertNamed(self.assertStart("miner", "pass", "v2/tool/demo_miner.py"), "docs/start.md", 4)

    def test_the_program_goes_before_helpers_and_stand_ins(self):
        for name in ("validator_dashboard", "mock_validator", "zz_validator"):
            self.put(f"ops/{name}.py", WALLET)
        self.put(
            "run_all.sh",
            "python ops/validator_dashboard.py\npython ops/mock_validator.py\npython ops/zz_validator.py\n",
        )
        self.assertStart("validator", "pass", "ops/zz_validator.py")
        self.put("run_all.sh", "python ops/validator_dashboard.py\npython ops/mock_validator.py\n")
        self.assertStart("validator", "fail")

    def test_a_role_given_as_an_argument_needs_the_code_to_know_it(self):
        self.put("run_demo.py", WALLET)
        self.put("start.sh", "python run_demo.py --role validator\n")
        check = self.assertStart("validator", "warn", "start.sh", 1)
        self.assertIn("verify manually", check.summary)
        self.put(
            "run_demo.py",
            "import argparse\n\n\ndef main():\n    parser = argparse.ArgumentParser()\n"
            "    parser.add_argument('--role', choices=['miner', 'validator'])\n    wallet = parser.parse_args()\n"
            "    print(wallet)\n\n\nif __name__ == '__main__':\n    main()\n",
        )
        self.assertStart("validator", "pass", "run_demo.py")

    def test_an_empty_program_stays_a_hard_fail(self):
        self.put("scripts/run_demo.py", "def main():\n    pass\n\n\nif __name__ == '__main__':\n    main()\n")
        self.put("start_miner.sh", "python scripts/run_demo.py\n")
        self.readme("Miners submit a trained model.\n")
        self.assertStart("miner", "fail", "scripts/run_demo.py")

    def test_a_program_that_does_nothing_with_the_subnet_stays_a_hard_fail(self):
        self.put("scripts/run_demo.py", IDLE)
        self.put("start_miner.sh", "python scripts/run_demo.py\n")
        self.assertStart("miner", "fail", "scripts/run_demo.py")

    def test_nothing_of_the_command_reaches_the_report(self):
        self.put("scripts/run_demo.py", WALLET)
        self.put("start_miner.sh", "python scripts/run_demo.py --wallet.password MARK-ONE\n")
        self.put("start_validator.sh", "TOKEN=MARK-TWO ./bin/demo-validator --key MARK-THREE\n")
        self.readme("```bash\npython neurons/validator.py --key MARK-FOUR\n```\n")
        report = json.dumps(to_json(run_audit(self.root)))
        self.assertIn("start_validator.sh", report)
        self.assertNotIn("MARK-", report)


class CommandGroupTests(StartCase):
    """click and typer programs: the role is a command or a group, often in another file."""

    CLICK = (
        "import click\n\nfrom demo.tools import miner\n\n\n@click.group()\ndef cli():\n    '''Demo.'''\n\n\n"
        "@cli.command('validate')\n@click.option('--tempo')\ndef go(tempo):\n    from demo.core import loop\n\n    loop()\n\n\n"
        "cli.add_command(miner)\n"
    )

    def setUp(self):
        super().setUp()
        self.put("pyproject.toml", '[project]\nname = "x"\n[project.scripts]\nsv = "demo:cli"\n')
        self.put("demo/core.py", "def loop():\n    metagraph = object()\n    return metagraph\n")

    REGISTRY = (
        "import typer\ncli = typer.Typer()\n\ndef bind():\n    import importlib\n"
        "    for name in ('demo.work',):\n        module = importlib.import_module(name)\n"
        "        add = getattr(module, 'register', None)\n        if callable(add):\n            add(cli)\n\nbind()\n"
    )
    WORK = (
        "def go():\n    from demo.core import loop\n    loop()\n\n"
        "def register(app):\n    app.command('mine')(go)\n"
    )

    def test_typer_literal_registry(self):
        self.put("demo/__init__.py", self.REGISTRY)
        self.put("demo/work.py", self.WORK)
        self.assertStart("miner", "pass", "demo/work.py", 6)

    def test_typer_registry_must_be_traceable(self):
        self.put("demo/work.py", self.WORK)
        for old, new in [
            ("('demo.work',)", "modules"),
            ("\nbind()", ""),
            ("add(cli)", "add(other)"),
            ("import importlib", "return\n    import importlib"),
            ("import typer", "import fake as typer"),
            ("import importlib", "import custom as importlib"),
            ("module, 'register'", "other, 'register'"),
        ]:
            with self.subTest(old=old):
                self.put("demo/__init__.py", self.REGISTRY.replace(old, new))
                self.assertStart("miner", "fail")

    def test_typer_registry_needs_a_handler(self):
        self.put("demo/__init__.py", self.REGISTRY)
        self.put("demo/work.py", self.WORK.replace("(go)", "(absent)"))
        self.assertStart("miner", "fail")

    def test_click_commands_and_groups(self):
        self.put("demo/__init__.py", self.CLICK)
        self.put("demo/tools/__init__.py", "from .miner import miner\n")
        self.put(
            "demo/tools/miner.py",
            "import click\n\nfrom .upload import upload_command\n\n\n@click.group('miner')\ndef miner():\n    '''Miners.'''\n\n\n"
            "miner.add_command(upload_command)\n",
        )
        self.put(
            "demo/tools/upload.py",
            "import click\n\n\n@click.command('upload')\ndef upload_command():\n    wallet = object()\n    print(wallet)\n",
        )
        check = self.assertStart("validator", "pass", "demo/__init__.py", 11)
        self.assertEqual(check.evidence[1].path, "demo/core.py")
        check = self.assertStart("miner", "pass", "demo/tools/miner.py", 6)
        self.assertEqual(check.evidence[1].path, "demo/tools/upload.py")

    def test_typer_apps(self):
        self.put(
            "demo/__init__.py",
            "import typer\n\nfrom demo import mining\n\ncli = typer.Typer()\ncli.add_typer(mining.app, name='miner')\n\n\n"
            "@cli.command()\ndef run_validator():\n    wallet = object()\n    print(wallet)\n",
        )
        self.put(
            "demo/mining.py",
            "import typer\n\napp = typer.Typer()\n\n\n@app.command()\ndef start():\n    axon = object()\n    print(axon)\n",
        )
        self.assertStart("validator", "pass", "demo/__init__.py", 9)
        self.assertStart("miner", "pass", "demo/__init__.py", 6)

    def test_the_command_that_a_launch_file_uses_is_shown(self):
        self.put(
            "demo/__init__.py",
            "import click\n\nfrom demo.core import loop\n\n\n@click.group()\ndef cli():\n    pass\n\n\n"
            "@cli.command('audit-validator')\ndef audit():\n    loop()\n\n\n"
            "@cli.command('validate')\ndef validate():\n    loop()\n",
        )
        self.assertStart("validator", "pass", "demo/__init__.py", 11)
        self.put("Dockerfile", 'FROM python\nCMD ["sv", "-v", "validate"]\n')
        self.assertNamed(self.assertStart("validator", "pass", "demo/__init__.py", 16), "Dockerfile", 2)

    def test_commands_that_start_nothing(self):
        for label, body in (
            ("validator-status", "    wallet = object()\n    print(wallet)\n"),
            ("mock-validator", "    wallet = object()\n    print(wallet)\n"),
            ("validate", "    pass\n"),
            ("validate", "    print('later')\n"),
        ):
            with self.subTest(label=label, body=body):
                self.put(
                    "demo/__init__.py",
                    f"import click\n\n\n@click.group()\ndef cli():\n    pass\n\n\n@cli.command('{label}')\ndef go():\n{body}",
                )
                self.assertStart("validator", "fail")

    def test_a_click_program_of_the_role_reaches_its_commands(self):
        self.put(
            "demo/miner/cli.py",
            "import click\n\n\n@click.group()\ndef cli():\n    '''Miner.'''\n\n\n@cli.command()\ndef submit():\n"
            "    wallet = object()\n    print(wallet)\n\n\nif __name__ == '__main__':\n    cli()\n",
        )
        self.put("demo/__init__.py", "")
        self.assertStart("miner", "pass", "demo/miner/cli.py")

    def test_argparse_commands_that_name_their_function(self):
        self.put("demo/__init__.py", "")
        self.put(
            "demo/miner/cli.py",
            "import argparse\n\n\ndef submit(args):\n    wallet = object()\n    print(wallet)\n\n\ndef main():\n"
            "    parser = argparse.ArgumentParser()\n    parser.set_defaults(func=submit)\n    args = parser.parse_args()\n"
            "    args.func(args)\n",
        )
        self.assertStart("miner", "pass", "demo/miner/cli.py")


class UnclearStartTests(StartCase):
    """There is a sign of the program, but static Python evidence cannot judge it: a warning, no hard fail."""

    def assertUnclear(self, role, path=None, line=None):
        check = self.assertStart(role, "warn", path, line)
        self.assertIn("verify manually", check.summary)
        return check

    def test_programs_that_are_not_here(self):
        for name, body, line in (
            ("docker-compose.yml", "services:\n  validator:\n    image: ghcr.io/demo/x:1\n", 3),
            ("start_validator.sh", "set -e\n./target/release/demo-node --log\n", 2),
            ("deploy/demo-validator.service", "[Service]\nExecStart=/usr/local/bin/demo-validator\n", 2),
        ):
            with self.subTest(name=name):
                self.put(name, body)
                self.assertUnclear("validator", name, line)
                self.assertStart("miner", "fail")
                (self.root / name).unlink()

    def test_documented_programs_that_are_not_here(self):
        self.readme("## Run a validator\n\n```bash\ndemo-validator start --netuid 1\n```\n")
        self.assertUnclear("validator", "README.md")
        # A compose profile or a make target needs its file here.
        self.readme("## Run a validator\n\n```bash\ndocker compose --profile validator up -d\n```\n")
        self.assertStart("validator", "fail")
        self.put("docker-compose.yml", "services:\n  api:\n    profiles: [validator]\n    image: demo\n")
        self.assertUnclear("validator", "README.md")

    def test_a_program_that_only_talks_to_the_network(self):
        self.put("miner/engine.py", SOCKET)
        self.assertStart("miner", "fail")
        self.readme("## Miner\n\n    python miner/engine.py \\\n      --url wss://demo.invalid\n")
        check = self.assertUnclear("miner", "miner/engine.py")
        self.assertIn("network", check.summary)
        self.assertNamed(check, "README.md", len(self.base.splitlines()) + 4)

    def test_a_command_under_a_heading_is_no_proof(self):
        self.put("tools/work.py", WALLET)
        self.readme("## Validators\n\n```bash\npython tools/work.py run\n```\n")
        self.assertUnclear("validator", "README.md")
        self.readme("## Validators\n\n```bash\npython tools/work.py approve list.json\n```\n")
        self.assertStart("validator", "fail")
        self.readme("## How a validator's scores are checked\n\n```bash\npython tools/work.py run\n```\n")
        self.assertStart("validator", "fail")

    def test_a_program_that_sets_weights_is_a_sign_of_the_validator(self):
        self.put("weights/__init__.py", "")
        self.put(
            "weights/service.py",
            "def main():\n    chain = connect()\n    chain.set_weights(uids=[1], weights=[1.0])\n\n\ndef connect():\n    return None\n",
        )
        self.put("weights/__main__.py", "from weights.service import main\n\nmain()\n")
        self.assertStart("validator", "fail")
        self.put(
            "pm2/ecosystem.setter.config.js",
            "module.exports = {apps: [{name: 'setter', script: 'uv',\n args: 'run python -m weights'}]};\n",
        )
        check = self.assertUnclear("validator", "weights/__main__.py")
        self.assertIn("sets weights", check.summary)
        self.assertStart("miner", "fail")

    def test_a_start_that_names_the_validator_goes_before_a_program_that_sets_weights(self):
        self.put(
            "weights/main.py", "def main():\n    connect().set_weights(uids=[1], weights=[1.0])\n\n\nmain()\n"
        )
        self.put("start_all.sh", "python weights/main.py\n")
        self.assertUnclear("validator", "weights/main.py")
        self.put("cmd/validator/main.go", "package main\n\nfunc main() {}\n")
        self.assertUnclear("validator", "cmd/validator/main.go", 3)
        self.put("docker-compose.yml", "services:\n  validator:\n    image: ghcr.io/demo/x:1\n")
        self.assertUnclear("validator", "docker-compose.yml", 3)

    def test_a_separate_repository_for_the_role(self):
        self.readme("## Validators\n\nhttps://github.com/demo/net-validator\n")
        check = self.assertUnclear("validator", "README.md")
        self.assertNotIn("net-validator", check.summary + check.evidence[0].message)
        self.assertStart("miner", "fail")

    def test_miners_that_hand_in_their_work(self):
        self.readme("Miners submit Python agents that solve tasks.\n")
        self.assertUnclear("miner", "README.md")
        self.assertStart("validator", "fail")
        self.readme("Miners submit predictions every hour.\n")
        self.assertStart("miner", "fail")

    def test_a_documented_file_that_is_missing_stays_a_hard_fail(self):
        self.readme("```bash\npython neurons/validator.py --netuid 1\npython -m neurons.miner\n```\n")
        self.put("neurons/__init__.py", "")
        line = len(self.base.splitlines()) + 3
        for role, at, name in (
            ("validator", line, "neurons/validator.py"),
            ("miner", line + 1, "neurons.miner"),
        ):
            check = self.assertStart(role, "fail", "README.md", at)
            self.assertIn(name, check.evidence[0].message)

    def test_native_programs(self):
        for name in ("a", "b", "c", "d", "e"):
            self.put(f"node/src/{name}.rs", "pub fn x() {}\n")
        self.put("node/build.rs", "fn main() {}\n")
        self.assertStart("miner", "fail")
        self.put("tools/extra/src/bin/convert.rs", "fn main() {}\n")
        self.put("node/src/main.rs", "\nfn main() {}\n")
        self.assertUnclear("miner", "node/src/main.rs", 2)

    def test_a_native_program_named_after_the_role_in_a_python_repository(self):
        for name in ("a", "b", "c"):
            self.put(f"demo/{name}.py", "x = 1\n")
        self.put("cmd/validator/main.go", "package main\n\nfunc main() {}\n")
        self.assertUnclear("validator", "cmd/validator/main.go", 3)
        self.assertStart("miner", "fail")


class NamedEntryTests(StartCase):
    """What the maintainer names on the command line."""

    def audit(self, **named):
        return run_audit(self.root, **named).check("miner_entrypoint")

    def test_signs_do_not_excuse_a_named_file_that_is_no_entry(self):
        self.put("scripts/idle.py", IDLE)
        self.readme("Miners submit trained models.\n")
        self.assertEqual(self.audit().status, "warn")
        check = self.audit(miner_entrypoint="scripts/idle.py")
        self.assertEqual((check.status, check.hard_fail), ("fail", True))

    def test_a_subnet_can_say_that_a_role_has_no_program_here(self):
        check = self.audit(miner_entrypoint="none")
        self.assertEqual((check.status, check.hard_fail), ("warn", False))
        self.assertIn("--miner-entrypoint none", check.summary)
        with self.assertRaises(AuditError):
            self.audit(miner_entrypoint="nothing")


if __name__ == "__main__":
    unittest.main()
