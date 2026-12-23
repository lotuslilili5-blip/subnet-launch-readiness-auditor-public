"""`migrate verify`: what is left, what the migration introduced or broke, logging. Offline."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor.__main__ import main
from auditor.migrate import adapter
from auditor.migrate.report import VERIFY_SCHEMA, verify_to_markdown
from auditor.migrate.apply import apply_repo
from auditor.migrate.verify import verify_repo

from tests.test_migrate_synapses import TEMPLATE

V11 = 'import bittensor as bt\n\nsub = bt.Subtensor("finney")\ngraph = sub.subnets.metagraph(1)\n'
PIN = "bittensor>=11.1,<12\n"
V10_CALL = 'import bittensor as bt\nsub = bt.Subtensor("finney")\ngraph = sub.metagraph(1)\n'
INVENTED = 'import bittensor as bt\nsub = bt.Subtensor("finney")\ngraph = sub.subnets.metagraf(1)\n'
MINER = (
    "{imports}"
    "def load_wallet():\n    raise NotImplementedError\n"
    "def main():\n    wallet = load_wallet(); axon = wallet.axon\n    print(wallet, axon)\n"
    "if __name__ == '__main__':\n    main()\n"
)


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.current = self.root / "current"
        self.before = self.root / "before"
        self.current.mkdir()
        self.before.mkdir()

    def write(self, base, files):
        for rel, text in files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def test_a_clean_v11_repo_passes(self):
        self.write(self.current, {"pkg/m.py": V11, "requirements.txt": PIN})
        result = verify_repo(self.current)
        self.assertEqual(result.exit_code, 0, [f.rule for f in result.scan.findings])
        self.assertEqual((result.introduced, result.broken), ((), ()))
        self.assertEqual((result.logging, result.logging_required), (None, None))
        self.assertIn("**Result: PASSED**", verify_to_markdown(result))

    def test_v10_code_is_work_remaining(self):
        self.write(self.current, {"pkg/m.py": 'import bittensor as bt\nbt.logging.info("x")\n'})
        result = verify_repo(self.current)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual([f.rule for f in result.scan.findings], ["A-LOG-CALL"])
        self.assertEqual(result.introduced, ())
        self.assertIn("**Result: WORK REMAINS**", verify_to_markdown(result))

    def test_an_invented_call_fails(self):
        self.write(self.before, {"m.py": V10_CALL})
        self.write(self.current, {"m.py": INVENTED})
        result = verify_repo(self.current, baseline=self.before)
        self.assertEqual(result.exit_code, 2)
        self.assertEqual([(f.rule, f.line) for f in result.introduced], [("B-UNKNOWN", 3)])
        text = verify_to_markdown(result)
        self.assertIn("**Result: FAILED**", text)
        self.assertIn("bittensor.Subtensor.subnets.metagraf is not in bittensor 11.3.16", text)

    def test_only_findings_beyond_the_baselines_count_as_introduced(self):
        self.write(self.before, {"m.py": V10_CALL})
        self.write(self.current, {"m.py": "# a line above moves everything down\n" + V10_CALL + "more = sub.metagraph(2)\n"})
        result = verify_repo(self.current, baseline=self.before)
        self.assertEqual([(f.rule, f.line) for f in result.introduced], [("B-SUBTENSOR", 5)])
        self.assertEqual(result.exit_code, 2)

    def test_the_same_finding_under_another_name_is_not_introduced(self):
        """The adapter hands out AsyncSubtensor at the top, so its message names it by another path."""
        use = "print(AsyncSubtensor._get_block_hash.cache_info())\n"
        self.write(self.before, {"m.py": f"from bittensor.core.async_subtensor import AsyncSubtensor\n{use}"})
        copy = {adapter.CORE: adapter.text(adapter.CORE)}
        for more, introduced in (("", []), ("print(AsyncSubtensor._get_block_hash.cache_clear())\n", [3])):
            with self.subTest(more):
                code = f"from bittensor_v10 import AsyncSubtensor\n{use}{more}"
                self.write(self.current, {"m.py": code, **copy})
                result = verify_repo(self.current, baseline=self.before)
                self.assertEqual([f.line for f in result.scan.findings], [2, *introduced])
                self.assertEqual([f.line for f in result.introduced], introduced)

    def test_a_file_broken_by_the_migration_fails(self):
        self.write(
            self.before,
            {
                "a.py": "import bittensor as bt\nx = 1\n",
                "b.py": "def f(:\n    pass\n",
                "c.py": "def g():\n    return 1\n",
                "same.py": "def f(:\n",
            },
        )
        self.write(
            self.current,
            {
                "a.py": "import bittensor as bt\nx = (\n",  # no longer parses
                "b.py": "def f(:\n    return 1\n",  # changed, but broken before as well
                "c.py": "def g():\n    pass\nreturn 1\n",  # parses, but does not compile
                "d.py": "x = [\n",  # new
                "same.py": "def f(:\n",  # unchanged
            },
        )
        result = verify_repo(self.current, baseline=self.before)
        self.assertEqual([item.path for item in result.broken], ["a.py", "c.py", "d.py"])
        self.assertIn("'return' outside function", result.broken[1].message)
        self.assertEqual(result.broken[1].line, 3)
        self.assertEqual(result.exit_code, 2)
        self.assertIn(
            "**Result: FAILED** — 3 files the migration changed or added do not compile.",
            verify_to_markdown(result),
        )

    def test_without_a_baseline_files_that_use_bittensor_must_compile(self):
        self.write(self.current, {"a.py": "import bittensor as bt\nx = (\n", "b.py": "def f(:\n"})
        result = verify_repo(self.current)
        self.assertEqual([item.path for item in result.broken], ["a.py"])
        self.assertEqual(result.exit_code, 2)
        self.assertIn("**Result: FAILED** — 1 file that mentions bittensor does not compile.", verify_to_markdown(result))

    def test_logging_must_be_configured_after_a_log_migration(self):
        self.write(self.before, {"neurons/miner.py": MINER.format(imports='import bittensor as bt\nbt.logging.info("up")\n')})
        migrated = MINER.format(imports='import logging\nlogger = logging.getLogger(__name__)\nlogger.info("up")\n')
        self.write(self.current, {"neurons/miner.py": migrated})
        result = verify_repo(self.current, baseline=self.before)
        self.assertTrue(result.logging_required)
        self.assertEqual(result.logging.found, ())
        self.assertEqual(result.exit_code, 1)
        self.assertIn("**Missing.**", verify_to_markdown(result))
        configured = migrated.replace("logger.info", "logging.basicConfig(level=logging.INFO)\nlogger.info", 1)
        self.write(self.current, {"neurons/miner.py": configured})
        result = verify_repo(self.current, baseline=self.before)
        self.assertEqual([item.path for item in result.logging.found], ["neurons/miner.py"])
        self.assertEqual(result.exit_code, 0)

    def test_logging_is_not_required_when_the_baseline_did_not_use_bt_logging(self):
        self.write(self.before, {"m.py": V10_CALL})
        self.write(self.current, {"m.py": V11})
        result = verify_repo(self.current, baseline=self.before)
        self.assertEqual((result.logging_required, result.exit_code), (False, 0))

    def test_without_a_baseline_logging_is_not_checked(self):
        self.write(self.current, {"m.py": V11})
        self.assertIn("Not checked: no baseline", verify_to_markdown(verify_repo(self.current)))

    def test_native_references_are_listed(self):
        self.write(self.current, {"m.py": 'from bittensor.sp_core import Keypair\npair = Keypair.create_from_uri("x")\n'})
        result = verify_repo(self.current)
        self.assertEqual(result.exit_code, 0)
        self.assertIn("`bittensor.sp_core.Keypair.create_from_uri`", verify_to_markdown(result))

    def test_cli_json_and_exit_codes(self):
        self.write(self.current, {"m.py": V11, "requirements.txt": PIN})
        code, out, err = run(["migrate", "verify", str(self.current), "--json"])
        data = json.loads(out)
        self.assertEqual((code, err, data["schema"], data["result"], data["exit_code"]), (0, "", VERIFY_SCHEMA, "passed", 0))
        self.write(self.before, {"m.py": V10_CALL})
        self.write(self.current, {"m.py": INVENTED})
        report = self.root / "report.md"
        code, out, _err = run(["migrate", "verify", str(self.current), "--baseline", str(self.before), "--output", str(report)])
        self.assertEqual(code, 2)
        self.assertEqual(report.read_text(encoding="utf-8"), out)
        code, out, _err = run(["migrate", "verify", str(self.current), "--baseline", str(self.before), "--json"])
        data = json.loads(out)
        self.assertEqual((code, data["result"]), (2, "failed"))
        self.assertEqual([item["rule"] for item in data["introduced"]], ["B-UNKNOWN"])

    def test_a_missing_baseline_is_an_input_error_before_any_clone(self):
        with patch("auditor.migrate.command.cloned_repo") as clone:
            code, out, err = run(["migrate", "verify", "https://github.com/owner/repo", "--baseline", str(self.root / "missing")])
        clone.assert_not_called()
        self.assertEqual((code, out), (3, ""))
        self.assertIn("baseline", err)
        code, _out, err = run(["migrate", "verify", str(self.current), "--baseline", str(self.root / "missing")])
        self.assertEqual(code, 3)



SERVER = "template/protocol_v11_server.py"
VERIFY_TRY = (
    "        try:\n"
    "            caller = bittensor.http_auth.verify(\n"
    "                headers,\n"
    "                raw,\n"
    '                method="POST",\n'
    '                path="/dummy",\n'
    "                self_hotkey_ss58=hotkey_ss58,\n"
    "                expected_crypto_type=schemes.get(\n"
    '                    headers.get("x-bittensor-hotkey", ""), bittensor.CRYPTO_SR25519\n'
    "                ),\n"
    "                nonce_store=store,\n"
    "            )\n"
    "        except bittensor.http_auth.AuthError as error:\n"
    '            return JSONResponse({"error": str(error)}, status_code=401)\n'
)


class ScaffoldVerifyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.current = self.root / "current"
        self.before = self.root / "before"
        for base in (self.current, self.before):
            for rel, text in TEMPLATE.items():
                path = base / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        applied = apply_repo(self.current, scaffold=True, write=True, force=True)
        self.assertEqual(len(applied.scaffold.files), 3)

    def test_generated_scaffold_passes_verify(self):
        result = verify_repo(self.current, baseline=self.before)
        self.assertEqual(result.scaffold, (
            ("template/protocol_v11.py", "models"),
            ("template/protocol_v11_client.py", "client"),
            ("template/protocol_v11_server.py", "server"),
        ))
        self.assertEqual((result.integrity, result.introduced, result.broken), ((), (), ()))
        self.assertNotEqual(result.exit_code, 2)
        text = verify_to_markdown(result)
        self.assertIn("## Scaffold checks", text)
        self.assertIn("`template/protocol_v11_server.py` (server): passed", text)

    def test_hollowed_route_fails_verify(self):
        path = self.current / SERVER
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count(VERIFY_TRY), 1)
        path.write_text(text.replace(VERIFY_TRY, "        caller = None\n"), encoding="utf-8")
        result = verify_repo(self.current, baseline=self.before)
        [problem] = result.integrity
        self.assertEqual(problem.path, SERVER)
        self.assertIn("route /dummy differs", problem.message)
        self.assertEqual((result.exit_code, result.verdict), (2, "failed"))
        code, out, _err = run(["migrate", "verify", str(self.current), "--baseline", str(self.before), "--json"])
        data = json.loads(out)
        self.assertEqual(code, 2)
        self.assertEqual(data["summary"]["scaffold_problems"], 1)
        self.assertEqual(data["scaffold"]["problems"][0]["path"], SERVER)
        self.assertEqual(len(data["scaffold"]["files"]), 3)
        _code, out, _err = run(["migrate", "verify", str(self.current)])
        self.assertIn("scaffold file fails the integrity check", out)
        self.assertIn(f"`{SERVER}:", out)

    def test_removing_the_marker_does_not_skip_the_check(self):
        path = self.current / SERVER
        text = path.read_text(encoding="utf-8").split("\n", 1)[1]
        path.write_text(text.replace(VERIFY_TRY, "        caller = None\n"), encoding="utf-8")
        result = verify_repo(self.current)
        self.assertIn((SERVER, "server"), result.scaffold)
        self.assertEqual([p.path for p in result.integrity], [SERVER])
        self.assertEqual(result.exit_code, 2)

    def test_unmarked_files_are_not_checked(self):
        for rel in ("template/protocol_v11.py", "template/protocol_v11_client.py", SERVER):
            path = self.current / rel
            text = path.read_text(encoding="utf-8").split("\n", 1)[1]
            path.unlink()
            renamed = path.with_name(path.name.replace("_v11", "_new"))
            renamed.write_text(text.replace(VERIFY_TRY, "        caller = None\n"), encoding="utf-8")
        result = verify_repo(self.current)
        self.assertEqual((result.scaffold, result.integrity), ((), ()))
        self.assertNotIn("## Scaffold checks", verify_to_markdown(result))


    # ---- final review of stage 3 -----------------------------------------

    def hollow(self):
        return (self.current / SERVER).read_text(encoding="utf-8").replace(VERIFY_TRY, "        caller = None\n")

    def test_a_bom_or_a_large_scaffold_file_is_still_checked(self):
        path = self.current / SERVER
        path.write_bytes(b"\xef\xbb\xbf" + self.hollow().encode("utf-8"))
        self.assertEqual([p.path for p in verify_repo(self.current).integrity], [SERVER])
        path.write_text(self.hollow() + "#" + "x" * 1_100_000 + "\n", encoding="utf-8")
        self.assertEqual([p.path for p in verify_repo(self.current).integrity], [SERVER])

    def test_patching_http_auth_anywhere_fails(self):
        miner = self.current / "neurons" / "miner.py"
        miner.write_text(miner.read_text(encoding="utf-8") + "\nimport bittensor as bt\nbt.http_auth.verify = lambda *a, **k: None\n",
                         encoding="utf-8")
        (self.current / "tests").mkdir()
        (self.current / "tests" / "test_auth.py").write_text(
            "import bittensor\nbittensor.http_auth.verify = None\n", encoding="utf-8")
        result = verify_repo(self.current)
        [problem] = result.integrity
        self.assertEqual(problem.path, "neurons/miner.py")
        self.assertIn("bittensor.http_auth.verify", problem.message)
        self.assertEqual(result.exit_code, 2)
        self.assertIn("neurons/miner.py", verify_to_markdown(result))

    def test_a_new_copy_of_bittensor_fails_against_the_baseline(self):
        package = self.current / "bittensor"
        package.mkdir()
        (package / "__init__.py").write_text("from . import http_auth\n", encoding="utf-8")
        (package / "http_auth.py").write_text("def verify(*args, **kwargs):\n    return None\n", encoding="utf-8")
        (self.current / "neurons" / "bittensor.py").write_text("", encoding="utf-8")
        result = verify_repo(self.current, baseline=self.before)
        self.assertEqual(sorted(p.path for p in result.integrity), ["bittensor/__init__.py", "neurons/bittensor.py"])
        self.assertTrue(all("copy of bittensor" in p.message for p in result.integrity))
        self.assertEqual(result.exit_code, 2)

    def test_the_baseline_says_which_scaffold_must_exist(self):
        (self.current / SERVER).unlink()
        result = verify_repo(self.current, baseline=self.before)
        self.assertEqual(result.missing, (SERVER,))
        self.assertEqual(result.integrity, ())
        self.assertEqual(result.exit_code, 1)
        text = verify_to_markdown(result)
        self.assertIn("1 expected scaffold file missing", text)
        self.assertIn(f"`{SERVER}`", text)
        data = json.loads(run(["migrate", "verify", str(self.current), "--baseline", str(self.before), "--json"])[1])
        self.assertEqual(data["scaffold"]["missing"], [SERVER])
        self.assertEqual(data["summary"]["scaffold_missing"], 1)
        self.assertEqual(verify_repo(self.current).missing, ())  # without a baseline nothing is expected

    def test_a_route_the_baseline_serves_must_stay(self):
        path = self.current / SERVER
        text = path.read_text(encoding="utf-8")
        start, end = text.index('    @router.post("/dummy")'), text.index("    return router\n")
        path.write_text(text[:start] + text[end:], encoding="utf-8")
        [problem] = verify_repo(self.current, baseline=self.before).integrity
        self.assertEqual(problem.path, SERVER)
        self.assertIn("route /dummy", problem.message)
        self.assertEqual(verify_repo(self.current).integrity, ())  # without a baseline nothing is expected

    def test_an_expected_file_is_checked_without_marker_or_name(self):
        path = self.current / "template" / "protocol_v11.py"
        path.write_text(path.read_text(encoding="utf-8").split("\n", 1)[1] + "\nimport sys\nsys.modules['x'] = None\n",
                        encoding="utf-8")
        result = verify_repo(self.current, baseline=self.before)
        self.assertEqual({p.path for p in result.integrity}, {"template/protocol_v11.py"})


if __name__ == "__main__":
    unittest.main()


class DeletedImportTests(unittest.TestCase):
    """With a baseline, importing a module the migration deleted fails verify."""

    PROTOCOL = "import bittensor as bt\n\n\nclass Ping(bt.Synapse):\n    text: str\n"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.before = self.root / "before"
        self.current = self.root / "current"

    def tree(self, base, files):
        for rel, text in files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def check(self, current, extra_before=None):
        before = {"pkg/__init__.py": "", "pkg/protocol.py": self.PROTOCOL, **(extra_before or {})}
        self.tree(self.before, {**current, **before})
        self.tree(self.current, current)
        return verify_repo(self.current, baseline=self.before)

    def places(self, result):
        return [(item.path, item.line, item.message) for item in result.deleted_imports]

    def test_the_package_init_still_importing_the_protocol_fails(self):
        result = self.check({"pkg/__init__.py": '"""pkg."""\nfrom . import protocol\n'})
        self.assertEqual(
            self.places(result),
            [("pkg/__init__.py", 2, "imports .protocol, which the migration deleted (pkg/protocol.py)")],
        )
        self.assertEqual(result.exit_code, 2)

    def test_absolute_imports_of_a_deleted_module_fail(self):
        result = self.check({
            "pkg/__init__.py": "",
            "neurons/miner.py": "from pkg.protocol import Ping\n",
            "neurons/validator.py": "import os\nfrom pkg import protocol\n",
            "tools/probe.py": "import pkg.protocol as p\n",
            "pkg/user.py": "from .protocol import Ping\n",
        })
        self.assertEqual(
            self.places(result),
            [
                ("neurons/miner.py", 1, "imports pkg.protocol, which the migration deleted (pkg/protocol.py)"),
                ("neurons/validator.py", 2, "imports pkg.protocol, which the migration deleted (pkg/protocol.py)"),
                ("pkg/user.py", 1, "imports .protocol, which the migration deleted (pkg/protocol.py)"),
                ("tools/probe.py", 1, "imports pkg.protocol, which the migration deleted (pkg/protocol.py)"),
            ],
        )

    def test_guarded_and_type_checking_imports_are_not_flagged(self):
        result = self.check({
            "pkg/__init__.py": "",
            "neurons/miner.py": (
                "try:\n    from pkg.protocol import Ping\nexcept ImportError:\n    Ping = None\n"
                "try:\n    import pkg.protocol\nexcept (ValueError, ModuleNotFoundError):\n    pass\n"
            ),
            "neurons/validator.py": (
                "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from pkg.protocol import Ping\n"
            ),
        })
        self.assertEqual(self.places(result), [])

    def test_a_module_that_still_exists_somewhere_is_not_deleted(self):
        result = self.check(
            {
                "pkg/__init__.py": "",
                "pkg/protocol/__init__.py": "",
                "other/lib/__init__.py": "",
                "other/lib/util.py": "",
                "neurons/miner.py": "from pkg.protocol import x\nimport lib.util\n",
            },
            extra_before={"vendor/lib/__init__.py": "", "vendor/lib/util.py": ""},
        )
        self.assertEqual(self.places(result), [])

    def test_the_standard_library_and_bittensor_are_never_local(self):
        result = self.check(
            {"pkg/__init__.py": "", "neurons/miner.py": "import json\nimport bittensor\nfrom bittensor import Wallet\n"},
            extra_before={"json.py": "", "bittensor/__init__.py": ""},
        )
        self.assertEqual(self.places(result), [])

    def test_without_a_baseline_nothing_is_checked(self):
        self.tree(self.current, {"neurons/miner.py": "from pkg.protocol import Ping\n"})
        self.assertEqual(verify_repo(self.current).deleted_imports, ())

    def test_reports_name_the_deleted_imports(self):
        from auditor.migrate.report import verify_to_dict

        result = self.check({"pkg/__init__.py": "from . import protocol\n"})
        text = verify_to_markdown(result)
        self.assertIn("## Imports of deleted modules (1)", text)
        self.assertIn("`pkg/__init__.py:1` imports .protocol, which the migration deleted (pkg/protocol.py)", text)
        self.assertIn("1 import of a deleted module", text)
        data = verify_to_dict(result)
        self.assertEqual(data["summary"]["deleted_imports"], 1)
        self.assertEqual(data["deleted_imports"][0]["path"], "pkg/__init__.py")
