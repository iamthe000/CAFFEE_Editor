"""画面分割・カーソル行強調・現在の関数表示のテスト。"""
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
from caffee_draw import find_current_symbol, split_pane_rects
from caffee_state import sanitize_config


class FakeScr:
    def __init__(self, height=24, width=80):
        self.height, self.width = height, width
        self.drawn = []

    def getmaxyx(self):
        return self.height, self.width

    def addstr(self, y, x, text, attr=0):
        self.drawn.append((y, x, text, attr))

    insstr = addstr

    def erase(self):
        pass

    def refresh(self):
        pass


def make_editor(lines=("hello",), filename=None, config=None,
                width=80, height=24):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    if config:
        ed.config.update(config)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    rules = ed.detect_syntax(filename) if filename else None
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), filename,
                                rules, None)]
    ed.active_tab_idx = 0
    ed.height, ed.width = height, width
    ed.menu_height = ed.status_height = 1
    ed.header_height = ed.tab_bar_height = 1
    ed.show_explorer = ed.show_terminal = False
    ed.explorer_width, ed.terminal_height = 50, 7
    ed.active_pane = "editor"
    ed.split_enabled = False
    ed.split_active_pane = 0
    ed._split_tabs = [None, None]
    ed._split_views = [None, None]
    ed.status_message = ""
    ed.status_expire_time = None
    ed.clipboard = []
    ed.vim_mode = False
    ed.vim_state = "insert"
    ed.vim_last_key = None
    ed.vim_clipboard_type = "char"
    ed.stdscr = FakeScr(height, width)
    ed.should_exit = False
    ed.terminal = None
    ed.explorer = None
    ed.plugin_key_bindings = {}
    ed.git_branch = None
    ed._git_branch_cache = {}
    tmp = tempfile.mkdtemp()
    ed._recent_path = os.path.join(tmp, "recent.json")
    ed._session_path = os.path.join(tmp, "session.json")
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._pending_notices = []
    ed._last_session_save = time.time()
    ed._sys_clip = None
    ed._set_system_clipboard = lambda text: setattr(ed, "_sys_clip", text)
    ed._get_system_clipboard = lambda: ed._sys_clip
    ed.commands = ed._build_commands()
    return ed


def add_tab(ed, lines, filename):
    tab = caffee.EditorTab(caffee.Buffer(list(lines)), filename,
                           ed.detect_syntax(filename), None)
    ed.tabs.append(tab)
    return tab


def draw(ed):
    with mock.patch.object(curses, "color_pair",
                           side_effect=lambda n: n * 1000):
        ed.draw_ui()
        ed.draw_content()
    return ed.stdscr.drawn


class TestSplitPaneRects(unittest.TestCase):
    def test_two_panes_with_separator(self):
        rects = split_pane_rects((3, 0, 19, 80))
        self.assertEqual(rects, [(3, 0, 19, 39), (3, 40, 19, 40)])

    def test_too_narrow_or_short_is_none(self):
        self.assertIsNone(split_pane_rects((0, 0, 19, 40)))
        self.assertIsNone(split_pane_rects((0, 0, 2, 80)))
        self.assertIsNotNone(split_pane_rects((0, 0, 3, 41)))


class TestSplitCommands(unittest.TestCase):
    def test_vsplit_shows_next_tab_and_focuses_right(self):
        ed = make_editor(["aaa"], "/tmp/a.py")
        add_tab(ed, ["bbb"], "/tmp/b.py")
        ed._command_vsplit()
        self.assertTrue(ed.split_enabled)
        self.assertEqual(ed.split_active_pane, 1)
        self.assertEqual(ed.active_tab_idx, 1)
        self.assertEqual([t.filename for t in ed._split_tabs],
                         ["/tmp/a.py", "/tmp/b.py"])
        # アクティブペインの本文矩形は右ペイン内 (タイトル行の下)
        y, x, h, w = ed.get_edit_rect()
        self.assertEqual((x, w), (40, 40))
        self.assertEqual(y, ed._get_edit_area_rect()[0] + 1)

    def test_same_buffer_both_panes_independent_cursor(self):
        ed = make_editor(["one", "two", "three"], "/tmp/a.py")
        ed.move_cursor(0, 1)
        ed._command_vsplit()
        self.assertIs(ed._split_tabs[0], ed._split_tabs[1])
        ed.move_cursor(2, 3)
        ed.buffer.lines[2] = "three!"
        self.assertTrue(ed.switch_split_pane())
        self.assertEqual((ed.cursor_y, ed.cursor_x), (0, 1))
        self.assertEqual(ed.buffer.lines[2], "three!")
        ed.move_cursor(1, 2)
        self.assertTrue(ed.switch_split_pane())
        self.assertEqual((ed.cursor_y, ed.cursor_x), (2, 3))

    def test_vsplit_tab_number_and_invalid(self):
        ed = make_editor(["aaa"], "/tmp/a.py")
        add_tab(ed, ["bbb"], "/tmp/b.py")
        add_tab(ed, ["ccc"], "/tmp/c.py")
        ed._command_vsplit("3")
        self.assertEqual(ed.active_tab_idx, 2)
        ed._command_vsplit("9")
        self.assertIn("no tab 9", ed.status_message)
        self.assertEqual(ed.active_tab_idx, 2)

    def test_vsplit_file_with_spaces(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "my file.py")
            with open(path, "w") as f:
                f.write("x = 1\n")
            ed = make_editor(["aaa"], "/tmp/a.py")
            ed.execute_command(f"vsplit {path}")
            self.assertTrue(ed.split_enabled)
            self.assertEqual(ed.filename, path)
            self.assertEqual(ed._split_tabs[0].filename, "/tmp/a.py")

    def test_vsplit_again_switches_and_loads_other_pane(self):
        ed = make_editor(["aaa"], "/tmp/a.py")
        add_tab(ed, ["bbb"], "/tmp/b.py")
        add_tab(ed, ["ccc"], "/tmp/c.py")
        ed._command_vsplit()
        self.assertEqual(ed.split_active_pane, 1)
        ed._command_vsplit()  # 引数なしはペイン移動
        self.assertEqual(ed.split_active_pane, 0)
        self.assertEqual(ed.active_tab_idx, 0)
        ed._command_vsplit("3")  # 反対ペインへ読み込んで移動
        self.assertEqual(ed.split_active_pane, 1)
        self.assertEqual(ed.active_tab_idx, 2)
        self.assertEqual(ed._split_tabs[0].filename, "/tmp/a.py")

    def test_splitclose_and_only_keep_tabs(self):
        ed = make_editor(["aaa"], "/tmp/a.py")
        add_tab(ed, ["bbb"], "/tmp/b.py")
        ed._command_vsplit()
        ed._command_splitclose()  # 右を閉じて左が残る
        self.assertFalse(ed.split_enabled)
        self.assertEqual(ed.active_tab_idx, 0)
        self.assertEqual(len(ed.tabs), 2)
        ed._command_vsplit()
        ed._command_only()  # アクティブ (右) だけ残る
        self.assertFalse(ed.split_enabled)
        self.assertEqual(ed.active_tab_idx, 1)
        self.assertEqual(len(ed.tabs), 2)

    def test_pane_command_and_keys(self):
        ed = make_editor(["aaa"], "/tmp/a.py")
        add_tab(ed, ["bbb"], "/tmp/b.py")
        ed._command_vsplit()
        ed._command_pane("left")
        self.assertEqual(ed.split_active_pane, 0)
        ed._command_pane("up")
        self.assertIn("Usage: pane", ed.status_message)
        # Ctrl+\ と F6 はペイン移動、検索中・ターミナルでは効かない
        self.assertEqual(ed._global_shortcut_action(28), "split_pane")
        self.assertEqual(
            ed._global_shortcut_action(curses.KEY_F6), "split_pane")
        ed.search_mode = True
        self.assertIsNone(ed._global_shortcut_action(28))
        ed.search_mode = False
        ed.active_pane = "terminal"
        self.assertIsNone(ed._global_shortcut_action(28))
        ed.active_pane = "editor"
        ed._dispatch_alt_key("|")
        self.assertEqual(ed.split_active_pane, 1)

    def test_switch_without_split_hints(self):
        ed = make_editor(["aaa"], "/tmp/a.py")
        self.assertFalse(ed.switch_split_pane())
        self.assertIn(":vsplit", ed.status_message)


class TestSplitLayout(unittest.TestCase):
    def test_narrow_terminal_falls_back_and_recovers(self):
        ed = make_editor(["aaa"], "/tmp/a.py", width=40)
        add_tab(ed, ["bbb"], "/tmp/b.py")
        ed._command_vsplit()
        self.assertTrue(ed.split_enabled)
        self.assertIsNone(ed._split_pane_rects())
        self.assertEqual(ed.get_edit_rect(), ed._get_edit_area_rect())
        self.assertIn("too narrow", ed.status_message)
        ed.width = 80
        self.assertIsNotNone(ed._split_pane_rects())

    def test_explorer_shrinks_to_keep_split(self):
        ed = make_editor(["aaa"], "/tmp/a.py", width=80)
        add_tab(ed, ["bbb"], "/tmp/b.py")
        ed.show_explorer = True
        ed._command_vsplit()
        rects = ed._split_pane_rects()
        self.assertIsNotNone(rects)
        _ey, ex, _eh, ew = ed.get_explorer_rect()
        area = ed._get_edit_area_rect()
        self.assertLessEqual(area[1] + area[3], ex)
        self.assertLessEqual(ex + ew, 80)
        self.assertGreaterEqual(rects[0][3], 20)
        self.assertGreaterEqual(rects[1][3], 20)

    def test_vertical_tabs_minimap_terminal_search(self):
        ed = make_editor(["aaa"], "/tmp/a.py", width=120, height=30,
                         config={"tab_layout": "vertical",
                                 "show_minimap": True})
        add_tab(ed, ["bbb"], "/tmp/b.py")
        ed.show_terminal = True
        ed._command_vsplit()
        rects = ed._split_pane_rects()
        self.assertIsNotNone(rects)
        area = ed._get_edit_area_rect()
        # 垂直タブ列の右から始まり、ミニマップの左で終わる
        self.assertEqual(area[1], ed._vertical_tab_width())
        self.assertLessEqual(area[1] + area[3],
                             120 - ed._minimap_width())
        # ターミナルは編集領域の下
        ty, _tx, th, _tw = ed.get_terminal_rect()
        self.assertGreaterEqual(ty, area[0] + area[2])
        self.assertGreater(th, 0)
        # 検索UIを開いても分割は残り、領域が縮むだけ
        ed.search_mode = True
        self.assertIsNotNone(ed._split_pane_rects())
        self.assertLess(ed._get_edit_area_rect()[2], area[2])

    def test_fullscreen_pane_hides_split(self):
        ed = make_editor(["aaa"], "/tmp/a.py")
        add_tab(ed, ["bbb"], "/tmp/b.py")
        ed._command_vsplit()
        ed.active_pane = "full_screen_explorer"
        self.assertIsNone(ed._split_pane_rects())
        ed.active_pane = "editor"
        self.assertIsNotNone(ed._split_pane_rects())


class TestSplitDraw(unittest.TestCase):
    def test_titles_separator_and_both_contents(self):
        ed = make_editor(["left body"], "/tmp/a.py")
        add_tab(ed, ["right body"], "/tmp/b.py")
        ed._command_vsplit()
        drawn = draw(ed)
        texts = [t for _y, _x, t, _a in drawn]
        self.assertTrue(any("○ L 1:a.py" in t for t in texts))
        self.assertTrue(any("● R 2:b.py" in t for t in texts))
        self.assertTrue(any("left body" in t for t in texts))
        self.assertTrue(any("right body" in t for t in texts))
        self.assertTrue(any(t == "│" for t in texts))
        # ヘッダーにもアクティブペインが出る
        self.assertTrue(any("[EDT R]" in t for t in texts))

    def test_inactive_cursor_block(self):
        ed = make_editor(["left body"], "/tmp/a.py")
        add_tab(ed, ["right body"], "/tmp/b.py")
        ed.move_cursor(0, 2)
        ed._command_vsplit()
        drawn = draw(ed)
        blocks = [(y, x, t) for y, x, t, a in drawn
                  if a & curses.A_REVERSE and t == "f"]
        self.assertTrue(blocks)


class TestSplitTabInteractions(unittest.TestCase):
    def test_next_tab_changes_active_pane_only(self):
        ed = make_editor(["aaa"], "/tmp/a.py")
        add_tab(ed, ["bbb"], "/tmp/b.py")
        add_tab(ed, ["ccc"], "/tmp/c.py")
        ed._command_vsplit()  # 左 a / 右 b (アクティブ)
        ed.next_tab()
        self.assertEqual(ed.active_tab_idx, 2)
        self.assertEqual(ed._split_tabs[0].filename, "/tmp/a.py")
        self.assertEqual(ed._split_tabs[1].filename, "/tmp/c.py")

    def test_close_tab_in_split_does_not_break(self):
        ed = make_editor(["aaa"], "/tmp/a.py")
        add_tab(ed, ["bbb"], "/tmp/b.py")
        ed._command_vsplit()
        self.assertFalse(ed.close_current_tab())  # b を閉じる
        self.assertEqual(len(ed.tabs), 1)
        # 非アクティブペインは残ったタブに寄り、描画できる
        drawn = draw(ed)
        self.assertTrue(any("aaa" in t for _y, _x, t, _a in drawn))

    def test_save_active_pane_tab(self):
        with tempfile.TemporaryDirectory() as d:
            path_a = os.path.join(d, "a.py")
            path_b = os.path.join(d, "b.py")
            for path, body in ((path_a, "a\n"), (path_b, "b\n")):
                with open(path, "w") as f:
                    f.write(body)
            ed = make_editor(["a"], path_a)
            add_tab(ed, ["b"], path_b)
            ed._command_vsplit()
            ed.buffer.lines[0] = "b edited"
            ed.modified = True
            self.assertTrue(ed.save_file())
            with open(path_b) as f:
                self.assertEqual(f.read(), "b edited")
            with open(path_a) as f:
                self.assertEqual(f.read(), "a\n")


class TestCursorLine(unittest.TestCase):
    def _drawn(self, ed):
        drawn = []
        ed.stdscr.addstr = lambda y, x, t, a=0: drawn.append((y, x, t, a))
        ed.safe_addstr = lambda y, x, t, a=0: drawn.append((y, x, t, a))
        with mock.patch.object(curses, "color_pair",
                               side_effect=lambda n: n * 1000):
            ed.draw_content()
        return drawn

    def test_cursor_line_attrs_keep_syntax_foreground(self):
        ed = make_editor(["def foo():", "    return 'x'"], "/tmp/a.py")
        ed.move_cursor(1, 4)
        drawn = self._drawn(ed)
        row = [d for d in drawn if d[0] == 4]
        attrs = {t: a for _y, _x, t, a in row}
        self.assertEqual(attrs["return"], 31000)   # keyword fg + cursor bg
        self.assertEqual(attrs["'x'"], 32000)      # string fg + cursor bg
        self.assertTrue(any(a == 30000 for _y, _x, _t, a in row))
        # カーソル行以外は従来の属性
        other = {t: a for y, _x, t, a in drawn if y == 3}
        self.assertEqual(other["def"], 5000)

    def test_cursor_line_off(self):
        ed = make_editor(["def foo():", "    return 1"], "/tmp/a.py",
                         config={"highlight_cursor_line": False})
        ed.move_cursor(1, 4)
        drawn = self._drawn(ed)
        self.assertFalse(any(a >= 30000 for _y, _x, _t, a in drawn))

    def test_selection_and_search_win_over_cursor_line(self):
        ed = make_editor(["def foo():", "    return 1"], "/tmp/a.py")
        ed.mark_pos = (1, 4)
        ed.move_cursor(1, 10)
        drawn = self._drawn(ed)
        self.assertIn(("return", 4000),
                      [(t, a) for _y, _x, t, a in drawn])
        ed.mark_pos = None
        ed.search_query = "return"
        ed.search_results = [(1, 4, 10)]
        ed.active_search_idx = 0
        drawn = self._drawn(ed)
        self.assertIn(("return", 21000),
                      [(t, a) for _y, _x, t, a in drawn])

    def test_config_defaults_and_sanitize(self):
        self.assertTrue(caffee.DEFAULT_CONFIG["highlight_cursor_line"])
        self.assertTrue(caffee.DEFAULT_CONFIG["show_current_function"])
        self.assertEqual(
            caffee.DEFAULT_CONFIG["colors"]["cursor_line_bg"], "BLUE")
        cfg = sanitize_config({"highlight_cursor_line": False,
                               "show_current_function": "off",
                               "colors": {"cursor_line_bg": "RED"}},
                              caffee.DEFAULT_CONFIG)
        self.assertFalse(cfg["highlight_cursor_line"])
        self.assertFalse(cfg["show_current_function"])
        self.assertEqual(cfg["colors"]["cursor_line_bg"], "RED")
        # 旧 setting.json (新キーなし) でもデフォルトが入る
        cfg = sanitize_config({}, caffee.DEFAULT_CONFIG)
        self.assertTrue(cfg["highlight_cursor_line"])


class TestCurrentFunction(unittest.TestCase):
    def test_languages_generic(self):
        cases = [
            (["async def run():", "    pass"], 1, "run"),
            (["class Foo {", "  async bar(x) {", "    return x",
              "  }", "}"], 2, "bar"),
            (["const run = () => {", "  go()", "}"], 1, "run"),
            (["func (s *Server) Start() {", "  go()", "}"], 1, "Start"),
            (["static int helper(int x)", "{", "  return x;", "}"],
             2, "helper"),
            (["void Foo::bar() {", "  go();", "}"], 1, "bar"),
            (["public class Main {",
              "  private int compute(int x) {", "    return x;",
              "  }", "}"], 2, "compute"),
            (["pub(crate) async fn run() {", "  go().await;", "}"],
             1, "run"),
            (["def self.build", "  new", "end"], 1, "build"),
            (["class Foo {", "  public static function bar() {",
              "    return 1;", "  }", "}"], 2, "bar"),
            (["function M.run()", "  go()", "end"], 1, "run"),
            (["build() {", "  make", "}"], 1, "build"),
            (["function build {", "  make", "}"], 1, "build"),
        ]
        for lines, y, want in cases:
            self.assertEqual(find_current_symbol(lines, y), want, lines)

    def test_languages_via_syntax_pattern(self):
        cases = {
            "python": (["async def run():", "    pass"], 1, "run"),
            "javascript": (["const run = () => {", "}"], 0, "run"),
            "typescript": (["export interface Foo {", "}"], 0, "Foo"),
            "go": (["type Server struct {", "}"], 0, "Server"),
            "c_cpp": (["namespace app {", "}"], 0, "app"),
            "java": (["public class Main {", "  public Main() {",
                      "  }", "}"], 1, "Main"),
            "rust": (["impl Display for Server {", "}"], 0, "Server"),
            "ruby": (["module Foo", "end"], 0, "Foo"),
            "php": (["trait Logs {", "}"], 0, "Logs"),
            "lua": (["local run = function()", "end"], 0, "run"),
            "shell": (["build() {", "}"], 0, "build"),
        }
        for lang, (lines, y, want) in cases.items():
            pattern = caffee.DEFAULT_SYNTAX_RULES[lang]["symbol_pattern"]
            self.assertEqual(find_current_symbol(lines, y, pattern),
                             want, lang)

    def test_outside_function_is_none(self):
        lines = ["def foo():", "    pass", "x = 1"]
        self.assertIsNone(find_current_symbol(lines, 2))
        self.assertIsNone(find_current_symbol(["if (x) {", "  go();",
                                               "}"], 1))

    def test_status_bar_shows_function_without_breadcrumb(self):
        ed = make_editor(["def foo():", "    return 1"], "/tmp/a.py",
                         config={"show_breadcrumb": False})
        ed.move_cursor(1, 4)
        drawn = draw(ed)
        self.assertTrue(any("fn:foo" in t for _y, _x, t, _a in drawn))

    def test_status_bar_function_can_be_turned_off(self):
        ed = make_editor(["def foo():", "    return 1"], "/tmp/a.py",
                         config={"show_current_function": False})
        ed.move_cursor(1, 4)
        drawn = draw(ed)
        self.assertFalse(any("fn:foo" in t for _y, _x, t, _a in drawn))
        # ブレッドクラム側は従来通り出る
        self.assertTrue(any("› foo" in t for _y, _x, t, _a in drawn))


if __name__ == "__main__":
    unittest.main()
