"""マクロ式の上限、Nerd Font インストール、Python 対応範囲の回帰テスト。"""
import io
import os
import tempfile
import unittest
from unittest import mock

import caffee


class TestMacroExpression(unittest.TestCase):
    def setUp(self):
        self.macro = caffee.MacroManager(editor=mock.Mock())

    def test_basic_arithmetic(self):
        self.assertEqual(self.macro._eval_expression("1 + 2 * 3"), 7)
        self.assertEqual(self.macro._eval_expression("(1 + 2) * 3"), 9)
        self.assertEqual(self.macro._eval_expression("10 // 3"), 3)
        self.assertEqual(self.macro._eval_expression("10 % 3"), 1)
        self.assertEqual(self.macro._eval_expression("-5 + 2"), -3)
        self.assertEqual(self.macro._eval_expression("1.5 * 2"), 3.0)

    def test_comparison_and_logic(self):
        self.assertIs(self.macro._eval_expression("1 < 2"), True)
        self.assertIs(self.macro._eval_expression("1 < 2 < 3"), True)
        self.assertIs(self.macro._eval_expression("2 <= 1"), False)
        self.assertIs(self.macro._eval_expression("1 != 2"), True)

    def test_variables(self):
        self.macro.variables = {"x": 4, "long_name": 10}
        self.assertEqual(self.macro._eval_expression("x * long_name"), 40)

    def test_reasonable_power_still_works(self):
        self.assertEqual(self.macro._eval_expression("2 ** 10"), 1024)
        self.assertEqual(self.macro._eval_expression("9 ** 9"), 387420489)

    def test_huge_power_does_not_hang(self):
        # 巨大整数の計算に入らず、文字列のまま返る
        self.assertEqual(self.macro._eval_expression("9**9**9"), "9**9**9")
        self.assertEqual(self.macro._eval_expression("10**100"), "10**100")
        self.assertEqual(self.macro._eval_expression("2**64"), "2**64")

    def test_huge_literal_and_result_rejected(self):
        self.assertEqual(
            self.macro._eval_expression("99999999999999999999"),
            "99999999999999999999")
        self.assertEqual(
            self.macro._eval_expression("10000000000 * 1000000000"),
            "10000000000 * 1000000000")

    def test_non_numeric_returns_string(self):
        self.assertEqual(self.macro._eval_expression("hello"), "hello")
        self.assertEqual(self.macro._eval_expression("1/0"), "1/0")


def _fake_editor():
    editor = object.__new__(caffee.Editor)
    editor._draw_message = mock.Mock()
    return editor


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


TTF = b"\x00\x01\x00\x00" + b"\x00" * 100


class TestInstallNerdFont(unittest.TestCase):
    def test_linux_install_uses_current_url_timeout_and_fccache(self):
        editor = _fake_editor()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(caffee.platform, "system",
                                   return_value="Linux"), \
                    mock.patch.dict(os.environ, {"XDG_DATA_HOME": tmp}), \
                    mock.patch.object(
                        caffee.urllib.request, "urlopen",
                        return_value=_FakeResponse(TTF)) as urlopen, \
                    mock.patch.object(caffee.subprocess, "run") as run:
                self.assertTrue(editor._install_nerd_font())

            url = urlopen.call_args[0][0]
            # 旧パス (patched-fonts/Hack/Regular/...) は 404
            self.assertIn("patched-fonts/Hack/HackNerdFont-Regular.ttf", url)
            self.assertNotIn("/Regular/", url)
            self.assertEqual(urlopen.call_args[1].get("timeout"), 30)

            font_path = os.path.join(tmp, "fonts", "HackNerdFont-Regular.ttf")
            with open(font_path, "rb") as f:
                self.assertEqual(f.read(), TTF)
            # 一時ファイルが残っていない
            self.assertEqual(os.listdir(os.path.join(tmp, "fonts")),
                             ["HackNerdFont-Regular.ttf"])
            run.assert_called_once()
            self.assertEqual(run.call_args[0][0][:2], ["fc-cache", "-f"])
            self.assertEqual(run.call_args[1].get("timeout"), 60)

    def test_failed_download_keeps_existing_font(self):
        editor = _fake_editor()
        with tempfile.TemporaryDirectory() as tmp:
            font_dir = os.path.join(tmp, "fonts")
            os.makedirs(font_dir)
            font_path = os.path.join(font_dir, "HackNerdFont-Regular.ttf")
            with open(font_path, "wb") as f:
                f.write(b"old-font")
            with mock.patch.object(caffee.platform, "system",
                                   return_value="Linux"), \
                    mock.patch.dict(os.environ, {"XDG_DATA_HOME": tmp}), \
                    mock.patch.object(
                        caffee.urllib.request, "urlopen",
                        return_value=_FakeResponse(b"<html>404</html>")):
                self.assertFalse(editor._install_nerd_font())
            with open(font_path, "rb") as f:
                self.assertEqual(f.read(), b"old-font")
            self.assertEqual(os.listdir(font_dir),
                             ["HackNerdFont-Regular.ttf"])

    def test_download_error_returns_false(self):
        editor = _fake_editor()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(caffee.platform, "system",
                                   return_value="Linux"), \
                    mock.patch.dict(os.environ, {"XDG_DATA_HOME": tmp}), \
                    mock.patch.object(
                        caffee.urllib.request, "urlopen",
                        side_effect=OSError("no network")):
                self.assertFalse(editor._install_nerd_font())


class TestPythonSupportRange(unittest.TestCase):
    def test_requires_python_is_310(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "pyproject.toml"),
                  encoding="utf-8") as f:
            self.assertIn('requires-python = ">=3.10"', f.read())
        for name in ("README.md", "ja-README.md"):
            with open(os.path.join(root, name), encoding="utf-8") as f:
                self.assertNotIn("3.8", f.read(), name)


if __name__ == "__main__":
    unittest.main()
