"""描画・編集履歴・ターミナル・保存まわりの回帰テスト。"""
import copy
import curses
import os
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_draw import (
    find_current_symbol,
    format_recent_label,
    layout_tab_bar,
    minimap_rows,
)
from caffee_files import unique_backup_name
from caffee_text import (
    get_char_width,
    get_string_display_width,
    snap_to_cluster_boundary,
    split_clipboard_lines,
)


class FakeScr:
    def __init__(self, height=24, width=80):
        self.height, self.width = height, width
        self.drawn = []

    def getmaxyx(self):
        return self.height, self.width

    def addstr(self, y, x, text, attr=0):
        self.drawn.append((y, x, text))

    insstr = addstr

    def addch(self, y, x, text, attr=0):
        self.drawn.append((y, x, text))

    def attron(self, attr):
        pass

    def attroff(self, attr):
        pass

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
        pass


def make_editor(lines=("hello",), filename=None, config=None):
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
    ed.emoji_icons = {}
    ed.nerd_font_icons = {}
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


class EditorTestCase(unittest.TestCase):
    def setUp(self):
        orig = curses.color_pair
        curses.color_pair = lambda n: 0
        self.addCleanup(setattr, curses, "color_pair", orig)


class TestContentDraw(EditorTestCase):
    def test_text_after_tab_and_fullwidth_space_not_at_line_start(self):
        ed = make_editor(["ab\tcd", "ab　cd"])
        ed.draw_content()
        drawn = {(y, t): x for y, x, t in ed.stdscr.drawn
                 if t in ("ab", "cd")}
        # cd は ab の後ろ (タブ/全角空白の分だけ右) に描かれる
        self.assertGreater(drawn[(3, "cd")], drawn[(3, "ab")])
        self.assertGreater(drawn[(4, "cd")], drawn[(4, "ab")])

    def test_control_char_width_and_notation(self):
        self.assertEqual(get_char_width("\x01"), 2)
        self.assertEqual(get_string_display_width("a\x01b"), 4)
        ed = make_editor(["a\x01b"])
        ed.draw_content()
        texts = [t for _y, _x, t in ed.stdscr.drawn]
        self.assertTrue(any("^A" in t for t in texts), texts)

    def test_tab_bar_active_always_visible(self):
        cases = [
            (["0123456789", "ab"], 10, 1),
            (["0123456789", "ab", "cd"], 10, 2),
            (["aaaa", "bbbb", "cccc"], 9, 2),
            ([" 1:あいうえお ", " 2:か ", " 3:さしすせそ "], 12, 1),
        ]
        for labels, width, active in cases:
            items, _offset = layout_tab_bar(labels, width, active)
            self.assertIn(active, [i for i, _x, _t in items],
                          (labels, width, active, items))

    def test_recent_label_japanese_width(self):
        label = format_recent_label(0, "/tmp/" + "あ" * 30 + ".txt", 30)
        self.assertLessEqual(get_string_display_width(label), 30)

    def test_minimap_counts_tab_indent(self):
        plain = minimap_rows(["x"], 1, 10)[0]
        indented = minimap_rows(["\t" * 10 + "x"], 1, 10)[0]
        self.assertGreater(len(indented), len(plain))


class TestUndoAndEndings(EditorTestCase):
    def _mixed_editor(self):
        ed = make_editor(["a", "b", "c"])
        ed.current_tab.line_endings = ["\r\n", "\n", ""]
        ed.current_tab.final_newline = False
        ed.current_tab.mark_saved()
        return ed

    def test_undo_restores_endings_and_final_newline(self):
        ed = self._mixed_editor()
        ed.save_history()
        # 行を結合し、末尾改行も変える
        ed.buffer.lines[0] = "ab"
        ed._merge_line_endings(0, 1)
        del ed.buffer.lines[1]
        ed.current_tab.final_newline = True
        ed.modified = True
        ed.undo()
        self.assertEqual(list(ed.buffer.lines), ["a", "b", "c"])
        self.assertEqual(ed.current_tab.line_endings,
                         ["\r\n", "\n", ""])
        self.assertFalse(ed.current_tab.final_newline)
        self.assertFalse(ed.modified)
        ed.redo()
        self.assertEqual(list(ed.buffer.lines), ["ab", "c"])
        self.assertTrue(ed.current_tab.final_newline)
        self.assertTrue(ed.modified)

    def test_modified_when_only_endings_differ_from_saved(self):
        ed = self._mixed_editor()
        ed.save_history()
        ed.buffer.lines[1] = "B"
        ed.modified = True
        ed.undo()
        self.assertFalse(ed.modified)
        # 改行だけ保存済みと違う状態へ戻る Undo は未保存扱い
        ed.save_history()
        ed.current_tab.line_endings = ["\n", "\n", ""]
        ed.buffer.lines[1] = "B"
        ed.undo()
        self.assertEqual(ed.current_tab.line_endings,
                         ["\r\n", "\n", ""])
        self.assertFalse(ed.modified)
        ed.redo()
        self.assertTrue(ed.modified)

    def test_word_delete_join_keeps_following_ending(self):
        ed = self._mixed_editor()
        ed.current_tab.line_endings = ["\r\n", "\n", "\r"]
        ed.move_cursor(1, 0)
        ed._delete_word(-1)
        self.assertEqual(list(ed.buffer.lines), ["ab", "c"])
        self.assertEqual(ed.current_tab.line_endings, ["\n", "\r"])

        ed = self._mixed_editor()
        ed.current_tab.line_endings = ["\r\n", "\n", "\r"]
        ed.move_cursor(0, 1)
        ed._delete_word(1)
        self.assertEqual(list(ed.buffer.lines), ["ab", "c"])
        self.assertEqual(ed.current_tab.line_endings, ["\n", "\r"])

    def test_no_change_edit_does_not_pollute_history(self):
        ed = make_editor(["hello"])
        ed.save_history()
        ed.buffer.lines[0] = "hello!"
        ed.modified = True
        ed.undo()
        self.assertEqual(list(ed.buffer.lines), ["hello"])
        # 無変更の編集 (同じ内容への置換) は履歴も Redo も壊さない
        ed.replace_text(0, 0, 5, "hello")
        ed.redo()
        self.assertEqual(list(ed.buffer.lines), ["hello!"])

    def test_large_buffer_replace_keeps_endings(self):
        lines = [f"line{i}" for i in range(20000)]
        buf = caffee.Buffer(lines)
        buf.line_endings = ["\r\n" if i % 2 else "\n"
                            for i in range(len(lines))]
        new_lines = list(lines)
        new_lines[10000] = "changed"
        buf.lines = new_lines
        self.assertEqual(buf.lines[10000], "changed")
        self.assertEqual(buf.line_endings[9999], "\r\n")
        self.assertEqual(buf.line_endings[10001], "\r\n")


class TestCursorAndKeys(EditorTestCase):
    def test_cursor_snaps_out_of_emoji_cluster(self):
        family = "👨‍👩‍👧‍👦"
        self.assertEqual(snap_to_cluster_boundary(family + "x", 1, 1),
                         len(family))
        self.assertEqual(
            snap_to_cluster_boundary(family + "x", len(family) - 1, -1), 0)
        ed = make_editor([family + "x"])
        ed.move_cursor(0, 1)
        self.assertEqual(ed.cursor_x, len(family))
        ed.move_cursor(0, ed.cursor_x - 1)
        self.assertEqual(ed.cursor_x, 0)

    def test_ctrl_shift_arrow_csi(self):
        self.assertEqual(caffee.Editor._csi_action("[1;6A"),
                         "ctrl_shift_up")
        self.assertEqual(caffee.Editor._csi_action("[1;6B"),
                         "ctrl_shift_down")
        ed = make_editor([f"l{i}" for i in range(30)])
        ed.move_cursor(20, 0)
        self.assertTrue(ed._handle_editor_key_action("ctrl_shift_up"))
        self.assertEqual(ed.mark_pos, (20, 0))
        self.assertLess(ed.cursor_y, 20)

    def test_tab_indents_selection_and_keeps_it(self):
        ed = make_editor(["one", "two", "three"])
        ed.mark_pos = (0, 0)
        ed.move_cursor(1, 3)
        ed.handle_tab_input()
        self.assertEqual(list(ed.buffer.lines),
                         ["    one", "    two", "three"])
        self.assertIsNotNone(ed.mark_pos)
        sel = ed.get_selection_range()
        self.assertIsNotNone(sel)
        self.assertNotEqual(sel[0], sel[1])
        # 繰り返しインデントできる
        ed.handle_tab_input()
        self.assertEqual(ed.buffer.lines[0], "        one")

    def test_suggestions_not_drawn_over_other_pane(self):
        ed = make_editor(["hello"])
        ed.suggestions = ["hello2"]
        ed.suggestion_active = True
        ed.selected_suggestion_idx = 0
        ed.active_pane = "explorer"
        ed._draw_suggestions()
        self.assertEqual(ed.stdscr.drawn, [])
        ed.active_pane = "editor"
        ed._draw_suggestions()
        self.assertTrue(ed.stdscr.drawn)

    def test_clipboard_2028_not_a_newline(self):
        self.assertEqual(split_clipboard_lines("a\u2028b\x85c\nd"),
                         ["a\u2028b\x85c", "d"])
        ed = make_editor(["x"])
        ed._sys_clip = "a\u2028b\n"
        ed._sync_from_system_clipboard()
        self.assertEqual(ed.clipboard, ["a\u2028b", ""])


class TestBreadcrumb(EditorTestCase):
    def test_symbol_scan_is_bounded_and_cached(self):
        lines = ["def top():"] + ["    pass"] * 6000
        # 遡り上限より遠い定義は諦める (毎フレーム全走査しない)
        self.assertIsNone(find_current_symbol(lines, 6000))
        lines[5500] = "def near():"
        self.assertEqual(find_current_symbol(lines, 6000), "near")
        ed = make_editor(lines)
        ed.move_cursor(6000, 0)
        self.assertEqual(ed._get_current_symbol(), "near")
        # 同じ状態ではキャッシュを返す
        cache = ed._symbol_cache
        self.assertEqual(ed._get_current_symbol(), "near")
        self.assertIs(ed._symbol_cache, cache)


class TestExplorer(EditorTestCase):
    def _explorer(self, ed, root):
        ex = caffee.FileExplorer(ed, root)
        return ex

    def test_small_height_selection_visible(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "a.txt"), "w") as f:
                f.write("x")
            ed = make_editor(["x"])
            ex = self._explorer(ed, root)
            ex.selected_index = 1
            colors = {"ui_border": 0, "header": 0, "dir": 0, "file": 0}
            for h in (1, 2, 3):
                scr = FakeScr()
                ex.draw(scr, 0, 0, h, 40, colors)
                hits = [(y, t) for y, _x, t in scr.drawn
                        if "a.txt" in t]
                self.assertTrue(hits, (h, scr.drawn))
                for y, _t in hits:
                    self.assertLess(y, h)
                # 選択行の後にフッター等で上書きされていない
                y = hits[-1][0]
                later = [t for yy, _x, t in scr.drawn
                         if yy == y]
                self.assertIn("a.txt", later[-1])

    def test_delete_open_file_warns(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "a.txt")
            with open(path, "w") as f:
                f.write("x")
            ed = make_editor(["x"], filename=path)
            ed.modified = True
            prompts = []
            ed._prompt_for_confirmation = \
                lambda msg: prompts.append(msg) or False
            ex = self._explorer(ed, root)
            ex.selected_index = 1
            self.assertEqual(ex.delete_selected(), "Deletion cancelled.")
            self.assertIn("open", prompts[0])
            self.assertIn("unsaved", prompts[0])
            self.assertTrue(os.path.exists(path))

    def test_rename_trailing_slash(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "a.txt"), "w") as f:
                f.write("x")
            ed = make_editor(["x"])
            ed._prompt_for_input = lambda *a, **k: "b.txt/"
            ex = self._explorer(ed, root)
            ex.selected_index = 1
            self.assertEqual(ex.rename_selected(), "Renamed to 'b.txt'.")
            self.assertTrue(os.path.exists(os.path.join(root, "b.txt")))


def bare_terminal():
    term = caffee.Terminal.__new__(caffee.Terminal)
    term.master_fd = None
    term.pid = None
    term.lines = [""]
    term.scroll_offset = 0
    term.buffer_limit = 1000
    term._decoder = None
    term._pending_ansi = ""
    term._pending_input = bytearray()
    term._cursor_col = 0
    term._rows = 6
    term._cols = 80
    term.exited = False
    return term


class TestTerminal(unittest.TestCase):
    def test_blocking_write_is_queued_not_exit(self):
        term = bare_terminal()
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        os.set_blocking(w, False)
        os.set_blocking(r, False)
        term.master_fd = w
        # パイプを詰まらせる
        try:
            while True:
                os.write(w, b"x" * 65536)
        except BlockingIOError:
            pass
        payload = "hello-terminal"
        self.assertTrue(term.write_input(payload))
        self.assertFalse(term.exited)
        self.assertEqual(bytes(term._pending_input),
                         payload.encode())
        # 読めるようになればキューが送られる
        received = b""
        for _ in range(100):
            try:
                chunk = os.read(r, 65536)
                if chunk:
                    received += chunk
            except BlockingIOError:
                pass
            term._flush_pending_input()
            if not term._pending_input and received.endswith(
                    payload.encode()):
                break
        self.assertTrue(received.endswith(payload.encode()))
        self.assertFalse(term.exited)

    def test_scrollback_view_keeps_position_at_limit(self):
        term = bare_terminal()
        term.buffer_limit = 10
        term.lines = [f"l{i}" for i in range(10)]
        term.scroll_offset = 3
        visible_before = term.lines[len(term.lines) - term.scroll_offset - 3:
                       len(term.lines) - term.scroll_offset]
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        term.master_fd = r
        os.write(w, b"new1\nnew2\nnew3\n")
        self.assertTrue(term.read_output())
        self.assertEqual(len(term.lines), 10)
        self.assertEqual(term.scroll_offset, 6)
        visible_after = term.lines[len(term.lines) - term.scroll_offset - 3:
                                   len(term.lines) - term.scroll_offset]
        self.assertEqual(visible_after, visible_before)

    def test_long_line_truncation_keeps_cursor(self):
        term = bare_terminal()
        term._feed_text("a" * 10050)
        self.assertEqual(len(term.lines[-1]), 10000)
        self.assertEqual(term._cursor_col, 10000)
        term._feed_text("\bY")
        self.assertEqual(term.lines[-1][-1], "Y")
        self.assertEqual(len(term.lines[-1]), 10000)

    def test_shell_argv(self):
        argv, warning = caffee.Terminal._shell_argv({"SHELL": ""})
        self.assertEqual(argv, ["/bin/sh"])
        self.assertIsNone(warning)
        argv, warning = caffee.Terminal._shell_argv(
            {"SHELL": "/bin/sh -l"})
        self.assertEqual(argv, ["/bin/sh", "-l"])
        self.assertIsNone(warning)
        argv, warning = caffee.Terminal._shell_argv(
            {"SHELL": "/nonexistent/shell -x"})
        self.assertEqual(argv, ["/bin/sh"])
        self.assertIn("not executable", warning)

    @unittest.skipUnless(caffee.HAS_PTY, "pty required")
    def test_shell_with_arguments_starts(self):
        with mock.patch.dict(
                os.environ,
                {"SHELL": "/bin/sh -c 'echo shell-args-ok'"}):
            term = caffee.Terminal(7)
            try:
                for _ in range(100):
                    term.read_output()
                    if any("shell-args-ok" in line
                           for line in term.lines):
                        break
                    time.sleep(0.02)
                self.assertTrue(
                    any("shell-args-ok" in line for line in term.lines),
                    term.lines)
            finally:
                if term.master_fd is not None:
                    os.close(term.master_fd)
                if term.pid is not None:
                    try:
                        os.waitpid(term.pid, 0)
                    except (ChildProcessError, OSError):
                        pass


class TestSave(EditorTestCase):
    def test_save_to_fifo_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            fifo = os.path.join(root, "fifo")
            os.mkfifo(fifo)
            ed = make_editor(["data"], filename=fifo)
            self.assertFalse(ed.save_file(make_backup=False))
            self.assertTrue(stat.S_ISFIFO(os.stat(fifo).st_mode))
            self.assertIn("not a regular file", ed.status_message)

    def test_new_file_mode_follows_umask(self):
        with tempfile.TemporaryDirectory() as root:
            old_umask = os.umask(0o022)
            try:
                path = os.path.join(root, "new.txt")
                ed = make_editor(["data"], filename=path)
                self.assertTrue(ed.save_file(make_backup=False))
                self.assertEqual(
                    stat.S_IMODE(os.stat(path).st_mode), 0o644)
                os.umask(0o077)
                path2 = os.path.join(root, "new2.txt")
                ed = make_editor(["data"], filename=path2)
                self.assertTrue(ed.save_file(make_backup=False))
                self.assertEqual(
                    stat.S_IMODE(os.stat(path2).st_mode), 0o600)
            finally:
                os.umask(old_umask)

    def test_readonly_directory_falls_back_to_in_place(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "f.txt")
            with open(path, "w") as f:
                f.write("old")
            ed = make_editor(["newdata"], filename=path)
            with mock.patch.object(
                    caffee.tempfile, "mkstemp",
                    side_effect=PermissionError("read-only dir")):
                self.assertTrue(ed.save_file(make_backup=False))
            with open(path) as f:
                self.assertEqual(f.read(), "newdata")
            self.assertIn("saved in place", ed.status_message)

    def test_new_file_in_readonly_directory_reports_reason(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "f.txt")
            ed = make_editor(["data"], filename=path)
            with mock.patch.object(
                    caffee.tempfile, "mkstemp",
                    side_effect=PermissionError("read-only dir")):
                self.assertFalse(ed.save_file(make_backup=False))
            self.assertIn("not writable", ed.status_message)
            self.assertFalse(os.path.exists(path))

    def test_backup_name_for_deep_path_fits(self):
        deep = "/" + "/".join("d" * 40 for _ in range(10)) + "/f.txt"
        name = unique_backup_name(deep, "20260101000000000000")
        self.assertLessEqual(len(name.encode("utf-8")), 255)
        self.assertTrue(name.endswith(".bak"))


if __name__ == "__main__":
    unittest.main()
