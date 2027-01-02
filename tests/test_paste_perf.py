"""長いペーストの高速化 (スライス挿入 / burst coalescing) の回帰テスト。

ブラケットペースト読み取り、大きな挿入の正確さと undo 1回、
キューに溜まった本文入力のまとめ挿入と通常タイピングの
切り分け、ガード (検索/他ペイン/Vim/read-only/スニペット/
候補/キーバインド)、マルチカーソル分配、CRLF 正規化、
マクロ記録の再生可能性を確認する。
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
    def __init__(self, keys=()):
        self.keys = list(keys)
        self.index = 0

    def getmaxyx(self):
        return 24, 80

    def addstr(self, y, x, text, attr=0):
        pass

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

    def get_wch(self):
        if self.index >= len(self.keys):
            raise curses.error("no input")
        key = self.keys[self.index]
        self.index += 1
        return key


def make_editor(lines=("",), config=None):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    if config:
        ed.config.update(config)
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
    ed.search_mode = False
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
    ed._custom_keybindings = {}
    ed.git_branch = None
    ed._git_branch_cache = {}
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
    ed._set_system_clipboard = \
        lambda text: setattr(ed, "_sys_clip", text)
    ed._get_system_clipboard = lambda: ed._sys_clip
    ed._macro_recording = False
    ed._macro_ops = []
    ed._macro_replaying = False
    return ed


class TestBracketedPasteRead(unittest.TestCase):
    def test_complete_with_terminator_like_content(self):
        ed = make_editor(["x"])
        text = "a~b\x1b[20\x1b[201x~c\r\nd\re"
        ed.stdscr = FakeScr(list(text + "\x1b[201~"))
        self.assertEqual(ed._read_bracketed_paste_text(), text)

    def test_large_paste_read_exact(self):
        ed = make_editor(["x"])
        text = "\n".join(f"line {i} abcdef" for i in range(5000))
        ed.stdscr = FakeScr(list(text + "\x1b[201~"))
        self.assertEqual(ed._read_bracketed_paste_text(), text)

    def test_timeout_discards_partial(self):
        ed = make_editor(["x"])
        ed._paste_timeout_sec = 0.05
        ed.stdscr = FakeScr(list("partial\x1b[20"))
        self.assertEqual(ed._read_bracketed_paste_text(), "")


class TestLargeInsert(unittest.TestCase):
    def test_insert_text_at_cursor_large_and_undo_once(self):
        original = [f"existing {i}" for i in range(2000)]
        ed = make_editor(original)
        ed.move_cursor(1000, 0, update_desired_x=True)
        text = "\n".join(f"pasted {i}" for i in range(5000))
        ed._insert_text_at_cursor(text)
        lines = list(ed.buffer.lines)
        self.assertEqual(len(lines), 2000 + 4999)
        self.assertEqual(lines[1000], "pasted 0")
        self.assertEqual(lines[1000 + 4999],
                         "pasted 4999existing 1000")
        self.assertEqual(lines[1000 + 5000], "existing 1001")
        self.assertEqual((ed.cursor_y, ed.cursor_x),
                         (1000 + 4999, len("pasted 4999")))
        ed.undo()
        self.assertEqual(list(ed.buffer.lines), original)
        ed.redo()
        self.assertEqual(list(ed.buffer.lines), lines)

    def test_perform_paste_large_and_undo_once(self):
        ed = make_editor(["head", "tail"])
        ed.move_cursor(0, 4, update_desired_x=True)
        ed.clipboard = [f"clip {i}" for i in range(3000)]
        ed.perform_paste()
        lines = list(ed.buffer.lines)
        self.assertEqual(len(lines), 2 + 2999)
        self.assertEqual(lines[0], "headclip 0")
        self.assertEqual(lines[2999], "clip 2999")
        self.assertEqual(lines[3000], "tail")
        ed.undo()
        self.assertEqual(list(ed.buffer.lines), ["head", "tail"])

    def test_insert_text_replaces_selection(self):
        ed = make_editor(["abcdef", "ghijkl"])
        ed.mark_pos = (0, 2)
        ed.move_cursor(1, 3, update_desired_x=True)
        ed.insert_text("X\nY\nZ")
        self.assertEqual(list(ed.buffer.lines),
                         ["abX", "Y", "Zjkl"])
        ed.undo()
        self.assertEqual(list(ed.buffer.lines),
                         ["abcdef", "ghijkl"])

    def test_crlf_normalized_on_bracketed_paste(self):
        ed = make_editor([""])
        ed._handle_bracketed_paste("a\r\nb\rc\nd")
        self.assertEqual(list(ed.buffer.lines),
                         ["a", "b", "c", "d"])

    def test_line_endings_synced_crlf(self):
        ed = make_editor(["one", "two"])
        ed.buffer.line_endings = ["\r\n", "\r\n"]
        ed.move_cursor(0, 3, update_desired_x=True)
        ed._insert_text_at_cursor("X\nY\nZ")
        self.assertEqual(list(ed.buffer.lines),
                         ["oneX", "Y", "Z", "two"])
        self.assertEqual(list(ed.buffer.line_endings),
                         ["\r\n", "\r\n", "\r\n", "\r\n"])

    def test_line_endings_mixed_preserved(self):
        # 混在改行: 先頭行は元の改行を保ち、追加行はそれに揃う
        # (従来の行ごと insert ループと同じ結果)
        ed = make_editor(["a", "b", "c"])
        ed.buffer.line_endings = ["\r\n", "\n", "\r\n"]
        ed.move_cursor(1, 1, update_desired_x=True)
        ed.clipboard = ["X", "Y"]
        ed.perform_paste()
        self.assertEqual(list(ed.buffer.lines),
                         ["a", "bX", "Y", "c"])
        self.assertEqual(list(ed.buffer.line_endings),
                         ["\r\n", "\n", "\n", "\r\n"])

    def test_line_endings_final_line_without_newline(self):
        ed = make_editor(["one", "two"])
        ed.buffer.line_endings = ["\n", ""]
        ed.move_cursor(1, 3, update_desired_x=True)
        ed._insert_text_at_cursor("X\nY")
        self.assertEqual(list(ed.buffer.lines),
                         ["one", "twoX", "Y"])
        # 内部の区切りには改行が付き、最終行の末尾改行なしは保つ
        self.assertEqual(list(ed.buffer.line_endings),
                         ["\n", "\n", ""])


class TestBurstCoalescing(unittest.TestCase):
    def test_queued_text_inserted_once(self):
        ed = make_editor(["head", "tail"])
        ed.move_cursor(0, 4, update_desired_x=True)
        saves = []
        orig_save = ed.save_history
        ed.save_history = lambda *a, **k: (
            saves.append(1), orig_save(*a, **k))[1]
        updates = []
        orig_update = ed._update_suggestions
        ed._update_suggestions = lambda: (
            updates.append(1), orig_update())[1]
        text = "\n".join(f"burst {i}\txyz" for i in range(1000))
        ed.stdscr = FakeScr(list(text[1:]))
        coalesced, had_queued = ed._try_coalesce_burst(text[0])
        self.assertTrue(coalesced)
        self.assertTrue(had_queued)
        lines = list(ed.buffer.lines)
        self.assertEqual(len(lines), 2 + 999)
        self.assertEqual(lines[0], "headburst 0\txyz")
        self.assertEqual(lines[999], "burst 999\txyz")
        self.assertEqual(lines[1000], "tail")
        # 履歴・補完更新は全体で1回だけ
        self.assertEqual(len(saves), 1)
        self.assertEqual(len(updates), 1)
        ed.undo()
        self.assertEqual(list(ed.buffer.lines), ["head", "tail"])

    def test_normal_typing_not_coalesced(self):
        ed = make_editor([""])
        ed.stdscr = FakeScr([])
        coalesced, had_queued = ed._try_coalesce_burst("(")
        self.assertFalse(coalesced)
        self.assertFalse(had_queued)
        self.assertEqual(list(ed.buffer.lines), [""])
        # 従来経路では括弧の自動クローズが効く
        ed.insert_char_input("(")
        self.assertEqual(list(ed.buffer.lines), ["()"])

    def test_non_text_key_stops_and_is_stashed(self):
        ed = make_editor(["ab", "cd"])
        ed.stdscr = FakeScr([curses.KEY_DOWN])
        coalesced, had_queued = ed._try_coalesce_burst("x")
        self.assertFalse(coalesced)
        self.assertTrue(had_queued)
        self.assertEqual(ed._pending_keys, [curses.KEY_DOWN])
        self.assertEqual(list(ed.buffer.lines), ["ab", "cd"])

    def test_burst_stops_before_bound_char(self):
        ed = make_editor([""])
        ed.plugin_key_bindings = {ord("x"): lambda editor: None}
        ed.stdscr = FakeScr(list("bxcd"))
        coalesced, _ = ed._try_coalesce_burst("a")
        self.assertTrue(coalesced)
        self.assertEqual(list(ed.buffer.lines), ["ab"])
        self.assertEqual(ed._pending_keys, ["x"])

    def test_burst_stops_before_custom_keybinding_char(self):
        ed = make_editor([""])
        ed._custom_keybindings = {"save": ("char", "q")}
        ed.stdscr = FakeScr(list("bqcd"))
        coalesced, _ = ed._try_coalesce_burst("a")
        self.assertTrue(coalesced)
        self.assertEqual(list(ed.buffer.lines), ["ab"])
        self.assertEqual(ed._pending_keys, ["q"])

    def test_burst_replaces_selection(self):
        ed = make_editor(["abcdef"])
        ed.mark_pos = (0, 1)
        ed.move_cursor(0, 5, update_desired_x=True)
        ed.stdscr = FakeScr(list("YZ"))
        coalesced, _ = ed._try_coalesce_burst("X")
        self.assertTrue(coalesced)
        self.assertEqual(list(ed.buffer.lines), ["aXYZf"])
        ed.undo()
        self.assertEqual(list(ed.buffer.lines), ["abcdef"])

    def test_guards(self):
        cases = []

        ed = make_editor([""])
        ed.search_mode = True
        cases.append(ed)

        ed = make_editor([""])
        ed.active_pane = "terminal"
        cases.append(ed)

        ed = make_editor([""])
        ed.vim_mode = True
        ed.vim_state = "normal"
        cases.append(ed)

        ed = make_editor([""])
        ed.current_tab.read_only = True
        cases.append(ed)

        ed = make_editor([""])
        ed._snippet_current = {"positions": [(0, 0, 0)], "text": ""}
        cases.append(ed)

        for ed in cases:
            ed.stdscr = FakeScr(list("bc"))
            coalesced, _ = ed._try_coalesce_burst("a")
            self.assertFalse(coalesced)
            self.assertEqual(list(ed.buffer.lines), [""])

    def test_suggestion_enter_tab_not_coalesced(self):
        ed = make_editor(["wo"])
        ed.move_cursor(0, 2, update_desired_x=True)
        ed.suggestions = ["word"]
        ed.suggestion_active = True
        ed.stdscr = FakeScr(list("abc"))
        self.assertFalse(ed._try_coalesce_burst("\n")[0])
        self.assertFalse(ed._try_coalesce_burst("\t")[0])
        # 文字 burst は候補表示中でもまとめ、Enter の手前で止まる
        ed.stdscr = FakeScr(["a", "\n", "b"])
        coalesced, _ = ed._try_coalesce_burst("z")
        self.assertTrue(coalesced)
        self.assertEqual(list(ed.buffer.lines), ["woza"])
        self.assertEqual(ed._pending_keys, ["\n"])

    def test_tab_with_selection_not_coalesced(self):
        ed = make_editor(["abc", "def"])
        ed.mark_pos = (0, 0)
        ed.move_cursor(1, 3, update_desired_x=True)
        ed.stdscr = FakeScr(list("xyz"))
        coalesced, _ = ed._try_coalesce_burst("\t")
        self.assertFalse(coalesced)
        self.assertEqual(list(ed.buffer.lines), ["abc", "def"])

    def test_multi_cursor_distribution(self):
        # 行数とカーソル数が合えば1行ずつ配る
        ed = make_editor(["a", "b"])
        ed.move_cursor(0, 1, update_desired_x=True)
        ed._multi_add_vertical(1)
        ed.stdscr = FakeScr(list("\nY"))
        coalesced, _ = ed._try_coalesce_burst("X")
        self.assertTrue(coalesced)
        self.assertEqual(list(ed.buffer.lines), ["aX", "bY"])
        ed.undo()
        self.assertEqual(list(ed.buffer.lines), ["a", "b"])

        # 合わなければ全文を各カーソルへ
        ed = make_editor(["a", "b"])
        ed.move_cursor(0, 1, update_desired_x=True)
        ed._multi_add_vertical(1)
        ed.stdscr = FakeScr(list("\nY\nZ"))
        coalesced, _ = ed._try_coalesce_burst("X")
        self.assertTrue(coalesced)
        self.assertEqual(list(ed.buffer.lines),
                         ["aX", "Y", "Z", "bX", "Y", "Z"])

    def test_macro_record_play_and_save(self):
        ed = make_editor([""])
        ed._macro_recording = True
        ed.stdscr = FakeScr(list('b\nc\td"e\\f'))
        coalesced, _ = ed._try_coalesce_burst("a")
        self.assertTrue(coalesced)
        self.assertEqual(ed._macro_ops,
                         [("text", 'ab\nc\td"e\\f')])
        # 再生できる
        ed2 = make_editor([""])
        ed2._macro_ops = list(ed._macro_ops)
        ed2._command_record("play")
        self.assertEqual(list(ed2.buffer.lines),
                         ["ab", 'c\td"e\\f'])
        # 保存しても1行の INSERT になり、読み戻せる
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(caffee, "get_config_dir",
                                   return_value=tmp):
                ed._command_record("save", "bursttest")
            path = os.path.join(tmp, "macros", "bursttest.caffeine")
            with open(path, encoding="utf-8") as f:
                saved = f.read()
            self.assertEqual(saved.count("\n"), 1)
            self.assertIn('INSERT "ab\\nc\\td\\"e\\\\f"', saved)
            ed3 = make_editor([""])
            ed3.draw_ui = lambda: None
            caffee.MacroManager(ed3).run_file(path)
            self.assertEqual(list(ed3.buffer.lines),
                             ["ab", 'c\td"e\\f'])


class TestBurstInMainLoop(unittest.TestCase):
    def run_loop(self, ed, keys):
        ed.stdscr = FakeScr(keys)
        ed.draw_ui = lambda: None
        ed.draw_content = lambda: None
        ed._draw_bracket_highlight = lambda: None
        ed._draw_minimap = lambda: None
        ed._draw_suggestions = lambda: None
        ed._maybe_show_update_notice = lambda: None
        ed._maybe_show_upgrade_result = lambda: None
        ed._maybe_autosave = lambda: None
        ed._save_session_now = lambda: None
        ed.close_current_tab = lambda: True
        with mock.patch.object(curses, "color_pair", lambda n: 0), \
                mock.patch.object(curses, "curs_set", lambda n: 0):
            ed.main_loop()

    def test_paste_like_input_coalesced_in_main_loop(self):
        ed = make_editor([""])
        saves = []
        orig_save = ed.save_history
        ed.save_history = lambda *a, **k: (
            saves.append(1), orig_save(*a, **k))[1]
        text = "\n".join(f"line {i}" for i in range(500))
        self.run_loop(ed, list(text) + [caffee.CTRL_X])
        self.assertEqual(list(ed.buffer.lines),
                         text.split("\n"))
        self.assertEqual(len(saves), 1)
        ed.undo()
        self.assertEqual(list(ed.buffer.lines), [""])


if __name__ == "__main__":
    unittest.main()
