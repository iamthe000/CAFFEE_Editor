"""Tests for the pure text helpers extracted into caffee_text.py.

Run with: python -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_text import (
    format_csv_to_table,
    get_char_width,
    get_string_display_width,
    human_readable_size,
    strip_ansi,
    truncate_to_width,
)


class TestStripAnsi(unittest.TestCase):
    def test_removes_color_codes(self):
        self.assertEqual(strip_ansi("\x1b[31mred\x1b[0m"), "red")

    def test_plain_text_unchanged(self):
        self.assertEqual(strip_ansi("plain"), "plain")


class TestCharWidth(unittest.TestCase):
    def test_halfwidth(self):
        self.assertEqual(get_char_width("a"), 1)

    def test_fullwidth(self):
        self.assertEqual(get_char_width("あ"), 2)

    def test_string_width_mixed(self):
        self.assertEqual(get_string_display_width("aあb"), 4)

    def test_string_width_empty(self):
        self.assertEqual(get_string_display_width(""), 0)


class TestTruncateToWidth(unittest.TestCase):
    def test_short_enough_unchanged(self):
        self.assertEqual(truncate_to_width("abc", 5), "abc")

    def test_truncates_with_ellipsis(self):
        self.assertEqual(truncate_to_width("abcdef", 4), "abc…")

    def test_fullwidth_counts_double(self):
        # あいう = width 6; budget 5 -> 2 chars (4) + ellipsis (1)
        self.assertEqual(truncate_to_width("あいう", 5), "あい…")


class TestHumanReadableSize(unittest.TestCase):
    def test_bytes(self):
        self.assertEqual(human_readable_size(512), "512.0B")

    def test_kilobytes(self):
        self.assertEqual(human_readable_size(2048), "2.0KB")

    def test_megabytes(self):
        self.assertEqual(human_readable_size(5 * 1024 * 1024), "5.0MB")


class TestFormatCsvToTable(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(format_csv_to_table("  "), ["(Empty)"])

    def test_simple_table(self):
        lines = format_csv_to_table("name,age\nalice,30\nbob,5\n")
        self.assertEqual(len(lines), 6)  # top, header, sep, 2 rows, bottom
        self.assertTrue(lines[0].startswith("┌"))
        self.assertTrue(lines[-1].startswith("└"))
        self.assertIn("alice", lines[3])

    def test_numeric_column_right_aligned(self):
        lines = format_csv_to_table("name,age\nalice,30\nbob,5\n")
        # "5" is right-aligned under "30"
        self.assertIn(" 5 │", lines[4])


if __name__ == "__main__":
    unittest.main()
