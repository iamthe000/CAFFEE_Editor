"""2.14 領域B バグ修正の回帰テスト。

:openall 上限/確認順/一括更新、:restore 重複排除、保存
(バックアップ警告/stem/saveas別表記/空挿入/ハードリンク/混在改行)、
realpath 同一判定、ファイラー、設定、スタート画面。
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
from caffee_files import (
    backup_stem,
    collect_openall_candidates,
    collect_openall_files,
    parse_openall_command,
    unique_backup_name,
)
from caffee_state import (
    add_recent_files,
    load_recent_files,
    load_session,
    save_session,
)
from caffee_text import join_content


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

    def addch(self, y, x, ch, attr=0):
        self.drawn.append((y, x, ch))

    def attron(self, attr):
        pass

    attroff = attron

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


def make_editor(lines, filename=None, config=None):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    if config:
        ed.config.update(config)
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
    ed.emoji_icons = dict(caffee.EMOJI_ICONS)
    ed.nerd_font_icons = dict(caffee.NERD_FONT_ICONS)
    tmp = tempfile.mkdtemp()
    ed._recent_path = os.path.join(tmp, "recent.json")
    ed._session_path = os.path.join(tmp, "session.json")
    ed._search_history_path = os.path.join(tmp, "search.json")
    ed._search_history = []
    ed._search_history_meta = []
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._last_session_save = 0.0
    ed._pending_update_version = None
    ed._pending_upgrade_result = None
    ed._pending_notices = []
    ed._last_autosave = time.time()
    ed._update_tab_git_status = lambda tab: None
    ed._prompt_for_confirmation = lambda msg: True
    ed._set_system_clipboard = lambda text: None
    ed._get_system_clipboard = lambda: None
    ed.commands = {"openall": ed._command_openall,
                   "open": ed._command_open}
    return ed


def write(path, data="x\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(data, bytes) else "w"
    with open(path, mode) as f:
        f.write(data)
    return path


class TestOpenallParse(unittest.TestCase):
    def test_quoted_flag_is_directory(self):
        options, error = parse_openall_command('"-r"')
        self.assertIsNone(error)
        self.assertEqual(options, {"directory": "-r", "recursive": False})
        options, _ = parse_openall_command('"--"')
        self.assertEqual(options["directory"], "--")

    def test_apostrophe_directory(self):
        options, error = parse_openall_command("it's")
        self.assertIsNone(error)
        self.assertEqual(options["directory"], "it's")
        options, error = parse_openall_command("-r it's a dir")
        self.assertIsNone(error)
        self.assertTrue(options["recursive"])
        self.assertEqual(options["directory"], "it's a dir")

    def test_flag_completion(self):
        ed = make_editor(["x"])
        buffer, hint, state = ed._complete_command("openall -", None)
        self.assertEqual(buffer, "openall -")
        self.assertIn("-r", hint)
        self.assertIn("--recursive", hint)
        buffer, _hint, _state = ed._complete_command("openall -r", None)
        self.assertEqual(buffer, "openall -r ")


class TestOpenallLimits(unittest.TestCase):
    def test_candidate_caps_stop_collection(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(10):
                write(os.path.join(d, f"f{i}.txt"), "x" * 100)
            candidates, _skipped, error = collect_openall_candidates(
                d, max_files=3)
            self.assertIsNotNone(error)
            self.assertLessEqual(len(candidates), 3)
            candidates, _skipped, error = collect_openall_candidates(
                d, max_total_size=250)
            self.assertIsNotNone(error)
            self.assertLessEqual(
                sum(size for _p, size in candidates), 250)
            files, _skipped = collect_openall_files(d, max_files=3)
            self.assertEqual(files, [])  # 部分的には開かない

    def test_confirm_before_reading_content(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(60):
                write(os.path.join(d, f"f{i:02d}.txt"))
            ed = make_editor(["x"], filename=os.path.join(d, "z.txt"))
            read_calls = []
            orig_ok = caffee.openall_file_ok

            def counting_ok(path):
                read_calls.append(path)
                return orig_ok(path)

            asked = []

            def confirm(msg):
                asked.append((msg, len(read_calls)))
                return False

            ed._prompt_for_confirmation = confirm
            with patch.object(caffee, "openall_file_ok", counting_ok):
                self.assertFalse(ed._open_all_in_directory(d))
            self.assertEqual(len(asked), 1)
            self.assertEqual(asked[0][1], 0)  # 確認時点で未読込
            self.assertEqual(len(ed.tabs), 1)

    def test_bulk_recent_git_once_and_first_active(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.txt", "b.txt", "c.txt"):
                write(os.path.join(d, name))
            write(os.path.join(d, "bin.dat"), b"\x00\x01")
            ed = make_editor(["x"], filename=os.path.join(d, "z.txt"))
            recent_calls = []
            git_calls = []
            orig_recent = caffee.add_recent_files

            def counting_recent(path, names):
                recent_calls.append(list(names))
                return orig_recent(path, names)

            ed._update_tabs_git_status = (
                lambda tabs: git_calls.append(
                    [t.filename for t in tabs]))
            with patch.object(caffee, "add_recent_files",
                              counting_recent):
                self.assertTrue(ed._open_all_in_directory(d))
            self.assertEqual(len(recent_calls), 1)
            self.assertEqual(len(recent_calls[0]), 3)
            self.assertEqual(len(git_calls), 1)
            self.assertEqual(len(git_calls[0]), 3)
            self.assertEqual(os.path.basename(ed.filename), "a.txt")
            self.assertIn("Opened 3 files (1 skipped)",
                          ed.status_message)
            recent = load_recent_files(ed._recent_path)
            self.assertEqual(
                [os.path.basename(p) for p in recent],
                ["a.txt", "b.txt", "c.txt"])

    def test_excluded_and_symlink_root_refused(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, ".git", "config"))
            write(os.path.join(d, "real", "a.txt"))
            try:
                os.symlink(os.path.join(d, "real"),
                           os.path.join(d, "linkdir"))
            except OSError:
                self.skipTest("symlink not available")
            ed = make_editor([""])
            self.assertFalse(ed._open_all_in_directory(
                os.path.join(d, ".git")))
            self.assertIn("excluded", ed.status_message)
            self.assertFalse(ed._open_all_in_directory(
                os.path.join(d, "linkdir")))
            self.assertIn("symlink", ed.status_message)
            self.assertEqual(len(ed.tabs), 1)


class TestRestoreDedupe(unittest.TestCase):
    def test_pinned_unnamed_not_multiplied(self):
        with tempfile.TemporaryDirectory() as d:
            ed = make_editor([""])
            ed._session_path = os.path.join(d, "s.json")
            save_session(ed._session_path, [
                {"filename": None, "pinned": True,
                 "lines": ["memo"], "cursor_y": 0, "cursor_x": 2}], 0)
            self.assertTrue(ed._restore_session())
            self.assertTrue(ed._restore_session())
            self.assertTrue(ed._restore_session())
            self.assertEqual(len(ed.tabs), 1)
            self.assertEqual(ed.active_tab_idx, 0)

    def test_pinned_unnamed_different_cursor_kept(self):
        with tempfile.TemporaryDirectory() as d:
            ed = make_editor([""])
            ed._session_path = os.path.join(d, "s.json")
            save_session(ed._session_path, [
                {"filename": None, "pinned": True,
                 "lines": ["memo"], "cursor_y": 0, "cursor_x": 2}], 0)
            ed._restore_session()
            ed.tabs[0].cursor_x = 0  # カーソルが違えば別タブとして復元
            ed._restore_session()
            self.assertEqual(len(ed.tabs), 2)


class TestSave(unittest.TestCase):
    def test_backup_warning_visible_with_saved(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "f.txt"), "old\n")
            cfg = os.path.join(d, "cfg")
            os.makedirs(cfg)
            write(os.path.join(cfg, "backup"), "not a dir")
            ed = make_editor(["new"], filename=path)
            ed.file_mtime = os.path.getmtime(path)
            with patch.object(caffee, "get_config_dir",
                              lambda: cfg):
                self.assertTrue(ed.save_file())
            self.assertIn("Saved", ed.status_message)
            self.assertIn("Backup warning", ed.status_message)

    def test_backup_stem_path_notation_independent(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "f.txt"))
            cwd = os.getcwd()
            os.chdir(d)
            try:
                stems = {backup_stem(p) for p in
                         ("f.txt", "./f.txt", path)}
                names = {unique_backup_name(p, "T") for p in
                         ("f.txt", "./f.txt", path)}
            finally:
                os.chdir(cwd)
            self.assertEqual(len(stems), 1)
            self.assertEqual(len(names), 1)

    def test_saveas_self_alternate_notation_external_change(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "f.txt"), "old\n")
            ed = make_editor(["new"], filename=path)
            ed.config["backup_count"] = 0
            ed.file_mtime = os.path.getmtime(path) - 10
            asked = []
            ed._prompt_for_confirmation = (
                lambda msg: asked.append(msg) or False)
            cwd = os.getcwd()
            os.chdir(d)
            try:
                self.assertFalse(
                    ed.save_file(target_filename="./f.txt"))
            finally:
                os.chdir(cwd)
            self.assertEqual(len(asked), 1)
            self.assertIn("changed on disk", asked[0])
            with open(path) as f:
                self.assertEqual(f.read(), "old\n")

    def test_empty_snippet_and_paste_not_modified(self):
        ed = make_editor(["abc"])
        ed.config["snippets"] = {"common": {"empty": "",
                                            "only0": "$0"}}
        ed.cursor_x = 3
        self.assertTrue(ed._expand_snippet_at_cursor("empty"))
        self.assertFalse(ed.modified)
        self.assertTrue(ed._expand_snippet_at_cursor("only0"))
        self.assertFalse(ed.modified)
        ed.clipboard = [""]
        ed.perform_paste()
        self.assertFalse(ed.modified)
        ed.insert_text("")
        self.assertFalse(ed.modified)
        # 選択範囲がある空貼り付けは削除として変更になる
        ed.mark_pos = (0, 0)
        ed.cursor_x = 2
        ed.perform_paste()
        self.assertTrue(ed.modified)
        self.assertEqual(list(ed.buffer.lines), ["c"])

    def test_hardlink_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "f.txt"), "old\n")
            other = os.path.join(d, "g.txt")
            try:
                os.link(path, other)
            except OSError:
                self.skipTest("hardlink not available")
            ed = make_editor(["new"], filename=path)
            ed.config["backup_count"] = 0
            self.assertTrue(ed.save_file())
            with open(other) as f:
                self.assertEqual(f.read(), "new")
            self.assertEqual(os.stat(path).st_ino,
                             os.stat(other).st_ino)

    def mixed_editor(self):
        ed = make_editor(["a", "b", "c"], filename="x.txt")
        ed.current_tab.newline = "\r\n"
        ed.current_tab.final_newline = True
        ed.current_tab.line_endings = ["\r\n", "\n", "\r\n"]
        return ed

    def joined(self, ed):
        return join_content(ed.buffer.lines, ed.current_tab.newline,
                            ed.current_tab.final_newline,
                            ed.current_tab.line_endings)

    def test_mixed_newline_insert_and_delete(self):
        ed = self.mixed_editor()
        ed.cursor_y, ed.cursor_x = 0, 1
        ed.handle_enter_input()
        self.assertEqual(self.joined(ed), "a\r\n\r\nb\nc\r\n")
        ed = self.mixed_editor()
        ed.cursor_y = 1
        ed.delete_line()
        self.assertEqual(self.joined(ed), "a\r\nc\r\n")
        # 行結合では結合先 (下の行) の改行が残る
        ed = self.mixed_editor()
        ed.cursor_y, ed.cursor_x = 0, 1
        ed._delete_char_forward()
        self.assertEqual(list(ed.buffer.lines), ["ab", "c"])
        self.assertEqual(self.joined(ed), "ab\nc\r\n")
        # 複製・貼り付けでも後続行の改行がずれない
        ed = self.mixed_editor()
        ed.cursor_y = 0
        ed.duplicate_current_line(1)
        self.assertEqual(self.joined(ed), "a\r\na\r\nb\nc\r\n")
        ed = self.mixed_editor()
        ed.cursor_y, ed.cursor_x = 1, 1
        ed.clipboard = ["X", "Y"]
        ed.perform_paste()
        self.assertEqual(self.joined(ed), "a\r\nbX\nY\nc\r\n")


class TestRealpathDedupe(unittest.TestCase):
    def test_open_symlink_switches_to_existing(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "f.txt"))
            link = os.path.join(d, "link.txt")
            try:
                os.symlink(path, link)
            except OSError:
                self.skipTest("symlink not available")
            ed = make_editor([""], filename=path)
            self.assertTrue(ed._command_open(link))
            self.assertEqual(len(ed.tabs), 1)
            # openall でも既存と重複しない
            self.assertFalse(ed._open_all_in_directory(d))

    def test_session_and_recent_dedupe_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "f.txt"))
            link = os.path.join(d, "link.txt")
            try:
                os.symlink(path, link)
            except OSError:
                self.skipTest("symlink not available")
            sess = os.path.join(d, "s.json")
            save_session(sess, [
                {"filename": path, "cursor_y": 0, "cursor_x": 0},
                {"filename": link, "cursor_y": 0, "cursor_x": 0}], 1)
            loaded = load_session(sess)
            self.assertEqual(len(loaded["tabs"]), 1)
            recent_path = os.path.join(d, "r.json")
            add_recent_files(recent_path, [path])
            recent, ok = add_recent_files(recent_path, [link])
            self.assertTrue(ok)
            self.assertEqual(len(recent), 1)


class TestExplorer(unittest.TestCase):
    def make_explorer(self, d):
        ed = make_editor([""])
        ex = caffee.FileExplorer(ed, d)
        ed.explorer = ex
        ed.active_pane = "explorer"
        return ed, ex

    def select(self, ex, name):
        ex.selected_index = [f["name"] for f in ex.files].index(name)

    def test_search_cancel_keeps_filter(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "a.txt"))
            write(os.path.join(d, "b.txt"))
            ed, ex = self.make_explorer(d)
            ex.set_search_query("a")
            ed._prompt_for_input = lambda *a, **k: None
            ed._process_explorer_input(ord("/"), "/")
            self.assertEqual(ex.search_query, "a")
            ed._prompt_for_input = lambda *a, **k: ""
            ed._process_explorer_input(ord("/"), "/")
            self.assertEqual(ex.search_query, "")

    def test_selection_follows_sort_hidden_search(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.txt", "b.txt", "c.txt", ".hidden"):
                write(os.path.join(d, name))
            _ed, ex = self.make_explorer(d)
            self.select(ex, "a.txt")
            ex.toggle_sort_order()
            self.assertEqual(ex.files[ex.selected_index]["name"],
                             "a.txt")
            ex.toggle_sort_order()
            self.select(ex, "b.txt")
            ex.toggle_hidden()
            self.assertEqual(ex.files[ex.selected_index]["name"],
                             "b.txt")
            ex.set_search_query("b")
            self.assertEqual(ex.files[ex.selected_index]["name"],
                             "b.txt")
            ex.set_search_query("")
            self.assertEqual(ex.files[ex.selected_index]["name"],
                             "b.txt")

    def test_auto_refresh_detects_existing_file_change(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "a.txt"), "x")
            _ed, ex = self.make_explorer(d)
            self.assertFalse(
                ex.maybe_auto_refresh(now=time.time() + 10))
            with open(path, "a") as f:
                f.write("more")
            ex._last_auto_check = 0
            self.assertTrue(
                ex.maybe_auto_refresh(now=time.time() + 10))
            size = [f["size"] for f in ex.files
                    if f["name"] == "a.txt"][0]
            self.assertEqual(size, 5)

    def test_rename_directory_updates_tabs_below(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "sub", "x.txt"))
            ed, ex = self.make_explorer(d)
            ed.tabs.append(caffee.EditorTab(
                caffee.Buffer(["x"]),
                os.path.join(d, "sub", "x.txt"), None, None))
            ex.refresh_list()
            self.select(ex, "sub")
            ed._prompt_for_input = lambda *a, **k: "sub2"
            self.assertIn("Renamed", ex.rename_selected())
            self.assertEqual(ed.tabs[-1].filename,
                             os.path.join(d, "sub2", "x.txt"))

    def test_openall_key_respects_filter_and_dotdot(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.txt", "b.txt", "c.txt"):
                write(os.path.join(d, name))
            ed, ex = self.make_explorer(d)
            ex.set_search_query("a.txt")
            self.select(ex, "a.txt")
            ed._process_explorer_input(ord("A"), "A")
            opened = [os.path.basename(t.filename)
                      for t in ed.tabs if t.filename]
            self.assertEqual(opened, ["a.txt"])
            # ".." では開かない
            ed2, ex2 = self.make_explorer(d)
            ex2.selected_index = 0
            ed2._process_explorer_input(ord("A"), "A")
            self.assertEqual(len(ed2.tabs), 1)
            self.assertIn("Select a directory", ed2.status_message)

    def test_footer_help_has_openall(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "a.txt"))
            _ed, ex = self.make_explorer(d)
            scr = FakeStdscr(24, 120)
            colors = {"ui_border": 0, "header": 0, "dir": 0,
                      "file": 0}
            with patch.object(curses, "color_pair", lambda n: 0):
                ex.draw(scr, 0, 0, 20, 110, colors)
            texts = [t for _y, _x, t in scr.drawn]
            self.assertTrue(any("[A]OpenAll" in t for t in texts),
                            texts)


class TestSettings(unittest.TestCase):
    def test_asset_then_keybinding_edits_current_config(self):
        with tempfile.TemporaryDirectory() as d:
            ed = make_editor([""])
            ed.settings_manager = caffee.SettingsManager(ed.config)
            ed.keybinding_settings_manager = \
                caffee.KeybindingSettingsManager(ed)
            with patch.object(caffee, "get_config_dir", lambda: d), \
                    patch.object(curses, "color_pair", lambda n: 0):
                ed._apply_setting_asset({"tab_width": 2}, "test")
                self.assertIs(
                    ed.keybinding_settings_manager.config, ed.config)
                # キーバインディングを切り替えると保存に反映される
                kb = ed.keybinding_settings_manager
                kb.refresh_list()
                target = kb.items[0]["id"]
                was = target in ed.config["displayed_keybindings"]
                kb.selected_index = 0
                kb.toggle_current()
                self.assertEqual(
                    target in ed.config["displayed_keybindings"],
                    not was)
                ed.settings_manager.config = ed.config
                msg = ed.settings_manager.save_settings()
                self.assertIn("saved", msg)
                import json
                with open(os.path.join(d, "setting.json")) as f:
                    saved = json.load(f)
                self.assertEqual(
                    target in saved.get("displayed_keybindings", []),
                    not was)

    def test_session_restore_edit_cursor_at_end(self):
        sm = caffee.SettingsManager(
            {"session_restore": True, "backup_subdir": "backup"})
        sm.selected_index = [i["key"] for i in sm.items].index(
            "session_restore")
        sm.edit_cursor = 1
        sm.start_edit(make_editor([""]))
        self.assertEqual(sm.edit_buffer, "manual")
        self.assertEqual(sm.edit_cursor, len("manual"))

    def test_japanese_string_edit_and_paste(self):
        sm = caffee.SettingsManager({"backup_subdir": "backup"})
        sm.selected_index = 0
        sm.start_edit(make_editor([""]))
        sm.edit_buffer = ""
        sm.edit_cursor = 0
        for ch in "日本語パス":
            sm.handle_edit_input(ord(ch))
        self.assertEqual(sm.edit_buffer, "日本語パス")
        sm.insert_edit_text("貼り付け")
        self.assertEqual(sm.edit_buffer, "日本語パス貼り付け")

    def test_nerd_font_esc_does_not_change_or_save(self):
        for answers in ([None], [False, None]):
            ed = make_editor([""])
            ed.config["nerd_font_check_done"] = False
            ed.config["explorer_icon_theme"] = "nerd_font"
            it = iter(answers)
            ed._prompt_for_confirmation = lambda msg: next(it)
            saved = []
            ed._update_and_save_user_config = (
                lambda updates: saved.append(updates))
            ed._check_nerd_font_support()
            self.assertEqual(ed.config["explorer_icon_theme"],
                             "nerd_font")
            self.assertEqual(saved, [])

    def test_confirmation_esc_is_none_n_is_false(self):
        ed = make_editor([""])
        del ed.__dict__["_prompt_for_confirmation"]  # 実物を使う
        ed.draw_ui = lambda: None
        keys = iter(["\x1b"])
        ed._get_wch = lambda: next(keys)
        ed._read_escape_sequence = lambda **k: ("esc", None)
        self.assertIsNone(ed._prompt_for_confirmation("Sure? (y/n)"))
        keys = iter(["n"])
        ed._get_wch = lambda: next(keys)
        self.assertFalse(ed._prompt_for_confirmation("Sure? (y/n)"))

    def test_session_save_failure_notified_and_retried(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "f.txt"))
            ed = make_editor(["x"], filename=path)
            blocker = write(os.path.join(d, "blocker"))
            ed._session_path = os.path.join(blocker, "s.json")
            ed._save_session_now()
            self.assertTrue(any("Could not save session" in n
                                for n in ed._pending_notices))
            # 障害を取り除くと、内容が同じでも再試行して保存される
            os.remove(blocker)
            ed._save_session_now()
            self.assertTrue(os.path.exists(ed._session_path))

    def test_recent_save_failure_notified(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "f.txt"))
            ed = make_editor(["x"], filename=path)
            blocker = write(os.path.join(d, "blocker"))
            ed._recent_path = os.path.join(blocker, "r.json")
            ed._record_recent_files([path])
            self.assertTrue(any("recent" in n
                                for n in ed._pending_notices))

    def test_check_updates_toggle_immediate(self):
        ed = make_editor([""])
        started = []
        ed._start_update_check = lambda: started.append(True)
        ed._command_set("check_updates", "false")
        self.assertEqual(started, [])
        ed._pending_update_version = "9.9.9"
        ed._maybe_show_update_notice()
        self.assertIsNone(ed._pending_update_version)
        self.assertNotIn("9.9.9", ed.status_message)
        ed._command_set("check_updates", "true")
        self.assertEqual(started, [True])


class TestStartScreen(unittest.TestCase):
    def test_ctrl_c_and_arrows_keep_restore_pending(self):
        ed = make_editor([""])
        ed._session_restore_pending = True
        ed.start_time = None
        ed.show_start_screen = lambda **k: None
        restored = []

        def fake_restore():
            restored.append(ed._session_restore_pending)
            ed._session_restore_pending = False
            return True

        ed._restore_session = fake_restore
        keys = iter([3, curses.KEY_UP, curses.KEY_DOWN,
                     curses.KEY_LEFT, 27, caffee.CTRL_R])
        ed._get_ch = lambda: next(keys)
        ed._modal_escape_consumed = lambda ch: False
        ed.run_interactive_start_screen()
        # Ctrl+R の時点でまだ復元待ちが生きていた
        self.assertEqual(restored, [True])


class TestGitBulkStatus(unittest.TestCase):
    def test_bulk_git_status_in_repo_subdir(self):
        with tempfile.TemporaryDirectory() as d:
            repo = os.path.join(d, "repo")
            sub = os.path.join(repo, "sub")
            os.makedirs(sub)
            subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run(["git", "-C", repo, "config",
                            "user.email", "t@example.invalid"],
                           check=True)
            subprocess.run(["git", "-C", repo, "config",
                            "user.name", "t"], check=True)
            write(os.path.join(sub, "a.txt"), "a\n")
            write(os.path.join(sub, "b.txt"), "b\n")
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-qm", "init"],
                           check=True)
            write(os.path.join(sub, "a.txt"), "a\nmodified\n")
            write(os.path.join(sub, "c.txt"), "c\n")
            ed = make_editor([""], filename=os.path.join(d, "z.txt"))
            self.assertTrue(ed._open_all_in_directory(sub))
            status = {os.path.basename(t.filename): t.git_status
                      for t in ed.tabs if t.filename}
            self.assertEqual(status.get("a.txt"), "M")
            self.assertIsNone(status.get("b.txt"))
            self.assertEqual(status.get("c.txt"), "A")


if __name__ == "__main__":
    unittest.main()
