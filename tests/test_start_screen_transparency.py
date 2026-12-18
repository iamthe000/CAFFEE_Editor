"""スタート画面の背景透過まわりの回帰テスト。

透過端末では、背景色付きペアで空白を描くとその部分だけ
黒矩形になる。スタート画面は背景が端末デフォルト (-1) の
専用ペア 29 で描くこと。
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


class FakeScr:
    def __init__(self, height=24, width=80):
        self.height, self.width = height, width
        self.drawn = []

    def getmaxyx(self):
        return self.height, self.width

    def addstr(self, y, x, text, attr=0):
        self.drawn.append((y, x, text, attr))

    insstr = addstr

    def clear(self):
        pass

    def refresh(self):
        pass


def make_editor():
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    # 行番号の背景が黒でもスタート画面は透過することの確認用
    ed.config["colors"]["linenum_bg"] = "BLACK"
    ed.height, ed.width = 24, 80
    ed.stdscr = FakeScr()
    ed.start_time = time.time()
    ed.status_message = ""
    ed.draw_tab_bar = lambda: None
    tmp = tempfile.mkdtemp()
    ed._recent_path = os.path.join(tmp, "recent.json")
    ed._session_path = os.path.join(tmp, "session.json")
    return ed


class TestStartScreenTransparency(unittest.TestCase):
    def test_pair29_background_is_terminal_default(self):
        ed = make_editor()
        pairs = {}
        with mock.patch.object(curses, "has_colors", return_value=True), \
                mock.patch.object(curses, "start_color"), \
                mock.patch.object(curses, "use_default_colors"), \
                mock.patch.object(
                    curses, "init_pair",
                    side_effect=lambda n, fg, bg: pairs.update({n: (fg, bg)})):
            ed.init_colors()
        # 行番号ペアは設定通り黒背景、スタート画面ペアはデフォルト背景
        self.assertEqual(pairs[3][1], curses.COLOR_BLACK)
        self.assertEqual(pairs[29][1], -1)
        self.assertEqual(pairs[29][0], pairs[3][0])

    def test_start_screen_draws_with_pair29(self):
        ed = make_editor()
        used_pairs = []
        with mock.patch.object(
                curses, "color_pair",
                side_effect=lambda n: used_pairs.append(n) or 0):
            ed.show_start_screen(duration_ms=None, interactive=True)
        self.assertTrue(ed.stdscr.drawn)
        self.assertTrue(used_pairs)
        self.assertEqual(set(used_pairs), {29})


if __name__ == "__main__":
    unittest.main()
