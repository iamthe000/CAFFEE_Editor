"""左側の垂直タブ (tab_layout: vertical) のテスト。"""
import copy
import curses
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_draw import layout_vertical_tabs, truncate_tab_label
from caffee_state import sanitize_config
from caffee_text import get_string_display_width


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


def make_tab(name, modified=False, pinned=False, git_status=None):
    return SimpleNamespace(
        filename=name, modified=modified, pinned=pinned,
        git_status=git_status)


def make_editor(width=80, height=24, config=None, tabs=None, active=0):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    if config:
        ed.config.update(config)
    ed.height, ed.width = height, width
    ed.stdscr = FakeScr(height, width)
    ed.tabs = tabs if tabs is not None else [make_tab("/tmp/a.py")]
    ed.active_tab_idx = active
    ed.active_pane = "editor"
    ed.show_explorer = False
    ed.show_terminal = False
    ed.explorer_width = 50
    ed.terminal_height = 7
    ed.status_height = 1
    ed.menu_height = 1
    ed.search_mode = False
    return ed


class TestLayoutVerticalTabs(unittest.TestCase):
    def test_active_always_visible(self):
        indices, offset = layout_vertical_tabs(30, 10, 25, 0)
        self.assertIn(25, indices)
        self.assertEqual(offset, 16)
        indices, offset = layout_vertical_tabs(30, 10, 2, offset)
        self.assertIn(2, indices)
        self.assertEqual(offset, 2)

    def test_fewer_tabs_than_height(self):
        indices, offset = layout_vertical_tabs(3, 10, 1, 5)
        self.assertEqual(indices, [0, 1, 2])
        self.assertEqual(offset, 0)

    def test_empty(self):
        self.assertEqual(layout_vertical_tabs(0, 10, 0), ([], 0))
        self.assertEqual(layout_vertical_tabs(5, 0, 0), ([], 0))

    def test_truncate_keeps_modified_mark(self):
        text = truncate_tab_label(" 1:" + "a" * 40 + "* ", 19)
        self.assertLessEqual(get_string_display_width(text), 19)
        self.assertIn("*", text)
        self.assertIn("…", text)

    def test_truncate_short_label_unchanged(self):
        self.assertEqual(truncate_tab_label(" 1:a.py ", 19), " 1:a.py ")


class TestVerticalTabWidth(unittest.TestCase):
    def test_horizontal_is_zero(self):
        ed = make_editor()
        self.assertEqual(ed._vertical_tab_width(), 0)
        self.assertEqual(ed._chrome_heights()[0], 1)
        self.assertEqual(ed.get_edit_rect()[1], 0)

    def test_vertical_width_and_edit_rect(self):
        ed = make_editor(config={"tab_layout": "vertical"})
        self.assertEqual(ed._vertical_tab_width(), 20)
        self.assertEqual(ed._chrome_heights()[0], 0)
        y, x, h, w = ed.get_edit_rect()
        self.assertEqual(x, 20)
        self.assertEqual(x + w, 80)

    def test_width_capped_at_third(self):
        ed = make_editor(width=60, config={
            "tab_layout": "vertical", "vertical_tab_width": 40})
        self.assertEqual(ed._vertical_tab_width(), 20)

    def test_narrow_terminal_falls_back_to_horizontal(self):
        ed = make_editor(width=27, config={"tab_layout": "vertical"})
        self.assertEqual(ed._vertical_tab_width(), 0)
        self.assertEqual(ed._chrome_heights()[0], 1)

    def test_fullscreen_pane_falls_back(self):
        ed = make_editor(config={"tab_layout": "vertical"})
        ed.active_pane = "full_screen_explorer"
        self.assertEqual(ed._vertical_tab_width(), 0)

    def test_minimap_and_explorer_do_not_overlap(self):
        ed = make_editor(config={
            "tab_layout": "vertical", "show_minimap": True,
            "minimap_width": 12})
        ed.show_explorer = True
        _y, x, _h, w = ed.get_edit_rect()
        _ey, ex, _eh, ew = ed.get_explorer_rect()
        self.assertEqual(x, 20)
        self.assertLessEqual(x + w, ex)
        self.assertLessEqual(ex + ew, 80 - 12)

    def test_terminal_starts_after_tab_column(self):
        ed = make_editor(config={"tab_layout": "vertical"})
        ed.show_terminal = True
        _y, x, _h, w = ed.get_terminal_rect()
        self.assertEqual(x, 20)
        self.assertEqual(x + w, 80)


class TestDrawVerticalTabs(unittest.TestCase):
    def test_draws_labels_with_marks_and_separator(self):
        tabs = [make_tab("/tmp/alpha.py"),
                make_tab("/tmp/beta.py", modified=True, pinned=True),
                make_tab(None, git_status="M")]
        ed = make_editor(config={"tab_layout": "vertical"},
                         tabs=tabs, active=1)
        with mock.patch.object(curses, "color_pair",
                               side_effect=lambda n: n):
            ed.draw_vertical_tabs()
        texts = {(y, x): t for y, x, t, _a in ed.stdscr.drawn}
        top = sum(ed._chrome_heights())
        self.assertIn("1:alpha.py", texts[(top, 0)])
        self.assertIn("[P]beta.py*", texts[(top + 1, 0)])
        self.assertIn("untitled~", texts[(top + 2, 0)])
        self.assertEqual(texts[(top, 19)], "│")
        # アクティブタブだけ色ペア14
        attrs = {(y, x): a for y, x, _t, a in ed.stdscr.drawn}
        self.assertEqual(attrs[(top + 1, 0)], 14)
        self.assertEqual(attrs[(top, 0)], 15)

    def test_many_tabs_scroll_to_active(self):
        tabs = [make_tab(f"/tmp/f{i}.py") for i in range(40)]
        ed = make_editor(config={"tab_layout": "vertical"},
                         tabs=tabs, active=39)
        with mock.patch.object(curses, "color_pair",
                               side_effect=lambda n: n):
            ed.draw_vertical_tabs()
        joined = " ".join(t for _y, _x, t, _a in ed.stdscr.drawn)
        self.assertIn("40:f39.py", joined)


class TestTabLayoutConfig(unittest.TestCase):
    def test_sanitize_accepts_vertical_rejects_unknown(self):
        cfg = sanitize_config({"tab_layout": "vertical",
                               "vertical_tab_width": 100},
                              caffee.DEFAULT_CONFIG)
        self.assertEqual(cfg["tab_layout"], "vertical")
        self.assertEqual(cfg["vertical_tab_width"], 40)
        cfg = sanitize_config({"tab_layout": "diagonal"},
                              caffee.DEFAULT_CONFIG)
        self.assertEqual(cfg["tab_layout"], "horizontal")

    def test_command_toggles_and_persists(self):
        ed = make_editor()
        saved = {}
        ed._update_and_save_user_config = saved.update
        ed.set_status = lambda *a, **k: None
        ed._ensure_cursor_visible = lambda: None
        ed._command_tablayout()
        self.assertEqual(ed.config["tab_layout"], "vertical")
        self.assertEqual(saved, {"tab_layout": "vertical"})
        ed._command_tablayout("horizontal")
        self.assertEqual(ed.config["tab_layout"], "horizontal")
        ed._command_tablayout("diagonal")
        self.assertEqual(ed.config["tab_layout"], "horizontal")


if __name__ == "__main__":
    unittest.main()
