"""プラグイン読み込み・API・Plugin Manager のテスト。"""
import copy
import curses
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee


class FakeScr:
    def __init__(self, keys=(), height=24, width=80):
        self.keys = list(keys)
        self.height, self.width = height, width

    def getmaxyx(self):
        return self.height, self.width

    def addstr(self, y, x, text, attr=0):
        pass

    insstr = addstr

    def erase(self):
        pass

    clear = erase

    def refresh(self):
        pass

    def timeout(self, _ms):
        pass

    def nodelay(self, _flag):
        pass

    def move(self, y, x):
        pass

    def get_wch(self):
        if not self.keys:
            raise curses.error("no input")
        return self.keys.pop(0)


def make_editor(lines=("hello",)):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    ed.syntax_rules = copy.deepcopy(caffee.DEFAULT_SYNTAX_RULES)
    ed.build_commands = dict(caffee.DEFAULT_BUILD_COMMANDS)
    ed.tabs = [caffee.EditorTab(caffee.Buffer(list(lines)), None,
                                None, None)]
    ed.active_tab_idx = 0
    ed.height, ed.width = 24, 80
    ed.menu_height = ed.status_height = 1
    ed.header_height = ed.tab_bar_height = 1
    ed.show_explorer = ed.show_terminal = False
    ed.explorer_width, ed.terminal_height = 25, 7
    ed.active_pane = "editor"
    ed.status_message = ""
    ed.status_expire_time = None
    ed.clipboard = []
    ed.vim_mode = False
    ed.vim_state = "insert"
    ed.vim_last_key = None
    ed.vim_clipboard_type = "char"
    ed.stdscr = FakeScr()
    ed.should_exit = False
    ed.terminal = None
    ed.explorer = None
    ed.plugin_key_bindings = {}
    ed.plugin_commands = {}
    ed._plugin_config_defaults = {}
    ed._plugin_templates = {}
    ed._plugin_load_problems = []
    ed._user_template_languages = set()
    ed.git_branch = None
    ed._git_branch_cache = {}
    tmp = tempfile.mkdtemp()
    ed._recent_path = os.path.join(tmp, "recent.json")
    ed._session_path = os.path.join(tmp, "session.json")
    ed._search_history_path = os.path.join(tmp, "search.json")
    ed._search_history = []
    ed._search_history_meta = []
    ed._session_restore_pending = False
    ed._session_restored = False
    ed._pending_notices = []
    ed._pending_update_version = None
    ed._pending_upgrade_result = None
    ed._upgrade_running = False
    ed._update_check_running = False
    ed._last_session_save = time.time()
    ed._last_autosave = time.time()
    ed.commands = ed._build_commands()
    return ed


class PluginDirMixin:
    """一時ディレクトリにプラグインを置いて load_plugins する補助。"""

    def load(self, ed, files):
        tmp = tempfile.mkdtemp()
        plugin_dir = os.path.join(tmp, "plugins")
        os.makedirs(plugin_dir)
        for name, body in files.items():
            with open(os.path.join(plugin_dir, name), "w",
                      encoding="utf-8") as f:
                f.write(body)
        self.addCleanup(
            lambda: sys.path.remove(plugin_dir)
            if plugin_dir in sys.path else None)
        with mock.patch.object(caffee, "get_config_dir",
                               lambda: tmp):
            ed.load_plugins()
        return tmp


class TestPluginLoading(PluginDirMixin, unittest.TestCase):
    def test_error_not_hidden_by_success_notice(self):
        ed = make_editor()
        self.load(ed, {
            "a_bad.py": "def init(ed):\n    raise RuntimeError('boom')\n",
            "b_good.py": "def init(ed):\n    pass\n",
        })
        self.assertIn("Plugin load error (a_bad.py): boom",
                      ed.status_message)
        self.assertIn("Loaded 1 plugins", ed.status_message)

    def test_multiple_errors_queued(self):
        ed = make_editor()
        self.load(ed, {
            "a_bad.py": "def init(ed):\n    raise RuntimeError('one')\n",
            "b_bad.py": "def init(ed):\n    raise RuntimeError('two')\n",
        })
        self.assertIn("one", ed.status_message)
        self.assertIn("+1 more", ed.status_message)
        self.assertTrue(any("two" in n for n in ed._pending_notices))

    def test_helper_module_importable(self):
        ed = make_editor()
        self.load(ed, {
            "_helper_for_test.py": "VALUE = 42\n",
            "uses_helper.py": (
                "import _helper_for_test\n"
                "def init(ed):\n"
                "    ed.config['helper_value'] = "
                "_helper_for_test.VALUE\n"),
        })
        self.assertEqual(ed.config.get("helper_value"), 42)
        self.assertEqual(ed._plugin_load_problems, [])

    def test_failed_plugin_registrations_rolled_back(self):
        ed = make_editor()
        self.load(ed, {
            "bad.py": (
                "def init(ed):\n"
                "    ed.bind_key(ord('z'), lambda e: None)\n"
                "    ed.register_config('bad_key', 1)\n"
                "    raise RuntimeError('boom')\n"),
        })
        self.assertNotIn(ord("z"), ed.plugin_key_bindings)
        self.assertNotIn("bad_key", ed.config)
        self.assertNotIn("bad_key", ed._plugin_config_defaults)

    def test_missing_init_reported(self):
        ed = make_editor()
        self.load(ed, {"no_init.py": "VALUE = 1\n"})
        self.assertIn("no init(editor)", ed.status_message)

    def test_invalid_registration_reported_not_hidden(self):
        ed = make_editor()
        self.load(ed, {
            "a_invalid.py": (
                "def init(ed):\n"
                "    ed.register_syntax_rule('x', {})\n"),
            "b_good.py": "def init(ed):\n    pass\n",
        })
        self.assertIn("Invalid syntax rule", ed.status_message)


class TestPluginApi(unittest.TestCase):
    def test_bind_key_ord_and_str_and_invalid(self):
        ed = make_editor()
        func = lambda e: None
        self.assertTrue(ed.bind_key(ord("a"), func))
        self.assertTrue(ed.bind_key("b", func))
        self.assertEqual(set(ed.plugin_key_bindings),
                         {ord("a"), ord("b")})
        self.assertFalse(ed.bind_key("ab", func))
        self.assertFalse(ed.bind_key(ord("c"), "not callable"))
        self.assertIn("Invalid key binding", ed.status_message)

    def test_dispatch_char_input(self):
        ed = make_editor()
        called = []
        ed.bind_key(ord("a"), lambda e: called.append(True))
        # main_loop では印字可能文字は key_code=-1, char_input='a'
        self.assertTrue(ed._dispatch_plugin_key(-1, "a"))
        self.assertEqual(called, [True])
        self.assertFalse(ed._dispatch_plugin_key(-1, "b"))

    def test_register_command(self):
        ed = make_editor()
        seen = []
        self.assertTrue(ed.register_command(
            "hello_plugin", lambda e, *a: seen.append(a)))
        ed.execute_command("hello_plugin one two")
        self.assertEqual(seen, [("one", "two")])
        self.assertIn("hello_plugin", ed.commands)
        # 組み込みと同名は上書きしない
        self.assertFalse(ed.register_command(
            "save", lambda e: None))
        self.assertIn("already exists", ed.status_message)

    def test_register_config_user_value_wins(self):
        ed = make_editor()
        ed.config["my_key"] = "user"
        self.assertTrue(ed.register_config("my_key", "default"))
        self.assertEqual(ed.config["my_key"], "user")
        self.assertEqual(ed._plugin_config_defaults["my_key"],
                         "default")
        self.assertFalse(ed.register_config("tab_width", 99))
        self.assertIn("built in", ed.status_message)

    def test_register_template_user_value_wins(self):
        ed = make_editor()
        ed.config["templates"]["python"] = "USER"
        ed._user_template_languages = {"python"}
        self.assertTrue(ed.register_template("python", "PLUGIN"))
        self.assertEqual(ed.config["templates"]["python"], "USER")
        self.assertEqual(ed._plugin_templates["python"], "PLUGIN")


class TestPluginKeyPriorityInMainLoop(unittest.TestCase):
    def run_loop(self, ed, keys):
        ed.stdscr = FakeScr(keys)
        with mock.patch.object(curses, "color_pair", lambda n: 0), \
                mock.patch.object(curses, "curs_set", lambda n: 0):
            ed.main_loop()

    def test_ord_a_binding_beats_text_input(self):
        ed = make_editor(["hello"])
        called = []

        def on_a(editor):
            called.append(True)
            editor.should_exit = True

        ed.bind_key(ord("a"), on_a)
        self.run_loop(ed, ["a"])
        self.assertEqual(called, [True])
        self.assertEqual(ed.buffer.lines, ["hello"])

    def test_ctrl_s_binding_beats_global_shortcut(self):
        ed = make_editor(["hello"])
        called = []

        def on_ctrl_s(editor):
            called.append(True)
            editor.should_exit = True

        ed.bind_key(19, on_ctrl_s)  # Ctrl+S: 組み込みは新規タブ
        self.run_loop(ed, [19])
        self.assertEqual(called, [True])
        self.assertEqual(len(ed.tabs), 1)


class TestInitSeesConfigAndCommands(unittest.TestCase):
    def test_plugin_init_timing(self):
        tmp = tempfile.mkdtemp()
        plugin_dir = os.path.join(tmp, "plugins")
        os.makedirs(plugin_dir)
        with open(os.path.join(tmp, "setting.json"), "w",
                  encoding="utf-8") as f:
            json.dump({
                "tab_width": 8,
                "show_splash": False,
                "show_terminal_default": False,
                "show_explorer_default": False,
                "check_updates": False,
                "my_key": "user-value",
                "templates": {"python": "USER TEMPLATE"},
            }, f)
        with open(os.path.join(plugin_dir, "probe_plugin.py"), "w",
                  encoding="utf-8") as f:
            f.write(
                "SEEN = {}\n"
                "def init(ed):\n"
                "    SEEN['tab_width'] = ed.config.get('tab_width')\n"
                "    SEEN['has_save_command'] = 'save' in ed.commands\n"
                "    ed.register_config('my_key', 'plugin-default')\n"
                "    SEEN['my_key'] = ed.config.get('my_key')\n"
                "    ed.register_template('python', 'PLUGIN')\n"
                "    SEEN['template'] = ed.config['templates']['python']\n")
        self.addCleanup(
            lambda: sys.path.remove(plugin_dir)
            if plugin_dir in sys.path else None)
        self.addCleanup(lambda: sys.modules.pop("probe_plugin", None))
        with mock.patch.object(caffee, "get_config_dir", lambda: tmp), \
                mock.patch.object(caffee.Editor, "init_colors",
                                  lambda self: None), \
                mock.patch.object(
                    caffee.Editor, "_check_nerd_font_support",
                    lambda self: None), \
                mock.patch.object(caffee.Editor, "_get_git_branch",
                                  lambda self: None):
            ed = caffee.Editor(FakeScr(), None)
        seen = sys.modules["probe_plugin"].SEEN
        self.assertEqual(seen["tab_width"], 8)
        self.assertTrue(seen["has_save_command"])
        self.assertEqual(seen["my_key"], "user-value")
        self.assertEqual(seen["template"], "USER TEMPLATE")
        self.assertEqual(ed._plugin_load_problems, [])


class TestPluginManager(unittest.TestCase):
    def make_manager(self):
        tmp = tempfile.mkdtemp()
        return caffee.PluginManager(tmp)

    def write(self, path, body=""):
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)

    def test_underscore_files_not_listed_either_side(self):
        pm = self.make_manager()
        self.write(os.path.join(pm.plugin_dir, "_helper.py"))
        self.write(os.path.join(pm.disabled_dir, "_foo.py"))
        self.write(os.path.join(pm.plugin_dir, "real.py"))
        pm.refresh_list()
        self.assertEqual([i["name"] for i in pm.items], ["real.py"])

    def test_toggle_same_name_does_not_overwrite(self):
        pm = self.make_manager()
        self.write(os.path.join(pm.plugin_dir, "same.py"), "# active\n")
        self.write(os.path.join(pm.disabled_dir, "same.py"),
                   "# disabled\n")
        pm.refresh_list()
        pm.selected_index = 0  # 有効側
        msg = pm.toggle_current()
        self.assertIn("already exists", msg)
        with open(os.path.join(pm.disabled_dir, "same.py")) as f:
            self.assertEqual(f.read(), "# disabled\n")
        with open(os.path.join(pm.plugin_dir, "same.py")) as f:
            self.assertEqual(f.read(), "# active\n")

    def test_toggle_round_trip(self):
        pm = self.make_manager()
        self.write(os.path.join(pm.plugin_dir, "foo.py"))
        pm.refresh_list()
        self.assertIn("Restart", pm.toggle_current())
        self.assertEqual(
            [(i["name"], i["enabled"]) for i in pm.items],
            [("foo.py", False)])
        self.assertIn("Restart", pm.toggle_current())
        self.assertEqual(
            [(i["name"], i["enabled"]) for i in pm.items],
            [("foo.py", True)])


class TestLegacyFeaturesShim(unittest.TestCase):
    def test_old_imports_still_work(self):
        import caffee_features
        from caffee_features import DEFAULT_SNIPPETS, parse_version
        from caffee_snippets import DEFAULT_SNIPPETS as new_snippets
        from caffee_state import parse_version as new_parse
        self.assertIs(DEFAULT_SNIPPETS, new_snippets)
        self.assertIs(parse_version, new_parse)
        self.assertEqual(
            caffee_features.find_matching_bracket(["(a)"], 0, 0),
            (0, 2))

    def test_shim_has_no_implementation(self):
        # 互換シムに実装を置かない (再エクスポートだけ)
        import ast
        path = os.path.join(os.path.dirname(__file__), "..",
                            "caffee_features.py")
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        funcs = [n.name for n in tree.body
                 if isinstance(n, ast.FunctionDef)]
        self.assertEqual(sorted(funcs), ["__dir__", "__getattr__"])


if __name__ == "__main__":
    unittest.main()
