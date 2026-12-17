"""2.14 領域C修正の回帰テスト。

desired_x 単位 / 空選択・クリップボード / スニペットUI /
コマンド補完 / ターミナル / 描画 / Vim normal / 分割到着 /
入力欄の死にキー。
"""
import copy
import curses
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_completion import path_completion_candidates
from caffee_draw import layout_tab_bar
from caffee_update import parse_pip_upgrade_result
from caffee_text import (
    fit_status_message,
    get_string_display_width,
    split_incomplete_ansi,
    strip_ansi,
    visible_window,
)


class FakeScr:
    def __init__(self, keys=(), height=24, width=80):
        self.keys = list(keys)
        self.height, self.width = height, width
        self.drawn = []
        self.moved = None

    def getmaxyx(self):
        return self.height, self.width

    def addstr(self, y, x, text, attr=0):
        self.drawn.append((y, x, text))

    insstr = addstr

    def erase(self):
        pass

    clear = erase

    def refresh(self):
        pass

    def timeout(self, _ms):
        pass

    def nodelay(self, _flag):
        pass

    def move(self, y, x):
        self.moved = (y, x)

    def get_wch(self):
        if not self.keys:
            raise curses.error("no input")
        return self.keys.pop(0)

    def getch(self):
        key = self.get_wch()
        return key if isinstance(key, int) else ord(key)


def make_editor(lines=("hello",), config=None, filename=None):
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
    ed.vim_clipboard_type = "char"
    ed.stdscr = FakeScr()
    ed.should_exit = False
    ed.terminal = None
    ed.explorer = None
    ed.plugin_key_bindings = {}
    ed.git_branch = None
    ed._git_branch_cache = {}
    tmp = tempfile.mkdtemp()
    ed._recent_path = os.path.join(tmp, "recent.json")
    ed._session_path = os.path.join(tmp, "session.json")
    ed._search_history_path = os.path.join(tmp, "search.json")
    ed._search_history = []
    ed._search_history_meta = []
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._pending_notices = []
    ed._pending_update_version = None
    ed._pending_upgrade_result = None
    ed._upgrade_running = False
    ed._last_session_save = time.time()
    ed._last_autosave = time.time()
    ed._sys_clip = None
    ed._set_system_clipboard = lambda text: setattr(ed, "_sys_clip", text)
    ed._get_system_clipboard = lambda: ed._sys_clip
    return ed


class ColorPatch(unittest.TestCase):
    def setUp(self):
        orig = curses.color_pair
        curses.color_pair = lambda n: 0
        self.addCleanup(setattr, curses, "color_pair", orig)


class TestDesiredX(unittest.TestCase):
    LINES = ["abcdef", "あいう", "abcdef"] * 10

    def test_shift_and_csi_arrows_use_display_column(self):
        for action in ("shift_down", "down"):
            ed = make_editor(self.LINES)
            ed.move_cursor(0, 4, update_desired_x=True)  # 表示列4
            ed._handle_editor_key_action(action)
            self.assertEqual((ed.cursor_y, ed.cursor_x), (1, 2), action)
            self.assertEqual(ed.desired_x, 4, action)

    def test_page_down_preserves_desired_column(self):
        ed = make_editor(self.LINES)
        ed.move_cursor(0, 4, update_desired_x=True)
        ed._handle_editor_key_action("page_down")
        self.assertEqual(ed.desired_x, 4)
        line = ed.buffer.lines[ed.cursor_y]
        self.assertEqual(ed.cursor_x, 4 if line == "abcdef" else 2)

    def test_vim_normal_arrow_and_page(self):
        ed = make_editor(self.LINES)
        ed.vim_mode = True
        ed.vim_state = "normal"
        ed.move_cursor(0, 4, update_desired_x=True)
        ed._process_vim_input(curses.KEY_DOWN, None)
        self.assertEqual((ed.cursor_y, ed.cursor_x), (1, 2))
        ed._process_vim_input(curses.KEY_NPAGE, None)
        self.assertEqual(ed.desired_x, 4)


class TestSelectionDelete(unittest.TestCase):
    def test_empty_selection_falls_through_to_normal_delete(self):
        ed = make_editor(["abc def"])
        ed.cursor_x = 4
        ed.mark_pos = (0, 4)
        ed._delete_char_forward()
        self.assertEqual(ed.buffer.lines, ["abc ef"])

        ed = make_editor(["abc def"])
        ed.cursor_x = 4
        ed.mark_pos = (0, 4)
        ed._delete_word(-1)
        self.assertEqual(ed.buffer.lines, ["def"])

        ed = make_editor(["abc def"])
        ed.cursor_x = 4
        ed.mark_pos = (0, 4)
        ed._delete_word(1)
        self.assertEqual(ed.buffer.lines, ["abc "])

    def test_selection_delete_does_not_overwrite_clipboard(self):
        for delete in (lambda e: e._delete_char_forward(),
                       lambda e: e._delete_word(1),
                       lambda e: e._delete_selection_plain()):
            ed = make_editor(["abc"])
            ed.mark_pos = (0, 0)
            ed.cursor_x = 2
            ed.clipboard = ["keep"]
            ed._sys_clip = "keep"
            delete(ed)
            self.assertEqual(ed.buffer.lines, ["c"])
            self.assertEqual(ed.clipboard, ["keep"])
            self.assertEqual(ed._sys_clip, "keep")


class TestSnippetUI(unittest.TestCase):
    def expand(self, body="${1:foo} $1 ${2:bar} $0"):
        ed = make_editor([""], filename="x.py")
        ed.config["snippets"] = {"python": {"mir": body}}
        self.assertTrue(ed._expand_snippet_at_cursor("mir"))
        return ed

    def test_tabstop_jump_clears_suggestions(self):
        ed = self.expand()
        ed.suggestions = ["zzz"]
        ed.suggestion_active = True
        self.assertTrue(ed._jump_next_tabstop())
        self.assertFalse(ed.suggestion_active)
        self.assertEqual(ed.suggestions, [])

    def test_selection_delete_mirrors_and_keeps_session(self):
        ed = self.expand()
        ed._delete_char_forward()
        self.assertEqual(ed.buffer.lines, ["  bar "])
        self.assertIsNotNone(ed._snippet_current)
        self.assertTrue(ed._jump_next_tabstop())
        self.assertEqual(ed.get_selection_text(), ["bar"])

    def test_selection_paste_mirrors(self):
        ed = self.expand()
        ed.clipboard = ["XY"]
        ed._sys_clip = "XY"
        ed.perform_paste()
        self.assertEqual(ed.buffer.lines, ["XY XY bar "])
        self.assertIsNotNone(ed._snippet_current)

    def test_selection_multiline_paste_mirrors(self):
        ed = self.expand()
        ed.clipboard = ["a", "b"]
        ed._sys_clip = "a\nb"
        ed.perform_paste()
        self.assertEqual(ed.buffer.lines, ["a", "b a", "b bar "])
        self.assertTrue(ed._jump_next_tabstop())
        self.assertEqual(ed.get_selection_text(), ["bar"])

    def test_selection_enter_mirrors_and_keeps_session(self):
        ed = self.expand()
        ed.handle_enter_input()
        self.assertEqual(ed.buffer.lines, ["", " ", " bar "])
        self.assertIsNotNone(ed._snippet_current)
        self.assertTrue(ed._jump_next_tabstop())
        self.assertEqual(ed.get_selection_text(), ["bar"])


class TestCompletion(unittest.TestCase):
    def test_merge_completion_mid_word(self):
        merge = caffee.Editor._merge_completion
        self.assertEqual(
            merge("open /tm", "open /tmp/", "p/foo"), "open /tmp/foo")
        self.assertEqual(
            merge("open tm", "open tmp/", "/foo"), "open tmp/foo")
        self.assertEqual(merge("open fo", "open foo ", "o"), "open foo ")

    def test_prompt_completion_mid_cursor(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "tmp"))
            open(os.path.join(d, "tmp", "foo"), "w").close()
            ed = make_editor([""])
            keys = (list("open tm/foo") + [curses.KEY_LEFT] * 4
                    + [9, "\n"])
            ed.stdscr = FakeScr(keys)
            with mock.patch("os.getcwd", return_value=d):
                with mock.patch.object(curses, "color_pair", lambda n: 0):
                    result = ed._prompt_for_input(
                        ":", completer=ed._complete_command)
            self.assertEqual(result, "open tmp/foo")

    def test_dot_is_not_hidden_cycle(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, ".hidden"), "w").close()
            open(os.path.join(d, "visible"), "w").close()
            self.assertEqual(path_completion_candidates(".", d), ["./"])
            self.assertEqual(path_completion_candidates("..", d), ["../"])
            self.assertEqual(
                path_completion_candidates(".h", d), [".hidden"])


class BareTerminal:
    pass


def bare_terminal():
    term = caffee.Terminal.__new__(caffee.Terminal)
    term.lines = []
    term.buffer_limit = 1000
    term._cursor_col = 0
    term.master_fd = None
    term.pid = None
    term.exited = False
    term.scroll_offset = 0
    term.height = 7
    term._rows, term._cols = 6, 80
    term.sent = []
    term.is_alive = lambda: True
    term.write_input = lambda data: term.sent.append(data) or True
    return term


class TestTerminal(unittest.TestCase):
    def test_fkey_sequences(self):
        self.assertEqual(caffee.terminal_fkey_sequence(1), "\x1b[11~")
        self.assertEqual(caffee.terminal_fkey_sequence(5), "\x1b[15~")
        self.assertEqual(caffee.terminal_fkey_sequence(6), "\x1b[17~")
        self.assertEqual(caffee.terminal_fkey_sequence(12), "\x1b[24~")

    def test_cr_overwrite_wide_chars(self):
        term = bare_terminal()
        term._feed_text("あいう\rX")
        self.assertEqual(term.lines, ["X いう"])
        self.assertEqual(get_string_display_width(term.lines[0]), 6)
        term.lines, term._cursor_col = [], 0
        term._feed_text("あいう\rXY")
        self.assertEqual(term.lines, ["XYいう"])

    def test_osc_and_string_sequences_stripped(self):
        self.assertEqual(strip_ansi("\x1b]0;title\x07hello"), "hello")
        self.assertEqual(strip_ansi("\x1b]8;;http://x\x1b\\link"), "link")
        self.assertEqual(strip_ansi("\x1bPz$rg\x1b\\hello"), "hello")
        self.assertEqual(strip_ansi("\x1b(Bhello"), "hello")
        complete, pending = split_incomplete_ansi("ab\x1b]0;tit")
        self.assertEqual((complete, pending), ("ab", "\x1b]0;tit"))
        self.assertEqual(
            strip_ansi(pending + "le\x07cd"), "cd")

    def test_scrollback_and_typing_returns_to_bottom(self):
        ed = make_editor(["x"])
        ed.active_pane = "terminal"
        term = bare_terminal()
        term.lines = [f"line{i}" for i in range(100)]
        ed.terminal = term
        ed._process_terminal_input(curses.KEY_PPAGE, None)
        self.assertGreater(term.scroll_offset, 0)
        self.assertEqual(term.sent, [])
        ed._process_terminal_input(curses.KEY_NPAGE, None)
        ed._process_terminal_input(None, "a")
        self.assertEqual(term.scroll_offset, 0)
        self.assertEqual(term.sent, ["a"])

    def test_ctrl_and_modified_keys_forwarded(self):
        ed = make_editor(["x"])
        ed.active_pane = "terminal"
        term = bare_terminal()
        ed.terminal = term
        ed._process_terminal_input(28, None)   # Ctrl+\
        ed._process_terminal_input(29, None)   # Ctrl+]
        ed._dispatch_csi_sequence("[1;5D")     # Ctrl+Left
        ed._dispatch_csi_sequence("[1;5C")     # Ctrl+Right
        ed._process_terminal_input(curses.KEY_F6, None)
        self.assertEqual(term.sent, ["\x1c", "\x1d", "\x1b[1;5D",
                                     "\x1b[1;5C", "\x1b[17~"])

    def test_bracketed_paste_to_terminal_has_markers(self):
        ed = make_editor(["x"])
        ed.active_pane = "terminal"
        term = bare_terminal()
        ed.terminal = term
        ed._handle_bracketed_paste("echo a\necho b")
        self.assertEqual(
            term.sent, ["\x1b[200~echo a\necho b\x1b[201~"])

    @unittest.skipUnless(caffee.HAS_PTY, "pty required")
    def test_lazy_shell_start(self):
        term = caffee.Terminal(7, autostart=False)
        self.assertIsNone(term.pid)
        self.assertFalse(term.is_alive())
        try:
            self.assertTrue(term.restart())
            self.assertTrue(term.is_alive())
        finally:
            if term.master_fd is not None:
                os.close(term.master_fd)

    def test_hidden_terminal_output_is_drained(self):
        ed = make_editor(["x"])
        drained = []

        class FakeTerm:
            master_fd = 999

            def read_output(self):
                drained.append(True)
                ed.should_exit = True
                return True

            def is_alive(self):
                return True

        ed.terminal = FakeTerm()
        ed.show_terminal = False
        ed.stdscr = FakeScr([curses.KEY_DOWN])
        with mock.patch.object(curses, "color_pair", lambda n: 0), \
                mock.patch.object(curses, "curs_set", lambda n: 0):
            ed.main_loop()
        self.assertTrue(drained)


class TestDraw(ColorPatch):
    def test_long_status_keeps_tail(self):
        msg = "Overwrite /very/long/path/to/some/file.txt? (y/n)"
        fitted = fit_status_message(msg, 40)
        self.assertLessEqual(get_string_display_width(fitted), 40)
        self.assertIn("(y/n)", fitted)
        ed = make_editor(["x"])
        ed.width = 40
        ed.set_status(msg, timeout=None)
        ed.draw_ui()
        texts = [t for _y, _x, t in ed.stdscr.drawn]
        self.assertTrue(any("(y/n)" in t for t in texts), texts)

    def test_pep668_guidance_fits_status(self):
        ok, msg = parse_pip_upgrade_result(
            1, "", "externally-managed-environment")
        self.assertFalse(ok)
        self.assertIn("pipx upgrade caffee", msg)
        self.assertIn("venv", msg)
        self.assertLessEqual(get_string_display_width(msg), 60)

    def test_small_heights_do_not_overlap(self):
        for height in (4, 5, 6):
            for search in (False, True):
                ed = make_editor(["a", "b", "c"])
                ed.height, ed.width = height, 40
                ed.search_mode = search
                y, _x, h, _w = ed.get_edit_rect()
                bottom_top = height - 2 if search else height - 1
                self.assertLessEqual(y + h, bottom_top,
                                     (height, search, y, h))
                ed.draw_ui()
                ed.draw_content()
                for draw_y, _x, _t in ed.stdscr.drawn:
                    self.assertLess(draw_y, height)

    def test_long_active_tab_keeps_modified_mark(self):
        items, _offset = layout_tab_bar(
            [" 1:" + "a" * 50 + "* "], 20, 0)
        self.assertIn("*", items[0][2])
        self.assertLessEqual(
            get_string_display_width(items[0][2]), 20)

    def test_zwj_and_flag_width(self):
        family = "👨‍👩‍👧‍👦"
        flag = "🇯🇵"
        self.assertEqual(get_string_display_width(family), 2)
        self.assertEqual(get_string_display_width(flag), 2)
        visible, offset = visible_window(family * 6, len(family) * 3, 6)
        self.assertLessEqual(get_string_display_width(visible), 6)
        ed = make_editor([family + flag + "x"])
        ed.draw_content()
        texts = [t for _y, _x, t in ed.stdscr.drawn]
        self.assertTrue(any(family in t and "x" in t for t in texts),
                        texts)

    def test_minimap_cache_not_stale_after_buffer_swap(self):
        ed = make_editor(["x" * 80],
                         config={"show_minimap": True,
                                 "minimap_width": 12})
        drawn = []
        ed.safe_addstr = lambda y, x, s, attr=0: drawn.append(s)
        ed._draw_minimap()
        first = list(drawn)
        drawn.clear()
        ed.buffer = caffee.Buffer(["x"])
        ed._draw_minimap()
        self.assertNotEqual(first, drawn)

    def test_minimap_toggle_keeps_cursor_in_edit_rect(self):
        ed = make_editor(["x" * 100],
                         config={"show_minimap": False,
                                 "minimap_width": 12})
        ed.width = 40
        ed.move_cursor(0, 100, update_desired_x=True)
        ed._update_and_save_user_config = lambda updates: True
        ed._command_minimap()
        _y, _x, _h, edit_w = ed.get_edit_rect()
        linenum = 5
        cursor_col = ed.cursor_x - ed.col_offset + linenum
        self.assertLess(cursor_col, edit_w)


class TestVimNormal(unittest.TestCase):
    def test_ctrl_v_and_ctrl_t_do_not_edit(self):
        ed = make_editor(["abc"])
        ed.vim_mode = True
        ed.vim_state = "normal"
        self.assertIsNone(ed._global_shortcut_action(caffee.CTRL_V))
        self.assertIsNone(ed._global_shortcut_action(caffee.CTRL_T))
        ed.vim_state = "insert"
        self.assertEqual(
            ed._global_shortcut_action(caffee.CTRL_V), "paste")
        self.assertEqual(
            ed._global_shortcut_action(caffee.CTRL_T), "template")


class TestSplitArrival(unittest.TestCase):
    def test_escape_waits_for_continuation_and_long_csi(self):
        ed = make_editor(["x"])
        waits = []

        class Scr(FakeScr):
            def timeout(self, ms):
                waits.append(ms)

        # 続きを待つ timeout が設定される (分割到着で漏れない)
        ed.stdscr = Scr(list("[1;5C"))
        self.assertEqual(ed._read_escape_sequence(), ("seq", "[1;5C"))
        self.assertIn(50, waits)
        # 16文字を超える CSI でも打ち切られない
        long_seq = "[48;2;255;128;0;1m"
        self.assertGreater(len(long_seq), 16)
        ed.stdscr = FakeScr(list(long_seq))
        self.assertEqual(
            ed._read_escape_sequence(), ("seq", long_seq))

    def test_paste_timeout_discards_partial(self):
        ed = make_editor(["x"])
        ed._paste_timeout_sec = 0.05
        ed.stdscr = FakeScr(list("partial"))
        self.assertEqual(ed._read_bracketed_paste_text(), "")

    def test_paste_complete(self):
        ed = make_editor(["x"])
        ed.stdscr = FakeScr(list("hello\x1b[201~"))
        self.assertEqual(ed._read_bracketed_paste_text(), "hello")


class TestInputFields(ColorPatch):
    def test_search_ctrl_u_k_v(self):
        ed = make_editor(["foobar"])
        ed.search_query = "foobar"
        ed._open_search()
        ed._process_search_input(caffee.CTRL_U, None)
        self.assertEqual(ed.search_query, "")

        ed = make_editor(["foobar"])
        ed.search_query = "foobar"
        ed._open_search()
        ed.current_tab.search_cursor = 3
        ed._process_search_input(caffee.CTRL_K, None)
        self.assertEqual(ed.search_query, "foo")

        ed = make_editor(["x"])
        ed._open_search()
        ed._sys_clip = "pasted"
        ed._process_search_input(caffee.CTRL_V, None)
        self.assertEqual(ed.search_query, "pasted")
        ed._search_key_action("ctrl_home")
        self.assertEqual(ed.current_tab.search_cursor, 0)
        ed._search_key_action("ctrl_end")
        self.assertEqual(ed.current_tab.search_cursor, 6)

    def test_command_prompt_ctrl_v_and_ctrl_home(self):
        ed = make_editor([""])
        ed._sys_clip = "clip"
        ed.stdscr = FakeScr([caffee.CTRL_V, "\n"])
        self.assertEqual(ed._prompt_for_input(":"), "clip")

        ed = make_editor([""])
        keys = (list("abc") + [27, "[", "1", ";", "5", "H"]
                + list("X\n"))
        ed.stdscr = FakeScr(keys)
        self.assertEqual(ed._prompt_for_input(":"), "Xabc")

        ed = make_editor([""])
        keys = (list("abc") + [27, "[", "1", ";", "5", "F"]
                + list("X\n"))
        ed.stdscr = FakeScr(keys)
        # Ctrl+End は末尾へ (既に末尾なので X が付く)
        ed.stdscr.keys = (list("abc") + [curses.KEY_LEFT]
                          + [27, "[", "1", ";", "5", "F"]
                          + list("X\n"))
        self.assertEqual(ed._prompt_for_input(":"), "abcX")

    def test_settings_shift_arrows_and_ctrl_keys(self):
        ed = make_editor(["x"])
        ed.active_pane = "settings_manager"
        ed.settings_manager = caffee.SettingsManager(ed.config)
        manager = ed.settings_manager
        manager.edit_mode = True
        manager.edit_buffer = "abcd"
        manager.edit_cursor = 4
        ed._dispatch_csi_sequence("[1;2D")  # Shift+Left
        self.assertEqual(manager.edit_cursor, 3)
        ed._dispatch_csi_sequence("[1;2H")  # Shift+Home
        self.assertEqual(manager.edit_cursor, 0)
        manager.handle_edit_input(caffee.CTRL_K)
        self.assertEqual(manager.edit_buffer, "")
        manager.edit_buffer = "abcd"
        manager.edit_cursor = 2
        manager.handle_edit_input(caffee.CTRL_U)
        self.assertEqual(manager.edit_buffer, "cd")
        self.assertEqual(manager.edit_cursor, 0)

    def test_shift_home_end_selection(self):
        ed = make_editor(["abc"])
        ed.cursor_x = 1
        self.assertEqual(ed._csi_action("[1;2H"), "shift_home")
        ed._handle_editor_key_action("shift_end")
        self.assertEqual(ed.get_selection_text(), ["bc"])
        ed = make_editor(["abc"])
        ed.cursor_x = 2
        ed._handle_editor_key_action("shift_home")
        self.assertEqual(ed.get_selection_text(), ["ab"])

    def test_word_move_and_delete_line_boundaries(self):
        ed = make_editor(["foo", "  bar"])
        ed.cursor_y, ed.cursor_x = 1, 2
        ed._move_word(-1)
        self.assertEqual((ed.cursor_y, ed.cursor_x), (0, 0))
        ed._move_word(1)
        self.assertEqual((ed.cursor_y, ed.cursor_x), (1, 2))

        ed = make_editor(["foo", "bar"])
        ed.cursor_y, ed.cursor_x = 1, 0
        ed._delete_word(-1)
        self.assertEqual(ed.buffer.lines, ["foobar"])
        self.assertEqual((ed.cursor_y, ed.cursor_x), (0, 3))

        ed = make_editor(["foo", "bar"])
        ed.cursor_x = 3
        ed._delete_word(1)
        self.assertEqual(ed.buffer.lines, ["foobar"])


if __name__ == "__main__":
    unittest.main()
