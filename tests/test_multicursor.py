"""マルチカーソル / 矩形選択のテスト (純粋ロジック + エディタ統合)。"""
import copy
import curses
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_multicursor import (
    add_cursor_vertical, delete_backward, delete_forward,
    insert_texts, make_cursor, move_cursors, rect_cursors,
    select_next_occurrence, selection_texts)


class FakeScr:
    def getmaxyx(self):
        return 24, 80

    def addstr(self, y, x, text, attr=0):
        pass

    insstr = addstr

    def erase(self):
        pass

    def refresh(self):
        pass

    def timeout(self, _ms):
        pass

    def nodelay(self, _flag):
        pass

    def move(self, y, x):
        pass


def make_editor(lines, filename=None):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    ed.tabs = [caffee.EditorTab(
        caffee.Buffer(list(lines)), filename, None, None)]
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
    ed.vim_clipboard_type = "char"
    ed.stdscr = FakeScr()
    ed.should_exit = False
    ed.terminal = None
    ed.explorer = None
    ed.plugin_key_bindings = {}
    ed.git_branch = None
    ed._git_branch_cache = {}
    ed._session_restore_pending = False
    ed._sys_clip = None
    ed._set_system_clipboard = \
        lambda text: setattr(ed, "_sys_clip", text)
    ed._get_system_clipboard = lambda: ed._sys_clip
    ed._macro_recording = False
    ed._macro_ops = []
    return ed


class EditorTestCase(unittest.TestCase):
    def setUp(self):
        orig = curses.color_pair
        curses.color_pair = lambda n: 0
        self.addCleanup(setattr, curses, "color_pair", orig)


class TestPureLogic(unittest.TestCase):
    def test_next_occurrence_selects_word_then_adds(self):
        lines = ["foo bar foo", "x foo y"]
        cursors, primary, target = select_next_occurrence(
            lines, [make_cursor(0, 1)])
        self.assertEqual(target, "foo")
        self.assertEqual(len(cursors), 1)
        cursors, primary, _ = select_next_occurrence(
            lines, cursors, primary)
        self.assertEqual(len(cursors), 2)
        cursors, primary, _ = select_next_occurrence(
            lines, cursors, primary)
        self.assertEqual(len(cursors), 3)
        # これ以上無い
        cursors2, _p, _t = select_next_occurrence(
            lines, cursors, primary)
        self.assertEqual(len(cursors2), 3)

    def test_next_occurrence_whole_word(self):
        lines = ["foo foobar foo"]
        cursors, primary, _ = select_next_occurrence(
            lines, [make_cursor(0, 0)])
        cursors, primary, _ = select_next_occurrence(
            lines, cursors, primary)
        self.assertEqual(cursors[primary][1], 14)

    def test_insert_replaces_all_selections(self):
        lines = ["foo bar foo"]
        cursors = [make_cursor(0, 3, anchor=(0, 0)),
                   make_cursor(0, 11, anchor=(0, 8))]
        new_lines, new_cursors, _ = insert_texts(
            lines, cursors, "baz")
        self.assertEqual(new_lines, ["baz bar baz"])
        self.assertEqual(
            [(c[0], c[1]) for c in new_cursors], [(0, 3), (0, 11)])

    def test_insert_multiline_texts_per_cursor(self):
        lines = ["a", "b"]
        cursors = [make_cursor(0, 1), make_cursor(1, 1)]
        new_lines, new_cursors, _ = insert_texts(
            lines, cursors, ["x\ny", "z"])
        self.assertEqual(new_lines, ["ax", "y", "bz"])
        self.assertEqual(
            [(c[0], c[1]) for c in new_cursors], [(1, 1), (2, 2)])

    def test_delete_backward_merges_lines(self):
        lines = ["ab", "cd", "ef"]
        cursors = [make_cursor(1, 0), make_cursor(2, 0)]
        new_lines, new_cursors, _ = delete_backward(lines, cursors)
        self.assertEqual(new_lines, ["abcdef"])
        self.assertEqual(len(new_cursors), 2)

    def test_delete_forward_at_line_end(self):
        lines = ["ab", "cd"]
        cursors = [make_cursor(0, 2), make_cursor(1, 2)]
        new_lines, _c, _p = delete_forward(lines, cursors)
        self.assertEqual(new_lines, ["abcd"])

    def test_add_cursor_vertical_fullwidth_column(self):
        lines = ["あいう", "abcdef"]
        cursors, _p, added = add_cursor_vertical(
            lines, [make_cursor(0, 2)], 0, 1)
        self.assertTrue(added)
        # 表示列4 = 'e' の前
        self.assertEqual((cursors[1][0], cursors[1][1]), (1, 4))

    def test_add_cursor_vertical_at_edge(self):
        lines = ["a"]
        _c, _p, added = add_cursor_vertical(
            lines, [make_cursor(0, 0)], 0, -1)
        self.assertFalse(added)

    def test_move_shift_extends_selection(self):
        lines = ["abcd", "efgh"]
        cursors = [make_cursor(0, 1), make_cursor(1, 1)]
        moved, _p = move_cursors(lines, cursors, "shift_right")
        self.assertEqual(selection_texts(lines, moved), ["b", "f"])

    def test_move_left_collapses_selection(self):
        lines = ["abcd"]
        cursors = [make_cursor(0, 3, anchor=(0, 1))]
        moved, _p = move_cursors(lines, cursors, "left")
        self.assertEqual((moved[0][0], moved[0][1]), (0, 1))
        self.assertIsNone(moved[0][2])

    def test_rect_short_line_pads_on_insert(self):
        lines = ["abcdef", "ab", "abcdef"]
        cursors, primary = rect_cursors(lines, 0, 4, 2, 4)
        new_lines, _c, _p = insert_texts(lines, cursors, "X")
        self.assertEqual(new_lines[0], "abcdXef")
        self.assertEqual(new_lines[1], "ab  X")
        self.assertEqual(new_lines[2], "abcdXef")

    def test_rect_replace_range(self):
        lines = ["abcdef", "abcdef"]
        cursors, _p = rect_cursors(lines, 0, 1, 1, 3)
        self.assertEqual(selection_texts(lines, cursors),
                         ["bc", "bc"])
        new_lines, _c, _p = insert_texts(lines, cursors, "Z")
        self.assertEqual(new_lines, ["aZdef", "aZdef"])

    def test_rect_fullwidth_columns(self):
        lines = ["あいうえお", "abcdefghi"]
        cursors, _p = rect_cursors(lines, 0, 2, 1, 4)
        self.assertEqual(selection_texts(lines, cursors),
                         ["い", "cd"])


class TestEditorIntegration(EditorTestCase):
    def test_add_below_and_type_undo_once(self):
        ed = make_editor(["aaa", "bbb", "ccc"])
        ed.move_cursor(0, 1, update_desired_x=True)
        ed._multi_add_vertical(1)
        ed._multi_add_vertical(1)
        self.assertEqual(len(ed.current_tab.multi_cursors), 2)
        ed.insert_char_input("X")
        self.assertEqual(list(ed.buffer.lines),
                         ["aXaa", "bXbb", "cXcc"])
        ed.undo()
        self.assertEqual(list(ed.buffer.lines),
                         ["aaa", "bbb", "ccc"])
        self.assertFalse(ed._multi_active())
        ed.redo()
        self.assertEqual(list(ed.buffer.lines),
                         ["aXaa", "bXbb", "cXcc"])

    def test_next_occurrence_and_replace(self):
        ed = make_editor(["foo = foo + 1"])
        ed.move_cursor(0, 0, update_desired_x=True)
        ed._multi_next_occurrence()
        ed._multi_next_occurrence()
        for ch in "bar":
            ed.insert_char_input(ch)
        self.assertEqual(list(ed.buffer.lines), ["bar = bar + 1"])

    def test_rect_selection_type_and_esc(self):
        ed = make_editor(["abcdef", "ab", "abcdef"])
        ed.move_cursor(0, 2, update_desired_x=True)
        ed._toggle_rect_selection()
        ed._multi_move("down")
        ed._multi_move("down")
        ed._multi_move("right")
        ed.insert_char_input("X")
        self.assertEqual(list(ed.buffer.lines),
                         ["abXdef", "abX", "abXdef"])
        self.assertTrue(ed._multi_active())
        ed._clear_multicursor()
        self.assertFalse(ed._multi_active())

    def test_backspace_and_enter(self):
        ed = make_editor(["ab", "cd"])
        ed.move_cursor(0, 2, update_desired_x=True)
        ed._multi_add_vertical(1)
        ed._multi_backspace()
        self.assertEqual(list(ed.buffer.lines), ["a", "c"])
        ed.handle_enter_input()
        self.assertEqual(list(ed.buffer.lines),
                         ["a", "", "c", ""])

    def test_copy_cut_paste_distribution(self):
        ed = make_editor(["one", "two", "three"])
        ed.move_cursor(0, 0, update_desired_x=True)
        ed._toggle_rect_selection()
        ed._multi_move("down")
        ed._multi_move("down")
        ed._multi_move("right")
        ed._multi_move("right")
        ed._multi_move("right")
        ed.perform_copy()
        self.assertEqual(ed._sys_clip, "one\ntwo\nthr")
        ed.perform_cut()
        self.assertEqual(list(ed.buffer.lines), ["", "", "ee"])
        ed.perform_paste()
        self.assertEqual(list(ed.buffer.lines),
                         ["one", "two", "three"])

    def test_paste_whole_text_each_cursor(self):
        ed = make_editor(["a", "b"])
        ed.move_cursor(0, 1, update_desired_x=True)
        ed._multi_add_vertical(1)
        ed._sys_clip = "XY"
        ed.perform_paste()
        self.assertEqual(list(ed.buffer.lines), ["aXY", "bXY"])

    def test_tab_switch_keeps_cursors_separate(self):
        ed = make_editor(["aaa", "bbb"])
        ed.move_cursor(0, 1, update_desired_x=True)
        ed._multi_add_vertical(1)
        ed.tabs.append(caffee.EditorTab(
            caffee.Buffer(["zzz"]), None, None, None))
        ed._activate_tab(1)
        self.assertFalse(ed._multi_active())
        ed.insert_char_input("X")
        self.assertEqual(list(ed.buffer.lines), ["Xzzz"])
        ed._activate_tab(0)
        self.assertTrue(ed._multi_active())
        self.assertEqual(list(ed.buffer.lines), ["aaa", "bbb"])

    def test_shift_arrow_select_and_delete(self):
        ed = make_editor(["abcd", "efgh"])
        ed.move_cursor(0, 0, update_desired_x=True)
        ed._multi_add_vertical(1)
        ed._handle_editor_key_action("shift_right")
        ed._handle_editor_key_action("shift_right")
        ed._multi_backspace()
        self.assertEqual(list(ed.buffer.lines), ["cd", "gh"])

    def test_bracket_auto_close(self):
        ed = make_editor(["a", "b"])
        ed.move_cursor(0, 1, update_desired_x=True)
        ed._multi_add_vertical(1)
        ed.insert_char_input("(")
        self.assertEqual(list(ed.buffer.lines), ["a()", "b()"])
        ed.insert_char_input(")")
        self.assertEqual(list(ed.buffer.lines), ["a()", "b()"])
        self.assertEqual(ed.cursor_x, 3)


if __name__ == "__main__":
    unittest.main()
