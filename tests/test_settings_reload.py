"""設定ファイルの作成・再読み込み・保存の食い違いのテスト。"""
import copy
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
try:
    from test_plugins import make_editor
except ImportError:  # python -m unittest tests.test_settings_reload
    from tests.test_plugins import make_editor


class SettingsFileMixin:
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        patcher = mock.patch.object(
            caffee, "get_config_dir", lambda: self.tmp)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.setting_file = os.path.join(self.tmp, "setting.json")

    def write_setting(self, data):
        with open(self.setting_file, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def read_setting(self):
        with open(self.setting_file, encoding="utf-8") as f:
            return json.load(f)

    def make(self):
        ed = make_editor()
        ed.init_colors = lambda: None
        ed.redraw_screen = lambda: None
        ed.settings_manager = caffee.SettingsManager(
            ed.config, ed._plugin_config_defaults,
            ed._plugin_templates)
        ed.keybinding_settings_manager = \
            caffee.KeybindingSettingsManager(ed)
        return ed


class TestCreateDefaultSettings(SettingsFileMixin, unittest.TestCase):
    def test_memory_config_synced_and_save_does_not_revert(self):
        ed = self.make()
        ed.config["tab_width"] = 8
        ed.register_config("my_key", "plugin-default")
        ed.config["my_key"] = "user-value"
        ed._prompt_for_confirmation = lambda msg: True
        self.write_setting({"tab_width": 8, "my_key": "user-value"})

        ed._create_default_settings_file()

        # ファイルはデフォルト、メモリもデフォルトに揃う
        self.assertEqual(self.read_setting()["tab_width"],
                         caffee.DEFAULT_CONFIG["tab_width"])
        self.assertEqual(ed.config["tab_width"],
                         caffee.DEFAULT_CONFIG["tab_width"])
        # プラグイン登録キーは登録デフォルトに戻る
        self.assertEqual(ed.config["my_key"], "plugin-default")
        # 設定画面で保存しても古い値が書き戻らない
        self.assertIn("saved", ed.settings_manager.save_settings())
        saved = self.read_setting()
        self.assertNotIn("tab_width", saved)
        self.assertNotIn("my_key", saved)

    def test_cancel_keeps_everything(self):
        ed = self.make()
        ed.config["tab_width"] = 8
        ed._prompt_for_confirmation = lambda msg: False
        self.write_setting({"tab_width": 8})
        ed._create_default_settings_file()
        self.assertEqual(ed.config["tab_width"], 8)
        self.assertEqual(self.read_setting(), {"tab_width": 8})


class TestReloadConfig(SettingsFileMixin, unittest.TestCase):
    def test_deleted_plugin_key_reverts_to_registered_default(self):
        ed = self.make()
        ed.register_config("my_key", "plugin-default")
        ed.config["my_key"] = "user-value"
        self.write_setting({})  # キーを消した
        ed.reload_config()
        self.assertEqual(ed.config["my_key"], "plugin-default")

    def test_deleted_unknown_key_disappears(self):
        ed = self.make()
        ed.config["leftover_key"] = "old"
        self.write_setting({})
        ed.reload_config()
        self.assertNotIn("leftover_key", ed.config)

    def test_user_plugin_value_survives_reload(self):
        ed = self.make()
        ed.register_config("my_key", "plugin-default")
        self.write_setting({"my_key": "from-file"})
        ed.reload_config()
        self.assertEqual(ed.config["my_key"], "from-file")

    def test_plugin_template_restored_after_user_template_deleted(self):
        ed = self.make()
        ed.register_template("python", "PLUGIN TEMPLATE")
        ed.config["templates"]["python"] = "USER TEMPLATE"
        ed._user_template_languages = {"python"}
        self.write_setting({})
        ed.reload_config()
        self.assertEqual(ed.config["templates"]["python"],
                         "PLUGIN TEMPLATE")

    def test_user_template_wins_on_reload(self):
        ed = self.make()
        ed.register_template("python", "PLUGIN TEMPLATE")
        self.write_setting({"templates": {"python": "USER TEMPLATE"}})
        ed.reload_config()
        self.assertEqual(ed.config["templates"]["python"],
                         "USER TEMPLATE")

    def test_settings_save_does_not_resurrect_deleted_key(self):
        ed = self.make()
        ed.register_config("my_key", "plugin-default")
        ed.config["my_key"] = "user-value"
        self.write_setting({})
        ed.reload_config()
        ed.settings_manager.save_settings()
        self.assertNotIn("my_key", self.read_setting())


class TestUserConfigDiff(unittest.TestCase):
    def test_diff_only(self):
        config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        config["tab_width"] = 8
        config["my_key"] = "plugin-default"
        config["other_key"] = "changed"
        config["templates"]["python"] = "PLUGIN TEMPLATE"
        config["templates"]["go"] = "USER TEMPLATE"
        diff = caffee.user_config_diff(
            config,
            plugin_defaults={"my_key": "plugin-default",
                             "other_key": "default"},
            plugin_templates={"python": "PLUGIN TEMPLATE"})
        self.assertEqual(diff["tab_width"], 8)
        self.assertNotIn("my_key", diff)
        self.assertEqual(diff["other_key"], "changed")
        self.assertEqual(diff["templates"], {"go": "USER TEMPLATE"})


if __name__ == "__main__":
    unittest.main()
