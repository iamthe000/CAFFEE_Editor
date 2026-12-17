"""中規模新機能（スニペット/ミニマップ/タブ並び替え/正規表現検索/blame）のテスト。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_draw import (
    minimap_rows,
    minimap_visible_range,
)
from caffee_search import (
    compile_search_pattern,
    expand_replacement,
    parse_git_blame_porcelain,
)
from caffee_snippets import (
    expand_snippet,
    get_snippets,
)
from caffee import (
    move_item,
)


class TestSnippet(unittest.TestCase):
    def test_expand_with_defaults_and_indent(self):
        lines, stops = expand_snippet("def ${1:name}(${2:args}):\n    $0", indent="    ")
        self.assertEqual(lines, ["def name(args):", "        "])
        self.assertEqual(stops, [(0, 4, 4), (0, 9, 4), (1, 8, 0)])

    def test_expand_no_tabstop(self):
        lines, stops = expand_snippet("hello\nworld")
        self.assertEqual(lines, ["hello", "world"])
        self.assertEqual(stops, [])

    def test_get_snippets_merge(self):
        merged = get_snippets({"python": {"def": "custom"}, "common": {"x": "y"}}, "python")
        self.assertEqual(merged["def"], "custom")
        self.assertEqual(merged["x"], "y")
        self.assertIn("todo", merged)
        self.assertIn("class", merged)

    def test_get_snippets_no_config(self):
        self.assertIn("def", get_snippets(None, "python"))
        self.assertNotIn("def", get_snippets(None, None))


class TestMinimap(unittest.TestCase):
    def test_rows(self):
        lines = ["x" * 80, "", "short"]
        rows = minimap_rows(lines, height=3, width=10)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0], "▮" * 10)
        self.assertEqual(rows[1], "")
        self.assertGreaterEqual(len(rows[2]), 1)

    def test_rows_empty(self):
        self.assertEqual(minimap_rows([], 0, 10), [])
        self.assertEqual(minimap_rows(["a"], 5, 0), [])

    def test_visible_range(self):
        self.assertEqual(minimap_visible_range(100, 0, 20, 50), (0, 9))
        start, end = minimap_visible_range(100, 80, 20, 50)
        self.assertEqual((start, end), (40, 49))
        self.assertEqual(minimap_visible_range(0, 0, 20, 50), (0, 0))


class TestMoveItem(unittest.TestCase):
    def test_move(self):
        self.assertEqual(move_item(["a", "b", "c"], 0, 2), ["b", "c", "a"])
        self.assertEqual(move_item(["a", "b", "c"], 2, 0), ["c", "a", "b"])

    def test_clamp_and_no_mutation(self):
        items = ["a", "b", "c"]
        self.assertEqual(move_item(items, 0, 99), ["b", "c", "a"])
        self.assertEqual(move_item(items, 0, -5), ["a", "b", "c"])
        self.assertEqual(items, ["a", "b", "c"])
        self.assertEqual(move_item(items, 9, 0), items)


class TestRegexSearch(unittest.TestCase):
    def test_literal_mode(self):
        pattern, err = compile_search_pattern("a.c", regex_mode=False)
        self.assertIsNone(err)
        self.assertIsNotNone(pattern.search("a.c"))
        self.assertIsNone(pattern.search("abc"))

    def test_regex_mode(self):
        pattern, err = compile_search_pattern("a.c", regex_mode=True)
        self.assertIsNone(err)
        self.assertIsNotNone(pattern.search("abc"))

    def test_invalid_regex(self):
        pattern, err = compile_search_pattern("(", regex_mode=True)
        self.assertIsNone(pattern)
        self.assertIsNotNone(err)

    def test_expand_replacement(self):
        pattern, _ = compile_search_pattern(r"(\w+)@(\w+)", regex_mode=True)
        match = pattern.search("user@example")
        text, err = expand_replacement(match, r"\2/\1", regex_mode=True)
        self.assertEqual(text, "example/user")
        text, err = expand_replacement(match, r"\9", regex_mode=True)
        self.assertIsNone(text)
        self.assertIsNotNone(err)
        text, err = expand_replacement(match, r"\1", regex_mode=False)
        self.assertEqual(text, r"\1")


class TestBlame(unittest.TestCase):
    def test_parse(self):
        output = (
            "abc1234def5678abc1234def5678abc1234def5 1 1 1\n"
            "author Alice\n"
            "author-time 1700000000\n"
            "summary first commit\n"
            "\tline one\n"
            "0000000000000000000000000000000000000000 2 2 1\n"
            "author Not Committed Yet\n"
            "author-time 1700000100\n"
            "\tline two\n"
        )
        lines = parse_git_blame_porcelain(output)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("abc1234 Alice "))
        self.assertTrue(lines[0].endswith("| line one"))
        self.assertIn("Not Committed Yet", lines[1])

    def test_parse_empty(self):
        self.assertEqual(parse_git_blame_porcelain(""), [])


if __name__ == "__main__":
    unittest.main()
