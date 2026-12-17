"""旧 caffee_features から移した各モジュールのテスト。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_draw import (
    count_characters,
    count_selection_characters,
)
from caffee_files import (
    fuzzy_filter,
    fuzzy_score,
    list_files_for_fuzzy,
)
from caffee_state import (
    add_recent_file,
    load_recent_files,
    load_session,
    save_session,
)
from caffee import (
    bracket_at_cursor,
    duplicate_line,
    find_matching_bracket,
    move_line,
)


class TestBracket(unittest.TestCase):
    def test_forward(self):
        lines = ["foo(bar(baz))"]
        self.assertEqual(find_matching_bracket(lines, 0, 3), (0, 12))
        self.assertEqual(find_matching_bracket(lines, 0, 7), (0, 11))

    def test_backward(self):
        lines = ["foo(bar(baz))"]
        self.assertEqual(find_matching_bracket(lines, 0, 12), (0, 3))

    def test_multiline(self):
        lines = ["def f():", "    return [1,", "            2]"]
        self.assertEqual(find_matching_bracket(lines, 1, 11), (2, 13))

    def test_unmatched(self):
        self.assertIsNone(find_matching_bracket(["(abc"], 0, 0))
        self.assertIsNone(find_matching_bracket(["abc"], 0, 1))

    def test_at_cursor(self):
        lines = ["a(b)c"]
        self.assertEqual(bracket_at_cursor(lines, 0, 2), ((0, 1), (0, 3)))
        self.assertEqual(bracket_at_cursor(lines, 0, 4), ((0, 3), (0, 1)))
        self.assertIsNone(bracket_at_cursor(lines, 0, 0))


class TestLineOps(unittest.TestCase):
    def test_duplicate_down(self):
        lines = ["a", "b", "c"]
        self.assertEqual(duplicate_line(lines, 1, 1), 2)
        self.assertEqual(lines, ["a", "b", "b", "c"])

    def test_duplicate_up(self):
        lines = ["a", "b", "c"]
        self.assertEqual(duplicate_line(lines, 1, -1), 1)
        self.assertEqual(lines, ["a", "b", "b", "c"])

    def test_move(self):
        lines = ["a", "b", "c"]
        self.assertEqual(move_line(lines, 0, 1), 1)
        self.assertEqual(lines, ["b", "a", "c"])
        self.assertEqual(move_line(lines, 0, -1), 0)
        self.assertEqual(lines, ["b", "a", "c"])


class TestCount(unittest.TestCase):
    def test_total(self):
        self.assertEqual(count_characters(["abc", "de", ""]), 5)

    def test_selection(self):
        lines = ["abcde", "fghij", "klmno"]
        self.assertEqual(count_selection_characters(lines, (0, 1), (0, 4)), 3)
        self.assertEqual(count_selection_characters(lines, (0, 3), (2, 2)), 2 + 5 + 2)
        self.assertEqual(count_selection_characters(lines, (2, 2), (0, 3)), 9)
        self.assertEqual(count_selection_characters(lines, None, (0, 1)), 0)


class TestFuzzy(unittest.TestCase):
    def test_score(self):
        self.assertIsNotNone(fuzzy_score("cf", "caffee.py"))
        self.assertIsNone(fuzzy_score("xyz", "caffee.py"))
        self.assertEqual(fuzzy_score("", "anything"), 0)

    def test_consecutive_bonus(self):
        self.assertGreater(
            fuzzy_score("caffee", "caffee.py"),
            fuzzy_score("caffee", "c_a_f_f_e_e.py"),
        )

    def test_filter_order(self):
        result = fuzzy_filter("draw", ["caffee_draw.py", "README.md", "draw_utils.py"])
        self.assertEqual(set(result), {"caffee_draw.py", "draw_utils.py"})

    def test_list_files(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "sub"))
            os.makedirs(os.path.join(d, ".git"))
            open(os.path.join(d, "a.py"), "w").close()
            open(os.path.join(d, "sub", "b.py"), "w").close()
            open(os.path.join(d, ".git", "config"), "w").close()
            files = list_files_for_fuzzy(d)
            self.assertIn("a.py", files)
            self.assertIn(os.path.join("sub", "b.py"), files)
            self.assertFalse(any(".git" in f for f in files))


class TestPersistence(unittest.TestCase):
    def test_session_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "a.txt")
            open(target, "w").close()
            path = os.path.join(d, "session.json")
            tabs = [
                {"filename": target, "cursor_y": 3, "cursor_x": 1, "scroll_offset": 0},
                {"filename": None, "cursor_y": 0, "cursor_x": 0, "scroll_offset": 0},
                {"filename": os.path.join(d, "gone.txt"), "cursor_y": 0,
                 "cursor_x": 0, "scroll_offset": 0},
            ]
            self.assertTrue(save_session(path, tabs, 0))
            loaded = load_session(path)
            self.assertEqual(len(loaded["tabs"]), 1)
            self.assertEqual(loaded["tabs"][0]["cursor_y"], 3)

    def test_session_missing(self):
        self.assertIsNone(load_session("/nonexistent/session.json"))

    def test_recent(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "a.txt")
            b = os.path.join(d, "b.txt")
            open(a, "w").close()
            open(b, "w").close()
            path = os.path.join(d, "recent.json")
            add_recent_file(path, a)
            add_recent_file(path, b)
            add_recent_file(path, a)
            self.assertEqual(load_recent_files(path), [a, b])


if __name__ == "__main__":
    unittest.main()
