"""2.13.0 レビュー領域A (delcomm/grep/単語検索/履歴/replaceall/
スニペット) の回帰テスト。"""
import copy
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
import caffee_search
from caffee_comments import delete_comments
from caffee_search import (
    add_search_history_entry,
    compile_search_pattern,
    grep_search,
    load_search_history_entries,
    parse_git_blame_porcelain,
)
from caffee_snippets import (
    expand_snippet,
    get_snippets,
)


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


class TestDelcomm(unittest.TestCase):
    def rules(self, lang):
        return copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES[lang])

    def check(self, lang, lines, expected):
        out, _count = delete_comments(lines, self.rules(lang))
        self.assertEqual(out, expected, (lang, lines))

    def test_bare_url(self):
        self.check("shell",
                   ["curl https://example.com/#frag # comment"],
                   ["curl https://example.com/#frag "])
        self.check("javascript",
                   ["const u = https://example.com/a//b; // c"],
                   ["const u = https://example.com/a//b; "])

    def test_js_regex_literal(self):
        self.check("javascript",
                   [r"const re = /https?:\/\//; // c",
                    r"const r = /a/; // c",
                    r"if (/^\/\//.test(s)) {} // c",
                    r"let y = a / b / c; // division",
                    r"return /x\//.test(s); // c"],
                   [r"const re = /https?:\/\//; ",
                    r"const r = /a/; ",
                    r"if (/^\/\//.test(s)) {} ",
                    r"let y = a / b / c; ",
                    r"return /x\//.test(s); "])

    def test_shell_hash_and_heredoc(self):
        self.check("shell",
                   ["echo foo#bar $# $#array ${#arr[@]} ${var#pat} # c",
                    "echo $((1<<2)) # c",
                    "cat <<EOF",
                    "# not comment",
                    "hello # also not",
                    "EOF",
                    "cat <<-'END'",
                    "\t# not comment",
                    "\tEND",
                    "echo done # c"],
                   ["echo foo#bar $# $#array ${#arr[@]} ${var#pat} ",
                    "echo $((1<<2)) ",
                    "cat <<EOF",
                    "# not comment",
                    "hello # also not",
                    "EOF",
                    "cat <<-'END'",
                    "\t# not comment",
                    "\tEND",
                    "echo done "])

    def test_makefile_hash_and_define(self):
        # Makefile では単語途中の # はコメントだが、${#} と define
        # 本体・レシピ行の shell 的な # は消さない
        self.check("makefile",
                   ["VAR = foo#bar",
                    "A := ${#}",
                    "define X",
                    "# inside define",
                    "endef",
                    "# comment",
                    "\techo foo#bar # shell comment"],
                   ["VAR = foo",
                    "A := ${#}",
                    "define X",
                    "# inside define",
                    "endef",
                    "\techo foo#bar "])

    def test_perl_hash_and_heredoc(self):
        self.check("perl",
                   ["my $n = $#array; # c",
                    "print $#; # c",
                    "my $x = <<'EOF';",
                    "# not comment",
                    "EOF",
                    "print <<END;",
                    "# also not comment",
                    "END",
                    "print $x; # c"],
                   ["my $n = $#array; ",
                    "print $#; ",
                    "my $x = <<'EOF';",
                    "# not comment",
                    "EOF",
                    "print <<END;",
                    "# also not comment",
                    "END",
                    "print $x; "])

    def test_python_fstring_same_quote_and_prefix(self):
        self.check("python",
                   ['x = f"{d["#key"]} # not" # comment',
                    "y = f'{d['#key']} # not' # comment",
                    "z = b'# not' # comment",
                    "w = rb'# not' # comment"],
                   ['x = f"{d["#key"]} # not" ',
                    "y = f'{d['#key']} # not' ",
                    "z = b'# not' ",
                    "w = rb'# not' "])

    def test_js_template_nested(self):
        self.check("javascript",
                   ["const s = `a ${`b // not`} c`; // comment",
                    "const t = `line1 // not",
                    "line2 ${`inner // not`} end`; // comment"],
                   ["const s = `a ${`b // not`} c`; ",
                    "const t = `line1 // not",
                    "line2 ${`inner // not`} end`; "])

    def test_lua_long_string_and_level_block(self):
        self.check("lua",
                   ["local s = [[-- not comment]] -- c",
                    "local t = [==[ ]] -- not ]==] -- c",
                    "--[==[ comment ]] still comment ]==]",
                    "print(1) -- c",
                    "local u = [[",
                    "-- not comment",
                    "]]",
                    "--[==[ block",
                    "]] still comment",
                    "]==]",
                    "print(2) -- c"],
                   ["local s = [[-- not comment]] ",
                    "local t = [==[ ]] -- not ]==] ",
                    "print(1) ",
                    "local u = [[",
                    "-- not comment",
                    "]]",
                    "print(2) "])

    def test_ruby_heredoc_and_block(self):
        self.check("ruby",
                   ["x = <<~EOS",
                    "  # not comment",
                    "EOS",
                    "puts x # comment",
                    "=begin",
                    "comment",
                    "=end",
                    "puts 1 # c"],
                   ["x = <<~EOS",
                    "  # not comment",
                    "EOS",
                    "puts x ",
                    "puts 1 "])

    def test_php_heredoc_and_attribute(self):
        self.check("php",
                   ["<?php $x = <<<EOT",
                    "// not comment",
                    "EOT;",
                    "echo $x; // comment",
                    "#[Route('/x')] // attribute",
                    "echo 1; # c"],
                   ["<?php $x = <<<EOT",
                    "// not comment",
                    "EOT;",
                    "echo $x; ",
                    "#[Route('/x')] ",
                    "echo 1; "])

    def test_block_middle_empty_lines_removed(self):
        self.check("javascript",
                   ["/* a", "", "   ", "b */", "let x = 1;"],
                   ["let x = 1;"])
        self.check("javascript",
                   ["let x = 1; /* a", "", "*/ let y = 2;"],
                   ["let x = 1; ", " let y = 2;"])

    def test_token_joining(self):
        self.check("c_cpp",
                   ["int/**/x;", "a-/**/-b;", "a+/**/+b;",
                    "int /*c*/ x;"],
                   ["int x;", "a- -b;", "a+ +b;", "int  x;"])

    def test_nested_block_comment(self):
        self.check("rust",
                   ["/* outer /* inner */ still comment */ let x = 1;"],
                   [" let x = 1;"])
        self.check("kotlin",
                   ["/* outer /* inner */ still */ val x = 1"],
                   [" val x = 1"])
        self.check("swift",
                   ["/* outer /* inner */ still */ let x = 1"],
                   [" let x = 1"])
        # 入れ子にならない言語では最初の */ で終わる (従来通り)
        self.check("javascript",
                   ["/* outer /* inner */ let x = 1;"],
                   [" let x = 1;"])


class TestGrepLines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        with open(os.path.join(root, "a.txt"), "wb") as f:
            f.write("foo\fbar foo\nfoo\x85bar\nlast foo".encode())
        with open(os.path.join(root, "b.txt"), "wb") as f:
            f.write(b"foo\rbar foo\rbaz foo")
        with open(os.path.join(root, "c.txt"), "wb") as f:
            # NUL が先頭8192バイトより後ろ: バイナリ扱いしない
            f.write(b"x" * 9000 + b"\x00foo\nfoo\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_line_splitting_matches_editor(self):
        results, _t, error = grep_search(
            self.tmp.name, "foo", use_rg=False)
        self.assertIsNone(error)
        self.assertIn(("a.txt", 1, 0, "foo\fbar foo"), results)
        self.assertIn(("a.txt", 1, 8, "foo\fbar foo"), results)
        self.assertIn(("a.txt", 2, 0, "foo\x85bar"), results)
        self.assertIn(("a.txt", 3, 5, "last foo"), results)
        self.assertIn(("b.txt", 2, 4, "bar foo"), results)
        self.assertIn(("c.txt", 2, 0, "foo"), results)

    def test_rg_and_python_agree(self):
        if not shutil.which("rg"):
            self.skipTest("ripgrep not available")
        rg_results, rg_trunc, rg_err = grep_search(
            self.tmp.name, "foo", use_rg=True)
        py_results, py_trunc, py_err = grep_search(
            self.tmp.name, "foo", use_rg=False)
        self.assertIsNone(rg_err)
        self.assertIsNone(py_err)
        self.assertEqual(rg_results, py_results)
        self.assertEqual(rg_trunc, py_trunc)

    def test_select_failure_falls_back_to_python(self):
        # Windows のパイプ select 例外を模擬する
        if not shutil.which("rg"):
            self.skipTest("ripgrep not available")
        with mock.patch.object(caffee_search.select, "select",
                               side_effect=OSError("not a socket")):
            results, _t, error = grep_search(
                self.tmp.name, "foo", use_rg=True)
        self.assertIsNone(error)
        self.assertIn(("a.txt", 1, 0, "foo\fbar foo"), results)

    def test_rg_many_files_cache_eviction(self):
        # 候補キャッシュ上限 (32) を超えるファイル数でも結果が揃う
        if not shutil.which("rg"):
            self.skipTest("ripgrep not available")
        with tempfile.TemporaryDirectory() as root:
            for n in range(40):
                with open(os.path.join(root, f"f{n:02d}.txt"), "w") as f:
                    f.write("needle\n")
            rg_results, _t, rg_err = grep_search(
                root, "needle", use_rg=True)
            py_results, _t, py_err = grep_search(
                root, "needle", use_rg=False)
            self.assertIsNone(rg_err)
            self.assertIsNone(py_err)
            self.assertEqual(rg_results, py_results)
            self.assertEqual(len(rg_results), 40)

    def test_blame_content_not_split(self):
        output = ("abc1234 1 1 1\nauthor A\nauthor-time 0\n"
                  "author-tz +0000\n\tfoo\fbar\x85baz\n")
        lines = parse_git_blame_porcelain(output)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith("| foo\fbar\x85baz"))


class TestWholeWord(unittest.TestCase):
    def matches(self, query, text):
        pattern, error = compile_search_pattern(
            query, True, whole_word=True)
        self.assertIsNone(error, query)
        return [(m.start(), m.group()) for m in pattern.finditer(text)]

    def test_group_alternation_edges(self):
        self.assertEqual(
            self.matches(r"(foo|bar!)",
                         "foo! bar! foo bar!! xfoo bar!x"),
            [(0, "foo"), (5, "bar!"), (10, "foo")])
        self.assertEqual(
            self.matches(r"((foo|bar!))", "foo! bar! xfoo"),
            [(0, "foo"), (5, "bar!")])
        self.assertEqual(
            self.matches(r"(foo|!bar)", "foo !bar x!bar foo!"),
            [(0, "foo"), (4, "!bar"), (15, "foo")])

    def test_nested_lookahead(self):
        self.assertEqual(
            self.matches(r"foo(?=b(a)r)", "foobar foobaz xfoobar"),
            [(0, "foo")])
        self.assertEqual(
            self.matches(r"(?=(foo))foo", "?foo foo xfoo"),
            [(1, "foo"), (5, "foo")])


class TestSearchHistory(unittest.TestCase):
    def test_same_query_regex_and_literal_coexist(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "h.json")
            add_search_history_entry(
                path, "foo", regex=True, case_sensitive=False,
                whole_word=False)
            add_search_history_entry(
                path, "foo", regex=False, case_sensitive=False,
                whole_word=False)
            entries = load_search_history_entries(path)
            self.assertEqual(len(entries), 2)
            self.assertEqual([e["regex"] for e in entries],
                             [False, True])
            # 同じ語・同じトグルは繰り上げのみで増えない
            add_search_history_entry(
                path, "foo", regex=True, case_sensitive=False,
                whole_word=False)
            entries = load_search_history_entries(path)
            self.assertEqual(len(entries), 2)
            self.assertEqual([e["regex"] for e in entries],
                             [True, False])

    def _editor_with_history(self):
        ed = make_editor(["x"])
        for query in ("a", "b", "c"):
            ed._record_search_history(
                query=query, regex=False, case_sensitive=False,
                whole_word=False)
        # 履歴は新しい順 [c, b, a]
        self.assertEqual(ed._search_history, ["c", "b", "a"])
        ed.search_query = "draft"
        return ed

    def test_nav_survives_reorder_by_other_tab(self):
        ed = self._editor_with_history()
        ed._search_history_move(-1)
        self.assertEqual(ed.search_query, "c")
        ed._search_history_move(-1)
        self.assertEqual(ed.search_query, "b")
        # 別タブが検索して履歴が並び替わる [d, c, b, a]
        tab = caffee.EditorTab(caffee.Buffer(["y"]), None, None, None)
        ed.tabs.append(tab)
        ed.active_tab_idx = 1
        ed._record_search_history(
            query="d", regex=False, case_sensitive=False,
            whole_word=False)
        ed.active_tab_idx = 0
        # b の次に古いのは a (b を繰り返さない)
        ed._search_history_move(-1)
        self.assertEqual(ed.search_query, "a")
        ed._search_history_move(1)
        self.assertEqual(ed.search_query, "b")

    def test_nav_survives_grep_record(self):
        ed = self._editor_with_history()
        ed._search_history_move(-1)
        ed._search_history_move(-1)
        self.assertEqual(ed.search_query, "b")
        # :grep 相当の記録で並び替わる [x, c, b, a]
        ed._record_search_history(
            query="x", regex=False, case_sensitive=False,
            whole_word=False)
        ed._search_history_move(-1)
        self.assertEqual(ed.search_query, "a")


class TestReplaceAllValidation(unittest.TestCase):
    def test_invalid_backreference_before_prompt(self):
        ed = make_editor(["foo foo"])
        ed.search_query = "(foo)"
        ed.replace_query = r"\9"
        ed.search_regex = True
        prompts = []
        ed._prompt_for_confirmation = \
            lambda msg: prompts.append(msg) or True
        ed._replace_all()
        self.assertEqual(prompts, [])
        self.assertIn("Replace Error", ed.status_message)
        self.assertEqual(ed.buffer.lines, ["foo foo"])
        self.assertFalse(ed.modified)

    def test_valid_backreference_still_prompts(self):
        ed = make_editor(["foo foo"])
        ed.search_query = "(foo)"
        ed.replace_query = r"\1bar"
        ed.search_regex = True
        prompts = []
        ed._prompt_for_confirmation = \
            lambda msg: prompts.append(msg) or True
        ed._replace_all()
        self.assertEqual(len(prompts), 1)
        self.assertEqual(ed.buffer.lines, ["foobar foobar"])


class TestSnippet(unittest.TestCase):
    def test_dollar_default(self):
        lines, stops = expand_snippet("${1:$$} $0")
        self.assertEqual(lines, ["$ "])
        self.assertEqual(stops[0], (0, 0, 1))
        lines, _ = expand_snippet("${1|$$,x|} $0")
        self.assertEqual(lines, ["$ "])

    def test_language_default_beats_user_common(self):
        merged = get_snippets(
            {"common": {"def": "USER COMMON"}}, "python")
        self.assertNotEqual(merged["def"], "USER COMMON")
        # ユーザーの言語固有定義は言語デフォルトより優先
        merged = get_snippets(
            {"common": {"def": "USER COMMON"},
             "python": {"def": "USER PYTHON"}}, "python")
        self.assertEqual(merged["def"], "USER PYTHON")
        # 言語デフォルトにないトリガーはユーザー common が効く
        merged = get_snippets(
            {"common": {"todo": "// mine $0"}}, "javascript")
        self.assertEqual(merged["todo"], "// mine $0")

    def test_reindent(self):
        # 6スペース単位
        lines, _ = expand_snippet(
            "a:\n      b\n            c", tab_width=4)
        self.assertEqual(lines, ["a:", "    b", "        c"])
        # 整列用の端数は比率で換算される
        lines, _ = expand_snippet(
            "a:\n    b\n      align\n    c", tab_width=2)
        self.assertEqual(lines, ["a:", "  b", "   align", "  c"])
        # タブ字下げはソフトタブ設定に合わせる
        lines, _ = expand_snippet(
            "a:\n\tb\n\t\tc", tab_width=4)
        self.assertEqual(lines, ["a:", "    b", "        c"])
        # 空白だけの行は空行になる
        lines, _ = expand_snippet(
            "a:\n    b\n   \n    c", tab_width=2)
        self.assertEqual(lines, ["a:", "  b", "", "  c"])
        # 空行に indent を付けない
        lines, _ = expand_snippet(
            "a:\n\nb", indent="    ", tab_width=4)
        self.assertEqual(lines, ["a:", "", "    b"])


if __name__ == "__main__":
    unittest.main()
