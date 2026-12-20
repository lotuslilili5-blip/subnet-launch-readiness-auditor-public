"""Exact text edits for migration rewrites: offsets, line endings, conflicts, diffs. Offline."""

import ast
import unittest

from auditor.migrate.edits import Edit, EditConflict, Source, apply_edits, unified_diff


class EditTests(unittest.TestCase):
    def test_offset_counts_utf8_bytes(self):
        text = 'x = "é"; bt.logging.info("ü")\n'
        source = Source.from_bytes(text.encode("utf-8"))
        call = ast.parse(text).body[1].value
        self.assertEqual(source.offset(call.lineno, call.col_offset), text.index("bt.logging"))
        self.assertEqual(source.offset(call.end_lineno, call.end_col_offset), len(text) - 1)

    def test_crlf_and_bom_round_trip(self):
        source = Source.from_bytes(b"\xef\xbb\xbfa = 1\r\nb = 2\r\n")
        self.assertEqual(source.text, "a = 1\r\nb = 2\r\n")
        self.assertTrue(source.bom)
        self.assertEqual(source.newline, "\r\n")
        self.assertEqual(source.line_start(2), 7)
        self.assertEqual(source.line_end(1), 7)
        self.assertEqual(source.line_end(2), len(source.text))
        two = source.text.index("2")
        updated = apply_edits(source.text, [Edit(two, two + 1, "3")])
        self.assertEqual(source.to_bytes(updated), b"\xef\xbb\xbfa = 1\r\nb = 3\r\n")

    def test_a_plain_file_has_no_bom_and_lf(self):
        source = Source.from_bytes(b"a = 1")
        self.assertFalse(source.bom)
        self.assertEqual(source.newline, "\n")
        self.assertEqual(source.line_end(1), 5)
        self.assertEqual(source.to_bytes("a = 2"), b"a = 2")

    def test_lone_carriage_returns_break_lines(self):
        source = Source.from_bytes(b"a = 1\rb = 2\r")
        self.assertEqual(source.newline, "\r")
        self.assertEqual(source.line_start(2), 6)

    def test_edits_apply_in_any_order(self):
        text = "print(a, b)\n"
        first, second = Edit(6, 7, "x"), Edit(9, 10, "y")
        self.assertEqual(apply_edits(text, [first, second]), "print(x, y)\n")
        self.assertEqual(apply_edits(text, [second, first]), "print(x, y)\n")

    def test_overlaps_raise(self):
        with self.assertRaises(EditConflict):
            apply_edits("0123456789", [Edit(0, 5, ""), Edit(3, 8, "")])
        with self.assertRaises(EditConflict):
            apply_edits("0123456789", [Edit(4, 4, "a"), Edit(4, 4, "b")])
        with self.assertRaises(EditConflict):
            apply_edits("0123456789", [Edit(2, 6, ""), Edit(4, 4, "x")])
        self.assertEqual(apply_edits("0123456789", [Edit(2, 4, ""), Edit(4, 4, "x")]), "01x456789")
        self.assertEqual(apply_edits("0123456789", [Edit(2, 4, ""), Edit(2, 2, "x")]), "01x456789")

    def test_non_utf8_raises(self):
        with self.assertRaises(UnicodeDecodeError):
            Source.from_bytes(b"a = '\xff'\n")

    def test_diff(self):
        diff = unified_diff("pkg/m.py", "a\n", "b\n")
        self.assertTrue(diff.startswith("--- a/pkg/m.py\n+++ b/pkg/m.py\n"))
        self.assertIn("\n-a\n", diff)
        self.assertIn("\n+b\n", diff)
        self.assertEqual(unified_diff("pkg/m.py", "a\n", "a\n"), "")

    def test_diff_splits_only_on_newlines(self):
        diff = unified_diff("m.py", "x = '\x0c'\nend", "x = '\x0c'\nfin")
        self.assertIn("\n-end\n\\ No newline at end of file\n", diff)
        self.assertIn("\n+fin\n\\ No newline at end of file\n", diff)
        self.assertIn("@@ -1,2 +1,2 @@", diff)  # a form feed does not end a line


if __name__ == "__main__":
    unittest.main()
