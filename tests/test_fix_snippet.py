"""スニペット・セッション・ミニマップ・config 修正の回帰テスト。"""
import copy
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_draw import (
    minimap_rows,
    minimap_visible_range,
)
from caffee_snippets import (
    DEFAULT_SNIPPETS,
    expand_snippet,
    expand_snippet_detailed,
    find_snippet_trigger,
    get_snippets,
    snippet_language_for_filename,
)
from caffee_state import (
    load_session,
    normalize_session_restore_value,
    sanitize_config,
    save_session,
)
from caffee import (
    UndoHistory,
)


def make_bare_editor(lines, filename=None, config=None):
    """curses なしで Editor の一部メソッドをテストするための最小構成。"""
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    if config:
        ed.config.update(config)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), filename, None, None)]
    ed.active_tab_idx = 0
    ed.height, ed.width = 24, 80
    ed.menu_height = ed.status_height = ed.header_height = ed.tab_bar_height = 1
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
    ed._recent_path = os.path.join(tempfile.mkdtemp(), "recent.json")
    ed._session_path = os.path.join(tempfile.mkdtemp(), "session.json")
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._last_session_save = 0.0
    ed._update_tab_git_status = lambda tab: None
    return ed


def write_file(path, text):
    with open(path, "w") as f:
        f.write(text)


def type_text(ed, text):
    """メインループの文字入力を模す (スニペット処理→通常入力)。"""
    for ch in text:
        if ed._snippet_handle_char(ch):
            continue
        line = ed.buffer.lines[ed.cursor_y]
        ed.buffer.lines[ed.cursor_y] = \
            line[:ed.cursor_x] + ch + line[ed.cursor_x:]
        ed.move_cursor(ed.cursor_y, ed.cursor_x + 1, update_desired_x=True)


def add_tab(ed, lines, filename=None, modified=False):
    tab = caffee.EditorTab(caffee.Buffer(list(lines)), filename, None, None)
    tab.modified = modified
    ed.tabs.append(tab)
    return tab


class TestSanitizeSnippets(unittest.TestCase):
    def test_user_snippets_not_wiped(self):
        # 高3: 2段dictのユーザー定義スニペットが全消去されない
        defaults = copy.deepcopy(caffee.DEFAULT_CONFIG)
        user = {"snippets": {
            "common": {"my-snip": "hello $0"},
            "python": {"def": "def ${1:f}():\n    $0"},
        }}
        cfg = sanitize_config(user, defaults)
        self.assertEqual(cfg["snippets"]["common"]["my-snip"], "hello $0")
        self.assertEqual(cfg["snippets"]["python"]["def"],
                         "def ${1:f}():\n    $0")
        merged = get_snippets(cfg["snippets"], "python")
        self.assertEqual(merged["my-snip"], "hello $0")
        self.assertEqual(merged["def"], "def ${1:f}():\n    $0")

    def test_invalid_snippet_entries_dropped(self):
        cfg = sanitize_config({"snippets": {
            "python": {"ok": "x", "bad": 123, 5: "y"},
            "broken": "not-a-dict",
            "common": {"todo": "// TODO: $0"},
        }}, copy.deepcopy(caffee.DEFAULT_CONFIG))
        self.assertEqual(cfg["snippets"]["python"], {"ok": "x"})
        self.assertNotIn("broken", cfg["snippets"])
        self.assertEqual(cfg["snippets"]["common"]["todo"], "// TODO: $0")

    def test_snippets_not_dict_falls_back(self):
        cfg = sanitize_config({"snippets": ["x"]},
                              copy.deepcopy(caffee.DEFAULT_CONFIG))
        self.assertEqual(cfg["snippets"], {})


class TestSanitizeRanges(unittest.TestCase):
    def setUp(self):
        self.defaults = copy.deepcopy(caffee.DEFAULT_CONFIG)

    def test_numeric_ranges_clamped(self):
        cfg = sanitize_config({
            "history_limit": 0,
            "tab_width": 999,
            "minimap_width": 1,
            "autosave_interval": -5,
            "explorer_width": 1,
            "terminal_height": 0,
            "backup_count": -1,
            "splash_duration": 999999,
        }, self.defaults)
        self.assertEqual(cfg["history_limit"], 1)
        self.assertEqual(cfg["tab_width"], 16)
        self.assertEqual(cfg["minimap_width"], 2)
        self.assertEqual(cfg["autosave_interval"], 1)
        self.assertEqual(cfg["explorer_width"], 10)
        self.assertEqual(cfg["terminal_height"], 1)
        self.assertEqual(cfg["backup_count"], 0)
        self.assertEqual(cfg["splash_duration"], 10000)

    def test_negative_history_limit(self):
        cfg = sanitize_config({"history_limit": -100}, self.defaults)
        self.assertEqual(cfg["history_limit"], 1)

    def test_enum_and_backup_subdir(self):
        cfg = sanitize_config({"explorer_icon_theme": "bogus"},
                              self.defaults)
        self.assertEqual(cfg["explorer_icon_theme"], "nerd_font")
        cfg = sanitize_config({"backup_subdir": "../../etc"}, self.defaults)
        self.assertEqual(cfg["backup_subdir"], "backup")
        cfg = sanitize_config({"backup_subdir": "my-backup"}, self.defaults)
        self.assertEqual(cfg["backup_subdir"], "my-backup")

    def test_session_restore_normalization(self):
        for raw, expected in [("auto", "auto"), ("manual", True),
                              ("true", True), ("off", False),
                              ("false", False), (True, True), (False, False)]:
            cfg = sanitize_config({"session_restore": raw}, self.defaults)
            self.assertEqual(cfg["session_restore"], expected, raw)
            self.assertEqual(normalize_session_restore_value(raw), expected)
        cfg = sanitize_config({"session_restore": "bogus"}, self.defaults)
        self.assertEqual(cfg["session_restore"], True)
        self.assertIsNone(normalize_session_restore_value("bogus"))

    def test_undo_history_limit_clamped(self):
        self.assertEqual(UndoHistory(0).limit, 1)
        self.assertEqual(UndoHistory(-5).limit, 1)
        self.assertEqual(UndoHistory(True).limit, 50)
        self.assertEqual(UndoHistory(999999).limit, 10000)
        history = UndoHistory(50)
        history.limit = 0
        self.assertEqual(history.limit, 1)


class TestExpandSnippet(unittest.TestCase):
    def test_dollar_escape(self):
        lines, stops = expand_snippet("price: $$5 and $0")
        self.assertEqual(lines, ["price: $5 and "])
        self.assertEqual(len(stops), 1)

    def test_php_array_dollar(self):
        lines, stops = expand_snippet(DEFAULT_SNIPPETS["php"]["array"])
        self.assertEqual(lines[0], "$arr = [")
        self.assertEqual(stops[0], (0, 1, 3))

    def test_rust_println_braces(self):
        lines, stops = expand_snippet(DEFAULT_SNIPPETS["rust"]["println"])
        self.assertEqual(lines, ['println!("{}", );'])
        # {} 全体が選択範囲になる
        self.assertEqual(stops[0], (0, 10, 2))

    def test_mirror_groups(self):
        lines, groups = expand_snippet_detailed(
            DEFAULT_SNIPPETS["javascript"]["for"])
        self.assertEqual(groups[0]["number"], 1)
        self.assertEqual(len(groups[0]["positions"]), 3)
        self.assertEqual(groups[0]["text"], "i")
        for y, x, length in groups[0]["positions"]:
            self.assertEqual(lines[y][x:x + length], "i")

    def test_indent_tab_width(self):
        lines, _ = expand_snippet(
            DEFAULT_SNIPPETS["python"]["def"], tab_width=2)
        self.assertEqual(lines[1], "  ")
        lines, _ = expand_snippet(
            DEFAULT_SNIPPETS["python"]["def"], tab_width=4,
            use_soft_tabs=False)
        self.assertEqual(lines[1], "\t")
        # 既定 (tab_width未指定) は従来通り
        lines, _ = expand_snippet(DEFAULT_SNIPPETS["python"]["def"])
        self.assertEqual(lines[1], "    ")

    def test_common_comment_per_language(self):
        self.assertEqual(get_snippets(None, "python")["todo"], "# TODO: $0")
        self.assertEqual(get_snippets(None, "javascript")["todo"],
                         "// TODO: $0")
        self.assertEqual(get_snippets(None, "css")["todo"],
                         "/* TODO: $0 */")
        self.assertEqual(get_snippets(None, "html")["todo"],
                         "<!-- TODO: $0 -->")
        self.assertEqual(get_snippets(None, "lua")["todo"], "-- TODO: $0")
        self.assertEqual(get_snippets(None, "markdown")["fixme"],
                         "<!-- FIXME: $0 -->")
        self.assertNotIn("#", get_snippets(None, "javascript")["sep"])
        # ユーザーの common 定義は明示指定として優先される
        merged = get_snippets({"common": {"todo": "// mine $0"}},
                              "javascript")
        self.assertEqual(merged["todo"], "// mine $0")

    def test_language_detection(self):
        cases = {
            "a.pyi": "python", "a.mts": "javascript", "a.vue": "html",
            "a.md": "markdown", "Makefile": "makefile",
            "GNUmakefile": "makefile", "a.h": "c", "a.zsh": "shell",
            "a.mk": "makefile", ".zshrc": "shell", "a.unknown": None,
        }
        for name, expected in cases.items():
            self.assertEqual(snippet_language_for_filename(name), expected,
                             name)
        self.assertIn("link", get_snippets(None, "markdown"))
        self.assertIn("target", get_snippets(None, "makefile"))

    def test_find_trigger_guards(self):
        triggers = {"def": "x", "my-snip": "y"}
        self.assertEqual(find_snippet_trigger("def", 3, triggers),
                         ("def", 0))
        self.assertEqual(find_snippet_trigger("x my-snip", 9, triggers),
                         ("my-snip", 2))
        # 単語の途中では展開しない
        self.assertIsNone(find_snippet_trigger("xdef", 4, triggers))
        self.assertIsNone(find_snippet_trigger("defx", 3, triggers))
        self.assertIsNone(find_snippet_trigger(".def", 4, triggers))
        self.assertIsNone(find_snippet_trigger("my-def", 6, triggers))
        self.assertIsNone(find_snippet_trigger("#def", 4, triggers))
        self.assertIsNone(find_snippet_trigger("<def", 4, triggers))
        self.assertEqual(find_snippet_trigger("(def", 4, triggers),
                         ("def", 1))


class TestMinimapFeatures(unittest.TestCase):
    def test_one_line_file(self):
        rows = minimap_rows(["hello world"], height=10, width=5)
        self.assertEqual(len(rows), 10)
        self.assertTrue(rows[0])
        self.assertEqual(rows[1:], [""] * 9)

    def test_few_lines(self):
        rows = minimap_rows(["a", "", "ccc"], height=6, width=5)
        self.assertTrue(rows[0])
        self.assertEqual(rows[1], "")
        self.assertTrue(rows[2])
        self.assertEqual(rows[3:], ["", "", ""])

    def test_width_one(self):
        rows = minimap_rows(["hello"], height=3, width=1)
        self.assertEqual(rows[0], "▮")

    def test_visible_range_one_line(self):
        self.assertEqual(minimap_visible_range(1, 0, 20, 20), (0, 0))
        self.assertEqual(minimap_visible_range(3, 0, 20, 20), (0, 2))

    def test_visible_range_proportional(self):
        self.assertEqual(minimap_visible_range(100, 0, 20, 50), (0, 9))
        start, end = minimap_visible_range(100, 80, 20, 50)
        self.assertLessEqual(start, end)
        self.assertLessEqual(end, 49)
        # スクロール位置が範囲外でもクランプされる
        start, end = minimap_visible_range(100, 9999, 20, 50)
        self.assertLessEqual(end, 49)


class TestSessionFeatures(unittest.TestCase):
    def test_save_absolute_and_dedupe_and_active(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "a.txt")
            b = os.path.join(d, "b.txt")
            for path in (a, b):
                write_file(path, "x\n")
            session_path = os.path.join(d, "session.json")
            cwd = os.getcwd()
            os.chdir(d)
            try:
                save_session(session_path, [
                    {"filename": "a.txt", "cursor_y": -3, "cursor_x": 0,
                     "scroll_offset": 0},
                    {"filename": None},
                    {"filename": "b.txt", "cursor_y": 0, "cursor_x": 0,
                     "scroll_offset": 0},
                    {"filename": "./b.txt", "cursor_y": 0, "cursor_x": 0,
                     "scroll_offset": 0},
                ], active_idx=1)  # activeは無名タブ (保存対象外)
            finally:
                os.chdir(cwd)
            session = load_session(session_path)
            self.assertEqual([t["filename"] for t in session["tabs"]],
                             [a, b])
            self.assertEqual(session["tabs"][0]["cursor_y"], 0)
            # 無名タブの直後の残存タブ (b) が active
            self.assertEqual(session["active_idx"], 1)

    def test_load_missing_active_nearest(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "a.txt")
            c = os.path.join(d, "c.txt")
            for path in (a, c):
                write_file(path, "x\n")
            session_path = os.path.join(d, "session.json")
            with open(session_path, "w") as f:
                json.dump({"tabs": [
                    {"filename": a},
                    {"filename": os.path.join(d, "missing.txt")},
                    {"filename": c},
                ], "active_idx": 1}, f)
            session = load_session(session_path)
            self.assertEqual(len(session["tabs"]), 2)
            # 消えた active の直後 (c) が active
            self.assertEqual(session["active_idx"], 1)
            self.assertEqual(session["tabs"][1]["filename"], c)


class TestSnippetEditor(unittest.TestCase):
    def test_expand_and_type_and_jump(self):
        ed = make_bare_editor(["def"], filename="a.py")
        ed.cursor_x = 3
        self.assertTrue(ed._try_snippet_tab_expand())
        self.assertEqual(ed.buffer.lines[0], "def name(args):")
        self.assertTrue(ed._snippet_selection)
        self.assertEqual(ed.mark_pos, (0, 4))
        type_text(ed, "main")
        self.assertEqual(ed.buffer.lines[0], "def main(args):")
        self.assertTrue(ed._jump_next_tabstop())  # args
        self.assertEqual(ed.mark_pos, (0, 9))
        self.assertTrue(ed._jump_next_tabstop())  # $0
        self.assertEqual((ed.cursor_y, ed.cursor_x), (1, 4))
        self.assertFalse(ed._jump_next_tabstop())

    def test_mirror_sync_typing_and_backspace(self):
        ed = make_bare_editor(["for"], filename="a.js")
        ed.cursor_x = 3
        self.assertTrue(ed._try_snippet_tab_expand())
        for ch in "index":
            self.assertTrue(ed._snippet_handle_char(ch))
        self.assertEqual(
            ed.buffer.lines[0],
            "for (let index = 0; index < length; index++) {")
        self.assertTrue(ed._snippet_handle_backspace())
        self.assertEqual(
            ed.buffer.lines[0],
            "for (let inde = 0; inde < length; inde++) {")
        self.assertTrue(ed._jump_next_tabstop())  # length
        y, x, length = ed._snippet_current["positions"][0]
        self.assertEqual(ed.buffer.lines[y][x:x + length], "length")

    def test_tab_switch_isolates_state(self):
        ed = make_bare_editor(["def"], filename="a.py")
        ed.cursor_x = 3
        self.assertTrue(ed._try_snippet_tab_expand())
        ed.suggestions = ["define"]
        ed.suggestion_active = True
        other = add_tab(ed, ["hello"], filename="b.py")
        other.cursor_x = 5
        ed.next_tab()
        # 別タブでは補完/選択が失効し、バッファは壊れない
        self.assertFalse(ed.suggestion_active)
        self.assertFalse(ed._snippet_selection)
        self.assertIsNone(ed.mark_pos)
        self.assertFalse(ed._snippet_handle_char("x"))
        self.assertEqual(other.buffer.lines, ["hello"])
        # 元タブに戻るとタブストップは残っている
        ed.prev_tab()
        self.assertTrue(ed._snippet_tabstops)
        self.assertTrue(ed._jump_next_tabstop())

    def test_suggestions_per_tab(self):
        ed = make_bare_editor(["alpha"], filename="a.py")
        ed.suggestions = ["alphabet"]
        ed.suggestion_active = True
        ed.suggestion_word_start = (0, 0)
        add_tab(ed, ["beta"], filename="b.py")
        ed.next_tab()
        self.assertEqual(ed.suggestions, [])
        self.assertFalse(ed.suggestion_active)

    def test_land_clamp_no_crash(self):
        ed = make_bare_editor(["ab"])
        ed._land_on_tabstop((999, 999, 10))
        self.assertEqual((ed.cursor_y, ed.cursor_x), (0, 2))
        ed._snippet_tabstops = [
            {"number": 1, "positions": [[500, 500, 5]], "text": "xxxxx"}]
        self.assertTrue(ed._jump_next_tabstop())
        self.assertLessEqual(ed.cursor_y, 0)
        self.assertLessEqual(ed.cursor_x, 2)

    def test_cursor_move_and_undo_invalidate(self):
        ed = make_bare_editor(["def", "x"], filename="a.py")
        ed.cursor_x = 3
        self.assertTrue(ed._try_snippet_tab_expand())
        ed.move_cursor_to(0, 0)  # 検索ジャンプ等
        self.assertEqual(ed._snippet_tabstops, [])
        self.assertIsNone(ed._snippet_current)

        ed2 = make_bare_editor(["def"], filename="a.py")
        ed2.cursor_x = 3
        self.assertTrue(ed2._try_snippet_tab_expand())
        ed2.undo()
        self.assertEqual(ed2.buffer.lines, ["def"])
        self.assertEqual(ed2._snippet_tabstops, [])
        self.assertIsNone(ed2._snippet_current)

    def test_search_jump_invalidates(self):
        ed = make_bare_editor(["def", "needle here"], filename="a.py")
        ed.cursor_x = 3
        self.assertTrue(ed._try_snippet_tab_expand())
        ed.search_results = [(1, 0, 6)]
        ed.active_search_idx = -1
        ed._jump_to_match(1)
        self.assertEqual(ed._snippet_tabstops, [])
        self.assertEqual(ed.cursor_y, 1)

    def test_replace_validation(self):
        ed = make_bare_editor(["def"], filename="a.py")
        ed.cursor_x = 3
        self.assertTrue(ed._try_snippet_tab_expand())
        # カーソルだけ動かされたら置換しない
        ed.cursor_x = 0
        before = list(ed.buffer.lines)
        self.assertFalse(ed._snippet_handle_char("x"))
        self.assertEqual(ed.buffer.lines, before)
        self.assertIsNone(ed._snippet_current)

        ed2 = make_bare_editor(["def"], filename="a.py")
        ed2.cursor_x = 3
        self.assertTrue(ed2._try_snippet_tab_expand())
        # バッファが外部で書き換わっていたら置換しない
        ed2.buffer.lines[0] = "def XXXX(args):"
        self.assertFalse(ed2._snippet_handle_char("x"))
        self.assertEqual(ed2.buffer.lines[0], "def XXXX(args):")

    def test_predictive_does_not_hijack_snippet_tab(self):
        ed = make_bare_editor(["def", "define thing"], filename="a.py")
        ed.cursor_x = 3
        ed._update_suggestions()
        self.assertTrue(ed.suggestion_active)
        # Tab処理の順序: スニペット展開が補完より先
        self.assertTrue(ed._try_snippet_tab_expand())
        self.assertEqual(ed.buffer.lines[0], "def name(args):")
        self.assertFalse(ed.suggestion_active)

    def test_suggestion_apply_still_works(self):
        ed = make_bare_editor(["alp", "alphabet"], filename="a.py")
        ed.cursor_x = 3
        ed._update_suggestions()
        self.assertTrue(ed.suggestion_active)
        self.assertTrue(ed._apply_suggestion())
        self.assertEqual(ed.buffer.lines[0], "alphabet")

    def test_mid_word_not_expanded_and_hyphen_trigger(self):
        ed = make_bare_editor(["xdef"], filename="a.py")
        ed.cursor_x = 4
        self.assertFalse(ed._try_snippet_tab_expand())
        ed2 = make_bare_editor(["defx"], filename="a.py")
        ed2.cursor_x = 3
        self.assertFalse(ed2._try_snippet_tab_expand())

        ed3 = make_bare_editor(
            ["my-snip"], filename="a.py",
            config={"snippets": {"common": {"my-snip": "hello $0"}}})
        ed3.cursor_x = 7
        self.assertTrue(ed3._try_snippet_tab_expand())
        self.assertEqual(ed3.buffer.lines, ["hello "])

    def test_snippet_indent_and_tab_width(self):
        ed = make_bare_editor(["    def"], filename="a.py",
                              config={"tab_width": 2})
        ed.cursor_x = 7
        self.assertTrue(ed._try_snippet_tab_expand())
        self.assertEqual(ed.buffer.lines[1], "      ")  # 外側4 + 内側2

        ed2 = make_bare_editor(["def"], filename="a.py",
                               config={"use_soft_tabs": False})
        ed2.cursor_x = 3
        self.assertTrue(ed2._try_snippet_tab_expand())
        self.assertEqual(ed2.buffer.lines[1], "\t")

    def test_common_comment_in_js_buffer(self):
        ed = make_bare_editor(["todo"], filename="a.js")
        ed.cursor_x = 4
        self.assertTrue(ed._try_snippet_tab_expand())
        self.assertEqual(ed.buffer.lines, ["// TODO: "])


class TestSessionEditor(unittest.TestCase):
    def _write_session(self, ed, entries, active_idx=0):
        with open(ed._session_path, "w") as f:
            json.dump({"tabs": entries, "active_idx": active_idx}, f)

    def test_restore_merges_unsaved_tabs(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "a.txt")
            b = os.path.join(d, "b.txt")
            write_file(a, "aaa\n")
            write_file(b, "bbb\n")
            ed = make_bare_editor(["unsaved work"], filename=None,
                                  config={})
            ed.current_tab.modified = True
            add_tab(ed, ["edited"], filename=a, modified=True)
            self._write_session(ed, [{"filename": a}, {"filename": b}],
                                active_idx=1)
            self.assertTrue(ed._restore_session())
            names = [t.filename for t in ed.tabs]
            # 未保存タブが残り、a は重複せず、b が追加される
            self.assertEqual(names, [None, a, b])
            self.assertEqual(ed.tabs[0].buffer.lines, ["unsaved work"])
            self.assertEqual(ed.tabs[1].buffer.lines, ["edited"])
            self.assertEqual(ed.active_tab_idx, 2)

    def test_restore_pristine_replaces(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "a.txt")
            write_file(a, "aaa\n")
            ed = make_bare_editor([""])
            self._write_session(ed, [{"filename": a, "cursor_x": 2}])
            self.assertTrue(ed._restore_session())
            self.assertEqual(len(ed.tabs), 1)
            self.assertEqual(ed.filename, a)
            self.assertEqual(ed.cursor_x, 2)

    def test_restore_load_failure_active_nearest(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "a.txt")
            bad = os.path.join(d, "bad.bin")
            c = os.path.join(d, "c.txt")
            write_file(a, "aaa\n")
            with open(bad, "wb") as f:
                f.write(b"\xff\xfe\x00\x01")
            write_file(c, "ccc\n")
            ed = make_bare_editor([""])
            self._write_session(
                ed, [{"filename": a}, {"filename": bad},
                     {"filename": c}], active_idx=1)
            self.assertTrue(ed._restore_session())
            self.assertEqual([t.filename for t in ed.tabs], [a, c])
            self.assertEqual(ed.active_tab_idx, 1)  # c

    def test_save_guard_until_decision(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "a.txt")
            write_file(a, "aaa\n")
            ed = make_bare_editor([""], filename=None)
            self._write_session(ed, [{"filename": a}])
            with open(ed._session_path) as f:
                before = f.read()
            ed._session_restore_pending = True
            ed._save_session_now()
            with open(ed._session_path) as f:
                self.assertEqual(f.read(), before)  # 上書きされない
            # 編集を始めるとガードが外れて保存される
            ed.save_history()
            self.assertFalse(ed._session_restore_pending)
            ed._save_session_now()
            with open(ed._session_path) as f:
                self.assertNotEqual(f.read(), before)

    def test_restore_command(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "a.txt")
            write_file(a, "aaa\n")
            ed = make_bare_editor(["draft"], filename=None)
            ed.current_tab.modified = True
            self._write_session(ed, [{"filename": a}])
            ed._session_restore_pending = True
            ed._command_restore()
            self.assertEqual([t.filename for t in ed.tabs], [None, a])
            self.assertFalse(ed._session_restore_pending)
            self.assertIn("restored", ed.status_message)

    def test_restore_command_off(self):
        ed = make_bare_editor([""], config={"session_restore": False})
        ed._command_restore()
        self.assertIn("off", ed.status_message)


class TestSetCommand(unittest.TestCase):
    def test_vim_mode_actually_applies(self):
        ed = make_bare_editor([""])
        ed._command_set("vim_mode", "true")
        self.assertTrue(ed.config["vim_mode"])
        self.assertTrue(ed.vim_mode)
        self.assertEqual(ed.vim_state, "normal")
        ed._command_set("vim_mode", "false")
        self.assertFalse(ed.vim_mode)
        self.assertEqual(ed.vim_state, "insert")

    def test_session_restore_auto(self):
        ed = make_bare_editor([""])
        ed._command_set("session_restore", "auto")
        self.assertEqual(ed.config["session_restore"], "auto")
        ed._command_set("session_restore", "manual")
        self.assertEqual(ed.config["session_restore"], True)
        ed._command_set("session_restore", "off")
        self.assertEqual(ed.config["session_restore"], False)
        ed._command_set("session_restore", "bogus")
        self.assertEqual(ed.config["session_restore"], False)
        self.assertIn("Invalid", ed.status_message)

    def test_set_clamps_and_applies(self):
        ed = make_bare_editor([""])
        ed._command_set("history_limit", "0")
        self.assertEqual(ed.config["history_limit"], 1)
        self.assertEqual(ed.current_tab.history_obj.limit, 1)
        ed._command_set("tab_width", "999")
        self.assertEqual(ed.config["tab_width"], 16)
        ed._command_set("minimap_width", "1")
        self.assertEqual(ed.config["minimap_width"], 2)
        ed._command_set("explorer_width", "5")
        self.assertEqual(ed.explorer_width, 10)

    def test_set_show_value_and_invalid(self):
        ed = make_bare_editor([""])
        ed._command_set("tab_width")
        self.assertIn("tab_width = 4", ed.status_message)
        ed._command_set("explorer_icon_theme", "bogus")
        self.assertEqual(ed.config["explorer_icon_theme"], "nerd_font")
        ed._command_set("no_such_key", "1")
        self.assertIn("Unknown", ed.status_message)

    def test_predictive_off_clears_suggestions(self):
        ed = make_bare_editor(["alpha"])
        ed.suggestions = ["alphabet"]
        ed.suggestion_active = True
        ed._command_set("enable_predictive_text", "false")
        self.assertFalse(ed.suggestion_active)
        self.assertEqual(ed.suggestions, [])


class TestMinimapEditor(unittest.TestCase):
    def test_min_width_clamp(self):
        ed = make_bare_editor(
            ["hello"], config={"show_minimap": True, "minimap_width": 1})
        # 幅1設定でも実効幅は2以上 (描画クラッシュ防止)
        self.assertGreaterEqual(ed._minimap_width(), 2)

    def test_narrow_terminal_hides(self):
        ed = make_bare_editor(
            ["hello"], config={"show_minimap": True, "minimap_width": 12})
        ed.width = 7
        self.assertEqual(ed._minimap_width(), 0)

    def test_pane_focus_no_blank_band(self):
        ed = make_bare_editor(
            ["hello"], config={"show_minimap": True, "minimap_width": 12})
        ed.active_pane = "explorer"
        self.assertGreater(ed._minimap_width(), 0)
        ed.active_pane = "terminal"
        self.assertGreater(ed._minimap_width(), 0)
        # 全画面ペインでは幅を確保しない
        ed.active_pane = "settings_manager"
        self.assertEqual(ed._minimap_width(), 0)

    def test_draw_minimap_width_two(self):
        import curses
        orig = curses.color_pair
        curses.color_pair = lambda n: 0
        self.addCleanup(setattr, curses, "color_pair", orig)
        ed = make_bare_editor(
            ["hello"], config={"show_minimap": True, "minimap_width": 2})
        drawn = []
        ed.safe_addstr = lambda y, x, s, attr=0: drawn.append((y, x, s))
        ed._draw_minimap()  # クラッシュしない
        self.assertTrue(drawn)
        self.assertTrue(all(s.startswith("|") for _y, _x, s in drawn))

    def test_toggle_persists(self):
        ed = make_bare_editor(["hello"])
        saved = {}
        ed._update_and_save_user_config = lambda updates: saved.update(updates)
        ed._command_minimap()
        self.assertTrue(ed.config["show_minimap"])
        self.assertEqual(saved, {"show_minimap": True})
        ed._command_minimap()
        self.assertEqual(saved, {"show_minimap": False})

    def test_set_show_minimap_persists(self):
        ed = make_bare_editor(["hello"])
        saved = {}
        ed._update_and_save_user_config = lambda updates: saved.update(updates)
        ed._command_set("show_minimap", "true")
        self.assertEqual(saved, {"show_minimap": True})

    def test_suggestions_popup_avoids_minimap(self):
        import curses
        orig = curses.color_pair
        curses.color_pair = lambda n: 0
        self.addCleanup(setattr, curses, "color_pair", orig)
        ed = make_bare_editor(
            ["x" * 70 + " alp", "alphabet"],
            config={"show_minimap": True, "minimap_width": 12})
        ed.cursor_y = 0
        ed.cursor_x = 74
        ed.suggestions = ["alphabet"]
        ed.suggestion_active = True
        drawn = []
        ed.safe_addstr = lambda y, x, s, attr=0: drawn.append((y, x, s))
        ed._draw_suggestions()
        self.assertTrue(drawn)
        edit_w = ed.get_edit_rect()[3]
        for _y, x, s in drawn:
            self.assertLessEqual(x + len(s), edit_w)


class TestSettingsManager(unittest.TestCase):
    def test_bool_not_text_editable_and_snippets_hidden(self):
        config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        config["snippets"] = {"common": {"x": "y"}}
        manager = caffee.SettingsManager(config)
        keys = [item["key"] for item in manager.items]
        self.assertNotIn("snippets", keys)
        self.assertNotIn("templates", keys)
        manager.selected_index = keys.index("vim_mode")
        manager.start_edit(object())
        self.assertFalse(manager.edit_mode)

    def test_int_clamp_and_session_restore_edit(self):
        config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        manager = caffee.SettingsManager(config)
        keys = [item["key"] for item in manager.items]
        manager.selected_index = keys.index("history_limit")
        manager.edit_mode = True
        manager.edit_buffer = "0"
        manager.apply_edit()
        self.assertEqual(config["history_limit"], 1)

        config["session_restore"] = "auto"
        manager = caffee.SettingsManager(config)
        keys = [item["key"] for item in manager.items]
        manager.selected_index = keys.index("session_restore")
        manager.edit_mode = True
        manager.edit_buffer = "bogus"
        result = manager.apply_edit()
        self.assertIn("Invalid", result)
        self.assertEqual(config["session_restore"], "auto")
        manager.edit_buffer = "off"
        manager.apply_edit()
        self.assertEqual(config["session_restore"], False)


class TestDetectSyntax(unittest.TestCase):
    def test_new_extensions_and_filenames(self):
        ed = make_bare_editor([""])
        self.assertIsNotNone(ed.detect_syntax("Makefile"))
        self.assertIsNotNone(ed.detect_syntax("a.pyi"))
        self.assertIsNotNone(ed.detect_syntax("a.mts"))
        self.assertIsNotNone(ed.detect_syntax("a.vue"))
        self.assertIsNotNone(ed.detect_syntax("a.zsh"))
        self.assertIsNotNone(ed.detect_syntax("a.h"))
        self.assertIsNotNone(ed.detect_syntax("a.md"))


if __name__ == "__main__":
    unittest.main()
