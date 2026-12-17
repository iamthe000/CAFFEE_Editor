"""2.13 領域B バグ修正の回帰テスト。

改行保持・:delcomm・統合ターミナル・ミニマップ・タブバー・
セッション/リサイズ・blame・:new 設定・無変更 modified 化ほか。
"""
import copy
import curses
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_comments import delete_comments
from caffee_draw import (
    find_current_symbol,
    layout_tab_bar,
    minimap_rows,
    minimap_visible_range,
    syntax_display_name,
)
from caffee_files import (
    shorten_home_path,
    unique_backup_name,
)
from caffee_search import parse_git_blame_porcelain
from caffee_state import (
    load_session,
    save_session,
)
from caffee_tetris import TetrisGame
from caffee_text import (
    join_content,
    split_content,
    split_content_detailed,
)
from caffee_text import (
    get_string_display_width,
    slice_to_width,
    truncate_to_width,
    visible_tail,
)


class FakeStdscr:
    def __init__(self, height=24, width=80, keys=()):
        self.height, self.width = height, width
        self.keys = list(keys)
        self.drawn = []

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
        pass

    def getch(self):
        return self.keys.pop(0) if self.keys else ord("q")

    def get_wch(self):
        raise curses.error("no input")


def make_editor(lines, filename=None, config=None, rules=None):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    if config:
        ed.config.update(config)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    if rules is None and filename:
        rules = ed.detect_syntax(filename)
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), filename,
                                rules, None)]
    ed.active_tab_idx = 0
    ed.height, ed.width = 24, 80
    ed.menu_height = ed.status_height = 1
    ed.header_height = ed.tab_bar_height = 1
    ed.show_explorer = ed.show_terminal = False
    ed.explorer_width, ed.terminal_height = 50, 7
    ed.active_pane = "editor"
    ed.status_message = ""
    ed.status_expire_time = None
    ed.clipboard = []
    ed.vim_mode = False
    ed.vim_state = "insert"
    ed.vim_last_key = None
    ed.stdscr = FakeStdscr()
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
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._last_session_save = 0.0
    ed._pending_update_version = None
    ed._pending_upgrade_result = None
    ed._last_autosave = time.time()
    ed._update_tab_git_status = lambda tab: None
    ed._prompt_for_confirmation = lambda msg: True
    ed._set_system_clipboard = lambda text: None
    ed._get_system_clipboard = lambda: None
    return ed


class ColorPairPatch(unittest.TestCase):
    def setUp(self):
        orig = curses.color_pair
        curses.color_pair = lambda n: 0
        self.addCleanup(setattr, curses, "color_pair", orig)


class TestNewlines(unittest.TestCase):
    def test_special_chars_not_newlines(self):
        text = "a\fb\vc\u2028d\x85e\nf\n"
        lines, nl, final = split_content(text)
        self.assertEqual(lines, ["a\fb\vc\u2028d\x85e", "f"])
        self.assertEqual(join_content(lines, nl, final), text)

    def test_mixed_newlines_preserved(self):
        text = "a\r\nb\nc\rd\r\n"
        lines, nl, final, endings = split_content_detailed(text)
        self.assertEqual(join_content(lines, nl, final, endings), text)

    def test_dominant_newline(self):
        _lines, nl, _f = split_content("a\r\nb\nc\nd\n")
        self.assertEqual(nl, "\n")

    def test_save_roundtrip_mixed_and_special(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.txt")
            original = "a\fb\r\nb\nc\u2028d"
            with open(path, "wb") as f:
                f.write(original.encode("utf-8"))
            ed = make_editor([""], filename=path)
            lines, err, nl, final, endings = ed.load_file_detailed(path)
            self.assertIsNone(err)
            ed.buffer.lines = lines
            ed.current_tab.newline = nl
            ed.current_tab.final_newline = final
            ed.current_tab.line_endings = endings
            ed.config["backup_count"] = 0
            self.assertTrue(ed.save_file())
            with open(path, "rb") as f:
                self.assertEqual(f.read().decode("utf-8"), original)


class TestDelcomm(unittest.TestCase):
    def rules(self, lang):
        return copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES[lang])

    def test_python_string_and_trailing_space(self):
        lines = ['x = "# not"  # yes', "# whole", "y = 1   ",
                 "s = '''#a", "b # still'''  # real"]
        out, count = delete_comments(lines, self.rules("python"))
        self.assertEqual(out, ['x = "# not"  ', "y = 1   ",
                               "s = '''#a", "b # still'''  "])
        self.assertEqual(count, 3)

    def test_js_block_and_url_and_template(self):
        lines = ["const u = 'https://x'; // c",
                 "const t = `// not`;",
                 "/* block", "middle */ const a = 1; /* x */"]
        out, _ = delete_comments(lines, self.rules("javascript"))
        self.assertEqual(out, ["const u = 'https://x'; ",
                               "const t = `// not`;",
                               " const a = 1; "])

    def test_markdown_json_no_comments(self):
        self.assertIsNone(delete_comments(["> quote"],
                                          self.rules("markdown")))
        self.assertIsNone(delete_comments(['{"a": "//x"}'],
                                          self.rules("json")))

    def test_editor_delcomm_markdown_noop(self):
        ed = make_editor(["> quote", "# heading"], filename="a.md")
        ed._command_delcomm()
        self.assertEqual(list(ed.buffer.lines), ["> quote", "# heading"])
        self.assertFalse(ed.modified)
        self.assertIn("No comment syntax", ed.status_message)

    def test_editor_delcomm_python(self):
        ed = make_editor(['x = "#a" # b', "# gone"], filename="a.py")
        ed._command_delcomm()
        self.assertEqual(list(ed.buffer.lines), ['x = "#a" '])
        self.assertTrue(ed.modified)


class TestTerminal(unittest.TestCase):
    def bare(self):
        term = caffee.Terminal.__new__(caffee.Terminal)
        term.lines = []
        term.buffer_limit = 1000
        term._cursor_col = 0
        term.master_fd = None
        term.pid = None
        term.exited = True
        term.scroll_offset = 0
        term.height = 7
        term._rows, term._cols = 6, 80
        return term

    def test_cr_overwrite_and_backspace_tab(self):
        term = self.bare()
        term._feed_text("abc\rXY\n10%\r100%\nabc\bZ\ta")
        self.assertEqual(term.lines, ["XYc", "100%", "abZ     a"])

    def test_draw_slices_by_display_width(self):
        term = self.bare()
        term.lines = ["あいうえお"]
        term.is_alive = lambda: True
        scr = FakeStdscr(10, 5)
        term.draw(scr, 0, 0, 3, 5,
                  {"ui_border": 0, "header": 0, "bg": 0})
        texts = [t for _y, _x, t in scr.drawn]
        self.assertIn("あい", texts)
        self.assertTrue(all(get_string_display_width(t) <= 5
                            for t in texts))

    @unittest.skipUnless(caffee.HAS_PTY, "pty required")
    def test_shell_exit_and_restart_and_winsize(self):
        term = caffee.Terminal(7)
        try:
            term.resize(10, 42)
            self.assertEqual((term._rows, term._cols), (10, 42))
            term.write_input("stty size; exit\n")
            deadline = time.time() + 5
            while time.time() < deadline and term.is_alive():
                term.read_output()
                time.sleep(0.02)
            term.read_output()
            self.assertFalse(term.is_alive())
            self.assertTrue(any("10 42" in line for line in term.lines),
                            term.lines)
            self.assertTrue(any("shell exited" in line
                                for line in term.lines), term.lines)
            # 終了後の入力で再起動し、その入力は実行されない
            self.assertTrue(term.write_input("echo should-not-run\n"))
            self.assertTrue(term.is_alive())
            term.write_input("echo restarted-ok\n")
            deadline = time.time() + 5
            while time.time() < deadline:
                term.read_output()
                if any("restarted-ok" in line for line in term.lines):
                    break
                time.sleep(0.02)
            self.assertTrue(any("restarted-ok" in line
                                for line in term.lines), term.lines)
            self.assertFalse(any("should-not-run" in line
                                 for line in term.lines), term.lines)
        finally:
            if term.master_fd is not None:
                try:
                    os.close(term.master_fd)
                except OSError:
                    pass


    def test_ctrl_keys_forwarded_in_main_loop(self):
        ed = make_editor(["x"])
        sent = []

        class FakeTerm:
            def read_output(self):
                return False

            def is_alive(self):
                return True

            def write_input(self, data):
                sent.append(data)
                if len(sent) >= 3:
                    ed.should_exit = True
                return True

            def draw(self, *args):
                pass

            def resize(self, rows, cols):
                pass

        ed.terminal = FakeTerm()
        ed.show_terminal = True
        ed.active_pane = "terminal"
        ed._last_session_save = time.time()
        keys = iter(["\x04", "\x01", "\x0b"])  # Ctrl+D/A/K

        class Scr(FakeStdscr):
            def get_wch(self):
                return next(keys)
        ed.stdscr = Scr()
        with patch.object(curses, "color_pair", lambda n: 0), \
                patch.object(curses, "curs_set", lambda n: 0):
            ed.main_loop()
        self.assertEqual(sent, ["\x04", "\x01", "\x0b"])


class TestMinimapTabBar(ColorPairPatch):
    def test_minimap_fullwidth_and_range(self):
        self.assertEqual(minimap_rows(["あ" * 40], 1, 10), ["▮" * 10])
        self.assertEqual(minimap_visible_range(100, 0, 20, 50), (0, 9))
        self.assertEqual(minimap_visible_range(100, 0, 10, 10), (0, 0))

    def test_minimap_cache_same_length_edit(self):
        ed = make_editor(["x" * 80],
                         config={"show_minimap": True, "minimap_width": 12})
        drawn = []
        ed.safe_addstr = lambda y, x, s, attr=0: drawn.append(s)
        ed._draw_minimap()
        first = list(drawn)
        drawn.clear()
        ed.buffer.lines[0] = "x"  # 同じ行数・短くする
        ed._draw_minimap()
        self.assertNotEqual(first, drawn)

    def test_explorer_minimap_no_blank_band(self):
        ed = make_editor(["hello"],
                         config={"show_minimap": True, "minimap_width": 12})
        ed.show_explorer = True
        _y, _x, _h, edit_w = ed.get_edit_rect()
        _ey, ex, _eh, ew = ed.get_explorer_rect()
        self.assertEqual(edit_w, ex)
        self.assertEqual(ex + ew + ed._minimap_width(), ed.width)
        ed.show_terminal = True
        _ty, _tx, _th, tw = ed.get_terminal_rect()
        self.assertEqual(tw, ed.width)

    def test_tab_bar_fullwidth_and_active_visible(self):
        labels = [" 1:あいうえお ", " 2:かきくけこ ", " 3:さしすせそ "]
        items, offset = layout_tab_bar(labels, 20, 2)
        self.assertIn(2, [i for i, _x, _t in items])
        for _i, x, text in items:
            self.assertLessEqual(x + get_string_display_width(text), 20)
        # 重ならない
        spans = sorted((x, x + get_string_display_width(t))
                       for _i, x, t in items)
        for (_, end), (start, _e) in zip(spans, spans[1:]):
            self.assertLessEqual(end, start)

    def test_draw_tab_bar_active_offscreen(self):
        ed = make_editor(["x"], filename="あいうえお.txt")
        for i in range(10):
            tab = caffee.EditorTab(caffee.Buffer(["x"]),
                                   f"ファイル{i}.txt", None, None)
            ed.tabs.append(tab)
        ed.active_tab_idx = len(ed.tabs) - 1
        ed.width = 30
        ed.draw_tab_bar()
        texts = [t for _y, _x, t in ed.stdscr.drawn]
        self.assertTrue(any("11:" in t for t in texts), texts)


class TestSessionResize(unittest.TestCase):
    def test_session_col_offset_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f.txt")
            open(path, "w").close()
            sess = os.path.join(d, "s.json")
            save_session(sess, [{"filename": path, "cursor_y": 3,
                                 "cursor_x": 5, "scroll_offset": 1,
                                 "col_offset": 4}], 0)
            loaded = load_session(sess)
            self.assertEqual(loaded["tabs"][0]["col_offset"], 4)

    def test_restore_cursor_visible(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f.txt")
            with open(path, "w") as f:
                f.write("\n".join(f"line{i} " + "x" * 100
                                  for i in range(100)))
            ed = make_editor([""])
            ed._session_path = os.path.join(d, "s.json")
            save_session(ed._session_path,
                         [{"filename": path, "cursor_y": 90,
                           "cursor_x": 100, "scroll_offset": 0,
                           "col_offset": 0}], 0)
            self.assertTrue(ed._restore_session())
            edit_h = ed.get_edit_height()
            self.assertLessEqual(ed.scroll_offset, ed.cursor_y)
            self.assertLess(ed.cursor_y, ed.scroll_offset + edit_h)
            self.assertLessEqual(ed.col_offset, ed.cursor_x)
            self.assertGreater(ed.col_offset, 0)

    def test_ensure_visible_after_shrink(self):
        ed = make_editor([f"line{i}" for i in range(100)])
        ed.cursor_y = 50
        ed.scroll_offset = 0
        ed.height, ed.width = 10, 40
        ed._ensure_cursor_visible()
        self.assertLess(ed.cursor_y,
                        ed.scroll_offset + ed.get_edit_height())
        self.assertLessEqual(ed.scroll_offset, ed.cursor_y)


class TestBlame(ColorPairPatch):
    def test_author_tz_date(self):
        # 2023-12-31 15:00 UTC = 2024-01-01 00:00 JST
        output = ("abc1234def5678abc1234def5678abc1234def5 1 1 1\n"
                  "author Alice\n"
                  "author-time 1704034800\n"
                  "author-tz +0900\n"
                  "\tline\n")
        self.assertIn("2024-01-01", parse_git_blame_porcelain(output)[0])

    def _fake_git(self, stdout):
        return patch.object(
            caffee.subprocess, "run",
            return_value=subprocess.CompletedProcess(
                [], 0, stdout=stdout, stderr=""))

    def test_blame_new_and_rerun_position_and_state(self):
        ed = make_editor([f"l{i}" for i in range(10)], filename="a.py")
        ed.cursor_y = 7
        out = "".join(
            f"{'a' * 40} {i + 1} {i + 1} 1\nauthor A\n"
            f"author-time 1704067200\nauthor-tz +0000\n\tl{i}\n"
            for i in range(10))
        with self._fake_git(out):
            ed._command_blame()
        self.assertTrue(ed.current_tab.read_only)
        self.assertEqual(ed.cursor_y, 7)
        # 古い状態を汚してから元タブで再実行
        ed.mark_pos = (0, 0)
        ed.scroll_offset = 0
        ed._activate_tab(0)
        ed.cursor_y = 3
        with self._fake_git(out):
            ed._command_blame()
        self.assertEqual(ed.cursor_y, 3)
        self.assertIsNone(ed.mark_pos)
        self.assertFalse(ed.modified)
        self.assertTrue(ed.current_tab.read_only)

    def test_blame_error_messages(self):
        ed = make_editor(["x"], filename="a.py")
        cases = [
            ("fatal: not a git repository", "not a git repository"),
            ("fatal: no such path 'a.py' in HEAD", "not tracked"),
            ("fatal: bad revision 'HEAD'", "no commits"),
        ]
        for stderr, expected in cases:
            with patch.object(
                    caffee.subprocess, "run",
                    return_value=subprocess.CompletedProcess(
                        [], 128, stdout="", stderr=stderr)):
                ed._command_blame()
            self.assertIn(expected, ed.status_message)
        with patch.object(caffee.subprocess, "run",
                          side_effect=FileNotFoundError):
            ed._command_blame()
        self.assertIn("git command not found", ed.status_message)

    def test_readonly_navigation_keys_allowed(self):
        # 統合後: 削除系アクションだけ read-only で止め、
        # Home/End はアクションハンドラで移動できること
        import inspect
        src = inspect.getsource(caffee.Editor.main_loop)
        guard = src.split("read_only")[1][:600]
        for token in ("delete", "alt_up", "alt_down"):
            self.assertIn(token, guard)
        handler = inspect.getsource(
            caffee.Editor._handle_editor_key_action)
        self.assertIn('action == "home"', handler)
        self.assertIn('action == "end"', handler)


class TestNewTabConfig(unittest.TestCase):
    def test_new_respects_start_screen_off(self):
        ed = make_editor(["x"], config={"start_screen_mode": False,
                                        "show_splash": True})
        called = []
        ed.run_interactive_start_screen = lambda: called.append(True)
        ed._command_new()
        self.assertEqual(called, [])
        self.assertEqual(len(ed.tabs), 2)

    def test_new_start_screen_on(self):
        ed = make_editor(["x"], config={"start_screen_mode": True,
                                        "show_splash": True})
        called = []
        ed.run_interactive_start_screen = lambda: called.append(True)
        ed.new_tab()
        self.assertEqual(called, [True])


class TestNoChangeModified(unittest.TestCase):
    def test_alt_up_first_line(self):
        ed = make_editor(["a", "b"])
        ed.move_current_line(-1)
        self.assertFalse(ed.modified)
        ed.cursor_y = 1
        ed.move_current_line(1)
        self.assertFalse(ed.modified)
        self.assertEqual(list(ed.buffer.lines), ["a", "b"])

    def test_delete_empty_line_and_toggle_empty(self):
        ed = make_editor([""], filename="a.py")
        ed.delete_line()
        self.assertFalse(ed.modified)
        ed.toggle_comment()
        self.assertFalse(ed.modified)

    def test_empty_selection_cut(self):
        ed = make_editor(["abc"])
        ed.mark_pos = (0, 1)
        ed.cursor_x = 1
        ed.perform_cut()
        self.assertFalse(ed.modified)
        self.assertEqual(list(ed.buffer.lines), ["abc"])
        self.assertIsNone(ed.mark_pos)

    def test_status_not_immediately_expired(self):
        ed = make_editor(["a", "b"])
        ed.set_status("old", timeout=0)
        time.sleep(0.01)
        ed.delete_line()
        self.assertEqual(ed.status_message, "Deleted line.")
        self.assertIsNotNone(ed.status_expire_time)
        import datetime
        self.assertGreater(ed.status_expire_time,
                           datetime.datetime.now())

    def test_desired_x_fullwidth(self):
        ed = make_editor(["あいう", "abcdef", "あいう"])
        ed.move_cursor(0, 2, update_desired_x=True)  # 表示列4
        self.assertEqual(ed.desired_x, 4)
        ed.move_cursor(1, ed.desired_x, x_is_display_column=True)
        self.assertEqual(ed.cursor_x, 4)
        ed.move_cursor(2, ed.desired_x, x_is_display_column=True)
        self.assertEqual(ed.cursor_x, 2)

    def test_soft_tab_stop(self):
        ed = make_editor(["ab"])
        ed.cursor_x = 2
        ed.handle_tab_input()
        self.assertEqual(ed.buffer.lines[0], "ab  ")
        self.assertEqual(ed.cursor_x, 4)
        ed.handle_tab_input()
        self.assertEqual(ed.buffer.lines[0], "ab      ")
        self.assertEqual(ed.cursor_x, 8)

    def test_auto_indent_not_doubled(self):
        ed = make_editor(["    foo"])
        ed.cursor_x = 2
        ed.handle_enter_input()
        self.assertEqual(list(ed.buffer.lines), ["  ", "    foo"])
        ed2 = make_editor(["    foo"])
        ed2.cursor_x = 7
        ed2.handle_enter_input()
        self.assertEqual(list(ed2.buffer.lines), ["    foo", "    "])

    def test_selection_replaced_by_input(self):
        ed = make_editor(["hello world"])
        ed.mark_pos = (0, 0)
        ed.cursor_x = 5
        ed.insert_char_input("X")
        self.assertEqual(ed.buffer.lines[0], "X world")
        self.assertIsNone(ed.mark_pos)

    def test_selection_replaced_by_enter_and_paste(self):
        ed = make_editor(["hello world"])
        ed.mark_pos = (0, 6)
        ed.cursor_x = 11
        ed.handle_enter_input()
        self.assertEqual(list(ed.buffer.lines), ["hello ", ""])
        ed2 = make_editor(["hello world"])
        ed2.mark_pos = (0, 0)
        ed2.cursor_x = 5
        ed2.clipboard = ["bye"]
        ed2.perform_paste()
        self.assertEqual(ed2.buffer.lines[0], "bye world")

    def test_backup_name_collision(self):
        a = unique_backup_name("/a/b_c.txt", "20260101000000000000")
        b = unique_backup_name("/a_b/c.txt", "20260101000000000000")
        self.assertNotEqual(a, b)
        c = unique_backup_name("/a/b_c.txt", "20260101000000000000",
                               existing={a})
        self.assertNotEqual(a, c)


class TestSmallTerminalFooter(ColorPairPatch):
    def test_footer_capped(self):
        ed = make_editor(["x"])
        ed.height, ed.width = 8, 40
        ed.draw_ui()
        self.assertLessEqual(ed.menu_height, 3)
        for y, _x, _t in ed.stdscr.drawn:
            self.assertTrue(0 <= y < 8)


class TestLowPriority(ColorPairPatch):
    def test_tetris_clockwise(self):
        game = TetrisGame()
        game.piece = "T"
        game.cells = [(-1, 0), (0, 0), (1, 0), (0, 1)]
        game.x, game.y = 4, 5
        self.assertTrue(game.rotate())
        # 東向きの腕 (1,0) が南 (0,1) へ: 時計回り
        self.assertIn((0, 1), game.cells)
        self.assertIn((-1, 0), game.cells)

    def test_tetris_uppercase_and_resize(self):
        ed = make_editor(["x"])
        # 大きい→小さい→大きい、最後に Q で終了
        sizes = [(30, 80), (30, 80), (10, 30), (30, 80), (30, 80)]
        keys = [ord("H"), ord("L"), ord("Q")]
        scr = FakeStdscr(30, 80, keys=keys)
        orig_getmaxyx = scr.getmaxyx

        def getmaxyx():
            if sizes:
                scr.height, scr.width = sizes.pop(0)
            return scr.height, scr.width
        scr.getmaxyx = getmaxyx
        ed.stdscr = scr
        ed._command_tetris()  # ハング/クラッシュしない

    def test_branch_is_file_based(self):
        with tempfile.TemporaryDirectory() as d:
            repo = os.path.join(d, "repo")
            os.makedirs(repo)
            subprocess.run(["git", "init", "-q", "-b", "feature-x", repo],
                           check=True)
            subprocess.run(["git", "-C", repo, "config", "user.email",
                            "t@example.invalid"], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.name", "t"],
                           check=True)
            path = os.path.join(repo, "a.txt")
            open(path, "w").close()
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-qm", "init"],
                           check=True)
            ed = make_editor(["x"], filename=path)
            self.assertEqual(ed._get_git_branch(), "feature-x")
            outside = os.path.join(d, "outside.txt")
            self.assertIsNone(ed._get_git_branch(outside))

    def test_breadcrumb_symbol(self):
        lines = ["def outer():", "    def inner():", "        pass",
                 "    x = 1", "y = 2"]
        self.assertEqual(find_current_symbol(lines, 2), "inner")
        self.assertEqual(find_current_symbol(lines, 3), "outer")
        self.assertIsNone(find_current_symbol(lines, 4))
        self.assertEqual(
            find_current_symbol(["async def f():", "    pass"], 1), "f")
        self.assertEqual(
            find_current_symbol(["const f = () => {", "  return 1"], 1),
            "f")
        self.assertEqual(
            find_current_symbol(["# Title", "text"], 1), "Title")

    def test_home_prefix(self):
        self.assertEqual(shorten_home_path("/home/user2/a", "/home/user"),
                         "/home/user2/a")
        self.assertEqual(shorten_home_path("/home/user/a", "/home/user"),
                         "~/a")

    def test_language_display(self):
        js = caffee.DEFAULT_SYNTAX_RULES["javascript"]
        self.assertEqual(syntax_display_name("a.json", js), "JSON")
        mk = caffee.DEFAULT_SYNTAX_RULES["makefile"]
        self.assertEqual(syntax_display_name("Makefile", mk), "Make")
        self.assertEqual(syntax_display_name("x.mk", mk), "Make")
        ed = make_editor(["{}"], filename="a.json")
        self.assertTrue(ed.current_syntax_rules.get("no_comments"))

    def test_emoji_zwj_width(self):
        self.assertEqual(get_string_display_width("👨‍👩‍👧"), 2)
        self.assertEqual(get_string_display_width("👍🏽"), 2)
        self.assertEqual(get_string_display_width("🇯🇵"), 2)
        self.assertEqual(get_string_display_width("❤️"), 2)
        self.assertEqual(slice_to_width("a👨‍👩‍👧b", 3), "a👨‍👩‍👧")
        self.assertEqual(truncate_to_width("👨‍👩‍👧abc", 3),
                         "👨‍👩‍👧…")
        self.assertEqual(visible_tail("abc👨‍👩‍👧", 3), "…👨‍👩‍👧")


if __name__ == "__main__":
    unittest.main()
