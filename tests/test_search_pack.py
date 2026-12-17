"""検索強化パッケージ（トグル/履歴/:grep）のテスト。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_features import (
    add_search_history,
    compile_search_pattern,
    find_all_matches,
    grep_search,
    load_search_history,
    next_match_index,
    parse_grep_command,
    parse_rg_output,
)


class TestCompileSearchPattern(unittest.TestCase):
    def test_case_insensitive_by_default(self):
        pattern, err = compile_search_pattern("cat", False)
        self.assertIsNone(err)
        self.assertEqual(pattern.findall("Cat CAT cat"), ["Cat", "CAT", "cat"])

    def test_case_sensitive(self):
        pattern, err = compile_search_pattern(
            "cat", False, case_sensitive=True)
        self.assertIsNone(err)
        self.assertEqual(pattern.findall("Cat CAT cat"), ["cat"])

    def test_whole_word(self):
        pattern, err = compile_search_pattern("cat", False, whole_word=True)
        self.assertIsNone(err)
        self.assertEqual(pattern.findall("cat scatter CAT"), ["cat", "CAT"])

    def test_whole_word_regex(self):
        pattern, err = compile_search_pattern(
            r"c.t", True, whole_word=True)
        self.assertIsNone(err)
        self.assertEqual(pattern.findall("cat cuts cut"), ["cat", "cut"])

    def test_invalid_regex(self):
        pattern, err = compile_search_pattern("(", True)
        self.assertIsNone(pattern)
        self.assertTrue(err)


class TestFindAllMatches(unittest.TestCase):
    def test_positions(self):
        pattern, _ = compile_search_pattern("ab", False)
        self.assertEqual(
            find_all_matches(["ab ab", "xab"], pattern),
            [(0, 0, 2), (0, 3, 5), (1, 1, 3)])

    def test_next_match_index_wraps(self):
        self.assertEqual(next_match_index(2, 3, 1), 0)
        self.assertEqual(next_match_index(0, 3, -1), 2)
        self.assertEqual(next_match_index(-1, 3, 1), 0)
        self.assertEqual(next_match_index(-1, 3, -1), 2)
        self.assertEqual(next_match_index(0, 0, 1), -1)


class TestSearchHistory(unittest.TestCase):
    def test_add_and_load(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "search_history.json")
            self.assertEqual(load_search_history(path), [])
            add_search_history(path, "foo")
            add_search_history(path, "bar")
            self.assertEqual(load_search_history(path), ["bar", "foo"])
            # 重複は先頭へ繰り上げ
            add_search_history(path, "foo")
            self.assertEqual(load_search_history(path), ["foo", "bar"])
            # 空は追加しない。前後の空白は検索語の一部として保持する
            add_search_history(path, "")
            self.assertEqual(load_search_history(path), ["foo", "bar"])
            add_search_history(path, " foo ")
            self.assertEqual(load_search_history(path),
                             [" foo ", "foo", "bar"])

    def test_broken_history_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "search_history.json")
            with open(path, "w") as f:
                f.write("{broken")
            self.assertEqual(load_search_history(path), [])
            with open(path, "w") as f:
                f.write('{"not": "list"}')
            self.assertEqual(load_search_history(path), [])


class TestParseGrepCommand(unittest.TestCase):
    def test_default_literal(self):
        opts, err = parse_grep_command("hello world")
        self.assertIsNone(err)
        self.assertEqual(opts["query"], "hello world")
        self.assertFalse(opts["regex"])
        self.assertFalse(opts["case_sensitive"])
        self.assertFalse(opts["whole_word"])

    def test_flags(self):
        opts, err = parse_grep_command("-r -s -w foo")
        self.assertIsNone(err)
        self.assertTrue(opts["regex"])
        self.assertTrue(opts["case_sensitive"])
        self.assertTrue(opts["whole_word"])
        self.assertEqual(opts["query"], "foo")

    def test_combined_flags_and_dashdash(self):
        opts, err = parse_grep_command("-rw -- -foo bar")
        self.assertIsNone(err)
        self.assertTrue(opts["regex"])
        self.assertTrue(opts["whole_word"])
        self.assertEqual(opts["query"], "-foo bar")

    def test_empty(self):
        _opts, err = parse_grep_command("")
        self.assertTrue(err)
        _opts, err = parse_grep_command("-r")
        self.assertTrue(err)


class TestGrepSearchPython(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        os.makedirs(os.path.join(root, "sub"))
        os.makedirs(os.path.join(root, ".git"))
        files = {
            "a.txt": "hello world\nHello again\n",
            os.path.join("sub", "b.py"): "x = 'hello'\n",
            ".env": "SECRET=hello\n",
            ".env.local": "SECRET=hello\n",
            os.path.join(".git", "config"): "hello\n",
            "bin.dat": None,
        }
        for name, content in files.items():
            path = os.path.join(root, name)
            if content is None:
                with open(path, "wb") as f:
                    f.write(b"hello\x00world")
            else:
                with open(path, "w") as f:
                    f.write(content)

    def tearDown(self):
        self.tmp.cleanup()

    def test_python_grep_excludes_secret_and_binary(self):
        results, truncated, err = grep_search(
            self.tmp.name, "hello", use_rg=False)
        self.assertIsNone(err)
        self.assertFalse(truncated)
        paths = {(r[0], r[1]) for r in results}
        self.assertEqual(paths, {("a.txt", 1), ("a.txt", 2),
                                 (os.path.join("sub", "b.py"), 1)})

    def test_python_grep_case_sensitive(self):
        results, _t, err = grep_search(
            self.tmp.name, "hello", case_sensitive=True, use_rg=False)
        self.assertIsNone(err)
        self.assertEqual(len(results), 2)

    def test_python_grep_limit(self):
        results, truncated, err = grep_search(
            self.tmp.name, "hello", limit=2, use_rg=False)
        self.assertIsNone(err)
        self.assertTrue(truncated)
        self.assertEqual(len(results), 2)

    def test_grep_invalid_regex(self):
        results, _t, err = grep_search(
            self.tmp.name, "(", regex=True, use_rg=False)
        self.assertEqual(results, [])
        self.assertTrue(err)


class TestParseRgOutput(unittest.TestCase):
    def test_parse(self):
        output = "a.txt\x001:7:hello world\nsub/b.py\x002:1:x hello\n"
        self.assertEqual(
            parse_rg_output(output),
            [("a.txt", 1, 6, "hello world"),
             ("sub/b.py", 2, 0, "x hello")])

    def test_parse_excludes_env(self):
        output = ".env\x001:1:SECRET=x\n"
        self.assertEqual(parse_rg_output(output), [])


if __name__ == "__main__":
    unittest.main()
