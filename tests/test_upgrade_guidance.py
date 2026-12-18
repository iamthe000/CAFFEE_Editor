"""アップデート確認の競合と、インストール方法別の案内のテスト。"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_state import (
    detect_install_method,
    parse_pip_upgrade_result,
    save_json,
    update_check_failed_message,
    update_notice_message,
    upgrade_guidance_message,
)
try:
    from test_plugins import make_editor
except ImportError:
    from tests.test_plugins import make_editor


class TestDetectInstallMethod(unittest.TestCase):
    def test_pipx_path(self):
        self.assertEqual(
            detect_install_method(
                "/home/u/.local/pipx/venvs/caffee/bin/python", {}),
            "pipx")
        self.assertEqual(
            detect_install_method(
                r"C:\Users\u\pipx\venvs\caffee\Scripts\python.exe", {}),
            "pipx")

    def test_uv_path(self):
        self.assertEqual(
            detect_install_method(
                "/home/u/.local/share/uv/tools/caffee/bin/python", {}),
            "uv")

    def test_env_dirs(self):
        self.assertEqual(
            detect_install_method(
                "/opt/tools/caffee/bin/python",
                {"UV_TOOL_DIR": "/opt/tools"}),
            "uv")
        self.assertEqual(
            detect_install_method(
                "/opt/px/venvs/caffee/bin/python",
                {"PIPX_HOME": "/opt/px"}),
            "pipx")

    def test_plain_venv_and_system(self):
        self.assertIsNone(detect_install_method(
            "/home/u/venv/bin/python", {}))
        self.assertIsNone(detect_install_method(
            "/usr/bin/python3", {}))
        # 名前に pipx を含むだけのディレクトリは誤検出しない
        self.assertIsNone(detect_install_method(
            "/home/u/pipx-notes/venv/bin/python", {}))


class TestUpdateNoticeMessage(unittest.TestCase):
    def test_default_mentions_upgrade_command(self):
        self.assertIn(":upgrade", update_notice_message("9.9.9"))

    def test_frozen_does_not_mention_upgrade_command(self):
        msg = update_notice_message("9.9.9", frozen=True)
        self.assertNotIn(":upgrade", msg)
        self.assertIn("standalone binary", msg)

    def test_pipx_and_uv_guidance(self):
        self.assertIn("pipx upgrade caffee",
                      update_notice_message(
                          "9.9.9", install_method="pipx"))
        self.assertIn("uv tool upgrade caffee",
                      update_notice_message(
                          "9.9.9", install_method="uv"))
        self.assertNotIn(
            ":upgrade",
            update_notice_message("9.9.9", install_method="pipx"))

    def test_failed_message_mentions_later_startup(self):
        self.assertIn("later startup", update_check_failed_message())


class TestParsePipUpgradeResult(unittest.TestCase):
    def test_no_pip_guidance(self):
        ok, msg = parse_pip_upgrade_result(
            1, "", "/x/bin/python: No module named pip")
        self.assertFalse(ok)
        self.assertIn("pipx upgrade caffee", msg)
        self.assertIn("uv tool upgrade caffee", msg)

    def test_pep668_guidance_mentions_uv(self):
        ok, msg = parse_pip_upgrade_result(
            1, "", "externally-managed-environment")
        self.assertFalse(ok)
        self.assertIn("pipx upgrade caffee", msg)
        self.assertIn("uv tool upgrade", msg)


class TestUpgradeCommandGuidance(unittest.TestCase):
    def test_pipx_install_does_not_run_pip(self):
        ed = make_editor()
        with mock.patch.object(caffee, "detect_install_method",
                               lambda: "pipx"), \
                mock.patch.object(caffee.threading, "Thread") as thread:
            ed._command_upgrade()
        thread.assert_not_called()
        self.assertIn("pipx upgrade caffee", ed.status_message)
        self.assertFalse(ed._upgrade_running)

    def test_frozen_guidance(self):
        ed = make_editor()
        with mock.patch.object(caffee, "is_frozen_executable",
                               lambda: True):
            ed._command_upgrade()
        self.assertIn("standalone binary", ed.status_message)


class TestUpdateCheckGuard(unittest.TestCase):
    def test_no_duplicate_workers(self):
        ed = make_editor()
        ed.config["check_updates"] = True
        tmp = tempfile.mkdtemp()
        calls = []

        def slow_fetch(timeout=3):
            calls.append(True)
            time.sleep(0.3)
            return None

        with mock.patch.object(caffee, "get_config_dir",
                               lambda: tmp), \
                mock.patch.object(caffee, "fetch_latest_stable_version",
                                  slow_fetch):
            ed._start_update_check()
            ed._start_update_check()
            ed._start_update_check()
            deadline = time.time() + 5
            while ed._update_check_running and time.time() < deadline:
                time.sleep(0.02)
        self.assertEqual(len(calls), 1)
        self.assertFalse(ed._update_check_running)


class TestSaveJsonConcurrency(unittest.TestCase):
    def test_same_process_threads_do_not_steal_tmp_file(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "state.json")
        results = []

        def write(n):
            for i in range(30):
                results.append(save_json(path, {"n": n, "i": i}))

        threads = [threading.Thread(target=write, args=(n,))
                   for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertTrue(all(results))
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertIn(data["n"], range(4))
        # 一時ファイルが残っていない
        self.assertEqual(os.listdir(tmp), ["state.json"])

    def test_bare_filename(self):
        tmp = tempfile.mkdtemp()
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            self.assertTrue(save_json("bare.json", {"a": 1}))
            with open("bare.json", encoding="utf-8") as f:
                self.assertEqual(json.load(f), {"a": 1})
        finally:
            os.chdir(cwd)


class TestPackaging(unittest.TestCase):
    def read(self, name):
        path = os.path.join(os.path.dirname(__file__), "..", name)
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_windows_curses_dependency(self):
        text = self.read("pyproject.toml")
        self.assertIn(
            "windows-curses; sys_platform == 'win32'", text)

    def test_no_placeholder_email(self):
        self.assertNotIn("your_email@example.com",
                         self.read("pyproject.toml"))

    def test_features_shim_not_in_wheel(self):
        self.assertNotIn("/caffee_features.py",
                         self.read("pyproject.toml"))


if __name__ == "__main__":
    unittest.main()
