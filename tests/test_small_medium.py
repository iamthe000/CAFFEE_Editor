"""小+中機能: gitignore/editorconfig/文字コード/変換/外部ツール/
ブックマーク・ジャンプ/キーバインド/マクロ記録のテスト。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_encoding import decode_bytes, encode_text
from caffee_external import (
    DEFAULT_FORMATTERS, DEFAULT_LINTERS, command_for,
    diagnostic_inline_text, diagnostic_span, diagnostics_by_line,
    format_problem_list, parse_diagnostics, run_formatter, run_linter,
    split_diagnostic_message)
from caffee_keybindings import parse_key_spec, resolve_keybindings
from caffee_navigation import Bookmarks, JumpHistory
from caffee_project import Gitignore, editorconfig_settings
from caffee_transform import cleanup_on_save, transform_lines


class GitignoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        with open(os.path.join(self.dir.name, ".gitignore"), "w") as f:
            f.write("*.log\nbuild/\n/root.txt\n!important.log\ndocs/**\n")

    def test_patterns(self):
        gi = Gitignore(self.dir.name)
        self.assertTrue(gi.is_ignored("a.log"))
        self.assertTrue(gi.is_ignored("sub/a.log"))
        self.assertFalse(gi.is_ignored("important.log"))
        self.assertTrue(gi.is_ignored("build", is_dir=True))
        self.assertTrue(gi.is_ignored("build/x.py"))
        self.assertTrue(gi.is_ignored("root.txt"))
        self.assertFalse(gi.is_ignored("sub/root.txt"))
        self.assertTrue(gi.is_ignored("docs/a/b.md"))
        self.assertFalse(gi.is_ignored("main.py"))


class EditorConfigTest(unittest.TestCase):
    def test_settings(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, ".editorconfig"), "w") as f:
                f.write("root = true\n\n[*]\nindent_style = space\n"
                        "indent_size = 2\nend_of_line = crlf\n"
                        "trim_trailing_whitespace = true\n"
                        "insert_final_newline = true\n\n"
                        "[*.md]\nindent_size = 4\n")
            py = editorconfig_settings(os.path.join(d, "a.py"))
            self.assertEqual(py["tab_width"], 2)
            self.assertEqual(py["newline"], "\r\n")
            self.assertTrue(py["trim_trailing_whitespace"])
            md = editorconfig_settings(os.path.join(d, "a.md"))
            self.assertEqual(md["tab_width"], 4)


class EncodingTest(unittest.TestCase):
    def test_roundtrip(self):
        for text, enc in (("こんにちは", "cp932"),
                          ("こんにちは", "euc_jp")):
            raw = text.encode(enc)
            decoded, got, bom, _label = decode_bytes(raw)
            self.assertEqual(decoded, text)
            self.assertEqual(got, enc)
            self.assertEqual(encode_text(decoded, got, bom), raw)

    def test_bom(self):
        raw = b"\xef\xbb\xbfhello"
        text, enc, bom, _ = decode_bytes(raw)
        self.assertEqual((text, enc, bom), ("hello", "utf-8", True))
        self.assertEqual(encode_text(text, enc, bom), raw)


class TransformTest(unittest.TestCase):
    def test_transforms(self):
        self.assertEqual(transform_lines(["b", "a"], "sort"), ["a", "b"])
        self.assertEqual(
            transform_lines(["a", "a", "b"], "unique"), ["a", "b"])
        self.assertEqual(transform_lines(["a b"], "upper"), ["A B"])
        self.assertEqual(
            transform_lines([" a ", "", "b"], "join"), ["a b"])

    def test_cleanup(self):
        lines, final = cleanup_on_save(
            ["a  ", "b"], trim_trailing=True,
            ensure_final_newline=True)
        self.assertEqual(lines, ["a", "b"])
        self.assertTrue(final)


class ExternalTest(unittest.TestCase):
    def test_command_for(self):
        mapping = {".py": "ruff format -", "*": "cat"}
        self.assertEqual(command_for(mapping, "a.py"), "ruff format -")
        self.assertEqual(command_for(mapping, "a.txt"), "cat")

    def test_default_tools(self):
        # 設定が空でも対応言語にはデフォルトがある
        self.assertEqual(
            command_for({}, "a.py", defaults=DEFAULT_FORMATTERS),
            "ruff format -")
        self.assertEqual(
            command_for({}, "a.go", defaults=DEFAULT_LINTERS),
            "go vet {filename}")
        self.assertEqual(
            command_for({}, "Makefile", defaults=DEFAULT_FORMATTERS),
            "mbake format {filename}")
        self.assertIsNone(
            command_for({}, "a.txt", defaults=DEFAULT_FORMATTERS))
        # ユーザー設定が優先され、空文字でデフォルトを無効化できる
        self.assertEqual(
            command_for({".py": "black -"}, "a.py",
                        defaults=DEFAULT_FORMATTERS), "black -")
        self.assertIsNone(
            command_for({".py": ""}, "a.py",
                        defaults=DEFAULT_FORMATTERS))
        self.assertIsNone(
            command_for({".py": False}, "a.py",
                        defaults=DEFAULT_FORMATTERS))

    def test_missing_tool_is_notice_only(self):
        out, err = run_formatter(
            "caffee-no-such-formatter-xyz -", "x\n", "a.py")
        self.assertIsNone(out)
        self.assertTrue(err.startswith("Formatter not found"))
        diags, err = run_linter(
            "caffee-no-such-linter-xyz {filename}", "a.py")
        self.assertEqual(diags, [])
        self.assertTrue(err.startswith("Linter not found"))

    def test_parse_dart_and_markdownlint(self):
        diags = parse_diagnostics(
            "  error - lib/a.dart:3:5 - Bad thing - some_code\n"
            "README.md:10:81 MD013/line-length Line too long\n",
            "/proj")
        self.assertEqual(len(diags), 2)
        self.assertEqual(diags[0]["line"], 2)
        self.assertEqual(diags[0]["message"], "Bad thing")
        self.assertEqual(diags[1]["col"], 80)

    def test_formatter_stdin(self):
        out, err = run_formatter(
            f"{sys.executable} -c \"import sys; "
            "sys.stdout.write(sys.stdin.read().upper())\"",
            "abc\n", "a.txt")
        self.assertIsNone(err)
        self.assertEqual(out, "ABC\n")

    def test_parse_diagnostics(self):
        diags = parse_diagnostics(
            "a.py:3:5: E501 line too long\nFound 1 error\n", "/proj")
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0]["line"], 2)
        self.assertEqual(diags[0]["col"], 4)
        self.assertEqual(diags[0]["severity"], "ERROR")
        self.assertEqual(diags[0]["code"], "E501")
        self.assertEqual(diags[0]["message"], "line too long")

    def test_split_diagnostic_message(self):
        cases = [
            ("W605 invalid escape sequence",
             ("WARN", "W605", "invalid escape sequence")),
            ("error: Incompatible types  [assignment]",
             ("ERROR", "assignment", "Incompatible types")),
            ("'x' is not defined [Error/no-undef]",
             ("ERROR", "no-undef", "'x' is not defined")),
            ("Double quote string literals [SC2086]",
             ("", "SC2086", "Double quote string literals")),
            ("C: Prefer single-quoted strings (Style/StringLiterals)",
             ("WARN", "Style/StringLiterals",
              "Prefer single-quoted strings")),
            ("MD013/line-length Line too long",
             ("", "MD013/line-length", "Line too long")),
            ("something plain", ("", "", "something plain")),
        ]
        for message, expected in cases:
            self.assertEqual(split_diagnostic_message(message), expected)

    def test_format_problem_list(self):
        diags = parse_diagnostics(
            "a.py:3:5: E501 line too long\n"
            "a.py:120:1: F401 `os` imported but unused\n", "/proj")
        header, rows, details = format_problem_list(diags)
        # 1ファイルだけならファイル名の列は出さない
        self.assertNotIn("File", header)
        self.assertIn("Line:Col", header)
        self.assertIn("Level", header)
        # 行:列・重大度・コードの列が揃う
        self.assertEqual(rows[0].index("ERROR"), rows[1].index("ERROR"))
        self.assertEqual(rows[0].index("E501"), rows[1].index("F401"))
        self.assertTrue(rows[0].endswith("line too long"))
        self.assertIn("a.py:3:5", details[0])
        self.assertIn("E501", details[0])
        # 複数ファイルならファイル名の列が出る
        diags += parse_diagnostics(
            "b.py:1:1: W605 invalid escape\n", "/proj")
        header, rows, _details = format_problem_list(diags)
        self.assertIn("File", header)
        self.assertIn("b.py", rows[2])

    def test_diagnostic_path_resolution(self):
        # ファイル名だけの診断は lint 対象そのものとみなす
        # (cwd 基準で解決すると同名の空ファイルを開いてしまう)
        with tempfile.TemporaryDirectory() as d:
            sub = os.path.join(d, "sub")
            os.makedirs(sub)
            target = os.path.join(sub, "a.py")
            with open(target, "w") as f:
                f.write("x = 1\n")
            diags = parse_diagnostics(
                "a.py:1:1: E501 line too long\n", d, target)
            self.assertEqual(diags[0]["path"], target)
            # 対象ディレクトリからの相対パスも実在すればそちら
            diags = parse_diagnostics(
                "sub/a.py:1:1: E501 line too long\n", "/nonexistent",
                target)
            self.assertEqual(diags[0]["path"], target)
            # 空白を含むパスが引数として分かれない
            diags, err = run_linter(
                f"{sys.executable} -c \"import sys; "
                "print(sys.argv[1] + ':1:1: E501 x')\" {filename}",
                os.path.join(sub, "my file.py"))
            self.assertIsNone(err)
            self.assertEqual(
                diags[0]["path"], os.path.join(sub, "my file.py"))

    def test_inline_diagnostics(self):
        diags = parse_diagnostics(
            "a.py:3:5: W605 invalid escape\n"
            "a.py:3:1: E501 line too long\n"
            "a.py:9:1: F401 `os` imported but unused\n", "/proj")
        by_line = diagnostics_by_line(diags)
        # 同じ行は重大度順 (ERROR が代表になる)
        self.assertEqual(
            [d["code"] for d in by_line[2]], ["E501", "W605"])
        self.assertEqual(len(by_line[8]), 1)
        # 下線範囲は col の単語全体
        self.assertEqual(diagnostic_span("import os.path", 7), (7, 9))
        self.assertEqual(diagnostic_span("x = (1 + 2)", 4), (4, 5))
        self.assertEqual(diagnostic_span("abc", 99), (0, 3))
        self.assertEqual(diagnostic_span("", 0), (0, 0))
        # 行末・ステータスバー用の1行表示
        self.assertEqual(
            diagnostic_inline_text(by_line[2][0]),
            "ERROR E501 line too long")
        self.assertEqual(
            diagnostic_inline_text({"message": "W605 invalid escape"}),
            "WARN W605 invalid escape")


class NavigationTest(unittest.TestCase):
    def test_jump_history(self):
        h = JumpHistory()
        h.push(("a.py", 0, 0))
        self.assertEqual(h.back(("a.py", 10, 0)), ("a.py", 0, 0))
        self.assertEqual(h.forward(), ("a.py", 10, 0))

    def test_bookmarks(self):
        b = Bookmarks()
        self.assertTrue(b.toggle("a.py", 5))
        self.assertTrue(b.toggle("a.py", 2))
        self.assertEqual(b.next_line("a.py", 2), 5)
        self.assertEqual(b.next_line("a.py", 5), 2)  # 循環
        self.assertFalse(b.toggle("a.py", 5))
        self.assertTrue(b.remove("a.py", 2))
        self.assertFalse(b.remove("a.py", 2))
        self.assertEqual(b.all_entries(), [])


class KeybindingTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_key_spec("^S"), ("ctrl", 19))
        self.assertEqual(parse_key_spec("Ctrl+o"), ("ctrl", 15))
        self.assertEqual(parse_key_spec("M-q"), ("alt", "q"))
        self.assertEqual(parse_key_spec("F5"), ("fkey", 5))
        self.assertIsNone(parse_key_spec("Ctrl+ab"))
        resolved = resolve_keybindings(
            {"save": "^S", "unknown_action": "^A"})
        self.assertEqual(resolved, {"save": ("ctrl", 19)})


if __name__ == "__main__":
    unittest.main()


import copy
import caffee
from caffee_navigation import Bookmarks, JumpHistory


def make_editor(lines, filename=None):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), filename,
                                None, None)]
    ed.active_tab_idx = 0
    ed.height, ed.width = 24, 80
    ed.menu_height = ed.status_height = 1
    ed.header_height = ed.tab_bar_height = 1
    ed.show_explorer = ed.show_terminal = False
    ed.active_pane = "editor"
    ed.status_message = ""
    ed.status_expire_time = None
    ed.clipboard = []
    ed.vim_mode = False
    ed.vim_state = "insert"
    ed.stdscr = None
    ed.should_exit = False
    ed.terminal = None
    ed.plugin_key_bindings = {}
    ed.bookmarks = Bookmarks()
    ed.jump_history = JumpHistory()
    ed._macro_recording = False
    ed._macro_ops = []
    ed._macro_replaying = False
    ed._custom_keybindings = {}
    ed.commands = ed._build_commands()
    ed._session_restore_pending = False
    tmp = tempfile.mkdtemp()
    ed._recent_path = os.path.join(tmp, "recent.json")
    ed._update_tab_git_status = lambda tab: None
    ed._refresh_git_branch = lambda force=False: None
    return ed


class EditorIntegrationTest(unittest.TestCase):
    def test_transform_command_selection(self):
        ed = make_editor(["b", "a", "c"])
        ed.mark_pos = (0, 0)
        ed.cursor_y, ed.cursor_x = 1, 1
        ed.execute_command("sort")
        self.assertEqual(list(ed.buffer.lines), ["a", "b", "c"])

    def test_bookmark_and_jump(self):
        ed = make_editor(["a", "b", "c"])
        ed.cursor_y = 2
        ed.execute_command("bookmark")
        ed.cursor_y = 0
        ed.execute_command("bookmark next")
        self.assertEqual(ed.cursor_y, 2)
        ed.execute_command("jumpback")
        self.assertEqual(ed.cursor_y, 0)

    def test_bookmark_list_delete(self):
        ed = make_editor(["a", "b", "c"])
        ed.bookmarks.toggle("a.py", 0)
        ed.bookmarks.toggle("a.py", 2)

        class FakeScr:
            def erase(self):
                pass

            def getmaxyx(self):
                return (24, 80)

            def refresh(self):
                pass

        ed.stdscr = FakeScr()
        ed.safe_addstr = lambda *args: None
        ed._modal_escape_consumed = lambda ch: False
        # 2件目へ移動して d で削除、Esc で一覧を閉じる
        keys = iter([caffee.curses.KEY_DOWN, ord("d"),
                     caffee.KEY_ESC])
        ed._get_ch = lambda: next(keys)
        original = caffee.curses.color_pair
        caffee.curses.color_pair = lambda n: 0
        try:
            ed.execute_command("bookmark list")
        finally:
            caffee.curses.color_pair = original
        self.assertEqual(ed.bookmarks.all_entries(), [("a.py", 0)])

    def test_problem_list_detail_and_hscroll(self):
        ed = make_editor(["a", "b"])

        class FakeScr:
            def erase(self):
                pass

            def getmaxyx(self):
                return (24, 40)

            def refresh(self):
                pass

        drawn = []
        ed.stdscr = FakeScr()
        ed.safe_addstr = lambda y, x, s, attr=0: drawn.append(s)
        ed._modal_escape_consumed = lambda ch: False
        long_detail = "a.py:3:5  ERROR  E501\n" + "word " * 30 + "tail"
        keys = iter([caffee.curses.KEY_RIGHT,
                     caffee.curses.KEY_DOWN, caffee.KEY_ENTER])
        ed._get_ch = lambda: next(keys)
        original = caffee.curses.color_pair
        caffee.curses.color_pair = lambda n: 0
        try:
            idx = ed._select_from_list(
                "--- Problems: a.py (2)",
                ["  3:5  ERROR  E501  line too long",
                 "120:1  ERROR  F401  unused import"],
                return_index=True,
                header="Line:Col  Level  Code  Message",
                details=[long_detail, "a.py:120:1  ERROR  F401\nunused"])
        finally:
            caffee.curses.color_pair = original
        self.assertEqual(idx, 1)
        text = "\n".join(drawn)
        self.assertIn("Line:Col", text)
        # 選択中の詳細は折り返されて全文 (末尾の tail) まで出る
        self.assertIn("tail", text)
        self.assertIn("[Left/Right] Scroll", text)

    def test_problems_panel_preview_and_cancel(self):
        lines = [f"line{i}" for i in range(40)]
        ed = make_editor(lines, filename="a.py")
        ed.cursor_y, ed.cursor_x = 0, 0
        ed.current_tab.diagnostics = parse_diagnostics(
            "a.py:30:3: E501 line too long\n"
            "a.py:35:1: F401 unused import\n", ".", "a.py")

        class FakeScr:
            def erase(self):
                pass

            def getmaxyx(self):
                return (24, 80)

            def refresh(self):
                pass

        drawn = []
        body_draws = []
        ed.stdscr = FakeScr()
        ed.safe_addstr = lambda y, x, s, attr=0: drawn.append((y, s))
        ed.draw_ui = lambda: body_draws.append("ui")
        ed.draw_content = lambda: body_draws.append("content")
        ed._modal_escape_consumed = lambda ch: False
        # 2件目へ移動 (プレビューでカーソルが35行目へ) して Esc
        keys = iter([caffee.curses.KEY_DOWN, caffee.KEY_ESC])
        ed._get_ch = lambda: next(keys)
        original = caffee.curses.color_pair
        caffee.curses.color_pair = lambda n: 0
        try:
            ed.execute_command("problems")
        finally:
            caffee.curses.color_pair = original
        # 本文は通常描画され、パネルは画面下部だけを占める
        self.assertIn("content", body_draws)
        panel_h = ed._list_panel_height(24, 2, True)
        self.assertLessEqual(panel_h, 24 * 2 // 5)
        ys = [y for y, _s in drawn]
        self.assertTrue(all(y >= 24 - panel_h for y in ys))
        text = "\n".join(s for _y, s in drawn)
        self.assertIn("Problems: a.py (2)", text)
        self.assertIn("[Enter] Jump", text)
        # Esc で元のカーソル位置に戻る
        self.assertEqual((ed.cursor_y, ed.cursor_x), (0, 0))

    def test_external_reload_unmodified(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.txt")
            with open(path, "w", encoding="cp932") as f:
                f.write("こんにちは\n")
            ed = make_editor([""], filename=path)
            full = ed.load_file_full(path)
            ed.buffer.lines = full["lines"]
            ed._apply_file_metadata(ed.current_tab, full)
            ed.current_tab.file_mtime = os.path.getmtime(path) - 10
            ed.current_tab.mark_saved()
            self.assertTrue(ed._check_external_change())
            self.assertEqual(ed.buffer.lines[0], "こんにちは")
            self.assertEqual(ed.current_tab.encoding, "cp932")
            # 保存しても cp932 のまま
            ed.buffer.lines[0] = "さようなら"
            ed.modified = True
            self.assertTrue(ed.save_file(make_backup=False))
            with open(path, "rb") as f:
                self.assertEqual(f.read(),
                                 "さようなら\n".encode("cp932"))

    def test_record_and_play(self):
        ed = make_editor([""])
        ed.execute_command("record start")
        ed.insert_char_input("x")
        ed.execute_command("record stop")
        ed.execute_command("record play")
        self.assertEqual(ed.buffer.lines[0], "xx")

    def test_custom_keybinding(self):
        ed = make_editor(["a"])
        ed._custom_keybindings = {"save": ("ctrl", 19)}
        called = []
        ed.save_file = lambda *a, **k: called.append(1)
        self.assertTrue(ed._dispatch_custom_keybinding(key_code=19))
        self.assertEqual(called, [1])
