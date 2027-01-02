"""監査で見つかった細かい不具合の回帰テスト。"""
import copy
import os
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_encoding import decode_bytes, encode_text
from caffee_external import DEFAULT_FORMATTERS, command_for
from caffee_files import write_file_bytes
from caffee_keybindings import (
    default_key_suppressed, parse_key_spec, resolve_keybindings)
from caffee_lsp import apply_text_edits_to_lines
from caffee_multicursor import (
    delete_backward, delete_forward, make_cursor, rect_cursors,
    select_next_occurrence)
from caffee_state import sanitize_config


class TestWriteFileBytes(unittest.TestCase):
    def test_preserves_mode_symlink_hardlink(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.sh")
            with open(path, "w") as f:
                f.write("old")
            os.chmod(path, 0o751)
            link = os.path.join(d, "link.sh")
            os.symlink(path, link)
            write_file_bytes(link, b"new")
            self.assertTrue(os.path.islink(link))
            with open(path) as f:
                self.assertEqual(f.read(), "new")
            self.assertEqual(
                stat.S_IMODE(os.stat(path).st_mode), 0o751)
            hard = os.path.join(d, "hard.sh")
            os.link(path, hard)
            write_file_bytes(path, b"newer")
            with open(hard) as f:
                self.assertEqual(f.read(), "newer")
            self.assertEqual(os.stat(path).st_ino,
                             os.stat(hard).st_ino)

    def test_existing_tmp_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.py")
            with open(path, "w") as f:
                f.write("old")
            tmp = path + ".caffee-edit-tmp"
            with open(tmp, "w") as f:
                f.write("keep")
            write_file_bytes(path, b"new")
            with open(tmp) as f:
                self.assertEqual(f.read(), "keep")


class TestRectDelete(unittest.TestCase):
    def test_backspace_short_line_no_padding(self):
        lines = ["abcdef", "ab", "abcdef"]
        cursors, primary = rect_cursors(lines, 0, 4, 2, 4)
        new_lines, _c, _p = delete_backward(lines, cursors, primary)
        self.assertEqual(new_lines, ["abcef", "ab", "abcef"])

    def test_delete_short_line_no_join(self):
        lines = ["abcdef", "ab", "abcdef"]
        cursors, primary = rect_cursors(lines, 0, 4, 2, 4)
        new_lines, _c, _p = delete_forward(lines, cursors, primary)
        self.assertEqual(new_lines, ["abcdf", "ab", "abcdf"])


class TestEncodingRoundTrip(unittest.TestCase):
    def test_be_round_trip(self):
        for encoding, bom in (
                ("utf-16-be", b"\xfe\xff"),
                ("utf-32-be", b"\x00\x00\xfe\xff"),
                ("utf-16-le", b"\xff\xfe"),
                ("utf-32-le", b"\xff\xfe\x00\x00")):
            raw = bom + "あい\n".encode(encoding)
            text, enc, has_bom, _label = decode_bytes(raw)
            self.assertEqual(enc, encoding)
            self.assertTrue(has_bom)
            self.assertEqual(encode_text(text, enc, has_bom), raw)


class TestKeybindingsMove(unittest.TestCase):
    def test_shift_fkey_spec(self):
        self.assertEqual(parse_key_spec("S-F12"), ("sfkey", 12))
        self.assertEqual(parse_key_spec("Shift+F12"), ("sfkey", 12))

    def test_default_suppressed_after_move(self):
        bindings = resolve_keybindings(
            {"save": "^S", "lsp_references": "F5",
             "quit_editor": "M-q"})
        self.assertTrue(default_key_suppressed(bindings, key_code=15))
        self.assertFalse(default_key_suppressed(bindings, key_code=19))
        self.assertTrue(
            default_key_suppressed(bindings, shift_fkey=12))
        self.assertTrue(default_key_suppressed(bindings, alt_char="x"))
        self.assertFalse(default_key_suppressed(bindings, alt_char="q"))

    def test_same_key_not_suppressed(self):
        bindings = resolve_keybindings({"save": "^O"})
        self.assertFalse(default_key_suppressed(bindings, key_code=15))


class TestFormatterLanguageKey(unittest.TestCase):
    def test_language_key_and_disable(self):
        self.assertEqual(
            command_for({"python": "black -"}, "x.py", "python",
                        DEFAULT_FORMATTERS), "black -")
        self.assertIsNone(
            command_for({"python": False}, "x.py", "python",
                        DEFAULT_FORMATTERS))
        self.assertIsNone(
            command_for({".py": None}, "x.py", "python",
                        DEFAULT_FORMATTERS))

    def test_sanitize_keeps_false_null(self):
        cfg = sanitize_config(
            {"formatters": {"python": False, ".py": None}},
            {"formatters": {}})
        self.assertEqual(cfg["formatters"],
                         {"python": False, ".py": None})


class TestSettingsExclusion(unittest.TestCase):
    def test_dict_items_not_listed(self):
        config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        manager = caffee.SettingsManager(config)
        keys = [item["key"] for item in manager.items]
        for key in ("formatters", "linters", "keybindings"):
            self.assertNotIn(key, keys)


class TestJapaneseWordNext(unittest.TestCase):
    def test_katakana_word(self):
        lines = ["これはテストです", "テストとテスト"]
        cursors, primary, text = select_next_occurrence(
            lines, [make_cursor(0, 4)], 0)
        self.assertEqual(text, "テスト")
        cursors, primary, text = select_next_occurrence(
            lines, cursors, primary)
        self.assertEqual(len(cursors), 2)
        cursors, primary, text = select_next_occurrence(
            lines, cursors, primary)
        self.assertEqual(len(cursors), 3)


class TestLspCrlfNewText(unittest.TestCase):
    def test_crlf_normalized(self):
        lines = ["foo = 1"]
        edits = [{"start": (0, 0), "end": (0, 3),
                  "new_text": "bar\r\nbaz"}]
        new_lines, error = apply_text_edits_to_lines(lines, edits)
        self.assertIsNone(error)
        self.assertEqual(new_lines, ["bar", "baz = 1"])
        self.assertFalse(any("\r" in line for line in new_lines))


if __name__ == "__main__":
    unittest.main()
