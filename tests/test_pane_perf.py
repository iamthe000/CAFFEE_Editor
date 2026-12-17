"""ペイン切替高速化 (ESCDELAY / Shift+Up / 描画・取り込み) のテスト。"""
import curses
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_features import count_characters


class TestShiftUp(unittest.TestCase):
    def test_key_sr_is_shift_up(self):
        self.assertTrue(caffee.Editor._is_shift_up(object(), curses.KEY_SR))

    def test_plain_up_is_not_shift_up(self):
        self.assertFalse(caffee.Editor._is_shift_up(object(), curses.KEY_UP))
        self.assertFalse(caffee.Editor._is_shift_up(object(), curses.KEY_DOWN))


class TestCountCharacters(unittest.TestCase):
    def test_count(self):
        self.assertEqual(count_characters(["abc", "", "de"]), 5)
        self.assertEqual(count_characters([]), 0)


class TestExplorerCountsCache(unittest.TestCase):
    def test_counts_cached_on_refresh(self):
        class FakeEditor:
            config = {}
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "sub"))
            for name in ("a.txt", "b.txt"):
                open(os.path.join(d, name), "w").close()
            exp = caffee.FileExplorer(FakeEditor(), d)
            self.assertEqual(exp._dirs_count, 1)
            self.assertEqual(exp._files_count, 2)


@unittest.skipUnless(hasattr(os, "pipe"), "pipe required")
class TestTerminalReadOutput(unittest.TestCase):
    def test_drains_large_output_in_one_call(self):
        term = caffee.Terminal.__new__(caffee.Terminal)
        term.lines = []
        term.scroll_offset = 0
        term.buffer_limit = 1000
        r, w = os.pipe()
        os.set_blocking(r, False)
        term.master_fd = r
        payload = ("x" * 100 + "\n") * 500  # 約50KB (旧実装は1KBずつ)
        os.write(w, payload.encode())
        self.assertTrue(term.read_output())
        self.assertGreaterEqual(len(term.lines), 500)
        os.close(w)
        os.close(r)

    def test_idle_returns_false(self):
        term = caffee.Terminal.__new__(caffee.Terminal)
        term.lines = []
        term.buffer_limit = 1000
        r, w = os.pipe()
        os.set_blocking(r, False)
        term.master_fd = r
        self.assertFalse(term.read_output())
        os.close(w)
        os.close(r)


if __name__ == "__main__":
    unittest.main()
