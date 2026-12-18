"""単語単位検索・grep経路一致・履歴・blame の回帰テスト。"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_search import (
    add_search_history_entry,
    compile_search_pattern,
    grep_search,
    parse_git_blame_porcelain,
)


def make_editor(lines):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), None,
                                None, None)]
    ed.active_tab_idx = 0
    ed.height, ed.width = 24, 80
    ed.menu_height = ed.status_height = 1
    ed.header_height = ed.tab_bar_height = 1
    ed.show_explorer = ed.show_terminal = False
    ed.explorer_width, ed.terminal_height = 25, 7
    ed.active_pane = "editor"
    ed.status_message = ""
    ed.status_expire_time = None
    ed.clipboard = []
    ed.vim_mode = False
    ed.vim_state = "insert"
    ed.vim_last_key = None
    ed.stdscr = None
    ed.should_exit = False
    ed.terminal = None
    ed.plugin_key_bindings = {}
    ed.explorer = None
    tmp = tempfile.mkdtemp()
    ed._recent_path = os.path.join(tmp, "recent.json")
    ed._session_path = os.path.join(tmp, "session.json")
    ed._search_history_path = os.path.join(tmp, "search_history.json")
    ed._search_history = []
    ed._search_history_meta = []
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._last_session_save = 0.0
    ed._update_tab_git_status = lambda tab: None
    ed._live_research = lambda: None
    return ed


class TestWholeWordEdgeGroups(unittest.TestCase):
    def matches(self, query, text):
        pattern, error = compile_search_pattern(
            query, True, whole_word=True)
        self.assertIsNone(error, query)
        return [(m.start(), m.group()) for m in pattern.finditer(text)]

    def test_group_at_end(self):
        self.assertEqual(
            self.matches(r"baz(foo|bar!)",
                         "bazfoo! bazbar! bazbar!x bazfoo"),
            [(0, "bazfoo"), (8, "bazbar!"), (25, "bazfoo")])

    def test_group_at_start(self):
        self.assertEqual(
            self.matches(r"(foo!|bar)baz",
                         "foo!baz xfoo!baz !barbaz barbaz"),
            [(0, "foo!baz"), (18, "barbaz"), (25, "barbaz")])

    def test_class_at_end(self):
        self.assertEqual(
            self.matches(r"baz[ab!]", "baza! baz! bazax baz!x baza"),
            [(0, "baza"), (6, "baz!"), (23, "baza")])

    def test_quantified_group_at_end(self):
        self.assertEqual(
            self.matches(r"baz(foo|bar!)+",
                         "bazfoo! bazbar!x bazfoobar!"),
            [(0, "bazfoo"), (17, "bazfoobar!")])


class TestGrepConsistency(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, content):
        path = os.path.join(self.root, name)
        if isinstance(content, bytes):
            with open(path, "wb") as f:
                f.write(content)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
        return path

    def assert_both_paths(self, query, **kwargs):
        rg = grep_search(self.root, query, use_rg=True, **kwargs)
        py = grep_search(self.root, query, use_rg=False, **kwargs)
        self.assertEqual(rg[0], py[0], (query, kwargs, rg, py))
        return rg

    def test_regex_dialect_differences(self):
        self.write("w.txt", "²\n")
        self.write("s.txt", "a\x1cb\n")
        self.assert_both_paths(r"\w", regex=True, case_sensitive=True)
        self.assert_both_paths(r"a\sb", regex=True, case_sensitive=True)
        self.assertTrue(
            self.assert_both_paths(
                r"\w", regex=True, case_sensitive=True)[0])

    def test_case_folding_dotless_i(self):
        self.write("i.txt", "I ı İ i\n")
        results = self.assert_both_paths("I")[0]
        self.assertEqual([r[2] for r in results], [0, 2, 4, 6])

    @unittest.skipUnless(shutil.which("rg"), "ripgrep not available")
    def test_newline_and_non_utf8_filenames(self):
        self.write("a\nb.txt", "foo\n")
        path = os.path.join(os.fsencode(self.root), b"bad\xff.txt")
        with open(path, "wb") as f:
            f.write(b"foo\n")
        results = self.assert_both_paths("foo")[0]
        self.assertEqual(
            sorted(r[0] for r in results),
            sorted(["a\nb.txt", "bad\udcff.txt"]))

    def test_long_line_skipped_is_reported(self):
        self.write("long.txt", "x" * 200001 + " foo\n")
        for use_rg in (True, False):
            results, truncated, error = grep_search(
                self.root, "foo", use_rg=use_rg)
            self.assertEqual(results, [])
            self.assertTrue(truncated)
            self.assertIn("long line", error)


class TestLongLineSearchStatus(unittest.TestCase):
    def test_no_match_message_mentions_skipped(self):
        ed = make_editor(["x" * 200001 + " foo"])
        ed.search_query = "foo"
        ed.search_regex = False
        ed.search_case_sensitive = False
        ed.search_whole_word = False
        ed._find_all_matches()
        self.assertIn("long line", ed.status_message)
        self.assertNotIn("No matches for", ed.status_message)


class TestSearchHistoryMerge(unittest.TestCase):
    def test_merge_with_legacy_entry_does_not_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "h.json")
            with open(path, "w") as f:
                json.dump([
                    {"query": "foo", "regex": None,
                     "case_sensitive": None, "whole_word": None},
                    {"query": "foo", "regex": True,
                     "case_sensitive": True, "whole_word": True},
                ], f)
            entries = add_search_history_entry(
                path, "foo", regex=True, case_sensitive=True,
                whole_word=True)
            self.assertEqual(len(entries), 1)


class TestBlame(unittest.TestCase):
    def test_invalid_author_tz_does_not_raise(self):
        for tz in ("+9900", "+2400", "-9900", "+0060"):
            output = (
                "abcdef1234567890 author A\n"
                "author-time 0\n"
                f"author-tz {tz}\n"
                "\tfoo\n")
            lines = parse_git_blame_porcelain(output)
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].endswith("| foo"))

    @unittest.skipUnless(shutil.which("git"), "git not available")
    def test_blame_via_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.mkdir(repo)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "a@example.com"],
                           cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "A"],
                           cwd=repo, check=True)
            with open(os.path.join(repo, "f.txt"), "w") as f:
                f.write("hello\n")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "init"],
                           cwd=repo, check=True)
            link = os.path.join(tmp, "link.txt")
            try:
                os.symlink(os.path.join(repo, "f.txt"), link)
            except (OSError, NotImplementedError):
                self.skipTest("symlink not available")
            ed = make_editor(["hello"])
            ed.tabs[0].filename = link
            ed.cursor_y = 0
            ed.cursor_x = 0
            ed._command_blame()
            self.assertTrue(
                any(t.filename and t.filename.startswith("blame://")
                    for t in ed.tabs), ed.status_message)
            self.assertIn("| hello", ed.buffer.lines[0])


if __name__ == "__main__":
    unittest.main()
