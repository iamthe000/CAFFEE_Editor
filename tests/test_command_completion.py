import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_completion import (
    common_prefix,
    complete_word,
    completion_candidates,
    format_completion_hint,
    path_completion_candidates,
)

NAMES = ["open", "o", "save", "saveas", "set", "snippet", "grep"]


class TestCompleteWord(unittest.TestCase):
    def test_common_prefix(self):
        self.assertEqual(common_prefix(["save", "saveas"]), "save")
        self.assertEqual(common_prefix(["open", "o"]), "o")
        self.assertEqual(common_prefix([]), "")
        self.assertEqual(common_prefix(["abc"]), "abc")

    def test_candidates_sorted_unique(self):
        self.assertEqual(
            completion_candidates("s", NAMES + ["save"]),
            ["save", "saveas", "set", "snippet"])

    def test_unique_candidate_completes(self):
        word, cands, index, _ = complete_word("sn", NAMES)
        self.assertEqual(word, "snippet")
        self.assertEqual(cands, ["snippet"])
        self.assertEqual(index, 0)

    def test_multiple_completes_common_prefix(self):
        word, cands, index, _ = complete_word("sa", NAMES)
        self.assertEqual(word, "save")
        self.assertEqual(cands, ["save", "saveas"])
        self.assertIsNone(index)

    def test_tab_cycles_candidates(self):
        word, cands, index, state = complete_word("s", NAMES)
        self.assertEqual(word, "s")
        seen = []
        for _ in range(5):
            word, cands, index, state = complete_word(word, NAMES, state)
            seen.append(word)
        self.assertEqual(
            seen, ["save", "saveas", "set", "snippet", "save"])

    def test_tab_after_common_prefix_cycles(self):
        word, _, _, state = complete_word("sa", NAMES)
        word, _, index, state = complete_word(word, NAMES, state)
        self.assertEqual((word, index), ("save", 0))
        word, _, index, state = complete_word(word, NAMES, state)
        self.assertEqual((word, index), ("saveas", 1))

    def test_reverse_cycles_backwards(self):
        word, _, _, state = complete_word("s", NAMES)
        word, _, index, state = complete_word(
            word, NAMES, state, reverse=True)
        self.assertEqual(word, "snippet")
        word, _, index, state = complete_word(
            word, NAMES, state, reverse=True)
        self.assertEqual(word, "set")

    def test_no_candidates(self):
        word, cands, index, state = complete_word("zzz", NAMES)
        self.assertEqual((word, cands, index), ("zzz", [], None))
        # Tabを連打しても変わらない
        word, cands, index, state = complete_word(word, NAMES, state)
        self.assertEqual(word, "zzz")

    def test_typing_resets_cycle(self):
        word, _, _, state = complete_word("s", NAMES)
        word, _, _, state = complete_word(word, NAMES, state)
        self.assertEqual(word, "save")
        # 手で書き換えたら巡回状態は無効になり、通常補完に戻る
        word, cands, index, _ = complete_word("gr", NAMES, state)
        self.assertEqual(word, "grep")

    def test_empty_word_lists_all(self):
        word, cands, index, _ = complete_word("", NAMES)
        self.assertEqual(word, "")
        self.assertEqual(cands, sorted(NAMES))


class TestFormatHint(unittest.TestCase):
    def test_marks_selected(self):
        self.assertEqual(
            format_completion_hint(["save", "saveas"], 1),
            "save [saveas]")

    def test_no_selection(self):
        self.assertEqual(
            format_completion_hint(["save", "saveas"]), "save saveas")

    def test_truncates_around_selection(self):
        cands = [f"cmd{i:02d}" for i in range(30)]
        hint = format_completion_hint(cands, 15, max_width=40)
        self.assertIn("[cmd15]", hint)
        self.assertLessEqual(len(hint), 44)
        self.assertTrue(hint.startswith("..."))
        self.assertTrue(hint.endswith("..."))

    def test_empty(self):
        self.assertEqual(format_completion_hint([]), "")


class TestPathCandidates(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        for name in ("alpha.py", "alpine.txt", "beta.py", ".hidden"):
            open(os.path.join(self.dir, name), "w").close()
        os.mkdir(os.path.join(self.dir, "subdir"))
        open(os.path.join(self.dir, "subdir", "inner.py"), "w").close()

    def test_prefix_match(self):
        self.assertEqual(
            path_completion_candidates("alp", self.dir),
            ["alpha.py", "alpine.txt"])

    def test_directory_gets_slash(self):
        self.assertEqual(
            path_completion_candidates("sub", self.dir), ["subdir/"])

    def test_inside_directory(self):
        self.assertEqual(
            path_completion_candidates("subdir/in", self.dir),
            ["subdir/inner.py"])

    def test_hidden_only_when_dot(self):
        self.assertNotIn(
            ".hidden", path_completion_candidates("", self.dir))
        self.assertEqual(
            path_completion_candidates(".h", self.dir), [".hidden"])

    def test_missing_directory(self):
        self.assertEqual(
            path_completion_candidates("nope/x", self.dir), [])


if __name__ == "__main__":
    unittest.main()
