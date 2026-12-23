"""`migrate apply`: planned and written rewrites, the pin last, the clean-tree check. Offline."""

import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor.__main__ import main
from auditor.migrate.apply import apply_repo
from auditor.migrate.rewrite import PIN_LAST
from auditor.migrate.scaffold import GeneratedFile

from tests.test_migrate_synapses import TEMPLATE

CODE = 'import bittensor as bt\n\n\ndef run(x):\n    bt.logging.info(f"got {x}")\n    bt.logging.success("done")\n'
SETUP = "import logging\n\n\ndef configure():\n    logging.basicConfig(level=logging.INFO)\n"

SCAFFOLD = ("template/protocol_v11.py", "template/protocol_v11_server.py", "template/protocol_v11_client.py")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def write(self, files):
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def read(self, rel):
        return (self.root / rel).read_text(encoding="utf-8")

    def test_dry_run_prints_the_diff_and_changes_nothing(self):
        self.write({"pkg/m.py": CODE})
        code, out, err = run(["migrate", "apply", str(self.root)])
        self.assertEqual(self.read("pkg/m.py"), CODE)
        self.assertIn("planned, nothing written", out)
        self.assertIn("--- a/pkg/m.py", out)
        self.assertIn('+    logger.info(f"got {x}")', out)
        self.assertIn("L6 `bt.logging.success(\"done\")` -> `logger.info(\"done\")` (level changed: success -> info)", out)
        self.assertEqual((code, err), (1, ""))  # the logging setup is still to do

    def test_write_then_rerun_is_a_no_op(self):
        self.write({"pkg/m.py": CODE, "pkg/boot.py": SETUP, "requirements.txt": "bittensor==10.5.0\n"})
        first = apply_repo(self.root, write=True, force=True)
        self.assertTrue(first.written)
        self.assertEqual(first.exit_code, 0, [f.rule for f in first.remaining + first.follow_up])
        self.assertIn('    logger.info(f"got {x}")\n', self.read("pkg/m.py"))
        self.assertEqual(self.read("requirements.txt"), "bittensor>=11.3.16,<11.4\n")
        again = apply_repo(self.root)
        self.assertEqual(again.diff(), "")
        self.assertEqual([plan.path for plan in again.plans if plan.updated is not None], [])
        self.assertEqual((again.written, again.exit_code), (False, 0))

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_write_needs_a_clean_git_work_tree(self):
        self.write({"pkg/m.py": CODE})
        code, _out, err = run(["migrate", "apply", str(self.root), "--write"])
        self.assertEqual(code, 3)
        self.assertIn("not a git work tree", err)
        git = ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
               "-c", "commit.gpgsign=false"]
        for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "start"]):
            subprocess.run([*git, *step], check=True, capture_output=True)
        code, _out, err = run(["migrate", "apply", str(self.root), "--write"])
        self.assertEqual(code, 1, err)
        self.assertIn("logger.info(", self.read("pkg/m.py"))
        self.write({"pkg/n.py": CODE})  # untracked, so the tree is no longer clean
        code, _out, err = run(["migrate", "apply", str(self.root), "--write"])
        self.assertEqual(code, 3)
        self.assertIn("uncommitted", err)
        self.assertEqual(self.read("pkg/n.py"), CODE)
        code, _out, err = run(["migrate", "apply", str(self.root), "--write", "--force"])
        self.assertEqual(code, 1, err)
        self.assertIn("logger.info(", self.read("pkg/n.py"))

    def test_flags_are_checked_before_any_clone(self):
        with patch("auditor.migrate.command.cloned_repo") as clone:
            code, _out, err = run(["migrate", "apply", "https://github.com/owner/repo", "--write"])
            self.assertEqual(code, 3)
            self.assertIn("--write", err)
            code, _out, err = run(["migrate", "apply", str(self.root), "--force"])
            self.assertEqual(code, 3)
            self.assertIn("--force", err)
        clone.assert_not_called()

    def test_json_report(self):
        self.write({"pkg/m.py": CODE})
        code, out, _err = run(["migrate", "apply", str(self.root), "--json"])
        data = json.loads(out)
        self.assertEqual(data["schema"], "slra-migrate-apply/1")
        self.assertEqual(data["summary"]["rewritten"], 2)
        self.assertEqual(data["files"][0]["rewritten"][0]["new"], 'logger.info(f"got {x}")')
        self.assertNotIn("diff", data)
        self.assertEqual([finding["rule"] for finding in data["follow_up"]], ["B-LOG-SETUP"])
        self.assertIn("no miner or validator entrypoint", data["follow_up"][0]["message"])
        self.assertEqual((data["written"], data["exit_code"], code), (False, 1, 1))

    def test_the_pin_changes_last(self):
        self.write(
            {
                "pkg/m.py": CODE + "\n\ndef wallet():\n    return bt.MockWallet()\n",
                "pkg/boot.py": SETUP,
                "requirements.txt": "bittensor==10.5.0\n",
            }
        )
        result = apply_repo(self.root, write=True, force=True)
        declined = [(f.rule, why) for plan in result.plans for f, why in plan.declined]
        self.assertEqual(declined, [("A-DEP-PIN", PIN_LAST.format(count=1))])
        self.assertEqual(self.read("requirements.txt"), "bittensor==10.5.0\n")
        self.assertEqual(sorted(f.rule for f in result.remaining), ["A-DEP-PIN", "B-UNKNOWN"])
        self.assertEqual(result.follow_up, ())

    def test_printed_diff_redacts_secret_shaped_lines(self):
        secret = "0x" + "a1" * 32  # the shape safe_snippet hides: a 0x-prefixed 32-byte hex key
        self.write({"pkg/m.py": f'import bittensor as bt\n\nKEY = "{secret}"\n\n\ndef run():\n    bt.logging.info("x")\n'})
        patch_file = Path(tempfile.mkdtemp()) / "exact.patch"
        self.addCleanup(shutil.rmtree, patch_file.parent, ignore_errors=True)
        _code, out, _err = run(["migrate", "apply", str(self.root)])
        self.assertIn("\n <redacted>\n", out)
        self.assertNotIn(secret, out)
        _code, out, _err = run(["migrate", "apply", str(self.root), "--diff", str(patch_file)])
        self.assertIn(f"Exact patch written to {patch_file}.", out)
        self.assertNotIn(secret, out)
        self.assertIn(f' KEY = "{secret}"\n', patch_file.read_text(encoding="utf-8"))



class ScaffoldApplyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for rel, text in TEMPLATE.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def git(self, *args, root=None):
        return subprocess.run([*GIT, "-C", str(root or self.root), *args], check=True, capture_output=True)

    def commit(self):
        for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "state"]):
            if step[0] == "init" and (self.root / ".git").exists():
                continue
            self.git(*step)

    def test_scaffold_dry_run_writes_nothing(self):
        result = apply_repo(self.root, scaffold=True)
        self.assertEqual([f.path for f in result.scaffold.files], list(SCAFFOLD))
        for rel in SCAFFOLD:
            self.assertFalse((self.root / rel).exists())
            self.assertIn(f"--- /dev/null\n+++ b/{rel}\n", result.diff())
        self.assertFalse(result.written)
        self.assertEqual(result.exit_code, 1)
        self.assertIsNone(apply_repo(self.root).scaffold)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_scaffold_diff_applies_with_git(self):
        result = apply_repo(self.root, scaffold=True)
        copy = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, copy, ignore_errors=True)
        patch_file = copy / "scaffold.patch"
        patch_file.write_text(result.diff(), encoding="utf-8")
        self.git("init", "-q", root=copy)
        self.git("apply", "--include=template/protocol_v11*", str(patch_file), root=copy)
        for generated in result.scaffold.files:
            self.assertEqual((copy / generated.path).read_text(encoding="utf-8"), generated.text)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_scaffold_write_creates_files(self):
        self.commit()
        code, out, err = run(["migrate", "apply", str(self.root), "--scaffold", "--write", "--json"])
        self.assertEqual(code, 1, err)
        data = json.loads(out)
        self.assertTrue(data["written"])
        planned = apply_repo(self.root, scaffold=True, write=False)
        for rel in SCAFFOLD:
            self.assertTrue((self.root / rel).is_file(), rel)
        self.assertEqual(planned.scaffold.existing, SCAFFOLD)
        self.assertIn("template/protocol_v11_server.py", [f["path"] for f in data["scaffold"]["files"]])

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_scaffold_write_never_overwrites(self):
        (self.root / SCAFFOLD[1]).write_text("# mine\n", encoding="utf-8")
        self.commit()
        first = apply_repo(self.root, scaffold=True, write=True)
        self.assertEqual(first.scaffold.existing, (SCAFFOLD[1],))
        self.assertEqual((self.root / SCAFFOLD[1]).read_text(encoding="utf-8"), "# mine\n")
        self.assertTrue((self.root / SCAFFOLD[0]).is_file() and (self.root / SCAFFOLD[2]).is_file())
        self.commit()
        again = apply_repo(self.root, scaffold=True, write=True)
        self.assertEqual(again.scaffold.files, ())
        self.assertEqual(again.scaffold.existing, SCAFFOLD)
        self.assertFalse(again.written)
        self.assertNotIn("/dev/null", again.diff())
        code, out, _err = run(["migrate", "apply", str(self.root), "--scaffold"])
        self.assertIn("not overwritten", out)

    def test_withheld_file_is_reported(self):
        def bad_client(protocol_path, synapses, *, package):
            text = "# slra-scaffold/2 client from x\nimport bittensor\n\nbittensor.dendrite_v2()\n"
            return GeneratedFile("template/protocol_v11_client.py", "client", protocol_path, text), []

        with patch("auditor.migrate.scaffold.client_module", bad_client):
            result = apply_repo(self.root, scaffold=True)
        self.assertEqual(result.scaffold.files, ())
        withheld = dict(result.scaffold.withheld)
        self.assertEqual(sorted(withheld), sorted(SCAFFOLD))
        self.assertIn("B-UNKNOWN", withheld["template/protocol_v11_client.py"])
        self.assertIn("template/protocol_v11_client.py", withheld["template/protocol_v11.py"])
        [task] = [t for t in result.scaffold.tasks if t.kind == "self-check"]
        self.assertEqual(task.path, "template/protocol.py")
        self.assertEqual(result.exit_code, 1)

    def test_cli_scaffold_json_and_markdown(self):
        code, out, _err = run(["migrate", "apply", str(self.root), "--scaffold", "--json"])
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual([(f["path"], f["kind"], f["source"]) for f in data["scaffold"]["files"]],
                         [(rel, kind, "template/protocol.py") for rel, kind in zip(SCAFFOLD, ("models", "server", "client"))])
        self.assertEqual((data["scaffold"]["existing"], data["scaffold"]["withheld"]), ([], []))
        kinds = {task["kind"] for task in data["scaffold"]["tasks"]}
        self.assertTrue({"forward", "blacklist", "priority", "call-site", "deserialize"} <= kinds)
        task = next(t for t in data["scaffold"]["tasks"] if t["kind"] == "forward")
        self.assertEqual((task["path"], task["line"]), ("neurons/miner.py", 6))
        self.assertNotIn("text", data["scaffold"]["files"][0])
        _code, out, _err = run(["migrate", "apply", str(self.root), "--json"])
        self.assertIsNone(json.loads(out)["scaffold"])
        _code, out, _err = run(["migrate", "apply", str(self.root), "--scaffold"])
        self.assertIn("## Scaffold", out)
        self.assertIn("`template/protocol_v11_server.py` (server", out)
        self.assertIn("`neurons/miner.py:6`", out)
        self.assertIn("+++ b/template/protocol_v11_client.py", out)


if __name__ == "__main__":
    unittest.main()
