"""起動失敗・内部例外時に終了コードが非0になることの回帰テスト。"""
import curses
import os
import unittest
from unittest import mock

import caffee


class TestExitCode(unittest.TestCase):
    def test_dumb_terminal_returns_nonzero(self):
        with mock.patch.dict(os.environ, {"TERM": "dumb"}):
            self.assertEqual(caffee.start_app(), 1)

    def test_curses_error_returns_nonzero(self):
        with mock.patch.dict(os.environ, {"TERM": "xterm"}), \
                mock.patch.object(caffee.curses, "wrapper",
                                  side_effect=curses.error("boom")):
            self.assertEqual(caffee.start_app(), 1)

    def test_unexpected_error_returns_nonzero(self):
        with mock.patch.dict(os.environ, {"TERM": "xterm"}), \
                mock.patch.object(caffee.curses, "wrapper",
                                  side_effect=RuntimeError("boom")):
            self.assertEqual(caffee.start_app(), 1)

    def test_main_exception_code_propagates(self):
        # main() が例外で1を返したら start_app() も1を返す
        with mock.patch.dict(os.environ, {"TERM": "xterm"}), \
                mock.patch.object(caffee.curses, "wrapper", return_value=1):
            self.assertEqual(caffee.start_app(), 1)

    def test_normal_exit_returns_zero(self):
        with mock.patch.dict(os.environ, {"TERM": "xterm"}), \
                mock.patch.object(caffee.curses, "wrapper", return_value=0):
            self.assertEqual(caffee.start_app(), 0)

    def test_main_returns_one_on_editor_exception(self):
        with mock.patch.object(caffee, "Editor",
                               side_effect=RuntimeError("boom")), \
                mock.patch.object(caffee.curses, "raw"), \
                mock.patch.object(caffee.curses, "endwin"):
            self.assertEqual(caffee.main(mock.Mock(), 0.0), 1)

    def test_main_returns_zero_on_normal_exit(self):
        editor = mock.Mock()
        with mock.patch.object(caffee, "Editor", return_value=editor), \
                mock.patch.object(caffee.curses, "raw"):
            self.assertEqual(caffee.main(mock.Mock(), 0.0), 0)


if __name__ == "__main__":
    unittest.main()
