""":openall の上限・確認件数とコマンド補完の回帰テスト。"""
import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_files import canonical_path, collect_openall_candidates


def make_editor(lines=None):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    ed.tabs = [caffee.EditorTab(
        caffee.Buffer(list(lines or [""])), None, None, None)]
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


class TestOpenallLimits(unittest.TestCase):
    def test_excluded_files_do_not_count_toward_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(3):
                with open(os.path.join(tmp, f"bin{i}.dat"), "wb") as f:
                    f.write(b"\x00x")
            with open(os.path.join(tmp, "a.txt"), "w") as f:
                f.write("hi")
            candidates, skipped, error = collect_openall_candidates(
                tmp, max_files=2)
            self.assertIsNone(error)
            self.assertEqual(len(candidates), 1)
            self.assertEqual(skipped, 3)

    def test_already_open_excluded_from_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name in ("a.txt", "b.txt"):
                path = os.path.join(tmp, name)
                with open(path, "w") as f:
                    f.write("hi")
                paths.append(path)
            candidates, skipped, error = collect_openall_candidates(
                tmp, max_files=1,
                exclude_paths={canonical_path(paths[0])})
            self.assertIsNone(error)
            self.assertEqual([c[0] for c in candidates], [paths[1]])
            self.assertEqual(skipped, 1)

    def test_confirm_count_is_actual(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(55):
                with open(os.path.join(tmp, f"bin{i}.dat"), "wb") as f:
                    f.write(b"\x00")
            with open(os.path.join(tmp, "a.txt"), "w") as f:
                f.write("hi")
            ed = make_editor()
            prompts = []
            ed._prompt_for_confirmation = \
                lambda msg: prompts.append(msg) or False
            ed._record_recent_files = lambda paths: None
            ed._update_tabs_git_status = lambda tabs: None
            self.assertTrue(ed._open_all_in_directory(tmp))
            self.assertEqual(prompts, [])


class TestCommandCompletion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_cwd = os.getcwd()
        os.chdir(self.tmp.name)
        for name in ("node_modules", ".hidden", "src", "sub"):
            os.mkdir(os.path.join(self.tmp.name, name))
        with open(os.path.join(self.tmp.name, "src", "inner.py"),
                  "w") as f:
            f.write("x\n")
        try:
            os.symlink("src", os.path.join(self.tmp.name, "linkdir"))
        except (OSError, NotImplementedError):
            pass
        self.ed = make_editor()

    def tearDown(self):
        os.chdir(self.old_cwd)
        self.tmp.cleanup()

    def test_openall_rejects_excluded_candidates(self):
        _buf, hint, _state = self.ed._complete_command("openall ", None)
        self.assertNotIn("node_modules", hint)
        self.assertNotIn("linkdir", hint)
        self.assertNotIn(".hidden", hint)
        buf, hint, _state = self.ed._complete_command(
            "openall .h", None)
        self.assertEqual(buf, "openall .h")
        self.assertEqual(hint, "")

    def test_openall_after_dashdash(self):
        for buffer in ("openall -- ", "openall -- s",
                       "openall -r -- "):
            _buf, hint, _state = self.ed._complete_command(buffer, None)
            self.assertIn("src/", hint, buffer)
        buf, hint, _state = self.ed._complete_command("openall --", None)
        self.assertEqual(buf, "openall --")
        self.assertIn("--recursive", hint)

    def test_cycle_then_descend_for_file_commands(self):
        buf, state = "open s", None
        buf, _hint, state = self.ed._complete_command(buf, state)
        buf, _hint, state = self.ed._complete_command(buf, state)
        self.assertEqual(buf, "open src/")
        buf, _hint, state = self.ed._complete_command(buf, state)
        self.assertEqual(buf, "open src/inner.py ")

    def test_openall_cycle_does_not_descend(self):
        buf, state = "openall s", None
        buf, _hint, state = self.ed._complete_command(buf, state)
        buf, _hint, state = self.ed._complete_command(buf, state)
        self.assertEqual(buf, "openall src/")
        buf, _hint, state = self.ed._complete_command(buf, state)
        self.assertEqual(buf, "openall sub/")


if __name__ == "__main__":
    unittest.main()
