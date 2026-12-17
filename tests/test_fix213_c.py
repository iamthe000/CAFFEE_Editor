"""2.13.0 領域C修正の回帰テスト。

スタート画面 80x24 / ファイラー / 設定 / 検索 / アップデート確認 /
スニペット細部。
"""
import copy
import curses
import datetime
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_draw import (
    format_recent_label,
    start_screen_layout,
)
from caffee_files import (
    explorer_name_matches,
    sort_explorer_items,
)
from caffee_search import (
    add_search_history,
    add_search_history_entry,
    compile_search_pattern,
    grep_search,
    load_search_history,
    load_search_history_entries,
    parse_grep_command,
)
from caffee_snippets import expand_snippet
from caffee_update import (
    parse_pip_upgrade_result,
    should_check_update,
)


def make_editor(lines=("hello",), config=None):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    if config:
        ed.config.update(config)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), None, None, None)]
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
    ed.start_time = None
    tmp = tempfile.mkdtemp()
    ed._recent_path = os.path.join(tmp, "recent.json")
    ed._session_path = os.path.join(tmp, "session.json")
    ed._search_history_path = os.path.join(tmp, "search_history.json")
    ed._search_history = []
    ed._search_history_meta = []
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._pending_notices = []
    ed._pending_update_version = None
    ed._pending_upgrade_result = None
    ed._upgrade_running = False
    return ed


class FakeExplorerEditor:
    def __init__(self):
        self.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        self.tabs = []
        self.status = None

    def set_status(self, msg, timeout=3):
        self.status = msg

    def _prompt_for_confirmation(self, msg):
        return True

    def _prompt_for_input(self, msg, default_text=""):
        return None


class TestStartScreenLayout(unittest.TestCase):
    def test_80x24_menu_and_recent_fit(self):
        layout = start_screen_layout(
            24, 80, recent_count=5, interactive=True, has_session=True,
            has_status=True)
        self.assertLessEqual(layout["total_rows"], 24)
        self.assertEqual(layout["recent_visible"], 5)
        menu = " ".join(layout["menu_lines"])
        for item in ("[^F]", "[^S]", "[^P]", "[^R]", "[Any Key]"):
            self.assertIn(item, menu)
        for line in layout["menu_lines"]:
            self.assertLessEqual(len(line), 78)
        last_recent_y = layout["recent_y"] + layout["recent_visible"]
        self.assertLess(last_recent_y, 24)

    def test_80x24_with_startup_time_still_fits(self):
        layout = start_screen_layout(
            24, 80, recent_count=5, interactive=True, has_session=True,
            has_status=True, show_startup_time=True)
        self.assertLessEqual(layout["total_rows"], 24)
        self.assertEqual(layout["recent_visible"], 5)

    def test_small_screen_reduces_logo_before_recent(self):
        layout = start_screen_layout(
            20, 60, recent_count=5, interactive=True, has_session=True,
            has_status=True)
        self.assertLessEqual(layout["total_rows"], 20)
        self.assertLess(layout["logo_lines"], 9)

    def test_recent_label_keeps_basename(self):
        label = format_recent_label(
            0, "/very/long/path/that/goes/on/and/on/file.py", 30)
        self.assertLessEqual(len(label), 30)
        self.assertIn("file.py", label)


class TestExplorer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        os.mkdir(os.path.join(root, "zdir"))
        os.mkdir(os.path.join(root, "adir"))
        for name in ("b.txt", "a.py", "c.txt"):
            with open(os.path.join(root, name), "w") as f:
                f.write("x")
        self.editor = FakeExplorerEditor()
        self.explorer = caffee.FileExplorer(self.editor, root)

    def names(self):
        return [f["name"] for f in self.explorer.files]

    def test_desc_sort_keeps_directories_first(self):
        self.explorer.sort_order = "desc"
        self.explorer.refresh_list()
        self.assertEqual(
            self.names(),
            ["..", "zdir", "adir", "c.txt", "b.txt", "a.py"])

    def test_sort_helper_mtime_desc_dirs_first(self):
        items = [
            {"name": "old.txt", "is_dir": False, "mtime": 1, "size": 1},
            {"name": "newdir", "is_dir": True, "mtime": 99, "size": 0},
            {"name": "new.txt", "is_dir": False, "mtime": 50, "size": 1},
        ]
        ordered = sort_explorer_items(items, "mtime", "desc")
        self.assertEqual([i["name"] for i in ordered],
                         ["newdir", "new.txt", "old.txt"])

    def test_glob_wildcard(self):
        self.assertTrue(explorer_name_matches("a.py", "*.py"))
        self.assertFalse(explorer_name_matches("a.py.bak", "*.py"))
        self.assertTrue(explorer_name_matches("ab.txt", "a?.txt"))
        self.assertTrue(explorer_name_matches("a1.txt", "a[0-9].txt"))
        # '.' は正規表現ではなくリテラル
        self.assertFalse(explorer_name_matches("axpy", "a.py"))
        self.assertTrue(explorer_name_matches("a.py", "a.py"))
        # ワイルドカードなしは部分一致
        self.assertTrue(explorer_name_matches("hello.txt", "ELL"))
        self.explorer.set_search_query("*.txt")
        self.assertEqual(self.names(), ["..", "b.txt", "c.txt"])

    def test_enter_resets_selection(self):
        self.explorer.selected_index = self.names().index("adir")
        self.explorer.scroll_offset = 3
        self.explorer.enter()
        self.assertEqual(self.explorer.selected_index, 0)
        self.assertEqual(self.explorer.scroll_offset, 0)
        self.assertTrue(self.explorer.current_path.endswith("adir"))

    def test_broken_symlink_visible_and_deletable(self):
        link = os.path.join(self.tmp.name, "broken.txt")
        try:
            os.symlink(os.path.join(self.tmp.name, "nope"), link)
        except OSError:
            self.skipTest("symlink not available")
        self.explorer.refresh_list()
        self.assertIn("broken.txt", self.names())
        item = self.explorer.files[self.names().index("broken.txt")]
        self.assertTrue(item["is_broken_link"])
        self.explorer.selected_index = self.names().index("broken.txt")
        # Enter では開かず、削除はできる
        self.assertIsNone(self.explorer.enter())
        msg = self.explorer.delete_selected()
        self.assertIn("Deleted", msg)
        self.assertFalse(os.path.lexists(link))

    def test_symlink_to_dir_delete_removes_link_only(self):
        link = os.path.join(self.tmp.name, "dirlink")
        try:
            os.symlink(os.path.join(self.tmp.name, "adir"), link)
        except OSError:
            self.skipTest("symlink not available")
        self.explorer.refresh_list()
        self.explorer.selected_index = self.names().index("dirlink")
        msg = self.explorer.delete_selected()
        self.assertIn("Deleted", msg)
        self.assertFalse(os.path.lexists(link))
        self.assertTrue(os.path.isdir(os.path.join(self.tmp.name, "adir")))

    def test_auto_refresh_picks_up_new_file(self):
        self.explorer.selected_index = self.names().index("b.txt")
        with open(os.path.join(self.tmp.name, "new.txt"), "w") as f:
            f.write("x")
        # ディレクトリ mtime の粒度に依存しないよう明示的に進める
        future = time.time() + 10
        os.utime(self.tmp.name, (future, future))
        self.assertTrue(self.explorer.maybe_auto_refresh(
            now=time.time() + 100, interval=0))
        self.assertIn("new.txt", self.names())
        # 選択は同じファイルに追従する
        self.assertEqual(
            self.explorer.files[self.explorer.selected_index]["name"],
            "b.txt")

    def test_page_home_end_parent_keys(self):
        ed = make_editor()
        ed.explorer = self.explorer
        ed.active_pane = "explorer"
        self.explorer.page_size = 3
        ed._process_explorer_input(curses.KEY_NPAGE, None)
        self.assertEqual(self.explorer.selected_index, 3)
        ed._process_explorer_input(curses.KEY_PPAGE, None)
        self.assertEqual(self.explorer.selected_index, 0)
        ed._process_explorer_input(curses.KEY_END, None)
        self.assertEqual(self.explorer.selected_index,
                         len(self.explorer.files) - 1)
        ed._process_explorer_input(curses.KEY_HOME, None)
        self.assertEqual(self.explorer.selected_index, 0)
        # 親へ戻るキー (Backspace)
        sub = os.path.join(self.tmp.name, "adir")
        self.explorer.current_path = sub
        self.explorer.refresh_list()
        ed._process_explorer_input(curses.KEY_BACKSPACE, None)
        self.assertEqual(self.explorer.current_path, self.tmp.name)
        self.assertEqual(
            self.explorer.files[self.explorer.selected_index]["name"],
            "adir")


class TestSettings(unittest.TestCase):
    def test_manager_syncs_external_change(self):
        config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        manager = caffee.SettingsManager(config)
        config["tab_width"] = 8  # :set 等で変わった想定
        manager.sync_values()
        item = next(i for i in manager.items if i["key"] == "tab_width")
        self.assertEqual(item["value"], 8)

    def test_session_restore_space_cycles_to_auto(self):
        config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        manager = caffee.SettingsManager(config)
        keys = [i["key"] for i in manager.items]
        manager.selected_index = keys.index("session_restore")
        manager.toggle_bool()
        self.assertEqual(config["session_restore"], "auto")
        manager.toggle_bool()
        self.assertEqual(config["session_restore"], False)
        manager.toggle_bool()
        self.assertEqual(config["session_restore"], True)

    def test_session_restore_enter_edit_from_bool(self):
        config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        manager = caffee.SettingsManager(config)
        keys = [i["key"] for i in manager.items]
        manager.selected_index = keys.index("session_restore")
        manager.start_edit(make_editor())
        self.assertTrue(manager.edit_mode)
        self.assertEqual(manager.edit_buffer, "manual")
        manager.edit_buffer = "auto"
        manager.apply_edit()
        self.assertEqual(config["session_restore"], "auto")

    def test_ineffective_settings_apply_immediately(self):
        ed = make_editor()
        ed.explorer = caffee.FileExplorer(FakeExplorerEditor(),
                                          tempfile.mkdtemp())
        ed._command_set("explorer_show_details", "false")
        self.assertFalse(ed.explorer.show_details)
        ed._command_set("show_explorer_default", "true")
        self.assertTrue(ed.show_explorer)
        ed.active_pane = "explorer"
        ed._command_set("show_explorer_default", "false")
        self.assertFalse(ed.show_explorer)
        self.assertEqual(ed.active_pane, "editor")
        ed._command_set("show_terminal_default", "true")
        self.assertTrue(ed.show_terminal)

    def test_set_colors_individual_and_guidance(self):
        ed = make_editor()
        ed._command_set("colors.header_bg", "red")
        self.assertEqual(ed.config["colors"]["header_bg"], "RED")
        ed._command_set("colors.header_bg", "bogus")
        self.assertEqual(ed.config["colors"]["header_bg"], "RED")
        self.assertIn("Invalid color", ed.status_message)
        ed._command_set("colors", "RED")
        self.assertIn("colors.<name>", ed.status_message)
        self.assertNotIn("Use Settings", ed.status_message)
        ed._command_set("colors.nope", "RED")
        self.assertIn("Unknown color", ed.status_message)

    def test_persistence_failure_is_queued_not_silent(self):
        ed = make_editor()
        with tempfile.TemporaryDirectory() as tmp:
            broken = os.path.join(tmp, "setting.json")
            with open(broken, "w") as f:
                f.write("[1, 2]")
            orig = caffee.get_config_dir
            caffee.get_config_dir = lambda: tmp
            try:
                ok = ed._update_and_save_user_config({"tab_width": 2})
            finally:
                caffee.get_config_dir = orig
        self.assertFalse(ok)
        self.assertTrue(ed._pending_notices)
        self.assertIn("Could not save", ed._pending_notices[0])
        # 重要な表示中は上書きせず、空いたら出す
        ed.set_status("Important", timeout=60)
        ed._maybe_show_pending_notice()
        self.assertEqual(ed.status_message, "Important")
        ed.status_expire_time = (
            datetime.datetime.now() - datetime.timedelta(seconds=1))
        ed._maybe_show_pending_notice()
        self.assertIn("Could not save", ed.status_message)


class TestSearch(unittest.TestCase):
    def matches(self, query, text, regex=True):
        pattern, error = compile_search_pattern(
            query, regex, whole_word=True)
        self.assertIsNone(error, query)
        return [(m.start(), m.group()) for m in pattern.finditer(text)]

    def test_whole_word_regex_classes_and_flags(self):
        self.assertEqual(
            self.matches(r"[a-z]+", "x abc a1"),
            [(0, "x"), (2, "abc")])
        self.assertEqual(
            self.matches(r"(?i)cat", "a CAT scatter"), [(2, "CAT")])
        self.assertEqual(
            self.matches(r"foo(?=bar)", "foobar foobaz"), [(0, "foo")])
        self.assertEqual(self.matches(r"\s", "a b"), [(1, " ")])
        self.assertEqual(
            self.matches(r"cat|dog", "cat dog scatter"),
            [(0, "cat"), (4, "dog")])

    def test_history_toggles_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "h.json")
            # 旧形式 (文字列) も読める
            with open(path, "w") as f:
                json.dump(["old"], f)
            self.assertEqual(load_search_history(path), ["old"])
            add_search_history_entry(
                path, "foo", regex=False, case_sensitive=True,
                whole_word=True)
            entries = load_search_history_entries(path)
            self.assertEqual(entries[0]["query"], "foo")
            self.assertFalse(entries[0]["regex"])
            self.assertTrue(entries[0]["case_sensitive"])
            self.assertTrue(entries[0]["whole_word"])
            # 文字列 API は互換維持
            self.assertEqual(add_search_history(path, "bar"),
                             ["bar", "foo", "old"])

    def test_history_move_restores_toggles_and_draft(self):
        ed = make_editor()
        ed.search_query = "draft"
        ed.search_regex = True
        ed.search_case_sensitive = False
        ed.search_whole_word = False
        ed._search_history = ["foo"]
        ed._search_history_meta = [{
            "query": "foo", "regex": False,
            "case_sensitive": True, "whole_word": True}]
        ed._live_research = lambda: None
        ed._search_history_move(-1)
        self.assertEqual(ed.search_query, "foo")
        self.assertFalse(ed.search_regex)
        self.assertTrue(ed.search_case_sensitive)
        self.assertTrue(ed.search_whole_word)
        ed._search_history_move(1)
        self.assertEqual(ed.search_query, "draft")
        self.assertTrue(ed.search_regex)
        self.assertFalse(ed.search_case_sensitive)

    def test_replaceall_confirmation_shows_mode_and_old_new(self):
        ed = make_editor(["foo foo"])
        ed.search_query = "foo"
        ed.replace_query = "bar"
        ed.search_regex = False
        ed.search_case_sensitive = True
        ed.search_whole_word = True
        prompts = []
        ed._prompt_for_confirmation = (
            lambda msg: prompts.append(msg) or False)
        ed._replace_all()
        self.assertEqual(len(prompts), 1)
        self.assertIn("literal", prompts[0])
        self.assertIn("case-sensitive", prompts[0])
        self.assertIn("whole-word", prompts[0])
        self.assertIn("'foo' -> 'bar'", prompts[0])
        self.assertEqual(ed.buffer.lines, ["foo foo"])

    def test_grep_quoted_flag_is_literal(self):
        opts, error = parse_grep_command("'-r'")
        self.assertIsNone(error)
        self.assertEqual(opts["query"], "-r")
        self.assertFalse(opts["regex"])
        opts, _ = parse_grep_command("-r foo")
        self.assertTrue(opts["regex"])
        self.assertEqual(opts["query"], "foo")

    def test_grep_python_order_matches_path_sort(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "a"))
            with open(os.path.join(tmp, "a", "b.txt"), "w") as f:
                f.write("needle\n")
            with open(os.path.join(tmp, "z.txt"), "w") as f:
                f.write("needle\n")
            results, truncated, error = grep_search(
                tmp, "needle", use_rg=False)
            self.assertIsNone(error)
            self.assertEqual([r[0] for r in results],
                             [os.path.join("a", "b.txt"), "z.txt"])
            # 上限で切れる部分集合もパス順の先頭になる
            results, truncated, _ = grep_search(
                tmp, "needle", use_rg=False, limit=1)
            self.assertTrue(truncated)
            self.assertEqual(results[0][0], os.path.join("a", "b.txt"))


class TestUpdateCheck(unittest.TestCase):
    def test_failure_retries_sooner_than_success(self):
        now = 1_000_000.0
        # 成功から23時間: まだ確認しない
        self.assertFalse(should_check_update(now - 23 * 3600, now))
        # 失敗から2時間: 再確認する
        self.assertTrue(should_check_update(
            now - 23 * 3600, now, last_failed=now - 2 * 3600))
        # 失敗から30分: まだ
        self.assertFalse(should_check_update(
            None, now, last_failed=now - 1800))

    def test_worker_failure_notifies_and_records_last_failed(self):
        ed = make_editor()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "update_check.json")
            orig = caffee.fetch_latest_stable_version
            caffee.fetch_latest_stable_version = lambda timeout=3: None
            try:
                ed._update_check_worker(path)
            finally:
                caffee.fetch_latest_stable_version = orig
            with open(path) as f:
                state = json.load(f)
        self.assertIn("last_failed", state)
        self.assertTrue(ed._pending_notices)
        self.assertIn("Update check failed", ed._pending_notices[0])

    def test_pep668_guidance(self):
        ok, msg = parse_pip_upgrade_result(
            1, "", "error: externally-managed-environment\n"
                   "This environment is externally managed")
        self.assertFalse(ok)
        self.assertIn("PEP 668", msg)
        self.assertIn("pipx", msg)
        self.assertIn("venv", msg)

    def test_upgrade_result_does_not_overwrite_important_status(self):
        ed = make_editor()
        ed.set_status("Error saving file: disk full", timeout=60)
        ed._pending_upgrade_result = (True, "Updated.")
        ed._maybe_show_upgrade_result()
        self.assertEqual(ed.status_message, "Error saving file: disk full")
        self.assertIsNotNone(ed._pending_upgrade_result)
        ed.status_expire_time = (
            datetime.datetime.now() - datetime.timedelta(seconds=1))
        ed._maybe_show_upgrade_result()
        self.assertEqual(ed.status_message, "Updated.")


class TestSnippetDetails(unittest.TestCase):
    def test_escaped_dollar_and_choice_and_nested(self):
        lines, stops = expand_snippet(r"price \$5 and $0")
        self.assertEqual(lines, ["price $5 and "])
        lines, stops = expand_snippet("${1|red,green,blue|} $0")
        self.assertEqual(lines, ["red "])
        self.assertEqual(stops[0], (0, 0, 3))
        lines, _ = expand_snippet("${1:${2:inner}} $0")
        self.assertEqual(lines, ["inner "])


if __name__ == "__main__":
    unittest.main()
