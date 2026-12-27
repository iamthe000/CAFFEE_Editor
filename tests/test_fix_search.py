"""検索系バグ修正の回帰テスト。

古い検索結果での置換破壊、検索UI中のキー漏れ、ReDoS/上限、
:find/:replaceall の引数解釈、:grep の経路統一、履歴、
読み取り専用/Vim normal での検索、1件置換の前進、単語単位の
日本語・記号、置換文字列の \\n、検索UIの全角/横スクロール等。
"""
import copy
import curses
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_command import parse_command_args
from caffee_search import (
    add_search_history,
    compile_search_pattern,
    find_all_matches_limited,
    grep_search,
    load_search_history,
    parse_grep_command,
    parse_rg_output,
)
from caffee_text import get_string_display_width, visible_tail


def make_editor(lines, filename=None, config=None):
    """curses なしで Editor の検索系メソッドをテストする最小構成。"""
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    if config:
        ed.config.update(config)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), filename,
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
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._last_session_save = 0.0
    ed._update_tab_git_status = lambda tab: None
    ed.commands = {
        "find": ed._command_find,
        "replace": ed._command_replace,
        "replaceall": ed._command_replaceall,
        "grep": ed._command_grep,
    }
    ed._prompt_for_confirmation = lambda msg: True
    return ed


def add_tab(ed, lines, filename=None):
    tab = caffee.EditorTab(caffee.Buffer(list(lines)), filename, None, None)
    ed.tabs.append(tab)
    return tab


def open_search(ed, query, replace=None, regex=True):
    ed.search_regex = regex
    ed.search_query = query
    if replace is not None:
        ed.replace_query = replace
    ed._open_search(focus="replace" if replace is not None else "search")


class TestStaleResults(unittest.TestCase):
    def test_buffer_edit_invalidates_results(self):
        ed = make_editor(["foo foo", "foo"])
        open_search(ed, "foo")
        self.assertEqual(len(ed.search_results), 3)
        ed.buffer.lines[0] = "bar bar"
        # 古いスパンは無効化され、ハイライト/ジャンプに使われない
        self.assertEqual(ed.search_results, [])
        self.assertEqual(ed.active_search_idx, -1)

    def test_buffer_lines_replacement_invalidates(self):
        ed = make_editor(["foo"])
        open_search(ed, "foo")
        ed.buffer.lines = ["foo foo"]
        self.assertEqual(ed.search_results, [])

    def test_query_change_without_research_invalidates(self):
        ed = make_editor(["foo bar"])
        open_search(ed, "foo")
        ed.search_query = "bar"
        self.assertEqual(ed.search_results, [])

    def test_replace_current_aborts_when_span_moved(self):
        ed = make_editor(["foo foo"])
        open_search(ed, "foo", replace="baz")
        self.assertEqual(ed.active_search_idx, 0)
        # 検索後にバッファが変わってスパンがずれた
        ed.buffer.lines[0] = "x foo foo"
        ed._replace_current()
        # 置換されず、更新後のマッチが提示されるだけ
        self.assertEqual(ed.buffer.lines, ["x foo foo"])
        self.assertFalse(ed.modified)
        self.assertIn("Buffer changed", ed.status_message)
        self.assertEqual(ed.search_results[ed.active_search_idx], (0, 2, 5))
        # もう一度押せば正しい位置が置換される
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["x baz foo"])

    def test_replace_all_uses_fresh_results(self):
        ed = make_editor(["foo foo"])
        open_search(ed, "foo", replace="baz")
        ed.buffer.lines[0] = "foo"  # 1件に減った
        ed._replace_all()
        self.assertEqual(ed.buffer.lines, ["baz"])
        self.assertIn("Replaced 1", ed.status_message)

    def test_backreference_uses_exact_match(self):
        # 交替でマッチ長が変わる場合でも後方参照を取り違えない
        ed = make_editor(["ab12 cd34"])
        open_search(ed, r"([a-z]+)(\d+)", replace=r"\2\1")
        ed._replace_all()
        self.assertEqual(ed.buffer.lines, ["12ab 34cd"])

    def test_invalid_backreference_changes_nothing(self):
        ed = make_editor(["foo foo"])
        open_search(ed, "(foo)", replace=r"\9")
        history_before = copy.deepcopy(
            ed.current_tab.history_obj.__dict__)
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["foo foo"])
        self.assertFalse(ed.modified)
        self.assertIn("Replace Error", ed.status_message)
        self.assertEqual(ed.current_tab.history_obj.__dict__,
                         history_before)

    def test_invalid_backreference_replace_all_atomic(self):
        ed = make_editor(["a1 b2"])
        open_search(ed, r"([a-z])(\d)", replace=r"\3")
        ed._replace_all()
        self.assertEqual(ed.buffer.lines, ["a1 b2"])
        self.assertFalse(ed.modified)

    def test_identical_replacement_not_modified(self):
        ed = make_editor(["foo foo"])
        open_search(ed, "foo", replace="foo")
        ed._replace_all()
        self.assertEqual(ed.buffer.lines, ["foo foo"])
        self.assertFalse(ed.modified)
        self.assertIn("No changes", ed.status_message)


class TestSearchModeGuard(unittest.TestCase):
    def test_global_shortcuts_blocked_in_search(self):
        ed = make_editor(["foo foo foo"])
        open_search(ed, "foo")
        for key in (caffee.CTRL_N, caffee.CTRL_F, caffee.CTRL_L,
                    caffee.CTRL_S, caffee.CTRL_T, caffee.CTRL_B,
                    caffee.CTRL_V):
            self.assertIsNone(ed._global_shortcut_action(key), key)
        ed._close_search()
        self.assertEqual(ed._global_shortcut_action(caffee.CTRL_N),
                         "terminal")
        self.assertEqual(ed._global_shortcut_action(caffee.CTRL_F),
                         "explorer")
        self.assertEqual(ed._global_shortcut_action(caffee.CTRL_L),
                         "next_tab")

    def test_ctrl_n_next_ctrl_p_prev(self):
        ed = make_editor(["foo foo foo"])
        open_search(ed, "foo")
        self.assertEqual(ed.active_search_idx, 0)
        ed._process_search_input(caffee.CTRL_N, None)
        self.assertEqual(ed.active_search_idx, 1)
        self.assertEqual((ed.cursor_y, ed.cursor_x), (0, 4))
        ed._process_search_input(caffee.CTRL_N, None)
        self.assertEqual(ed.active_search_idx, 2)
        ed._process_search_input(caffee.CTRL_P, None)
        self.assertEqual(ed.active_search_idx, 1)
        ed._process_search_input(caffee.CTRL_P, None)
        ed._process_search_input(caffee.CTRL_P, None)
        self.assertEqual(ed.active_search_idx, 2)  # 回り込む

    def test_ctrl_f_l_absorbed_in_search(self):
        ed = make_editor(["foo"])
        open_search(ed, "foo")
        ed._process_search_input(caffee.CTRL_F, None)
        ed._process_search_input(caffee.CTRL_L, None)
        self.assertTrue(ed.search_mode)
        self.assertEqual(ed.active_pane, "editor")
        self.assertEqual(ed.active_tab_idx, 0)

    def test_main_loop_routes_ctrl_n_to_search(self):
        # メインループ経由でも Ctrl+N がターミナル切替に漏れない
        ed = make_editor(["foo foo"])
        open_search(ed, "foo")
        keys = iter([caffee.CTRL_N, caffee.KEY_ESC])

        class FakeScr:
            def getmaxyx(self):
                return (24, 80)

            def erase(self):
                pass

            def move(self, y, x):
                pass

            def timeout(self, ms):
                pass

            def nodelay(self, flag):
                pass

            def get_wch(self):
                return next(keys, caffee.CTRL_X)

        ed.stdscr = FakeScr()
        ed.draw_ui = lambda: None
        ed.draw_content = lambda: None
        ed._draw_bracket_highlight = lambda: None
        ed._draw_minimap = lambda: None
        ed._draw_suggestions = lambda: None
        ed._maybe_show_update_notice = lambda: None
        ed._maybe_show_upgrade_result = lambda: None
        ed._maybe_autosave = lambda: None
        ed._save_session_now = lambda: None
        ed.close_current_tab = lambda: True
        orig = curses.curs_set
        curses.curs_set = lambda n: None
        try:
            ed.main_loop()
        finally:
            curses.curs_set = orig
        self.assertFalse(ed.show_terminal)
        self.assertEqual(ed.active_pane, "editor")
        self.assertFalse(ed.search_mode)  # Esc で閉じた

    def test_ctrl_s_toggles_case_not_new_tab(self):
        ed = make_editor(["Foo foo"])
        open_search(ed, "foo")
        self.assertEqual(len(ed.search_results), 2)
        ed._process_search_input(caffee.CTRL_S, None)
        self.assertTrue(ed.search_case_sensitive)
        self.assertEqual(len(ed.search_results), 1)
        self.assertEqual(len(ed.tabs), 1)


class TestLimitsAndRedos(unittest.TestCase):
    def test_match_limit_truncated(self):
        pattern, _ = compile_search_pattern("a", False)
        results, truncated, timed_out, _skipped = find_all_matches_limited(
            ["a" * 100], pattern, limit=10)
        self.assertEqual(len(results), 10)
        self.assertTrue(truncated)
        self.assertFalse(timed_out)

    def test_catastrophic_regex_times_out(self):
        pattern, _ = compile_search_pattern(r"(a+)+$", True)
        start = time.monotonic()
        results, truncated, timed_out, _skipped = find_all_matches_limited(
            ["a" * 35 + "b"], pattern, timeout=0.3)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 3.0)
        self.assertTrue(timed_out)
        self.assertTrue(truncated)
        self.assertEqual(results, [])

    def test_editor_reports_partial_results(self):
        ed = make_editor(["a" * 35 + "b"])
        ed.search_regex = True
        ed.search_query = r"(a+)+$"
        # タイムアウトを短くして直接呼ぶ
        _results, truncated, error = ed._find_all_matches(timeout=0.3)
        self.assertIsNone(error)
        self.assertTrue(truncated)
        self.assertIn("timed out", ed.status_message)

    def test_replace_all_refuses_truncated(self):
        ed = make_editor(["foo " * 5])
        open_search(ed, "foo", replace="bar")
        # 上限を下げた状態を模すため _find_all_matches を差し替える
        orig = ed._find_all_matches
        ed._find_all_matches = lambda **kw: orig(limit=2, **{
            k: v for k, v in kw.items() if k != "limit"})
        ed._replace_all()
        self.assertEqual(ed.buffer.lines, ["foo " * 5])
        self.assertFalse(ed.modified)
        self.assertIn("aborted", ed.status_message)

    def test_long_line_skipped(self):
        pattern, _ = compile_search_pattern("foo", False)
        results, _t, _to, skipped = find_all_matches_limited(
            ["x" * 100 + "foo", "foo"], pattern, max_line_length=50)
        self.assertEqual(results, [(1, 0, 3)])
        self.assertEqual(skipped, 1)


class TestCommandArgs(unittest.TestCase):
    def test_parse_preserves_backslash(self):
        args, error = parse_command_args(r"\d+ \1")
        self.assertIsNone(error)
        self.assertEqual(args, [r"\d+", r"\1"])

    def test_parse_quotes_and_empty(self):
        args, _ = parse_command_args('"foo bar" \'baz qux\' ""')
        self.assertEqual(args, ["foo bar", "baz qux", ""])
        args, _ = parse_command_args('" foo "')
        self.assertEqual(args, [" foo "])
        args, _ = parse_command_args(r'"\d+"')
        self.assertEqual(args, [r"\d+"])
        args, error = parse_command_args('"unterminated')
        self.assertTrue(error)

    def test_find_regex_backslash(self):
        ed = make_editor(["abc123 def45"])
        ed.execute_command(r"find \d+")
        self.assertEqual(ed.search_query, r"\d+")
        self.assertEqual(ed.search_results, [(0, 3, 6), (0, 10, 12)])

    def test_find_quoted_spaces(self):
        ed = make_editor(["foo bar baz"])
        ed.execute_command('find "foo bar"')
        self.assertEqual(ed.search_query, "foo bar")
        self.assertEqual(len(ed.search_results), 1)

    def test_find_extra_args_warns(self):
        ed = make_editor(["foo bar"])
        ed.execute_command("find foo bar")
        self.assertIn("Usage: find", ed.status_message)
        self.assertFalse(ed.search_mode)

    def test_replaceall_backslash_and_backref(self):
        ed = make_editor(["a1 b22"])
        ed.execute_command(r"replaceall (\d+) [\1]")
        self.assertEqual(ed.buffer.lines, ["a[1] b[22]"])

    def test_replaceall_extra_args_warns(self):
        ed = make_editor(["foo"])
        ed.execute_command("replaceall foo bar baz")
        self.assertIn("Usage: replaceall", ed.status_message)
        self.assertEqual(ed.buffer.lines, ["foo"])

    def test_replaceall_missing_new_is_safe(self):
        ed = make_editor(["foo foo"])
        ed.replace_query = "STALE"
        ed.execute_command("replaceall foo")
        self.assertIn("Usage: replaceall", ed.status_message)
        self.assertEqual(ed.buffer.lines, ["foo foo"])
        self.assertFalse(ed.modified)

    def test_replaceall_explicit_empty_deletes(self):
        ed = make_editor(["foo bar foo"])
        ed.execute_command('replaceall foo ""')
        self.assertEqual(ed.buffer.lines, [" bar "])

    def test_replace_missing_new_clears_stale(self):
        ed = make_editor(["foo"])
        ed.replace_query = "STALE"
        ed.execute_command("replace foo")
        self.assertEqual(ed.replace_query, "")
        self.assertEqual(ed.search_input_focused, "replace")


class TestWholeWord(unittest.TestCase):
    def matches(self, query, text, regex=False):
        pattern, error = compile_search_pattern(
            query, regex, whole_word=True)
        self.assertIsNone(error)
        return [(m.start(), m.end()) for m in pattern.finditer(text)]

    def test_japanese(self):
        self.assertEqual(self.matches("猫", "私は猫が好き"), [(2, 3)])
        self.assertEqual(self.matches("猫", "猫"), [(0, 1)])

    def test_symbol_suffix(self):
        self.assertEqual(self.matches("C++", "I like C++."), [(7, 10)])
        self.assertEqual(self.matches("C++", "C++17"), [])
        self.assertEqual(self.matches("C++", "C+++"), [])
        self.assertEqual(self.matches("C++", "(C++)"), [(1, 4)])

    def test_symbol_prefix(self):
        self.assertEqual(self.matches("-foo", "a -foo b"), [(2, 6)])
        self.assertEqual(self.matches("-foo", "(-foo)"), [(1, 5)])
        self.assertEqual(self.matches("-foo", "--foo"), [])
        self.assertEqual(self.matches("-foo", "x-foo"), [])

    def test_ascii_word(self):
        self.assertEqual(self.matches("cat", "cat scatter CAT"),
                         [(0, 3), (12, 15)])

    def test_regex_whole_word(self):
        self.assertEqual(self.matches(r"c.t", "cat cuts cut", regex=True),
                         [(0, 3), (9, 12)])
        self.assertEqual(self.matches(r"\d+", "a 123 b456", regex=True),
                         [(2, 5)])


class TestReplaceAdvance(unittest.TestCase):
    def test_foo_to_foofoo_advances(self):
        ed = make_editor(["foo foo"])
        open_search(ed, "foo", replace="foofoo")
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["foofoo foo"])
        # 置換結果の内側 (0, 3) ではなく次の foo を選択する
        self.assertEqual(
            ed.search_results[ed.active_search_idx], (0, 7, 10))
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["foofoo foofoo"])

    def test_zero_width_advances(self):
        ed = make_editor(["ab"])
        open_search(ed, r"(?=a)|(?=b)", replace="")
        # ゼロ幅・無変更でも同じ場所を繰り返さない
        first = ed.search_results[ed.active_search_idx]
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["ab"])
        self.assertFalse(ed.modified)
        second = ed.search_results[ed.active_search_idx]
        self.assertNotEqual(first, second)
        ed._replace_current()
        self.assertEqual(ed.active_search_idx, -1)

    def test_zero_width_insert_advances(self):
        ed = make_editor(["aa"])
        open_search(ed, r"(?=a)", replace="x")
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["xaa"])
        self.assertEqual(
            ed.search_results[ed.active_search_idx], (0, 2, 2))
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["xaxa"])

    def test_delete_advances_to_shifted_match(self):
        ed = make_editor(["foofoo"])
        open_search(ed, "foo", replace="")
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["foo"])
        self.assertEqual(
            ed.search_results[ed.active_search_idx], (0, 0, 3))

    def test_newline_replacement_splits_lines(self):
        ed = make_editor(["foo bar foo"])
        open_search(ed, "foo", replace=r"a\nb")
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["a", "b bar foo"])
        self.assertTrue(all("\n" not in line
                            for line in ed.buffer.lines))

    def test_newline_replace_all(self):
        ed = make_editor(["foo foo", "xfoo"])
        open_search(ed, "foo", replace=r"a\nb")
        ed._replace_all()
        self.assertEqual(ed.buffer.lines, ["a", "b a", "b", "xa", "b"])

    def test_literal_newline_stays_literal(self):
        ed = make_editor(["foo"])
        ed.search_regex = False
        ed.search_query = "foo"
        ed.replace_query = r"a\nb"
        ed._open_search(focus="replace")
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, [r"a\nb"])


class TestReadOnlyAndVim(unittest.TestCase):
    def test_read_only_can_search_but_not_replace(self):
        ed = make_editor(["foo foo"])
        ed.current_tab.read_only = True
        ed._open_search()
        ed.search_query = "foo"
        ed._live_research()
        self.assertEqual(len(ed.search_results), 2)
        ed.replace_query = "bar"
        ed._replace_current()
        self.assertEqual(ed.buffer.lines, ["foo foo"])
        self.assertIn("read-only", ed.status_message)
        ed._replace_all()
        self.assertEqual(ed.buffer.lines, ["foo foo"])

    def test_vim_normal_ctrl_w_opens_search(self):
        ed = make_editor(["foo"])
        ed.vim_mode = True
        ed.vim_state = "normal"
        ed._process_vim_input(caffee.CTRL_W, None)
        self.assertTrue(ed.search_mode)


class TestLiveSearchOrigin(unittest.TestCase):
    def test_live_search_anchored_at_origin(self):
        ed = make_editor(["foo", "x", "foo", "x", "foo"])
        ed.cursor_y, ed.cursor_x = 3, 0
        ed._open_search()
        for char in "foo":
            ed._process_search_input(-1, char)
        # 先頭 (0行目) ではなく起点以降の最初のマッチ (4行目)
        self.assertEqual((ed.cursor_y, ed.cursor_x), (4, 0))
        # 文字を消しても起点基準のまま
        ed._process_search_input(caffee.KEY_BACKSPACE, None)
        ed._process_search_input(-1, "o")
        self.assertEqual(ed.cursor_y, 4)

    def test_reopen_researches(self):
        ed = make_editor(["foo foo"])
        open_search(ed, "foo")
        ed._close_search()
        self.assertEqual(ed.search_results, [])
        ed.buffer.lines[0] = "foo"
        ed._open_search()
        self.assertEqual(len(ed.search_results), 1)

    def test_keep_highlight_invalidated_by_edit(self):
        ed = make_editor(["foo foo"],
                         config={"keep_search_highlight": True})
        open_search(ed, "foo")
        ed._close_search()
        self.assertEqual(len(ed.search_results), 2)
        ed.buffer.lines[0] = "bar"
        self.assertEqual(ed.search_results, [])


class TestHistory(unittest.TestCase):
    def test_spaces_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "h.json")
            add_search_history(path, " foo ")
            self.assertEqual(load_search_history(path), [" foo "])

    def test_invalid_regex_not_recorded(self):
        ed = make_editor(["foo"])
        ed.search_regex = True
        ed.search_query = "("
        self.assertFalse(ed._record_search_history())
        self.assertEqual(ed._search_history, [])
        ed.search_query = "foo"
        self.assertTrue(ed._record_search_history())
        self.assertEqual(ed._search_history, ["foo"])

    def test_history_navigation_per_tab(self):
        ed = make_editor(["alpha"])
        tab2 = add_tab(ed, ["beta"])
        ed._search_history = ["oldquery"]
        ed._open_search()
        ed.search_query = "draftA"
        ed._search_history_move(-1)
        self.assertEqual(ed.search_query, "oldquery")
        # 別タブへ切り替えても履歴状態が漏れない
        ed._activate_tab(1)
        self.assertIsNone(ed._search_history_idx)
        ed._open_search()
        ed.search_query = "draftB"
        ed._search_history_move(-1)
        self.assertEqual(ed.search_query, "oldquery")
        ed._search_history_move(1)
        self.assertEqual(ed.search_query, "draftB")
        # 元タブのドラフトは保持されている
        ed._activate_tab(0)
        self.assertEqual(ed._search_history_draft, "draftA")


class TestGrep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        os.makedirs(os.path.join(root, "sub"))
        os.makedirs(os.path.join(root, ".hidden"))
        os.makedirs(os.path.join(root, "node_modules"))
        files = {
            "a.txt": "hello hello\n日本語hello\n",
            os.path.join("sub", "b.py"): "x = 'hello'\n",
            ".env": "hello\n",
            ".hiddenfile": "hello\n",
            os.path.join(".hidden", "c.txt"): "hello\n",
            os.path.join("node_modules", "d.txt"): "hello\n",
            ".gitignore": "ignored.txt\n",
            "ignored.txt": "hello\n",
        }
        for name, content in files.items():
            with open(os.path.join(root, name), "w") as f:
                f.write(content)
        with open(os.path.join(root, "bin.dat"), "wb") as f:
            f.write(b"hello\x00hello")
        try:
            os.symlink(os.path.join(root, "a.txt"),
                       os.path.join(root, "link.txt"))
        except OSError:
            pass

    def tearDown(self):
        self.tmp.cleanup()

    def test_python_grep_matches_and_columns(self):
        results, truncated, error = grep_search(
            self.tmp.name, "hello", use_rg=False)
        self.assertIsNone(error)
        self.assertFalse(truncated)
        # マッチ単位: a.txt 1行目に2件、2行目は文字単位の列 3
        self.assertIn(("a.txt", 1, 0, "hello hello"), results)
        self.assertIn(("a.txt", 1, 6, "hello hello"), results)
        self.assertIn(("a.txt", 2, 3, "日本語hello"), results)
        paths = {r[0] for r in results}
        self.assertNotIn(".env", paths)
        self.assertNotIn(".hiddenfile", paths)
        self.assertNotIn(os.path.join(".hidden", "c.txt"), paths)
        self.assertNotIn(os.path.join("node_modules", "d.txt"), paths)
        self.assertNotIn("bin.dat", paths)
        self.assertNotIn("link.txt", paths)
        # .gitignore はデフォルトで尊重する
        self.assertNotIn("ignored.txt", paths)
        results2, _t, _e = grep_search(
            self.tmp.name, "hello", use_rg=False,
            respect_gitignore=False)
        self.assertIn("ignored.txt", {r[0] for r in results2})

    def test_rg_and_python_agree(self):
        import shutil
        if not shutil.which("rg"):
            self.skipTest("ripgrep not available")
        for kwargs in ({}, {"case_sensitive": True},
                       {"whole_word": True},
                       {"regex": True}):
            query = "hello" if not kwargs.get("regex") else "hel+o"
            rg_results, rg_trunc, rg_err = grep_search(
                self.tmp.name, query, use_rg=True, **kwargs)
            py_results, py_trunc, py_err = grep_search(
                self.tmp.name, query, use_rg=False, **kwargs)
            self.assertIsNone(rg_err, kwargs)
            self.assertIsNone(py_err, kwargs)
            self.assertEqual(rg_results, py_results, kwargs)
            self.assertEqual(rg_trunc, py_trunc, kwargs)

    def test_grep_whole_word_japanese(self):
        with open(os.path.join(self.tmp.name, "jp.txt"), "w") as f:
            f.write("私は猫が好き\n")
        for use_rg in (False, True):
            results, _t, error = grep_search(
                self.tmp.name, "猫", whole_word=True, use_rg=use_rg)
            self.assertIsNone(error)
            self.assertIn(("jp.txt", 1, 2, "私は猫が好き"), results)

    def test_grep_python_only_regex(self):
        # 先読みは rg で扱えないので Python 走査になり結果が出る
        results, _t, error = grep_search(
            self.tmp.name, r"hello(?= hello)", regex=True, use_rg=True)
        self.assertIsNone(error)
        self.assertIn(("a.txt", 1, 0, "hello hello"), results)

    def test_grep_limit_is_match_count(self):
        results, truncated, _e = grep_search(
            self.tmp.name, "hello", limit=2, use_rg=False)
        self.assertTrue(truncated)
        self.assertEqual(len(results), 2)

    def test_parse_grep_backslash(self):
        opts, error = parse_grep_command(r"-r \d+")
        self.assertIsNone(error)
        self.assertEqual(opts["query"], r"\d+")
        self.assertTrue(opts["regex"])

    def test_parse_rg_output_char_column(self):
        output = "a.txt\x001:10:日本語hello\n"
        self.assertEqual(parse_rg_output(output),
                         [("a.txt", 1, 3, "日本語hello")])
        self.assertEqual(
            parse_rg_output(".hiddenfile\x001:1:hello\n"), [])

    def test_grep_does_not_pollute_tab_search(self):
        ed = make_editor(["foo foo"])
        open_search(ed, "foo", replace="bar")
        before = (ed.search_query, ed.replace_query,
                  list(ed.search_results), ed.active_search_idx,
                  ed.search_regex)
        old_cwd = os.getcwd()
        os.chdir(self.tmp.name)
        try:
            ed._select_from_list = lambda title, items, return_index=False: None
            ed._command_grep("hello")
        finally:
            os.chdir(old_cwd)
        after = (ed.search_query, ed.replace_query,
                 list(ed.search_results), ed.active_search_idx,
                 ed.search_regex)
        self.assertEqual(before, after)
        self.assertIn("hello", ed._search_history)

    def test_grep_invalid_regex_not_in_history(self):
        ed = make_editor(["foo"])
        old_cwd = os.getcwd()
        os.chdir(self.tmp.name)
        try:
            ed._command_grep("-r (")
        finally:
            os.chdir(old_cwd)
        self.assertEqual(ed._search_history, [])
        self.assertIn("Regex Error", ed.status_message)


class TestSearchUiDraw(unittest.TestCase):
    def draw_ui(self, ed):
        calls = []

        class FakeScr:
            def addstr(self, y, x, text, attr=0):
                calls.append((y, x, text))

            def insstr(self, y, x, text, attr=0):
                calls.append((y, x, text))

        ed.stdscr = FakeScr()
        orig = curses.color_pair
        curses.color_pair = lambda n: 0
        try:
            ed.draw_search_ui()
        finally:
            curses.color_pair = orig
        return calls

    def test_fullwidth_cursor_position(self):
        ed = make_editor(["猫"])
        ed.width = 80
        open_search(ed, "猫猫")
        calls = self.draw_ui(ed)
        cursor_calls = [c for c in calls if c[2] == "_"]
        self.assertEqual(len(cursor_calls), 1)
        y, x, _ = cursor_calls[0]
        label = [c for c in calls if c[2].startswith("Search")][0]
        # ラベル幅 + 全角2文字分 (4セル) の位置にカーソル
        self.assertEqual(
            x, get_string_display_width(label[2]) + 4)

    def test_long_query_horizontal_scroll(self):
        ed = make_editor(["x"])
        ed.width = 40
        query = "a" * 100 + "END"
        open_search(ed, query)
        calls = self.draw_ui(ed)
        texts = [c[2] for c in calls]
        visible = [t for t in texts if "END" in t]
        self.assertTrue(visible)
        self.assertTrue(visible[0].startswith("…"))
        cursor_calls = [c for c in calls if c[2] == "_"]
        self.assertLessEqual(cursor_calls[0][1], ed.width - 1)
        for y, x, text in calls:
            self.assertLessEqual(
                x + get_string_display_width(text), ed.width,
                (y, x, text))

    def test_visible_tail(self):
        self.assertEqual(visible_tail("abcdef", 10), "abcdef")
        self.assertEqual(visible_tail("abcdef", 4), "…def")
        self.assertEqual(visible_tail("あいうえお", 5), "…えお")


if __name__ == "__main__":
    unittest.main()
