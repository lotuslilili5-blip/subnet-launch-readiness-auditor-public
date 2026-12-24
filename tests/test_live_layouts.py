"""Layouts and key locations seen in live subnets. Static text only.

Every phrase below is an inert stand-in built from invalid words; no real
mnemonic, key or third-party source appears in these tests.
"""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from auditor import run_audit
from auditor.__main__ import main
from auditor.report import to_json, to_markdown

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples/fixtures"
STAND_IN = "zzinert " * 11 + "zzstop"


class LiveLayoutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(FIXTURES / "complete", self.root, dirs_exist_ok=True)

    def put(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def keys(self, **kwargs):
        return run_audit(self.root, **kwargs).check("no_hardcoded_keys")

    # Key material by location -------------------------------------------

    def test_key_material_in_tests_fixtures_or_docs_warns_without_hard_fail(self):
        cases = {
            "tests/conftest.py": f'MNEMONIC = "{STAND_IN}"\n',
            "pkg/test_wallet.py": f'mnemonic = "{STAND_IN}"\n',
            "bot/fixtures/keys.py": f'mnemonic = "{STAND_IN}"\n',
            "docs/miner.md": '```json\n{\n  "hotkey_phrase": "' + STAND_IN + '"\n}\n```\n',
            "tests/data/vectors.json": '{"pem": "-----BEGIN PRIVATE KEY-----\\nzz\\n'
                                       '-----END PRIVATE KEY-----"}\n',
            "crates/keys/src/lib.rs": "pub fn derive() {}\n\n#[cfg(test)]\nmod tests {\n"
                                      "    // mnemonic used by the derivation test\n"
                                      f'    const PHRASE: &str = "{STAND_IN}";\n}}\n',
        }
        for name, body in cases.items():
            with self.subTest(name=name):
                self.put(name, body)
                report = run_audit(self.root)
                check = report.check("no_hardcoded_keys")
                self.assertEqual(check.status, "warn", to_markdown(report))
                self.assertFalse(check.hard_fail)
                self.assertFalse(report.hard_fail)
                self.assertIn(name, [e.path for e in check.evidence])
                self.assertIn("review manually", check.summary)
                for output in (to_markdown(report), to_json(report)):
                    self.assertNotIn(STAND_IN, output)
                (self.root / name).unlink()

    def test_key_material_in_runtime_code_still_hard_fails_and_lists_all(self):
        self.put("tests/conftest.py", f'MNEMONIC = "{STAND_IN}"\n')
        self.put("ops/debug_receipts.py", f'MNEMONIC = "{STAND_IN}"\n')
        self.put("local_stack/wallets/miner/hotkeys/default", f'"{STAND_IN}" mnemonic\n')
        report = run_audit(self.root)
        check = report.check("no_hardcoded_keys")
        self.assertEqual(check.status, "fail")
        self.assertTrue(check.hard_fail)
        self.assertEqual(report.exit_code, 2)
        paths = [e.path for e in check.evidence]
        self.assertIn("ops/debug_receipts.py", paths)
        self.assertIn("local_stack/wallets/miner/hotkeys/default", paths)
        self.assertIn("tests/conftest.py", paths)
        self.assertLess(paths.index("ops/debug_receipts.py"), paths.index("tests/conftest.py"))
        self.assertIn("2 place(s) outside", check.summary)
        self.assertNotIn(STAND_IN, to_json(report))

    def test_rust_key_before_the_test_module_still_hard_fails(self):
        self.put("crates/keys/src/lib.rs",
                 f'// mnemonic\nconst PHRASE: &str = "{STAND_IN}";\n\n#[cfg(test)]\nmod tests {{}}\n')
        self.assertTrue(self.keys().hard_fail)

    # Entrypoints ------------------------------------------------------------

    def role_dirs_only(self):
        shutil.rmtree(self.root / "neurons")

    def test_role_directories_with_asgi_apps_or_main_are_entrypoints(self):
        self.role_dirs_only()
        # Role directories without __init__.py, as in uvicorn/FastAPI subnets.
        self.put("miner/asgi.py",
                 "from fastapi import FastAPI\n"
                 "def factory_app(debug=False):\n"
                 "    metagraph = load_metagraph()\n"
                 "    app = FastAPI(debug=debug)\n"
                 "    app.state.metagraph = metagraph\n"
                 "    return app\n"
                 "def load_metagraph():\n    return object()\n"
                 "app = factory_app(debug=True)\n")
        self.put("validator/main.py",
                 "def main():\n    wallet = open_wallet()\n    print(wallet)\n"
                 "def open_wallet():\n    return 'w'\n"
                 "if __name__ == '__main__':\n    main()\n")
        report = run_audit(self.root)
        miner = report.check("miner_entrypoint")
        validator = report.check("validator_entrypoint")
        self.assertEqual(miner.status, "pass", to_markdown(report))
        self.assertEqual(validator.status, "pass", to_markdown(report))
        self.assertIn("module-level app", miner.evidence[0].message)
        self.assertEqual(miner.evidence[0].path, "miner/asgi.py")
        self.assertEqual(miner.evidence[0].line, 9)
        self.assertIn("role directory", miner.summary)
        self.assertFalse(report.hard_fail)

    def test_main_guard_serving_a_module_level_app_reaches_its_factory(self):
        self.role_dirs_only()
        factory = ("def factory_app():\n    metagraph = load()\n    return metagraph\n"
                   "def load():\n    return object()\n")
        self.put("miner/asgi.py", factory + "app = factory_app()\n"
                 "if __name__ == '__main__':\n    import uvicorn\n    uvicorn.run(app)\n")
        self.put("validator/server.py", factory + "server = factory_app()\n"
                 "if __name__ == '__main__':\n    run(server)\n")
        report = run_audit(self.root)
        self.assertEqual(report.check("miner_entrypoint").status, "pass", to_markdown(report))
        self.assertEqual(report.check("validator_entrypoint").status, "pass", to_markdown(report))
        # A module-level object the entry never uses is not evidence.
        self.put("miner/asgi.py", factory + "app = factory_app()\n"
                 "if __name__ == '__main__':\n    print('idle')\n")
        self.assertTrue(run_audit(self.root).check("miner_entrypoint").hard_fail)

    def test_role_directory_app_needs_a_call_and_reachable_evidence(self):
        self.role_dirs_only()
        self.put("validator/main.py",
                 "def main():\n    wallet = make()\n    print(wallet)\ndef make():\n    return 1\n"
                 "if __name__ == '__main__':\n    main()\n")
        self.assertEqual(run_audit(self.root).check("validator_entrypoint").status, "pass")
        for body in ("app = None\n",
                     "from fastapi import FastAPI\napp = FastAPI()\n",
                     "def unused():\n    metagraph = 1\n    return metagraph\n"
                     "from fastapi import FastAPI\napp = FastAPI()\n"):
            with self.subTest(body=body):
                self.put("miner/asgi.py", body)
                check = run_audit(self.root).check("miner_entrypoint")
                self.assertEqual(check.status, "fail")
                self.assertTrue(check.hard_fail)

    def test_a_role_directory_may_be_a_project_of_its_own(self):
        # Live subnets package their miner and their validator separately. A project
        # with any other name stays apart, also when it holds a miner/ folder.
        self.role_dirs_only()
        body = "def main():\n    wallet = make()\n    print(wallet)\ndef make():\n    return 1\n"
        self.put("other/pyproject.toml", '[project]\nname = "other"\n')
        self.put("other/miner/main.py", body)
        self.put("validator/main.py", body)
        report = run_audit(self.root)
        self.assertEqual(report.check("validator_entrypoint").status, "pass", to_markdown(report))
        self.assertTrue(report.check("miner_entrypoint").hard_fail)
        self.put("miner/pyproject.toml", '[project]\nname = "miner"\n')
        self.put("miner/main.py", body)
        report = run_audit(self.root)
        self.assertEqual(report.check("miner_entrypoint").status, "pass", to_markdown(report))
        self.assertEqual(report.check("miner_entrypoint").evidence[0].path, "miner/main.py")

    def test_role_specific_entrypoints_can_be_named_separately(self):
        self.role_dirs_only()
        self.put("services/solver_cli.py",
                 "import click\n@click.group()\ndef cli():\n    wallet = load_wallet()\n    print(wallet)\n"
                 "def load_wallet():\n    return object()\n")
        self.put("services/scorer.py",
                 "def run():\n    reward = compute_reward()\n    print(reward)\n"
                 "def compute_reward():\n    return 1.0\n"
                 "if __name__ == '__main__':\n    run()\n")
        report = run_audit(self.root, miner_entrypoint="services/solver_cli.py:cli",
                           validator_entrypoint="services/scorer.py")
        self.assertEqual(report.check("miner_entrypoint").status, "pass", to_markdown(report))
        self.assertEqual(report.check("validator_entrypoint").status, "pass", to_markdown(report))
        self.assertIn("--miner-entrypoint", report.check("miner_entrypoint").evidence[0].message)
        # A named entry must still carry reachable evidence.
        self.put("services/empty.py", "def run():\n    return 1\n")
        report = run_audit(self.root, miner_entrypoint="services/empty.py:run")
        self.assertTrue(report.check("miner_entrypoint").hard_fail)

    def test_role_specific_entrypoint_cli_errors_are_tool_errors(self):
        self.role_dirs_only()
        for flags in (["--miner-entrypoint", "../outside.py"],
                      ["--validator-entrypoint", "missing.py"],
                      ["--miner-entrypoint", "README.md"],
                      ["--miner-entrypoint", "neurons_gone.py:"]):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(flags=flags), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                self.assertEqual(main([str(self.root), *flags]), 3)
            self.assertEqual(out.getvalue(), "")

    def test_role_specific_entrypoints_work_from_the_cli(self):
        self.role_dirs_only()
        self.put("svc/m.py", "def main():\n    wallet = make()\n    print(wallet)\ndef make():\n    return 1\n")
        self.put("svc/v.py", "def main():\n    metagraph = make()\n    print(metagraph)\ndef make():\n    return 1\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([str(self.root), "--json", "--miner-entrypoint", "svc/m.py",
                         "--validator-entrypoint", "svc/v.py"])
        data = json.loads(out.getvalue())
        self.assertFalse(data["hard_fail"], data["hard_fail_reasons"])
        self.assertIn(code, (0, 1))

    def test_non_python_subnet_is_reported_as_unsupported_not_missing(self):
        shutil.rmtree(self.root / "neurons")
        for path in list(self.root.rglob("*.py")):
            path.unlink()
        self.put("go.mod", "module example.invalid/subnet\n\ngo 1.22\n")
        self.put("cmd/miner/main.go", "package main\n\nfunc main() {\n\tstart()\n}\n")
        self.put("cmd/validator/main.go", "package main\n\nfunc main() {\n\tstart()\n}\n")
        for name in ("internal/a.go", "internal/b.go", "internal/c.go"):
            self.put(name, "package internal\n")
        report = run_audit(self.root)
        for role in ("miner", "validator"):
            check = report.check(f"{role}_entrypoint")
            self.assertEqual(check.status, "warn", to_markdown(report))
            self.assertFalse(check.hard_fail)
            self.assertIn("Go", check.summary)
            self.assertIn("verify manually", check.summary)
            self.assertEqual(check.evidence[0].path, f"cmd/{role}/main.go")
        self.assertFalse(report.hard_fail)

    def test_python_subnet_with_some_native_code_still_needs_python_entries(self):
        shutil.rmtree(self.root / "neurons")
        self.put("tools/main.go", "package main\n\nfunc main() {}\n")
        report = run_audit(self.root)
        self.assertTrue(report.check("miner_entrypoint").hard_fail)
        self.assertTrue(report.check("validator_entrypoint").hard_fail)

    def test_non_python_files_without_a_native_main_are_still_missing(self):
        shutil.rmtree(self.root / "neurons")
        for path in list(self.root.rglob("*.py")):
            path.unlink()
        for name in ("lib/a.go", "lib/b.go", "lib/c.go"):
            self.put(name, "package lib\n")
        self.assertTrue(run_audit(self.root).check("miner_entrypoint").hard_fail)


if __name__ == "__main__":
    unittest.main()
