"""スニペットのミラー・入れ子デフォルトの回帰テスト。"""
import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_snippets import expand_snippet_detailed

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


class TestNestedDefaults(unittest.TestCase):
    def test_double_nested_default(self):
        lines, groups = expand_snippet_detailed("${1:${2:${3:x}}}")
        self.assertEqual(lines, ["x"])
        self.assertEqual(groups[0]["text"], "x")

    def test_nested_default_in_text(self):
        lines, _groups = expand_snippet_detailed(
            "${1:a ${2:${3:b}} c}")
        self.assertEqual(lines, ["a b c"])

    def test_variable_and_transform_left_literal(self):
        lines, _groups = expand_snippet_detailed(
            "$TM_FILENAME ${TM_FILENAME} ${1/foo/bar/}")
        self.assertEqual(
            lines, ["$TM_FILENAME ${TM_FILENAME} ${1/foo/bar/}"])


class TestAdjacentEmptyMirrors(unittest.TestCase):
    def test_continued_typing(self):
        ed = make_editor(["x"])
        ed.config["snippets"] = {"common": {"mm": "$1$1 $0"}}
        ed.cursor_y = 0
        ed.cursor_x = 1
        self.assertTrue(ed._expand_snippet_at_cursor("mm"))
        self.assertTrue(ed._snippet_handle_char("a"))
        self.assertEqual(ed.buffer.lines, ["xaa "])
        self.assertTrue(ed._snippet_handle_char("b"))
        self.assertEqual(ed.buffer.lines, ["xabab "])
        positions = ed._snippet_current["positions"]
        self.assertEqual(positions, [[0, 1, 2], [0, 3, 2]])


if __name__ == "__main__":
    unittest.main()
