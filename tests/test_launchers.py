"""Launch files are read, never run: which program each one starts, and for which role."""

import tempfile
import time
import unittest
from pathlib import Path

from auditor.files import load_repo
from auditor.launchers import find_starts

MAIN = "def main():\n    pass\nif __name__ == '__main__':\n    main()\n"


class LauncherCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def starts(self):
        """(launch file, line, role, target, function, arguments) of every start that names a role."""
        return [
            (s.path.as_posix(), s.line, s.role, s.target.as_posix() if s.target else None, s.func, s.args)
            for s in find_starts(load_repo(self.root))
            if s.role
        ]


class ShellTests(LauncherCase):
    def test_a_script_named_after_the_role(self):
        self.put("scripts/run_demo.py", MAIN)
        self.put(
            "start_miner.sh",
            "#!/usr/bin/env bash\nset -e\n# python old_miner.py\nsource .venv/bin/activate\n"
            "exec python -u scripts/run_demo.py --netuid 1\n",
        )
        self.assertEqual(
            self.starts(), [("start_miner.sh", 5, "miner", "scripts/run_demo.py", None, ("--netuid", "1"))]
        )

    def test_pm2_with_a_command_over_several_lines(self):
        self.put("validator/asgi.py", "def factory():\n    pass\n")
        self.put("validator/__init__.py", "")
        self.put("validator/lifecycle/__init__.py", "")
        self.put("validator/lifecycle/runner.py", MAIN)
        self.put(
            "ops/start.sh",
            "pm2 delete api || true\n"
            'pm2 start "OTEL_NAME=api \\\n  opentelemetry-instrument --logs otlp \\\n'
            '  uvicorn --factory validator.asgi:factory --port 9001" \\\n    --name api\n'
            'pm2 start "python -u -m validator.lifecycle.runner" --name jobs && echo started\n',
        )
        self.assertEqual(
            self.starts(),
            [
                ("ops/start.sh", 2, "validator", "validator/asgi.py", "factory", ()),
                ("ops/start.sh", 6, "validator", "validator/lifecycle/runner.py", None, ()),
            ],
        )

    def test_a_program_kept_in_a_variable(self):
        self.put("neurons/validator.py", MAIN)
        self.put(
            "run.sh",
            'script="neurons/validator.py"\nname=vali_app\n'
            'pm2 start "$script" --name "$name" --interpreter python3 -- --netuid "$NETUID"\n',
        )
        self.assertEqual(
            self.starts(),
            [("run.sh", 3, "validator", "neurons/validator.py", None, ("--netuid", "$NETUID"))],
        )

    def test_runners_wrappers_and_folders(self):
        self.put("neurons/miners/src/miner.py", MAIN)
        self.put("neurons/miners/run.sh", "cd src/.. && nohup pdm run src/miner.py &\n")
        self.put("neurons/miners/again.sh", "uv run --env-file .env python -O src/miner.py\n")
        self.put("neurons/miners/three.sh", "torchrun --nproc_per_node 1 src/miner.py --lr 1\n")
        self.assertEqual(
            [(path, target) for path, _line, _role, target, _func, _args in self.starts()],
            [
                ("neurons/miners/again.sh", "neurons/miners/src/miner.py"),
                ("neurons/miners/run.sh", "neurons/miners/src/miner.py"),
                ("neurons/miners/three.sh", "neurons/miners/src/miner.py"),
            ],
        )

    def test_a_command_built_up_in_a_variable(self):
        self.put("neurons/validator.py", MAIN)
        self.put("app/loop.py", MAIN)
        self.put(
            "docker/entrypoint.sh",
            'VALI_CMD="/app/.venv/bin/python neurons/validator.py"\nVALI_CMD+=" --wallet.name ${WALLET}"\n'
            'VALI_CMD+=" --netuid 7"\ncase "$SERVICE" in\n  validator|vali)\n'
            '    exec /bin/bash -c "cd /app && $VALI_CMD"\n    ;;\n  miner) echo no ;;\nesac\n',
        )
        self.put(
            "start_miner.sh",
            'FILES=(miner_state.db other.json)\nCMD=("$VENV/bin/python" -u app/loop.py --port "$PORT")\n"${CMD[@]}" &\n',
        )
        self.assertEqual(
            [(path, line, role, target) for path, line, role, target, _f, _a in self.starts()],
            [
                ("docker/entrypoint.sh", 6, "validator", "neurons/validator.py"),
                ("start_miner.sh", 3, "miner", "app/loop.py"),
            ],
        )

    def test_a_program_behind_the_output_of_another_command(self):
        self.put("app/__init__.py", "")
        self.put("app/serve.py", MAIN)
        self.put(
            "start_miner.sh",
            'ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\nVENV="$ROOT/.venvs/$(date -u +%Y%m%d)-$$"\n'
            'pm2 start "$VENV/bin/python" --name x --cwd "$ROOT" --interpreter none -- \\\n    -m app.serve "$@"\n'
            '$(command -v python3) "$(pwd)/app/serve.py"\n',
        )
        self.put(
            "run_validator.sh",
            'port=$(grep PORT= "$ENV_FILE" | tail -n 1)\nstart() {\n  local python_bin=$1\n'
            '  pm2 start "$python_bin -m uvicorn app.serve:app --port $port --reload" --name "$NAME"\n}\n',
        )
        self.assertEqual(
            [(path, line, role, target) for path, line, role, target, _f, _a in self.starts()],
            [
                ("run_validator.sh", 4, "validator", "app/serve.py"),
                ("start_miner.sh", 3, "miner", "app/serve.py"),
                ("start_miner.sh", 5, "miner", "app/serve.py"),
            ],
        )

    def test_a_module_run_by_uv(self):
        self.put("app/__init__.py", "")
        self.put("app/serve.py", MAIN)
        self.put("setup.sh", "pm2 start 'uv run --frozen -m app.serve --port 1' --name demo-validator\n")
        self.assertEqual(self.starts(), [("setup.sh", 1, "validator", "app/serve.py", None, ("--port", "1"))])

    def test_a_runner_starts_the_first_program_after_its_options(self):
        self.put(
            "pyproject.toml", '[project]\nname = "demo"\n[project.scripts]\ndemo = "demo.miner.cli:main"\n'
        )
        self.put("demo/miner/cli.py", "def main():\n    pass\n")
        self.put("run.sh", "")
        for command, found in (
            ("uv run ruff check demo", False),
            ("uv run --frozen --extra dev ruff check core miner", False),
            ("uv run --group test pytest demo/miner", False),
            ("uv run --extra test demo --verbose", True),
            ("uv run --no-sync --python 3.12 python demo/miner/cli.py", True),
            ("timeout 10m python demo/miner/cli.py", True),
            ("dotenv -f .env run python demo/miner/cli.py", True),
            ("tool-of-tomorrow python demo/miner/cli.py", False),
            ("uv run --setting-of-tomorrow x python demo/miner/cli.py", True),
        ):
            with self.subTest(command=command):
                self.put("run.sh", f"{command}\n")
                self.assertEqual([s[3] for s in self.starts()], ["demo/miner/cli.py"] if found else [])

    def test_a_script_run_for_a_role_hands_the_role_on(self):
        self.put("app/loop.py", MAIN)
        self.put("ops/run.sh", "set -e\npython app/loop.py\n")
        self.put("docker-compose.yml", "services:\n  validator:\n    command: bash ops/run.sh\n")
        found = {
            (s.path.as_posix(), s.line, s.role, s.target and s.target.as_posix())
            for s in find_starts(load_repo(self.root))
            if s.target
        }
        self.assertEqual(found, {("ops/run.sh", 2, "validator", "app/loop.py")})

    def test_what_a_script_prints_or_installs_is_not_a_start(self):
        self.put("neurons/miner.py", MAIN)
        self.put(
            "help.sh",
            'echo "python neurons/miner.py"\npip install -r requirements-miner.txt\n'
            "cp neurons/miner.py /tmp/miner.py\npython -m pytest tests/test_miner.py\n"
            "python -m pip install miner\nblack neurons/miner.py\n"
            "cat <<EOF\npython neurons/miner.py\nEOF\n",
        )
        self.assertEqual(self.starts(), [])


class ConfigTests(LauncherCase):
    def test_pm2_files(self):
        self.put("scripts/vali_service.py", MAIN)
        self.put("weights/service.py", MAIN)
        self.put(
            "pyproject.toml", '[project]\nname = "x"\n[project.scripts]\nset-it = "weights.service:main"\n'
        )
        self.put(
            "ecosystem.config.js",
            "// pm2 start ecosystem.config.js\nconst env = { A: 1 };\nmodule.exports = {\n  apps: [\n"
            '    {\n      name: "teu-validator",\n      script: "scripts/vali_service.py",\n'
            '      interpreter: "python3",\n      args: "--netuid 3 --log",\n      env: { name: "miner" },\n    },\n'
            "    /* script: 'neurons/miner.py' */\n"
            "    { name: 'validator-weights', script: 'uv', args: ['run', 'set-it', '--once'] },\n  ],\n};\n",
        )
        self.assertEqual(
            self.starts(),
            [
                (
                    "ecosystem.config.js",
                    7,
                    "validator",
                    "scripts/vali_service.py",
                    None,
                    ("--netuid", "3", "--log"),
                ),
                ("ecosystem.config.js", 13, "validator", "weights/service.py", "main", ("--once",)),
            ],
        )

    def test_compose_services(self):
        self.put("app/cli.py", MAIN)
        self.put("app/serve.py", MAIN)
        self.put("app/loop.py", MAIN)
        self.put("app/web.py", MAIN)
        self.put(
            "docker-compose.yml",
            "x-common: &common\n  restart: always\nservices:\n  # the miner\n  validator:\n    <<: *common\n"
            '    command: ["python", "app/cli.py", "validator", "run"]\n'
            "  miner-api:\n    image: demo\n    entrypoint: python\n    command:\n      - -m\n      - app.serve\n"
            "  vali-loop:\n    command: >\n      python -m app.loop\n      --every 60\n"
            "  web:\n    command: python app/web.py  # the page\n",
        )
        self.assertEqual(
            self.starts(),
            [
                ("docker-compose.yml", 7, "validator", "app/cli.py", None, ("validator", "run")),
                ("docker-compose.yml", 11, "miner", "app/serve.py", None, ()),
                ("docker-compose.yml", 16, "validator", "app/loop.py", None, ("--every", "60")),
            ],
        )

    def test_a_service_without_a_command_runs_its_dockerfile(self):
        self.put("app/serve.py", MAIN)
        self.put(
            "compose.yaml",
            "services:\n  miner:\n    build:\n      context: .\n      dockerfile: docker/api.Dockerfile\n",
        )
        self.put(
            "docker/api.Dockerfile",
            'FROM python:3.12\nWORKDIR /srv\nCOPY . .\nENTRYPOINT ["python"]\nCMD ["app/serve.py"]\n',
        )
        self.assertEqual(self.starts(), [("docker/api.Dockerfile", 5, "miner", "app/serve.py", None, ())])

    def test_a_service_that_only_names_an_image(self):
        self.put(
            "docker-compose.yml",
            "services:\n  api:\n    image: ghcr.io/demo/validator:1\n  miner:\n    image: demo\n    ports: ['1:1']\n  db:\n    image: postgres\n",
        )
        found = [
            (s.line, s.role, s.program, s.target, s.missing)
            for s in find_starts(load_repo(self.root))
            if s.role
        ]
        self.assertEqual(found, [(3, "validator", "image", None, ""), (5, "miner", "image", None, "")])

    def test_units_procfiles_makefiles_and_taskfiles(self):
        self.put("pkg/__init__.py", "")
        self.put("pkg/worker.py", MAIN)
        self.put(
            "deploy/demo-validator.service",
            "[Service]\nExecStart=/opt/venv/bin/python -m pkg.worker --state DIR\n",
        )
        self.put("Procfile", "miner: python pkg/worker.py\n")
        self.put(
            "Makefile",
            "PYTHON ?= python3\nrun-validator: install\n\t@$(PYTHON) -m pkg.worker\nlint:\n\truff check pkg/miner.py\n",
        )
        self.put(
            "Taskfile.yml",
            "version: '3'\ntasks:\n  vali:start:\n    cmds:\n      - uv run python -m pkg.worker\n",
        )
        self.assertEqual(
            [(path, line, role, target) for path, line, role, target, _f, _a in self.starts()],
            [
                ("Makefile", 3, "validator", "pkg/worker.py"),
                ("Procfile", 1, "miner", "pkg/worker.py"),
                ("Taskfile.yml", 5, "validator", "pkg/worker.py"),
                ("deploy/demo-validator.service", 2, "validator", "pkg/worker.py"),
            ],
        )

    def test_a_console_command_as_a_file_of_the_environment(self):
        self.put("demo/validator/main.py", MAIN)
        self.put("demo/intake.py", MAIN)
        self.put(
            "setup.cfg",
            "[options.entry_points]\nconsole_scripts =\n    demo-vali = demo.validator.main:main\n",
        )
        self.put(
            "restart.sh",
            "nohup .venv/bin/python .venv/bin/demo-vali --netuid 1 &\n"
            "python demo/intake.py --validator-lane-state DIR\npython demo/intake.py --run-validator\n",
        )
        self.assertEqual(
            self.starts(),
            [
                ("restart.sh", 1, "validator", "demo/validator/main.py", "main", ("--netuid", "1")),
                ("restart.sh", 3, "validator", "demo/intake.py", None, ("--run-validator",)),
            ],
        )

    def test_a_console_command_with_the_role_as_subcommand(self):
        self.put("demo/__init__.py", "def app():\n    pass\n")
        self.put("pyproject.toml", '[project]\nname = "demo"\n[project.scripts]\nsv = "demo:app"\n')
        self.put("Dockerfile", 'FROM demo\nCMD ["sv", "-v", "validate"]\n')
        self.assertEqual(
            self.starts(), [("Dockerfile", 2, "validator", "demo/__init__.py", "app", ("-v", "validate"))]
        )


class RoleTests(LauncherCase):
    def test_the_program_says_more_than_the_file_that_starts_it(self):
        self.put("neurons/validator.py", MAIN)
        self.put("tools/dash.py", MAIN)
        self.put("start_miner.sh", "python neurons/validator.py &\npython tools/dash.py\n")
        self.assertEqual(
            [(role, target) for _p, _l, role, target, _f, _a in self.starts()],
            [("validator", "neurons/validator.py"), ("miner", "tools/dash.py")],
        )

    def test_stand_ins_and_test_folders_start_nothing(self):
        for name in ("mock_validator.py", "fake/miner.py", "tests/miner.py"):
            self.put(name, MAIN)
        self.put("run.sh", "python mock_validator.py\npython fake/miner.py\npython tests/miner.py\n")
        self.put("tests/start_miner.sh", "python run.py\n")
        self.put("e2e/docker-compose.yml", "services:\n  miner:\n    command: python run.py\n")
        self.assertEqual(self.starts(), [])

    def test_helpers_are_told_apart(self):
        self.put("neurons/validator.py", MAIN)
        self.put("ops/run_validator_auto_update.py", MAIN)
        self.put("ops/validator_dashboard.py", MAIN)
        self.put(
            "start.sh",
            "python neurons/validator.py\npython ops/run_validator_auto_update.py\npython ops/validator_dashboard.py\n",
        )
        self.put("setup_validator.sh", "bash ops/other.sh\n")
        found = find_starts(load_repo(self.root))
        self.assertEqual(
            [(s.path.name, s.line, s.helper) for s in found if s.role],
            [
                ("setup_validator.sh", 1, True),
                ("start.sh", 1, False),
                ("start.sh", 2, True),
                ("start.sh", 3, True),
            ],
        )

    def test_what_tells_a_helper_is_the_name_that_says_the_role(self):
        self.put("app/loop.py", MAIN)
        self.put(
            "ecosystem.config.js",
            "module.exports = {apps: [\n {name: 'demo-validator', script: 'app/loop.py'},\n"
            " {name: 'validator-dashboard', script: 'app/loop.py'},\n]};\n",
        )
        self.put("more.sh", "pm2 start apps.config.js --only miner\npm2 start miner.config.js\n")
        self.put("setup.sh", "pip install -e .\npm2 start app/loop.py --name miner\n")
        self.put("run.sh", "python app/loop.py check-validator\npython app/loop.py deploy-miner\n")
        found = find_starts(load_repo(self.root))
        self.assertEqual(
            [(s.path.name, s.line, s.role, s.helper) for s in found],
            [
                ("ecosystem.config.js", 2, "validator", False),
                ("ecosystem.config.js", 3, "validator", True),
                ("more.sh", 1, "miner", False),
                ("more.sh", 2, "miner", False),
                ("run.sh", 1, None, False),
                ("run.sh", 2, "miner", False),
                ("setup.sh", 2, "miner", False),
            ],
        )

    def test_a_program_that_is_not_there_is_named(self):
        self.put("start_validator.sh", "python neurons/validator.py\n")
        start = next(s for s in find_starts(load_repo(self.root)) if s.role)
        self.assertIsNone(start.target)
        self.assertEqual(start.missing, "neurons/validator.py")

    def test_a_script_that_is_not_there_is_named(self):
        self.put("Makefile", "up:\n\tbash scripts/start_validator.sh --netuid 1\n")
        (start,) = find_starts(load_repo(self.root))
        self.assertEqual(
            (start.role, start.script, start.missing), ("validator", None, "scripts/start_validator.sh")
        )
        # Not to be told: a script of the image, or one behind a variable.
        self.put("Makefile", 'up:\n\tbash /opt/start_validator.sh\n\tbash "$TOOLS/start_validator.sh"\n')
        self.assertEqual([start.missing for start in find_starts(load_repo(self.root))], ["", ""])

    def test_a_script_copied_into_an_image(self):
        self.put("app/main.py", MAIN)
        self.put("ops/image/entry.sh", "exec python app/main.py\n")
        self.put("Dockerfile.validator", 'COPY ops/image/entry.sh /entry.sh\nENTRYPOINT ["/entry.sh"]\n')
        self.assertEqual(self.starts(), [("ops/image/entry.sh", 1, "validator", "app/main.py", None, ())])

    def test_a_folder_about_fakes_is_no_stand_in(self):
        for name, role in (
            ("fake_news/miner.py", "miner"),
            ("mocks/miner.py", None),
            ("app/fake_miner.py", None),
        ):
            with self.subTest(name=name):
                self.put(name, MAIN)
                self.put("run.sh", f"python {name}\n")
                (start,) = find_starts(load_repo(self.root))
                self.assertEqual(start.role, role)

    def test_a_program_that_is_not_python(self):
        self.put("start_validator.sh", "./target/release/node --validator\ncargo run --bin validator\n")
        found = [s for s in find_starts(load_repo(self.root)) if s.role]
        self.assertEqual(
            [(s.line, s.role, s.target, s.missing, s.program) for s in found],
            [(1, "validator", None, "", "node"), (2, "validator", None, "", "cargo")],
        )

    def test_a_binary_that_only_the_launch_file_ties_to_the_role(self):
        self.put(
            "start_validator.sh",
            "cargo build --release\nlog ready\n./target/release/demo-node --log\ncargo run --release\n",
        )
        found = [(s.line, s.role, s.by, s.program) for s in find_starts(load_repo(self.root))]
        self.assertEqual(
            found, [(3, "validator", "launch file", "demo-node"), (4, "validator", "launch file", "cargo")]
        )


class RobustnessTests(LauncherCase):
    def test_a_command_that_is_only_hinted_at(self):
        self.put("run_miner.sh", "python -m ...\npython -m .\n")
        self.assertEqual([one for one in self.starts() if one[3]], [])

    def test_broken_and_huge_files_cost_nothing(self):
        self.put("a.sh", 'pm2 start "python neurons/miner.py\nunclosed\n' + "x" * 100_000)
        self.put("b.config.js", "module.exports = { apps: [ { script: `a${ {b: '}'} }`, name:" + "{" * 50_000)
        self.put("docker-compose.yml", "services:\n" + "  a:\n    command: [\n" * 20_000)
        self.put("Dockerfile", 'CMD ["python", \nCMD\nENTRYPOINT\n' + "\\\n" * 50_000)
        self.put("Makefile", "a" * 200_000 + ":\n\t" + "b " * 50_000)
        self.put("x.service", "ExecStart=\nExecStart\n")
        self.put("pyproject.toml", "[project\nscripts = 3")
        began = time.perf_counter()
        find_starts(load_repo(self.root))
        self.assertLess(time.perf_counter() - began, 5)


if __name__ == "__main__":
    unittest.main()
