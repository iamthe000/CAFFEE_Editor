"""2.13.0 領域Aバグ修正の回帰テスト。

ブラケットペーストのモーダル振り分け、全画面ペインのステータス行、
セッション消去経路、無名バッファ保存確認、パス補完、Delete/単語移動/
Shift選択/Altキー、検索・コマンド欄カーソル、余分引数など。
"""
import contextlib
import copy
import curses
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_completion import (
    format_completion_hint,
    path_completion_candidates,
)
from caffee_state import (
    load_session,
    save_session,
)
from caffee_text import (
    word_left_index,
    word_right_index,
)
from caffee_text import get_string_display_width, visible_window


class FakeScr:
    """get_wch/getch にキー列を返す最小の画面。"""

    def __init__(self, keys=(), size=(24, 80)):
        self.keys = list(keys)
        self.size = size
        self.drawn = []

    def getmaxyx(self):
        return self.size

    def erase(self):
        pass

    def clear(self):
        pass

    def refresh(self):
        pass

    def move(self, y, x):
        pass

    def timeout(self, ms):
        pass

    def nodelay(self, flag):
        pass

    def addstr(self, y, x, s, attr=0):
        self.drawn.append((y, x, s))

    def insstr(self, y, x, s, attr=0):
        self.drawn.append((y, x, s))

    def get_wch(self):
        if not self.keys:
            raise curses.error("no key")
        return self.keys.pop(0)

    def getch(self):
        if not self.keys:
            raise curses.error("no key")
        ch = self.keys.pop(0)
        return ch if isinstance(ch, int) else ord(ch)


@contextlib.contextmanager
def patch_color():
    with mock.patch.object(curses, "color_pair", lambda n: 0):
        yield


def paste_keys(text):
    return ["\x1b"] + list("[200~" + text + "\x1b[201~")


def make_editor(lines, filename=None, config=None):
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
    ed.stdscr = FakeScr()
    ed.should_exit = False
    ed.terminal = None
    ed.plugin_key_bindings = {}
    ed.explorer = None
    ed.git_branch = None
    ed._pending_keys = []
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
        "minimap": ed._command_minimap,
        "pin": ed._command_pin,
        "blame": ed._command_blame,
        "tetris": ed._command_tetris,
        "set": ed._command_set,
        "quit": ed._command_quit,
        "goto": ed._command_goto,
        "open": ed._command_open,
        "saveas": ed._command_saveas,
        "save": ed._command_save,
        "new": ed._command_new,
        "close": ed._command_close,
        "recent": ed._command_recent,
    }
    return ed


class TestBracketedPaste(unittest.TestCase):
    def test_paste_into_search_field_not_body(self):
        ed = make_editor(["foo bar"])
        ed._open_search()
        ed._handle_bracketed_paste("bar")
        self.assertEqual(ed.search_query, "bar")
        self.assertEqual(ed.buffer.lines, ["foo bar"])
        self.assertFalse(ed.modified)

    def test_paste_into_replace_field_no_empty_replace(self):
        ed = make_editor(["foo foo"])
        ed.search_query = "foo"
        ed._open_search(focus="replace")
        ed._handle_bracketed_paste("baz")
        self.assertEqual(ed.replace_query, "baz")
        self.assertEqual(ed.buffer.lines, ["foo foo"])

    def test_paste_multiline_into_search_becomes_single_line(self):
        ed = make_editor(["x"])
        ed._open_search()
        ed._handle_bracketed_paste("foo\nbar\r\n")
        self.assertEqual(ed.search_query, "foo bar")

    def test_paste_in_prompt_goes_to_prompt(self):
        ed = make_editor(["body"])
        ed.stdscr = FakeScr(paste_keys("open foo.txt") + ["\n"])
        with patch_color():
            result = ed._prompt_for_input(":")
        self.assertEqual(result, "open foo.txt")
        self.assertEqual(ed.buffer.lines, ["body"])

    def test_paste_in_confirmation_does_not_answer(self):
        ed = make_editor(["body"])
        ed.stdscr = FakeScr(paste_keys("y") + ["n"])
        with patch_color():
            self.assertFalse(ed._prompt_for_confirmation("Sure? (y/n)"))

    def test_paste_in_explorer_pane_discarded(self):
        ed = make_editor(["body"])
        ed.active_pane = "full_screen_explorer"
        ed._handle_bracketed_paste("evil")
        self.assertEqual(ed.buffer.lines, ["body"])
        self.assertIn("ignored", ed.status_message)

    def test_paste_in_settings_edit_field(self):
        ed = make_editor(["body"])
        ed.settings_manager = caffee.SettingsManager(ed.config)
        ed.settings_manager.edit_mode = True
        ed.settings_manager.edit_buffer = "ab"
        ed.settings_manager.edit_cursor = 1
        ed.active_pane = "settings_manager"
        ed._handle_bracketed_paste("XY\nZ")
        self.assertEqual(ed.settings_manager.edit_buffer, "aXY Zb")

    def test_csi_arrow_in_manager_becomes_key(self):
        ed = make_editor(["x"])
        ed.active_pane = "settings_manager"
        ed.settings_manager = caffee.SettingsManager(ed.config)
        ed._dispatch_csi_sequence("[B")
        self.assertEqual(ed._pending_keys, [curses.KEY_DOWN])
        ed.stdscr = FakeScr(list("[B"))
        self.assertTrue(ed._modal_escape_consumed(27))
        self.assertEqual(ed._pending_keys[-1], curses.KEY_DOWN)

    def test_escape_sequence_alt_and_csi(self):
        ed = make_editor(["body"])
        ed.stdscr = FakeScr(["b"])
        self.assertEqual(ed._read_escape_sequence(), ("alt", "b"))
        ed.stdscr = FakeScr(list("[1;5C"))
        self.assertEqual(ed._read_escape_sequence(), ("seq", "[1;5C"))
        ed.stdscr = FakeScr([])
        self.assertEqual(ed._read_escape_sequence(), ("esc", None))


class TestFullscreenStatus(unittest.TestCase):
    def test_status_line_drawn_in_manager_panes(self):
        for pane in ("plugin_manager", "settings_manager",
                     "keybinding_settings", "full_screen_explorer"):
            ed = make_editor(["x"])
            ed.active_pane = pane
            ed.set_status("Overwrite file? (y/n)", timeout=None)
            with patch_color():
                ed.draw_ui()
            texts = [s for _y, _x, s in ed.stdscr.drawn]
            self.assertTrue(any("Overwrite" in s for s in texts), pane)
            rows = [y for y, _x, s in ed.stdscr.drawn if "Overwrite" in s]
            self.assertEqual(rows, [ed.height - 1], pane)


class TestSessionErasure(unittest.TestCase):
    def _write_session(self, ed, directory):
        target = os.path.join(directory, "keep.txt")
        with open(target, "w") as f:
            f.write("keep\n")
        save_session(ed._session_path,
                     [{"filename": target, "cursor_y": 0, "cursor_x": 0,
                       "scroll_offset": 0}], 0)
        return target

    def test_settings_toggle_on_sets_pending(self):
        # 設定画面で session_restore を off->on にしても前回セッションを
        # 上書き消去しない (previous_session_mode を渡す経路)
        with tempfile.TemporaryDirectory() as d:
            ed = make_editor([""], config={"session_restore": False})
            target = self._write_session(ed, d)
            previous = caffee.session_restore_mode(False)
            ed.config["session_restore"] = True
            ed._apply_config_side_effects(
                "session_restore", previous_session_mode=previous)
            self.assertTrue(ed._session_restore_pending)
            ed._save_session_now()
            session = load_session(ed._session_path)
            self.assertEqual(session["tabs"][0]["filename"], target)

    def test_start_screen_resize_keeps_pending(self):
        ed = make_editor([""])
        ed._session_restore_pending = True
        ed.show_start_screen = lambda **kw: None
        ed.stdscr = FakeScr([curses.KEY_RESIZE, ord("x")])
        ed.run_interactive_start_screen()
        # リサイズでは抜けず、次の任意キーで抜ける
        self.assertFalse(ed._session_restore_pending)

    def test_start_screen_paste_keeps_pending(self):
        ed = make_editor([""])
        ed._session_restore_pending = True
        ed.show_start_screen = lambda **kw: None
        keys = [27] + [ord(c) for c in "[200~hello\x1b[201~"] + [ord("x")]
        ed.stdscr = FakeScr(keys)
        ed.run_interactive_start_screen()
        self.assertEqual(ed.buffer.lines, [""])

    def test_close_tab_keeps_pending_and_saves_after_decision(self):
        with tempfile.TemporaryDirectory() as d:
            ed = make_editor(["a"])
            target = self._write_session(ed, d)
            ed._session_restore_pending = True
            other = caffee.EditorTab(caffee.Buffer(["b"]), None, None, None)
            ed.tabs.append(other)
            self.assertFalse(ed.close_current_tab())
            self.assertTrue(ed._session_restore_pending)
            self.assertEqual(
                load_session(ed._session_path)["tabs"][0]["filename"],
                target)
            # 復元しないと決めた後は閉鎖がセッションへ反映される
            ed._session_restore_pending = False
            ed._last_session_snapshot = None
            self.assertTrue(ed.close_current_tab())
            self.assertIsNone(load_session(ed._session_path))

    def test_pin_and_move_do_not_clear_pending(self):
        ed = make_editor(["a"])
        ed.tabs.append(caffee.EditorTab(
            caffee.Buffer(["b"]), None, None, None))
        ed._session_restore_pending = True
        ed._command_pin()
        self.assertTrue(ed._session_restore_pending)
        self.assertTrue(ed.current_tab.pinned)
        ed._move_current_tab(1)
        self.assertTrue(ed._session_restore_pending)

    def test_pinned_unnamed_tab_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "session.json")
            save_session(path, [{"filename": None, "pinned": True,
                                 "lines": ["memo", "line2"],
                                 "cursor_y": 1, "cursor_x": 2,
                                 "scroll_offset": 0}], 0)
            session = load_session(path)
            self.assertIsNone(session["tabs"][0]["filename"])
            self.assertEqual(session["tabs"][0]["lines"],
                             ["memo", "line2"])
            ed = make_editor([""])
            ed._session_path = path
            self.assertTrue(ed._restore_session())
            self.assertEqual(ed.buffer.lines, ["memo", "line2"])
            self.assertTrue(ed.current_tab.pinned)
            self.assertTrue(ed.modified)

    def test_open_does_not_replace_pinned_unnamed(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "a.txt")
            with open(target, "w") as f:
                f.write("a\n")
            ed = make_editor([""])
            ed.current_tab.pinned = True
            self.assertTrue(ed._command_open(target))
            self.assertEqual(len(ed.tabs), 2)
            self.assertTrue(ed.tabs[0].pinned)


class TestSaveOverwrite(unittest.TestCase):
    def test_unnamed_save_to_existing_asks(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "exists.txt")
            with open(target, "w") as f:
                f.write("old")
            ed = make_editor(["new"])
            ed._prompt_for_input = lambda msg: target
            ed._prompt_for_confirmation = lambda msg: False
            self.assertFalse(ed.save_file(make_backup=False))
            with open(target) as f:
                self.assertEqual(f.read(), "old")
            ed._prompt_for_confirmation = lambda msg: True
            self.assertTrue(ed.save_file(make_backup=False))
            with open(target) as f:
                self.assertEqual(f.read(), "new")

    def test_saveas_directory_error(self):
        with tempfile.TemporaryDirectory() as d:
            ed = make_editor(["x"])
            asked = []
            ed._prompt_for_confirmation = lambda msg: asked.append(msg) or True
            ed._command_saveas(d)
            self.assertIn("is a directory", ed.status_message)
            self.assertEqual(asked, [])

    def test_saveas_existing_asks_once(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "exists.txt")
            with open(target, "w") as f:
                f.write("old")
            ed = make_editor(["new"], filename=os.path.join(d, "cur.txt"))
            asked = []
            ed._prompt_for_confirmation = lambda msg: asked.append(msg) or False
            ed._command_saveas(target)
            self.assertEqual(len(asked), 1)
            with open(target) as f:
                self.assertEqual(f.read(), "old")


class TestPathCompletion(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.mkdir(os.path.join(self.dir, "subdir"))
        with open(os.path.join(self.dir, "subdir", "inner.py"), "w") as f:
            f.write("x")
        with open(os.path.join(self.dir, "alpha.py"), "w") as f:
            f.write("x")

    def test_root_completion(self):
        cands = path_completion_candidates("/")
        self.assertTrue(cands)
        self.assertTrue(all(c.startswith("/") for c in cands))

    def test_tilde_completion_keeps_prefix(self):
        self.assertEqual(path_completion_candidates("~"), ["~/"])
        with mock.patch.dict(os.environ, {"HOME": self.dir}):
            cands = path_completion_candidates("~/")
            self.assertIn("~/subdir/", cands)
            self.assertIn("~/alpha.py", cands)
            cands = path_completion_candidates("~/sub")
            self.assertEqual(cands, ["~/subdir/"])

    def test_unique_directory_descends_on_next_tab(self):
        ed = make_editor([""])
        with mock.patch("os.getcwd", return_value=self.dir):
            buffer, _hint, state = ed._complete_command("open sub", None)
            self.assertEqual(buffer, "open subdir/")
            buffer, _hint, state = ed._complete_command(buffer, state)
            self.assertEqual(buffer, "open subdir/inner.py ")

    def test_hint_fullwidth(self):
        hint = format_completion_hint(
            ["あいうえお", "かきくけこ", "さしすせそ"], index=1,
            max_width=20)
        self.assertLessEqual(get_string_display_width(hint), 24)
        self.assertIn("[かきくけこ]", hint)


class TestKeys(unittest.TestCase):
    def test_word_indexes(self):
        text = "foo bar_baz  qux"
        self.assertEqual(word_right_index(text, 0), 4)
        self.assertEqual(word_left_index(text, 11), 4)
        self.assertEqual(word_left_index("foo.bar", 7), 4)

    def test_delete_key(self):
        ed = make_editor(["abc", "def"])
        ed.move_cursor(0, 1, update_desired_x=True)
        ed._handle_editor_key_action("delete")
        self.assertEqual(ed.buffer.lines, ["ac", "def"])
        ed.move_cursor(0, 2, update_desired_x=True)
        ed._handle_editor_key_action("delete")
        self.assertEqual(ed.buffer.lines, ["acdef"])

    def test_ctrl_word_move_across_lines(self):
        ed = make_editor(["foo bar", "baz qux"])
        ed._move_word(1)
        self.assertEqual((ed.cursor_y, ed.cursor_x), (0, 4))
        ed._move_word(1)
        self.assertEqual((ed.cursor_y, ed.cursor_x), (1, 0))
        ed._move_word(-1)
        self.assertEqual((ed.cursor_y, ed.cursor_x), (0, 4))

    def test_shift_arrow_selection(self):
        ed = make_editor(["abc", "def"])
        ed._handle_editor_key_action("shift_right")
        ed._handle_editor_key_action("shift_right")
        self.assertEqual(ed.mark_pos, (0, 0))
        self.assertEqual(ed.get_selection_text(), ["ab"])
        ed._handle_editor_key_action("shift_down")
        self.assertEqual((ed.cursor_y, ed.cursor_x), (1, 2))

    def test_alt_b_and_alt_backspace(self):
        ed = make_editor(["foo bar"])
        ed.move_cursor(0, 7, update_desired_x=True)
        ed._dispatch_alt_key("b")
        self.assertEqual(ed.cursor_x, 4)
        self.assertEqual(ed.buffer.lines, ["foo bar"])
        ed.move_cursor(0, 7, update_desired_x=True)
        ed._dispatch_alt_key("backspace")
        self.assertEqual(ed.buffer.lines, ["foo "])
        # 未知の Alt+文字は本文へ入らない
        ed._dispatch_alt_key("z")
        self.assertEqual(ed.buffer.lines, ["foo "])

    def test_search_field_cursor_keys(self):
        ed = make_editor(["foobar"])
        ed.search_query = "foobar"
        ed._open_search()
        ed._process_search_input(curses.KEY_LEFT, None)
        ed._process_search_input(None, "X")
        self.assertEqual(ed.search_query, "foobaXr")
        ed._process_search_input(curses.KEY_HOME, None)
        ed._process_search_input(getattr(curses, "KEY_DC"), None)
        self.assertEqual(ed.search_query, "oobaXr")
        ed._search_key_action("ctrl_right")
        self.assertEqual(ed.current_tab.search_cursor, 6)

    def test_prompt_cursor_keys_and_scroll(self):
        ed = make_editor([""])
        ed.width = 20
        keys = list("hello world") + [curses.KEY_LEFT, "X",
                                      curses.KEY_HOME, "Y", "\n"]
        ed.stdscr = FakeScr(keys)
        with patch_color():
            self.assertEqual(ed._prompt_for_input(":"), "Yhello worlXd")

    def test_visible_window_cursor(self):
        visible, offset = visible_window("x" * 30, 15, 10)
        self.assertLessEqual(get_string_display_width(visible), 10)
        self.assertLessEqual(offset, 10)
        visible, offset = visible_window("あいうえおか", 6, 5)
        self.assertLessEqual(get_string_display_width(visible), 5)
        self.assertEqual(offset, get_string_display_width(visible))


class TestExtraArgsAndLow(unittest.TestCase):
    def test_extra_args_usage_not_raw_error(self):
        ed = make_editor(["a", "b"])
        for command in ("minimap on", "pin foo", "blame HEAD",
                        "tetris hard", "set tab_width 4 extra",
                        "quit extra", "save extra", "new extra",
                        "close extra", "recent extra"):
            ed.execute_command(command)
            self.assertTrue(ed.status_message.startswith("Usage:"),
                            (command, ed.status_message))
            self.assertFalse(ed.should_exit)
        self.assertEqual(len(ed.tabs), 1)
        self.assertFalse(ed.current_tab.pinned)

    def test_goto_clamps_display(self):
        ed = make_editor(["a", "b", "c"])
        ed.execute_command("goto 999")
        self.assertEqual(ed.cursor_y, 2)
        self.assertEqual(ed.status_message, "Goto 3")
        ed.execute_command("goto -5")
        self.assertEqual(ed.cursor_y, 0)
        self.assertEqual(ed.status_message, "Goto 1")
        ed.execute_command("goto 2 extra")
        self.assertTrue(ed.status_message.startswith("Usage:"))

    def test_open_tilde_expands(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "a.txt")
            with open(target, "w") as f:
                f.write("a\n")
            ed = make_editor([""])
            with mock.patch.dict(os.environ, {"HOME": d}):
                self.assertTrue(ed._command_open("~/a.txt"))
            self.assertEqual(ed.filename, target)

    def test_start_screen_recent_failure_stays(self):
        ed = make_editor([""])
        ed._session_restore_pending = True
        ed.show_start_screen = lambda **kw: None
        ed.stdscr = FakeScr([ord("3"), ord("x")])
        ed.run_interactive_start_screen()
        # 最近ファイルが無い番号では抜けず、次のキーで抜ける
        self.assertFalse(ed._session_restore_pending)


if __name__ == "__main__":
    unittest.main()
