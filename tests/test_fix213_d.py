"""2.13 領域D（ドキュメント・低）の回帰テスト。

blame 等の仮想タブのタブバー表示と、README の件数・コマンド表・
config 項目が実装とずれていないことの機械的な照合。
"""
import copy
import curses
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_features import DEFAULT_SNIPPETS

ROOT = os.path.join(os.path.dirname(__file__), "..")


def read_doc(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class FakeStdscr:
    def __init__(self, height=24, width=120):
        self.height, self.width = height, width
        self.drawn = []

    def getmaxyx(self):
        return self.height, self.width

    def addstr(self, y, x, text, attr=0):
        self.drawn.append((y, x, text))

    insstr = addstr


def make_editor(filenames):
    ed = caffee.Editor.__new__(caffee.Editor)
    ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
    ed.tabs = [caffee.EditorTab(caffee.Buffer(["x"]), name, None, None)
               for name in filenames]
    ed.active_tab_idx = 0
    ed.height, ed.width = 24, 120
    ed.stdscr = FakeStdscr()
    return ed


class TestVirtualTabLabels(unittest.TestCase):
    def setUp(self):
        orig = curses.color_pair
        curses.color_pair = lambda n: 0
        self.addCleanup(setattr, curses, "color_pair", orig)

    def labels(self, filenames):
        ed = make_editor(filenames)
        ed.draw_tab_bar()
        return " ".join(text for _y, _x, text in ed.stdscr.drawn)

    def test_blame_tab_distinguishable_from_file(self):
        text = self.labels(["/tmp/proj/main.py",
                            "blame:///tmp/proj/main.py"])
        self.assertIn("1:main.py", text)
        self.assertIn("2:blame:main.py", text)

    def test_other_virtual_tabs_get_prefix(self):
        text = self.labels(["diff://main.py", "csv://data.csv",
                            "ai://Gemini", None])
        self.assertIn("diff:main.py", text)
        self.assertIn("csv:data.csv", text)
        self.assertIn("ai:Gemini", text)
        self.assertIn("untitled", text)


class TestReadmeMatchesImplementation(unittest.TestCase):
    def test_snippet_count_and_languages(self):
        total = sum(len(v) for v in DEFAULT_SNIPPETS.values())
        languages = len(DEFAULT_SNIPPETS) - 1  # common を除く
        self.assertIn(f"{total} built-in triggers", read_doc("README.md"))
        self.assertIn(f"{languages} languages", read_doc("README.md"))
        self.assertIn(f"合計{total}件", read_doc("ja-README.md"))
        self.assertIn(f"{languages}言語分", read_doc("ja-README.md"))

    def test_build_language_and_extension_count(self):
        # 拡張子の重複言語 (cpp/cc, ts/tsx, sh/bash, kt/kts, ex/exs) を
        # 1言語として数えると17言語・22拡張子
        self.assertEqual(len(caffee.DEFAULT_BUILD_COMMANDS), 22)
        self.assertIn("17 languages (22 extensions", read_doc("README.md"))
        self.assertIn("17言語・22拡張子", read_doc("ja-README.md"))

    def test_command_table_covers_commands(self):
        src = read_doc("caffee.py")
        m = re.search(r"self\.commands = \{(.*?)\n        \}", src, re.S)
        commands = re.findall(r"'([a-z_]+)':", m.group(1))
        for doc in ("README.md", "ja-README.md"):
            text = read_doc(doc)
            for cmd in commands:
                if cmd == "tetris":
                    continue  # 隠しコマンドは README に載せない
                self.assertIn(f"`{cmd}", text, f"{cmd} missing in {doc}")

    def test_config_keys_all_mentioned(self):
        for doc in ("README.md", "ja-README.md"):
            text = read_doc(doc)
            for key in caffee.DEFAULT_CONFIG:
                self.assertIn(key, text, f"{key} missing in {doc}")

    def test_ai_context_is_selection_only(self):
        # バッファ全体を送るような記載に戻っていないこと
        self.assertNotIn("send the buffer", read_doc("README.md"))
        self.assertNotIn("with the buffer as context", read_doc("README.md"))
        self.assertNotIn("バッファ（選択範囲があればそれ）",
                         read_doc("ja-README.md"))
        self.assertNotIn("バッファをコンテキストに", read_doc("ja-README.md"))


if __name__ == "__main__":
    unittest.main()
