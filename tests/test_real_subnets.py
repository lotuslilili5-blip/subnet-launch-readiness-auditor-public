"""Measuring the migration on pinned public subnet repositories (examples/real-subnets)."""

import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples" / "real-subnets" / "measure.py"


def _load():
    spec = importlib.util.spec_from_file_location("measure_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


measure = _load()


class MeasureTreeTests(unittest.TestCase):
    def test_example_subnet_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = measure.measure_tree(ROOT / "examples" / "v10-subnet", Path(tmp))
        self.assertIsNone(row["error"])
        self.assertEqual((row["findings"], row["rewritten"], row["scaffold_files"]), (40, 6, 3))
        self.assertEqual((row["introduced"], row["broken"], row["tasks"], row["task_files"]), (0, 0, 45, 5))
        self.assertEqual(row["verify_exit"], 1)
        self.assertEqual(row["rewritten_by_rule"], {"A-BLOCK": 1, "A-LOG-CALL": 3, "A-LOG-LEVEL": 2})
        self.assertEqual(set(row["seconds"]), {"scan", "apply", "verify", "tasks", "total"})
        self.assertTrue(all(value >= 0 for value in row["seconds"].values()))
        # The other route: three import lines, the pin, and four packages that bittensor 11 no longer brings.
        self.assertGreater(row["adapter"].pop("seconds"), 0)
        self.assertEqual(
            row["adapter"],
            {"findings": 0, "files": 4, "lines": 8, "copies": 2, "introduced": 0, "broken": 0,
             "verify_exit": 0, "tasks": 0},
        )

    def test_row_has_no_local_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = measure.measure_tree(ROOT / "examples" / "v10-subnet", Path(tmp))
            text = json.dumps(row)
            self.assertNotIn(tmp, text)
        self.assertNotIn("/tmp/", text)
        self.assertNotIn("/home/", text)

    def test_symlink_outside_is_copied_as_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside.txt"
            outside.write_text("not part of the subnet\n")
            src = Path(tmp) / "src"
            shutil.copytree(ROOT / "examples" / "v10-subnet", src)
            os.symlink(outside, src / "link")
            base = Path(tmp) / "base"
            row = measure.measure_tree(src, base)
            self.assertIsNone(row["error"])
            self.assertTrue((base / "work" / "link").is_symlink())
            self.assertEqual(row["findings"], 40)


class HelperTests(unittest.TestCase):
    def test_sanitize_strips_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(measure.sanitize(f"{tmp}/work/x.py: bad", [Path(tmp)]), "work/x.py: bad")
            self.assertEqual(measure.sanitize(f"cannot read {tmp}", [Path(tmp)]), "cannot read .")

    def test_rewrites_by_rule_are_totalled(self):
        rows = [
            {"findings": 9, "rewritten": 7, "scaffold_files": 0, "introduced": 0, "broken": 0, "tasks": 2,
             "rewritten_by_rule": {"A-LOG-CALL": 5, "A-BLOCK": 2}, "seconds": {"total": 1.0}, "error": None,
             "adapter": measure._empty_row()["adapter"]},
            {"findings": 4, "rewritten": 3, "scaffold_files": 0, "introduced": 0, "broken": 0, "tasks": 1,
             "rewritten_by_rule": {"A-LOG-LEVEL": 2, "A-DEP-PIN": 1}, "seconds": {"total": 1.0}, "error": None,
             "adapter": measure._empty_row()["adapter"]},
        ]
        totals = measure._totals(rows)
        self.assertEqual(totals["rewritten_by_rule"], {"A-BLOCK": 2, "A-DEP-PIN": 1, "A-LOG-CALL": 5, "A-LOG-LEVEL": 2})
        self.assertEqual(totals["logging_rewrites"], 7)
        for row in rows:
            row.update(name="r", repo="https://github.com/o/r", commit="a" * 40)
        self.assertIn("7 of the 10 automatic rewrites", measure.render_markdown(rows, {"date": "2026-12-22"}))

    def test_changed_lines_are_counted_in_files_that_were_there_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            before, after = Path(tmp) / "before", Path(tmp) / "after"
            for folder, files in (
                (before, {"same.py": "a\n", "swap.py": "a\nb\nc\n", "split.py": "a\n", "more.txt": "a", "gone.py": "a"}),
                (after, {"same.py": "a\n", "swap.py": "a\nB\nc\n", "split.py": "b\nc\n", "more.txt": "a\nb\n", "new.py": "a"}),
            ):
                folder.mkdir()
                for name, text in files.items():
                    (folder / name).write_text(text)
            self.assertEqual(measure.changed(before, after, sorted(p.name for p in after.iterdir())), (3, 4))

    def test_the_adapter_route_has_a_table_of_its_own(self):
        def row(name, findings, after):
            return {
                **measure._empty_row(), "name": name, "repo": f"https://github.com/o/{name}", "commit": "a" * 40,
                "findings": findings,
                "adapter": {"findings": after, "files": 2, "lines": 1000, "copies": 2, "introduced": 0, "broken": 0,
                            "verify_exit": 1, "tasks": after, "seconds": 1.5},
            }

        rows = [row("one", 1500, 40), row("two", 500, 10)]
        totals = measure._totals(rows)["adapter"]
        self.assertEqual({key: totals[key] for key in ("findings", "gone", "gone_share", "files", "lines")},
                         {"findings": 50, "gone": 1950, "gone_share": 0.975, "files": 4, "lines": 2000})
        text = measure.render_markdown(rows, {"date": "2026-12-23"})
        lines = [line for line in text.splitlines() if line.startswith("| **Total** |")]
        self.assertEqual(lines[0], "| **Total** | 2,000 | 1,950 (97.5%) | 4 | 2,000 | 4 | 0 / 0 | 50 | 3.0 |")
        self.assertEqual(len(lines), 2)

    def test_total_row_and_share(self):
        def row(name, findings, rewritten):
            return {
                "name": name, "repo": f"https://github.com/o/{name}", "commit": "a" * 40,
                "findings": findings, "rewritten": rewritten, "scaffold_files": 0,
                "introduced": 0, "broken": 0, "tasks": findings - rewritten,
                "seconds": {"scan": 0.1, "apply": 0.1, "verify": 0.1, "tasks": 0.1, "total": 0.4},
                "adapter": measure._empty_row()["adapter"], "error": None,
            }

        text = measure.render_markdown([row("one", 10, 4), row("two", 30, 11)], {"date": "2026-12-21"})
        total = [line for line in text.splitlines() if line.startswith("| **Total** |")]
        self.assertEqual(len(total), 2)
        self.assertIn("| 40 |", total[1])
        self.assertIn("15 (37.5%)", total[1])

    def test_nine_pinned_repositories(self):
        entries = measure.load_subnets()
        self.assertEqual(len(entries), 9)
        self.assertEqual(len({entry["name"] for entry in entries}), 9)
        for entry in entries:
            self.assertRegex(entry["commit"], r"^[0-9a-f]{40}$")
            self.assertTrue(entry["repo"].startswith("https://github.com/"), entry)
            self.assertTrue(entry["note"], entry)

    def test_bad_entry_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "subnets.json"
            path.write_text(json.dumps([{
                "name": "x", "repo": "https://github.com/o/x", "commit": "5fd9672", "note": "short sha",
            }]))
            with self.assertRaises(ValueError):
                measure.load_subnets(path)

    @unittest.skipIf(shutil.which("git") is None, "fetch needs git")
    def test_fetch_tip_commit_from_local_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                       GIT_COMMITTER_EMAIL="t@t")
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "f.txt").write_text("hello\n")
            subprocess.run(["git", "add", "f.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "one"], cwd=repo, check=True, env=env)
            sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True,
                                 text=True).stdout.strip()
            dest = Path(tmp) / "dest"
            self.assertEqual(measure.fetch(str(repo), sha, dest), sha)
            self.assertEqual((dest / "f.txt").read_text(), "hello\n")


if __name__ == "__main__":
    unittest.main()
