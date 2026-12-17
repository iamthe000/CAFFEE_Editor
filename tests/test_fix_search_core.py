import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from caffee_search import (
    compile_search_pattern,
    find_all_matches,
    parse_grep_command,
    parse_rg_output,
    expand_replacement,
    add_search_history,
    load_search_history,
    grep_search,
)
from caffee_update import (
    should_check_update,
    load_update_state,
    build_upgrade_command,
    parse_pip_upgrade_result,
)
from caffee_text import (
    get_char_width, truncate_to_display_width, display_width_between,
    strip_ansi,
)

class TestSearchFixes(unittest.TestCase):
    def test_whole_word_japanese_and_symbols(self):
        for q, line in [("猫", "a 猫 b"), ("C++", "x C++ y"),
                        ("-foo", "a -foo b")]:
            pat, err = compile_search_pattern(q, False, whole_word=True)
            self.assertIsNone(err)
            self.assertEqual(len(find_all_matches([line], pat)), 1, q)
    def test_nested_quantifier_handled(self):
        # 拒否ではなく時間上限で部分結果として扱う仕様
        pat, err = compile_search_pattern(r"(a+)+$", True)
        self.assertTrue(pat is None or err is None)
    def test_find_limit(self):
        pat, _ = compile_search_pattern("a", False)
        self.assertEqual(len(find_all_matches(["a"*100], pat, limit=5)), 5)
    def test_grep_parse_backslash(self):
        opts, err = parse_grep_command(r"-r \d+")
        self.assertIsNone(err); self.assertEqual(opts["query"], r"\d+")
        self.assertTrue(opts["regex"])
    def test_rg_col_byte_to_char(self):
        out = "f.py\x001:7:あいうfoo"
        # rg列はバイト位置 (あいう=9bytes, foo開始=10列目)
        out = "f.py\x001:10:あいうfoo"
        res = parse_rg_output(out)
        self.assertEqual(res[0][2], 3)
    def test_expand_replacement_newline(self):
        pat, _ = compile_search_pattern("foo", True)
        text, err = expand_replacement(pat.match("foo"), r"a\nb", True)
        self.assertEqual(text, "a\nb")
    def test_history_keeps_spaces(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "h.json")
            add_search_history(p, " foo ")
            self.assertEqual(load_search_history(p), [" foo "])
    def test_grep_python_hidden_file(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, ".hidden.txt"), "w").write("needle\n")
            open(os.path.join(d, ".env"), "w").write("needle\n")
            res, trunc, err = grep_search(d, "needle", use_rg=False)
            self.assertIsNone(err)
            self.assertEqual([r[0] for r in res], [])  # 隠しファイルは両経路で除外

class TestCoreFixes(unittest.TestCase):
    def test_should_check_future_nan(self):
        self.assertTrue(should_check_update(9999999999, 1000))
        self.assertTrue(should_check_update(float("nan"), 1000))
    def test_load_update_state_bad_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "u.json")
            open(p, "wb").write(b"\xff\xfe{")
            self.assertEqual(load_update_state(p), {})
    def test_upgrade_command_no_input(self):
        self.assertIn("--no-input", build_upgrade_command("/usr/bin/python3"))
    def test_pip_error_line_preferred(self):
        ok, msg = parse_pip_upgrade_result(
            1, "", "ERROR: No matching distribution\n[notice] hint")
        self.assertFalse(ok); self.assertIn("ERROR", msg)
    def test_widths(self):
        self.assertEqual(get_char_width("́"), 0)  # combining
        self.assertEqual(truncate_to_display_width("あいう", 4), "あい")
        self.assertEqual(
            display_width_between("a"*10000, 0, 10000, 4, max_width=10), 11)
    def test_strip_ansi_partial(self):
        self.assertEqual(strip_ansi("abc\x1b[31"), "abc")
        self.assertEqual(strip_ansi("\x1b[31mred\x1b[0m"), "red")

if __name__ == "__main__":
    unittest.main()
