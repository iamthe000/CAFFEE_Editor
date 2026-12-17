"""アップデート確認 (バージョン比較 / PyPIレスポンス解釈) のテスト。"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_features import (
    fetch_latest_stable_version,
    is_prerelease,
    latest_stable_from_pypi,
    load_update_state,
    parse_version,
    save_update_state,
    should_check_update,
    update_available,
)


class TestParseVersion(unittest.TestCase):
    def test_ordering(self):
        ordered = [
            "1.0.dev1", "1.0a1.dev1", "1.0a1", "1.0a2", "1.0b1",
            "1.0rc1", "1.0", "1.0.post1", "1.0.1", "1.1", "2.0",
            "2.11.0", "2.12.0b1", "2.12.0", "2.12.0.post1", "10.0",
        ]
        keys = [parse_version(v) for v in ordered]
        self.assertTrue(all(k is not None for k in keys))
        self.assertEqual(keys, sorted(keys))

    def test_beta_before_stable(self):
        self.assertLess(parse_version("2.12.0b1"), parse_version("2.12.0"))
        self.assertLess(parse_version("2.11.0"), parse_version("2.12.0b1"))

    def test_equal_forms(self):
        self.assertEqual(parse_version("1.0"), parse_version("1.0.0"))
        self.assertEqual(parse_version("1.0-rc1"), parse_version("1.0rc1"))

    def test_epoch_and_local(self):
        self.assertGreater(parse_version("1!1.0"), parse_version("2.0"))
        self.assertGreater(parse_version("1.0+local"), parse_version("1.0"))

    def test_invalid(self):
        for bad in ["", "abc", "1..2", None, 123]:
            self.assertIsNone(parse_version(bad))


class TestIsPrerelease(unittest.TestCase):
    def test_prereleases(self):
        for v in ["2.12.0b1", "1.0a1", "1.0rc2", "1.0.dev3", "garbage"]:
            self.assertTrue(is_prerelease(v), v)

    def test_stable(self):
        for v in ["2.12.0", "1.0.post1", "0.1"]:
            self.assertFalse(is_prerelease(v), v)


def _pypi(releases, info_version=None):
    data = {"releases": {v: [{"filename": "x.whl"}] for v in releases}}
    if info_version is not None:
        data["info"] = {"version": info_version}
    return data


class TestLatestStable(unittest.TestCase):
    def test_picks_latest_stable_ignoring_prerelease(self):
        data = _pypi(["2.10.6", "2.11.0", "2.12.0b1", "2.13.0a1"])
        self.assertEqual(latest_stable_from_pypi(data), "2.11.0")

    def test_skips_empty_and_yanked(self):
        data = {"releases": {
            "2.11.0": [{"filename": "x.whl"}],
            "2.12.0": [],
            "2.13.0": [{"filename": "y.whl", "yanked": True}],
        }}
        self.assertEqual(latest_stable_from_pypi(data), "2.11.0")

    def test_fallback_to_info(self):
        self.assertEqual(
            latest_stable_from_pypi({"info": {"version": "2.11.0"}}), "2.11.0")
        self.assertIsNone(
            latest_stable_from_pypi({"info": {"version": "2.12.0b1"}}))

    def test_garbage(self):
        for bad in [None, [], {}, {"releases": "x"}]:
            self.assertIsNone(latest_stable_from_pypi(bad))


class TestUpdateAvailable(unittest.TestCase):
    def test_cases(self):
        self.assertTrue(update_available("2.12.0b1", "2.12.0"))
        self.assertTrue(update_available("2.11.0", "2.12.0"))
        self.assertFalse(update_available("2.12.0b1", "2.11.0"))
        self.assertFalse(update_available("2.12.0", "2.12.0"))
        self.assertFalse(update_available("2.12.0", "2.13.0b1"))
        self.assertFalse(update_available("2.12.0", None))


class TestCheckIntervalAndState(unittest.TestCase):
    def test_should_check(self):
        now = 1_000_000.0
        self.assertTrue(should_check_update(None, now))
        self.assertTrue(should_check_update("x", now))
        self.assertFalse(should_check_update(now - 3600, now))
        self.assertTrue(should_check_update(now - 90000, now))

    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "update_check.json")
            self.assertEqual(load_update_state(path), {})
            self.assertTrue(save_update_state(path, 123.0, "2.12.0"))
            state = load_update_state(path)
            self.assertEqual(state["last_checked"], 123.0)
            self.assertEqual(state["latest_version"], "2.12.0")


class TestFetch(unittest.TestCase):
    def test_fetch_with_mock_opener(self):
        payload = json.dumps(_pypi(["2.11.0", "2.12.0b1"])).encode()
        result = fetch_latest_stable_version(
            opener=lambda url, timeout: payload)
        self.assertEqual(result, "2.11.0")

    def test_fetch_failure_is_silent(self):
        def boom(url, timeout):
            raise OSError("offline")
        self.assertIsNone(fetch_latest_stable_version(opener=boom))
        self.assertIsNone(fetch_latest_stable_version(
            opener=lambda url, timeout: b"not json"))


if __name__ == "__main__":
    unittest.main()


from caffee_features import (
    build_upgrade_command,
    parse_pip_upgrade_result,
    update_notice_message,
)


class TestUpgradeCommand(unittest.TestCase):
    def test_notice_message_is_english(self):
        msg = update_notice_message("2.12.0")
        self.assertEqual(
            msg,
            "caffee 2.12.0 is available. Run :upgrade (Ctrl+P) to update.")

    def test_build_command(self):
        self.assertEqual(
            build_upgrade_command("/usr/bin/python3"),
            ["/usr/bin/python3", "-m", "pip", "install", "--no-input",
             "--disable-pip-version-check", "--upgrade", "caffee"])

    def test_build_command_defaults_to_sys_executable(self):
        self.assertEqual(build_upgrade_command()[0], sys.executable)

    def test_parse_success_with_version(self):
        ok, msg = parse_pip_upgrade_result(
            0, "Successfully installed caffee-2.12.0\n", "")
        self.assertTrue(ok)
        self.assertEqual(
            msg, "Updated to caffee 2.12.0. Please restart CAFFEE.")

    def test_parse_already_up_to_date(self):
        ok, msg = parse_pip_upgrade_result(
            0, "Requirement already satisfied: caffee\n", "")
        self.assertTrue(ok)
        self.assertEqual(msg, "caffee is already up to date.")

    def test_parse_failure_uses_last_stderr_line(self):
        ok, msg = parse_pip_upgrade_result(
            1, "", "line one\nERROR: No matching distribution found\n")
        self.assertFalse(ok)
        self.assertEqual(
            msg, "Upgrade failed: ERROR: No matching distribution found")

    def test_parse_failure_without_stderr(self):
        ok, msg = parse_pip_upgrade_result(2, "", "")
        self.assertFalse(ok)
        self.assertIn("code 2", msg)
