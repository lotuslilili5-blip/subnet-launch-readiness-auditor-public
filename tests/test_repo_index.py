"""The file inventory: every file read and parsed once, imports found without walking the folder again."""

import ast
import gc
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor import files, run_audit
from auditor.files import load_repo


class RepoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def test_a_file_is_parsed_once(self):
        self.put("a.py", "x = 1\n")
        repo = load_repo(self.root)
        first = repo.tree(Path("a.py"))
        self.assertIsNotNone(first)
        self.assertIs(repo.tree(Path("a.py")), first)

    def test_the_nodes_of_a_file_are_those_of_ast_walk(self):
        for path in (Path(files.__file__), Path(__file__)):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            self.assertEqual(list(map(id, files.walk(tree))), list(map(id, ast.walk(tree))))

    def test_a_file_that_does_not_parse_has_no_tree_but_a_reason(self):
        self.put("broken.py", "ok = 1\ndef f(:\n")
        self.put("deep.py", "x = " + "(" * 5000 + ")" * 5000 + "\n")
        repo = load_repo(self.root)
        self.assertIsNone(repo.tree(Path("broken.py")))
        self.assertEqual(repo.syntax_error(Path("broken.py"))[0], 2)
        self.assertIsNone(repo.tree(Path("deep.py")))
        self.assertIsNotNone(repo.syntax_error(Path("deep.py")))
        self.assertIsNone(repo.tree(Path("absent.py")))
        self.assertIsNone(repo.syntax_error(Path("absent.py")))

    def test_the_trees_kept_in_memory_are_bounded(self):
        for index in range(6):
            self.put(f"m{index}.py", f"value = {index}\n" * 20)
        with mock.patch.object(files, "TREE_CHARS", 700):
            repo = load_repo(self.root)
            for index in range(6):
                self.assertIsNotNone(repo.tree(Path(f"m{index}.py")))
            self.assertLessEqual(sum(size for _tree, size in repo._trees.values()), 700)
            self.assertIn(Path("m5.py"), repo._trees)

    def test_warnings_about_the_audited_code_are_not_printed(self):
        self.put("a.py", 'pattern = "\\d"\n')
        with self.assertNoLogs(), mock.patch("warnings.showwarning") as shown:
            load_repo(self.root).tree(Path("a.py"))
        shown.assert_not_called()

    def verdicts(self):
        """All but the activity hint, which reads when the files were written."""
        return [check for check in run_audit(self.root).checks if check.id != "activity_hint"]

    def test_line_endings_of_windows_change_nothing(self):
        for name, body in {
            "README.md": "# Demo\n\nA subnet that ranks answers of miners.\n\n```bash\nuv sync\n```\n",
            "neurons/miner.py": "import bittensor as bt\n\nif __name__ == '__main__':\n    bt.wallet()\n",
            ".env.example": "WALLET=demo\nNETUID=\n",
            ".gitignore": "coldkey*\nhotkeys/\n",
        }.items():
            self.put(name, "")
            (self.root / name).write_bytes(body.encode())
        before = self.verdicts()
        for path in self.root.rglob("*"):
            if path.is_file():
                path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.verdicts(), before)

    def test_an_audit_leaves_the_garbage_collector_as_it_was(self):
        self.put("README.md", "# A\n")
        self.addCleanup(gc.enable)
        for running in (True, False):
            (gc.enable if running else gc.disable)()
            run_audit(self.root)
            self.assertEqual(gc.isenabled(), running)

    def test_imports_are_found_from_the_folder_a_program_is_started_in(self):
        """Two programs with modules of the same name, each beside its own code."""
        main = "from core.chain import connect\ndef main():\n    connect()\nif __name__ == '__main__':\n    main()\n"
        chain = "def connect():\n    wallet = open('w')\n    return wallet\n"
        for role, folder in (("miner", "neurons/alpha/src"), ("validator", "neurons/beta/src")):
            self.put(f"{folder}/{role}.py", main)
            self.put(f"{folder}/core/chain.py", chain)
        report = run_audit(self.root)
        for role, folder in (("miner", "neurons/alpha/src"), ("validator", "neurons/beta/src")):
            check = report.check(f"{role}_entrypoint")
            self.assertEqual(check.status, "pass", check.summary)
            self.assertIn(f"{folder}/core/chain.py", [item.path for item in check.evidence])


if __name__ == "__main__":
    unittest.main()
