"""エディタ全体を終了する操作 (:quitall / Alt+X) のテスト。"""
import copy
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_state import load_session


class FakeScr:
    def __init__(self, height=24, width=80):
        self.height, self.width = height, width

    def getmaxyx(self):
        return self.height, self.width

    def addstr(self, y, x, text, attr=0):
        pass

    insstr = addstr

    def erase(self):
        pass

    def refresh(self):
        pass


def make_editor(lines=("hello",), filename=None):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    rules = ed.detect_syntax(filename) if filename else None
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), filename,
                                rules, None)]
    ed.active_tab_idx = 0
    ed.height, ed.width = 24, 80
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
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._pending_notices = []
    ed._last_session_save = time.time()
    ed.commands = ed._build_commands()
    return ed


def add_tab(ed, lines, filename, modified=False, pinned=False):
    tab = caffee.EditorTab(caffee.Buffer(list(lines)), filename,
                           ed.detect_syntax(filename), None)
    tab.modified = modified
    tab.pinned = pinned
    ed.tabs.append(tab)
    return tab


def stub_prompts(ed, answers):
    prompts = []
    queue = list(answers)

    def prompt(msg):
        prompts.append(msg)
        return queue.pop(0)

    ed._prompt_for_confirmation = prompt
    return prompts


class TestQuitEditor(unittest.TestCase):
    def test_commands_registered(self):
        ed = make_editor()
        for name in ("quit", "qa", "quitall", "qall", "exit"):
            self.assertEqual(ed.commands[name], ed._command_quit, name)

    def test_quitall_without_unsaved_exits_immediately(self):
        ed = make_editor(["a"], "/tmp/a.py")
        add_tab(ed, ["b"], "/tmp/b.py")
        prompts = stub_prompts(ed, [])
        ed.execute_command("quitall")
        self.assertTrue(ed.should_exit)
        self.assertEqual(ed.tabs, [])
        self.assertEqual(prompts, [])
        # 閉じたタブは次回起動時に蘇らない
        self.assertIsNone(load_session(ed._session_path))

    def test_unsaved_save_all_and_quit(self):
        with tempfile.TemporaryDirectory() as d:
            pa = os.path.join(d, "a.txt")
            pb = os.path.join(d, "b.txt")
            for path in (pa, pb):
                with open(path, "w") as f:
                    f.write("old\n")
            ed = make_editor(["new a"], pa)
            ed.tabs[0].modified = True
            add_tab(ed, ["new b"], pb, modified=True)
            prompts = stub_prompts(ed, [True])
            self.assertTrue(ed.quit_editor())
            self.assertTrue(ed.should_exit)
            self.assertIn("2 unsaved", prompts[0])
            with open(pa) as f:
                self.assertEqual(f.read(), "new a")
            with open(pb) as f:
                self.assertEqual(f.read(), "new b")

    def test_unsaved_discard_and_quit(self):
        with tempfile.TemporaryDirectory() as d:
            pa = os.path.join(d, "a.txt")
            with open(pa, "w") as f:
                f.write("old\n")
            ed = make_editor(["new"], pa)
            ed.tabs[0].modified = True
            stub_prompts(ed, [False, True])
            self.assertTrue(ed.quit_editor())
            with open(pa) as f:
                self.assertEqual(f.read(), "old\n")

    def test_cancel_keeps_all_tabs(self):
        for answers in ([None], [False, False], [False, None]):
            ed = make_editor(["a"], "/tmp/a.py")
            ed.tabs[0].modified = True
            add_tab(ed, ["b"], "/tmp/b.py", modified=True)
            stub_prompts(ed, answers)
            self.assertFalse(ed.quit_editor(), answers)
            self.assertFalse(ed.should_exit)
            self.assertEqual(len(ed.tabs), 2)

    def test_save_failure_keeps_editor_open(self):
        ed = make_editor(["a"], "/tmp/a.py")
        add_tab(ed, ["memo"], None, modified=True)
        stub_prompts(ed, [True])
        ed._prompt_for_input = lambda prompt: None  # 無名タブの保存を中止
        self.assertFalse(ed.quit_editor())
        self.assertFalse(ed.should_exit)
        self.assertEqual(len(ed.tabs), 2)
        self.assertEqual(ed.active_tab_idx, 0)  # 元のタブに戻る

    def test_pinned_only_asks_confirmation(self):
        ed = make_editor(["a"], "/tmp/a.py")
        ed.tabs[0].pinned = True
        prompts = stub_prompts(ed, [False])
        self.assertFalse(ed.quit_editor())
        self.assertIn("1 pinned", prompts[0])
        self.assertEqual(len(ed.tabs), 1)
        stub_prompts(ed, [True])
        self.assertTrue(ed.quit_editor())
        self.assertTrue(ed.should_exit)

    def test_pinned_and_unsaved_mentioned_together(self):
        ed = make_editor(["a"], "/tmp/a.py")
        ed.tabs[0].modified = True
        ed.tabs[0].pinned = True
        prompts = stub_prompts(ed, [None])
        self.assertFalse(ed.quit_editor())
        self.assertIn("1 unsaved", prompts[0])
        self.assertIn("1 pinned", prompts[0])

    def test_extra_args_rejected(self):
        ed = make_editor()
        ed.execute_command("quitall now")
        self.assertFalse(ed.should_exit)
        self.assertIn("Usage: quit", ed.status_message)

    def test_alt_x_quits_editor(self):
        ed = make_editor(["a"], "/tmp/a.py")
        add_tab(ed, ["b"], "/tmp/b.py")
        self.assertTrue(ed._dispatch_alt_key("x"))
        self.assertTrue(ed.should_exit)

    def test_alt_x_in_terminal_goes_to_terminal(self):
        ed = make_editor(["a"], "/tmp/a.py")
        ed.active_pane = "terminal"
        sent = []
        ed._terminal_write = sent.append
        self.assertTrue(ed._dispatch_alt_key("x"))
        self.assertFalse(ed.should_exit)
        self.assertEqual(sent, ["\x1bx"])


if __name__ == "__main__":
    unittest.main()
