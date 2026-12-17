import os
import tempfile
import unittest

from caffee_features import (
    load_session,
    sanitize_config,
    save_session,
    session_restore_mode,
)


class SessionRestoreModeTest(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(session_restore_mode(True), "manual")
        self.assertEqual(session_restore_mode("auto"), "auto")
        self.assertEqual(session_restore_mode(" AUTO "), "auto")
        self.assertEqual(session_restore_mode(False), "off")
        self.assertEqual(session_restore_mode("off"), "off")
        self.assertEqual(session_restore_mode("manual"), "manual")
        self.assertEqual(session_restore_mode(None), "manual")
        self.assertEqual(session_restore_mode(123), "manual")

    def test_sanitize_keeps_auto_and_bool(self):
        defaults = {"session_restore": True}
        self.assertEqual(
            sanitize_config({"session_restore": "auto"}, defaults)["session_restore"],
            "auto")
        self.assertEqual(
            sanitize_config({"session_restore": False}, defaults)["session_restore"],
            False)
        self.assertEqual(
            sanitize_config({"session_restore": "bogus"}, defaults)["session_restore"],
            True)

    def test_pinned_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "a.txt")
            with open(target, "w") as f:
                f.write("hello\n")
            path = os.path.join(d, "session.json")
            save_session(path, [{"filename": target, "cursor_y": 0,
                                 "cursor_x": 1, "scroll_offset": 0,
                                 "pinned": True}], 0)
            session = load_session(path)
            self.assertTrue(session["tabs"][0]["pinned"])


if __name__ == "__main__":
    unittest.main()
