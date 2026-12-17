"""2026-12-16 バグ一掃の回帰テスト。"""
import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_files import (
    fuzzy_score,
    is_safe_child_name,
)
from caffee_state import (
    load_session,
    sanitize_config,
    save_session,
)
from caffee_text import (
    join_content,
    split_content,
)
from caffee_text import char_display_width, display_width_between
from caffee import (
    UndoHistory,
)


class TestUndoHistory(unittest.TestCase):
    def test_single_char_undo_redo(self):
        h = UndoHistory()
        lines = [""]
        h.record(lines, 0, 0)
        lines[0] = "a"
        self.assertEqual(h.undo(lines, 0, 1), ([""], 0, 0))
        self.assertEqual(h.redo([""], 0, 0), (["a"], 0, 1))

    def test_two_chars_step_by_step(self):
        h = UndoHistory()
        lines = [""]
        h.record(lines, 0, 0); lines[0] = "a"
        h.record(lines, 0, 1); lines[0] = "ab"
        self.assertEqual(h.undo(lines, 0, 2)[0], ["a"])
        self.assertEqual(h.undo(["a"], 0, 1)[0], [""])
        self.assertEqual(h.redo([""], 0, 0)[0], ["a"])
        self.assertEqual(h.redo(["a"], 0, 1)[0], ["ab"])

    def test_snapshot_not_shared(self):
        h = UndoHistory()
        lines = ["x"]
        h.record(lines, 0, 1)
        lines[0] = "changed"
        lines.append("extra")
        self.assertEqual(h.undo(lines, 0, 0)[0], ["x"])

    def test_new_edit_clears_redo(self):
        h = UndoHistory()
        h.record([""], 0, 0)
        h.undo(["a"], 0, 1)
        h.record([""], 0, 0)
        self.assertIsNone(h.redo(["b"], 0, 1))


class TestSanitizeConfig(unittest.TestCase):
    defaults = {"tab_width": 4, "vim_mode": False, "name": "x",
                "items": ["a"], "colors": {"bg": "BLACK"}}

    def test_type_mismatch_falls_back(self):
        cfg = sanitize_config(
            {"tab_width": "wide", "vim_mode": "maybe", "name": 3,
             "items": "nope", "colors": "nope"}, self.defaults)
        self.assertEqual(cfg, self.defaults)

    def test_numeric_string_converted(self):
        cfg = sanitize_config({"tab_width": "8"}, self.defaults)
        self.assertEqual(cfg["tab_width"], 8)

    def test_non_dict(self):
        self.assertEqual(sanitize_config([1, 2], self.defaults), self.defaults)
        self.assertEqual(sanitize_config(None, self.defaults), self.defaults)

    def test_defaults_not_mutated(self):
        cfg = sanitize_config({"items": ["b"]}, self.defaults)
        cfg["items"].append("c")
        cfg["colors"]["bg"] = "RED"
        self.assertEqual(self.defaults["items"], ["a"])
        self.assertEqual(self.defaults["colors"]["bg"], "BLACK")


class TestNewlinePreservation(unittest.TestCase):
    def test_crlf_roundtrip(self):
        lines, nl, final = split_content("a\r\nb\r\n")
        self.assertEqual((lines, nl, final), (["a", "b"], "\r\n", True))
        self.assertEqual(join_content(lines, nl, final), "a\r\nb\r\n")

    def test_no_final_newline(self):
        lines, nl, final = split_content("a\nb")
        self.assertEqual(join_content(lines, nl, final), "a\nb")

    def test_empty(self):
        lines, nl, final = split_content("")
        self.assertEqual(join_content(lines, nl, final), "")


class TestMiscPure(unittest.TestCase):
    def test_safe_child_name(self):
        self.assertTrue(is_safe_child_name("foo.txt"))
        self.assertTrue(is_safe_child_name("dir/"))
        self.assertFalse(is_safe_child_name("../x"))
        self.assertFalse(is_safe_child_name("a/b"))
        self.assertFalse(is_safe_child_name("/tmp/x"))
        self.assertFalse(is_safe_child_name(".."))
        self.assertFalse(is_safe_child_name(""))

    def test_fuzzy_unicode_no_crash(self):
        # 'İ'.lower() は2文字になるため素朴な実装だと IndexError
        self.assertIsNotNone(fuzzy_score("i", "İstanbul"))

    def test_display_width(self):
        self.assertEqual(display_width_between("あいう", 0, 3), 6)
        self.assertEqual(char_display_width("\t", 0, 4), 4)
        self.assertEqual(char_display_width("\t", 1, 4), 3)
        self.assertEqual(display_width_between("a\tb", 0, 3, 4), 5)

    def test_session_filters_pseudo_and_remaps(self):
        with tempfile.TemporaryDirectory() as d:
            real = os.path.join(d, "real.txt")
            with open(real, "w") as f:
                f.write("x")
            path = os.path.join(d, "session.json")
            save_session(path, [
                {"filename": "diff://x", "cursor_y": 0, "cursor_x": 0, "scroll_offset": 0},
                {"filename": real, "cursor_y": "bad", "cursor_x": 0, "scroll_offset": 0},
            ], active_idx=1)
            session = load_session(path)
            self.assertEqual(len(session["tabs"]), 1)
            self.assertEqual(session["active_idx"], 0)
            self.assertEqual(session["tabs"][0]["cursor_y"], 0)


def make_bare_editor(lines, filename=None):
    """curses なしで Editor の一部メソッドをテストするための最小構成。"""
    import caffee
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    ed.syntax_rules = {}
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), filename, None, None)]
    ed.active_tab_idx = 0
    ed.height, ed.width = 24, 80
    ed.menu_height = ed.status_height = ed.header_height = ed.tab_bar_height = 1
    ed.show_explorer = ed.show_terminal = False
    ed.explorer_width, ed.terminal_height = 25, 7
    ed.status_message = ""
    ed.status_expire_time = None
    ed.clipboard = []
    ed._recent_path = os.path.join(tempfile.mkdtemp(), "recent.json")
    ed._update_tab_git_status = lambda tab: None
    return ed


class TestEditorUndoModified(unittest.TestCase):
    def test_undo_to_saved_clears_modified(self):
        ed = make_bare_editor([""])
        ed.save_history()          # 編集前
        ed.buffer.lines[0] = "a"
        ed.modified = True
        ed.undo()
        self.assertEqual(ed.buffer.lines, [""])
        self.assertFalse(ed.modified)
        ed.redo()
        self.assertEqual(ed.buffer.lines, ["a"])
        self.assertTrue(ed.modified)

    def test_undo_after_save_marks_modified(self):
        ed = make_bare_editor(["a"])
        ed.save_history()
        ed.buffer.lines[0] = "ab"
        ed.current_tab.saved_lines = ["ab"]   # 保存した状態
        ed.modified = False
        ed.undo()
        self.assertEqual(ed.buffer.lines, ["a"])
        self.assertTrue(ed.modified)


class TestEditorSaveLoad(unittest.TestCase):
    def test_crlf_and_mode_and_symlink_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "real.txt")
            with open(target, "wb") as f:
                f.write(b"a\r\nb\r\n")
            os.chmod(target, 0o755)
            link = os.path.join(d, "link.txt")
            os.symlink(target, link)
            # 既存の .tmp を壊さない
            tmp = link + ".tmp"
            with open(tmp, "w") as f:
                f.write("keep me")

            ed = make_bare_editor(["a", "b"], filename=link)
            ed.current_tab.newline = "\r\n"
            ed.current_tab.final_newline = True
            ed.buffer.lines[0] = "A"
            self.assertTrue(ed.save_file(make_backup=False))

            self.assertTrue(os.path.islink(link))
            with open(target, "rb") as f:
                self.assertEqual(f.read(), b"A\r\nb\r\n")
            self.assertEqual(os.stat(target).st_mode & 0o777, 0o755)
            with open(tmp) as f:
                self.assertEqual(f.read(), "keep me")

    def test_readonly_file_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "ro.txt")
            with open(path, "w") as f:
                f.write("x")
            os.chmod(path, 0o444)
            ed = make_bare_editor(["y"], filename=path)
            self.assertFalse(ed.save_file(make_backup=False))
            with open(path) as f:
                self.assertEqual(f.read(), "x")
            os.chmod(path, 0o644)

    def test_load_binary_and_fifo(self):
        ed = make_bare_editor([""])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bin.dat")
            with open(path, "wb") as f:
                f.write(b"\xff\xfe\x00\x01")
            _lines, err = ed.load_file(path)
            self.assertIsNotNone(err)
            if hasattr(os, "mkfifo"):
                fifo = os.path.join(d, "fifo")
                os.mkfifo(fifo)
                _lines, err = ed.load_file(fifo)
                self.assertIsNotNone(err)


if __name__ == "__main__":
    unittest.main()
