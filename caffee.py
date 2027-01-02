#!/usr/bin/env python3
import ast
import bisect
try:
    import curses
except ImportError as _curses_error:
    # ネイティブ Windows の Python には curses が標準で入っていない。
    # pip 経由なら windows-curses が依存として入るが、手動コピーだと
    # 素の ModuleNotFoundError だけでは対処が分からないので案内する。
    raise ImportError(
        "curses is not available in this Python. "
        "On Windows, install it with 'pip install windows-curses' "
        "(or 'pip install caffee', which pulls it in automatically), "
        "or run CAFFEE under WSL."
    ) from _curses_error
import sys
import os
import re
import json
import math
import importlib.util
import glob
import datetime
import shutil
import traceback
import select
import difflib
import subprocess
import time
import urllib.request
import platform
import copy
import stat
import tempfile
import shlex
import threading
import queue as queue_module

from caffee_text import (
    cluster_display_width,
    grapheme_clusters,
    split_incomplete_ansi,
    display_column_to_index,
    display_width_between,
    format_csv_to_table,
    get_string_display_width,
    human_readable_size,
    slice_to_width,
    strip_ansi,
    truncate_to_width,
    visible_window,
    join_content,
    snap_to_cluster_boundary,
    split_clipboard_lines,
    split_content_detailed,
    word_left_index,
    word_right_index,
)
from caffee_constants import DEFAULT_KEYBINDINGS, VERSION
from caffee_draw import (
    EditorDrawMixin,
    split_pane_rects,
    find_current_symbol,
    start_screen_layout,
    format_recent_label,
)
from caffee_comments import delete_comments
from caffee_command import (
    parse_command_args,
    complete_word,
    format_completion_hint,
    path_completion_candidates,
)
from caffee_files import (
    backup_stem,
    canonical_path,
    fuzzy_filter,
    is_safe_child_name,
    list_files_for_fuzzy,
    OPENALL_CONFIRM_THRESHOLD,
    OPENALL_MAX_FILE_SIZE,
    OPENALL_MAX_FILES,
    OPENALL_MAX_TOTAL_SIZE,
    collect_openall_candidates,
    is_openall_excluded_root,
    is_secret_filename,
    openall_file_ok,
    parse_openall_command,
    unique_backup_name,
    explorer_name_matches,
    sort_explorer_items,
    write_file_bytes,
)
from caffee_search import (
    REPLACE_ALL_MATCH_LIMIT,
    REPLACE_ALL_TIMEOUT_SEC,
    SEARCH_MATCH_LIMIT,
    SEARCH_TIMEOUT_SEC,
    SearchTimeout,
    compile_search_pattern,
    expand_replacement,
    find_all_matches_limited,
    grep_search,
    load_search_history_entries,
    add_search_history_entry,
    normalize_search_history_entry,
    search_history_entry_key,
    nearest_match_index,
    next_match_after_replace,
    next_match_index,
    parse_grep_command,
    search_time_limit,
    parse_git_blame_porcelain,
)
from caffee_snippets import (
    snippet_language_for_filename,
    expand_snippet_detailed,
    find_snippet_trigger,
    get_snippets,
)
from caffee_state import (
    add_recent_files,
    load_recent_files,
    clamp_config_value,
    load_session,
    normalize_session_restore_value,
    sanitize_config,
    save_json,
    save_session,
    session_restore_mode,
)
from caffee_encoding import (
    charset_to_encoding,
    decode_bytes,
    encode_text,
    encoding_label,
)
from caffee_external import (
    DEFAULT_FORMATTERS, DEFAULT_LINTERS, command_for,
    diagnostic_inline_text, diagnostics_signature,
    normalize_auto_lint_interval, run_formatter, run_linter)
from caffee_keybindings import (
    default_key_suppressed, is_remapped, key_event_matches,
    resolve_keybindings)
from caffee_lsp import (
    LANGUAGE_REGISTRY, MANAGED_INSTALLERS, LspManager,
    ManagedInstallError,
    install_managed_server, is_lsp_filename,
    language_for_filename, managed_language_dir,
    normalize_lsp_command, plan_workspace_edit, server_available,
    uninstall_managed_server, utf16_to_py_index)
from caffee_multicursor import (
    add_cursor_vertical, cursor_selection, delete_backward,
    delete_forward, insert_texts, make_cursor, move_cursors,
    normalize_cursors, rect_cursors, select_next_occurrence,
    selection_texts)
from caffee_navigation import Bookmarks, JumpHistory
from caffee_project import Gitignore, editorconfig_settings
from caffee_transform import cleanup_on_save, transform_lines
from caffee_tetris import (
    TETRIS_HEIGHT,
    TETRIS_PIECE_IDS,
    TETRIS_SHAPES,
    TETRIS_WIDTH,
    TetrisGame,
    tetris_drop_interval,
)
from caffee_state import (
    build_upgrade_command,
    detect_install_method,
    is_frozen_executable,
    fetch_latest_stable_version,
    load_update_state,
    parse_pip_upgrade_result,
    save_update_state,
    should_check_update,
    update_available,
    update_notice_message,
    update_check_failed_message,
    upgrade_guidance_message,
)

# --- 括弧・行操作・タブ並び替え・Undo 履歴 ---
# Editor の状態と密に絡むため本体に置く (旧 caffee_features から戻した)。

BRACKET_PAIRS = {"(": ")", "[": "]", "{": "}"}


CLOSING_BRACKETS = {v: k for k, v in BRACKET_PAIRS.items()}


QUOTE_PAIRS = {'"': '"', "'": "'", "`": "`"}


AUTO_CLOSE_PAIRS = dict(BRACKET_PAIRS, **QUOTE_PAIRS)


def find_matching_bracket(lines, y, x):
    """(y, x) の括弧に対応する括弧の位置 (y, x) を返す。なければ None。

    開き括弧なら前方へ、閉じ括弧なら後方へ、同じ種類の括弧だけを
    数えながら探す (文字列リテラル内の括弧は区別しない)。
    """
    if y < 0 or y >= len(lines):
        return None
    line = lines[y]
    if x < 0 or x >= len(line):
        return None
    ch = line[x]
    if ch in BRACKET_PAIRS:
        open_ch, close_ch = ch, BRACKET_PAIRS[ch]
        depth = 0
        for cy in range(y, len(lines)):
            start = x if cy == y else 0
            for cx in range(start, len(lines[cy])):
                c = lines[cy][cx]
                if c == open_ch:
                    depth += 1
                elif c == close_ch:
                    depth -= 1
                    if depth == 0:
                        return (cy, cx)
        return None
    if ch in CLOSING_BRACKETS:
        close_ch, open_ch = ch, CLOSING_BRACKETS[ch]
        depth = 0
        for cy in range(y, -1, -1):
            end = x if cy == y else len(lines[cy]) - 1
            for cx in range(end, -1, -1):
                c = lines[cy][cx]
                if c == close_ch:
                    depth += 1
                elif c == open_ch:
                    depth -= 1
                    if depth == 0:
                        return (cy, cx)
        return None
    return None


def bracket_at_cursor(lines, y, x):
    """カーソル位置または直前の括弧とその対応位置のペアを返す。

    戻り値は ((y1, x1), (y2, x2)) または None。
    """
    for cx in (x, x - 1):
        if 0 <= y < len(lines) and 0 <= cx < len(lines[y]):
            if lines[y][cx] in BRACKET_PAIRS or lines[y][cx] in CLOSING_BRACKETS:
                match = find_matching_bracket(lines, y, cx)
                if match is not None:
                    return ((y, cx), match)
    return None


def duplicate_line(lines, y, direction=1):
    """y 行目を複製する。direction=1 は下、-1 は上へ。複製先の行番号を返す。"""
    if not lines or y < 0 or y >= len(lines):
        return y
    insert_at = y + 1 if direction >= 0 else y
    lines.insert(insert_at, lines[y])
    return insert_at


def move_line(lines, y, direction):
    """y 行目を direction (-1=上, 1=下) の行と入れ替える。移動後の行番号を返す。"""
    target = y + direction
    if not lines or y < 0 or y >= len(lines) or target < 0 or target >= len(lines):
        return y
    lines[y], lines[target] = lines[target], lines[y]
    return target


def move_item(items, index, new_index):
    """items の index 番目を new_index へ移動した新しいリストを返す。

    範囲外の new_index は端にクランプする。元のリストは変更しない。
    """
    result = list(items)
    if not result or index < 0 or index >= len(result):
        return result
    new_index = max(0, min(new_index, len(result) - 1))
    item = result.pop(index)
    result.insert(new_index, item)
    return result


class UndoHistory:
    """編集前スナップショット方式の Undo/Redo。

    record() は編集の直前に呼ぶ。undo(current) は現在の状態を
    Redo 用に退避してから直前の状態を返す。スナップショットは
    常にコピーして保持するので、後続の編集で書き換わらない。
    """

    def __init__(self, limit=50):
        self._limit = 50
        self.limit = limit
        self._undo = []
        self._redo = []

    @property
    def limit(self):
        return self._limit

    @limit.setter
    def limit(self, value):
        # 0・負数・巨大値・bool でも履歴が壊れないようクランプする
        if isinstance(value, int) and not isinstance(value, bool):
            self._limit = max(1, min(value, 10000))
        else:
            self._limit = 50

    @staticmethod
    def _snap(lines, cursor_y, cursor_x, line_endings=None,
              final_newline=None, newline=None):
        if line_endings is None and final_newline is None \
                and newline is None:
            return (list(lines), cursor_y, cursor_x)
        # 改行情報も含める。含めないと混在改行ファイルで Undo した
        # ときに行ごとの改行・末尾改行が黙って変わってしまう。
        return (list(lines), cursor_y, cursor_x,
                list(line_endings) if line_endings is not None else None,
                final_newline, newline)

    @staticmethod
    def _snap_content(snap):
        # カーソル位置を除いた内容部分 (同一判定用)
        if len(snap) > 3:
            return (snap[0], snap[3], snap[4], snap[5])
        return (snap[0], None, None, None)

    def reset(self):
        self._undo.clear()
        self._redo.clear()

    def record(self, lines, cursor_y, cursor_x, line_endings=None,
               final_newline=None, newline=None):
        snap = self._snap(lines, cursor_y, cursor_x, line_endings,
                          final_newline, newline)
        if self._undo and self._snap_content(self._undo[-1]) \
                == self._snap_content(snap):
            # 同じ内容の連続記録はカーソル位置だけ更新する
            self._undo[-1] = snap
        else:
            self._undo.append(snap)
            if len(self._undo) > self.limit:
                del self._undo[:len(self._undo) - self.limit]
        self._redo.clear()

    def undo(self, lines, cursor_y, cursor_x, line_endings=None,
             final_newline=None, newline=None):
        if not self._undo:
            return None
        self._redo.append(self._snap(lines, cursor_y, cursor_x,
                                     line_endings, final_newline,
                                     newline))
        snap = self._undo.pop()
        return (list(snap[0]),) + snap[1:]

    def redo(self, lines, cursor_y, cursor_x, line_endings=None,
             final_newline=None, newline=None):
        if not self._redo:
            return None
        self._undo.append(self._snap(lines, cursor_y, cursor_x,
                                     line_endings, final_newline,
                                     newline))
        snap = self._redo.pop()
        return (list(snap[0]),) + snap[1:]

    @property
    def can_undo(self):
        return bool(self._undo)

    @property
    def can_redo(self):
        return bool(self._redo)



# --- 定数定義 (Key Codes) ---
CTRL_A = 1
CTRL_B = 2  # Build/Run Command
CTRL_C = 3
CTRL_D = 4
CTRL_E = 5
CTRL_F = 6
CTRL_G = 7
CTRL_K = 11
CTRL_L = 12 # Next Tab
CTRL_N = 14
CTRL_O = 15
CTRL_P = 16
CTRL_Q = 17
CTRL_R = 18
CTRL_S = 19 # New Tab / Start Screen
CTRL_T = 20
CTRL_U = 21
CTRL_V = 22
CTRL_W = 23
CTRL_X = 24 # Close Tab / Exit
CTRL_Y = 25
CTRL_Z = 26
CTRL_BACKSLASH = 28  # Split pane switch
CTRL_MARK = 30
CTRL_SLASH = 31
KEY_TAB = 9
KEY_ENTER = 10
KEY_RETURN = 13
KEY_BACKSPACE = 127
KEY_BACKSPACE2 = 8
KEY_ESC = 27

# OS依存: ptyはUnix系のみ
try:
    import pty
    HAS_PTY = True
except ImportError:
    HAS_PTY = False

# --- デフォルト設定 ---
DEFAULT_AI_MODELS = {
    "gemini": "gemini-3.5-flash-lite",
    "openai": "gpt-4o-mini",
    "claude": "claude-haiku-4-5-20251001",
}
DEFAULT_CONFIG = {
    "tab_width": 4,
    "history_limit": 50,
    "use_soft_tabs": True,
    "auto_indent": True,
    "backup_subdir": "backup",
    "backup_count": 5,
    "enable_predictive_text": True, # 予測変換を有効にするか
    # --- Splash / Start Screen Settings ---
    "show_splash": True,         # スプラッシュ画面を表示するか
    "splash_duration": 500,     # 自動遷移する場合の表示時間(ms)
    "start_screen_mode": True,  # 起動時にスタート画面(インタラクティブ)を有効にするか
    "show_startup_time": False, # 起動時間を表示するか
    # --------------------------
    # --- UI Layout Settings ---
    "explorer_width": 50,
    "terminal_height": 7,
    "explorer_icon_theme": "nerd_font", # "emoji" or "nerd_font"
    "show_explorer_default": True,
    "show_terminal_default": True,
    "explorer_show_details": True, # エクスプローラーで日付やサイズを表示するか
    "show_relative_linenum": False, # 相対行数を表示するか
    "show_breadcrumb": True, # ファイルパスやシンボルを表示するか
    "highlight_cursor_line": True, # カーソル行の背景を強調するか
    "show_current_function": True, # ステータスバーに現在の関数/クラス名を表示するか
    "vim_mode": False, # vimモードを有効にするか
    "session_restore": True, # True=スタート画面で選んで復元 / "auto"=起動時に自動復元 / False=保存も復元もしない
    "autosave": False, # 自動保存を有効にするか
    "autosave_interval": 30, # 自動保存の間隔(秒)
    "auto_close_brackets": True, # 括弧・クォートを自動で閉じるか
    "show_char_count": True, # ステータスバーに文字数を表示するか
    "show_minimap": False, # ミニマップを表示するか (:minimap で切替)
    "minimap_width": 12, # ミニマップの幅
    "tab_layout": "horizontal", # "horizontal"=上部タブバー / "vertical"=左側に縦並び (:tablayout で切替)
    "vertical_tab_width": 20, # 垂直タブの幅 (tab_layout が vertical のとき)
    "snippet_tab_expand": True, # Tabキーでスニペットを展開するか
    "respect_gitignore": True, # :grep/:ff/:openall で .gitignore を尊重するか
    "use_editorconfig": True, # .editorconfig を読むか
    "auto_reload_external": True, # 外部変更時、未編集なら自動再読み込みするか
    "trim_trailing_whitespace_on_save": False, # 保存時に行末空白を除去するか
    "ensure_final_newline_on_save": False, # 保存時に末尾改行を付けるか
    "format_on_save": False, # 保存時にフォーマッタを実行するか
    "formatters": {}, # 拡張子/言語 -> コマンド (空なら対応言語のデフォルト、""で無効化)
    "linters": {}, # 拡張子/言語 -> コマンド (空なら対応言語のデフォルト、""で無効化)
    "show_diagnostics_inline": True, # 診断を編集画面に出すか (重大度色の下線・行末メッセージ・カーソル行はステータスバーにも)
    "auto_lint_interval": 0, # 自動lintの間隔(秒)。0=オフ (デフォルト)。1以上でその秒数ごとに背景でチェックし、結果が変わったときだけ通知
    "lsp_enabled": True, # LSPを使うか (デフォルトON。Python/Go、サーバーが見つかれば自動で使い、無ければ従来方式)
    "lsp_command": "", # LSPサーバーコマンドの上書き。文字列ならPython用、{"go": "gopls"} の辞書なら言語別 (空文字の言語は無効化)。空なら自動検出
    "lsp_install_declined": [], # サーバー自動インストールの確認を断った言語idのリスト (断った言語は二度と聞かない。:lsp install で手動導入は可能)
    "keybindings": {}, # アクション名 -> キー表記 ("^S", "M-q", "F5" 等)
    "check_updates": True, # 起動時にPyPIで新しい正式版を確認するか (成功したら24時間、失敗したら1時間空けて起動し直すまで再確認しない)
    "keep_search_highlight": False, # 検索UIを閉じた後もマッチのハイライトを残すか
    "snippets": {}, # ユーザースニペット {"common": {"todo": "..."}, "python": {...}}
    # --------------------------
    # --- Keybinding Display ---
    "displayed_keybindings": [
        "close_tab", "quit_editor", "new_start", "next_tab", "save", "cut", "paste", "search",
        "undo", "redo", "copy", "build", "mark", "select_all", "goto",
        "delete_line", "comment", "explorer", "terminal", "line_end", "command", "template", "relative_linenum"
    ],
    # --------------------------
    "templates": {
        "python": """def main():
    print("Hello, world!")

if __name__ == "__main__":
    main()""",
        "javascript": """function main() {
    console.log('Hello, world!');
}

main();""",
        "c_cpp": """#include <stdio.h>

int main() {
    printf("Hello, world!\\n");
    return 0;
}""",
        "go": """package main

import "fmt"

func main() {
    fmt.Println("Hello, world!")
}""",
        "rust": """fn main() {
    println!("Hello, world!");
}""",
        "html": """<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <title>Document</title>
</head>
<body>

</body>
</html>""",
        "markdown": """# Title

## Section

- List item""",
        "java": """public class Main {
    public static void main(String[] args) {
        System.out.println("Hello, world!");
    }
}""",
        "ruby": """puts "Hello, world!""",
        "php": """<?php

echo "Hello, world!";
""",
        "typescript": """function main(): void {
    console.log('Hello, world!');
}

main();""",
        "shell": """#!/bin/bash

echo "Hello, world!"
""",
        "css": """body {
    font-family: sans-serif;
}
""",
        "lua": """function main()
    print("Hello, world!")
end

main()""",
        "perl": """#!/usr/bin/perl
use strict;
use warnings;

print "Hello, world!\\n";""",
        "kotlin": """fun main() {
    println("Hello, World!")
}""",
        "swift": """import Swift

print("Hello, world!")""",
        "dart": """void main() {
  print('Hello, World!');
}""",
        "elixir": """defmodule Hello do
  def world do
    IO.puts "Hello, world!"
  end
end

Hello.world()"""
    },
    "colors": {
        "header_text": "BLACK",
        "header_bg": "WHITE",
        "error_text": "WHITE",
        "error_bg": "RED",
        "linenum_text": "CYAN",
        "linenum_bg": "DEFAULT",
        "selection_text": "BLACK",
        "selection_bg": "CYAN",
        # --- Syntax Colors Defaults ---
        "keyword": "YELLOW",
        "string": "GREEN",
        "comment": "MAGENTA",
        "number": "BLUE",
        "zenkaku_bg": "RED",
        # --- UI Colors ---
        "ui_border": "WHITE",
        "explorer_dir": "WHITE",
        "explorer_file": "WHITE",
        "terminal_bg": "DEFAULT",
        "tab_active_text": "WHITE",
        "tab_active_bg": "BLUE",
        "tab_inactive_text": "WHITE",
        "tab_inactive_bg": "DEFAULT",
        # --- Git Diff Colors ---
        "diff_add": "GREEN",
        "diff_remove": "RED",
        # --- Breadcrumb Colors ---
        "breadcrumb_text": "BLACK",
        "breadcrumb_bg": "WHITE",
        # --- Search UI Colors ---
        "search_bg": "WHITE",
        "search_text": "BLACK",
        "search_highlight_bg": "YELLOW",
        "active_search_highlight_bg": "MAGENTA",
        # --- Cursor Line Colors ---
        "cursor_line_text": "WHITE",
        "cursor_line_bg": "BLUE"
    }
}

SETTING_ASSETS = {
    "Color: Default (Coffee)": {
        "colors": {
            "header_text": "BLACK", "header_bg": "WHITE",
            "linenum_text": "CYAN", "selection_bg": "CYAN",
            "cursor_line_bg": "BLUE"
        }
    },
    "Color: Midnight Blue": {
        "colors": {
            "header_text": "WHITE", "header_bg": "BLUE",
            "linenum_text": "BLUE", "selection_bg": "BLUE",
            "keyword": "CYAN", "string": "YELLOW",
            "cursor_line_bg": "BLACK"
        }
    },
    "Color: Emerald Forest": {
        "colors": {
            "header_text": "WHITE", "header_bg": "GREEN",
            "linenum_text": "GREEN", "selection_bg": "GREEN",
            "keyword": "YELLOW", "string": "CYAN",
            "cursor_line_bg": "BLACK"
        }
    },
    "Color: Sakura Pink": {
        "colors": {
            "header_text": "BLACK", "header_bg": "MAGENTA",
            "linenum_text": "MAGENTA", "selection_bg": "MAGENTA",
            "keyword": "RED", "string": "WHITE",
            "cursor_line_bg": "BLACK"
        }
    },
    "Color: High Contrast": {
        "colors": {
            "header_text": "BLACK", "header_bg": "WHITE",
            "linenum_text": "WHITE", "linenum_bg": "BLACK",
            "selection_text": "BLACK", "selection_bg": "WHITE",
            "keyword": "WHITE", "string": "WHITE", "comment": "WHITE",
            "cursor_line_text": "WHITE", "cursor_line_bg": "BLACK"
        }
    },
    "Style: Vim-like": {
        "vim_mode": True,
        "show_relative_linenum": True
    },
    "Style: VSCode-like": {
        "tab_width": 2,
        "show_breadcrumb": True,
        "explorer_width": 30
    }
}

# 色名とcurses定数のマッピング
COLOR_MAP = {
    "BLACK": curses.COLOR_BLACK,
    "BLUE": curses.COLOR_BLUE,
    "CYAN": curses.COLOR_CYAN,
    "GREEN": curses.COLOR_GREEN,
    "MAGENTA": curses.COLOR_MAGENTA,
    "RED": curses.COLOR_RED,
    "WHITE": curses.COLOR_WHITE,
    "YELLOW": curses.COLOR_YELLOW,
    "DEFAULT": -1
}


# --- File Icons for Explorer ---
EMOJI_ICONS = {
    # Programming languages
    ".py": "🐍", ".pyc": "🐍",
    ".js": "📜", ".mjs": "📜", ".cjs": "📜",
    ".ts": "📜", ".tsx": "📜",
    ".java": "☕", ".class": "☕",
    ".c": "🇨", ".h": "🇭", ".cpp": "🇨", ".hpp": "🇭",
    ".go": "🐹",
    ".rs": "🦀",
    ".rb": "💎",
    ".php": "🐘",
    ".sh": "💲", ".bash": "💲",
    ".lua": "🌙",
    ".pl": "🐪", ".pm": "🐪",
    ".kt": "🇰", ".kts": "🇰",
    ".swift": "🐦",
    ".dart": "🎯",
    ".ex": "💧", ".exs": "💧",
    # Web
    ".html": "🌐", ".htm": "🌐",
    ".css": "🎨",
    ".json": "📦",
    # Markup & Text
    ".md": "📝", ".markdown": "📝",
    ".txt": "📄",
    # Config
    ".toml": "⚙️", ".yaml": "⚙️", ".yml": "⚙️",
    ".ini": "⚙️", ".conf": "⚙️", ".cfg": "⚙️",
    # Git
    ".git": "🌿", ".gitignore": "🌿",
    # Data & Docs
    ".csv": "📊",
    ".pdf": "📕",
    # Compressed
    ".zip": "📦", ".tar": "📦", ".gz": "📦", ".rar": "📦",
    # Images
    ".png": "🖼️", ".jpg": "🖼️", ".jpeg": "🖼️", ".gif": "🖼️", ".svg": "🖼️",
}

NERD_FONT_ICONS = {
    # Default icons
    "file": "",
    "dir": "",
    "up": "",
    # Programming languages
    ".py": "", ".pyc": "",
    ".js": "", ".mjs": "", ".cjs": "",
    ".ts": "", ".tsx": "",
    ".java": "", ".class": "",
    ".c": "", ".h": "", ".cpp": "", ".hpp": "",
    ".go": "",
    ".rs": "",
    ".rb": "",
    ".php": "",
    ".sh": "", ".bash": "",
    ".lua": "",
    ".pl": "", ".pm": "",
    ".kt": "", ".kts": "",
    ".swift": "",
    ".dart": "",
    ".ex": "", ".exs": "",
    # Web
    ".html": "", ".htm": "",
    ".css": "",
    ".json": "",
    # Markup & Text
    ".md": "", ".markdown": "",
    ".txt": "",
    # Config
    ".toml": "", ".yaml": "", ".yml": "",
    ".ini": "", ".conf": "", ".cfg": "",
    # Git
    ".git": "", ".gitignore": "",
    # Data & Docs
    ".csv": "",
    ".pdf": "",
    # Compressed
    ".zip": "", ".tar": "", ".gz": "", ".rar": "",
    # Images
    ".png": "", ".jpg": "", ".jpeg": "", ".gif": "", ".svg": "",
}


# --- デフォルトのシンタックスハイライト定義 ---
DEFAULT_SYNTAX_RULES = {
    "python": {
        "extensions": [".py", ".pyw", ".pyi"],
        "symbol_pattern": r"^\s*(?:async\s+def|def|class)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
        "keywords": r"\b(and|as|assert|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|not|or|pass|raise|return|try|while|with|yield|None|True|False|self)\b",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "javascript": {
        "extensions": [".js", ".json", ".mjs", ".cjs", ".jsx"],
        "symbol_pattern": r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?|class)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)|^\s*(?:export\s+)?(?:const|let|var)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[a-zA-Z_$][a-zA-Z0-9_$]*)\s*=>|^\s*(?:export\s+)?(?:const|let|var)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*=\s*(?:async\s+)?function\b",
        "keywords": r"\b(function|return|var|let|const|if|else|for|while|break|switch|case|default|import|export|true|false|null)\b",
        "comments": r"//.*",
        "line_comment": "//",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "c_cpp": {
        "extensions": [".c", ".cpp", ".h", ".hpp", ".cc", ".cxx", ".hh", ".hxx"],
        "symbol_pattern": r"^\s*(?:class|struct|namespace|enum(?:\s+class)?|union)\s+([a-zA-Z_][a-zA-Z0-9_]*)|^\s*(?!(?:if|for|while|switch|catch|return|sizeof)\b)(?:[a-zA-Z_][\w:<>,~*&]*\s+)+(?:[a-zA-Z_]\w*::)*~?([a-zA-Z_][a-zA-Z0-9_]*)\s*\([^;{}]*\)\s*(?:const\s*)?(?:noexcept\s*)?(?:\{.*)?$|^\s*(?:[a-zA-Z_]\w*::)+~?([a-zA-Z_][a-zA-Z0-9_]*)\s*\([^;{}]*\)",
        "keywords": r"\b(int|float|double|char|void|if|else|for|while|return|struct|class|public|private|protected|include)\b",
        "comments": r"//.*",
        "line_comment": "//",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "go": {
        "extensions": [".go"],
        "symbol_pattern": r"^\s*func\s+(?:\([^)]+\)\s+)?([a-zA-Z_][a-zA-Z0-9_]*)|^\s*type\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:struct|interface)\b",
        "keywords": r"\b(break|case|chan|const|continue|default|defer|else|fallthrough|for|func|go|goto|if|import|interface|map|package|range|return|select|struct|switch|type|var|true|false|nil|append|cap|close|complex|copy|delete|imag|len|make|new|panic|print|println|real|recover|bool|byte|complex64|complex128|error|float32|float64|int|int8|int16|int32|int64|rune|string|uint|uint8|uint16|uint32|uint64|uintptr)\b",
        "comments": r"//.*",
        "line_comment": "//",
        "strings": r"(['\"`])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "rust": {
        "extensions": [".rs"],
        "symbol_pattern": r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+|unsafe\s+|const\s+)*fn\s+([a-zA-Z_][a-zA-Z0-9_]*)|^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait|mod|union)\s+([a-zA-Z_][a-zA-Z0-9_]*)|^\s*impl(?:<[^>]*>)?\s+(?:[a-zA-Z_]\w*\s+for\s+)?([a-zA-Z_][a-zA-Z0-9_]*)",
        "keywords": r"\b(as|break|const|continue|crate|else|enum|extern|false|fn|for|if|impl|in|let|loop|match|mod|move|mut|pub|ref|return|self|Self|static|struct|super|trait|true|type|unsafe|use|where|while)\b",
        "comments": r"//.*",
        "line_comment": "//",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "html": {
        "extensions": [".html", ".htm", ".vue"],
        "keywords": r"\b(html|head|body|title|meta|link|script|style|div|span|p|h[1-6]|a|img|ul|ol|li|table|tr|td|th|form|input|button|label|select|option|textarea|br|hr|class|id|src|href|alt|type|value|name|width|height)\b",
        "comments": r"",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "markdown": {
        "extensions": [".md", ".markdown"],
        "keywords": r"(^#+\s+.*)|(^\s*[\-\*+]\s+)",
        "comments": r"^>.*",
        "strings": r"(`[^`]+`|\*\*.*?\*\*)",
        "numbers": r"\[.*?\]"
    },
    "diff": {
        "extensions": [],
        "language_name": "diff"
    },
    "java": {
        "extensions": [".java"],
        "symbol_pattern": r"^\s*(?:public|private|protected|static|final|abstract|sealed|strictfp|\s)*(?:class|interface|enum|record)\s+([a-zA-Z_]\w*)|^\s*(?:public|private|protected|static|final|abstract|synchronized|default|native|strictfp|\s)+[\w<>\[\].?]+\s+([a-zA-Z_]\w*)\s*\([^;{}]*\)\s*(?:throws\s+[\w.,\s]+)?(?:\{.*)?$|^\s*(?:public|private|protected)\s+([A-Z]\w*)\s*\([^;{}]*\)\s*(?:throws\s+[\w.,\s]+)?(?:\{.*)?$",
        "keywords": r"\b(abstract|continue|for|new|switch|assert|default|goto|package|synchronized|boolean|do|if|private|this|break|double|implements|protected|throw|byte|else|import|public|throws|case|enum|instanceof|return|transient|catch|extends|int|short|try|char|final|interface|static|void|class|finally|long|strictfp|volatile|const|float|native|super|while|true|false|null)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(\".*?\")",
        "numbers": r"\b\d+\b"
    },
    "ruby": {
        "extensions": [".rb"],
        "symbol_pattern": r"^\s*def\s+(?:[a-zA-Z_]\w*\.)?([a-zA-Z_]\w*[?!=]?)|^\s*(?:class|module)\s+([A-Z]\w*)",
        "keywords": r"\b(BEGIN|END|alias|and|begin|break|case|class|def|defined|do|else|elsif|end|ensure|false|for|if|in|module|next|nil|not|or|redo|rescue|retry|return|self|super|then|true|undef|unless|until|when|while|yield|__FILE__|__LINE__)\b",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "php": {
        "extensions": [".php"],
        "symbol_pattern": r"^\s*(?:public|private|protected|static|abstract|final|async|\s)*function\s+&?([a-zA-Z_]\w*)|^\s*(?:abstract\s+|final\s+|readonly\s+)*(?:class|trait|interface|enum)\s+([a-zA-Z_]\w*)",
        "keywords": r"\b(abstract|and|array|as|break|case|catch|class|clone|const|continue|declare|default|die|do|echo|else|elseif|empty|enddeclare|endfor|endforeach|endif|endswitch|endwhile|eval|exit|extends|final|for|foreach|function|global|if|implements|include|include_once|instanceof|interface|isset|list|namespace|new|or|print|private|protected|public|require|require_once|return|static|switch|throw|try|unset|use|var|while|xor|__FILE__|__LINE__|__DIR__|__FUNCTION__|__CLASS__|__METHOD__|__NAMESPACE__)\b",
        "comments": r"//.*|#.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "typescript": {
        "extensions": [".ts", ".tsx", ".mts", ".cts"],
        "symbol_pattern": r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?(?:function\*?|class|interface|enum|namespace)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)|^\s*(?:export\s+)?(?:declare\s+)?type\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*(?:<[^>]*>)?\s*=|^\s*(?:export\s+)?(?:const|let|var)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|[a-zA-Z_$][a-zA-Z0-9_$]*)\s*=>",
        "keywords": r"\b(break|case|catch|class|const|continue|debugger|default|delete|do|else|enum|export|extends|false|finally|for|function|if|import|in|instanceof|new|null|return|super|switch|this|throw|true|try|typeof|var|void|while|with|as|implements|interface|let|package|private|protected|public|static|yield|any|boolean|constructor|declare|get|module|require|number|set|string|symbol|type|from|of)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(['\"`])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "shell": {
        "extensions": [".sh", ".bash", ".zsh"],
        "symbol_pattern": r"^\s*function\s+([a-zA-Z_][\w-]*)\s*(?:\(\))?\s*\{?|^\s*([a-zA-Z_][\w-]*)\s*\(\)\s*\{",
        "keywords": r"\b(if|then|else|elif|fi|case|esac|for|select|while|until|do|done|in|function|time|coproc|true|false|echo|read|unset|export|declare|let|eval|exec|set|shift|trap|exit|return|break|continue)\b",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "css": {
        "extensions": [".css", ".scss", ".sass", ".less"],
        "keywords": r"([a-zA-Z-]+)\s*:",
        "comments": r"/\*[\s\S]*?\*/",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"#[0-9a-fA-F]{3,6}|\b\d+(:?px|em|%|pt|rem)\b"
    },
    "lua": {
        "extensions": [".lua"],
        "symbol_pattern": r"^\s*(?:local\s+function\s+|function\s+(?:[a-zA-Z_]\w*[.:])+)([a-zA-Z_]\w*)|^\s*(?:local\s+)?function\s+([a-zA-Z_]\w*)|^\s*(?:local\s+)?([a-zA-Z_]\w*)\s*=\s*function\b",
        "keywords": r"\b(and|break|do|else|elseif|end|false|for|function|if|in|local|nil|not|or|repeat|return|then|true|until|while)\b",
        "comments": r"--.*",
        "line_comment": "--",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "perl": {
        "extensions": [".pl", ".pm"],
        "symbol_pattern": r"^\s*sub\s+([a-zA-Z_]\w*)|^\s*package\s+([\w:]+)",
        "keywords": r"\b(my|our|local|sub|if|else|elsif|for|foreach|while|until|use|require|package|print|say)\b",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "kotlin": {
        "extensions": [".kt", ".kts"],
        "symbol_pattern": r"^\s*(?:public|private|protected|internal|open|final|override|suspend|inline|\s)*fun\s+(?:<[^>]*>\s*)?(?:[a-zA-Z_]\w*\.)?([a-zA-Z_]\w*)|^\s*(?:data\s+|sealed\s+|open\s+|abstract\s+)*(?:class|interface|object|enum\s+class)\s+([a-zA-Z_]\w*)",
        "keywords": r"\b(fun|val|var|if|else|when|for|while|return|class|interface|package|import|true|false|null|object|is|in)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(\".*?\")",
        "numbers": r"\b\d+\b"
    },
    "swift": {
        "extensions": [".swift"],
        "symbol_pattern": r"^\s*(?:public|private|internal|fileprivate|open|final|static|class|override|\s)*func\s+([a-zA-Z_]\w*)|^\s*(?:public|private|internal|fileprivate|open|final|\s)*(?:class|struct|enum|protocol|extension|actor)\s+([a-zA-Z_]\w*)",
        "keywords": r"\b(let|var|func|if|else|for|in|while|switch|case|return|class|struct|enum|protocol|import|true|false|nil|public|private|internal|fileprivate|open)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(\".*?\")",
        "numbers": r"\b\d+\b"
    },
    "dart": {
        "extensions": [".dart"],
        "symbol_pattern": r"^\s*(?:abstract\s+|final\s+|sealed\s+|base\s+|interface\s+|mixin\s+)*(?:class|enum|extension|mixin)\s+([a-zA-Z_]\w*)|^\s*(?:static\s+)?[\w<>\[\]?]+\s+([a-zA-Z_]\w*)\s*\([^;{}]*\)\s*(?:async\s*)?(?:\{.*|=>.*)?$",
        "keywords": r"\b(var|final|const|if|else|for|in|while|do|switch|case|break|continue|return|void|import|as|show|hide|true|false|null|class|extends|with|implements|enum|mixin)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "elixir": {
        "extensions": [".ex", ".exs"],
        "symbol_pattern": r"^\s*(?:defp?|defmodule|defprotocol|defimpl)\s+(?:[A-Z][\w.]*\.)?([a-zA-Z_]\w*[?!=]?)",
        "keywords": r"\b(def|defmodule|defp|if|else|case|cond|fn|end|true|false|nil|do|require|alias|import|use|with)\b|:\w+",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "caffeine": {
        "extensions": [".caffeine"],
        "keywords": r"\b(MOVE|INSERT|WAIT|COMMAND|TYPE)\b",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "makefile": {
        "extensions": [".mk"],
        "keywords": r"^[^\s#][^:=]*:|\b(ifeq|ifneq|else|endif|include|export|define|endef|foreach|call|shell)\b",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?!\\1).)*?\1",
        "numbers": r"\b\d+\b"
    },
    "csv_preview": {
        "extensions": [],
        "language_name": "csv_preview",
        "keywords": r"[┌┬┐├┼┤└┴┘│─]",
        "comments": r"",
        "strings": r"",
        "numbers": r""
    }
}

# コメント削除 (:delcomm) 用の正確なコメント種別。
# comments 正規表現はハイライト用で、Markdown の引用のように
# コメントでないものも含むため、削除にはこちらを使う。
_COMMENT_SYNTAX = {
    "python": (["#"], [], ("'", '"')),
    "javascript": (["//"], [("/*", "*/")], ("'", '"', "`")),
    "typescript": (["//"], [("/*", "*/")], ("'", '"', "`")),
    "c_cpp": (["//"], [("/*", "*/")], ("'", '"')),
    "go": (["//"], [("/*", "*/")], ('"', "`")),
    "rust": (["//"], [("/*", "*/")], ('"',)),
    "java": (["//"], [("/*", "*/")], ("'", '"')),
    "php": (["//", "#"], [("/*", "*/")], ("'", '"')),
    "kotlin": (["//"], [("/*", "*/")], ('"',)),
    "swift": (["//"], [("/*", "*/")], ('"',)),
    "dart": (["//"], [("/*", "*/")], ("'", '"')),
    "ruby": (["#"], [], ("'", '"', "`")),
    "shell": (["#"], [], ("'", '"')),
    "perl": (["#"], [], ("'", '"')),
    "elixir": (["#"], [], ("'", '"')),
    "caffeine": (["#"], [], ("'", '"')),
    "makefile": (["#"], [], ("'", '"')),
    "lua": (["--"], [("--[[", "]]")], ("'", '"')),
    "css": ([], [("/*", "*/")], ("'", '"')),
    "html": ([], [("<!--", "-->")], ("'", '"')),
}
for _lang, (_line, _block, _quotes) in _COMMENT_SYNTAX.items():
    if _lang in DEFAULT_SYNTAX_RULES:
        DEFAULT_SYNTAX_RULES[_lang]["line_comments"] = _line
        DEFAULT_SYNTAX_RULES[_lang]["block_comments"] = _block
        DEFAULT_SYNTAX_RULES[_lang]["string_quotes"] = _quotes
        # delete_comments が言語固有の構文 (heredoc・正規表現
        # リテラル・入れ子ブロック等) を判定するための言語名
        DEFAULT_SYNTAX_RULES[_lang]["comment_language"] = _lang
for _lang in ("markdown", "diff", "csv_preview"):
    if _lang in DEFAULT_SYNTAX_RULES:
        DEFAULT_SYNTAX_RULES[_lang]["no_comments"] = True
# JSON はコメントなし。JavaScript 扱いだと // が消えてしまう。
DEFAULT_SYNTAX_RULES["javascript"]["extensions"] = [
    e for e in DEFAULT_SYNTAX_RULES["javascript"]["extensions"]
    if e != ".json"]
DEFAULT_SYNTAX_RULES["json"] = {
    "extensions": [".json"],
    "display_name": "JSON",
    "no_comments": True,
    "keywords": r"\b(true|false|null)\b",
    "comments": r"",
    "strings": r'("(?:\\.|[^"\\])*")\s*:|("(?:\\.|[^"\\])*")',
    "numbers": r"-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b",
}
DEFAULT_SYNTAX_RULES["makefile"]["display_name"] = "Make"

DEFAULT_BUILD_COMMANDS = {
    ".py": "python3 \"{filename}\"",
    ".js": "node \"{filename}\"",
    ".go": "go run \"{filename}\"",
    ".c": "gcc \"{filename}\" -o \"{base}\" && \"./{base}\"",
    ".cpp": "g++ \"{filename}\" -o \"{base}\" && \"./{base}\"",
    ".cc": "g++ \"{filename}\" -o \"{base}\" && \"./{base}\"",
    ".sh": "bash \"{filename}\"",
    ".rs": "rustc \"{filename}\" && \"./{base}\"",
    ".java": "javac \"{filename}\" && java \"{base}\"",
    ".rb": "ruby \"{filename}\"",
    ".php": "php -S localhost:8000 \"{filename}\"",
    ".ts": "ts-node \"{filename}\"",
    ".tsx": "ts-node \"{filename}\"",
    ".bash": "bash \"{filename}\"",
    ".lua": "lua \"{filename}\"",
    ".pl": "perl \"{filename}\"",
    ".kt": "kotlinc \"{filename}\" -include-runtime -d \"{base}\".jar && java -jar \"{base}\".jar",
    ".kts": "kotlin \"{filename}\"",
    ".swift": "swift \"{filename}\"",
    ".dart": "dart run \"{filename}\"",
    ".ex": "elixir \"{filename}\"",
    ".exs": "elixir \"{filename}\""
}


def get_config_dir():
    """設定ディレクトリのパスを取得"""
    home_dir = os.path.expanduser("~")
    return os.path.join(home_dir, ".caffee_setting")

def load_config():
    """ユーザー設定ファイル(setting.json)を読み込む"""
    setting_dir = get_config_dir()
    setting_file = os.path.join(setting_dir, "setting.json")
    user_config = {}
    load_error = None

    try:
        os.makedirs(setting_dir, exist_ok=True)
    except OSError as e:
        load_error = f"Config dir error: {e}"

    if os.path.exists(setting_file):
        try:
            with open(setting_file, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                user_config = loaded
            else:
                load_error = "Config load error: setting.json must contain a JSON object"
        except (json.JSONDecodeError, OSError) as e:
            load_error = f"Config load error: {e}"
            
    return user_config, load_error

def load_ai_api_config():
    """AI API設定ファイル(ai_api.json)を読み込む"""
    setting_dir = get_config_dir()
    setting_file = os.path.join(setting_dir, "ai_api.json")
    ai_config = {}
    load_error = None

    if os.path.exists(setting_file):
        try:
            with open(setting_file, 'r', encoding='utf-8') as f:
                loaded_config = json.load(f)
            if isinstance(loaded_config, dict):
                ai_config = loaded_config
            else:
                load_error = "AI API Config load error: ai_api.json must contain a JSON object"
        except (json.JSONDecodeError, OSError) as e:
            load_error = f"AI API Config load error: {e}"

    return ai_config, load_error


def user_config_diff(config, plugin_defaults=None, plugin_templates=None):
    """setting.json に書く分 (デフォルトと違う項目だけ) を返す。

    プラグイン登録キーは、登録デフォルトと等しい間は書かない。
    テンプレートは、組み込み・プラグイン登録と違う分だけ書く
    (全部書くと、プラグインを外した後もそのテンプレートが
    ユーザー設定として残り続けてしまう)。
    """
    plugin_defaults = plugin_defaults or {}
    plugin_templates = plugin_templates or {}
    user_config = {}
    for key, value in config.items():
        if key == "templates" and isinstance(value, dict):
            default_templates = DEFAULT_CONFIG.get("templates", {})
            diff = {
                lang: body for lang, body in value.items()
                if default_templates.get(lang) != body
                and plugin_templates.get(lang) != body
            }
            if diff:
                user_config[key] = diff
        elif key in DEFAULT_CONFIG:
            if DEFAULT_CONFIG[key] != value:
                user_config[key] = value
        elif key in plugin_defaults:
            if plugin_defaults[key] != value:
                user_config[key] = value
        else:
            user_config[key] = value
    return user_config


class _TrackedLines(list):
    """変更のたびに version が増える行リスト。

    検索結果のような「バッファ位置を指すキャッシュ」が、編集後に
    古い位置を指したままになっていないか判定するために使う。
    直接 buffer.lines[...] = ... と書く既存コードでも検知できる。
    owner (Buffer) があれば、行の挿入/削除に合わせて行ごとの
    改行コード (line_endings) も同期する。混在改行ファイルで
    行を足したり消したりしても、他の行の改行がずれない。
    """

    def __init__(self, iterable=(), owner=None):
        super().__init__(iterable)
        self.version = 0
        self._owner = owner

    def _bump(self):
        self.version += 1

    def _sync(self, method, *args):
        owner = getattr(self, "_owner", None)
        if owner is not None:
            getattr(owner, method)(*args)

    def __setitem__(self, index, value):
        if isinstance(index, slice):
            values = list(value)
            start, stop, step = index.indices(len(self))
            if step == 1:
                self._sync("_endings_replace_slice", start, stop,
                           len(values))
            super().__setitem__(index, values)
        else:
            super().__setitem__(index, value)
        self._bump()

    def __delitem__(self, index):
        if isinstance(index, slice):
            start, stop, step = index.indices(len(self))
            if step == 1:
                self._sync("_endings_delete_slice", start, stop)
            super().__delitem__(index)
        else:
            idx = index if index >= 0 else len(self) + index
            self._sync("_endings_delete_slice", idx, idx + 1)
            super().__delitem__(index)
        self._bump()

    def __iadd__(self, other):
        values = list(other)
        self._sync("_endings_append", len(values))
        result = super().__iadd__(values)
        self._bump()
        return result

    def __imul__(self, n):
        old_len = len(self)
        result = super().__imul__(n)
        if n <= 0:
            self._sync("_endings_clear")
        elif n > 1:
            self._sync("_endings_repeat", old_len, n)
        self._bump()
        return result

    def append(self, item):
        self._sync("_endings_append", 1)
        super().append(item)
        self._bump()

    def extend(self, iterable):
        values = list(iterable)
        self._sync("_endings_append", len(values))
        super().extend(values)
        self._bump()

    def insert(self, index, item):
        idx = index
        if idx < 0:
            idx = max(0, len(self) + idx)
        idx = min(idx, len(self))
        self._sync("_endings_insert", idx)
        super().insert(index, item)
        self._bump()

    def pop(self, index=-1):
        idx = index if index >= 0 else len(self) + index
        result = super().pop(index)
        self._sync("_endings_delete_slice", idx, idx + 1)
        self._bump()
        return result

    def remove(self, item):
        idx = self.index(item)
        super().remove(item)
        self._sync("_endings_delete_slice", idx, idx + 1)
        self._bump()

    def clear(self):
        super().clear()
        self._sync("_endings_clear")
        self._bump()

    def sort(self, **kwargs):
        # 改行は行位置の区切りとして残す (内容だけ並び替える)
        super().sort(**kwargs)
        self._bump()

    def reverse(self):
        super().reverse()
        self._bump()


_VALID_ENDINGS = ("\n", "\r\n", "\r")


class Buffer:
    """エディタのテキスト内容を保持するクラス。

    line_endings は各行の直後の改行コードで、lines と同じ長さを
    保つ (最終行は末尾改行がなければ "")。行の挿入/削除では
    _TrackedLines 経由で自動同期される。
    """
    def __init__(self, lines=None, line_endings=None, newline="\n"):
        self.newline = newline if newline in _VALID_ENDINGS else "\n"
        initial = list(lines) if lines else [""]
        self._line_endings = self._normalize_endings(
            line_endings, len(initial))
        self._lines = _TrackedLines(initial, owner=self)

    def _normalize_endings(self, endings, count):
        result = []
        for i in range(count):
            ending = endings[i] if endings and i < len(endings) else None
            if ending in _VALID_ENDINGS or ending == "":
                result.append(ending)
            else:
                # 未設定は "" (join 時に主改行へフォールバックする。
                # newline を後から設定する既存コードでも効く)
                result.append("")
        return result

    @property
    def line_endings(self):
        return self._line_endings

    @line_endings.setter
    def line_endings(self, value):
        self._line_endings = self._normalize_endings(
            list(value) if value else [], len(self._lines))

    def _style_ending(self, near=None):
        """新しい行の区切りに使う改行 (近くの行のものを優先)。"""
        endings = self._line_endings
        if near is not None:
            for idx in (near - 1, near, near + 1):
                if 0 <= idx < len(endings) \
                        and endings[idx] in _VALID_ENDINGS:
                    return endings[idx]
        for ending in endings:
            if ending in _VALID_ENDINGS:
                return ending
        return self.newline

    def _endings_insert(self, idx):
        endings = self._line_endings
        if idx >= len(endings):
            # 末尾へ追加: それまで最終行だった行に区切りを付け、
            # 新しい最終行の末尾状態 (改行有無) を引き継ぐ
            if endings and endings[-1] == "":
                endings[-1] = self._style_ending(idx)
                endings.append("")
            else:
                endings.append(self._style_ending(idx))
            return
        endings.insert(idx, self._style_ending(idx))

    def _endings_append(self, count):
        for _ in range(count):
            self._endings_insert(len(self._line_endings))

    def _endings_delete_slice(self, start, stop):
        del self._line_endings[start:stop]

    def _endings_replace_slice(self, start, stop, new_count):
        endings = self._line_endings
        if new_count == 0:
            del endings[start:stop]
            return
        if stop > start:
            # 置き換えられた最後の行の改行を、新しい最後の行が引き継ぐ
            last = endings[stop - 1]
            style = self._style_ending(start)
            replacement = [style] * (new_count - 1) + [last]
        else:
            # 純粋な挿入 (vim の行貼り付け等)
            replacement = [self._style_ending(start)] * new_count
            if start >= len(endings) and endings and endings[-1] == "":
                endings[-1] = self._style_ending(start)
                replacement[-1] = ""
        endings[start:stop] = replacement

    def _endings_clear(self):
        self._line_endings = []

    def _endings_repeat(self, old_len, times):
        self._line_endings = (self._line_endings[:old_len] * times)

    @property
    def lines(self):
        return self._lines

    @lines.setter
    def lines(self, value):
        # 差し替え自体も変更として扱う (オブジェクト同一性で検知)。
        # undo/redo・delcomm・replace-all のような全体差し替えでは、
        # 旧行との対応付けで改行を引き継ぐ (削除行の改行は落とし、
        # 挿入行には近くの改行を使う)。
        new_lines = list(value) if value else [""]
        old_lines = list(self._lines)
        old_endings = list(self._line_endings)
        if len(old_endings) < len(old_lines):
            old_endings += [self.newline] * (
                len(old_lines) - len(old_endings))
        new_endings = [None] * len(new_lines)
        # 共通の前後を先に剥がす。全体へ difflib を掛けると
        # 大きいファイルの Undo/置換が毎回重くなる。変化部分が
        # 大きすぎる場合は位置対応で改行を引き継ぐ (近似だが、
        # 前後の不変部分は正確に保たれる)。
        prefix = 0
        limit = min(len(old_lines), len(new_lines))
        while prefix < limit and old_lines[prefix] == new_lines[prefix]:
            prefix += 1
        suffix = 0
        while suffix < limit - prefix and \
                old_lines[len(old_lines) - 1 - suffix] == \
                new_lines[len(new_lines) - 1 - suffix]:
            suffix += 1
        for k in range(prefix):
            new_endings[k] = old_endings[k]
        for k in range(suffix):
            new_endings[len(new_lines) - 1 - k] = \
                old_endings[len(old_lines) - 1 - k]
        old_mid = old_lines[prefix:len(old_lines) - suffix]
        new_mid_len = len(new_lines) - suffix - prefix
        if old_mid and new_mid_len > 0:
            if len(old_mid) + new_mid_len <= 4000:
                matcher = difflib.SequenceMatcher(
                    None, old_mid,
                    new_lines[prefix:prefix + new_mid_len],
                    autojunk=False)
                for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                    if tag == "equal":
                        for k in range(j2 - j1):
                            new_endings[prefix + j1 + k] = \
                                old_endings[prefix + i1 + k]
                    elif tag == "replace":
                        # 最後の新しい行が、置き換えられた最後の
                        # 行の改行を継ぐ
                        if j2 > j1 and i2 > i1:
                            new_endings[prefix + j2 - 1] = \
                                old_endings[prefix + i2 - 1]
                            paired = min(i2 - i1, j2 - j1)
                            for k in range(paired - 1):
                                new_endings[prefix + j1 + k] = \
                                    old_endings[prefix + i1 + k]
            else:
                paired = min(len(old_mid), new_mid_len)
                for k in range(paired):
                    new_endings[prefix + k] = old_endings[prefix + k]
                # 変化部分の最後の行は旧・変化部分の最後の改行を継ぐ
                new_endings[prefix + new_mid_len - 1] = \
                    old_endings[prefix + len(old_mid) - 1]
        style = self._style_ending()
        for i, ending in enumerate(new_endings):
            if ending is None:
                # 近くの確定済み改行を優先する
                for idx in (i - 1, i + 1):
                    if 0 <= idx < len(new_endings) and \
                            new_endings[idx] in _VALID_ENDINGS:
                        ending = new_endings[idx]
                        break
                new_endings[i] = ending if ending in _VALID_ENDINGS \
                    else style
        self._line_endings = new_endings
        self._lines = _TrackedLines(new_lines, owner=self)

    def __len__(self):
        return len(self.lines)

    def __getitem__(self, index):
        return self.lines[index]

    def get_content(self):
        return self.lines[:]

    def set_content(self, lines, line_endings=None, newline=None):
        if line_endings is None and newline is None:
            self.lines = list(lines) if lines else [""]
            return
        # 改行情報が明示された差し替え (Undo/Redo) は対応付けの
        # 推定 (difflib) をせず、そのまま復元する
        new_lines = list(lines) if lines else [""]
        if newline in _VALID_ENDINGS:
            self.newline = newline
        self._line_endings = self._normalize_endings(
            list(line_endings) if line_endings is not None
            else list(self._line_endings), len(new_lines))
        self._lines = _TrackedLines(new_lines, owner=self)

    def clone(self):
        return Buffer([line for line in self.lines],
                      line_endings=list(self._line_endings),
                      newline=self.newline)


def _decode_macro_escapes(text):
    """マクロ文字列中のエスケープだけを展開する (日本語を壊さない)。"""
    return (text.replace('\\\\', '\x00')
                .replace('\\n', '\n').replace('\\t', '\t')
                .replace('\\r', '\r').replace('\\"', '"')
                .replace("\\'", "'").replace('\x00', '\\'))


class MacroManager:
    """CAFFEINE マクロ言語の実行を管理するクラス"""
    def __init__(self, editor):
        self.editor = editor
        self.variables = {}

    # マクロ式の数値上限。9**9**9 のような冪乗で巨大整数を
    # 計算してエディタが固まるのを防ぐ (他人からもらった
    # .caffeine を実行する経路があるため)。
    _EXPR_MAX_LENGTH = 200
    _EXPR_MAX_NODES = 100
    _EXPR_MAX_ABS = 10 ** 18

    def _eval_expression(self, expr):
        """式を評価して値を返す。変数展開も行う。

        eval は使わず、AST を辿って四則演算・比較・論理演算だけを
        許可する。冪乗や中間結果には上限があり、上限を超えた式や
        評価できない式は、従来どおり文字列のまま返す。
        """
        # 変数をその値で置換（長い名前から順に置換して部分一致を避ける）
        processed_expr = expr
        for var in sorted(self.variables.keys(), key=len, reverse=True):
            # 単語境界を考慮して置換
            processed_expr = re.sub(r'\b' + re.escape(var) + r'\b', str(self.variables[var]), processed_expr)

        if len(processed_expr) > self._EXPR_MAX_LENGTH:
            return processed_expr
        # 許可される文字のみが含まれているか確認（セキュリティのため）
        if not re.match(r'^[0-9\s\+\-\*\/\(\)\%\>\<\=\!\&\|\.]+$', processed_expr):
            return processed_expr
        try:
            tree = ast.parse(processed_expr, mode='eval')
            if sum(1 for _ in ast.walk(tree)) > self._EXPR_MAX_NODES:
                return processed_expr
            return self._eval_ast_node(tree.body)
        except Exception:
            return processed_expr

    def _check_expr_number(self, value):
        """マクロ式の中間結果が上限内か確認して返す。"""
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            if abs(value) > self._EXPR_MAX_ABS:
                raise ValueError("macro expression result too large")
            return value
        if isinstance(value, float):
            if not math.isfinite(value) or abs(value) > self._EXPR_MAX_ABS:
                raise ValueError("macro expression result too large")
            return value
        raise ValueError("unsupported macro expression value")

    def _eval_ast_node(self, node):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return self._check_expr_number(node.value)
            raise ValueError("unsupported constant")
        if isinstance(node, ast.UnaryOp):
            operand = self._eval_ast_node(node.operand)
            if isinstance(node.op, ast.UAdd):
                return self._check_expr_number(+operand)
            if isinstance(node.op, ast.USub):
                return self._check_expr_number(-operand)
            if isinstance(node.op, ast.Not):
                return not operand
            raise ValueError("unsupported unary operator")
        if isinstance(node, ast.BoolOp):
            result = self._eval_ast_node(node.values[0])
            for value_node in node.values[1:]:
                if isinstance(node.op, ast.And) and not result:
                    return result
                if isinstance(node.op, ast.Or) and result:
                    return result
                result = self._eval_ast_node(value_node)
            return result
        if isinstance(node, ast.Compare):
            left = self._eval_ast_node(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                right = self._eval_ast_node(comparator)
                if isinstance(op, ast.Eq):
                    ok = left == right
                elif isinstance(op, ast.NotEq):
                    ok = left != right
                elif isinstance(op, ast.Lt):
                    ok = left < right
                elif isinstance(op, ast.LtE):
                    ok = left <= right
                elif isinstance(op, ast.Gt):
                    ok = left > right
                elif isinstance(op, ast.GtE):
                    ok = left >= right
                else:
                    raise ValueError("unsupported comparison")
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.BinOp):
            left = self._eval_ast_node(node.left)
            right = self._eval_ast_node(node.right)
            if isinstance(node.op, ast.Pow):
                # 計算前に結果の桁数を見積もる。9**9**9 は
                # 内側の 9**9 の時点で上限を超えて弾かれる。
                if abs(right) > 64:
                    raise ValueError("macro exponent too large")
                if abs(left) > 1 and right > 0:
                    digits = right * math.log10(abs(left))
                    if digits > 18:
                        raise ValueError("macro expression result too large")
                return self._check_expr_number(left ** right)
            if isinstance(node.op, ast.Add):
                result = left + right
            elif isinstance(node.op, ast.Sub):
                result = left - right
            elif isinstance(node.op, ast.Mult):
                result = left * right
            elif isinstance(node.op, ast.Div):
                result = left / right
            elif isinstance(node.op, ast.FloorDiv):
                result = left // right
            elif isinstance(node.op, ast.Mod):
                result = left % right
            elif isinstance(node.op, ast.BitAnd):
                result = left & right
            elif isinstance(node.op, ast.BitOr):
                result = left | right
            else:
                raise ValueError("unsupported binary operator")
            return self._check_expr_number(result)
        raise ValueError("unsupported macro expression")

    def _substitute_vars(self, text):
        """文字列内の {var} を変数の値で置換する"""
        try:
            return text.format(**self.variables)
        except (KeyError, ValueError, IndexError):
            # formatが失敗した場合は、手動で置換を試みる
            result = text
            for var, val in self.variables.items():
                result = result.replace(f"{{{var}}}", str(val))
            return result

    def run_file(self, filename):
        """指定された .caffeine ファイルを読み込んで実行する"""
        if not filename:
            self.editor.set_status("Usage: macro <filename>", timeout=3)
            return

        # Try adding extension if not present
        if not os.path.exists(filename) and not filename.endswith(".caffeine"):
            if os.path.exists(filename + ".caffeine"):
                filename += ".caffeine"

        if not os.path.exists(filename):
            # Try ~/.caffee_setting/macros/ if not found
            macro_dir = os.path.join(get_config_dir(), "macros")
            alt_path = os.path.join(macro_dir, filename)
            if not alt_path.endswith(".caffeine"):
                alt_path += ".caffeine"
            
            if os.path.exists(alt_path):
                filename = alt_path
            else:
                self.editor.set_status(f"Macro file not found: {filename}", timeout=4)
                return

        try:
            with open(filename, 'r', encoding='utf-8') as f:
                raw_lines = f.readlines()
            
            self.editor.set_status(f"Running macro: {os.path.basename(filename)}...")
            self.editor.draw_ui()
            self.editor.stdscr.refresh()

            self.variables = {}
            lines = [line.strip() for line in raw_lines]
            
            # ジャンプテーブルの作成（IF/ELSE/ENDIF, LOOP/ENDLOOP）
            jump_table = {}
            stack = []
            for i, line in enumerate(lines):
                if not line or line.startswith('#'):
                    continue
                parts = line.split()
                cmd = parts[0].upper()
                if cmd in ('IF', 'LOOP'):
                    stack.append(i)
                elif cmd == 'ELSE':
                    if stack:
                        top_cmd = lines[stack[-1]].split()[0].upper()
                        if top_cmd == 'IF':
                            start_if = stack.pop()
                            jump_table[start_if] = i
                            stack.append(i)
                elif cmd == 'ENDIF':
                    if stack:
                        start = stack.pop()
                        jump_table[start] = i
                elif cmd == 'ENDLOOP':
                    if stack:
                        start = stack.pop()
                        jump_table[start] = i
                        jump_table[i] = start

            pc = 0
            loop_counters = {} # pc -> current_count

            while pc < len(lines):
                line = lines[pc]
                if not line or line.startswith('#'):
                    pc += 1
                    continue
                
                # 行の先頭が : ならエディタコマンドとして実行
                if line.startswith(':'):
                    self.editor.execute_command(self._substitute_vars(line[1:]))
                    pc += 1
                    continue

                parts = line.split(maxsplit=1)
                cmd = parts[0].upper()
                args = parts[1] if len(parts) > 1 else ""
                
                if cmd == 'SET':
                    var_parts = args.split(maxsplit=1)
                    if len(var_parts) == 2:
                        var_name, expr = var_parts
                        self.variables[var_name] = self._eval_expression(expr)
                    pc += 1
                elif cmd == 'IF':
                    condition = self._eval_expression(args)
                    if not condition:
                        if pc in jump_table:
                            target = jump_table[pc]
                            # If we jump to ELSE, we want to start executing after it.
                            if lines[target].split()[0].upper() == 'ELSE':
                                pc = target + 1
                            else:
                                pc = target
                        else:
                            pc += 1
                    else:
                        pc += 1
                elif cmd == 'ELSE':
                    if pc in jump_table:
                        pc = jump_table[pc]
                    else:
                        pc += 1
                elif cmd == 'ENDIF':
                    pc += 1
                elif cmd == 'LOOP':
                    if pc not in loop_counters:
                        try:
                            count = int(self._eval_expression(args))
                            loop_counters[pc] = count
                        except (ValueError, TypeError):
                            loop_counters[pc] = 0
                    
                    if loop_counters[pc] > 0:
                        pc += 1
                    else:
                        del loop_counters[pc]
                        if pc in jump_table:
                            pc = jump_table[pc] + 1
                        else:
                            pc += 1
                elif cmd == 'ENDLOOP':
                    start_pc = jump_table.get(pc)
                    if start_pc is not None:
                        loop_counters[start_pc] -= 1
                        pc = start_pc
                    else:
                        pc += 1
                elif cmd == 'MOVE':
                    try:
                        processed_args = self._substitute_vars(args)
                        coords = processed_args.split()
                        y = int(self._eval_expression(coords[0]))
                        x = int(self._eval_expression(coords[1]))
                        self.editor.move_cursor_to(y, x)
                    except (ValueError, IndexError):
                        pass
                    pc += 1
                elif cmd == 'INSERT':
                    text = self._substitute_vars(args)
                    if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
                        text = text[1:-1]
                    # Escape sequences handling
                    text = _decode_macro_escapes(text)
                    self.editor.insert_text(text)
                    pc += 1
                elif cmd == 'WAIT':
                    try:
                        ms = int(self._eval_expression(args))
                        curses.napms(ms)
                        # 待機中に画面を更新して進捗を見せる
                        self.editor.draw_ui()
                        self.editor.draw_content()
                        self.editor.stdscr.refresh()
                    except (ValueError, TypeError):
                        pass
                    pc += 1
                elif cmd == 'COMMAND':
                    cmd_to_exec = self._substitute_vars(args)
                    if (cmd_to_exec.startswith('"') and cmd_to_exec.endswith('"')) or (cmd_to_exec.startswith("'") and cmd_to_exec.endswith("'")):
                        cmd_to_exec = cmd_to_exec[1:-1]
                    self.editor.execute_command(cmd_to_exec)
                    pc += 1
                elif cmd == 'TYPE':
                    # 1文字ずつタイプする（演出用）
                    text = self._substitute_vars(args)
                    if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
                        text = text[1:-1]
                    text = _decode_macro_escapes(text)
                    for char in text:
                        self.editor.insert_text(char)
                        self.editor.draw_ui()
                        self.editor.draw_content()
                        self.editor.stdscr.refresh()
                        curses.napms(50)
                    pc += 1
                else:
                    pc += 1
                
            self.editor.set_status(f"Macro finished: {os.path.basename(filename)}", timeout=3)
        except Exception as e:
            self.editor.set_status(f"Macro Error: {e}", timeout=5)


class PluginManager:
    """プラグインの有効・無効を管理するクラス"""
    def __init__(self, config_dir):
        self.plugin_dir = os.path.join(config_dir, "plugins")
        self.disabled_dir = os.path.join(self.plugin_dir, "disabled")
        self.items = []
        self.selected_index = 0
        self.scroll_offset = 0
        
        # ディレクトリ作成
        if not os.path.exists(self.disabled_dir):
            try:
                os.makedirs(self.disabled_dir, exist_ok=True)
            except OSError: pass
        
        self.refresh_list()

    def refresh_list(self):
        self.items = []
        
        # Active plugins
        if os.path.exists(self.plugin_dir):
            for f in glob.glob(os.path.join(self.plugin_dir, "*.py")):
                if os.path.basename(f).startswith("_"): continue
                self.items.append({
                    "name": os.path.basename(f),
                    "path": f,
                    "enabled": True
                })

        # Disabled plugins
        # "_" 始まりは共通モジュール/下書きでプラグインではないので、
        # 有効側と同じく一覧に出さない (disabled/_foo.py を有効化すると
        # plugins/_foo.py へ移って一覧から消える、という食い違いを防ぐ)。
        if os.path.exists(self.disabled_dir):
            for f in glob.glob(os.path.join(self.disabled_dir, "*.py")):
                if os.path.basename(f).startswith("_"): continue
                self.items.append({
                    "name": os.path.basename(f),
                    "path": f,
                    "enabled": False
                })

        self.items.sort(key=lambda x: (x["name"], not x["enabled"]))
        # インデックス範囲の修正
        if self.selected_index >= len(self.items):
            self.selected_index = max(0, len(self.items) - 1)

    def navigate(self, delta):
        if not self.items: return
        self.selected_index += delta
        if self.selected_index < 0: self.selected_index = 0
        if self.selected_index >= len(self.items): self.selected_index = len(self.items) - 1

    def toggle_current(self):
        if not self.items: return None
        
        item = self.items[self.selected_index]
        src = item["path"]

        if item["enabled"]:
            dst = os.path.join(self.disabled_dir, item["name"])
            dst_label = "disabled/"
        else:
            dst = os.path.join(self.plugin_dir, item["name"])
            dst_label = "plugins/"
        if os.path.exists(dst):
            # 同名が両方にある状態で切り替えると、shutil.move が
            # 移動先を黙って上書きして片方を消してしまう。
            self.refresh_list()
            return (f"Cannot toggle {item['name']}: it already exists "
                    f"in {dst_label}. Rename or remove one first.")

        try:
            shutil.move(src, dst)
            
            self.refresh_list()
            return "Restart editor to apply changes."
        except OSError as e:
            return f"Error toggling plugin: {e}"

    def draw(self, stdscr, height, width, colors):
        stdscr.erase()
        
        # Header
        header = " Plugin Manager "
        try:
            stdscr.addstr(0, 0, header.ljust(width), colors["header"] | curses.A_BOLD)
            stdscr.addstr(1, 0, " [Space/Enter] Toggle  [Esc] Back ", colors["ui_border"])
            stdscr.addstr(2, 0, "─" * width, colors["ui_border"])
        except curses.error: pass
        
        # List
        list_h = height - 4
        list_start_y = 3
        
        if self.selected_index < self.scroll_offset:
            self.scroll_offset = self.selected_index
        elif self.selected_index >= self.scroll_offset + list_h:
            self.scroll_offset = self.selected_index - list_h + 1

        for i in range(list_h):
            idx = self.scroll_offset + i
            if idx >= len(self.items): break
            
            item = self.items[idx]
            y = list_start_y + i
            
            marker = "[x]" if item["enabled"] else "[ ]"
            prefix = "> " if idx == self.selected_index else "  "
            display_str = f"{prefix}{marker} {item['name']}"
            
            attr = colors["header"] | curses.A_REVERSE if idx == self.selected_index else colors["header"]
            
            try:
                # 名前部分の色分け
                stdscr.addstr(y, 1, display_str.ljust(width-2), attr)
            except curses.error: pass


class KeybindingSettingsManager:
    """フッターに表示するキーバインディングを対話的に編集するクラス"""
    def __init__(self, editor):
        self.editor = editor
        self._config = editor.config
        self.items = []
        self.selected_index = 0
        self.scroll_offset = 0
        self.refresh_list()

    @property
    def config(self):
        # アセット適用/reload で editor.config が差し替わっても
        # 古い dict を編集し続けないよう、常に現在の config を見る
        editor = getattr(self, "editor", None)
        if editor is not None and getattr(editor, "config", None) is not None:
            return editor.config
        return self._config

    @config.setter
    def config(self, value):
        self._config = value
        editor = getattr(self, "editor", None)
        if editor is not None:
            editor.config = value

    def refresh_list(self):
        self.items = []
        displayed = self.config.get("displayed_keybindings", [])
        
        # DEFAULT_KEYBINDINGS のキーの順序を保持するために sorted を使う
        custom = self.config.get("keybindings", {}) or {}
        for key_id in sorted(DEFAULT_KEYBINDINGS.keys()):
            binding = DEFAULT_KEYBINDINGS[key_id]
            self.items.append({
                "id": key_id,
                "key": custom.get(key_id) or binding["key"],
                "label": binding["label"],
                "enabled": key_id in displayed
            })

    def navigate(self, delta):
        if not self.items: return
        self.selected_index += delta
        if self.selected_index < 0: self.selected_index = 0
        if self.selected_index >= len(self.items): self.selected_index = len(self.items) - 1

    def toggle_current(self):
        if not self.items: return None
        
        item = self.items[self.selected_index]
        item["enabled"] = not item["enabled"]
        
        # Update the config list (コピーしてから差し替え、共有リストを汚さない)
        displayed_list = list(self.config.get("displayed_keybindings", []) or [])
        if item["enabled"]:
            if item["id"] not in displayed_list:
                displayed_list.append(item["id"])
        else:
            if item["id"] in displayed_list:
                displayed_list.remove(item["id"])
        
        # Ensure the list in config is updated
        self.config["displayed_keybindings"] = displayed_list
        
        return "Changed. Press ^O in Settings to save."

    def draw(self, stdscr, height, width, colors):
        stdscr.erase()
        
        # Header
        header = " Keybinding Display Settings "
        try:
            stdscr.addstr(0, 0, header.ljust(width), colors["header"] | curses.A_BOLD)
            stdscr.addstr(1, 0, " [Space/Enter] Toggle  [Esc] Back to Settings ".ljust(width), colors["ui_border"])
            stdscr.addstr(2, 0, "─" * width, colors["ui_border"])
        except curses.error: pass
        
        # List
        list_h = height - 4
        list_start_y = 3
        
        if self.selected_index < self.scroll_offset:
            self.scroll_offset = self.selected_index
        elif self.selected_index >= self.scroll_offset + list_h:
            self.scroll_offset = self.selected_index - list_h + 1

        for i in range(list_h):
            idx = self.scroll_offset + i
            if idx >= len(self.items): break
            
            item = self.items[idx]
            y = list_start_y + i
            
            marker = "[x]" if item["enabled"] else "[ ]"
            prefix = "> " if idx == self.selected_index else "  "
            display_str = f"{prefix}{marker} {item['key']} {item['label']}"
            
            attr = colors["header"] | curses.A_REVERSE if idx == self.selected_index else colors["header"]
            
            try:
                stdscr.addstr(y, 1, display_str.ljust(width-2), attr)
            except curses.error: pass


class SettingsManager:
    """設定を対話的に編集するクラス"""
    def __init__(self, config, plugin_defaults=None,
                 plugin_templates=None):
        self.config = config
        # プラグイン登録のデフォルト値。値がデフォルトと等しい間は
        # setting.json に書き戻さない (ファイルから消したキーが
        # 保存のたびに復活するのを防ぐ)。
        self.plugin_defaults = plugin_defaults or {}
        self.plugin_templates = plugin_templates or {}
        self.items = []
        self.selected_index = 0
        self.scroll_offset = 0
        self.edit_mode = False
        self.edit_buffer = ""
        self.edit_cursor = 0
        self.refresh_list()

    def refresh_list(self):
        # 選択中のキーを保持したまま、config の現在値で作り直す
        # (:set やアセット適用で変わった値が古いまま残らないように)
        selected_key = None
        if self.items and 0 <= self.selected_index < len(self.items):
            selected_key = self.items[self.selected_index]["key"]
        self.items = []
        # settings.jsonに保存したい項目を列挙
        for key, value in self.config.items():
            # dict/list 項目は設定画面では編集できない (setting.jsonで編集)
            if key in ["colors", "displayed_keybindings",
                       "snippets", "templates",
                       "formatters", "linters", "keybindings",
                       "lsp_install_declined"]: continue
            self.items.append({"key": key, "value": value, "type": "setting"})

        # カスタム項目
        self.items.append({"key": "Keybindings...", "value": "", "type": "action"})

        self.items.sort(key=lambda x: x["key"])
        if selected_key is not None:
            for i, item in enumerate(self.items):
                if item["key"] == selected_key:
                    self.selected_index = i
                    break
        self.selected_index = max(
            0, min(self.selected_index, len(self.items) - 1))

    def sync_values(self):
        """表示中の値を config の現在値に合わせる (編集モード中は除く)。"""
        if self.edit_mode:
            return
        keys = {item["key"] for item in self.items}
        if any(k not in keys for k in self.config
               if k not in ("colors", "displayed_keybindings",
                            "snippets", "templates",
                            "formatters", "linters",
                            "keybindings",
                            "lsp_install_declined")):
            self.refresh_list()
            return
        for item in self.items:
            if item["type"] == "setting" and item["key"] in self.config:
                item["value"] = self.config[item["key"]]

    def navigate(self, delta):
        if self.edit_mode: return
        self.selected_index = max(0, min(self.selected_index + delta, len(self.items) - 1))

    def get_current_item(self):
        if not self.items: return None
        return self.items[self.selected_index]

    def toggle_bool(self):
        self.sync_values()
        item = self.get_current_item()
        if not item or item["type"] != "setting":
            return None
        if item["key"] == "session_restore":
            # True/False の2値ではなく manual -> auto -> off を巡回する
            mode = session_restore_mode(item["value"])
            nxt = {"manual": "auto", "auto": False, "off": True}[mode]
            item["value"] = nxt
            self.config[item["key"]] = nxt
            return (f"session_restore = {session_restore_mode(nxt)}. "
                    "Press ^O to save.")
        if isinstance(item["value"], bool):
            item["value"] = not item["value"]
            self.config[item["key"]] = item["value"]
            return "Value changed. Press ^O to save."
        return None

    def start_edit(self, editor):
        self.sync_values()
        item = self.get_current_item()
        if not item: return

        if item["type"] == "action" and item["key"] == "Keybindings...":
            editor.active_pane = 'keybinding_settings'
            return

        if item["type"] == "setting" and item["key"] == "session_restore":
            # bool のときも auto/manual/off を直接入力できるようにする
            self.edit_mode = True
            self.edit_buffer = session_restore_mode(item["value"])
            self.edit_cursor = len(self.edit_buffer)
            return

        if item["type"] == "setting" and (
                isinstance(item["value"], str)
                or (isinstance(item["value"], int)
                    and not isinstance(item["value"], bool))):
            # bool は Space のトグルで変更する (Enter編集の対象外)
            self.edit_mode = True
            self.edit_buffer = str(item["value"])
            self.edit_cursor = len(self.edit_buffer)

    def handle_edit_input(self, char_code):
        """設定値の編集入力。カーソル移動・Delete・単語削除にも対応。"""
        self.edit_cursor = max(
            0, min(getattr(self, "edit_cursor", len(self.edit_buffer)),
                   len(self.edit_buffer)))
        if char_code in (KEY_ENTER, KEY_RETURN):
            return self.apply_edit()
        elif char_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2):
            if self.edit_cursor > 0:
                self.edit_buffer = (
                    self.edit_buffer[:self.edit_cursor - 1]
                    + self.edit_buffer[self.edit_cursor:])
                self.edit_cursor -= 1
        elif char_code == getattr(curses, "KEY_DC", -999):
            if self.edit_cursor < len(self.edit_buffer):
                self.edit_buffer = (
                    self.edit_buffer[:self.edit_cursor]
                    + self.edit_buffer[self.edit_cursor + 1:])
        elif char_code == curses.KEY_LEFT:
            self.edit_cursor = max(0, self.edit_cursor - 1)
        elif char_code == curses.KEY_RIGHT:
            self.edit_cursor = min(
                len(self.edit_buffer), self.edit_cursor + 1)
        elif char_code == curses.KEY_HOME or char_code == CTRL_A:
            self.edit_cursor = 0
        elif char_code == curses.KEY_END or char_code == CTRL_E:
            self.edit_cursor = len(self.edit_buffer)
        elif char_code == CTRL_U:  # 行頭まで削除
            self.edit_buffer = self.edit_buffer[self.edit_cursor:]
            self.edit_cursor = 0
        elif char_code == CTRL_K:  # カーソル以降を削除
            self.edit_buffer = self.edit_buffer[:self.edit_cursor]
        elif char_code == CTRL_W:  # 単語削除
            start = word_left_index(self.edit_buffer, self.edit_cursor)
            self.edit_buffer = (self.edit_buffer[:start]
                                + self.edit_buffer[self.edit_cursor:])
            self.edit_cursor = start
        elif char_code == KEY_ESC:
            self.edit_mode = False
        # 印字可能文字 (日本語パス等、ASCII以外も入力できる)
        elif isinstance(char_code, str) and len(char_code) == 1 \
                and char_code.isprintable():
            self.edit_buffer = (
                self.edit_buffer[:self.edit_cursor] + char_code
                + self.edit_buffer[self.edit_cursor:])
            self.edit_cursor += 1
        elif isinstance(char_code, int) and char_code >= 32 \
                and char_code != 127 \
                and chr(char_code).isprintable():
            self.edit_buffer = (
                self.edit_buffer[:self.edit_cursor] + chr(char_code)
                + self.edit_buffer[self.edit_cursor:])
            self.edit_cursor += 1

    def insert_edit_text(self, text):
        """ペースト等の文字列を編集カーソル位置へ挿入する。"""
        text = "".join(
            ch for ch in text.replace("\r\n", " ").replace("\n", " ")
            .replace("\r", " ").replace("\t", " ")
            if ch == " " or ch.isprintable())
        if not text:
            return
        self.edit_cursor = max(
            0, min(getattr(self, "edit_cursor", len(self.edit_buffer)),
                   len(self.edit_buffer)))
        self.edit_buffer = (
            self.edit_buffer[:self.edit_cursor] + text
            + self.edit_buffer[self.edit_cursor:])
        self.edit_cursor += len(text)

    def apply_edit(self):
        item = self.get_current_item()
        if not item or item["type"] != "setting":
            self.edit_mode = False
            return None

        key = item["key"]
        raw = self.edit_buffer.strip()
        try:
            if key == "session_restore":
                new_value = normalize_session_restore_value(raw)
                if new_value is None:
                    return "Invalid value: use auto/manual/off"
            elif isinstance(item["value"], bool):
                return "Use Space to toggle this setting."
            elif isinstance(item["value"], int):
                new_value = clamp_config_value(key, int(raw))
            elif isinstance(item["value"], str):
                # enum・backup_subdir 等は sanitize と同じ検証を通す
                checked = sanitize_config({key: raw}, DEFAULT_CONFIG)
                if key in DEFAULT_CONFIG and checked[key] != raw:
                    return f"Invalid value for '{key}'."
                new_value = raw
            else:
                self.edit_mode = False
                return None
        except (ValueError, TypeError):
            return "Invalid value for type " + type(item["value"]).__name__

        item["value"] = new_value
        self.config[key] = new_value
        self.edit_mode = False
        return "Value changed. Press ^O to save."

    def save_settings(self):
        setting_file = os.path.join(get_config_dir(), "setting.json")

        # デフォルト (プラグイン登録分を含む) と違う項目のみ保存
        user_config = user_config_diff(
            self.config, self.plugin_defaults, self.plugin_templates)

        if save_json(setting_file, user_config, indent=4):
            return "Settings saved to setting.json"
        return f"Error saving settings: could not write {setting_file}"

    def draw(self, stdscr, height, width, colors):
        self.sync_values()
        stdscr.erase()
        header = " Settings Manager "
        try:
            stdscr.addstr(0, 0, header.ljust(width), colors["header"] | curses.A_BOLD)
            stdscr.addstr(1, 0, " [Enter] Edit  [Space] Toggle Bool  [^O] Save  [Esc] Back ".ljust(width), colors["ui_border"])
            stdscr.addstr(2, 0, "─" * width, colors["ui_border"])
        except curses.error: pass

        list_h = height - 4
        list_start_y = 3

        if self.selected_index < self.scroll_offset:
            self.scroll_offset = self.selected_index
        elif self.selected_index >= self.scroll_offset + list_h:
            self.scroll_offset = self.selected_index - list_h + 1

        for i in range(list_h):
            idx = self.scroll_offset + i
            if idx >= len(self.items): break

            item = self.items[idx]
            y = list_start_y + i

            prefix = "> " if idx == self.selected_index else "  "
            attr = colors["header"] | curses.A_REVERSE if idx == self.selected_index else colors["header"]

            key_str = f"{item['key']}: "
            if item['key'] == "session_restore":
                val_str = (f"{session_restore_mode(item['value'])}"
                           " (Space cycles manual/auto/off)")
            else:
                val_str = str(item['value'])

            if idx == self.selected_index and self.edit_mode:
                cur = max(0, min(getattr(self, "edit_cursor",
                                         len(self.edit_buffer)),
                                 len(self.edit_buffer)))
                val_str = (self.edit_buffer[:cur] + "_"
                           + self.edit_buffer[cur:])

            # 日本語等の全角文字でも表示幅ではみ出さないようにする
            display_str = slice_to_width(
                f"{prefix}{key_str}{val_str}", width)
            display_str += " " * max(
                0, width - get_string_display_width(display_str))

            try:
                stdscr.addstr(y, 0, display_str, attr)
            except curses.error: pass


class FileExplorer:
    def __init__(self, editor, start_path="."):
        self.editor = editor
        self.current_path = os.path.abspath(start_path)
        self.files = []
        self.selected_index = 0
        self.scroll_offset = 0

        # --- 機能追加 ---
        self.sort_by = "name" # "name", "mtime", "size"
        self.sort_order = "asc" # "asc", "desc"
        self.show_hidden = False
        self.search_query = ""
        self.show_details = editor.config.get("explorer_show_details", True)
        self._dir_mtime = None  # 自動更新の判定用
        self._dir_sig = None
        self._last_auto_check = 0.0
        self.page_size = 10  # PgUp/PgDn の移動量 (描画時に更新)
        # -----------------

        self.refresh_list()

    def cycle_sort_mode(self):
        """ソート項目を切り替える"""
        modes = ["name", "mtime", "size"]
        try:
            current_index = modes.index(self.sort_by)
            self.sort_by = modes[(current_index + 1) % len(modes)]
        except ValueError:
            self.sort_by = "name"
        self.refresh_list()
        return f"Sorted by {self.sort_by}"

    def toggle_sort_order(self):
        """ソート順を昇順/降順で切り替える"""
        self.sort_order = "desc" if self.sort_order == "asc" else "asc"
        self.refresh_list()
        return f"Order: {self.sort_order}"

    def toggle_hidden(self):
        """隠しファイルの表示を切り替える"""
        self.show_hidden = not self.show_hidden
        self.refresh_list()
        return f"Show hidden: {self.show_hidden}"

    def set_search_query(self, query):
        """検索クエリを設定する"""
        self.search_query = query if query is not None else ""
        self.refresh_list()

    def _dir_signature(self):
        """ディレクトリ内容の署名 (名前・mtime・サイズ)。

        ディレクトリ自体の mtime だけでは既存ファイルの内容変更
        (サイズ/更新時刻の変化) を検知できないため、各項目も見る。
        """
        try:
            entries = []
            with os.scandir(self.current_path) as it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                        entries.append((entry.name, st.st_mtime_ns,
                                        st.st_size))
                    except OSError:
                        entries.append((entry.name, None, None))
            return tuple(sorted(entries))
        except OSError:
            return None

    def _snapshot_dir_mtime(self):
        try:
            self._dir_mtime = os.stat(self.current_path).st_mtime
        except OSError:
            self._dir_mtime = None
        self._dir_sig = self._dir_signature()

    def maybe_auto_refresh(self, now=None, interval=1.0):
        """表示中ディレクトリが変わっていたら一覧を更新する。

        選択位置は同じ名前の項目に追従させる。更新したら True。
        """
        now = time.time() if now is None else now
        if now - self._last_auto_check < interval:
            return False
        self._last_auto_check = now
        signature = self._dir_signature()
        if signature == getattr(self, "_dir_sig", None):
            return False
        self.refresh_list()
        return True

    def refresh_list(self):
        # ソート/隠し/検索の切替で選択ファイルが変わらないよう、
        # 選択中の名前を覚えて再構築後に追従させる
        selected_name = None
        if self.files and 0 <= self.selected_index < len(self.files):
            selected_name = self.files[self.selected_index]["name"]
        # 設定変更 (explorer_show_details) を即座に反映する
        config = getattr(self.editor, "config", {}) or {}
        if "explorer_show_details" in config:
            self.show_details = bool(config["explorer_show_details"])
        try:
            items = os.listdir(self.current_path)

            if not self.show_hidden:
                items = [f for f in items if not f.startswith('.')]
            if self.search_query:
                items = [f for f in items
                         if explorer_name_matches(f, self.search_query)]

            file_details = []
            for item in items:
                path = os.path.join(self.current_path, item)
                try:
                    # lstat なら壊れた symlink でも一覧に出せる
                    st = os.lstat(path)
                except OSError:
                    continue
                is_link = os.path.islink(path)
                is_dir = os.path.isdir(path)
                file_details.append({
                    "name": item,
                    "is_dir": is_dir,
                    "is_link": is_link,
                    "is_broken_link": is_link and not os.path.exists(path),
                    "mtime": st.st_mtime,
                    "size": st.st_size,
                })

            sorted_items = sort_explorer_items(
                file_details, self.sort_by, self.sort_order)

            self.files = [{"name": "..", "is_dir": True, "mtime": 0,
                           "size": 0}] + sorted_items
            self._dirs_count = sum(1 for f in sorted_items if f["is_dir"])
            self._files_count = len(sorted_items) - self._dirs_count

            if selected_name is not None:
                for i, item in enumerate(self.files):
                    if item["name"] == selected_name:
                        self.selected_index = i
                        break
                else:
                    # 選択項目が消えた (削除/絞り込み外) 場合は
                    # 近い位置に留める
                    self.selected_index = max(
                        0, min(self.selected_index, len(self.files) - 1))
            elif self.selected_index >= len(self.files):
                self.selected_index = max(0, len(self.files) - 1)
            self._snapshot_dir_mtime()

        except OSError:
            self.files = [{"name": "..", "is_dir": True, "mtime": 0,
                           "size": 0}]
            self._dirs_count = 0
            self._files_count = 0
            self._dir_mtime = None
            self._dir_sig = None
            self.selected_index = 0

    def navigate(self, delta):
        self.selected_index += delta
        if self.selected_index < 0: self.selected_index = 0
        if self.selected_index >= len(self.files):
            self.selected_index = len(self.files) - 1

    def navigate_page(self, direction):
        self.navigate(direction * max(1, self.page_size))

    def navigate_home(self):
        self.selected_index = 0
        self.scroll_offset = 0

    def navigate_end(self):
        self.selected_index = max(0, len(self.files) - 1)

    def go_parent(self):
        """親ディレクトリへ戻る。移動したら True。"""
        parent = os.path.dirname(self.current_path)
        if parent == self.current_path:
            return False
        previous = os.path.basename(self.current_path)
        self.current_path = parent
        self.search_query = ""
        self.selected_index = 0
        self.scroll_offset = 0
        self.refresh_list()
        # 戻った先で元のディレクトリを選択しておく
        for i, item in enumerate(self.files):
            if item["name"] == previous:
                self.selected_index = i
                break
        return True

    def enter(self):
        if not self.files: return None

        selected_item = self.files[self.selected_index]
        selected_name = selected_item["name"]
        target = os.path.abspath(os.path.join(self.current_path, selected_name))

        if selected_item.get("is_broken_link"):
            # 開けないが一覧には残す (d で削除できる)
            if hasattr(self.editor, "set_status"):
                self.editor.set_status(
                    f"Broken symlink: {selected_name} "
                    "(press d to delete)", timeout=3)
            return None
        if selected_item["is_dir"]:
            self.current_path = target
            self.search_query = "" # ディレクトリ移動時に検索をリセット
            self.selected_index = 0
            self.scroll_offset = 0
            self.refresh_list()
            return None
        else:
            return target

    def prompt_for_creation(self):
        """ファイルまたはディレクトリの作成をユーザーに促す"""
        name = self.editor._prompt_for_input("Create (file or dir/): ")
        if not name:
            return "Creation cancelled."
        if not is_safe_child_name(name):
            return "Invalid name (path separators and .. are not allowed)."

        target_path = os.path.join(self.current_path, name.rstrip('/'))
        if os.path.lexists(target_path):
            return f"'{name}' already exists."

        try:
            if name.endswith('/'):
                os.makedirs(target_path)
                msg = f"Directory '{name}' created."
            else:
                with open(target_path, 'x') as f: pass
                msg = f"File '{name}' created."

            self.refresh_list()
            return msg
        except OSError as e:
            return f"Error: {e}"

    def delete_selected(self):
        """選択中のファイルまたはディレクトリを削除する"""
        if not self.files or self.selected_index == 0:
            return "Cannot delete parent directory."

        item = self.files[self.selected_index]
        name = item["name"]
        target_path = os.path.join(self.current_path, name)

        # 開いているタブ (配下のファイル含む) がある場合は、
        # 消す前にその旨を明示する。未保存変更があればなおさら。
        target_canon = canonical_path(target_path)
        open_tabs = []
        for tab in getattr(self.editor, "tabs", []) or []:
            if not getattr(tab, "filename", None) \
                    or "://" in tab.filename:
                continue
            tab_canon = canonical_path(tab.filename)
            if tab_canon == target_canon or tab_canon.startswith(
                    target_canon + os.sep):
                open_tabs.append(tab)
        prompt = f"Delete '{name}'? (y/n)"
        if open_tabs:
            unsaved = any(getattr(tab, "modified", False)
                          for tab in open_tabs)
            prompt = (f"Delete '{name}'? It is open in "
                      f"{len(open_tabs)} tab(s)"
                      + (" with unsaved changes" if unsaved else "")
                      + ". (y/n)")
        if not self.editor._prompt_for_confirmation(prompt):
             return "Deletion cancelled."

        try:
            if os.path.islink(target_path) or not item["is_dir"]:
                # symlink はリンク先ではなくリンク自体を削除する
                # (壊れた symlink・ディレクトリへの symlink 含む)
                os.remove(target_path)
            else:
                shutil.rmtree(target_path)

            self.refresh_list()
            # Adjust selection to not go out of bounds
            if self.selected_index >= len(self.files):
                self.selected_index = len(self.files) - 1

            return f"Deleted '{name}'."
        except OSError as e:
            return f"Error: {e}"

    def rename_selected(self):
        """選択中のファイルまたはディレクトリの名前を変更する"""
        if not self.files or self.selected_index == 0:
            return "Cannot rename parent directory."

        item = self.files[self.selected_index]
        old_name = item["name"]

        new_name = self.editor._prompt_for_input(f"Rename '{old_name}' to: ", default_text=old_name)

        if new_name:
            # 末尾の / は作成時と同様に許容して落とす。そのまま
            # os.rename へ渡すと生の Errno が返ってしまう。
            new_name = new_name.rstrip("/")
        if not new_name or new_name == old_name:
            return "Rename cancelled."
        if not is_safe_child_name(new_name):
            return "Invalid name (path separators and .. are not allowed)."

        old_path = os.path.join(self.current_path, old_name)
        new_path = os.path.join(self.current_path, new_name)
        if os.path.lexists(new_path):
            return f"'{new_name}' already exists."

        try:
            os.rename(old_path, new_path)
            self.refresh_list()
            # 名前変更したファイル自身だけでなく、ディレクトリ配下の
            # タブも新しいパスへ追従させる (旧パス保存で迷子にしない)
            old_abs = os.path.abspath(old_path)
            old_canon = canonical_path(old_path)
            for tab in getattr(self.editor, "tabs", []) or []:
                if not tab.filename or "://" in tab.filename:
                    continue
                tab_abs = os.path.abspath(tab.filename)
                if tab_abs == old_abs:
                    tab.filename = new_path
                elif tab_abs.startswith(old_abs + os.sep):
                    tab.filename = new_path + tab_abs[len(old_abs):]
                else:
                    tab_canon = canonical_path(tab.filename)
                    if tab_canon.startswith(old_canon + os.sep):
                        tab.filename = (new_path
                                        + tab_canon[len(old_canon):])
                    else:
                        continue
                update = getattr(self.editor,
                                 "_update_tab_git_status", None)
                if update is not None:
                    try:
                        update(tab)
                    except Exception:
                        pass
            cache = getattr(self.editor, "_git_branch_cache", None)
            if isinstance(cache, dict):
                cache.clear()
            # Try to re-select the renamed item
            for i, f in enumerate(self.files):
                if f["name"] == new_name:
                    self.selected_index = i
                    break
            return f"Renamed to '{new_name}'."
        except OSError as e:
            return f"Error: {e}"

    def draw(self, stdscr, y, x, h, w, colors):
        if h <= 0 or w <= 0:
            return
        # 小さい高さでは装飾 (区切り線・フッター) より選択行の
        # 可視性を優先する。h=3 以下で従来配置のままだと選択行が
        # フッターに上書きされる/領域外へ出て見えなくなる。
        show_header = h >= 2
        show_separator = h >= 4
        show_footer = h >= 3
        list_start_y = y + 2 if show_separator else (
            y + 1 if show_header else y)
        list_end_y = y + h - 1 if show_footer else y + h
        if h >= 5:
            list_end_y -= 1  # フッター前の空行 (従来配置)
        list_h = max(1, list_end_y - list_start_y)
        # --- 1. ヘッダー情報の準備 ---
        path_str = self.current_path
        if w > 7 and len(path_str) > w - 4:
            path_str = "..." + path_str[-(w - 7):]

        dirs_count = getattr(self, "_dirs_count", 0)
        files_count = getattr(self, "_files_count", 0)

        sort_indicator = f"{self.sort_by.capitalize()}({self.sort_order})"
        header_l = f" {path_str} [{dirs_count}D/{files_count}F] "
        header_r = f" {sort_indicator} "

        search_info = f" Query: {self.search_query}" if self.search_query else ""

        # --- 2. 描画開始 ---
        try:
            # 枠線
            stdscr.attron(colors["ui_border"])
            for i in range(h):
                stdscr.addstr(y + i, x, " " * w)
                stdscr.addch(y + i, x + w - 1, '│')
            stdscr.attroff(colors["ui_border"])

            if show_header:
                # 上部ヘッダー
                header_text = slice_to_width(header_l, w)
                header_text += " " * max(
                    0, w - get_string_display_width(header_text))
                stdscr.addstr(y, x, header_text,
                              colors["header"] | curses.A_BOLD)
                if w > len(header_r) + 1:
                    stdscr.addstr(y, x + w - len(header_r) - 1, header_r, colors["header"] | curses.A_BOLD)

            if show_separator:
                # 検索情報と区切り線
                stdscr.addstr(y + 1, x, ("─" * (w-1))[:w-1], colors["ui_border"])
                if search_info:
                    stdscr.addstr(y + 1, x + 2, slice_to_width(search_info, max(0, w - 2)), colors["header"])

        except curses.error: pass

        # --- 3. ファイルリストの描画 ---
        self.page_size = list_h
        
        if self.selected_index < self.scroll_offset:
            self.scroll_offset = self.selected_index
        elif self.selected_index >= self.scroll_offset + list_h:
            self.scroll_offset = self.selected_index - list_h + 1

        # --- Icon Theme Setup (Moved out of loop for performance) ---
        icon_theme = self.editor.config.get("explorer_icon_theme", "emoji")
        icons = self.editor.nerd_font_icons if icon_theme == "nerd_font" else self.editor.emoji_icons

        for i in range(list_h):
            idx = self.scroll_offset + i
            if idx >= len(self.files): break
            
            draw_y = list_start_y + i
            item = self.files[idx]
            f_name = item["name"]
            is_dir = item["is_dir"]
            
            attr = colors["dir"] if is_dir else colors["file"]
            if idx == self.selected_index:
                attr |= curses.A_REVERSE
            
            # --- Icon Logic ---
            icon = ""
            if f_name == "..":
                icon = icons.get("up", "⬆️")
            elif is_dir:
                icon = icons.get("dir", "📁")
            else:
                _, ext = os.path.splitext(f_name)
                # Check for full filename match first (e.g. '.git', '.gitignore')
                if f_name in icons:
                    icon = icons[f_name]
                elif ext and ext.lower() in icons:
                    icon = icons[ext.lower()]
            
            # Fallback to default file icon if no specific icon was found
            if not icon:
                icon = icons.get("file", "📄")


            # --- 各列の情報を準備 ---
            display_name = f_name
            if item.get("is_broken_link"):
                display_name = f"{f_name} -> (broken link)"
            elif item.get("is_link"):
                display_name = f"{f_name} ->"
            name_col = f" {icon} {display_name}"
            mtime_col = ""
            size_col = ""

            if f_name != "..":
                try:
                    mtime_dt = datetime.datetime.fromtimestamp(item["mtime"])
                    mtime_col = mtime_dt.strftime("%Y-%m-%d %H:%M")
                except:
                    mtime_col = " " * 16

                if not is_dir:
                    size_col = human_readable_size(item["size"])

            # --- 画面幅に応じて表示を調整 ---
            available_w = w - 3 # margins
            display_str = ""

            if self.show_details:
                size_w = 8
                mtime_w = 17
                name_w = available_w

                # 詳細表示のスペースがあれば列を追加
                if available_w > mtime_w:
                    name_w -= mtime_w
                if available_w > mtime_w + size_w:
                    name_w -= size_w

                # 幅に合わせて名前を切り詰め
                truncated_name = truncate_to_width(name_col, name_w)
                
                # ljustがマルチバイト文字でうまく動かない場合があるので、手動でパディング
                padding_size = name_w - get_string_display_width(truncated_name)
                
                display_str = truncated_name + ' ' * padding_size

                if available_w > mtime_w:
                    display_str += mtime_col.rjust(mtime_w)
                if available_w > mtime_w + size_w:
                    display_str += size_col.rjust(size_w)
            else:
                # 詳細非表示の場合は名前のみ
                name_w = available_w
                truncated_name = truncate_to_width(name_col, name_w)
                padding_size = name_w - get_string_display_width(truncated_name)
                display_str = truncated_name + ' ' * padding_size

            try:
                # 画面の端を超えないように最終チェック
                if x + 1 + get_string_display_width(display_str) >= x + w:
                     display_str = truncate_to_width(display_str, w - 2)

                stdscr.addstr(draw_y, x + 1, display_str, attr)
            except curses.error: pass

        # --- 4. フッター (Help) ---
        if show_footer:
            try:
                footer_y = y + h - 1
                stdscr.addstr(footer_y, x, "─" * max(0, w-1), colors["ui_border"])
                help_text = " [a/d/r]File [A]OpenAll [s/o]Sort [h]Hid [/]Srch [PgUp/Dn]Page [Home/End] [Bksp]Up [Ent]Open "
                if w > 3:
                    stdscr.addstr(footer_y, x + 2, help_text[:w-3], colors["header"])
            except curses.error: pass


def terminal_fkey_sequence(number):
    """F1-F12 を端末へ送る CSI シーケンス。F6 は ESC[17~ (16 は欠番)。"""
    codes = [11, 12, 13, 14, 15, 17, 18, 19, 20, 21, 23, 24]
    if 1 <= number <= len(codes):
        return "\x1b[" + str(codes[number - 1]) + "~"
    return None


class Terminal:
    """統合ターミナル。pty 上のシェルを dumb 端末として扱う。"""

    def __init__(self, height, autostart=True):
        self.master_fd = None
        self.slave_fd = None
        self.pid = None
        self.lines = []
        self.height = height
        self.scroll_offset = 0
        self.buffer_limit = 1000
        self._decoder = None
        self._pending_ansi = ""
        self._cursor_col = 0      # 現在行内の書き込み位置 (文字数)
        self._rows = max(1, height - 1) if isinstance(height, int) else 6
        self._cols = 80
        self.exited = False
        self._started = False
        self._pending_input = bytearray()  # pty へ送り切れていない入力

        if HAS_PTY and autostart:
            self.start_shell()
        elif not HAS_PTY:
            self.lines = ["Terminal not supported on this OS (requires pty)."]
            self.exited = True

    @staticmethod
    def _shell_argv(env):
        """SHELL 環境変数から (argv, 警告文) を作る。

        空・空白のみは /bin/sh、引数付き ("/bin/bash -l" 等) は
        分割して使う。実行できない値のまま fork すると子が無言で
        終了して原因が分からないため、親側で検証して /bin/sh へ
        フォールバックし、警告を返す。
        """
        raw = env.get("SHELL", "")
        if raw is None or not str(raw).strip():
            return ["/bin/sh"], None
        try:
            argv = shlex.split(str(raw))
        except ValueError:
            argv = []
        if not argv:
            return ["/bin/sh"], \
                f"[SHELL={raw!r} could not be parsed; using /bin/sh]"
        prog = argv[0].lstrip("-")  # ログインシェル表記 "-bash" 等
        if "/" in prog:
            executable = os.path.isfile(prog) and os.access(prog, os.X_OK)
        else:
            executable = shutil.which(prog) is not None
        if not executable:
            return ["/bin/sh"], \
                f"[SHELL={raw!r} is not executable; using /bin/sh]"
        return argv, None

    def start_shell(self):
        env = os.environ.copy()
        env["TERM"] = "dumb"
        env.setdefault("COLUMNS", str(self._cols))
        env.setdefault("LINES", str(self._rows))
        argv, warning = self._shell_argv(env)
        self.pid, self.master_fd = pty.fork()
        if self.pid == 0:
            try:
                # "-bash" のようなログイン表記は実行ファイル名として
                # は使えないので、argv[0] はそのままに実体を探す
                os.execvpe(argv[0].lstrip("-"), argv, env)
            except Exception:
                try:
                    os.execvpe("/bin/sh", ["/bin/sh"], env)
                except Exception:
                    sys.exit(1)
        else:
            os.set_blocking(self.master_fd, False)
            self.exited = False
            self._started = True
            self._pending_input = bytearray()
            if warning:
                if self.lines and self.lines[-1] != "":
                    self.lines.append(warning)
                elif self.lines:
                    self.lines[-1] = warning
                else:
                    self.lines.append(warning)
                self.lines.append("")
                self._cursor_col = 0
            self._apply_winsize()

    def is_alive(self):
        """シェルが生きているか。終了していたら回収して False。"""
        if getattr(self, "master_fd", None) is None \
                or getattr(self, "pid", None) is None:
            # pid を持たない (テスト用のパイプ等) 場合は生存扱い
            return getattr(self, "master_fd", None) is not None \
                and not getattr(self, "exited", False)
        if getattr(self, "exited", False):
            return False
        try:
            done, _status = os.waitpid(self.pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            self.exited = True
            return False
        if done:
            self.exited = True
            return False
        return True

    def restart(self):
        """終了したシェルを再起動する。成功したら True。"""
        if not HAS_PTY:
            return False
        if self.is_alive():
            return True
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None
        if self.pid is not None:
            try:
                os.waitpid(self.pid, os.WNOHANG)
            except (ChildProcessError, OSError):
                pass
            self.pid = None
        self._decoder = None
        self._pending_ansi = ""
        self._pending_input = bytearray()
        self._cursor_col = 0
        self.scroll_offset = 0
        if self.lines and self.lines[-1] != "":
            self.lines.append("")
        try:
            self.start_shell()
        except OSError:
            self.exited = True
            return False
        return True

    def _apply_winsize(self):
        if self.master_fd is None:
            return
        try:
            import fcntl
            import struct
            import termios
            fcntl.ioctl(
                self.master_fd, termios.TIOCSWINSZ,
                struct.pack("HHHH", max(1, self._rows),
                            max(1, self._cols), 0, 0))
        except (ImportError, OSError, AttributeError):
            pass

    def resize(self, rows, cols):
        """pty のウィンドウサイズを実際の表示領域に合わせる。"""
        rows = max(1, int(rows)) if isinstance(rows, (int, float)) else 1
        cols = max(1, int(cols)) if isinstance(cols, (int, float)) else 1
        if rows == getattr(self, "_rows", None) \
                and cols == getattr(self, "_cols", None):
            return
        self._rows, self._cols = rows, cols
        self._apply_winsize()

    def scroll_by(self, delta):
        """スクロールバックを delta 行分見る (正=過去へ)。"""
        content_h = max(1, getattr(self, "_rows", 6))
        max_offset = max(0, len(self.lines) - content_h)
        self.scroll_offset = max(
            0, min(getattr(self, "scroll_offset", 0) + delta, max_offset))
        return self.scroll_offset

    def scroll_page(self, direction):
        return self.scroll_by(direction * max(1, getattr(self, "_rows", 6)))

    def scroll_to_bottom(self):
        self.scroll_offset = 0

    # 送信キューの上限。これを超える入力は受け付けない
    # (無制限に溜めてメモリを圧迫しない)。
    _PENDING_INPUT_LIMIT = 64 * 1024 * 1024

    def _flush_pending_input(self):
        """送信キューを送れる分だけ pty へ書く。

        master_fd は非ブロッキングなので、大きな貼り付けでは
        部分書き込みや BlockingIOError が普通に起きる。それを
        シェル終了と誤認したり残りを捨てたりせず、キューに
        残して read_output のたびに続きを送る。
        """
        queue = getattr(self, "_pending_input", None)
        if not queue or self.master_fd is None:
            return True
        while queue:
            try:
                written = os.write(self.master_fd, bytes(queue))
            except (BlockingIOError, InterruptedError):
                return True  # 詰まっているだけ。終了ではない
            except OSError:
                self.exited = True
                queue.clear()
                return False
            if written <= 0:
                return True
            del queue[:written]
        return True

    def write_input(self, data):
        if not data:
            return False
        if not self.is_alive():
            # シェル終了後の入力は再起動の合図として扱い、
            # その入力自体は新しいシェルへ送らない (誤実行防止)。
            return self.restart()
        raw = data if isinstance(data, (bytes, bytearray)) \
            else data.encode('utf-8')
        queue = getattr(self, "_pending_input", None)
        if queue is None:
            queue = self._pending_input = bytearray()
        if len(queue) + len(raw) > self._PENDING_INPUT_LIMIT:
            return False
        queue.extend(raw)
        return self._flush_pending_input()

    def _feed_text(self, text):
        """出力テキストを行バッファへ取り込む。

        _cursor_col は表示セル単位。\\r は行頭へ戻って上書き
        (進捗表示)、\\b は1セル戻る、\\t は次の8セル境界まで
        進む。全角文字の半分を上書きした場合は残り半分を空白に
        して表示幅を保つ。制御文字は捨てる。
        """
        if not self.lines:
            self.lines.append("")
        if not hasattr(self, "_cursor_col"):
            self._cursor_col = get_string_display_width(self.lines[-1])
        appended = 0
        pos = 0
        for match in re.finditer(r"[\x00-\x1f]", text):
            if match.start() > pos:
                self._write_chars(text[pos:match.start()])
            cluster = match.group()
            if cluster == "\n":
                if len(self.lines[-1]) > 10000:
                    self.lines[-1] = self.lines[-1][-10000:]
                self.lines.append("")
                appended += 1
                self._cursor_col = 0
                self._line_width = 0
                self._line_width_text = self.lines[-1]
            elif cluster == "\r":
                self._cursor_col = 0
            elif cluster == "\b":
                self._cursor_col = max(0, self._cursor_col - 1)
            elif cluster == "\t":
                spaces = 8 - (self._cursor_col % 8)
                self._write_chars(" " * spaces)
            # その他の制御文字 (BEL/ESC含む) は捨てる
            pos = match.end()
        if pos < len(text):
            self._write_chars(text[pos:])
        # 長すぎる行は末尾を残して切り捨てる。現在行ではカーソル列も
        # 落とした分だけ戻さないと、以降の上書き位置がずれる。
        if self.lines and len(self.lines[-1]) > 10000:
            dropped = self.lines[-1][:-10000]
            self.lines[-1] = self.lines[-1][-10000:]
            self._cursor_col = max(
                0, self._cursor_col
                - get_string_display_width(dropped))
            self._line_width = get_string_display_width(self.lines[-1])
            self._line_width_text = self.lines[-1]
            if self._cursor_col > self._line_width:
                self._cursor_col = self._line_width
        if len(self.lines) > self.buffer_limit:
            self.lines = self.lines[-self.buffer_limit:]
        # 上限で古い行が落ちても、追加された行数を返すことで
        # 閲覧位置 (scroll_offset) を正しく追従させられる
        return appended

    def _write_chars(self, text):
        """表示セル位置 _cursor_col に text を上書きする。"""
        line = self.lines[-1]
        if getattr(self, "_line_width_text", None) is not line:
            self._line_width = get_string_display_width(line)
            self._line_width_text = line
        if self._cursor_col >= self._line_width:
            # 行末への追記 (大量出力の通常経路) はまとめて行う
            width = get_string_display_width(text)
            new_line = (line + " " * (self._cursor_col - self._line_width)
                        + text)
            self.lines[-1] = new_line
            self._cursor_col += width
            self._line_width = self._cursor_col
            self._line_width_text = new_line
            return
        for cluster in grapheme_clusters(text):
            width = cluster_display_width(cluster)
            if width == 0:
                # 結合文字等は直前の文字に付ける
                line = self.lines[-1]
                if line:
                    self.lines[-1] = line + cluster
                    self._line_width_text = self.lines[-1]
                continue
            line = self.lines[-1]
            col = self._cursor_col
            end_col = col + width
            if getattr(self, "_line_width_text", None) is not line:
                self._line_width = get_string_display_width(line)
                self._line_width_text = line
            if col >= self._line_width:
                # 行末への追記 (大量出力の通常経路) は再構築しない
                new_line = line + " " * (col - self._line_width) + cluster
                self.lines[-1] = new_line
                self._line_width = end_col
                self._line_width_text = new_line
                self._cursor_col = end_col
                continue
            # 既存行をセル範囲で分解し、重なる部分を空白で埋める
            before = []
            after = []
            pos = 0
            for existing in grapheme_clusters(line):
                w = cluster_display_width(existing)
                if pos + w <= col:
                    before.append(existing)
                elif pos >= end_col:
                    after.append(existing)
                else:
                    # 部分的に重なる全角文字は、重ならない側を空白化
                    left = max(0, col - pos)
                    right = max(0, pos + w - end_col)
                    if left:
                        before.append(" " * left)
                    if right:
                        after.append(" " * right)
                pos += w
            before_text = "".join(before)
            pad = col - get_string_display_width(before_text)
            if pad > 0:
                before_text += " " * pad
            self.lines[-1] = before_text + cluster + "".join(after)
            self._line_width = get_string_display_width(self.lines[-1])
            self._line_width_text = self.lines[-1]
            self._cursor_col = end_col

    def read_output(self):
        if self.master_fd is None:
            return False
        # 送信キューに残りがあれば、読む前に送れる分を送る
        # (メインループが毎フレーム呼ぶので貼り付けが進む)
        self._flush_pending_input()
        try:
            chunks = []
            eof = False
            # 溜まっている分をまとめて読む (1KBずつだと大量出力時に
            # フレームを何度も消費して切替や入力が遅れる)
            for _ in range(64):
                r, _, _ = select.select([self.master_fd], [], [], 0)
                if self.master_fd not in r:
                    break
                try:
                    data = os.read(self.master_fd, 65536)
                except OSError:
                    eof = True
                    break
                if not data:
                    eof = True
                    break
                chunks.append(data)
                if len(data) < 65536:
                    break
            changed = False
            if chunks:
                if getattr(self, '_decoder', None) is None:
                    import codecs
                    self._decoder = codecs.getincrementaldecoder(
                        'utf-8')(errors='replace')
                text = self._decoder.decode(b"".join(chunks))
                # iSH環境で発生するNULL文字(\x00)を除去
                text = text.replace('\0', '')
                text = getattr(self, '_pending_ansi', '') + text
                # チャンク境界で分割された CSI/OSC は次回へ保留する
                text, self._pending_ansi = split_incomplete_ansi(text)
                if len(self._pending_ansi) > 8192:
                    # 終端の来ないシーケンスで無限に溜めない
                    self._pending_ansi = ""
                text = strip_ansi(text)
                if text:
                    added = self._feed_text(text) or 0
                    if getattr(self, "scroll_offset", 0) > 0:
                        # 閲覧中の位置が流れないようオフセットを追従。
                        # 上限で古い行が落ちて総行数が変わらなくても、
                        # 追加された行数分だけ底から離れる。
                        self.scroll_offset += added
                changed = True
            if (eof or not self.is_alive()) and not self.is_alive():
                # シェル終了を検知して知らせる。再起動は次の入力で。
                # EOF がまだ読めていなくても waitpid で分かる。
                notice = "[shell exited - press any key to restart]"
                if not self.lines or self.lines[-1] != notice:
                    if self.lines and self.lines[-1] != "":
                        self.lines.append(notice)
                    elif self.lines:
                        self.lines[-1] = notice
                    else:
                        self.lines.append(notice)
                    self._cursor_col = 0
                    changed = True
            return changed
        except OSError:
            if not self.is_alive():
                return True
        return False

    def draw(self, stdscr, y, x, h, w, colors):
        if h <= 0 or w <= 0:
            return
        self.resize(max(1, h - 1), w)
        try:
            stdscr.addstr(y, x, slice_to_width("─" * w, w),
                          colors["ui_border"])
            title = " Terminal " if self.is_alive() \
                else " Terminal (exited) "
            stdscr.addstr(y, x + 2, slice_to_width(title, max(0, w - 2)),
                          colors["header"])
        except curses.error:
            pass

        content_h = max(0, h - 1)
        content_y = y + 1
        total_lines = len(self.lines)
        self.scroll_offset = max(
            0, min(getattr(self, "scroll_offset", 0),
                   max(0, total_lines - content_h)))
        end_idx = max(0, total_lines - self.scroll_offset)
        start_idx = max(0, end_idx - content_h)
        display_lines = self.lines[start_idx:end_idx]

        for i in range(content_h):
            draw_line_y = content_y + i
            if draw_line_y >= y + h:
                break
            line = display_lines[i] if i < len(display_lines) else ""
            try:
                stdscr.addstr(draw_line_y, x, " " * w, colors["bg"])
                # 全角文字を表示幅で切る (文字数で切るとはみ出す)
                stdscr.addstr(draw_line_y, x,
                              slice_to_width(line, w), colors["bg"])
            except curses.error:
                pass


class EditorTab:
    """単一の編集タブの状態を保持するクラス"""
    def __init__(self, buffer, filename, syntax_rules, mtime):
        self.buffer = buffer
        self.filename = filename
        self.cursor_y = 0
        self.cursor_x = 0
        self.scroll_offset = 0
        self.col_offset = 0
        self.desired_x = 0
        self.history_obj = UndoHistory()
        self.modified = False
        self.mark_pos = None
        self.file_mtime = mtime
        self.current_syntax_rules = syntax_rules
        self.git_status = None # Can be 'M' (modified), 'A' (added/untracked), or None
        self.read_only = False
        self.pinned = False
        self.saved_lines = list(buffer.lines)
        self.final_newline = False
        self.encoding = "utf-8"  # 元の文字コード (保存時に同じ符号化で書く)
        self.bom = False
        self.editorconfig = {}  # このファイルに効く EditorConfig 解釈済み設定
        self.diagnostics = []  # 診断 [{path,line,col,severity,code,message}] (lint/LSP共用)
        self._lsp_diagnostics_active = False  # diagnostics がLSP由来か
        self._auto_lint_done_snapshot = None  # 自動lint済みのバッファ状態
        self._auto_lint_error = None  # 自動lintで通知済みのエラー (繰り返し騒がない)
        self._external_notified_mtime = None
        self._pending_history = None  # 未確定の編集前スナップショット
        self.mark_saved()
        # newline / line_endings は Buffer 側で保持する (下のプロパティ)。
        # buffer 差し替え (csv/blame 等) でも改行情報が付いてくる。
        # 検索状態はタブ単位 (別タブを置換で壊さない)
        self.search_mode = False
        self.search_query = ""
        self.replace_query = ""
        self.search_results = []
        self.active_search_idx = -1
        self.search_input_focused = "search"
        self.search_cursor = 0   # 検索欄内のカーソル位置 (文字単位)
        self.replace_cursor = 0  # 置換欄内のカーソル位置
        self.search_regex = True # 正規表現検索 (検索UIでCtrl+R切替、タブ単位)
        self.search_case_sensitive = False # 大文字小文字を区別 (Ctrl+S切替、タブ単位)
        self.search_whole_word = False # 単語単位検索 (Ctrl+W切替、タブ単位)
        self.search_truncated = False # 上限・タイムアウトで部分結果か
        self.search_skipped_lines = 0 # 長すぎて検索を飛ばした行数
        self.search_timed_out = False
        self.search_limit_truncated = False # 件数上限で切れたか
        self.search_origin = None # ライブ検索の起点 (開いた時点のカーソル)
        self.search_jumped = False # 明示的にマッチへジャンプ済みか
        # 検索結果の鮮度判定用: 結果を計算した時点のバッファ状態と条件。
        # バッファ編集・クエリ変更で食い違ったら結果を無効化する。
        self.search_lines_ref = None
        self.search_lines_version = -1
        self.search_signature = None
        # 検索履歴ナビゲーションもタブ単位 (別タブへ漏らさない)
        self.search_history_idx = None
        self.search_history_draft = ""
        # ナビ中の履歴エントリそのもの。別タブや :grep が履歴を
        # 並び替えても、インデックスではなくエントリで位置を追う。
        self.search_history_anchor = None
        # スニペット状態もタブ単位 (別タブのバッファをタブストップや
        # 選択範囲で壊さない)。snippet_tabstops は未訪問のグループ、
        # snippet_current は編集中のグループ (ミラー含む)。
        self.snippet_tabstops = []
        self.snippet_current = None
        self.snippet_selection = False
        self.snippet_land_y = None
        self.snippet_land_x = None
        self.snippet_land_line_len = 0
        # 予測テキスト (補完候補) もタブ単位
        self.suggestions = []
        self.suggestion_active = False
        self.selected_suggestion_idx = 0
        self.suggestion_word_start = None # (y, x) 補完中の単語の開始位置
        # マルチカーソル: 主カーソル (cursor_y/x + mark_pos) 以外の
        # 副カーソル列 [(y, x, anchor_y, anchor_x, desired_col)]。
        # 矩形選択中は rect_anchor = (開始行, 開始表示列) で、
        # 主カーソルが矩形の head。各行カーソルは都度導出する。
        self.multi_cursors = []
        self.rect_anchor = None

    @property
    def newline(self):
        return getattr(self.buffer, "newline", "\n")

    @newline.setter
    def newline(self, value):
        if value in ("\n", "\r\n", "\r"):
            self.buffer.newline = value

    @property
    def line_endings(self):
        # 行ごとの改行 (混在改行保持用)。Buffer が行挿入/削除に
        # 合わせて同期するので、ここでは委譲するだけ。
        return getattr(self.buffer, "line_endings", [])

    @line_endings.setter
    def line_endings(self, value):
        self.buffer.line_endings = value

    def mark_saved(self):
        """現在の内容を保存済み状態として記録する (改行情報含む)。"""
        self.saved_lines = list(self.buffer.lines)
        self.saved_line_endings = list(
            getattr(self.buffer, "line_endings", []) or [])
        self.saved_final_newline = bool(
            getattr(self, "final_newline", False))
        self.saved_newline = getattr(self.buffer, "newline", "\n")

    def matches_saved(self):
        """保存済み状態と一致するか (行・改行・末尾改行まで見る)。"""
        return (list(self.buffer.lines)
                == list(getattr(self, "saved_lines", []))
                and list(getattr(self.buffer, "line_endings", []) or [])
                == list(getattr(self, "saved_line_endings", []) or [])
                and bool(getattr(self, "final_newline", False))
                == bool(getattr(self, "saved_final_newline", False))
                and getattr(self.buffer, "newline", "\n")
                == getattr(self, "saved_newline", "\n"))


class Editor(EditorDrawMixin):
    def __init__(self, stdscr, filename=None, start_time=None):
        self.stdscr = stdscr
        self.config = copy.deepcopy(DEFAULT_CONFIG)
        self.syntax_rules = copy.deepcopy(DEFAULT_SYNTAX_RULES)
        self.build_commands = dict(DEFAULT_BUILD_COMMANDS)
        self.emoji_icons = dict(EMOJI_ICONS)
        self.nerd_font_icons = dict(NERD_FONT_ICONS)
        self.plugin_key_bindings = {}
        self.plugin_commands = {}
        self.bookmarks = Bookmarks()
        self.jump_history = JumpHistory()
        self._macro_recording = False
        self._macro_ops = []
        self._macro_replaying = False
        self._custom_keybindings = {}
        # プラグインが登録した設定デフォルト/テンプレート。
        # :reload で setting.json から消えたキーを、古いユーザー値
        # ではなく登録デフォルトへ戻すために覚えておく。
        self._plugin_config_defaults = {}
        self._plugin_templates = {}
        self._plugin_load_problems = [] # 読み込み時の問題 (後で表示)
        self._user_template_languages = set()
        self.status_message = ""
        self.status_expire_time = None
        self._pending_update_version = None # アップデート通知待ちの新バージョン
        self._upgrade_running = False # :upgrade 実行中か
        self._update_check_running = False # アップデート確認スレッド実行中か
        self._pending_upgrade_result = None # :upgrade 完了通知待ち (成功か, 文)
        self._pending_notices = [] # 重要な表示を上書きせず後で出す通知
        self._auto_lint_last_check = 0.0 # 自動lintを最後に開始した時刻
        self._auto_lint_running = False # 自動lintスレッド実行中か
        self._pending_auto_lint_result = None # 自動lint完了通知待ち
        self._lsp = None # LspManager (config読込後に作る。起動は遅延)
        self._lsp_synced = {} # path -> 同期済みスナップショット
        self._lsp_completion_key = None # 補完リクエスト済みの文脈
        self._lsp_reason_shown = {} # (言語,ルート) -> 通知済みのLSP不可理由
        self._lsp_completion_edits = {} # 候補 -> additionalTextEdits (自動import等)
        self._lsp_completion_edits_context = None # その候補の文脈
        self._lsp_install_prompted = set() # このセッションで確認済み/抑制中の言語
        self._lsp_install_candidate = None # (言語, 検知時刻, スナップショット)
        self._lsp_installing = set() # インストール実行中の言語
        self._lsp_install_events = queue_module.Queue() # 進捗/完了通知
        self.tabs = []
        self.active_tab_idx = 0
        self.height, self.width = stdscr.getmaxyx()

        # ユーザー設定を先に読む。プラグイン init の時点で
        # editor.config が setting.json の値を反映しているようにする
        # (以前はデフォルトだけが見えていた)。register_config の
        # デフォルトは、setting.json に値があればそちらが勝つ。
        user_config, config_error = load_config()
        self.config = sanitize_config(user_config, DEFAULT_CONFIG)
        user_templates = user_config.get("templates") \
            if isinstance(user_config, dict) else None
        if isinstance(user_templates, dict):
            self._user_template_languages = {
                lang for lang, body in user_templates.items()
                if isinstance(lang, str) and isinstance(body, str)}

        self._custom_keybindings = resolve_keybindings(
            self.config.get("keybindings", {}))

        # LSPマネージャ。サーバー探索・起動は対象ファイルを
        # 開いたときまで遅延する (起動を待たせない)。
        self._lsp = LspManager(
            enabled=bool(self.config.get("lsp_enabled", True)),
            command_override=self.config.get("lsp_command", ""),
            root_path=os.getcwd(),
            managed_dir=self._lsp_managed_dir())
        self._lsp.set_apply_edit_handler(
            self._lsp_apply_edit_request)

        # AI API設定もプラグインより前に読む
        self.ai_api_config, ai_api_error = load_ai_api_config()

        # コマンド表もプラグイン init より前に構築する
        # (editor.commands の確認や register_command が使えるように)
        self.commands = self._build_commands()

        # プラグインをロードして、カスタム設定とシンタックスを登録。
        # この時点でタブや各マネージャーはまだない。バッファ操作は
        # bind_key / register_command のコールバック側で行う想定。
        self.load_plugins()

        # アップデート確認 (バックグラウンド、UIをブロックしない)
        self._start_update_check()

        self.vim_mode = self.config.get("vim_mode", False)
        self.vim_state = 'normal' if self.vim_mode else 'insert'
        self.vim_last_key = None
        self.vim_clipboard_type = 'char' # 'char' or 'line'

        self.git_branch = self._get_git_branch()

        # 最初のタブは下で作る (tabs 自体はプラグイン読み込み前に用意済み)
        # 最初のタブを作成
        _full = self.load_file_full(filename)
        initial_lines, load_err = _full["lines"], _full["error"]
        nl, final_nl, endings = (_full["newline"],
                                 _full["final_newline"],
                                 _full["line_endings"])
        mtime = None
        if filename and not load_err and os.path.exists(filename):
            try: mtime = os.path.getmtime(filename)
            except OSError: pass

        # 読込失敗時はファイル名を保持しない (空バッファ保存で元ファイルを消さない)
        tab_filename = None if load_err else filename
        rules = self.detect_syntax(tab_filename)
        first_tab = EditorTab(Buffer(initial_lines), tab_filename, rules, mtime)
        first_tab.newline = nl
        first_tab.final_newline = final_nl
        first_tab.line_endings = endings
        self._apply_file_metadata(first_tab, _full)
        first_tab.mark_saved()
        self._update_tab_git_status(first_tab)
        self.tabs.append(first_tab)
        
        # 最初のタブの履歴初期化
        self.save_history(init=True)

        # --- セッション復元 / 最近開いたファイル / 自動保存 ---
        self._session_path = os.path.join(get_config_dir(), "session.json")
        self._recent_path = os.path.join(get_config_dir(), "recent.json")
        self._search_history_path = os.path.join(get_config_dir(), "search_history.json")
        _history_entries = load_search_history_entries(
            self._search_history_path)
        self._search_history = [e["query"] for e in _history_entries]
        self._search_history_meta = _history_entries
        self._search_history_idx = None # 履歴ナビゲーション中の位置 (None=未使用)
        self._search_history_draft = "" # 履歴を辿る前の入力中クエリ
        self._last_session_save = 0.0
        self._last_autosave = time.time()
        self._session_restored = False
        # 復元できるセッションがあるのに未復元の間は、セッション保存で
        # 前回のセッションを上書き消去しない (復元するか、ファイルを開く/
        # 編集する等で「復元しない」ことが決まるまで保存を止める)
        self._session_restore_pending = False
        if filename and not load_err:
            self._record_recent_files([filename])
        elif not filename and session_restore_mode(
                self.config.get("session_restore", True)) == "auto":
            self._restore_session()
        if not self._session_restored and session_restore_mode(
                self.config.get("session_restore", True)) != "off":
            self._session_restore_pending = \
                load_session(self._session_path) is not None

        # レイアウト管理
        self.menu_height = 1
        self.status_height = 1
        self.header_height = 1
        self.tab_bar_height = 1 # タブバー用
        
        # UIパネル状態管理
        self.show_explorer = self.config.get("show_explorer_default", False)
        self.show_terminal = self.config.get("show_terminal_default", False)
        self.explorer_width = self.config.get("explorer_width", 25)
        self.terminal_height = self.config.get("terminal_height", 10)
        
        self.active_pane = 'editor'

        # 左右分割 (エディタペイン2枚)。split_active_pane が
        # フォーカス中のペイン (0=左, 1=右) で、アクティブペインの
        # タブは常に current_tab。非アクティブペインはタブと
        # ビュー (カーソル/スクロール) をここに保持する。
        # 分割状態はセッションに保存しない。
        self.split_enabled = False
        self.split_active_pane = 0
        self._split_tabs = [None, None]
        self._split_views = [None, None]
        
        self.explorer = FileExplorer(self, ".")
        # 使わない設定ではシェルを起動しない (初回表示時に起動)
        self.terminal = Terminal(self.terminal_height,
                                 autostart=bool(self.show_terminal))
        self.plugin_manager = PluginManager(get_config_dir())
        self.macro_manager = MacroManager(self)
        self.settings_manager = SettingsManager(
            self.config, self._plugin_config_defaults,
            self._plugin_templates)
        self.keybinding_settings_manager = KeybindingSettingsManager(self)
        
        self.clipboard = []
        
        # 予測変換・スニペット・検索の状態はタブ単位 (EditorTab 参照)。
        # Editor 側の同名属性はプロパティで現在タブへ委譲する。

        self.height, self.width = stdscr.getmaxyx()
        
        self.should_exit = False
        self.start_time = start_time
        

        self.init_colors()

        # Check for Nerd Font support after colors are initialized
        self._check_nerd_font_support()

        # 起動時のエラーは、プラグイン読み込みエラーの表示を
        # 上書きしないよう、そちらがある場合は後回し通知に回す
        startup_errors = [e for e in (config_error, load_err, ai_api_error)
                          if e]
        if startup_errors and self._plugin_load_problems:
            for error in startup_errors:
                self._queue_notice(error)
        elif startup_errors:
            self.set_status(startup_errors[0], timeout=5)
            for error in startup_errors[1:]:
                self._queue_notice(error)

        # --- 起動画面制御 ---
        show_splash = self.config.get("show_splash", True)

        if show_splash:
            # 1. ファイルなし & スタートスクリーンモードONの場合 -> インタラクティブ待機
            if not filename and not self._session_restored and self.config.get("start_screen_mode", False):
                self.run_interactive_start_screen()
            # 2. それ以外 (ファイル指定あり or モードOFF) -> 通常のスプラッシュ (時間指定)
            else:
                duration = self.config.get("splash_duration", 2000)
                # ファイルなしでモードOFFなら待機、ファイルありなら一定時間
                if not filename and not self._session_restored:
                    self.show_start_screen(duration_ms=None, interactive=False)
                else:
                    self.show_start_screen(duration_ms=duration, interactive=False)

        if self._session_restore_pending and not self.status_message:
            self.set_status(
                "Previous session available. Run :restore to reopen it.",
                timeout=5)

    def _build_commands(self):
        """組み込みコマンド表。プラグイン init より前に構築する。"""
        self.commands = {
            'open': self._command_open,
            'o': self._command_open,
            'save': self._command_save,
            'w': self._command_save,
            'saveas': self._command_saveas,
            'copy': self._command_copy,
            'paste': self._command_paste,
            'close': self._command_close,
            'q': self._command_close,
            'quit': self._command_quit,
            'qa': self._command_quit,
            'quitall': self._command_quit,
            'qall': self._command_quit,
            'exit': self._command_quit,
            'new': self._command_new,
            'set': self._command_set,
            'diff': self.show_diff,
            'delcomm': self._command_delcomm,
            'deletecomments': self._command_delcomm,
            'undo': self._command_undo,
            'redo': self._command_redo,
            'goto': self._command_goto,
            'next': self.next_tab,
            'prev': self.prev_tab,
            'tabn': self.next_tab,
            'tabp': self.prev_tab,
            'find': self._command_find,
            'replace': self._command_replace,
            'expw': self._command_explorer_width,
            'termh': self._command_terminal_height,
            'explorer_width': self._command_explorer_width,
            'terminal_height': self._command_terminal_height,
            'template': self._command_template,
            'macro': self._command_macro,
            'csv': self._command_csv,
            'gemini': self._command_gemini,
            'openai': self._command_openai,
            'claude': self._command_claude,
            'recent': self._command_recent,
            'ff': self._command_fuzzy_open,
            'fuzzy': self._command_fuzzy_open,
            'dup': self._command_dup,
            'moveup': self._command_moveup,
            'movedown': self._command_movedown,
            'snippet': self._command_snippet,
            'pin': self._command_pin,
            'tabmove': self._command_tabmove,
            'moveleft': self._command_moveleft,
            'moveright': self._command_moveright,
            'minimap': self._command_minimap,
            'tablayout': self._command_tablayout,
            'vsplit': self._command_vsplit,
            'split': self._command_vsplit,
            'splitclose': self._command_splitclose,
            'only': self._command_only,
            'pane': self._command_pane,
            'blame': self._command_blame,
            'upgrade': self._command_upgrade,
            'grep': self._command_grep,
            'replaceall': self._command_replaceall,
            'restore': self._command_restore,
            'openall': self._command_openall,
            'tetris': self._command_tetris,
            'reload': self.reload_config,
            'sort': lambda *a: self._command_transform('sort', *a),
            'unique': lambda *a: self._command_transform('unique', *a),
            'upper': lambda *a: self._command_transform('upper', *a),
            'lower': lambda *a: self._command_transform('lower', *a),
            'title': lambda *a: self._command_transform('title', *a),
            'join': lambda *a: self._command_transform('join', *a),
            'trim': lambda *a: self._command_transform('trim', *a),
            'bookmark': self._command_bookmark,
            'bookmarks': self._command_bookmarks,
            'jumpback': self._command_jumpback,
            'jumpforward': self._command_jumpforward,
            'format': self._command_format,
            'lint': self._command_lint,
            'problems': self._command_problems,
            'definition': self._command_definition,
            'def': self._command_definition,
            'hover': self._command_hover,
            'rename': self._command_rename,
            'references': self._command_references,
            'refs': self._command_references,
            'codeaction': self._command_code_action,
            'multicursor': self._command_multicursor,
            'mc': self._command_multicursor,
            'lsp': self._command_lsp,
            'record': self._command_record,
        }
        return self.commands

    # --- Properties to proxy current tab state ---
    @property
    def current_tab(self):
        tabs = getattr(self, "tabs", None)
        if not tabs:
            # Fallback (should not happen in loop)
            return EditorTab(Buffer([""]), None, None, None)
        idx = max(0, min(getattr(self, "active_tab_idx", 0), len(tabs) - 1))
        return tabs[idx]

    def _tab_state_get(self, name, default):
        tabs = getattr(self, "tabs", None)
        if not tabs:
            return default
        return getattr(self.current_tab, name, default)

    def _tab_state_set(self, name, value):
        tabs = getattr(self, "tabs", None)
        if tabs:
            setattr(self.current_tab, name, value)

    @property
    def buffer(self): return self.current_tab.buffer
    @buffer.setter
    def buffer(self, val): self.current_tab.buffer = val

    @property
    def filename(self): return self.current_tab.filename
    @filename.setter
    def filename(self, val): self.current_tab.filename = val

    @property
    def cursor_y(self): return self.current_tab.cursor_y
    @cursor_y.setter
    def cursor_y(self, val): self.current_tab.cursor_y = val

    @property
    def cursor_x(self): return self.current_tab.cursor_x
    @cursor_x.setter
    def cursor_x(self, val): self.current_tab.cursor_x = val

    @property
    def scroll_offset(self): return self.current_tab.scroll_offset
    @scroll_offset.setter
    def scroll_offset(self, val): self.current_tab.scroll_offset = val

    @property
    def col_offset(self): return self.current_tab.col_offset
    @col_offset.setter
    def col_offset(self, val): self.current_tab.col_offset = val

    @property
    def desired_x(self): return self.current_tab.desired_x
    @desired_x.setter
    def desired_x(self, val): self.current_tab.desired_x = val

    @property
    def search_mode(self): return self.current_tab.search_mode
    @search_mode.setter
    def search_mode(self, val): self.current_tab.search_mode = val

    @property
    def search_query(self): return self.current_tab.search_query
    @search_query.setter
    def search_query(self, val): self.current_tab.search_query = val

    @property
    def replace_query(self): return self.current_tab.replace_query
    @replace_query.setter
    def replace_query(self, val): self.current_tab.replace_query = val

    def _search_signature(self, tab):
        return (tab.search_query, tab.search_regex,
                tab.search_case_sensitive, tab.search_whole_word)

    def _search_results_stale(self, tab=None):
        """検索結果が現在のバッファ/検索条件と食い違っているか。

        バッファ編集 (lines の version 変化・差し替え) や、再検索なしの
        クエリ/トグル変更で True になる。古いスパンで置換して
        バッファを壊さないための要。
        """
        tab = tab if tab is not None else self.current_tab
        if not getattr(tab, "search_results", None):
            return False
        lines = tab.buffer.lines
        if getattr(tab, "search_lines_ref", None) is not lines:
            return True
        if getattr(tab, "search_lines_version", -1) != getattr(
                lines, "version", 0):
            return True
        return getattr(tab, "search_signature", None) != \
            self._search_signature(tab)

    def _clear_search_results(self, tab=None):
        tab = tab if tab is not None else self.current_tab
        tab.search_results = []
        tab.active_search_idx = -1
        tab.search_truncated = False
        tab.search_skipped_lines = 0
        tab.search_timed_out = False
        tab.search_limit_truncated = False

    @property
    def search_results(self):
        tab = self.current_tab
        if self._search_results_stale(tab):
            self._clear_search_results(tab)
        return tab.search_results
    @search_results.setter
    def search_results(self, val):
        tab = self.current_tab
        tab.search_results = val
        # 設定時点のバッファ状態と検索条件を鮮度の基準として記録する
        tab.search_lines_ref = tab.buffer.lines
        tab.search_lines_version = getattr(tab.buffer.lines, "version", 0)
        tab.search_signature = self._search_signature(tab)

    @property
    def active_search_idx(self):
        tab = self.current_tab
        if self._search_results_stale(tab):
            return -1
        return tab.active_search_idx
    @active_search_idx.setter
    def active_search_idx(self, val): self.current_tab.active_search_idx = val

    @property
    def search_truncated(self):
        return self._tab_state_get("search_truncated", False)
    @search_truncated.setter
    def search_truncated(self, val):
        self._tab_state_set("search_truncated", val)

    @property
    def _search_history_idx(self):
        return self._tab_state_get("search_history_idx", None)
    @_search_history_idx.setter
    def _search_history_idx(self, val):
        self._tab_state_set("search_history_idx", val)

    @property
    def _search_history_draft(self):
        return self._tab_state_get("search_history_draft", "")
    @_search_history_draft.setter
    def _search_history_draft(self, val):
        self._tab_state_set("search_history_draft", val)

    @property
    def search_input_focused(self): return self.current_tab.search_input_focused
    @search_input_focused.setter
    def search_input_focused(self, val): self.current_tab.search_input_focused = val

    @property
    def search_regex(self): return self.current_tab.search_regex
    @search_regex.setter
    def search_regex(self, val): self.current_tab.search_regex = val

    @property
    def search_case_sensitive(self): return self.current_tab.search_case_sensitive
    @search_case_sensitive.setter
    def search_case_sensitive(self, val): self.current_tab.search_case_sensitive = val

    @property
    def search_whole_word(self): return self.current_tab.search_whole_word
    @search_whole_word.setter
    def search_whole_word(self, val): self.current_tab.search_whole_word = val

    @property
    def modified(self): return self.current_tab.modified
    @modified.setter
    def modified(self, val): self.current_tab.modified = val

    @property
    def mark_pos(self): return self.current_tab.mark_pos
    @mark_pos.setter
    def mark_pos(self, val): self.current_tab.mark_pos = val

    # スニペット / 予測テキスト状態 (タブ単位。EditorTab 参照)
    @property
    def _snippet_tabstops(self):
        return self._tab_state_get("snippet_tabstops", [])
    @_snippet_tabstops.setter
    def _snippet_tabstops(self, val):
        self._tab_state_set("snippet_tabstops", val)

    @property
    def _snippet_current(self):
        return self._tab_state_get("snippet_current", None)
    @_snippet_current.setter
    def _snippet_current(self, val):
        self._tab_state_set("snippet_current", val)

    @property
    def _snippet_selection(self):
        return self._tab_state_get("snippet_selection", False)
    @_snippet_selection.setter
    def _snippet_selection(self, val):
        self._tab_state_set("snippet_selection", val)

    @property
    def _snippet_land_y(self):
        return self._tab_state_get("snippet_land_y", None)
    @_snippet_land_y.setter
    def _snippet_land_y(self, val):
        self._tab_state_set("snippet_land_y", val)

    @property
    def _snippet_land_x(self):
        return self._tab_state_get("snippet_land_x", None)
    @_snippet_land_x.setter
    def _snippet_land_x(self, val):
        self._tab_state_set("snippet_land_x", val)

    @property
    def _snippet_land_line_len(self):
        return self._tab_state_get("snippet_land_line_len", 0)
    @_snippet_land_line_len.setter
    def _snippet_land_line_len(self, val):
        self._tab_state_set("snippet_land_line_len", val)

    @property
    def suggestions(self):
        return self._tab_state_get("suggestions", [])
    @suggestions.setter
    def suggestions(self, val):
        self._tab_state_set("suggestions", val)

    @property
    def suggestion_active(self):
        return self._tab_state_get("suggestion_active", False)
    @suggestion_active.setter
    def suggestion_active(self, val):
        self._tab_state_set("suggestion_active", val)

    @property
    def selected_suggestion_idx(self):
        return self._tab_state_get("selected_suggestion_idx", 0)
    @selected_suggestion_idx.setter
    def selected_suggestion_idx(self, val):
        self._tab_state_set("selected_suggestion_idx", val)

    @property
    def suggestion_word_start(self):
        return self._tab_state_get("suggestion_word_start", None)
    @suggestion_word_start.setter
    def suggestion_word_start(self, val):
        self._tab_state_set("suggestion_word_start", val)

    @property
    def file_mtime(self): return self.current_tab.file_mtime
    @file_mtime.setter
    def file_mtime(self, val): self.current_tab.file_mtime = val

    @property
    def current_syntax_rules(self): return self.current_tab.current_syntax_rules
    @current_syntax_rules.setter
    def current_syntax_rules(self, val): self.current_tab.current_syntax_rules = val
    # ---------------------------------------------

    # --- スニペット / 補完の失効 (タブ単位状態の後始末) ---
    def _clear_suggestions(self, tab=None):
        tab = tab if tab is not None else self.current_tab
        tab.suggestions = []
        tab.suggestion_active = False
        tab.selected_suggestion_idx = 0
        tab.suggestion_word_start = None

    def _clear_snippet_selection(self, tab=None, keep_mark=False):
        """スニペットのデフォルト選択だけを解除する (タブストップは残す)。"""
        tab = tab if tab is not None else self.current_tab
        if getattr(tab, "snippet_selection", False) and not keep_mark:
            tab.mark_pos = None
        tab.snippet_selection = False

    def _clear_snippet_session(self, tab=None, keep_mark=False):
        """スニペットセッション全体を失効させる。"""
        tab = tab if tab is not None else self.current_tab
        self._clear_snippet_selection(tab, keep_mark=keep_mark)
        tab.snippet_tabstops = []
        tab.snippet_current = None
        tab.snippet_land_y = None
        tab.snippet_land_x = None
        tab.snippet_land_line_len = 0

    def _invalidate_transient_state(self, tab=None, keep_mark=False):
        """カーソル移動・検索ジャンプ・undo 等でスニペット/補完を失効。"""
        tab = tab if tab is not None else self.current_tab
        self._clear_snippet_session(tab, keep_mark=keep_mark)
        self._clear_suggestions(tab)

    def _activate_tab(self, index):
        """タブを切り替える。補完候補とスニペット選択は失効させる。

        タブストップ自体はタブ単位で保持するので、戻ってきて Tab を
        押せば続きへジャンプできる。選択範囲 (mark) はスニペット由来の
        ものだけ解除し、ユーザーのマークは残す。
        """
        if not getattr(self, "tabs", None):
            return
        index = max(0, min(index, len(self.tabs) - 1))
        if index == self.active_tab_idx:
            return
        old_tab = self.current_tab
        self._clear_suggestions(old_tab)
        self._clear_snippet_selection(old_tab)
        self.active_tab_idx = index
        new_tab = self.current_tab
        self._clear_suggestions(new_tab)
        self._clear_snippet_selection(new_tab)
        self._check_external_change(new_tab)
        self._refresh_git_branch(force=True)
        self._ensure_cursor_visible()

    def new_tab(self):
        """Open a new empty tab and switch to it"""
        # 新規タブを開くのは「前回セッションは復元しない」意思表示とみなす
        self._session_restore_pending = False
        new_tab = EditorTab(Buffer([""]), None, None, None)
        self._update_tab_git_status(new_tab)
        self.tabs.append(new_tab)
        self._activate_tab(len(self.tabs) - 1)
        self.save_history(init=True)
        # :new / Ctrl+S でも設定を尊重する (無効なら空タブをそのまま開く)
        if self.config.get("show_splash", True) \
                and self.config.get("start_screen_mode", False):
            self.run_interactive_start_screen()

    def close_current_tab(self):
        """Close current tab. Returns True if exited editor, False if more tabs remain, None if cancelled"""
        if getattr(self.current_tab, "pinned", False):
            if not self._prompt_for_confirmation("Pinned tab. Close anyway? (y/n)"):
                self.set_status("Cancelled.", timeout=2)
                return None
        if self.modified:
            self.set_status("Close tab: Save changes? (y/n/Esc)", timeout=None)
            self.draw_ui()
            while True:
                self.status_message = "Close tab: Save changes? (y/n/Esc)"
                self.status_expire_time = None
                self.draw_ui()
                self.stdscr.refresh()
                try:
                    ch = self._get_wch()
                except (curses.error, KeyboardInterrupt):
                    ch = -1
                if isinstance(ch, str) and ch == "\x1b":
                    kind, _value = self._read_escape_sequence()
                    if kind == "esc":
                        self.status_message = "Cancelled."
                        return None
                    continue  # ペースト等は消費して待ち続ける
                if ch in (ord('y'), ord('Y'), 'y', 'Y'):
                    if not self.save_file():
                        self.set_status("Save failed. Tab kept open.", timeout=3)
                        return None
                    break
                elif ch in (ord('n'), ord('N'), 'n', 'N'):
                    break
                elif ch == 27 or ch == CTRL_C or ch == "\x03":
                    self.set_status("Cancelled.", timeout=3)
                    return None
                # リサイズ等は再描画して待ち続ける

        # タブを閉じるだけでは「前回セッションは復元しない」とは
        # みなさない (復元待ちのセッションを上書き消去しない)。
        self.tabs.pop(self.active_tab_idx)
        if self.active_tab_idx >= len(self.tabs) and self.tabs:
            self.active_tab_idx = len(self.tabs) - 1
        if self.tabs:
            # 閉じた後に表示されるタブの補完/スニペット選択は失効させる
            self._clear_suggestions()
            self._clear_snippet_selection()
        # 閉じたタブが次回起動時に蘇らないよう即座に保存する
        # (復元待ち中は _save_session_now 側で保留される)。
        self._save_session_now()
        if not self.tabs:
            return True  # No tabs left, exit
        return False

    def next_tab(self, *args):
        if args:
            self.set_status("Usage: next", timeout=3)
            return
        if not self.tabs: return
        self._activate_tab((self.active_tab_idx + 1) % len(self.tabs))

    def prev_tab(self, *args):
        if args:
            self.set_status("Usage: prev", timeout=3)
            return
        if not self.tabs: return
        self._activate_tab((self.active_tab_idx - 1) % len(self.tabs))

    def _get_color(self, color_name):
        return COLOR_MAP.get(color_name.upper(), -1)

    def init_colors(self):
        if curses.has_colors():
            try:
                curses.start_color()
                curses.use_default_colors()
                c = self.config["colors"]
                
                curses.init_pair(1, self._get_color(c["header_text"]), self._get_color(c["header_bg"]))
                curses.init_pair(2, self._get_color(c["error_text"]), self._get_color(c["error_bg"]))
                curses.init_pair(3, self._get_color(c["linenum_text"]), self._get_color(c["linenum_bg"]))
                curses.init_pair(4, self._get_color(c["selection_text"]), self._get_color(c["selection_bg"]))
                
                curses.init_pair(5, self._get_color(c.get("keyword", "YELLOW")), -1)
                curses.init_pair(6, self._get_color(c.get("string", "GREEN")), -1)
                curses.init_pair(7, self._get_color(c.get("comment", "MAGENTA")), -1)
                curses.init_pair(8, self._get_color(c.get("number", "BLUE")), -1)
                curses.init_pair(9, curses.COLOR_WHITE, self._get_color(c.get("zenkaku_bg", "RED")))
                
                curses.init_pair(10, self._get_color(c.get("ui_border", "BLUE")), -1)
                curses.init_pair(11, self._get_color(c.get("explorer_dir", "BLUE")), -1)
                curses.init_pair(12, self._get_color(c.get("explorer_file", "WHITE")), -1)
                curses.init_pair(13, curses.COLOR_WHITE, self._get_color(c.get("terminal_bg", "DEFAULT")))

                # Tab Colors
                curses.init_pair(14, self._get_color(c.get("tab_active_text", "WHITE")), self._get_color(c.get("tab_active_bg", "BLUE")))
                curses.init_pair(15, self._get_color(c.get("tab_inactive_text", "WHITE")), self._get_color(c.get("tab_inactive_bg", "DEFAULT")))

                # Diff Colors
                curses.init_pair(16, self._get_color(c.get("diff_add", "GREEN")), -1)
                curses.init_pair(17, self._get_color(c.get("diff_remove", "RED")), -1)

                # Breadcrumb Color
                curses.init_pair(18, self._get_color(c.get("breadcrumb_text", "BLACK")), self._get_color(c.get("breadcrumb_bg", "WHITE")))

                # Search UI Colors
                curses.init_pair(19, self._get_color(c.get("search_text", "BLACK")), self._get_color(c.get("search_bg", "WHITE")))
                curses.init_pair(20, COLOR_MAP.get("BLACK"), self._get_color(c.get("search_highlight_bg", "YELLOW")))
                curses.init_pair(21, COLOR_MAP.get("BLACK"), self._get_color(c.get("active_search_highlight_bg", "MAGENTA")))

                # Tetris piece colors (hidden :tetris mini game)
                for i, name in enumerate(
                        ("CYAN", "YELLOW", "MAGENTA", "GREEN",
                         "RED", "BLUE", "WHITE")):
                    curses.init_pair(22 + i, COLOR_MAP.get("BLACK"),
                                     COLOR_MAP.get(name))

                # スタート画面用: 背景は端末デフォルト (-1) に固定し、
                # 透過端末でロゴ周りだけ黒矩形にならないようにする。
                # 行番号ペア (3) は linenum_bg の設定次第で背景色が付く。
                curses.init_pair(29, self._get_color(c["linenum_text"]), -1)

                # カーソル行: 背景だけ差し替え、シンタックスの
                # 前景色は保つため前景色ごとにペアを用意する。
                # 選択 (4) / 検索 (20, 21) / 全角空白 (9) は
                # 描画順で後から上書きされるので競合しない。
                cursor_bg = self._get_color(
                    c.get("cursor_line_bg", "BLUE"))
                curses.init_pair(30, self._get_color(
                    c.get("cursor_line_text", "WHITE")), cursor_bg)
                curses.init_pair(31, self._get_color(
                    c.get("keyword", "YELLOW")), cursor_bg)
                curses.init_pair(32, self._get_color(
                    c.get("string", "GREEN")), cursor_bg)
                curses.init_pair(33, self._get_color(
                    c.get("comment", "MAGENTA")), cursor_bg)
                curses.init_pair(34, self._get_color(
                    c.get("number", "BLUE")), cursor_bg)
                curses.init_pair(35, self._get_color(
                    c["linenum_text"]), cursor_bg)
                curses.init_pair(36, self._get_color(
                    c.get("diff_add", "GREEN")), cursor_bg)
                curses.init_pair(37, self._get_color(
                    c.get("diff_remove", "RED")), cursor_bg)

                # 診断 (lint) の重大度色。背景は端末デフォルトのまま
                # で、下線属性と組み合わせて波線の代わりにする。
                curses.init_pair(38, self._get_color(
                    c.get("diagnostic_error", "RED")), -1)
                curses.init_pair(39, self._get_color(
                    c.get("diagnostic_warning", "YELLOW")), -1)
                curses.init_pair(40, self._get_color(
                    c.get("diagnostic_info", "CYAN")), -1)

            except curses.error:
                pass

    def detect_syntax(self, filename):
        if not filename: return None
        base = os.path.basename(filename)
        # 拡張子のないファイル名 (Makefile / .zshrc 等) も判定する
        by_name = {
            "Makefile": "makefile", "makefile": "makefile",
            "GNUmakefile": "makefile",
            ".bashrc": "shell", ".zshrc": "shell",
            ".bash_profile": "shell", ".zprofile": "shell",
        }
        if base in by_name and by_name[base] in self.syntax_rules:
            return self.syntax_rules[by_name[base]]
        _, ext = os.path.splitext(filename)
        ext = ext.lower()
        for lang, rules in self.syntax_rules.items():
            if ext in rules.get("extensions", []):
                return rules
        return None

    def load_file(self, filename):
        lines, err, _nl, _final, _endings = \
            self.load_file_detailed(filename)
        return lines, err

    def load_file_detailed(self, filename):
        """(lines, error, newline, final_newline, line_endings) を返す。"""
        full = self.load_file_full(filename)
        return (full["lines"], full["error"], full["newline"],
                full["final_newline"], full["line_endings"])

    def load_file_full(self, filename):
        """読込結果 dict を返す (文字コード・BOM 含む)。

        存在しないファイルは新規作成としてエラーなし。FIFO/デバイス/
        ディレクトリ等の通常ファイル以外はハング回避のためエラーにする。
        文字コードは UTF-8/BOM付き/Shift_JIS/EUC-JP を自動判定する。
        """
        result = {"lines": [""], "error": None, "newline": "\n",
                  "final_newline": False, "line_endings": [""],
                  "encoding": "utf-8", "bom": False}
        if not filename:
            return result
        try:
            st = os.stat(filename)
        except FileNotFoundError:
            return result
        except OSError as e:
            result["error"] = f"Error loading file: {e}"
            return result
        if not stat.S_ISREG(st.st_mode):
            result["error"] = f"Not a regular file: {filename}"
            return result
        try:
            with open(filename, 'rb') as f:
                raw = f.read()
            text, encoding, bom, _label = decode_bytes(raw)
        except (OSError, UnicodeDecodeError) as e:
            result["error"] = f"Error loading file: {e}"
            return result
        lines, newline, final_newline, endings = \
            split_content_detailed(text)
        result.update(lines=lines, newline=newline,
                      final_newline=final_newline, line_endings=endings,
                      encoding=encoding, bom=bom)
        return result

    def _apply_file_metadata(self, tab, full):
        """読込結果の文字コードと EditorConfig をタブへ反映する。"""
        tab.encoding = full.get("encoding", "utf-8")
        tab.bom = bool(full.get("bom", False))
        tab.editorconfig = {}
        if tab.filename and self.config.get("use_editorconfig", True):
            try:
                tab.editorconfig = editorconfig_settings(tab.filename)
            except Exception:
                tab.editorconfig = {}
            charset = charset_to_encoding(
                tab.editorconfig.get("charset"))
            # 既存ファイルの実符号化が優先。新規 (空) のときだけ
            # EditorConfig の charset で書き始める。
            if charset and not os.path.exists(tab.filename):
                tab.encoding, tab.bom = charset
            if "newline" in tab.editorconfig \
                    and not os.path.exists(tab.filename):
                tab.newline = tab.editorconfig["newline"]

    def _tab_editorconfig(self, tab=None):
        tab = tab if tab is not None else self.current_tab
        return getattr(tab, "editorconfig", {}) or {}

    def _use_soft_tabs(self):
        ec = self._tab_editorconfig()
        if "use_soft_tabs" in ec:
            return bool(ec["use_soft_tabs"])
        return bool(self.config.get("use_soft_tabs", True))

    def _check_external_change(self, tab=None):
        """外部変更を検知する。未編集なら自動再読み込み、編集中は通知。

        再読み込みしたら True。
        """
        tab = tab if tab is not None else self.current_tab
        filename = getattr(tab, "filename", None)
        if not filename or "://" in filename or tab.read_only:
            return False
        if not tab.file_mtime:
            return False
        try:
            mtime = os.path.getmtime(filename)
        except OSError:
            return False
        if mtime == tab.file_mtime:
            return False
        if tab.modified or not self.config.get(
                "auto_reload_external", True):
            if getattr(tab, "_external_notified_mtime", None) != mtime:
                tab._external_notified_mtime = mtime
                self.set_status(
                    "File changed on disk"
                    + (" (unsaved changes kept)." if tab.modified
                       else "."),
                    timeout=5)
            return False
        full = self.load_file_full(filename)
        if full["error"]:
            self.set_status(full["error"], timeout=5)
            return False
        cursor = (tab.cursor_y, tab.cursor_x)
        tab.buffer = Buffer(full["lines"])
        tab.newline = full["newline"]
        tab.final_newline = full["final_newline"]
        tab.line_endings = full["line_endings"]
        self._apply_file_metadata(tab, full)
        tab.file_mtime = mtime
        tab._external_notified_mtime = None
        tab.modified = False
        tab.mark_saved()
        tab.cursor_y = max(0, min(cursor[0], len(tab.buffer) - 1))
        tab.cursor_x = max(0, min(
            cursor[1], len(tab.buffer.lines[tab.cursor_y])))
        tab.scroll_offset = max(
            0, min(tab.scroll_offset, len(tab.buffer) - 1))
        self.set_status(f"Reloaded {filename} (changed on disk).",
                        timeout=3)
        return True

    # --- ブックマーク / ジャンプ履歴 ---
    def _bookmark_key(self, tab=None):
        tab = tab if tab is not None else self.current_tab
        return tab.filename or f"tab:{id(tab)}"

    def _current_pos(self):
        return (self.filename or f"tab:{id(self.current_tab)}",
                self.cursor_y, self.cursor_x)

    def _record_jump(self, pos=None):
        history = getattr(self, "jump_history", None)
        if history is not None:
            history.push(pos or self._current_pos())

    def _jump_to(self, pos):
        if not pos:
            return False
        filename, y, x = pos
        if filename.startswith("tab:"):
            for i, tab in enumerate(self.tabs):
                if f"tab:{id(tab)}" == filename:
                    self._activate_tab(i)
                    break
            else:
                return False
        elif not self.filename or canonical_path(filename) != \
                canonical_path(self.filename):
            if not os.path.isfile(filename):
                # 実在しないパスは開かない。同名のタブが開いて
                # いればそちらへ (診断の相対パス解決ずれ対策)。
                # 開くと同名の空ファイルになってしまう。
                for i, tab in enumerate(self.tabs):
                    if tab.filename and os.path.basename(
                            tab.filename) == os.path.basename(filename):
                        self._activate_tab(i)
                        break
                else:
                    self.set_status(
                        f"File not found: {filename}", timeout=3)
                    return False
            elif not self._command_open(filename):
                return False
        self.move_cursor_to(y, x)
        return True
    
    def _report_plugin_problem(self, message):
        """プラグインの問題を知らせる。

        読み込み中は即座にステータスへ出さず集めておく。途中で出しても
        後続プラグインの登録成功や最後の「Loaded N plugins.」に
        上書きされて消えてしまうため。読み込み後にまとめて出す。
        """
        if getattr(self, "_loading_plugins", False):
            problems = getattr(self, "_plugin_load_problems", None)
            if problems is None:
                problems = self._plugin_load_problems = []
            if message not in problems:
                problems.append(message)
        else:
            self.set_status(message, timeout=5)

    def _plugin_registered(self, message):
        # 登録成功の通知は読み込み中は出さない (最後の集計表示と
        # エラー表示を上書きしないため)。実行中の登録では出す。
        if not getattr(self, "_loading_plugins", False):
            self.set_status(message, timeout=2)

    def _plugin_state_snapshot(self):
        """プラグイン1件分の登録状態の控え (失敗時の巻き戻し用)。"""
        def _copy(value):
            try:
                return copy.deepcopy(value)
            except Exception:
                return value
        return {
            "config": _copy(getattr(self, "config", None)),
            "syntax_rules": _copy(getattr(self, "syntax_rules", None)),
            "build_commands": dict(
                getattr(self, "build_commands", {}) or {}),
            "plugin_key_bindings": dict(
                getattr(self, "plugin_key_bindings", {}) or {}),
            "plugin_commands": dict(
                getattr(self, "plugin_commands", {}) or {}),
            "commands": dict(getattr(self, "commands", {}) or {}),
            "_plugin_config_defaults": _copy(
                getattr(self, "_plugin_config_defaults", {}) or {}),
            "_plugin_templates": dict(
                getattr(self, "_plugin_templates", {}) or {}),
        }

    def _restore_plugin_state(self, snapshot):
        for attr, value in snapshot.items():
            if value is not None:
                setattr(self, attr, value)

    def load_plugins(self):
        plugin_dir = os.path.join(get_config_dir(), "plugins")
        if not os.path.exists(plugin_dir):
            try:
                os.makedirs(plugin_dir, exist_ok=True)
            except OSError as e:
                self.set_status(f"Plugin dir error: {e}", timeout=5)
                return

        # 共通モジュール (_helper.py 等) をプラグインから
        # `import _helper` できるようにする。末尾に足すので、
        # 標準ライブラリやインストール済みパッケージが優先される。
        # コールバック内での遅延 import でも効くよう、読み込み後も残す。
        if plugin_dir not in sys.path:
            sys.path.append(plugin_dir)

        plugin_files = sorted(
            f for f in glob.glob(os.path.join(plugin_dir, "*.py"))
            if not os.path.basename(f).startswith("_"))
        pre_config = dict(getattr(self, "config", {}) or {})
        pre_templates = dict(pre_config.get("templates", {}) or {})
        if getattr(self, "_plugin_config_defaults", None) is None:
            self._plugin_config_defaults = {}
        if getattr(self, "_plugin_templates", None) is None:
            self._plugin_templates = {}
        self._plugin_load_problems = []
        loaded_count = 0
        self._loading_plugins = True
        try:
            for file_path in plugin_files:
                base = os.path.basename(file_path)
                module_name = base[:-3]
                # 他プラグインから import できるよう sys.modules へ入れる。
                # ただし標準ライブラリ等と同名だと本体の import を
                # 壊すので、その場合は内部名で読み込むだけにする。
                if (module_name.isidentifier()
                        and module_name not in sys.modules
                        and module_name not in getattr(
                            sys, "stdlib_module_names", ())):
                    register_name = module_name
                else:
                    register_name = "_caffee_plugin_" + re.sub(
                        r"\W", "_", module_name)
                snapshot = self._plugin_state_snapshot()
                try:
                    spec = importlib.util.spec_from_file_location(
                        register_name, file_path)
                    if not spec or not spec.loader:
                        self._report_plugin_problem(
                            f"Plugin load error ({base}): "
                            "could not create module spec")
                        continue
                    module = importlib.util.module_from_spec(spec)
                    sys.modules[register_name] = module
                    spec.loader.exec_module(module)
                    init = getattr(module, "init", None)
                    if not callable(init):
                        # import 時の副作用だけ残らないよう巻き戻す
                        self._restore_plugin_state(snapshot)
                        self._report_plugin_problem(
                            f"Plugin {base} has no init(editor); skipped.")
                        continue
                    init(self)
                    loaded_count += 1
                except Exception as e:
                    # 途中まで登録された状態を残さない
                    self._restore_plugin_state(snapshot)
                    # 失敗したモジュールを import 可能な状態で残さない
                    module_obj = sys.modules.get(register_name)
                    if module_obj is not None and getattr(
                            module_obj, "__file__", None) == file_path:
                        del sys.modules[register_name]
                    self._report_plugin_problem(
                        f"Plugin load error ({base}): {e}")
        finally:
            self._loading_plugins = False

        # register_config を使わず config へ直接足されたキーも、
        # プラグイン由来として覚える (:reload で消えないように)。
        # setting.json 由来でプラグインが触っていないキーは覚えない
        # (ファイルから消したら :reload で消えるのが正しい)。
        for key, value in (getattr(self, "config", {}) or {}).items():
            if key in DEFAULT_CONFIG \
                    or key in self._plugin_config_defaults:
                continue
            if key not in pre_config or pre_config[key] != value:
                try:
                    self._plugin_config_defaults[key] = copy.deepcopy(value)
                except Exception:
                    self._plugin_config_defaults[key] = value
        templates = (getattr(self, "config", {}) or {}).get(
            "templates", {}) or {}
        for language, body in templates.items():
            if language in self._plugin_templates:
                continue
            if language not in pre_templates \
                    or pre_templates[language] != body:
                self._plugin_templates[language] = body

        problems = self._plugin_load_problems
        if problems:
            # 成功通知でエラーを隠さない。先頭をステータスに出し、
            # 残りは後回し通知で順に出す。
            extra = f" (+{len(problems) - 1} more)" \
                if len(problems) > 1 else ""
            if loaded_count:
                message = (f"Loaded {loaded_count} plugins, but: "
                           f"{problems[0]}{extra}")
            else:
                message = f"{problems[0]}{extra}"
            self.set_status(message, timeout=8)
            for problem in problems[1:]:
                self._queue_notice(problem)
        elif loaded_count > 0:
            self.set_status(f"Loaded {loaded_count} plugins.", timeout=3)

    def _apply_config_side_effects(self, key=None, persist_minimap=False,
                                   previous_session_mode=None):
        """config の値を、キャッシュしている実行時状態へ反映する。

        :set / 設定画面 / reload / 設定アセットのどれで変えても
        vim_mode 等が実際に効くようにするための共通処理。
        key=None なら全項目を同期する。
        """
        keys = [key] if key else list(self.config.keys())
        for k in keys:
            value = self.config.get(k)
            if k == "vim_mode":
                self.vim_mode = bool(value)
                self.vim_state = 'normal' if self.vim_mode else 'insert'
                self.vim_last_key = None
            elif k == "explorer_width":
                self.explorer_width = clamp_config_value(k, value) \
                    if isinstance(value, int) else 25
            elif k == "terminal_height":
                self.terminal_height = clamp_config_value(k, value) \
                    if isinstance(value, int) else 10
                terminal = getattr(self, "terminal", None)
                if terminal is not None:
                    terminal.height = self.terminal_height
            elif k == "history_limit":
                limit = clamp_config_value(k, value) \
                    if isinstance(value, int) \
                    and not isinstance(value, bool) else 50
                for tab in getattr(self, "tabs", []) or []:
                    tab.history_obj.limit = limit
            elif k == "enable_predictive_text" and not value:
                for tab in getattr(self, "tabs", []) or []:
                    self._clear_suggestions(tab)
            elif k in ("lsp_enabled", "lsp_command"):
                self._reset_lsp_client()
            elif k == "session_restore":
                if session_restore_mode(value) == "off":
                    self._session_restore_pending = False
                elif previous_session_mode == "off" \
                        and not getattr(self, "_session_restored", False) \
                        and getattr(self, "_session_path", None) \
                        and load_session(self._session_path) is not None:
                    # off から有効化した直後は、保存で前回セッションを
                    # 消さないよう復元待ちにする (reload等では触らない)
                    self._session_restore_pending = True
            elif k == "show_minimap" and persist_minimap:
                self._update_and_save_user_config(
                    {"show_minimap": bool(value)})
            elif k == "explorer_show_details":
                explorer = getattr(self, "explorer", None)
                if explorer is not None:
                    explorer.show_details = bool(value)
            elif k == "show_explorer_default" and key is not None:
                # 明示的に変えたときだけ今の表示にも反映する
                # (reload/アセット適用で閉じたペインを勝手に開かない)
                self.show_explorer = bool(value)
                if not self.show_explorer and getattr(
                        self, "active_pane", None) in (
                        "explorer", "full_screen_explorer"):
                    self.active_pane = "editor"
            elif k == "show_terminal_default" and key is not None:
                self.show_terminal = bool(value)
                if self.show_terminal:
                    terminal = getattr(self, "terminal", None)
                    if terminal is not None and not terminal.is_alive():
                        terminal.restart()
                elif getattr(self, "active_pane", None) == "terminal":
                    self.active_pane = "editor"
                self._ensure_cursor_visible()
            elif k == "colors":
                if getattr(self, "stdscr", None) is not None:
                    try:
                        self.init_colors()
                    except Exception:
                        pass
            elif k == "keybindings":
                self._custom_keybindings = resolve_keybindings(
                    value if isinstance(value, dict) else {})
            elif k == "check_updates" and key is not None:
                # 明示的に変えたら即時反映: 有効化で今すぐ確認し、
                # 無効化で保留中の通知を出さない
                if value:
                    self._start_update_check()
                else:
                    self._pending_update_version = None

    def _replace_config(self, raw_user_config):
        """setting.json の内容 (raw) から config を作り直して反映する。

        :reload / デフォルトJSON作成で共通。プラグイン登録の
        デフォルトとテンプレートは、ファイルに値がなければ
        登録時の値に戻る。ファイルから消えただけのキーは、
        古いユーザー値を引きずらずに消える/デフォルトへ戻る。
        """
        if not isinstance(raw_user_config, dict):
            raw_user_config = {}
        plugin_defaults = getattr(
            self, "_plugin_config_defaults", None) or {}
        plugin_templates = getattr(
            self, "_plugin_templates", None) or {}
        previous_session_mode = session_restore_mode(
            self.config.get("session_restore", True))
        previous_check_updates = self.config.get("check_updates", True)
        self.config = sanitize_config(raw_user_config, DEFAULT_CONFIG)
        for key, value in plugin_defaults.items():
            if key not in self.config:
                try:
                    self.config[key] = copy.deepcopy(value)
                except Exception:
                    self.config[key] = value
        user_templates = raw_user_config.get("templates")
        user_templates = {
            lang: body for lang, body in user_templates.items()
            if isinstance(lang, str) and isinstance(body, str)
        } if isinstance(user_templates, dict) else {}
        self._user_template_languages = set(user_templates)
        merged_templates = dict(DEFAULT_CONFIG.get("templates", {}))
        merged_templates.update(plugin_templates)
        merged_templates.update(user_templates)
        self.config["templates"] = merged_templates
        self._apply_config_side_effects(
            previous_session_mode=previous_session_mode)
        if self.config.get("check_updates", True) \
                != previous_check_updates:
            self._apply_config_side_effects("check_updates")
        try:
            self.init_colors()
        except Exception:
            pass
        manager = getattr(self, "settings_manager", None)
        if manager is not None:
            selected = getattr(manager, "selected_index", 0)
            self.settings_manager = SettingsManager(
                self.config, plugin_defaults, plugin_templates)
            self.settings_manager.selected_index = max(
                0, min(selected, len(self.settings_manager.items) - 1))
        kb_manager = getattr(self, "keybinding_settings_manager", None)
        if kb_manager is not None:
            kb_manager.config = self.config
            kb_manager.refresh_list()

    def reload_config(self):
        """設定を再読み込みして、関連コンポーネントを更新する"""
        new_config, load_error = load_config()
        if load_error:
            self.set_status(f"Reload Error: {load_error}", timeout=5)
            return
        self._replace_config(new_config)
        self.set_status("Configuration reloaded.", timeout=3)
        self.redraw_screen()

    # ==========================================
    # --- Plugin API ---
    # ==========================================
    def bind_key(self, key_code, func):
        """キーにプラグイン関数 func(editor) を割り当てる。

        key_code は curses の定数、ord('a') のような文字コード、
        または1文字の文字列。エディタ画面では組み込みキー処理や
        文字入力より優先される (ord('a') なら 'a' は入力されない)。
        検索UIやエクスプローラー等の他ペインでは呼ばれない。
        """
        if isinstance(key_code, str) and len(key_code) == 1:
            key_code = ord(key_code)
        if not isinstance(key_code, int) \
                or isinstance(key_code, bool) or not callable(func):
            self._report_plugin_problem(
                f"Invalid key binding: {key_code!r}")
            return False
        bindings = getattr(self, "plugin_key_bindings", None)
        if bindings is None:
            bindings = self.plugin_key_bindings = {}
        bindings[key_code] = func
        return True

    def _dispatch_plugin_key(self, key_code, char_input):
        """プラグインのキーバインドがあれば実行して True を返す。

        印字可能文字は main_loop では key_code=-1 / char_input='a'
        の形で来るので、ord('a') のバインドもここで拾う。
        """
        bindings = getattr(self, "plugin_key_bindings", None) or {}
        code = key_code
        if (code is None or code == -1) \
                and isinstance(char_input, str) and len(char_input) == 1:
            code = ord(char_input)
        func = bindings.get(code)
        if func is None:
            return False
        try:
            func(self)
        except Exception as e:
            self.set_status(f"Plugin Error: {e}", timeout=5)
        return True

    def register_command(self, name, func):
        """コマンドモードのコマンド :name を登録する。

        func は func(editor, *args) の形で呼ばれる。組み込みや
        他プラグインと同名の場合は登録せず、問題として知らせる
        (黙って上書きしない)。
        """
        if not isinstance(name, str) or not name \
                or any(ch.isspace() for ch in name) \
                or not callable(func):
            self._report_plugin_problem(
                f"Invalid plugin command: {name!r}")
            return False
        commands = getattr(self, "commands", None)
        if commands is None:
            commands = self.commands = self._build_commands()
        if name in commands:
            self._report_plugin_problem(
                f"Command '{name}' already exists; "
                "plugin command not registered.")
            return False
        plugin_commands = getattr(self, "plugin_commands", None)
        if plugin_commands is None:
            plugin_commands = self.plugin_commands = {}
        plugin_commands[name] = func
        commands[name] = lambda *args, _func=func: _func(self, *args)
        return True

    def register_syntax_rule(self, lang_name, rule_dict):
        """プラグインから新しいシンタックスルールを登録する"""
        extensions = rule_dict.get("extensions") \
            if isinstance(rule_dict, dict) else None
        if isinstance(lang_name, str) and lang_name \
                and isinstance(extensions, (list, tuple)) \
                and extensions \
                and all(isinstance(ext, str) and ext.startswith(".")
                        for ext in extensions):
            rules = getattr(self, "syntax_rules", None)
            if rules is None:
                rules = self.syntax_rules = copy.deepcopy(
                    DEFAULT_SYNTAX_RULES)
            rules[lang_name] = rule_dict
            self._plugin_registered(
                f"Syntax for '{lang_name}' registered.")
            return True
        self._report_plugin_problem(
            f"Invalid syntax rule for '{lang_name}'.")
        return False

    def register_config(self, key, default_value):
        """プラグインから新しい設定項目とデフォルト値を登録する。

        setting.json に同じキーがあればそちらの値が使われ、
        なければここで渡したデフォルトが使われる。組み込み設定と
        同名のキーは登録できない。
        """
        if not isinstance(key, str) or not key:
            self._report_plugin_problem(
                f"Invalid config key: {key!r}")
            return False
        if key in DEFAULT_CONFIG:
            self._report_plugin_problem(
                f"Config key '{key}' is built in; "
                "plugin default not registered.")
            return False
        defaults = getattr(self, "_plugin_config_defaults", None)
        if defaults is None:
            defaults = self._plugin_config_defaults = {}
        if key in defaults and defaults[key] != default_value:
            self._report_plugin_problem(
                f"Config key '{key}' already registered "
                "with a different default.")
            return False
        try:
            defaults[key] = copy.deepcopy(default_value)
        except Exception:
            defaults[key] = default_value
        if key not in self.config:
            try:
                self.config[key] = copy.deepcopy(default_value)
            except Exception:
                self.config[key] = default_value
        return True

    def register_build_command(self, extension, command):
        """プラグインから新しいビルドコマンドを登録する"""
        if isinstance(extension, str) and extension.startswith('.') \
                and len(extension) > 1 \
                and isinstance(command, str) and command:
            commands = getattr(self, "build_commands", None)
            if commands is None:
                commands = self.build_commands = dict(
                    DEFAULT_BUILD_COMMANDS)
            commands[extension] = command
            self._plugin_registered(
                f"Build command for '{extension}' registered.")
            return True
        self._report_plugin_problem(
            f"Invalid build command for '{extension}'.")
        return False

    def register_template(self, language, template_string):
        """プラグインから新しいテンプレートを登録する。

        setting.json の templates に同じ言語があれば、そちらが
        優先される (プラグイン登録でユーザー設定を上書きしない)。
        """
        if isinstance(language, str) and language \
                and isinstance(template_string, str):
            templates = getattr(self, "_plugin_templates", None)
            if templates is None:
                templates = self._plugin_templates = {}
            templates[language] = template_string
            if language not in getattr(
                    self, "_user_template_languages", set()):
                self.config.setdefault('templates', {})[language] = \
                    template_string
            self._plugin_registered(
                f"Template for '{language}' registered.")
            return True
        self._report_plugin_problem(
            f"Invalid template for '{language}'.")
        return False

    def _queue_notice(self, message):
        """重要なステータス表示を上書きしないよう通知を後回しにする。"""
        notices = getattr(self, "_pending_notices", None)
        if notices is None:
            notices = self._pending_notices = []
        if message not in notices:
            notices.append(message)

    def _record_recent_files(self, filenames):
        """最近ファイルへ一括記録する。保存失敗は黙らず通知する。"""
        names = [f for f in filenames if f]
        if not names or not getattr(self, "_recent_path", None):
            return
        _recent, saved = add_recent_files(self._recent_path, names)
        if not saved:
            self._queue_notice(
                "Could not save recent files list "
                f"({self._recent_path}); it will not persist.")

    def _status_busy(self):
        return bool(self.status_message and self.status_expire_time
                    and datetime.datetime.now() < self.status_expire_time)

    def _maybe_show_pending_notice(self):
        notices = getattr(self, "_pending_notices", None)
        if not notices or self._status_busy():
            return
        self.set_status(notices.pop(0), timeout=8)

    def _update_and_save_user_config(self, updates):
        """Updates and saves specific keys to setting.json。

        保存に失敗したら、呼び出し側の通常ステータスに上書き
        されないよう通知キューに入れる (黙って消えない)。
        """
        setting_dir = get_config_dir()
        setting_file = os.path.join(setting_dir, "setting.json")
        user_config = {}

        if os.path.exists(setting_file):
            try:
                with open(setting_file, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                if not isinstance(loaded, dict):
                    # 壊れた設定ファイルを上書きして他項目を消さない
                    self._queue_notice(
                        "Could not save setting.json (it is not a JSON "
                        "object); the change applies to this session only.")
                    return False
                user_config = loaded
            except (json.JSONDecodeError, OSError) as e:
                self._queue_notice(
                    f"Could not save setting.json ({e}); "
                    "the change applies to this session only.")
                return False

        user_config.update(updates)

        if save_json(setting_file, user_config, indent=4):
            return True
        self._queue_notice(
            "Could not save setting.json; "
            "the change applies to this session only.")
        return False

    def _install_nerd_font(self):
        """Downloads and installs Hack Nerd Font for the current user.

        Returns True only when the font file was actually installed.
        The download goes to a temporary file first and is moved into
        place after a sanity check, so a failed or truncated download
        never leaves a broken font behind (or destroys a working one).
        """
        # 注意: patched-fonts/Hack/Regular/... という旧パスは
        # Nerd Fonts 側の構成変更で 404 になっている (Linux Mint で
        # 「使えなかった」原因)。現在のパスを使う。
        font_url = ("https://raw.githubusercontent.com/ryanoasis/nerd-fonts/"
                    "master/patched-fonts/Hack/HackNerdFont-Regular.ttf")
        font_filename = "HackNerdFont-Regular.ttf"
        system = platform.system()

        if system == "Linux":
            # fontconfig が見る場所。XDG_DATA_HOME が設定されている
            # 環境ではそちらが正になる。
            data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(
                os.path.expanduser("~"), ".local", "share")
            font_dir = os.path.join(data_home, "fonts")
        elif system == "Darwin":  # macOS
            font_dir = os.path.join(os.path.expanduser("~"), "Library", "Fonts")
        else:
            self._draw_message(
                "Automatic font installation not supported on this OS.", 5)
            return False

        font_path = os.path.join(font_dir, font_filename)
        tmp_path = None
        try:
            os.makedirs(font_dir, exist_ok=True)
            self._draw_message(f"Downloading {font_filename}...", delay_seconds=1)
            fd, tmp_path = tempfile.mkstemp(
                dir=font_dir, prefix=".HackNerdFont-", suffix=".tmp")
            with os.fdopen(fd, 'wb') as out_file, \
                    urllib.request.urlopen(font_url, timeout=30) as response:
                shutil.copyfileobj(response, out_file)
            # 404 の HTML 等をフォントとして置かないための最低限の確認
            with open(tmp_path, 'rb') as f:
                magic = f.read(4)
            if magic not in (b'\x00\x01\x00\x00', b'true', b'OTTO', b'ttcf'):
                raise ValueError("downloaded file is not a font")
            os.replace(tmp_path, font_path)
            tmp_path = None

            if system == "Linux":
                self._draw_message("Updating font cache...", delay_seconds=1)
                try:
                    subprocess.run(['fc-cache', '-f', font_dir],
                                   check=True, capture_output=True, timeout=60)
                except (subprocess.CalledProcessError, FileNotFoundError,
                        subprocess.TimeoutExpired):
                    self._draw_message(
                        "fc-cache failed. Please run it manually.", 5)

            self._draw_message(
                "Font installed! Set 'Hack Nerd Font' in your terminal "
                "settings.", 5)
            return True
        except Exception as e:
            self._draw_message(f"Error installing font: {e}", 5)
            return False
        finally:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def _draw_message(self, message, delay_seconds=0):
        """Helper to draw a centered message and wait."""
        self.stdscr.clear()
        y = self.height // 2
        x = self.width // 2 - len(message) // 2
        try:
            # 背景透過のペア29 (前景はlinenum_text) で描く
            self.safe_addstr(y, x, message, curses.color_pair(29))
            self.stdscr.refresh()
            if delay_seconds > 0:
                time.sleep(delay_seconds)
        except curses.error:
            pass

    def _check_nerd_font_support(self):
        """Checks for Nerd Font support and offers installation."""
        if self.config.get("nerd_font_check_done"):
            return

        use_nerd_font = self._prompt_for_confirmation("Enable Nerd Font icons? (Requires a Nerd Font installed) (y/n)")
        if use_nerd_font is None:
            # Esc/Ctrl+C は「n」ではない: テーマも保存も変えず、
            # 次回起動時にまた聞く
            return

        updates_to_save = {"nerd_font_check_done": True}

        if use_nerd_font:
            self.config["explorer_icon_theme"] = "nerd_font"
            updates_to_save["explorer_icon_theme"] = "nerd_font"
        else:
            install_font = self._prompt_for_confirmation("Download and install Hack Nerd Font? (y/n)")
            if install_font is None:
                return
            if install_font:
                if self._install_nerd_font():
                    self.config["explorer_icon_theme"] = "nerd_font"
                    updates_to_save["explorer_icon_theme"] = "nerd_font"
                else:
                    # インストールに失敗したのにアイコンだけ
                    # Nerd Font にすると豆腐になるので emoji に戻す
                    self.config["explorer_icon_theme"] = "emoji"
                    updates_to_save["explorer_icon_theme"] = "emoji"
            else:
                self.config["explorer_icon_theme"] = "emoji"
                updates_to_save["explorer_icon_theme"] = "emoji"

        self._update_and_save_user_config(updates_to_save)
        self.stdscr.clear()

    def get_cursor_position(self): return self.cursor_y, self.cursor_x
    def get_line_content(self, y): return self.buffer.lines[y] if 0 <= y < len(self.buffer) else ""
    def get_buffer_lines(self): return self.buffer.get_content()
    def get_line_count(self): return len(self.buffer)
    def get_config_value(self, key): return self.config.get(key)
    def get_filename(self): return self.filename
        
    def get_selection_text(self):
        sel = self.get_selection_range()
        if not sel: return None
        start, end = sel
        text_lines = []
        if start[0] == end[0]:
            text_lines.append(self.buffer.lines[start[0]][start[1]:end[1]])
        else:
            text_lines.append(self.buffer.lines[start[0]][start[1]:])
            for i in range(start[0] + 1, end[0]):
                text_lines.append(self.buffer.lines[i])
            text_lines.append(self.buffer.lines[end[0]][:end[1]])
        return text_lines

    def move_cursor_to(self, y, x):
        # 検索ジャンプ・grepジャンプ・プラグインからの移動では
        # スニペットセッションと補完候補を失効させる
        self._invalidate_transient_state()
        self.move_cursor(y, x, update_desired_x=True, check_bounds=True)

    def insert_text_at_cursor(self, text):
        self.insert_text(text)

    def save_current_history(self):
        self.save_history()

    def set_modified(self, state=True):
        self.modified = state

    def _merge_line_endings(self, start_y, end_y):
        """start_y..end_y を1行に結合する前に呼ぶ。

        結合後の行の改行は end_y 行のものを引き継ぐ (start_y の
        改行は行間の区切りだったので消える)。実際の行削除で
        endings[start_y+1:end_y+1] が落ちる前提。
        """
        endings = getattr(self.buffer, "line_endings", None)
        if endings and 0 <= start_y < len(endings) \
                and 0 <= end_y < len(endings):
            endings[start_y] = endings[end_y]

    def delete_range(self, start_pos, end_pos):
        if self.current_tab.read_only:
            return
        self._invalidate_transient_state()
        y1, x1 = start_pos
        y2, x2 = end_pos
        if not (0 <= y1 < len(self.buffer) and 0 <= y2 < len(self.buffer)): return
        self.save_history()
        if y1 == y2:
            line = self.buffer.lines[y1]
            x1 = max(0, min(x1, len(line)))
            x2 = max(0, min(x2, len(line)))
            if x1 > x2: x1, x2 = x2, x1
            self.buffer.lines[y1] = line[:x1] + line[x2:]
        else:
            if y1 > y2: y1, y2 = y2, y1; x1, x2 = x2, x1
            line_start = self.buffer.lines[y1][:x1]
            line_end = self.buffer.lines[y2][x2:]
            self._merge_line_endings(y1, y2)
            del self.buffer.lines[y1 + 1 : y2 + 1]
            self.buffer.lines[y1] = line_start + line_end
        self.move_cursor(y1, x1, update_desired_x=True)
        self.modified = True

    def replace_text(self, y, start_x, end_x, new_text):
        if self.current_tab.read_only:
            return
        self._invalidate_transient_state()
        if not (0 <= y < len(self.buffer)): return
        self.save_history()
        line = self.buffer.lines[y]
        start_x = max(0, min(start_x, len(line)))
        end_x = max(0, min(end_x, len(line)))
        prefix = line[:start_x]
        suffix = line[end_x:]
        self.buffer.lines[y] = prefix + new_text + suffix
        self.move_cursor(y, start_x + len(new_text), update_desired_x=True)
        self.modified = True

    def set_status_message(self, msg, timeout=3):
        self.set_status(msg, timeout)

    def redraw_screen(self):
        self.stdscr.erase()
        self.draw_ui()
        self.draw_content()
        self.stdscr.refresh()

    def prompt_user(self, prompt_msg, default_value=""):
        return self._prompt_for_input(prompt_msg, default_text=default_value)

    def _get_current_symbol(self):
        """カーソル位置に基づいて現在の関数やクラス名を特定する"""
        pattern_str = None
        if self.current_syntax_rules:
            pattern_str = self.current_syntax_rules.get("symbol_pattern")
        # 毎フレーム呼ばれるので、同じバッファ状態・カーソル行では
        # 再走査しない (大きいファイルで描画が重くなる)
        lines = self.buffer.lines
        key = (getattr(lines, "version", 0), len(lines),
               self.cursor_y, pattern_str)
        cache = getattr(self, "_symbol_cache", None)
        if cache is not None and cache[0] is lines and cache[1] == key:
            return cache[2]
        symbol = find_current_symbol(lines, self.cursor_y, pattern_str)
        self._symbol_cache = (lines, key, symbol)
        return symbol

    def _get_search_highlight_at(self, y, x):
        """
        Checks if the given coordinate (y, x) is part of a search result.
        Returns 'active', 'normal', or None. 結果は位置順なので
        二分探索で引く (件数が多くても描画が重くならない)。
        """
        results = self.search_results  # 古い結果はここで無効化される
        if not results:
            return None
        idx = bisect.bisect_right(results, (y, x, float("inf"))) - 1
        if idx < 0:
            return None
        res_y, start, end = results[idx]
        if res_y == y and start <= x < end:
            return 'active' if idx == self.active_search_idx else 'normal'
        return None

    def _find_all_matches(self, jump_to_first=True, origin=None,
                          limit=SEARCH_MATCH_LIMIT,
                          timeout=SEARCH_TIMEOUT_SEC, quiet=False):
        """現在の検索条件で再検索する。

        jump_to_first=True なら起点 (origin、省略時は検索を開いた
        時点のカーソル位置) 以降で最初のマッチへ移動する。
        ファイル先頭へ飛ばないのでライブ検索で元位置を見失わない。
        戻り値: (results, truncated, error)。
        """
        tab = self.current_tab
        if not self.search_query:
            self._clear_search_results(tab)
            # 鮮度基準も現在の条件に合わせておく
            self.search_results = []
            if not quiet:
                self.set_status("Search cleared.", timeout=2)
            return [], False, None

        pattern, error = compile_search_pattern(
            self.search_query, self.search_regex,
            case_sensitive=self.search_case_sensitive,
            whole_word=self.search_whole_word)
        if error:
            self._clear_search_results(tab)
            self.search_results = []
            if not quiet:
                self.set_status(f"Regex Error: {error}", timeout=4)
            return [], False, error

        results, truncated, timed_out, skipped = find_all_matches_limited(
            self.buffer.lines, pattern, limit=limit, timeout=timeout)
        self.search_results = results
        tab.search_truncated = bool(truncated or skipped)
        tab.search_skipped_lines = skipped
        tab.search_timed_out = bool(timed_out)
        tab.search_limit_truncated = bool(truncated and not timed_out)
        tab.active_search_idx = -1

        if results:
            if jump_to_first:
                oy, ox = origin or tab.search_origin or (
                    self.cursor_y, self.cursor_x)
                tab.active_search_idx = nearest_match_index(results, oy, ox)
                y, x, _ = results[tab.active_search_idx]
                self.move_cursor_to(y, x)
            if not quiet:
                suffix = "+" if tab.search_truncated else ""
                note = ""
                if timed_out:
                    note = " (timed out, partial results)"
                elif skipped:
                    note = f" ({skipped} long lines skipped)"
                elif truncated:
                    note = f" (showing first {len(results)})"
                self.set_status(
                    f"Found {len(results)}{suffix} matches. "
                    f"({tab.active_search_idx + 1}/{len(results)}{suffix})"
                    f"{note}", timeout=3)
        elif not quiet:
            if timed_out:
                self.set_status(
                    "Search timed out; no matches found yet.", timeout=4)
            elif skipped:
                # 長すぎる行を飛ばした場合は「マッチなし」と言わない
                self.set_status(
                    f"No matches in searched lines for "
                    f"'{self.search_query}' "
                    f"({skipped} long line(s) skipped)", timeout=4)
            else:
                self.set_status(
                    f"No matches for '{self.search_query}'", timeout=3)
        return results, tab.search_truncated, None

    def _open_search(self, focus="search"):
        """検索UIを開く。再オープン時は現在のバッファで再検索する。

        読み取り専用タブや Vim normal モードからも開ける
        (置換だけが読み取り専用で禁止される)。
        """
        tab = self.current_tab
        self.search_mode = True
        self.search_input_focused = focus
        tab.search_cursor = len(self.search_query)
        tab.replace_cursor = len(self.replace_query)
        tab.search_origin = (self.cursor_y, self.cursor_x)
        tab.search_jumped = False
        self._search_history_idx = None
        if self.search_query:
            self._find_all_matches(origin=tab.search_origin)
        else:
            self._clear_search_results(tab)
            self.set_status("Search mode enabled. Type query below.",
                            timeout=3)

    def _live_research(self):
        """クエリ/トグル変更時のライブ再検索。

        ジャンプ済みの場合は現在位置を新しい起点にして、
        入力のたびに元の場所へ引き戻されないようにする。
        """
        tab = self.current_tab
        if tab.search_jumped:
            tab.search_origin = (self.cursor_y, self.cursor_x)
            tab.search_jumped = False
        if tab.search_origin is None:
            tab.search_origin = (self.cursor_y, self.cursor_x)
        self._find_all_matches(origin=tab.search_origin)

    # --- ESCシーケンス / ブラケットペースト共通処理 ---
    def _get_wch(self):
        """保留キーがあればそれを、なければ stdscr から読む。"""
        pending = getattr(self, "_pending_keys", None)
        if pending:
            return pending.pop(0)
        return self.stdscr.get_wch()

    def _get_ch(self):
        pending = getattr(self, "_pending_keys", None)
        if pending:
            ch = pending.pop(0)
            return ch if isinstance(ch, int) else ord(ch)
        return self.stdscr.getch()

    def _read_bracketed_paste_text(self):
        """ブラケットペースト開始 (\x1b[200~) の後ろを読み切る。

        終端 \x1b[201~ までを消費するので、ペースト内容が
        キー入力として漏れることはない。SSH 等で途切れても
        部分挿入しないよう、無入力が長く続いた場合は全体を
        破棄する (既定10秒)。
        """
        # 1文字ごとの文字列連結・len・endswith・monotonic を避ける。
        # チャンクはリストへ、長さはカウンタで、終端判定は "~" の
        # ときだけ、無入力時間は読み取り失敗時 (100ms timeout) に
        # だけ測る。長いペーストでも線形時間で読み切る。
        chunks = []
        total = 0
        tail = ""
        idle_since = None
        timeout_sec = getattr(self, "_paste_timeout_sec", 10.0)
        try:
            self.stdscr.timeout(100)
            while True:
                try:
                    ch = self.stdscr.get_wch()
                except (curses.error, KeyboardInterrupt):
                    now = time.monotonic()
                    if idle_since is None:
                        # 直前の成功から最大で timeout(100ms) 経って
                        # いるので、その分を差し引いて無入力開始とする
                        idle_since = now - 0.1
                    if now - idle_since >= timeout_sec:
                        return ""
                    continue
                idle_since = None
                if isinstance(ch, str):
                    if total < 10_000_000:
                        chunks.append(ch)
                        total += len(ch)
                    if ch == "~" and tail == "\x1b[201":
                        text = "".join(chunks)
                        # 上限で切り捨てられていなければ終端6文字が
                        # 末尾にあるので取り除く
                        if text.endswith("\x1b[201~"):
                            return text[:-6]
                        return text
                    if ch in "\x1b[201~":
                        tail = (tail + ch)[-5:]
                    elif len(ch) > 1:
                        # get_wch は通常1文字だが、複数文字が来ても
                        # 終端を見逃さない
                        joined = tail + ch
                        if joined.endswith("\x1b[201~"):
                            text = "".join(chunks)
                            if text.endswith("\x1b[201~"):
                                return text[:-6]
                            return text
                        tail = joined[-5:]
                    else:
                        tail = ""
        finally:
            try:
                self.stdscr.timeout(-1)
            except (curses.error, AttributeError):
                pass

    def _read_escape_sequence(self, restore_timeout=-1):
        """ESC を読んだ直後に続きを判別する。

        戻り値: (種別, 値)
          ("esc", None)      ESC単体
          ("paste", text)    ブラケットペースト (内容を読み切り済み)
          ("alt", char)      Alt+文字 (char="backspace" は Alt+BS)
          ("seq", "[1;5C")   CSI/SS3シーケンス
          ("key", key_code)  ESCの後に特殊キー
        判別できなかったシーケンスも消費して返すので、
        本文や入力欄へ漏れることはない。SSH 等で ESC と続きが
        分割到着しても漏れないよう、続きを短時間待つ。
        """
        wait_ms = getattr(self, "_escape_wait_ms", 50)

        def read_next():
            self.stdscr.timeout(wait_ms)
            return self.stdscr.get_wch()

        def stash(key):
            pending = getattr(self, "_pending_keys", None)
            if pending is None:
                pending = self._pending_keys = []
            pending.append(key)

        try:
            try:
                ch = read_next()
            except (curses.error, KeyboardInterrupt):
                return ("esc", None)
            if isinstance(ch, int):
                # ESC単体 + 次の特殊キー。特殊キーは次回へ保留する
                stash(ch)
                return ("esc", None)
            if ch == "\x1b":
                return ("esc", None)
            if ch in ("\x7f", "\x08"):
                return ("alt", "backspace")
            if ch == "[":
                seq = "["
                # 長い CSI (kitty keyboard 等) でも打ち切って
                # 残りを本文へ漏らさない
                for _ in range(256):
                    try:
                        nxt = read_next()
                    except (curses.error, KeyboardInterrupt):
                        break
                    if not isinstance(nxt, str):
                        stash(nxt)
                        break
                    seq += nxt
                    if seq == "[200~":
                        return ("paste",
                                self._read_bracketed_paste_text())
                    if "@" <= nxt <= "~":
                        break
                return ("seq", seq)
            if ch == "O":
                try:
                    nxt = read_next()
                except (curses.error, KeyboardInterrupt):
                    return ("seq", "O")
                if not isinstance(nxt, str):
                    stash(nxt)
                    return ("seq", "O")
                return ("seq", "O" + nxt)
            return ("alt", ch)
        finally:
            try:
                self.stdscr.nodelay(False)
                if restore_timeout is not None:
                    self.stdscr.timeout(restore_timeout)
            except (curses.error, AttributeError):
                pass

    def _modal_escape_consumed(self, ch, restore_timeout=-1):
        """モーダルループ用: ESCなら続きを判別し、消費したら True。

        ペースト/Alt/CSIは消費して True (ループ継続)、ESC単体なら
        False (呼び出し側でキャンセル扱い)。ESC以外も False。
        """
        if ch != KEY_ESC and ch != "\x1b":
            return False
        kind, value = self._read_escape_sequence(
            restore_timeout=restore_timeout)
        if kind == "seq":
            # 素の矢印等はキーコードへ変換して次回ループへ回す
            # (keypad変換されない端末でもモーダルで矢印が効く)
            code = {
                "up": curses.KEY_UP, "down": curses.KEY_DOWN,
                "left": curses.KEY_LEFT, "right": curses.KEY_RIGHT,
                "home": curses.KEY_HOME, "end": curses.KEY_END,
                "delete": getattr(curses, "KEY_DC", -999),
                "page_up": curses.KEY_PPAGE,
                "page_down": curses.KEY_NPAGE,
            }.get(self._csi_action(value))
            if code is not None:
                pending = getattr(self, "_pending_keys", None)
                if pending is None:
                    pending = self._pending_keys = []
                pending.append(code)
        return kind != "esc"

    @staticmethod
    def _sanitize_single_line(text):
        """ペーストを1行入力欄向けに整える (改行は空白、制御文字除去)。"""
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        cleaned = []
        for line in lines:
            cleaned.append("".join(
                " " if ch == "\t" else ch for ch in line
                if ch == "\t" or ord(ch) >= 32 and ord(ch) != 127))
        result = " ".join(cleaned)
        if len(lines) > 1:
            result = result.strip()
        return result

    def _insert_into_search_field(self, text):
        """検索/置換欄のうちフォーカス中の欄へカーソル位置に挿入。"""
        tab = self.current_tab
        text = self._sanitize_single_line(text)
        if not text:
            return
        if self.search_input_focused == "search":
            cursor = max(0, min(getattr(tab, "search_cursor",
                                        len(self.search_query)),
                                len(self.search_query)))
            self.search_query = (self.search_query[:cursor] + text
                                 + self.search_query[cursor:])
            tab.search_cursor = cursor + len(text)
            self._search_history_idx = None
            self._live_research()
        else:
            cursor = max(0, min(getattr(tab, "replace_cursor",
                                        len(self.replace_query)),
                                len(self.replace_query)))
            self.replace_query = (self.replace_query[:cursor] + text
                                  + self.replace_query[cursor:])
            tab.replace_cursor = cursor + len(text)

    def _handle_bracketed_paste(self, text=None):
        """ブラケットペーストを現在のフォーカス先へ振り分ける。

        検索/置換欄・設定編集欄ではその欄へ、ターミナルでは
        シェルへ、エディタ本文ではカーソル位置へ入れる。
        それ以外のペインでは消費して捨てる (本文汚染防止)。
        """
        if text is None:
            text = self._read_bracketed_paste_text()
            try:
                self.stdscr.nodelay(False)
            except curses.error:
                pass
        if not text:
            return
        if getattr(self, "search_mode", False) \
                and self.active_pane == 'editor':
            self._insert_into_search_field(text)
            return
        if self.active_pane == 'settings_manager' \
                and getattr(self.settings_manager, "edit_mode", False):
            self.settings_manager.insert_edit_text(text)
            return
        if self.active_pane == 'terminal':
            # マーカーなしで生送信すると複数行が即実行されてしまう
            safe = text.replace("\x1b[201~", "")
            self._terminal_write("\x1b[200~" + safe + "\x1b[201~")
            return
        if self.active_pane != 'editor':
            self.set_status("Paste ignored in this pane.", timeout=2)
            return
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if getattr(self, "vim_mode", False) \
                and getattr(self, "vim_state", "insert") != 'insert':
            self.set_status("Paste ignored in Vim normal mode.", timeout=2)
            return
        text = text.replace('\r\n', '\n').replace('\r', '\n')
        self._insert_text_at_cursor(text)

    @staticmethod
    def _merge_completion(head, new_head, suffix):
        """補完結果とカーソル後ろの文字列を二重化せずに繋ぐ。

        カーソルが語の途中にある場合、補完で増えた分と後ろの
        残りが重なる (例: "open /tm|p/foo" -> "open /tmp/" +
        "p/foo")。増えた分の接頭辞と一致する後ろ側の先頭を
        取り除いてから繋ぐ。
        """
        if not suffix:
            return new_head
        if new_head.startswith(head):
            added = new_head[len(head):]
            # "open /tm|p/foo" (added="p/", suffix="p/foo") と
            # "open tm|/foo" (added="p/", suffix="/foo") の両方で
            # 重なる分を取り除く
            overlap = 0
            for k in range(min(len(added), len(suffix)), 0, -1):
                if suffix[:k] == added[:k] or suffix[:k] == added[-k:]:
                    overlap = k
                    break
            suffix = suffix[overlap:]
        return new_head + suffix

    def _prompt_for_input(self, prompt_msg, default_text="", completer=None):
        """Draws a prompt on the status bar and waits for user text input.

        completer(buffer, state, reverse) -> (buffer, hint, state) を渡すと
        Tab (Shift+Tab で逆順) 補完が効く。hint は入力欄の右に表示される。
        ←/→/Home/End/Delete、Ctrl+A/E/U/K/W、Alt+b/f/Backspace、
        ブラケットペースト (フォーカス欄へ挿入) に対応し、
        長い入力はカーソルが見えるよう横スクロールする。
        """
        buffer = default_text
        cursor = len(buffer)
        completion_state = None
        completion_hint = ""

        def reset_completion():
            nonlocal completion_state, completion_hint
            completion_state = None
            completion_hint = ""

        while True:
            prompt_w = get_string_display_width(prompt_msg)
            available = max(1, self.width - prompt_w - 1)
            with_cursor = buffer[:cursor] + "_" + buffer[cursor:]
            visible, _offset = visible_window(
                with_cursor, cursor + 1, available)
            display = f"{prompt_msg}{visible}"
            if completion_hint:
                room = self.width - get_string_display_width(display) - 2
                if room > 0:
                    display += "  " + slice_to_width(completion_hint, room)
            self.set_status(display, timeout=None)
            self.draw_ui()
            self.stdscr.refresh()

            try:
                key_in = self._get_wch()
            except (curses.error, KeyboardInterrupt):
                continue

            key_code = -1
            char_input = None
            if isinstance(key_in, int):
                key_code = key_in
            elif isinstance(key_in, str) and len(key_in) == 1:
                code = ord(key_in)
                if code < 32 or code == 127:
                    key_code = code
                else:
                    char_input = key_in

            if key_code == KEY_ESC:
                kind, value = self._read_escape_sequence()
                if kind == "paste":
                    text = self._sanitize_single_line(value)
                    buffer = buffer[:cursor] + text + buffer[cursor:]
                    cursor += len(text)
                    reset_completion()
                    continue
                if kind == "alt":
                    if value == "b":
                        cursor = word_left_index(buffer, cursor)
                    elif value == "f":
                        cursor = word_right_index(buffer, cursor)
                    elif value == "backspace":
                        start = word_left_index(buffer, cursor)
                        buffer = buffer[:start] + buffer[cursor:]
                        cursor = start
                        reset_completion()
                    elif value == "d":
                        end = word_right_index(buffer, cursor)
                        buffer = buffer[:cursor] + buffer[end:]
                        reset_completion()
                    # その他の Alt+文字は消費して捨てる (欄へ入れない)
                    continue
                if kind == "seq":
                    action = self._csi_action(value)
                    if action == "shift_tab" and completer is not None:
                        key_code = getattr(curses, "KEY_BTAB", -999)
                    elif action in ("left", "shift_left", "alt_left",
                                    "ctrl_left"):
                        cursor = word_left_index(buffer, cursor) \
                            if action in ("alt_left", "ctrl_left") \
                            else max(0, cursor - 1)
                        continue
                    elif action in ("right", "shift_right", "alt_right",
                                    "ctrl_right"):
                        cursor = word_right_index(buffer, cursor) \
                            if action in ("alt_right", "ctrl_right") \
                            else min(len(buffer), cursor + 1)
                        continue
                    elif action in ("home", "ctrl_home", "shift_home",
                                    "alt_home", "ctrl_shift_home"):
                        cursor = 0
                        continue
                    elif action in ("end", "ctrl_end", "shift_end",
                                    "alt_end", "ctrl_shift_end"):
                        cursor = len(buffer)
                        continue
                    elif action == "delete":
                        if cursor < len(buffer):
                            buffer = buffer[:cursor] + buffer[cursor + 1:]
                            reset_completion()
                        continue
                    elif action == "ctrl_delete":
                        end = word_right_index(buffer, cursor)
                        buffer = buffer[:cursor] + buffer[end:]
                        reset_completion()
                        continue
                    else:
                        continue
                if kind == "key":
                    key_code = value
                else:  # esc
                    self.set_status("")
                    return None

            if key_code in (KEY_ENTER, KEY_RETURN):
                self.set_status("")
                return buffer
            elif key_code == CTRL_C:
                self.set_status("")
                return None  # Cancelled
            elif key_code == getattr(curses, "KEY_RESIZE", -999):
                self.height, self.width = self.stdscr.getmaxyx()
                continue
            elif completer is not None and key_code in (
                    KEY_TAB, getattr(curses, "KEY_BTAB", -999)):
                head, suffix = buffer[:cursor], buffer[cursor:]
                new_head, completion_hint, completion_state = completer(
                    head, completion_state,
                    reverse=(key_code != KEY_TAB))
                buffer = self._merge_completion(head, new_head, suffix)
                cursor = len(new_head)
            elif key_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE,
                              KEY_BACKSPACE2):
                if cursor > 0:
                    buffer = buffer[:cursor - 1] + buffer[cursor:]
                    cursor -= 1
                reset_completion()
            elif key_code == getattr(curses, "KEY_DC", -999):
                if cursor < len(buffer):
                    buffer = buffer[:cursor] + buffer[cursor + 1:]
                reset_completion()
            elif key_code == curses.KEY_LEFT:
                cursor = max(0, cursor - 1)
            elif key_code == curses.KEY_RIGHT:
                cursor = min(len(buffer), cursor + 1)
            elif key_code in (curses.KEY_HOME, CTRL_A):
                cursor = 0
            elif key_code in (curses.KEY_END, CTRL_E):
                cursor = len(buffer)
            elif key_code == 21:  # Ctrl+U: 行頭まで削除
                buffer = buffer[cursor:]
                cursor = 0
                reset_completion()
            elif key_code == CTRL_K:  # カーソル以降を削除
                buffer = buffer[:cursor]
                reset_completion()
            elif key_code == CTRL_W:  # 単語削除
                start = word_left_index(buffer, cursor)
                buffer = buffer[:start] + buffer[cursor:]
                cursor = start
                reset_completion()
            elif key_code == CTRL_V:  # 貼り付け
                clip = self._get_system_clipboard()
                if clip:
                    text = self._sanitize_single_line(clip)
                    buffer = buffer[:cursor] + text + buffer[cursor:]
                    cursor += len(text)
                    reset_completion()
            elif char_input:
                buffer = buffer[:cursor] + char_input + buffer[cursor:]
                cursor += 1
                reset_completion()
            else:
                action = self._special_key_action(key_code)
                if action in ("ctrl_left", "alt_left"):
                    cursor = word_left_index(buffer, cursor)
                elif action in ("ctrl_right", "alt_right"):
                    cursor = word_right_index(buffer, cursor)
                elif action == "shift_left":
                    cursor = max(0, cursor - 1)
                elif action == "shift_right":
                    cursor = min(len(buffer), cursor + 1)
                elif action in ("ctrl_home", "shift_home", "alt_home",
                                "ctrl_shift_home", "home"):
                    cursor = 0
                elif action in ("ctrl_end", "shift_end", "alt_end",
                                "ctrl_shift_end", "end"):
                    cursor = len(buffer)
                elif action == "ctrl_delete":
                    end = word_right_index(buffer, cursor)
                    buffer = buffer[:cursor] + buffer[end:]
                    reset_completion()

    def _prompt_for_confirmation(self, prompt_msg):
        """Displays a confirmation prompt and waits for 'y' or 'n'.

        ペースト内容やリサイズで誤って確定/キャンセルしないよう、
        ブラケットペーストは消費して捨て、待ち続ける。
        戻り値: y=True / n=False / Esc・Ctrl+C=None (キャンセル)。
        キャンセルを「n」と区別したい呼び出し側は None を見ること
        (単に `if not ...` で受ける側は従来どおり中止になる)。
        """
        # LSP応答のような非同期イベントから呼ばれると、メイン
        # ループの読み取りタイムアウト (100ms) が残っている
        # ことがある。そのまま読むと無入力で即キャンセルに
        # なるので、ブロッキング読みに切り替える
        try:
            self.stdscr.timeout(-1)
        except (curses.error, AttributeError):
            pass
        while True:
            self.set_status(prompt_msg, timeout=None)
            self.draw_ui()
            self.stdscr.refresh()
            try:
                ch = self._get_wch()
            except curses.error:
                # タイムアウト等はキャンセルではない。待ち続ける
                continue
            except KeyboardInterrupt:
                self.set_status("")
                return None
            if isinstance(ch, str) and len(ch) == 1:
                if ch in ("y", "Y"):
                    self.set_status("")
                    return True
                if ch in ("n", "N"):
                    self.set_status("")
                    return False
                if ch == "\x03":
                    self.set_status("")
                    return None
                if ch == "\x1b":
                    kind, _value = self._read_escape_sequence()
                    if kind == "esc":
                        self.set_status("")
                        return None
                    continue
            elif ch == KEY_ESC or ch == CTRL_C:
                kind, _value = self._read_escape_sequence() \
                    if ch == KEY_ESC else ("esc", None)
                if kind == "esc":
                    self.set_status("")
                    return None
            # その他のキー (リサイズ含む) は待ち続ける

    def _get_git_branch(self, filename=None):
        """ファイルの属するリポジトリのブランチ名を取得する。

        引数なしの場合は現在のタブのファイル基準。ファイルがなければ
        カレントディレクトリ基準。疑似ファイル (blame:// 等) は
        実パス部分で判定する。結果はディレクトリ単位でキャッシュする。
        """
        if filename is None:
            filename = getattr(self, "filename", None) \
                if getattr(self, "tabs", None) else None
        directory = os.getcwd()
        if filename:
            path = filename
            if "://" in path:
                path = path.split("://", 1)[1]
            if path:
                directory = os.path.dirname(os.path.abspath(path))
        cache = getattr(self, "_git_branch_cache", None)
        if cache is None:
            cache = self._git_branch_cache = {}
        if directory in cache:
            return cache[directory]
        branch = None
        try:
            result = subprocess.run(
                ['git', 'rev-parse', '--abbrev-ref', 'HEAD'],
                capture_output=True, text=True, check=True,
                cwd=directory, timeout=5)
            branch = result.stdout.strip() or None
            if branch == "HEAD":
                # detached HEAD では短縮ハッシュを表示する
                result = subprocess.run(
                    ['git', 'rev-parse', '--short', 'HEAD'],
                    capture_output=True, text=True, check=True,
                    cwd=directory, timeout=5)
                branch = result.stdout.strip() or branch
        except (subprocess.CalledProcessError, FileNotFoundError,
                subprocess.TimeoutExpired, OSError):
            branch = None
        cache[directory] = branch
        return branch

    def _refresh_git_branch(self, force=False):
        """表示中のファイル基準でブランチ表示を更新する。"""
        if force:
            # タブ切替時は外部でのブランチ変更も拾う
            cache = getattr(self, "_git_branch_cache", None)
            if cache is not None:
                cache.clear()
        try:
            self.git_branch = self._get_git_branch()
        except Exception:
            pass
        return getattr(self, "git_branch", None)

    def _get_diff(self):
        """
        Generates a diff between the current buffer and the last saved state.
        For git-tracked files, it diffs against HEAD.
        For other files, it diffs against the version on disk.
        For new files, it diffs against an empty state.
        """
        original_lines = []
        is_git_tracked = False

        # 1. Determine if the file is tracked by Git
        if self.filename and "://" not in self.filename and os.path.exists(self.filename):
            try:
                # Check if the file is known to git
                subprocess.run(
                    ['git', 'ls-files', '--error-unmatch', self.filename],
                    stdout=subprocess.DEVNULL, text=True, check=True, stderr=subprocess.DEVNULL
                )
                is_git_tracked = True
            except (subprocess.CalledProcessError, FileNotFoundError):
                is_git_tracked = False
        
        # 2. Get the original content
        if is_git_tracked:
            try:
                # Fetch content from HEAD
                result = subprocess.run(
                    ['git', 'show', f"HEAD:{self.filename}"],
                    capture_output=True, text=True
                )
                # git show can fail for new files that are added but not committed
                if result.returncode == 0:
                    original_lines = result.stdout.splitlines()
                else: # Fallback for added, uncommitted files
                    is_git_tracked = False 
            except (FileNotFoundError):
                 is_git_tracked = False # Git not found
        
        # Fallback for non-git files or git errors
        if not is_git_tracked:
            if self.filename and os.path.exists(self.filename):
                try:
                    with open(self.filename, 'r', encoding='utf-8') as f:
                        original_lines = f.read().splitlines()
                except (OSError, UnicodeDecodeError):
                    return ["Error: Could not read original file from disk."]
            else:
                # This is a new, unsaved buffer. Original is empty.
                original_lines = []

        # 3. Get current buffer content
        current_lines = self.buffer.get_content()

        # 4. Generate the diff
        diff = list(difflib.unified_diff(
            original_lines,
            current_lines,
            fromfile=f"a/{self.filename or 'untitled'}",
            tofile=f"b/{self.filename or 'untitled'}",
            lineterm='' # Avoid adding extra newlines
        ))

        if not diff:
            return ["No changes."]
        
        return diff

    def show_diff(self, *args):
        """Show the git diff for the current file in a new tab."""
        if args:
            self.set_status("Usage: diff", timeout=3)
            return
        diff_lines = self._get_diff()

        diff_tab_name = f"diff://{os.path.basename(self.filename) if self.filename else 'untitled'}"

        # Check if a diff tab for this file already exists
        for i, tab in enumerate(self.tabs):
            if tab.filename == diff_tab_name:
                self._activate_tab(i)
                # Optionally refresh content
                tab.buffer = Buffer(diff_lines)
                tab.final_newline = False
                tab.modified = False
                tab.mark_saved()
                self._invalidate_transient_state(tab)
                return

        new_tab = EditorTab(Buffer(diff_lines), diff_tab_name, self.syntax_rules["diff"], None)
        new_tab.read_only = True

        self.tabs.append(new_tab)
        self._activate_tab(len(self.tabs) - 1)

    def _get_context_for_ai(self):
        """AIコマンド用のコンテキスト（選択範囲）を取得"""
        sel = self.get_selection_range()
        if sel:
            start, end = sel
            lines = []
            if start[0] == end[0]:
                lines.append(self.buffer.lines[start[0]][start[1]:end[1]])
            else:
                lines.append(self.buffer.lines[start[0]][start[1]:])
                for i in range(start[0] + 1, end[0]):
                    lines.append(self.buffer.lines[i])
                lines.append(self.buffer.lines[end[0]][:end[1]])
            return "\n".join(lines)
        return ""

    def _get_ai_api_key(self, provider):
        """AI APIキーを取得する。文字列でない値は未設定として扱う。"""
        config = self.ai_api_config if isinstance(self.ai_api_config, dict) else {}
        api_key = config.get(f"{provider}_api_key")
        if isinstance(api_key, str) and api_key.strip():
            return api_key.strip()
        return None

    def _get_ai_model(self, provider):
        """AIモデル名を取得する。ai_api.jsonの<provider>_modelで上書き可能。"""
        config = self.ai_api_config if isinstance(self.ai_api_config, dict) else {}
        model = config.get(f"{provider}_model")
        if isinstance(model, str) and model.strip():
            return model.strip()
        return DEFAULT_AI_MODELS[provider]

    def _build_ai_prompt(self, label, args):
        """コマンド引数または入力プロンプトから、選択範囲付きプロンプトを作る。"""
        prompt = " ".join(args).strip()
        if not prompt:
            prompt = self._prompt_for_input(f"{label} Prompt: ")
        if not prompt:
            return None
        context = self._get_context_for_ai()
        if context:
            prompt += f"\n\nContext:\n{context}"
        return prompt

    def _format_ai_http_error(self, label, error):
        """HTTPエラーレスポンスから、APIが返したメッセージを取り出す。"""
        detail = ""
        try:
            body = error.read().decode('utf-8', errors='replace')
            payload = json.loads(body)
            api_error = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(api_error, dict):
                detail = api_error.get("message") or api_error.get("status") or ""
            elif isinstance(api_error, str):
                detail = api_error
        except Exception:
            detail = ""
        if not detail:
            detail = str(error)
        return f"{label} API Error: {detail[:200]}"

    def _show_ai_result(self, title, content):
        """AIの結果を新しいタブで表示"""
        lines = content.splitlines() if content else ["No response."]
        ai_tab_name = f"ai://{title}"
        new_tab = EditorTab(Buffer(lines), ai_tab_name, self.syntax_rules.get(".txt"), None)
        new_tab.read_only = True
        self.tabs.append(new_tab)
        self._activate_tab(len(self.tabs) - 1)

    def _command_gemini(self, *args):
        """'gemini'コマンド: Gemini APIを呼び出す"""
        api_key = self._get_ai_api_key("gemini")
        if not api_key:
            self.set_status("Error: gemini_api_key not found in .caffee_setting/ai_api.json", timeout=5)
            return

        prompt = self._build_ai_prompt("Gemini", args)
        if not prompt:
            return

        self.set_status("Thinking (Gemini)...", timeout=10)
        self.redraw_screen()

        model = self._get_ai_model("gemini")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        data = json.dumps({
            "contents": [{"parts": [{"text": prompt}]}]
        }).encode('utf-8')
        req = urllib.request.Request(url, data=data, headers={
            'Content-Type': 'application/json',
            'x-goog-api-key': api_key,
        })
        
        max_retries = 3
        backoff_time = 5

        for attempt in range(max_retries):
            try:
                with urllib.request.urlopen(req, timeout=15) as response:
                    result = json.loads(response.read().decode('utf-8'))
                    
                candidates = result.get("candidates") or []
                parts = []
                if candidates and isinstance(candidates[0], dict):
                    parts = (candidates[0].get("content") or {}).get("parts") or []
                text = "".join(
                    part.get("text", "") for part in parts if isinstance(part, dict)
                )
                self._show_ai_result("Gemini", text)
                self.set_status("Gemini response received.", timeout=3)
                return
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    if attempt < max_retries - 1:
                        self.set_status(f"Gemini API: Rate limit hit, retrying in {backoff_time}s...", timeout=backoff_time)
                        self.redraw_screen()
                        time.sleep(backoff_time)
                        backoff_time *= 2
                    else:
                        self.set_status("Gemini API Error: Rate limit exceeded (429 Too Many Requests). Please try again later.", timeout=5)
                else:
                    self.set_status(self._format_ai_http_error("Gemini", e), timeout=5)
                    return
            except Exception as e:
                self.set_status(f"Gemini API Error: {e}", timeout=5)
                return

    def _command_openai(self, *args):
        """'openai'コマンド: OpenAI APIを呼び出す"""
        api_key = self._get_ai_api_key("openai")
        if not api_key:
            self.set_status("Error: openai_api_key not found in .caffee_setting/ai_api.json", timeout=5)
            return

        prompt = self._build_ai_prompt("OpenAI", args)
        if not prompt:
            return

        self.set_status("Thinking (OpenAI)...", timeout=10)
        self.redraw_screen()

        try:
            url = "https://api.openai.com/v1/chat/completions"
            data = json.dumps({
                "model": self._get_ai_model("openai"),
                "messages": [{"role": "user", "content": prompt}]
            }).encode('utf-8')
            req = urllib.request.Request(url, data=data, headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {api_key}'
            })
            
            with urllib.request.urlopen(req, timeout=15) as response:
                result = json.loads(response.read().decode('utf-8'))
                
            choices = result.get("choices") or []
            text = ""
            if choices and isinstance(choices[0], dict):
                text = (choices[0].get("message") or {}).get("content") or ""
            self._show_ai_result("OpenAI", text)
            self.set_status("OpenAI response received.", timeout=3)
        except urllib.error.HTTPError as e:
            self.set_status(self._format_ai_http_error("OpenAI", e), timeout=5)
        except Exception as e:
            self.set_status(f"OpenAI API Error: {e}", timeout=5)

    def _command_claude(self, *args):
        """'claude'コマンド: Anthropic APIを呼び出す"""
        api_key = self._get_ai_api_key("claude")
        if not api_key:
            self.set_status("Error: claude_api_key not found in .caffee_setting/ai_api.json", timeout=5)
            return

        prompt = self._build_ai_prompt("Claude", args)
        if not prompt:
            return

        self.set_status("Thinking (Claude)...", timeout=10)
        self.redraw_screen()

        try:
            url = "https://api.anthropic.com/v1/messages"
            data = json.dumps({
                "model": self._get_ai_model("claude"),
                "max_tokens": 1024,
                "messages": [{"role": "user", "content": prompt}]
            }).encode('utf-8')
            req = urllib.request.Request(url, data=data, headers={
                'Content-Type': 'application/json',
                'x-api-key': api_key,
                'anthropic-version': '2023-06-01'
            })
            
            with urllib.request.urlopen(req, timeout=15) as response:
                result = json.loads(response.read().decode('utf-8'))
                
            blocks = result.get("content") or []
            text = "".join(
                block.get("text", "")
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )
            self._show_ai_result("Claude", text)
            self.set_status("Claude response received.", timeout=3)
        except urllib.error.HTTPError as e:
            self.set_status(self._format_ai_http_error("Claude", e), timeout=5)
        except Exception as e:
            self.set_status(f"Claude API Error: {e}", timeout=5)

    def _command_csv(self, *args):
        """'csv' command: Show a table preview of the current CSV buffer."""
        if self._reject_extra_args(args, "csv"):
            return
        content = "\n".join(self.buffer.lines)
        table_lines = format_csv_to_table(content)
        
        csv_tab_name = f"csv://{os.path.basename(self.filename) if self.filename else 'untitled'}"
        
        # すでにプレビュータブが開いているか確認
        for i, tab in enumerate(self.tabs):
            if tab.filename == csv_tab_name:
                self._activate_tab(i)
                tab.buffer = Buffer(table_lines)
                tab.final_newline = False
                tab.modified = False
                tab.mark_saved()
                self._invalidate_transient_state(tab)
                self.set_status("CSV preview updated.", timeout=2)
                return

        # 新しいタブを作成
        new_tab = EditorTab(Buffer(table_lines), csv_tab_name, self.syntax_rules.get("csv_preview"), None)
        new_tab.read_only = True
        
        self.tabs.append(new_tab)
        self._activate_tab(len(self.tabs) - 1)
        self.set_status("CSV preview opened.", timeout=2)

    def _get_git_file_status(self, filepath):
        """Get the git status for a specific file (ファイル基準)."""
        if not filepath or "://" in filepath:
            return None

        abs_path = os.path.abspath(filepath)
        if not os.path.exists(abs_path):
            return 'A'

        repo_dir = os.path.dirname(abs_path)

        try:
            subprocess.run(
                ['git', 'ls-files', '--error-unmatch', abs_path],
                stdout=subprocess.DEVNULL, text=True, cwd=repo_dir, check=True, stderr=subprocess.DEVNULL
            )
            diff_proc = subprocess.run(
                ['git', 'diff-index', '--quiet', 'HEAD', '--', abs_path],
                cwd=repo_dir
            )
            return 'M' if diff_proc.returncode == 1 else None
        except FileNotFoundError:
            return None
        except subprocess.CalledProcessError:
            # リポジトリ外のファイルまで 'A' にしない
            try:
                subprocess.run(
                    ['git', 'rev-parse', '--is-inside-work-tree'],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    cwd=repo_dir, check=True)
            except (subprocess.CalledProcessError, FileNotFoundError):
                return None
            return 'A'

    def _update_tab_git_status(self, tab):
        """Update the git status for a specific tab."""
        tab.git_status = self._get_git_file_status(tab.filename)

    def _update_tabs_git_status(self, tabs):
        """複数タブの git 状態をディレクトリ単位で一括更新する。

        :openall でファイルごとに git を何回も起動しないためのもの。
        ディレクトリごとに rev-parse + status --porcelain の2回だけ。
        """
        by_dir = {}
        for tab in tabs:
            if not tab.filename or "://" in tab.filename:
                tab.git_status = None
                continue
            if not os.path.exists(tab.filename):
                tab.git_status = 'A'
                continue
            directory = os.path.dirname(os.path.abspath(tab.filename))
            by_dir.setdefault(directory, []).append(tab)
        for directory, dir_tabs in by_dir.items():
            status_by_path = {}
            in_repo = False
            try:
                top = subprocess.run(
                    ['git', 'rev-parse', '--show-toplevel'],
                    capture_output=True, text=True, cwd=directory,
                    timeout=5)
                if top.returncode == 0 and top.stdout.strip():
                    in_repo = True
                    root = top.stdout.strip()
                    rel_dir = os.path.relpath(directory, root)
                    proc = subprocess.run(
                        ['git', 'status', '--porcelain', '-z',
                         '--untracked-files=all', '--', rel_dir],
                        capture_output=True, cwd=root, timeout=10)
                    if proc.returncode == 0:
                        entries = proc.stdout.decode(
                            "utf-8", "surrogateescape").split("\0")
                        i = 0
                        while i < len(entries):
                            entry = entries[i]
                            i += 1
                            if len(entry) < 4:
                                continue
                            code, rel = entry[:2], entry[3:]
                            if code[0] in "RC" and i < len(entries):
                                i += 1  # rename/copy の旧パスを読み飛ばす
                            path = canonical_path(os.path.join(root, rel))
                            status_by_path[path] = (
                                'A' if code == "??" else 'M')
            except (OSError, subprocess.TimeoutExpired):
                in_repo = False
            for tab in dir_tabs:
                if not in_repo:
                    tab.git_status = None
                else:
                    tab.git_status = status_by_path.get(
                        canonical_path(tab.filename))

    def _process_vim_input(self, key_code, char_input):
        """vimモードのキー入力を処理する"""
        if self.vim_state == 'normal':
            # normal モードでも終了・保存・Undo 等の手段を残す
            if key_code == CTRL_X:
                if self.close_current_tab():
                    self.should_exit = True
                return
            if key_code == CTRL_O:
                self.save_file(); return
            if key_code == CTRL_Z:
                self.undo(); return
            if key_code == CTRL_R:
                self.redo(); return
            if key_code == CTRL_P or char_input == ':':
                self.enter_command_mode(); return
            if key_code == CTRL_L:
                self.next_tab(); return
            if key_code == CTRL_W:
                # normal モードでも検索は開ける (置換可否はタブ次第)
                self._open_search(); return
            # Handle 'yy' command
            if self.vim_last_key == 'y' and char_input == 'y':
                line_content = self.buffer.lines[self.cursor_y]
                self._update_clipboard([line_content], is_line=True)
                self.set_status("Yanked 1 line", timeout=2)
                self.vim_last_key = None
                return
            # Handle 'dd' command
            if self.vim_last_key == 'd' and char_input == 'd':
                if self.current_tab.read_only:
                    self.set_status("This is a read-only buffer.", timeout=2)
                    self.vim_last_key = None
                    return
                line_content = self.buffer.lines[self.cursor_y]
                self._update_clipboard([line_content], is_line=True)
                self.delete_line()
                self.vim_last_key = None
                return

            # 矢印・単語移動・Shift選択・Deleteは normal でも使える
            if key_code in (curses.KEY_LEFT, curses.KEY_RIGHT,
                            curses.KEY_UP, curses.KEY_DOWN,
                            curses.KEY_HOME, curses.KEY_END,
                            curses.KEY_PPAGE, curses.KEY_NPAGE):
                action = {curses.KEY_LEFT: "left",
                          curses.KEY_RIGHT: "right",
                          curses.KEY_UP: "up",
                          curses.KEY_DOWN: "down",
                          curses.KEY_HOME: "home",
                          curses.KEY_END: "end",
                          curses.KEY_PPAGE: "page_up",
                          curses.KEY_NPAGE: "page_down"}[key_code]
                self.vim_last_key = None
                self._handle_editor_key_action(action)
                return
            special = self._special_key_action(key_code)
            if special:
                self.vim_last_key = None
                if special not in ("alt_up", "alt_down",
                                   "alt_shift_up", "alt_shift_down"):
                    self._handle_editor_key_action(special)
                return

            # Reset sequence if another key is pressed
            self.vim_last_key = None

            if char_input == 'h':
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y, self.cursor_x - 1, update_desired_x=True)
            elif char_input == 'j':
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y + 1, self.desired_x,
                                     x_is_display_column=True)
            elif char_input == 'k':
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y - 1, self.desired_x,
                                     x_is_display_column=True)
            elif char_input == 'l':
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y, self.cursor_x + 1, update_desired_x=True)
            elif char_input == 'i':
                self.vim_state = 'insert'
            elif char_input == 'd':
                self.vim_last_key = 'd' # Start of a sequence
            elif char_input == 'y':
                self.vim_last_key = 'y'
            elif char_input == 'x':
                if self.current_tab.read_only:
                    self.set_status("This is a read-only buffer.", timeout=2)
                elif self.buffer.lines:
                    self.save_history()
                    line = self.buffer.lines[self.cursor_y]
                    if line and self.cursor_x < len(line):
                        char = line[self.cursor_x]
                        self._update_clipboard([char], is_line=False)
                        self.buffer.lines[self.cursor_y] = line[:self.cursor_x] + line[self.cursor_x+1:]
                        self.modified = True
            elif char_input == 'p' or char_input == 'P':
                if self.current_tab.read_only:
                    self.set_status("This is a read-only buffer.", timeout=2)
                    return
                # システムクリップボードとの同期
                self._sync_from_system_clipboard()

                if self.clipboard:
                    self.save_history()
                    if self.vim_clipboard_type == 'line':
                        # 行単位の貼り付け
                        content_to_insert = self.clipboard[:-1] if self.clipboard and self.clipboard[-1] == '' else self.clipboard
                        insert_y = self.cursor_y + 1 if char_input == 'p' else self.cursor_y
                        self.buffer.lines[insert_y:insert_y] = content_to_insert
                        self.move_cursor(insert_y, 0, update_desired_x=True)
                    else:
                        if char_input == 'p':
                            # charwise p: pastes after cursor
                            line = self.buffer.lines[self.cursor_y]
                            if self.cursor_x < len(line):
                                self.move_cursor(self.cursor_y, self.cursor_x + 1)
                        self.perform_paste()
                    self.modified = True

    def _process_explorer_input(self, key_code, char_input):
        """Handles key presses when the file explorer is active."""
        cmd_key = key_code
        if cmd_key == -1 and char_input:
            try:
                cmd_key = ord(char_input)
            except TypeError:
                return

        if cmd_key == curses.KEY_UP:
            self.explorer.navigate(-1)
        elif cmd_key == curses.KEY_DOWN:
            self.explorer.navigate(1)
        elif cmd_key == curses.KEY_PPAGE:
            self.explorer.navigate_page(-1)
        elif cmd_key == curses.KEY_NPAGE:
            self.explorer.navigate_page(1)
        elif cmd_key == curses.KEY_HOME:
            self.explorer.navigate_home()
        elif cmd_key == curses.KEY_END:
            self.explorer.navigate_end()
        elif cmd_key in (curses.KEY_LEFT, curses.KEY_BACKSPACE,
                         KEY_BACKSPACE, KEY_BACKSPACE2) \
                or char_input == '-':
            # 親ディレクトリへ戻る (Backspace / ← / -)
            if not self.explorer.go_parent():
                self.set_status("Already at the root directory.",
                                timeout=2)
        elif cmd_key in (KEY_ENTER, KEY_RETURN):
            res = self.explorer.enter()
            if res:
                # 現在タブを上書きせず、新規タブ (または既存タブ切替) で開く
                if self._command_open(res):
                    self.active_pane = 'editor'
        elif cmd_key == ord('s'):
            msg = self.explorer.cycle_sort_mode()
            self.set_status(msg, timeout=2)
        elif cmd_key == ord('o'):
            msg = self.explorer.toggle_sort_order()
            self.set_status(msg, timeout=2)
        elif cmd_key == ord('h'):
            msg = self.explorer.toggle_hidden()
            self.set_status(msg, timeout=2)
        elif cmd_key == ord('/'):
            query = self._prompt_for_input(f"Search in {os.path.basename(self.explorer.current_path)}/: ", self.explorer.search_query)
            # Esc/Ctrl+C (None) はキャンセル: 既存フィルターを残す。
            # 空文字で Enter した時だけ絞り込みを解除する。
            if query is not None:
                self.explorer.set_search_query(query)
        elif cmd_key == ord('a'):
            msg = self.explorer.prompt_for_creation()
            if msg: self.set_status(msg, timeout=3)
        elif cmd_key == ord('d'):
            msg = self.explorer.delete_selected()
            if msg: self.set_status(msg, timeout=3)
        elif cmd_key == ord('r'):
            msg = self.explorer.rename_selected()
            if msg: self.set_status(msg, timeout=3)
        elif cmd_key == ord('i'):
            self.explorer.show_details = not self.explorer.show_details
            self.config["explorer_show_details"] = \
                self.explorer.show_details
            self.set_status(f"Show Details: {self.explorer.show_details}", timeout=2)
        elif cmd_key == ord('A'):
            # 選択中のディレクトリ内 (ファイル選択時は表示中) を全部タブで開く。
            # ".." 選択時は対象が曖昧なので開かず、除外ディレクトリ
            # (.git 等) や symlink ディレクトリも _open_all_in_directory
            # 側で拒否する。絞り込み中は表示中のファイルだけを開く。
            target = self.explorer.current_path
            only_files = None
            item = None
            if self.explorer.files and \
                    0 <= self.explorer.selected_index < len(
                        self.explorer.files):
                item = self.explorer.files[self.explorer.selected_index]
            if item is not None and item["name"] == "..":
                self.set_status(
                    "Select a directory (or a file in it) for OpenAll.",
                    timeout=3)
            else:
                if item is not None and item["is_dir"]:
                    target = os.path.join(target, item["name"])
                elif self.explorer.search_query:
                    only_files = [
                        os.path.join(self.explorer.current_path,
                                     entry["name"])
                        for entry in self.explorer.files
                        if entry["name"] != ".." and not entry["is_dir"]]
                if self._open_all_in_directory(
                        target, only_files=only_files):
                    self.active_pane = 'editor'
        elif cmd_key == KEY_ESC:
            self.active_pane = 'editor'

    def _record_search_history(self, query=None, regex=None,
                               case_sensitive=None, whole_word=None):
        """検索語を履歴に記録する。不正な正規表現は記録しない。

        query 省略時は現在のタブの検索語とトグルを使う。
        前後の空白は検索語の一部として保持する。
        """
        current = query is None
        if current:
            query = self.search_query
            regex = self.search_regex
            case_sensitive = self.search_case_sensitive
            whole_word = self.search_whole_word
            self._search_history_idx = None
            self.current_tab.search_history_anchor = None
        if not query:
            return False
        _pattern, error = compile_search_pattern(
            query, bool(regex), case_sensitive=bool(case_sensitive),
            whole_word=bool(whole_word))
        if error:
            return False
        entries, saved = add_search_history_entry(
            self._search_history_path, query, regex=regex,
            case_sensitive=case_sensitive, whole_word=whole_word,
            return_status=True)
        if not saved:
            self._queue_notice(
                "Could not save search history "
                f"({self._search_history_path}); "
                "it will not persist.")
        self._search_history = [e["query"] for e in entries]
        self._search_history_meta = entries
        return True

    def _no_match_message(self, tab, base):
        """マッチなし表示。長行を飛ばした場合はその旨を付ける。"""
        skipped = getattr(tab, "search_skipped_lines", 0)
        if skipped:
            return (f"{base} in searched lines "
                    f"({skipped} long line(s) skipped).")
        if getattr(tab, "search_timed_out", False):
            return f"{base} (search timed out; partial results)."
        return f"{base}."

    def _jump_to_match(self, direction):
        """次/前のマッチへジャンプする（回り込み）。

        バッファ編集で結果が古くなっていたら、古い位置へ飛ばずに
        再検索してから現在位置基準でジャンプする。
        """
        tab = self.current_tab
        if self._search_results_stale(tab):
            if not self.search_query:
                self._clear_search_results(tab)
                self.set_status("No matches.", timeout=2)
                return
            results, _truncated, error = self._find_all_matches(
                jump_to_first=False, quiet=True)
            if error or not results:
                self.set_status(
                    self._no_match_message(tab, "No matches"),
                    timeout=3)
                return
            tab.active_search_idx = nearest_match_index(
                results, self.cursor_y, self.cursor_x,
                direction=direction, strict=True)
        elif not tab.search_results:
            self.set_status(
                self._no_match_message(tab, "No matches"), timeout=3)
            return
        else:
            tab.active_search_idx = next_match_index(
                tab.active_search_idx, len(tab.search_results), direction)
        y, x, _ = tab.search_results[tab.active_search_idx]
        tab.search_jumped = True
        self.move_cursor_to(y, x)
        suffix = "+" if tab.search_truncated else ""
        self.set_status(
            f"Match {tab.active_search_idx + 1}/"
            f"{len(tab.search_results)}{suffix}",
            timeout=3)

    def _search_history_move(self, direction):
        """検索履歴を辿る。direction=-1 が古い方、+1 が新しい方。

        ナビゲーション状態はタブ単位なので、別タブの入力中クエリを
        書き換えることはない。位置はインデックスだけでなく履歴
        エントリ自体 (アンカー) でも保持するので、別タブや :grep が
        履歴を並び替えても、次に辿るエントリがずれない。
        """
        if not self._search_history:
            self.set_status("No search history.", timeout=2)
            return
        meta = getattr(self, "_search_history_meta", []) or []
        entries = []
        for i, query in enumerate(self._search_history):
            entry = normalize_search_history_entry(
                meta[i]) if i < len(meta) else None
            entries.append(entry or normalize_search_history_entry(query))
        tab = self.current_tab
        if self._search_history_idx is None:
            if direction > 0:
                return
            self._search_history_draft = self.search_query
            tab.search_history_draft_toggles = (
                self.search_regex, self.search_case_sensitive,
                self.search_whole_word)
            self._search_history_idx = 0
        else:
            anchor = getattr(tab, "search_history_anchor", None)
            if anchor is not None:
                anchor_key = search_history_entry_key(anchor)
                for i, entry in enumerate(entries):
                    if search_history_entry_key(entry) == anchor_key:
                        self._search_history_idx = i
                        break
            self._search_history_idx -= direction
            if self._search_history_idx < 0:
                # 最新より新しい側へ戻ったら入力中だったクエリと
                # トグルを復元する
                self._search_history_idx = None
                tab.search_history_anchor = None
                self.search_query = self._search_history_draft
                draft_toggles = getattr(
                    tab, "search_history_draft_toggles", None)
                if draft_toggles:
                    (self.search_regex, self.search_case_sensitive,
                     self.search_whole_word) = draft_toggles
                tab.search_cursor = len(self.search_query)
                self._live_research()
                return
            if self._search_history_idx >= len(entries):
                self._search_history_idx = len(entries) - 1
        entry = entries[self._search_history_idx]
        tab.search_history_anchor = dict(entry) if entry else None
        self.search_query = entry["query"] if entry else \
            self._search_history[self._search_history_idx]
        # 記録時のトグル (regex/case/word) も一緒に復元する
        if entry:
            if entry["regex"] is not None:
                self.search_regex = entry["regex"]
            if entry["case_sensitive"] is not None:
                self.search_case_sensitive = entry["case_sensitive"]
            if entry["whole_word"] is not None:
                self.search_whole_word = entry["whole_word"]
        tab.search_cursor = len(self.search_query)
        self._live_research()

    def _close_search(self):
        """検索UIを閉じる。履歴に記録し、設定次第でハイライトを残す。"""
        self._record_search_history()
        self.search_mode = False
        self.current_tab.search_jumped = False
        if not self.config.get("keep_search_highlight", False):
            self._clear_search_results()

    def _search_field_state(self):
        """フォーカス中欄の (テキスト, カーソル) を返す。"""
        tab = self.current_tab
        if self.search_input_focused == "search":
            text = self.search_query
            cursor = getattr(tab, "search_cursor", len(text))
        else:
            text = self.replace_query
            cursor = getattr(tab, "replace_cursor", len(text))
        return text, max(0, min(cursor, len(text)))

    def _set_search_field(self, text, cursor):
        tab = self.current_tab
        cursor = max(0, min(cursor, len(text)))
        if self.search_input_focused == "search":
            self.search_query = text
            tab.search_cursor = cursor
            self._search_history_idx = None
            self._live_research()
        else:
            self.replace_query = text
            tab.replace_cursor = cursor

    def _search_alt_key(self, char):
        """検索/置換欄での Alt+b/f/Backspace/d。"""
        text, cursor = self._search_field_state()
        if char == "b":
            if self.search_input_focused == "search":
                self.current_tab.search_cursor = \
                    word_left_index(text, cursor)
            else:
                self.current_tab.replace_cursor = \
                    word_left_index(text, cursor)
        elif char == "f":
            if self.search_input_focused == "search":
                self.current_tab.search_cursor = \
                    word_right_index(text, cursor)
            else:
                self.current_tab.replace_cursor = \
                    word_right_index(text, cursor)
        elif char == "backspace":
            start = word_left_index(text, cursor)
            self._set_search_field(text[:start] + text[cursor:], start)
        elif char == "d":
            end = word_right_index(text, cursor)
            self._set_search_field(text[:cursor] + text[end:], cursor)
        # その他の Alt+文字は消費して捨てる

    def _search_key_action(self, action):
        """検索/置換欄での特殊キー操作 (カーソル移動・Delete等)。"""
        text, cursor = self._search_field_state()
        tab = self.current_tab
        cursor_attr = "search_cursor" \
            if self.search_input_focused == "search" else "replace_cursor"
        if action in ("left", "shift_left"):
            setattr(tab, cursor_attr, max(0, cursor - 1))
        elif action in ("right", "shift_right"):
            setattr(tab, cursor_attr, min(len(text), cursor + 1))
        elif action in ("ctrl_left", "alt_left"):
            setattr(tab, cursor_attr, word_left_index(text, cursor))
        elif action in ("ctrl_right", "alt_right"):
            setattr(tab, cursor_attr, word_right_index(text, cursor))
        elif action in ("home", "ctrl_home", "shift_home",
                        "alt_home", "ctrl_shift_home"):
            setattr(tab, cursor_attr, 0)
        elif action in ("end", "ctrl_end", "shift_end",
                        "alt_end", "ctrl_shift_end"):
            setattr(tab, cursor_attr, len(text))
        elif action == "delete":
            if cursor < len(text):
                self._set_search_field(
                    text[:cursor] + text[cursor + 1:], cursor)
        elif action in ("ctrl_delete", "alt_delete"):
            end = word_right_index(text, cursor)
            self._set_search_field(text[:cursor] + text[end:], cursor)
        elif action == "up" and self.search_input_focused == "search":
            self._search_history_move(-1)
        elif action == "down" and self.search_input_focused == "search":
            self._search_history_move(1)
        elif action == "shift_tab":
            self.search_input_focused = "replace" \
                if self.search_input_focused == "search" else "search"

    def _process_search_input(self, key_code, char_input):
        """Handles key presses when the search UI is active.

        Enter/Ctrl+N: 次のマッチ、Ctrl+P: 前のマッチ（回り込み）。
        ↑/↓: 検索履歴。Tab: 検索/置換フィールド切替。
        Ctrl+R: 正規表現、Ctrl+S: 大文字小文字区別、Ctrl+W: 単語単位。
        ←/→/Home/End/Delete、Ctrl+←/→、Alt+b/f/BS: 欄内カーソル編集。
        置換フィールドで Enter: 1件置換して次へ。Ctrl+A: 確認付き一括置換。
        Esc: 閉じる（keep_search_highlight 設定でハイライト保持）。
        上記以外のキー (Ctrl+F/L 等のグローバルショートカット含む) は
        ここで吸収し、エディタ側へ漏らさない。
        """
        if key_code == CTRL_R:
            self.search_regex = not self.search_regex
            self.set_status(f"Regex search {'on' if self.search_regex else 'off'}", timeout=2)
            if self.search_query:
                self._live_research()
        elif key_code == CTRL_S:
            self.search_case_sensitive = not self.search_case_sensitive
            self.set_status(
                f"Case sensitive {'on' if self.search_case_sensitive else 'off'}",
                timeout=2)
            if self.search_query:
                self._live_research()
        elif key_code == CTRL_W:
            self.search_whole_word = not self.search_whole_word
            self.set_status(
                f"Whole word {'on' if self.search_whole_word else 'off'}",
                timeout=2)
            if self.search_query:
                self._live_research()
        elif key_code == CTRL_N or (
                self.search_input_focused == "search"
                and key_code in (KEY_ENTER, KEY_RETURN)):
            self._record_search_history()
            self._jump_to_match(1)
        elif key_code == CTRL_P:
            self._record_search_history()
            self._jump_to_match(-1)
        elif key_code in (KEY_ENTER, KEY_RETURN) and self.search_input_focused == "replace":
            # 1件ずつ確認しながら置換（置換後に次のマッチへ進む）
            self._record_search_history()
            self._replace_current()
        elif key_code == CTRL_A:  # Ctrl+A for Replace All (確認付き)
            self._replace_all()
        elif key_code == CTRL_U:  # 行頭まで削除
            text, cursor = self._search_field_state()
            self._set_search_field(text[cursor:], 0)
        elif key_code == CTRL_K:  # カーソル以降を削除
            text, cursor = self._search_field_state()
            self._set_search_field(text[:cursor], cursor)
        elif key_code == CTRL_V:  # システムクリップボードから貼り付け
            clip = self._get_system_clipboard()
            if clip:
                self._insert_into_search_field(clip)
        elif key_code == CTRL_Q:
            self._search_key_action("home")
        elif key_code == KEY_TAB:
            self.search_input_focused = "replace" if self.search_input_focused == "search" else "search"
        elif key_code == KEY_ESC:
            self._close_search()
            self.set_status("Search closed.", timeout=2)
        elif key_code == curses.KEY_UP and self.search_input_focused == "search":
            self._search_history_move(-1)
        elif key_code == curses.KEY_DOWN and self.search_input_focused == "search":
            self._search_history_move(1)
        elif key_code == curses.KEY_LEFT:
            self._search_key_action("left")
        elif key_code == curses.KEY_RIGHT:
            self._search_key_action("right")
        elif key_code == curses.KEY_HOME:
            self._search_key_action("home")
        elif key_code == curses.KEY_END or key_code == CTRL_E:
            self._search_key_action("end")
        elif key_code == getattr(curses, "KEY_DC", -999):
            self._search_key_action("delete")
        elif char_input:
            text, cursor = self._search_field_state()
            self._set_search_field(
                text[:cursor] + char_input + text[cursor:], cursor + 1)
        elif key_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2):
            text, cursor = self._search_field_state()
            if cursor > 0:
                self._set_search_field(
                    text[:cursor - 1] + text[cursor:], cursor - 1)
        else:
            action = self._special_key_action(key_code)
            if action:
                self._search_key_action(action)
        # その他のキーは検索UIで吸収する (グローバルへ漏らさない)

    def _search_pattern(self):
        """現在の検索条件のパターンを返す。(pattern, error)"""
        return compile_search_pattern(
            self.search_query, self.search_regex,
            case_sensitive=self.search_case_sensitive,
            whole_word=self.search_whole_word)

    def _match_at_span(self, pattern, y, start_x, end_x):
        """(y, start_x, end_x) ちょうどのマッチオブジェクトを返す。

        スパンが現在のバッファで再現しない場合は None。後方参照の
        展開は、位置ずれした別のマッチではなくこのマッチに対して
        行うために使う。
        """
        if not (0 <= y < len(self.buffer)):
            return None
        line = self.buffer.lines[y]
        try:
            with search_time_limit(SEARCH_TIMEOUT_SEC):
                for match in pattern.finditer(line):
                    if match.start() == start_x and match.end() == end_x:
                        return match
                    if match.start() > start_x:
                        break
        except SearchTimeout:
            return None
        return None

    def _expanded_replacement(self, line, start_x, end_x=None):
        """置換文字列を後方参照展開して返す。エラー時は None。

        スパンが現在の行で再現しない場合は、リテラルとして
        ごまかさず None を返す (古い結果での置換破壊防止)。
        """
        if not self.search_regex:
            text, _error = expand_replacement(None, self.replace_query, False)
            return text
        pattern, error = self._search_pattern()
        if error:
            self.set_status(f"Regex Error: {error}", timeout=4)
            return None
        match = None
        try:
            with search_time_limit(SEARCH_TIMEOUT_SEC):
                for candidate in pattern.finditer(line):
                    if candidate.start() == start_x and (
                            end_x is None or candidate.end() == end_x):
                        match = candidate
                        break
                    if candidate.start() > start_x:
                        break
        except SearchTimeout:
            self.set_status("Search timed out.", timeout=4)
            return None
        if match is None:
            self.set_status(
                "Search results are stale. Search again.", timeout=3)
            return None
        text, error = expand_replacement(match, self.replace_query, True)
        if error:
            self.set_status(f"Replace Error: {error}", timeout=4)
            return None
        return text

    def _replace_current(self):
        """選択中のマッチを1件置換し、次のマッチへ進む。

        置換直前に必ず再検索し、選択スパンが現在のバッファでも
        同じ位置に存在する場合だけ置換する。バッファが変わって
        いたら置換せず、更新後のマッチを提示して止まる。
        不正な後方参照ではバッファも modified も履歴も変えない。
        """
        tab = self.current_tab
        if tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if not self.search_query:
            self.set_status("No active match to replace.", timeout=2)
            return
        # 古い結果でも「どのスパンを置換しようとしたか」は保持する
        old_span = None
        if tab.search_results and 0 <= tab.active_search_idx < len(
                tab.search_results):
            old_span = tab.search_results[tab.active_search_idx]

        results, truncated, error = self._find_all_matches(
            jump_to_first=False, quiet=True)
        if error:
            self.set_status(f"Regex Error: {error}", timeout=4)
            return
        if not results:
            self.set_status(
                self._no_match_message(tab, "No matches to replace"),
                timeout=3)
            return
        if old_span is None:
            oy, ox = tab.search_origin or (self.cursor_y, self.cursor_x)
            tab.active_search_idx = nearest_match_index(results, oy, ox)
            y, x, _ = results[tab.active_search_idx]
            self.move_cursor_to(y, x)
            self.set_status(
                "Match selected. Press Enter again to replace.", timeout=3)
            return
        if old_span not in results:
            # バッファ変更などでスパンがずれた。置換せず提示だけする。
            tab.active_search_idx = nearest_match_index(
                results, old_span[0], old_span[1])
            y, x, _ = results[tab.active_search_idx]
            self.move_cursor_to(y, x)
            self.set_status(
                "Buffer changed; matches updated. "
                "Check the match and retry.", timeout=4)
            return

        y, start_x, end_x = old_span
        pattern, error = self._search_pattern()
        if error:
            self.set_status(f"Regex Error: {error}", timeout=4)
            return
        match = self._match_at_span(pattern, y, start_x, end_x)
        if match is None:
            tab.active_search_idx = results.index(old_span)
            self.set_status(
                "Search results are stale. Search again.", timeout=3)
            return
        replacement, error = expand_replacement(
            match, self.replace_query, self.search_regex)
        if error:
            # 無変更のまま modified 化・履歴汚染をしない
            tab.active_search_idx = results.index(old_span)
            self.set_status(f"Replace Error: {error}", timeout=4)
            return

        self._invalidate_transient_state()
        original = self.buffer.lines[y][start_x:end_x]
        changed = replacement != original
        if changed:
            self.save_history()
            line = self.buffer.lines[y]
            # \n を含む置換は複数行化する (行内に生改行を埋め込まない)
            segment = (line[:start_x] + replacement
                       + line[end_x:]).split("\n")
            self.buffer.lines[y:y + 1] = segment
            self.modified = True

        # 置換結果の内側ではなく、その後ろのマッチへ進む
        if "\n" in replacement:
            threshold = (y + replacement.count("\n"),
                         len(replacement.rsplit("\n", 1)[-1]))
        else:
            threshold = (y, start_x + len(replacement))
        exclude = None
        if not changed and start_x == end_x:
            # ゼロ幅・無変更: 同じスパンを選び直して無限ループしない
            exclude = (y, start_x, end_x)
        results, truncated, error = self._find_all_matches(
            jump_to_first=False, quiet=True)
        tab.search_jumped = True
        tab.search_origin = threshold
        if results:
            tab.active_search_idx = next_match_after_replace(
                results, threshold[0], threshold[1],
                replaced_span=exclude,
                strict=(start_x == end_x and bool(replacement)))
            if tab.active_search_idx >= 0:
                ny, nx, _ = results[tab.active_search_idx]
                self.move_cursor_to(ny, nx)
            else:
                self.move_cursor(
                    min(threshold[0], len(self.buffer) - 1),
                    threshold[1], update_desired_x=True)
            suffix = "+" if truncated else ""
            tail = (" No more matches after this point "
                    "(Ctrl+N wraps)." if tab.active_search_idx < 0 else "")
            self.set_status(
                f"{'Replaced' if changed else 'No change'}. "
                f"Matches: {len(results)}{suffix}. "
                f"({tab.active_search_idx + 1}/{len(results)}{suffix})"
                f"{tail}",
                timeout=3)
        else:
            self.move_cursor(
                min(threshold[0], len(self.buffer) - 1),
                threshold[1], update_desired_x=True)
            self.set_status(
                "Replaced. No more matches." if changed
                else "No change. No more matches.", timeout=3)

    def _replace_all(self):
        """全マッチを確認付きで一括置換する。

        置換直前に再検索し、全件分の置換結果を先に計算してから
        一度に適用する。不正な後方参照があれば1件も変えず、
        modified 化も履歴追加もしない。上限・タイムアウトで
        部分結果しか得られない場合は「全部」と偽らず中止する。
        """
        tab = self.current_tab
        if tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if not self.search_query:
            self.set_status("No matches to replace.", timeout=2)
            return
        results, truncated, error = self._find_all_matches(
            jump_to_first=False, limit=REPLACE_ALL_MATCH_LIMIT,
            timeout=REPLACE_ALL_TIMEOUT_SEC, quiet=True)
        if error:
            self.set_status(f"Regex Error: {error}", timeout=4)
            return
        if not results:
            self.set_status(
                self._no_match_message(tab, "No matches to replace"),
                timeout=3)
            return
        if truncated:
            skipped = getattr(tab, "search_skipped_lines", 0)
            if skipped and not getattr(tab, "search_timed_out", False) \
                    and not getattr(tab, "search_limit_truncated",
                                    False):
                # 長行を飛ばした分だけが不完全な場合
                self.set_status(
                    f"{skipped} long line(s) were skipped; "
                    "replace-all aborted so matches there are not "
                    "left behind. Narrow the query.", timeout=5)
            else:
                self.set_status(
                    f"Too many matches (over {REPLACE_ALL_MATCH_LIMIT}) or "
                    "search timed out; replace-all aborted. "
                    "Narrow the query.", timeout=5)
            return
        # 不正な後方参照は確認プロンプトの前に検証する。
        # 確認させてからエラーになるのは無駄なため。後方参照の
        # 正否はパターンのグループ構成で決まるので、最初のマッチで
        # 置換文字列を展開してみれば全件分を代表できる。
        pattern, error = self._search_pattern()
        if error:
            self.set_status(f"Regex Error: {error}", timeout=4)
            return
        if self.search_regex:
            first_y, first_start, first_end = results[0]
            try:
                with search_time_limit(REPLACE_ALL_TIMEOUT_SEC):
                    first_match = next(
                        (m for m in pattern.finditer(
                            self.buffer.lines[first_y])
                         if (m.start(), m.end())
                         == (first_start, first_end)),
                        None)
            except SearchTimeout:
                self.set_status(
                    "Replace timed out; nothing was changed.",
                    timeout=4)
                return
            if first_match is None:
                self.set_status(
                    "Search results are stale. Search again.", timeout=3)
                return
            _replacement, error = expand_replacement(
                first_match, self.replace_query, True)
            if error:
                self.set_status(f"Replace Error: {error}", timeout=4)
                return
        oy, ox = tab.search_origin or (self.cursor_y, self.cursor_x)
        tab.active_search_idx = nearest_match_index(results, oy, ox)
        self._invalidate_transient_state()
        mode_parts = ["regex" if self.search_regex else "literal",
                      "case-sensitive" if self.search_case_sensitive
                      else "ignore-case"]
        if self.search_whole_word:
            mode_parts.append("whole-word")
        if not self._prompt_for_confirmation(
                f"Replace all {len(results)} matches "
                f"({', '.join(mode_parts)}): "
                f"{self.search_query!r} -> {self.replace_query!r}? (y/n)"):
            self.set_status("Replace all cancelled.", timeout=2)
            return

        # 行ごとに、元の行のマッチオブジェクトから置換結果を構築する。
        # スパン位置のずれや後方参照の取り違えが起きない。
        spans_by_line = {}
        for span in results:
            spans_by_line.setdefault(span[0], []).append(span)
        new_lines = []
        replaced = 0
        try:
            with search_time_limit(REPLACE_ALL_TIMEOUT_SEC):
                for y, line in enumerate(self.buffer.lines):
                    spans = spans_by_line.get(y)
                    if not spans:
                        new_lines.append(line)
                        continue
                    pieces = []
                    pos = 0
                    span_iter = iter(spans)
                    expected = next(span_iter, None)
                    for match in pattern.finditer(line):
                        if expected is None:
                            break
                        if (match.start(), match.end()) != (
                                expected[1], expected[2]):
                            continue
                        replacement, error = expand_replacement(
                            match, self.replace_query, self.search_regex)
                        if error:
                            self.set_status(
                                f"Replace Error: {error}", timeout=4)
                            return
                        pieces.append(line[pos:match.start()])
                        pieces.append(replacement)
                        pos = match.end()
                        replaced += 1
                        expected = next(span_iter, None)
                    if expected is not None:
                        self.set_status(
                            "Search results are stale. Search again.",
                            timeout=3)
                        return
                    pieces.append(line[pos:])
                    # \n を含む置換は複数行化する
                    new_lines.extend("".join(pieces).split("\n"))
        except SearchTimeout:
            self.set_status(
                "Replace timed out; nothing was changed.", timeout=4)
            return

        if new_lines == list(self.buffer.lines):
            self.set_status(
                f"No changes ({replaced} matches already match "
                "the replacement).", timeout=3)
            return
        self.save_history()
        self.buffer.lines = new_lines
        self.modified = True
        self._record_search_history()
        self._clear_search_results(tab)
        self.search_results = []
        self.set_status(f"Replaced {replaced} occurrences.", timeout=3)

    def _create_default_settings_file(self):
        """setting.json をデフォルト値で作り直し、メモリ側も合わせる。

        ファイルだけ書き換えてメモリの config が古いままだと、
        その後の設定画面保存で古い値がファイルへ書き戻ってしまう。
        プラグイン登録のデフォルト/テンプレートは残す。
        """
        setting_file = os.path.join(get_config_dir(), "setting.json")

        if os.path.exists(setting_file):
            if not self._prompt_for_confirmation("setting.json already exists. Overwrite? (y/n)"):
                self.set_status("Operation cancelled.", timeout=3)
                return

        if not save_json(setting_file, DEFAULT_CONFIG, indent=4):
            self.set_status(
                f"Error creating file: could not write {setting_file}",
                timeout=5)
            return
        self._replace_config({})
        self.set_status("Default setting.json created successfully.", timeout=3)

    def _select_setting_asset(self):
        """設定アセットを選択して適用する"""
        asset_names = sorted(SETTING_ASSETS.keys())
        selected_index = 0
        scroll_offset = 0

        original_pane = self.active_pane
        # 一時的にパネを切り替え（描画のため）
        self.active_pane = 'asset_selector'

        while True:
            self.height, self.width = self.stdscr.getmaxyx()
            self.stdscr.erase()
            self.draw_tab_bar()
            self.draw_ui()

            max_items = self.height - 8
            if selected_index < scroll_offset:
                scroll_offset = selected_index
            elif selected_index >= scroll_offset + max_items:
                scroll_offset = selected_index - max_items + 1

            title = "--- Select Setting Asset ---"
            box_h = min(len(asset_names) + 4, max_items if max_items > 0 else 1)
            box_w = max(max([len(n) for n in asset_names]) + 6, len(title) + 4)
            box_y = max(0, self.height // 2 - box_h // 2)
            box_x = max(0, self.width // 2 - box_w // 2)

            try:
                for i in range(box_h):
                    self.stdscr.addstr(box_y + i, box_x, " " * box_w, curses.color_pair(1))
                self.safe_addstr(box_y + 1, box_x + (box_w - len(title)) // 2, title, curses.color_pair(1))
            except curses.error: pass

            for i in range(min(len(asset_names), max_items if max_items > 0 else 0)):
                idx = scroll_offset + i
                if idx >= len(asset_names): break
                
                name = asset_names[idx]
                y = box_y + 3 + i
                x = box_x + 2
                
                prefix = "> " if idx == selected_index else "  "
                attr = curses.color_pair(1) | curses.A_REVERSE if idx == selected_index else curses.color_pair(1)
                self.safe_addstr(y, x, prefix + name.ljust(box_w - 6), attr)

            self.stdscr.refresh()

            try:
                ch = self._get_ch()
            except (curses.error, KeyboardInterrupt):
                ch = -1

            if self._modal_escape_consumed(ch):
                continue
            if ch == curses.KEY_UP:
                selected_index = (selected_index - 1 + len(asset_names)) % len(asset_names)
            elif ch == curses.KEY_DOWN:
                selected_index = (selected_index + 1) % len(asset_names)
            elif ch in (KEY_ENTER, KEY_RETURN):
                selected_name = asset_names[selected_index]
                self._apply_setting_asset(SETTING_ASSETS[selected_name], selected_name)
                break
            elif ch == KEY_ESC or ch == CTRL_C:
                break

        self.active_pane = original_pane

    def _apply_setting_asset(self, asset_dict, asset_name):
        """設定アセットを適用する"""
        try:
            # colors 等の dict は丸ごと置き換えずマージし、検証を通す
            # (部分的な colors で必須キーが消えて描画が落ちるのを防ぐ。
            #  ユーザースニペットも消さない)
            merged = copy.deepcopy(self.config)
            for key, value in asset_dict.items():
                if isinstance(value, dict) and isinstance(merged.get(key), dict):
                    merged[key].update(value)
                else:
                    merged[key] = value
            plugin_values = {k: v for k, v in merged.items()
                             if k not in DEFAULT_CONFIG}
            previous_session_mode = session_restore_mode(
                self.config.get("session_restore", True))
            previous_check_updates = self.config.get("check_updates", True)
            self.config = sanitize_config(merged, DEFAULT_CONFIG)
            for k, v in plugin_values.items():
                self.config.setdefault(k, v)
            self._apply_config_side_effects(
                previous_session_mode=previous_session_mode)
            if self.config.get("check_updates", True) \
                    != previous_check_updates:
                self._apply_config_side_effects("check_updates")
            self.init_colors()
            manager = getattr(self, "settings_manager", None)
            if manager is not None:
                manager.config = self.config
                manager.plugin_defaults = getattr(
                    self, "_plugin_config_defaults", {}) or {}
                manager.plugin_templates = getattr(
                    self, "_plugin_templates", {}) or {}
                manager.refresh_list()
            # キーバインディング設定も新しい config を編集させる
            # (古い dict を編集すると保存に反映されない)
            kb_manager = getattr(
                self, "keybinding_settings_manager", None)
            if kb_manager is not None:
                kb_manager.config = self.config
                kb_manager.refresh_list()

            # ユーザーの設定ファイルに保存 (デフォルトとの差分のみ。
            # プラグイン登録のデフォルト/テンプレートは書き戻さない)
            setting_file = os.path.join(get_config_dir(), "setting.json")
            user_config = user_config_diff(
                self.config,
                getattr(self, "_plugin_config_defaults", None),
                getattr(self, "_plugin_templates", None))
            if not save_json(setting_file, user_config, indent=4):
                # 適用自体は済んでいる。保存失敗を黙らず知らせる。
                self.set_status(
                    f"Applied asset '{asset_name}' but could not "
                    "save setting.json", timeout=6)
                return

            self.set_status(f"Applied asset '{asset_name}' and saved to setting.json", timeout=5)
        except Exception as e:
            self.set_status(f"Error applying asset: {e}", timeout=5)

    def _select_and_insert_template(self):
        """テンプレート選択メニューを表示し、選択されたテンプレートを挿入する"""
        templates = self.config.get("templates", {})
        if not templates:
            self.set_status("No templates defined.", timeout=3)
            return

        languages = sorted(templates.keys())
        selected_index = 0
        scroll_offset = 0

        original_pane = self.active_pane
        self.active_pane = 'template_selector' # Special pane state

        while True:
            self.stdscr.erase()
            # Draw a minimal background UI
            self.draw_tab_bar()
            self.draw_ui()

            max_items = self.height - 8
            
            if selected_index < scroll_offset:
                scroll_offset = selected_index
            elif selected_index >= scroll_offset + max_items:
                scroll_offset = selected_index - max_items + 1


            title = "--- Select a Template ---"
            
            # Center the box
            box_h = min(len(languages) + 4, max_items)
            box_w = max(len(max(languages, key=len)) + 6, len(title) + 4)
            box_y = self.height // 2 - box_h // 2
            box_x = self.width // 2 - box_w // 2

            # Simple box drawing
            try:
                for i in range(box_h):
                    self.stdscr.addstr(box_y + i, box_x, " " * box_w, curses.color_pair(1))
                self.safe_addstr(box_y + 1, box_x + (box_w - len(title)) // 2, title, curses.color_pair(1))
            except curses.error: pass

            for i in range(max_items):
                idx = scroll_offset + i
                if idx >= len(languages):
                    break
                
                lang = languages[idx]
                y = box_y + 3 + i
                x = box_x + 2
                
                prefix = "> " if idx == selected_index else "  "
                attr = curses.color_pair(1) | curses.A_REVERSE if idx == selected_index else curses.color_pair(1)
                self.safe_addstr(y, x, prefix + lang.ljust(box_w - 6), attr)

            self.stdscr.refresh()

            try:
                ch = self._get_ch()
            except (curses.error, KeyboardInterrupt):
                ch = -1

            if self._modal_escape_consumed(ch):
                continue
            if ch == curses.KEY_UP:
                selected_index = (selected_index - 1 + len(languages)) % len(languages)
            elif ch == curses.KEY_DOWN:
                selected_index = (selected_index + 1) % len(languages)
            elif ch in (KEY_ENTER, KEY_RETURN):
                selected_language = languages[selected_index]
                template_string = templates[selected_language]
                self.insert_text(template_string)
                self.set_status(f"Inserted '{selected_language}' template.", timeout=3)
                break
            elif ch == KEY_ESC or ch == CTRL_C:
                self.set_status("Template selection cancelled.", timeout=3)
                break

        self.active_pane = original_pane


    # ==========================================

    def _splice_lines_at_cursor(self, lines_to_insert):
        """カーソル位置へ行リストを1回のスライス代入で挿入する。

        履歴記録と選択範囲の削除は呼び出し側が事前に行うこと。
        行ごとの list.insert ループは後ろの行を毎回ずらすため
        二乗的になる。スライス代入なら1回で済み、_TrackedLines
        経由で改行コード (line_endings) も同期される。カーソルは
        挿入末尾へ移動する。
        """
        y, x = self.cursor_y, self.cursor_x
        current_line = self.buffer.lines[y]
        prefix = current_line[:x]
        suffix = current_line[x:]
        if len(lines_to_insert) == 1:
            self.buffer.lines[y] = prefix + lines_to_insert[0] + suffix
            self.move_cursor(y, x + len(lines_to_insert[0]),
                             update_desired_x=True)
            return
        new_lines = [prefix + lines_to_insert[0]]
        new_lines.extend(lines_to_insert[1:-1])
        new_lines.append(lines_to_insert[-1] + suffix)
        # 改行コードは従来の行ごと insert ループと同じ結果にする。
        # スライス代入の _endings_replace_slice は「置き換えた行の
        # 改行を新しい最終行が継ぐ」規則で、混在改行ファイルでは
        # 従来 (先頭行が元の改行を保ち、追加行はその改行に揃う)
        # とずれるため、代入後に該当区間だけ従来規則で上書きする。
        endings = getattr(self.buffer, "line_endings", None)
        desired_endings = None
        if endings is not None and len(endings) == len(
                self.buffer.lines) and y < len(endings):
            original = endings[y]
            if y == len(endings) - 1:
                if original in _VALID_ENDINGS:
                    desired_endings = [original] * len(new_lines)
                else:
                    # 末尾改行なしの最終行への挿入: 内部の区切りに
                    # 改行が付き、最終行の "" は保たれる
                    style = next(
                        (e for e in endings
                         if e in _VALID_ENDINGS),
                        getattr(self.buffer, "newline", "\n"))
                    desired_endings = [style] * (
                        len(new_lines) - 1) + [original]
            else:
                if original in _VALID_ENDINGS:
                    style = original
                else:
                    style = next(
                        (endings[i] for i in (y + 1, y + 2)
                         if i < len(endings)
                         and endings[i] in _VALID_ENDINGS),
                        None)
                    if style is None:
                        style = next(
                            (e for e in endings
                             if e in _VALID_ENDINGS),
                            getattr(self.buffer, "newline", "\n"))
                desired_endings = [original] + [style] * (
                    len(new_lines) - 1)
        self.buffer.lines[y:y + 1] = new_lines
        if desired_endings is not None \
                and len(endings) == len(self.buffer.lines):
            endings[y:y + len(new_lines)] = desired_endings
        self.move_cursor(y + len(lines_to_insert) - 1,
                         len(lines_to_insert[-1]),
                         update_desired_x=True)

    def insert_text(self, text):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if not text:
            sel = self.get_selection_range()
            if not sel or sel[0] == sel[1]:
                return  # 空挿入は無変更 (modified にしない)
        self._invalidate_transient_state(keep_mark=True)
        self.save_history()
        self._delete_selection_for_input()
        self._splice_lines_at_cursor(text.split('\n'))
        self.modified = True

    def _tab_content_state(self, tab):
        return (list(tab.buffer.lines),
                list(getattr(tab.buffer, "line_endings", []) or []),
                bool(getattr(tab, "final_newline", False)),
                getattr(tab.buffer, "newline", "\n"))

    def _flush_pending_history(self, tab=None):
        """未確定の編集前スナップショットを確定/破棄する。

        save_history() は編集直前に呼ばれるが、操作が結果的に
        無変更だった場合まで履歴へ積むと、Undo が空振りし、
        Redo スタックまで消えてしまう。実際に内容 (行・改行・
        末尾改行) が変わったときだけ履歴へ確定し、無変更なら
        modified も編集前の値へ戻す。
        """
        tab = tab if tab is not None else self.current_tab
        pending = getattr(tab, "_pending_history", None)
        if pending is None:
            return
        tab._pending_history = None
        lines, endings, final_newline, newline, y, x, modified_before \
            = pending
        if self._tab_content_state(tab) == (
                lines, endings, final_newline, newline):
            tab.modified = modified_before
            return
        tab.history_obj.record(lines, y, x, line_endings=endings,
                               final_newline=final_newline,
                               newline=newline)

    def save_history(self, init=False):
        """編集直前に呼ぶ。init=True は履歴リセット+保存済み状態の記録。"""
        tab = self.current_tab
        if init:
            tab.history_obj = UndoHistory(self.config.get("history_limit", 50))
            tab._pending_history = None
            tab.mark_saved()
            return
        # 編集を始めたら「前回セッションは復元しない」ことが決まったと
        # みなし、セッション保存のガードを解除する
        self._session_restore_pending = False
        tab.history_obj.limit = self.config.get("history_limit", 50)
        self._flush_pending_history(tab)
        lines, endings, final_newline, newline = \
            self._tab_content_state(tab)
        tab._pending_history = (lines, endings, final_newline, newline,
                                self.cursor_y, self.cursor_x,
                                tab.modified)
        self.modified = True

    def _apply_snapshot(self, snapshot):
        lines, y, x = snapshot[:3]
        endings = snapshot[3] if len(snapshot) > 3 else None
        final_newline = snapshot[4] if len(snapshot) > 4 else None
        newline = snapshot[5] if len(snapshot) > 5 else None
        # undo/redo 後はタブストップ位置が合わないので失効させる
        self._invalidate_transient_state()
        self.current_tab._pending_history = None
        if endings is not None or newline is not None:
            self.buffer.set_content(lines, line_endings=endings,
                                    newline=newline)
        else:
            self.buffer.set_content(lines)
        if final_newline is not None:
            self.current_tab.final_newline = bool(final_newline)
        self.move_cursor(y, x, update_desired_x=True, check_bounds=True)
        self.scroll_offset = max(0, min(self.scroll_offset, max(0, len(self.buffer) - 1)))
        if self.cursor_y < self.scroll_offset:
            self.scroll_offset = self.cursor_y
        # 保存済み内容と一致するかで未保存マークを決める
        # (行だけでなく改行コード・末尾改行の違いも未保存扱い)
        self.modified = not self.current_tab.matches_saved()
        self.mark_pos = None
        self._clear_multicursor()
        self.search_results = []
        self.active_search_idx = -1

    def undo(self):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        self._flush_pending_history()
        lines, endings, final_newline, newline = \
            self._tab_content_state(self.current_tab)
        snapshot = self.current_tab.history_obj.undo(
            lines, self.cursor_y, self.cursor_x,
            line_endings=endings, final_newline=final_newline,
            newline=newline)
        if snapshot is None:
            self.set_status("Nothing to undo.", timeout=3)
        else:
            self._apply_snapshot(snapshot)
            self.set_status("Undo.", timeout=3)

    def redo(self):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        self._flush_pending_history()
        lines, endings, final_newline, newline = \
            self._tab_content_state(self.current_tab)
        snapshot = self.current_tab.history_obj.redo(
            lines, self.cursor_y, self.cursor_x,
            line_endings=endings, final_newline=final_newline,
            newline=newline)
        if snapshot is None:
            self.set_status("Nothing to redo.", timeout=3)
        else:
            self._apply_snapshot(snapshot)
            self.set_status("Redo.", timeout=3)

    def safe_addstr(self, y, x, string, attr=0):
        try:
            if y < 0 or x < 0 or y >= self.height or x >= self.width:
                return
            available = self.width - x
            # 全角文字でもはみ出さないよう表示幅で切り詰める
            string = slice_to_width(string, available)

            # Known curses bug: addstr to bottom-right corner raises an error.
            # Use insstr() for this specific case to avoid it.
            if (y == self.height - 1
                    and get_string_display_width(string) >= available):
                self.stdscr.insstr(y, x, string, attr)
            else:
                self.stdscr.addstr(y, x, string, attr)
        except curses.error:
            pass

    def run_interactive_start_screen(self):
        """インタラクティブなスタート画面ループ"""
        while True:
            self.height, self.width = self.stdscr.getmaxyx()
            self.show_start_screen(duration_ms=None, interactive=True)
            
            try:
                ch = self._get_ch()
            except KeyboardInterrupt:
                continue

            if ch == getattr(curses, "KEY_RESIZE", -999) or ch == -1:
                # リサイズでスタート画面を抜けたり、復元待ちの
                # セッションを消したりしない
                continue
            if self._modal_escape_consumed(ch):
                continue
            if ch in (CTRL_C, KEY_ESC, KEY_TAB,
                      curses.KEY_UP, curses.KEY_DOWN,
                      curses.KEY_LEFT, curses.KEY_RIGHT,
                      curses.KEY_HOME, curses.KEY_END,
                      curses.KEY_PPAGE, curses.KEY_NPAGE,
                      getattr(curses, "KEY_BTAB", -999),
                      getattr(curses, "KEY_DC", -998),
                      curses.KEY_BACKSPACE, KEY_BACKSPACE,
                      KEY_BACKSPACE2) or \
                    curses.KEY_F1 <= ch <= curses.KEY_F12:
                # Ctrl+C/矢印等は「復元しない」決定ではない。
                # スタート画面に留まり、復元待ちも解除しない。
                continue
            if ch == CTRL_S:
                choice = self.run_settings_menu()
                if choice == 0: # Open setting.json
                    setting_file = os.path.join(get_config_dir(), "setting.json")
                    if not os.path.exists(setting_file):
                        # Create empty file if not exists
                        try:
                            with open(setting_file, 'w') as f:
                                json.dump({}, f)
                        except OSError: pass

                    if self._command_open(setting_file):
                        self.active_pane = 'editor'
                        break
                    else:
                        self.set_status("Could not open setting.json", timeout=3)
                elif choice == 1: # Choice setting
                    self.active_pane = 'settings_manager'
                    break
                elif choice == 2: # Create default JSON
                    self._create_default_settings_file()
                    # Stay on the start screen after the operation
                    continue
                elif choice == 3: # Select setting assets
                    self._select_setting_asset()
                    continue
                # if choice is -1, do nothing and stay on start screen

            elif ch == CTRL_P:
                # プラグインマネージャーへ遷移
                self.active_pane = 'plugin_manager'
                break
            elif ch == CTRL_F:
                self.active_pane = 'full_screen_explorer'
                break
            elif ch == CTRL_R:
                if self._restore_session():
                    self.active_pane = 'editor'
                    break
                self.set_status("No session to restore", timeout=3)
            elif ord('1') <= ch <= ord('5'):
                recent = self._visible_recent_files()
                idx = ch - ord('1')
                if idx >= len(recent):
                    self.set_status("No recent file for that number.",
                                    timeout=3)
                    continue
                if not self._command_open(recent[idx]):
                    # 開けなかったらスタート画面に留まる
                    continue
                self.active_pane = 'editor'
                break
            else:
                # 任意のキーでエディタへ (復元しない決定とみなす)
                self._session_restore_pending = False
                break

    def run_settings_menu(self):
        """設定メニューを表示し、ユーザーの選択を待つ"""
        menu_items = ["[1] Open setting.json", "[2] Choice setting", "[3] Create default-json", "[4] Select setting assets"]
        selected_index = 0

        while True:
            self.stdscr.erase()
            self.height, self.width = self.stdscr.getmaxyx()

            title = "--- Settings Menu ---"

            title_y = self.height // 2 - 5
            self.safe_addstr(title_y, self.width // 2 - len(title) // 2, title, curses.color_pair(1))

            for i, item in enumerate(menu_items):
                y = title_y + 2 + i
                display_item = ("> " if i == selected_index else "  ") + item
                x = self.width // 2 - len(display_item) // 2
                attr = curses.color_pair(1) | curses.A_REVERSE if i == selected_index else curses.color_pair(1)
                self.safe_addstr(y, x, display_item, attr)

            self.stdscr.refresh()

            try:
                ch = self._get_ch()
            except curses.error:
                ch = -1

            if self._modal_escape_consumed(ch):
                continue
            if ch == curses.KEY_UP:
                selected_index = (selected_index - 1) % len(menu_items)
            elif ch == curses.KEY_DOWN:
                selected_index = (selected_index + 1) % len(menu_items)
            elif ch in (KEY_ENTER, KEY_RETURN, ord('1'), ord('2'), ord('3'), ord('4')):
                if ch == ord('1') : selected_index = 0
                if ch == ord('2') : selected_index = 1
                if ch == ord('3') : selected_index = 2
                if ch == ord('4') : selected_index = 3
                return selected_index
            elif ch == KEY_ESC:
                return -1 # Cancel

    def _start_screen_layout(self, interactive, recent_count):
        return start_screen_layout(
            self.height, self.width, recent_count=recent_count,
            interactive=interactive,
            has_session=self._has_restorable_session()
            if interactive else False,
            has_status=bool(getattr(self, "status_message", "")),
            show_startup_time=bool(
                self.config.get("show_startup_time") and self.start_time))

    def _visible_recent_files(self):
        """スタート画面に実際に表示される最近ファイル (番号キー対応)。"""
        recent = load_recent_files(self._recent_path)[:5]
        layout = self._start_screen_layout(True, len(recent))
        return recent[:layout["recent_visible"]]

    def show_start_screen(self, duration_ms=None, interactive=False):
        self.stdscr.clear()
        self.draw_tab_bar()
        logo_attr = curses.color_pair(29) | curses.A_BOLD

        logo = [
            "                                         　    ) (",
            "                                         　   (   ) )",
            "                                         　    ) ( (",
            "                                         　  _______)",
            rf"   _________    ________________________　.-'-------|",
            rf"  / ____/   |  / ____/ ____/ ____/ ____/　| CAFFEE  |__",
            rf" / /   / /| | / /_  / /_  / __/ / __/   　| v{VERSION}  |__)",
            rf"/ /___/ ___ |/ __/ / __/ / /___/ /___   　|_________|",
            rf"\____/_/  |_/_/   /_/   /_____/_____/   　 `-------'"
        ]
        recent = load_recent_files(self._recent_path)[:5] \
            if interactive else []
        layout = self._start_screen_layout(interactive, len(recent))
        # 大きい画面では全体を中央寄せ、小さい画面 (80x24 等) では
        # メニューと最近ファイルが切れないよう上から詰める
        offset = max(0, (self.height - layout["total_rows"]) // 2)
        mx = self.width // 2

        def _y(key):
            value = layout[key]
            return value + offset if value >= 0 else -1

        shown_logo = logo[len(logo) - layout["logo_lines"]:] \
            if layout["logo_lines"] else []
        for i, line in enumerate(shown_logo):
            self.safe_addstr(_y("logo_y") + i, max(0, mx - 28),
                             line.rstrip(), logo_attr)

        version_text = f"CAFFEE Editor v{VERSION}"
        self.safe_addstr(_y("version_y"),
                         max(0, mx - len(version_text) // 2),
                         version_text, logo_attr)

        if layout["startup_y"] >= 0:
            elapsed = time.time() - self.start_time
            startup_msg = f"Startup time: {elapsed:.3f} seconds"
            self.safe_addstr(_y("startup_y"),
                             max(0, mx - len(startup_msg) // 2),
                             startup_msg, logo_attr)

        if interactive:
            for i, menu_line in enumerate(layout["menu_lines"]):
                self.safe_addstr(
                    _y("menu_y") + i,
                    max(0, mx - get_string_display_width(menu_line) // 2),
                    menu_line, curses.color_pair(29))
            if layout["status_y"] >= 0 and self.status_message:
                msg = truncate_to_width(self.status_message,
                                        max(10, self.width - 2))
                self.safe_addstr(
                    _y("status_y"),
                    max(0, mx - get_string_display_width(msg) // 2),
                    msg, curses.color_pair(29) | curses.A_BOLD)
            visible = recent[:layout["recent_visible"]]
            if visible and layout["recent_y"] >= 0:
                recent_x = max(0, mx - layout["recent_width"] // 2)
                self.safe_addstr(_y("recent_y"), recent_x, "Recent files:",
                                 curses.color_pair(29) | curses.A_BOLD)
                for i, path in enumerate(visible):
                    label = format_recent_label(
                        i, path, layout["recent_width"])
                    self.safe_addstr(_y("recent_y") + 1 + i, recent_x,
                                     label, curses.color_pair(29))
        elif not duration_ms:
            self.safe_addstr(_y("menu_y"), max(0, mx - 15),
                             "Press any key to brew...",
                             curses.A_DIM | curses.color_pair(29))

        self.stdscr.refresh()

        if duration_ms:
            curses.napms(duration_ms)
        elif not interactive:
             while True:
                 ch = self._get_ch()
                 if ch == getattr(curses, "KEY_RESIZE", -999):
                     self.height, self.width = self.stdscr.getmaxyx()
                     self.show_start_screen(duration_ms=None,
                                            interactive=False)
                     return
                 if self._modal_escape_consumed(ch):
                     continue
                 break

    def get_selection_range(self):
        if not self.mark_pos: return None
        def clamp(pos):
            y = max(0, min(pos[0], len(self.buffer) - 1))
            x = max(0, min(pos[1], len(self.buffer.lines[y])))
            return (y, x)
        p1 = clamp(self.mark_pos)
        p2 = clamp((self.cursor_y, self.cursor_x))
        if p1 > p2: return p2, p1
        return p1, p2

    def is_in_selection(self, y, x):
        sel = self.get_selection_range()
        if not sel: return False
        start, end = sel
        if start[0] == end[0]: return y == start[0] and start[1] <= x < end[1]
        if y == start[0]: return x >= start[1]
        if y == end[0]: return x < end[1]
        return start[0] < y < end[0]

    def _chrome_heights(self):
        """(タブバー, ヘッダー, ブレッドクラム) の行数。

        高さ4-6行の小さい端末では編集/ステータス/検索UIが
        重ならないよう、優先度の低い行から落とす。
        """
        height = getattr(self, "height", 24)
        search = bool(getattr(self, "tabs", None)
                      and getattr(self, "search_mode", False))
        # 垂直タブが効いている間は上部タブバーの行を取らない。
        # 狭くて垂直にできない端末では _vertical_tab_width() が
        # 0 を返すので、従来の水平タブバーに戻る。
        tab_h = 0 if self._vertical_tab_width() > 0 else 1
        if height <= 2:
            return 0, 0, 0
        if height == 3:
            return (0, 0, 0) if search else (tab_h, 0, 0)
        if height <= 5:
            return tab_h, 0, 0
        if height <= 8:
            return tab_h, 1, 0
        breadcrumb = 1 if self.config.get("show_breadcrumb", True) else 0
        return tab_h, 1, breadcrumb

    def _bottom_reserved(self):
        # ステータス行 + メニュー/検索UI の行数。小さい端末では
        # フッターが編集領域を食い潰さないよう上限を設ける。
        height = getattr(self, "height", 24)
        if getattr(self, 'tabs', None) and self.search_mode:
            if height <= 4:
                return 2  # 検索UIのみ (ステータス行は落とす)
            reserved = self.status_height + 2
        else:
            reserved = self.status_height + self.menu_height
        chrome = sum(self._chrome_heights())
        return max(1, min(reserved, max(1, height - chrome - 1)))

    def _explorer_effective_width(self):
        """エクスプローラーの実効幅。編集/エクスプローラー/ミニマップの
        合計が画面幅ちょうどになり、空白帯ができないよう共通化する。"""
        if not self.show_explorer:
            return 0
        # 分割中は左右ペインが入る幅を編集領域に残し、
        # エクスプローラー側を縮める (分割が消えないように)。
        # そもそも分割が入らない狭さでは通常の予約に戻し、
        # エクスプローラーに編集領域を食わせない。
        base = self.width - self._vertical_tab_width() \
            - self._minimap_width()
        reserve = 41 if getattr(self, "split_enabled", False) \
            and base >= 41 else 20
        available = self.width - self._vertical_tab_width() \
            - self._minimap_width() - reserve
        if available <= 0:
            # 狭い端末では編集領域を最低限残してエクスプローラーを縮める
            available = max(0, self.width - self._vertical_tab_width()
                            - self._minimap_width() - 10)
        return max(0, min(self.explorer_width, available))

    def _terminal_effective_height(self, total_h):
        if not self.show_terminal:
            return 0
        # 編集領域を最低5行残す。端末が小さい場合はターミナルを諦める
        # (1行だけのターミナルがフッターに重なるのを防ぐ)。
        return max(0, min(self.terminal_height, total_h - 5))

    def _get_edit_area_rect(self):
        """分割前の編集領域全体 (垂直タブ/エクスプローラー/
        ミニマップ/ターミナルを除いた矩形)。"""
        y = sum(self._chrome_heights())
        x = self._vertical_tab_width()
        h = self.height - y - self._bottom_reserved()
        h -= self._terminal_effective_height(h)
        w = self.width - x - self._explorer_effective_width() \
            - self._minimap_width()
        return y, x, max(1, h), max(1, w)

    def _split_pane_rects(self):
        """分割が実際に描ける場合の [左, 右] ペイン矩形。

        分割OFF・全画面ペイン・狭い端末では None (単一ペイン
        表示にフォールバックし、分割状態自体は保持する)。
        各矩形はタイトル行を含む。
        """
        if not getattr(self, "split_enabled", False):
            return None
        if getattr(self, "active_pane", "editor") in (
                "plugin_manager", "settings_manager",
                "keybinding_settings", "full_screen_explorer",
                "asset_selector", "template_selector"):
            return None
        rects = split_pane_rects(self._get_edit_area_rect())
        if rects is None:
            return None
        self._split_sync()
        return rects

    def get_edit_rect(self):
        """アクティブペインの本文矩形 (分割時はタイトル行を除く)。

        カーソル可視化・補完ポップアップ・括弧ハイライト・
        ハードウェアカーソル配置はすべてこれを使うので、
        分割中もアクティブペイン内に収まる。
        """
        rects = self._split_pane_rects()
        if not rects:
            return self._get_edit_area_rect()
        y, x, h, w = rects[self.split_active_pane]
        return y + 1, x, max(1, h - 1), w

    def get_explorer_rect(self):
        if not self.show_explorer:
            return 0, 0, 0, 0
        y = sum(self._chrome_heights())
        w = self._explorer_effective_width()
        x = max(0, self.width - w - self._minimap_width())
        h = self.height - y - self._bottom_reserved()
        h -= self._terminal_effective_height(h)
        return y, x, max(1, h), w

    def get_terminal_rect(self):
        if not self.show_terminal:
            return 0, 0, 0, 0
        edit_y, _, edit_h, _ = self._get_edit_area_rect()
        y = edit_y + edit_h
        # ミニマップは編集領域の横だけ。ターミナルは (垂直タブ列を
        # 除いて) 全幅にして右側に空白帯を作らない。
        x = self._vertical_tab_width()
        w = max(1, self.width - x)
        total_h = self.height - edit_y - self._bottom_reserved()
        h = self._terminal_effective_height(total_h)
        return y, x, h, w

    def get_edit_height(self):
        _, _, h, _ = self.get_edit_rect()
        return max(1, h)

    def _draw_suggestions(self):
        """Draw the predictive text suggestions box if active."""
        if not self.suggestion_active or not self.suggestions:
            return
        if getattr(self, "active_pane", "editor") != "editor" \
                or getattr(self, "search_mode", False):
            # 他ペイン (ファイラー/ターミナル/マネージャー) や検索UIの
            # 上に補完ポップアップを重ねない
            return

        linenum_width = max(4, len(str(len(self.buffer)))) + 1
        edit_y, edit_x, edit_h, edit_w = self.get_edit_rect()
        
        # Calculate screen position of the cursor
        screen_y = self.cursor_y - self.scroll_offset + edit_y
        
        screen_x = edit_x + linenum_width
        if self.cursor_y < len(self.buffer):
            if self.cursor_x >= self.col_offset:
                _tw = self.config.get("tab_width", 4)
                screen_x += display_width_between(
                    self.buffer.lines[self.cursor_y], self.col_offset,
                    self.cursor_x, _tw if isinstance(_tw, int) and _tw >= 1 else 4)

        # Basic layout for the suggestion box
        popup_y = screen_y + 1
        popup_x = screen_x
        
        max_len = max(get_string_display_width(s)
                      for s in self.suggestions)
        popup_width = min(max_len + 2, max(1, edit_w)) # padding

        # 編集領域の中に収める (エクスプローラー/ミニマップに重ねない)
        if popup_x + popup_width > edit_x + edit_w:
            popup_x = max(edit_x, edit_x + edit_w - popup_width)
        if popup_y + len(self.suggestions) > edit_y + edit_h:
            popup_y = screen_y - len(self.suggestions)
        popup_y = max(edit_y, popup_y)

        for i, suggestion in enumerate(self.suggestions):
            y = popup_y + i
            if y >= edit_y + edit_h:
                break
            
            attr = curses.A_REVERSE if i == self.selected_suggestion_idx else curses.A_NORMAL
            
            # Use a color pair that stands out, e.g., header colors
            bg_attr = curses.color_pair(1)
            
            display_str = slice_to_width(
                f" {suggestion} ", popup_width)
            display_str += " " * max(
                0, popup_width - get_string_display_width(display_str))
            self.safe_addstr(y, popup_x, display_str, attr | bg_attr)

    def _tab_width_value(self):
        ec = self._tab_editorconfig() \
            if getattr(self, "tabs", None) else {}
        if isinstance(ec.get("tab_width"), int):
            return ec["tab_width"]
        tab_width = self.config.get("tab_width", 4) \
            if getattr(self, "config", None) else 4
        if not isinstance(tab_width, int) or isinstance(tab_width, bool) \
                or tab_width < 1:
            return 4
        return tab_width

    def move_cursor(self, y, x, update_desired_x=False, check_bounds=False,
                    x_is_display_column=False):
        """カーソルを移動する。

        desired_x は表示列で保持する (全角文字の後ろから上下移動しても
        列がずれない)。上下移動では x_is_display_column=True で
        desired_x を渡すこと。
        """
        new_y = max(0, min(y, len(self.buffer) - 1))
        line = self.buffer.lines[new_y]
        tab_width = self._tab_width_value()
        if x_is_display_column:
            new_x = display_column_to_index(line, x, tab_width)
        else:
            new_x = max(0, min(x, len(line)))
        # 絵文字クラスタ (ZWJ/国旗/結合文字) の内部にカーソルを
        # 止めない。移動方向側の境界へ寄せる。
        direction = 0
        if new_y == getattr(self, "cursor_y", new_y):
            if new_x < getattr(self, "cursor_x", new_x):
                direction = -1
            elif new_x > getattr(self, "cursor_x", new_x):
                direction = 1
        new_x = snap_to_cluster_boundary(line, new_x, direction)
        self.cursor_y = new_y
        self.cursor_x = new_x
        if update_desired_x:
            self.desired_x = display_width_between(
                line, 0, new_x, tab_width)
        self._ensure_cursor_visible()

    def _ensure_cursor_visible(self):
        """scroll/col offset をカーソルが見える範囲にクランプする。

        セッション復元・リサイズ・タブ切替でカーソルが画面外に
        残らないようにする。
        """
        if not getattr(self, "tabs", None):
            return
        tab = self.current_tab
        if not tab.buffer.lines:
            tab.buffer.lines = [""]
        tab.cursor_y = max(0, min(tab.cursor_y, len(tab.buffer.lines) - 1))
        line = tab.buffer.lines[tab.cursor_y]
        tab.cursor_x = snap_to_cluster_boundary(
            line, max(0, min(tab.cursor_x, len(line))))
        try:
            edit_height = self.get_edit_height()
            edit_w = self.get_edit_rect()[3]
        except Exception:
            edit_height, edit_w = 20, 80
        tab.scroll_offset = max(
            0, min(tab.scroll_offset, max(0, len(tab.buffer.lines) - 1)))
        if tab.cursor_y < tab.scroll_offset:
            tab.scroll_offset = tab.cursor_y
        elif tab.cursor_y >= tab.scroll_offset + edit_height:
            tab.scroll_offset = tab.cursor_y - edit_height + 1
        linenum_width = max(4, len(str(len(tab.buffer)))) + 1
        actual_edit_w = max(1, edit_w - linenum_width)
        tab_width = self._tab_width_value()
        tab.col_offset = max(0, min(tab.col_offset, tab.cursor_x))
        width = display_width_between(
            line, tab.col_offset, tab.cursor_x, tab_width,
            max_width=actual_edit_w)
        if width >= actual_edit_w:
            # カーソルが右端に収まるまで左端を進める
            while tab.col_offset < tab.cursor_x and \
                    display_width_between(
                        line, tab.col_offset, tab.cursor_x, tab_width,
                        max_width=actual_edit_w) >= actual_edit_w:
                tab.col_offset += 1

    def _update_clipboard(self, lines, is_line=False):
        """内部クリップボードとシステムクリップボードを更新する"""
        self.clipboard = lines
        self.vim_clipboard_type = 'line' if is_line else 'char'
        text = "\n".join(lines)
        if is_line and not text.endswith('\n'):
            text += '\n'
        self._set_system_clipboard(text)

    def _sync_from_system_clipboard(self):
        """システムクリップボードから内部クリップボードを同期する"""
        sys_clip = self._get_system_clipboard()
        if sys_clip is not None:
            if sys_clip == "":
                self.clipboard = []
            else:
                # splitlines() は U+2028/U+0085 等も改行にしてしまう
                self.clipboard = split_clipboard_lines(sys_clip)
                if sys_clip.endswith(('\n', '\r')):
                    self.vim_clipboard_type = 'line'
                else:
                    self.vim_clipboard_type = 'char'
        return self.clipboard

    def _set_system_clipboard(self, text):
        """システムクリップボードにテキストを設定する"""
        system = platform.system()
        try:
            if system == "Windows":
                # PowerShellを使用してUTF-8対応で設定
                subprocess.run(['powershell.exe', '-NoProfile', '-Command', 
                                '[Console]::InputEncoding = [System.Text.Encoding]::UTF8; $input | Set-Clipboard'], 
                               input=text.encode('utf-8'), check=True, capture_output=True)
            elif system == "Darwin":
                subprocess.run(['pbcopy'], input=text.encode('utf-8'), check=True, capture_output=True)
            elif system == "Linux":
                # Wayland (wl-copy) -> xclip -> xsel
                try:
                    subprocess.run(['wl-copy'], input=text.encode('utf-8'), check=True, capture_output=True)
                    return
                except (subprocess.CalledProcessError, FileNotFoundError):
                    pass
                try:
                    subprocess.run(['xclip', '-selection', 'clipboard'], input=text.encode('utf-8'), check=True, capture_output=True)
                except (subprocess.CalledProcessError, FileNotFoundError):
                    try:
                        subprocess.run(['xsel', '--clipboard', '--input'], input=text.encode('utf-8'), check=True, capture_output=True)
                    except (subprocess.CalledProcessError, FileNotFoundError):
                        # WSL support: try powershell.exe or clip.exe
                        try:
                            subprocess.run(['powershell.exe', '-NoProfile', '-Command', 
                                            '[Console]::InputEncoding = [System.Text.Encoding]::UTF8; $input | Set-Clipboard'], 
                                           input=text.encode('utf-8'), check=True, capture_output=True)
                        except (subprocess.CalledProcessError, FileNotFoundError):
                            try:
                                subprocess.run(['clip.exe'], input=text.encode('utf-8'), check=True, capture_output=True)
                            except (subprocess.CalledProcessError, FileNotFoundError):
                                if hasattr(self, 'set_status'):
                                    self.set_status("Clipboard tool (wl-copy/xclip/xsel/powershell/clip) not found.", timeout=3)
        except Exception as e:
            if hasattr(self, 'set_status'):
                self.set_status(f"Clipboard Error: {e}", timeout=3)

    def _get_system_clipboard(self):
        """システムクリップボードからテキストを取得する"""
        system = platform.system()
        try:
            if system == "Windows":
                # powershellを使用。UTF-8出力で-Rawで改行などを保持。
                out = subprocess.check_output(['powershell.exe', '-NoProfile', '-Command', 
                                              '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Get-Clipboard -Raw'], 
                                             text=False, stderr=subprocess.DEVNULL)
                return out.decode('utf-8').replace('\r\n', '\n')
            elif system == "Darwin":
                return subprocess.check_output(['pbpaste'], text=True, stderr=subprocess.DEVNULL).replace('\r\n', '\n')
            elif system == "Linux":
                # Wayland (wl-paste) -> xclip -> xsel
                try:
                    return subprocess.check_output(['wl-paste', '--no-newline'], text=True, stderr=subprocess.DEVNULL).replace('\r\n', '\n')
                except (subprocess.CalledProcessError, FileNotFoundError):
                    pass
                try:
                    return subprocess.check_output(['xclip', '-selection', 'clipboard', '-o'], text=True, stderr=subprocess.DEVNULL).replace('\r\n', '\n')
                except (subprocess.CalledProcessError, FileNotFoundError):
                    try:
                        return subprocess.check_output(['xsel', '--clipboard', '--output'], text=True, stderr=subprocess.DEVNULL).replace('\r\n', '\n')
                    except (subprocess.CalledProcessError, FileNotFoundError):
                        # WSL support: try powershell.exe
                        try:
                            out = subprocess.check_output(['powershell.exe', '-NoProfile', '-Command', 
                                                          '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Get-Clipboard -Raw'], 
                                                         text=False, stderr=subprocess.DEVNULL)
                            return out.decode('utf-8').replace('\r\n', '\n')
                        except (subprocess.CalledProcessError, FileNotFoundError):
                            return None
        except Exception:
            return None

    def _delete_selection_for_input(self):
        """選択範囲があれば削除してカーソルを先頭へ。削除したら True。

        履歴記録は呼び出し側が事前に行うこと (置換全体で1回)。
        空選択はマークだけ解除して False。
        """
        sel = self.get_selection_range()
        if not sel:
            return False
        if sel[0] == sel[1]:
            self.mark_pos = None
            return False
        start, end = sel
        if start[0] == end[0]:
            line = self.buffer.lines[start[0]]
            self.buffer.lines[start[0]] = \
                line[:start[1]] + line[end[1]:]
        else:
            merged = (self.buffer.lines[start[0]][:start[1]]
                      + self.buffer.lines[end[0]][end[1]:])
            self._merge_line_endings(start[0], end[0])
            del self.buffer.lines[start[0] + 1:end[0] + 1]
            self.buffer.lines[start[0]] = merged
        self.mark_pos = None
        self._snippet_selection = False
        self.move_cursor(start[0], start[1], update_desired_x=True)
        return True

    # --- キューに溜まった本文入力の burst coalescing ---
    # ブラケットペーストが効かない環境では、ペーストが通常キー
    # 入力として1文字ずつ届く。そのまま処理すると1文字ごとに
    # 全再描画・save_history (全行コピー+比較)・補完の全行
    # スキャン・LSP全文同期が走り、長いペーストが極端に遅い。
    # 本文への通常文字/Enter/Tab がキューに溜まっているときは
    # まとめて1回挿入し (undo も1回)、再描画・補完・LSP同期は
    # メインループ側で完了後に1回だけ行う。
    # まとめた入力はペーストとして扱う: 自動インデント・括弧の
    # 自動クローズ・ソフトタブ展開はしない (ブラケットペーストと
    # 同じ)。キューが空の通常タイピングは従来経路のまま。
    _BURST_MAX_KEYS = 1_000_000

    def _burst_coalesce_allowed(self, first_text):
        """burst coalescing してよい状態か (ガード判定)。"""
        if getattr(self, "active_pane", "editor") != "editor":
            return False
        if getattr(self, "search_mode", False):
            return False
        if self.current_tab.read_only:
            return False
        if getattr(self, "vim_mode", False) \
                and getattr(self, "vim_state", "insert") != "insert":
            return False
        # スニペット編集中はタブストップ/ミラー同期が要る
        if getattr(self, "_snippet_current", None) is not None \
                or getattr(self, "_snippet_selection", False) \
                or getattr(self, "_snippet_tabstops", None):
            return False
        # 候補表示中の Enter/Tab は候補確定が優先
        if first_text in ("\n", "\t") \
                and getattr(self, "suggestion_active", False):
            return False
        # 選択中の Tab は選択行インデント (単一カーソル時)
        if first_text == "\t" and not self._multi_active():
            sel = self.get_selection_range()
            if sel and sel[0] != sel[1]:
                return False
        # 先頭キー自体がキーバインド対象なら従来経路へ
        # (メインループでは振り分け済みだが、直接呼ばれても守る)
        if first_text == "\n":
            bound = self._burst_key_bound(KEY_ENTER, None, {}) \
                or self._burst_key_bound(KEY_RETURN, None, {})
        elif first_text == "\t":
            bound = self._burst_key_bound(KEY_TAB, None, {})
        else:
            bound = self._burst_key_bound(-1, first_text, {})
        return not bound

    def _burst_key_bound(self, key_code, char_input, cache):
        """プラグイン/カスタムキーバインド対象のキーか。

        対象キーは burst に含めず、従来経路で1つずつ処理する。
        同じ文字が繰り返し現れるので判定結果をキャッシュする。
        """
        cache_key = (key_code, char_input)
        bound = cache.get(cache_key)
        if bound is not None:
            return bound
        code = key_code
        if (code is None or code == -1) and char_input:
            code = ord(char_input)
        bound = code in (getattr(self, "plugin_key_bindings", None)
                         or {})
        bindings = getattr(self, "_custom_keybindings", None) or {}
        if not bound and bindings:
            bound = any(
                key_event_matches(parsed, key_code=key_code,
                                  char_input=char_input)
                for parsed in bindings.values())
        if not bound and bindings:
            bound = default_key_suppressed(
                bindings, key_code=key_code,
                char_input=char_input)
        cache[cache_key] = bound
        return bound

    @staticmethod
    def _burst_key_text(key):
        """キーを本文テキストへ。(テキスト, key_code, char) か None。"""
        if isinstance(key, str) and len(key) == 1:
            code = ord(key)
            if code in (KEY_ENTER, KEY_RETURN):
                return "\n", code, None
            if code == KEY_TAB:
                return "\t", code, None
            if code >= 32 and code != 127:
                return key, -1, key
            return None
        if isinstance(key, int):
            if key in (KEY_ENTER, KEY_RETURN):
                return "\n", key, None
            if key == KEY_TAB:
                return "\t", key, None
        return None

    def _insert_burst_text(self, text):
        """まとめた本文入力を1回で挿入する (undo 1回)。

        マルチカーソル/矩形では既存の _multi_paste_text の分配
        規則 (行数とカーソル数が合えば1行ずつ、合わなければ
        全文を各カーソルへ) をそのまま使う。マクロ記録は
        再生・保存できるよう全文を1つの text 操作として残す。
        """
        if not text:
            return
        self._record_op(("text", text))
        if self._multi_active():
            self._multi_paste_text(text)
            return
        self._invalidate_transient_state(keep_mark=True)
        self.save_history()
        self._delete_selection_for_input()
        self._splice_lines_at_cursor(text.split("\n"))
        self.modified = True
        self._update_suggestions()

    def _try_coalesce_burst(self, first_text):
        """first_text の後ろに溜まった本文入力をまとめて挿入する。

        戻り値: (挿入したか, キューに何かあったか)。
        キューが空、または本文以外のキーだけだった場合は挿入
        せず False を返し、呼び出し側が first_text を従来経路で
        処理する (通常タイピングの挙動は変えない)。本文以外の
        キーやキーバインド対象キーで止まった場合は、そのキーを
        保留キーの先頭へ戻して次回ループで従来処理させる。
        """
        if not self._burst_coalesce_allowed(first_text):
            return False, False
        suggestion_active = bool(
            getattr(self, "suggestion_active", False))
        parts = [first_text]
        bound_cache = {}
        had_queued = False
        stop_key = None
        has_stop_key = False
        try:
            self.stdscr.nodelay(True)
            while len(parts) < self._BURST_MAX_KEYS:
                try:
                    key = self._get_wch()
                except curses.error:
                    break
                except KeyboardInterrupt:
                    # Ctrl+C として次回ループへ回し、集めた分は入れる
                    stop_key = CTRL_C
                    has_stop_key = True
                    had_queued = True
                    break
                had_queued = True
                classified = self._burst_key_text(key)
                if classified is None:
                    stop_key = key
                    has_stop_key = True
                    break
                text, key_code, char_input = classified
                # 候補表示中は Enter/Tab を候補確定に譲る
                if suggestion_active and text in ("\n", "\t"):
                    stop_key = key
                    has_stop_key = True
                    break
                if self._burst_key_bound(key_code, char_input,
                                          bound_cache):
                    stop_key = key
                    has_stop_key = True
                    break
                parts.append(text)
        finally:
            try:
                self.stdscr.nodelay(False)
                self.stdscr.timeout(-1)
            except (curses.error, AttributeError):
                pass
        if has_stop_key:
            pending = getattr(self, "_pending_keys", None)
            if pending is None:
                pending = self._pending_keys = []
            pending.insert(0, stop_key)
        if len(parts) < 2:
            return False, had_queued
        self._insert_burst_text("".join(parts))
        return True, True

    def insert_char_input(self, char_input):
        """通常文字入力。選択範囲があれば置換する。"""
        self._record_op(("text", char_input))
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if getattr(self, "_snippet_selection", False) \
                and self._snippet_replace_selection(char_input):
            return
        if self._multi_active():
            self._multi_insert_char(char_input)
            return
        sel = self.get_selection_range()
        if sel and sel[0] != sel[1]:
            self.save_history()
            self._delete_selection_for_input()
            line = self.buffer.lines[self.cursor_y]
            self.buffer.lines[self.cursor_y] = (
                line[:self.cursor_x] + char_input + line[self.cursor_x:])
            self.move_cursor(self.cursor_y, self.cursor_x + 1,
                             update_desired_x=True)
            self.modified = True
            self._update_suggestions()
            return
        if sel:
            self.mark_pos = None
        line = self.buffer.lines[self.cursor_y]
        next_char = line[self.cursor_x] if self.cursor_x < len(line) else ""
        if (self.config.get("auto_close_brackets", True)
                and char_input in AUTO_CLOSE_PAIRS.values()
                and next_char == char_input):
            self.move_cursor(self.cursor_y, self.cursor_x + 1,
                             update_desired_x=True)
        elif (self.config.get("auto_close_brackets", True)
                and char_input in AUTO_CLOSE_PAIRS
                and not (char_input in ('"', "'", '`')
                         and (line[:self.cursor_x].count(char_input) % 2 == 1
                              or (self.cursor_x > 0
                                  and line[self.cursor_x - 1].isalnum())))):
            self.save_history()
            closing = AUTO_CLOSE_PAIRS[char_input]
            self.buffer.lines[self.cursor_y] = (
                line[:self.cursor_x] + char_input + closing
                + line[self.cursor_x:])
            self.move_cursor(self.cursor_y, self.cursor_x + 1,
                             update_desired_x=True)
            self.modified = True
        else:
            self.save_history()
            self.buffer.lines[self.cursor_y] = (
                line[:self.cursor_x] + char_input + line[self.cursor_x:])
            self.move_cursor(self.cursor_y, self.cursor_x + 1,
                             update_desired_x=True)
            self.modified = True
        self._update_suggestions()

    def handle_enter_input(self, is_burst=False):
        """Enter 入力。選択置換と自動インデント (二重化防止)。"""
        self._record_op(("enter",))
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if getattr(self, "_snippet_selection", False) \
                and self._snippet_replace_selection("\n"):
            return
        if self._multi_active():
            cursors, _primary, _rect = self._gather_cursors()
            texts = []
            for cursor in cursors:
                indent = ""
                if self.config.get("auto_indent", True) \
                        and not is_burst:
                    match = re.match(
                        r'^(\s*)',
                        self.buffer.lines[cursor[0]])
                    indent = match.group(1) if match else ""
                texts.append("\n" + indent)
            self._multi_insert(texts)
            return
        self._invalidate_transient_state(keep_mark=True)
        self.save_history()
        self._delete_selection_for_input()
        line = self.buffer.lines[self.cursor_y]
        indent = ""
        suffix = line[self.cursor_x:]
        if self.config.get("auto_indent", True) and not is_burst:
            match = re.match(r'^(\s*)', line)
            indent = match.group(1) if match else ""
            if self.cursor_x < len(indent):
                # インデントの途中での改行: 残りの空白と二重にしない
                suffix = suffix[len(indent) - self.cursor_x:]
        self.buffer.lines.insert(self.cursor_y + 1, indent + suffix)
        self.buffer.lines[self.cursor_y] = line[:self.cursor_x]
        self.move_cursor(self.cursor_y + 1, len(indent),
                         update_desired_x=True)
        self.modified = True

    def handle_tab_input(self):
        """Tab 入力。ソフトタブは次のタブストップまで。

        選択範囲がある場合は選択を消して置換せず、選択行を
        インデントして選択を保持する (繰り返し Tab できる)。
        """
        self._record_op(("tab",))
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        tab_width = clamp_config_value(
            "tab_width", self._tab_width_value())
        if self._multi_active():
            # マルチカーソル中は各カーソルへタブ/空白を入れる
            # (選択行インデントは単一カーソル時のみ)
            cursors, _primary, _rect = self._gather_cursors()
            texts = []
            for cursor in cursors:
                if self._use_soft_tabs():
                    column = display_width_between(
                        self.buffer.lines[cursor[0]], 0,
                        min(cursor[1],
                            len(self.buffer.lines[cursor[0]])),
                        tab_width)
                    texts.append(
                        " " * (tab_width - (column % tab_width)))
                else:
                    texts.append("\t")
            self._multi_insert(texts)
            return
        sel = self.get_selection_range()
        if sel and sel[0] != sel[1] \
                and not getattr(self, "_snippet_selection", False):
            (start_y, _sx), (end_y, end_x) = sel
            if end_x == 0 and end_y > start_y:
                end_y -= 1
            indent = " " * tab_width \
                if self._use_soft_tabs() else "\t"
            indented = set()
            self.save_history()
            for y in range(start_y, end_y + 1):
                if self.buffer.lines[y].strip():
                    self.buffer.lines[y] = indent + self.buffer.lines[y]
                    indented.add(y)
            if not indented:
                # 空行だけ: 無変更。pending を破棄して modified も戻す
                self._flush_pending_history()
                return

            def _shift(pos):
                py, px = pos
                if py in indented and px > 0:
                    return (py, px + len(indent))
                return pos

            if self.mark_pos is not None:
                self.mark_pos = _shift(self.mark_pos)
            new_cursor = _shift((self.cursor_y, self.cursor_x))
            self.move_cursor(new_cursor[0], new_cursor[1],
                             update_desired_x=True)
            self.modified = True
            return
        self.save_history()
        self._delete_selection_for_input()
        if self._use_soft_tabs():
            column = display_width_between(
                self.buffer.lines[self.cursor_y], 0, self.cursor_x,
                tab_width)
            tab_spaces = " " * (tab_width - (column % tab_width))
        else:
            tab_spaces = "\t"
        line = self.buffer.lines[self.cursor_y]
        self.buffer.lines[self.cursor_y] = (
            line[:self.cursor_x] + tab_spaces + line[self.cursor_x:])
        self.move_cursor(self.cursor_y,
                         self.cursor_x + len(tab_spaces),
                         update_desired_x=True)
        self.modified = True

    def perform_copy(self):
        if self._multi_active():
            cursors, _primary, _rect = self._gather_cursors()
            texts = selection_texts(self.buffer.lines, cursors)
            if not any(texts):
                self.set_status("No selection to copy.", timeout=3)
                return
            # 各カーソルの選択を改行で繋いでコピーする。貼り付け時
            # にカーソル数と行数が合えば各カーソルへ配る。
            self._update_clipboard(
                "\n".join(texts).split("\n"), is_line=False)
            self.set_status(
                f"Copied {len(texts)} selection(s).", timeout=3)
            return
        sel = self.get_selection_range()
        if not sel or sel[0] == sel[1]:
            self.set_status("No selection to copy.", timeout=3)
            return
        start, end = sel
        lines = []
        if start[0] == end[0]:
            lines.append(self.buffer.lines[start[0]][start[1]:end[1]])
        else:
            lines.append(self.buffer.lines[start[0]][start[1]:])
            for i in range(start[0] + 1, end[0]):
                lines.append(self.buffer.lines[i])
            lines.append(self.buffer.lines[end[0]][:end[1]])
        
        # 選択範囲全体を1行としてコピーした場合（末尾が空文字なら行単位扱い）
        is_line = len(lines) > 1 and lines[-1] == ''
        self._update_clipboard(lines, is_line)
        self.set_status(f"Copied {len(lines) if not is_line else len(lines)-1} lines.", timeout=3)
        self.mark_pos = None
        self._snippet_selection = False

    def perform_cut(self):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if self._multi_active():
            cursors, primary, _rect = self._gather_cursors()
            texts = selection_texts(self.buffer.lines, cursors)
            if any(texts):
                self._update_clipboard(
                    "\n".join(texts).split("\n"), is_line=False)
                new_lines, new_cursors, new_primary = \
                    insert_texts(
                        self.buffer.lines, cursors, "",
                        primary_index=primary)
                self._multi_edit(
                    new_lines, new_cursors, new_primary)
                self.set_status(
                    f"Cut {len(texts)} selection(s).", timeout=2)
            else:
                # 選択なしは各カーソルの行をカットする
                rows = sorted({c[0] for c in cursors})
                self._update_clipboard(
                    [self.buffer.lines[y] for y in rows],
                    is_line=True)
                self._clear_snippet_session()
                self._clear_suggestions()
                self.save_history()
                remaining = [
                    line for y, line
                    in enumerate(self.buffer.lines)
                    if y not in rows] or [""]
                self.buffer.lines = remaining
                self._clear_multicursor()
                self.move_cursor(
                    min(rows[0], len(remaining) - 1), 0,
                    update_desired_x=True)
                self.modified = True
                self.set_status(
                    f"Cut {len(rows)} line(s).", timeout=2)
            return
        # 選択範囲自体はカット対象なので mark は残して失効させる
        sel = self.get_selection_range()
        if sel and sel[0] == sel[1]:
            # 空選択の Ctrl+K: 無変更 (行カットにも落とさない)
            self.mark_pos = None
            return
        if not sel and len(self.buffer.lines) == 1 \
                and not self.buffer.lines[0]:
            return
        self._invalidate_transient_state(keep_mark=True)
        self.save_history()
        if not sel:
            if len(self.buffer) > 0:
                line_content = self.buffer.lines.pop(self.cursor_y)
                if not self.buffer.lines: self.buffer.lines = [""]
                self.move_cursor(self.cursor_y, 0)
                self.modified = True
                self.set_status("Cut line.", timeout=2)
                self._update_clipboard([line_content], is_line=True)
            return

        self.perform_copy()
        start, end = sel
        if start[0] == end[0]:
            line = self.buffer.lines[start[0]]
            self.buffer.lines[start[0]] = line[:start[1]] + line[end[1]:]
        else:
            line_start = self.buffer.lines[start[0]][:start[1]]
            line_end = self.buffer.lines[end[0]][end[1]:]
            self._merge_line_endings(start[0], end[0])
            del self.buffer.lines[start[0]+1:end[0]+1]
            self.buffer.lines[start[0]] = line_start + line_end
        self.move_cursor(start[0], start[1])
        self.mark_pos = None
        self.modified = True
        self.set_status("Cut selection.", timeout=2)

    def perform_paste(self):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        # システムクリップボードとの同期を試みる
        self._sync_from_system_clipboard()

        if not self.clipboard or self.clipboard == [""]:
            sel = self.get_selection_range()
            if not sel or sel[0] == sel[1]:
                # 空貼り付けは無変更 (modified にしない)
                self.set_status("Clipboard empty.", timeout=3)
                return

        if getattr(self, "_snippet_selection", False) and \
                self._snippet_replace_selection(
                    "\n".join(self.clipboard)):
            self.set_status("Pasted from system clipboard.", timeout=2)
            return
        if self._multi_active():
            self._multi_paste_text("\n".join(self.clipboard))
            self.set_status("Pasted from system clipboard.", timeout=2)
            return
        self._invalidate_transient_state(keep_mark=True)
        self.save_history()
        self._delete_selection_for_input()
        self._splice_lines_at_cursor(list(self.clipboard) or [""])
        self.modified = True
        self.set_status("Pasted from system clipboard.", timeout=2)

    def _insert_text_at_cursor(self, text):
        """カーソル位置にテキストを挿入する（自動インデントなし）"""
        if not text: return
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if getattr(self, "_snippet_selection", False) \
                and self._snippet_replace_selection(text):
            return
        if self._multi_active():
            self._multi_paste_text(text)
            self.set_status("Pasted from terminal.", timeout=2)
            return
        self._invalidate_transient_state(keep_mark=True)
        self.save_history()
        self._delete_selection_for_input()
        lines = text.split('\n')
        self._splice_lines_at_cursor(lines)
        self.modified = True
        self.set_status(f"Pasted {len(lines)} lines from terminal.", timeout=2)

    def toggle_comment(self):
        self._clear_multicursor()
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if not self.buffer.lines: return
        # 選択範囲はコメント対象として使うので mark は残す
        self._invalidate_transient_state(keep_mark=True)
        
        # Get comment symbol
        rules = self.current_syntax_rules
        symbol = None
        if rules:
            symbol = rules.get("line_comment")
        
        if not symbol and rules and rules.get("no_comments"):
            self.set_status(
                "This language has no line comments.", timeout=3)
            return
        if not symbol:
            symbol = self._prompt_for_input("Comment symbol: ")
            if not symbol:
                self.set_status("Comment aborted.", timeout=2)
                return
            # Cache it in the current syntax rules for the session
            if self.current_tab.current_syntax_rules is None:
                self.current_tab.current_syntax_rules = {"line_comment": symbol}
            else:
                self.current_tab.current_syntax_rules["line_comment"] = symbol
            rules = self.current_tab.current_syntax_rules

        sel = self.get_selection_range()
        if sel:
            start, end = sel
            start_y, end_y = start[0], end[0]
            # If selection ends at the beginning of a line, don't include that line
            if end[1] == 0 and end_y > start_y:
                end_y -= 1
        else:
            start_y = end_y = self.cursor_y
        if all(not self.buffer.lines[y].strip()
               for y in range(start_y, end_y + 1)):
            # 空行だけ: コメント化するものがなく無変更
            return
        self.save_history()

        # Determine if we should comment or uncomment
        # Logic: if any line is NOT commented, comment all. Else uncomment all.
        pattern = re.compile(r'^\s*' + re.escape(symbol))
        any_not_commented = False
        for y in range(start_y, end_y + 1):
            if not pattern.match(self.buffer.lines[y]) and self.buffer.lines[y].strip():
                any_not_commented = True
                break
        
        for y in range(start_y, end_y + 1):
            line = self.buffer.lines[y]
            if not line.strip(): continue # Skip empty lines

            if any_not_commented:
                # Commenting: insert symbol after leading whitespace
                m = re.match(r'^(\s*)', line)
                indent_len = len(m.group(1)) if m else 0
                self.buffer.lines[y] = line[:indent_len] + symbol + line[indent_len:]
                if y == self.cursor_y and self.cursor_x >= indent_len:
                    self.cursor_x += len(symbol)
            else:
                # Uncommenting: remove symbol
                match = pattern.match(line)
                if match:
                    # Find where the symbol actually starts (match.end() - len(symbol))
                    symbol_start = match.end() - len(symbol)
                    self.buffer.lines[y] = line[:symbol_start] + line[match.end():]
                    if y == self.cursor_y and self.cursor_x > symbol_start:
                        self.cursor_x = max(symbol_start, self.cursor_x - len(symbol))
        
        self.modified = True
        self.desired_x = display_width_between(
            self.buffer.lines[self.cursor_y], 0, self.cursor_x,
            self._tab_width_value())
        self.set_status(("Commented" if any_not_commented else "Uncommented") + " lines.")

    def delete_line(self):
        self._clear_multicursor()
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if not self.buffer.lines: return
        if len(self.buffer.lines) == 1 and not self.buffer.lines[0]:
            # 空の1行だけ: 消すものがないので無変更
            return
        self._invalidate_transient_state()
        self.save_history()
        if len(self.buffer.lines) > 1:
            del self.buffer.lines[self.cursor_y]
            self.move_cursor(self.cursor_y, 0)
        else:
            self.buffer.lines[0] = ""
            self.move_cursor(0, 0)
        self.modified = True
        self.set_status("Deleted line.", timeout=3)

    # --- アップデート確認 ---
    def _start_update_check(self):
        """PyPIで新しい正式版が出ていないか、控えめに確認する。

        確認は起動時 (と check_updates を有効化したとき) にだけ走る。
        成功したら24時間、失敗したら1時間空けて起動し直すまで
        再確認しない。それ以外はキャッシュした最新版で判定する。
        ネットワーク確認はバックグラウンドスレッドで行い、UIは
        ブロックしない。
        """
        if not self.config.get("check_updates", True):
            return
        if getattr(self, "_update_check_running", False):
            # 実行中に再度呼ばれてもスレッドを増やさない
            # (状態ファイルの保存同士が競合する)。
            return
        state_path = os.path.join(get_config_dir(), "update_check.json")
        state = load_update_state(state_path)
        if not should_check_update(state.get("last_checked"), time.time(),
                                   last_failed=state.get("last_failed")):
            cached = state.get("latest_version")
            if update_available(VERSION, cached):
                self._pending_update_version = cached
            return
        self._update_check_running = True
        try:
            thread = threading.Thread(
                target=self._update_check_worker,
                args=(state_path,), daemon=True)
            thread.start()
        except Exception:
            self._update_check_running = False
            raise

    def _update_check_worker(self, state_path):
        try:
            self._update_check_worker_inner(state_path)
        finally:
            self._update_check_running = False

    def _update_check_worker_inner(self, state_path):
        latest = fetch_latest_stable_version(timeout=3)
        if latest is None:
            state = load_update_state(state_path)
            # last_checked は進めず last_failed を記録する
            # (翌日まで再確認できない状態にしない)
            if not save_update_state(state_path, state.get("last_checked"),
                                     state.get("latest_version"),
                                     last_failed=time.time()):
                self._queue_notice(
                    "Could not save update check state "
                    f"({state_path}).")
            cached = state.get("latest_version")
            if update_available(VERSION, cached):
                self._pending_update_version = cached
            else:
                self._queue_notice(update_check_failed_message())
            return
        if not save_update_state(state_path, time.time(), latest):
            self._queue_notice(
                "Could not save update check state "
                f"({state_path}).")
        if update_available(VERSION, latest):
            self._pending_update_version = latest

    def _maybe_show_update_notice(self):
        """確認結果が届いていれば、ステータスバーに一度だけ通知する。"""
        version = self._pending_update_version
        if not version:
            return
        if not self.config.get("check_updates", True):
            # 確認中に無効化されたら通知しない
            self._pending_update_version = None
            return
        # 他の重要なステータス表示中は上書きせず、次の機会に回す
        if self._status_busy():
            return
        self._pending_update_version = None
        self.set_status(
            update_notice_message(
                version,
                frozen=is_frozen_executable(),
                install_method=detect_install_method()),
            timeout=10)

    def _command_upgrade(self, *args):
        """'upgrade'コマンド: pip で caffee を最新正式版へ更新する。

        実行はバックグラウンドスレッドで行い、UIは固めない。
        完了/失敗はメインループでステータス表示する。
        """
        if self._reject_extra_args(args, "upgrade"):
            return
        if is_frozen_executable():
            self.set_status("Upgrade via pip is not available in the standalone binary. Download the new binary to update.", timeout=6)
            return
        guidance = upgrade_guidance_message(detect_install_method())
        if guidance:
            # pipx / uv の venv へ pip install しない
            self.set_status(guidance, timeout=6)
            return
        if self._upgrade_running:
            self.set_status("Upgrade already in progress...", timeout=3)
            return
        self._upgrade_running = True
        self.set_status("Upgrading caffee via pip...", timeout=10)
        thread = threading.Thread(target=self._upgrade_worker, daemon=True)
        thread.start()

    def _upgrade_worker(self):
        try:
            result = subprocess.run(
                build_upgrade_command(),
                capture_output=True, text=True, timeout=300,
                stdin=subprocess.DEVNULL, encoding="utf-8",
                errors="replace")
            self._pending_upgrade_result = parse_pip_upgrade_result(
                result.returncode, result.stdout, result.stderr)
        except subprocess.TimeoutExpired:
            self._pending_upgrade_result = (False, "Upgrade failed: timed out after 300s.")
        except Exception as e:
            self._pending_upgrade_result = (False, f"Upgrade failed: {e}")
        finally:
            self._upgrade_running = False

    def _maybe_show_upgrade_result(self):
        """':upgrade' の結果が届いていれば、ステータスバーに表示する。

        重要なステータス表示中は上書きせず次の機会に回す
        (自前の "Upgrading..." 表示だけは置き換えてよい)。
        """
        if self._pending_upgrade_result is None:
            return
        if self._status_busy() and not self.status_message.startswith(
                "Upgrading caffee"):
            return
        _ok, message = self._pending_upgrade_result
        self._pending_upgrade_result = None
        self.set_status(message, timeout=10)

    def set_status(self, msg, timeout=3):
        self.status_message = msg
        if not msg or timeout is None:
            self.status_expire_time = None
            return
        try:
            self.status_expire_time = datetime.datetime.now() \
                + datetime.timedelta(seconds=timeout)
        except Exception:
            self.status_expire_time = None

    def save_file(self, target_filename=None, make_backup=True):
        """保存する。成功したら True、中止・失敗なら False。"""
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=3)
            return False
        filename = target_filename or self.filename
        prompted = False
        if not filename:
            fn = self._prompt_for_input("Filename: ")
            if fn is not None and fn.strip():
                filename = fn.strip()
                prompted = True
            else:
                self.set_status("Aborted", timeout=2)
                return False
        filename = os.path.expanduser(filename)
        if os.path.isdir(filename):
            self.set_status(
                f"Cannot save: {filename} is a directory.", timeout=4)
            return False
        # シンボリックリンクはリンク先へ書き、リンク自体を残す
        write_path = os.path.realpath(filename) \
            if os.path.islink(filename) else filename
        if os.path.lexists(write_path):
            try:
                target_stat = os.stat(write_path)
            except OSError:
                target_stat = None
            if target_stat is not None \
                    and not stat.S_ISREG(target_stat.st_mode):
                # FIFO/デバイス/ソケット等を tmp+replace で通常
                # ファイルに置き換えてしまわない
                self.set_status(
                    f"Cannot save: {filename} is not a regular file.",
                    timeout=4)
                return False
        # 自分自身かどうかは別表記 (./file、symlink、/tmp の実体等)
        # でも判定できるよう realpath 基準で見る
        is_self = bool(self.filename) and \
            canonical_path(filename) == canonical_path(self.filename)
        # 無名バッファの保存先・saveas先が既存ファイルなら上書き確認する
        # (自分のファイルへの保存は確認しない)
        if (prompted or target_filename is not None) \
                and os.path.exists(filename) and not is_self:
            if not self._prompt_for_confirmation(
                    f"Overwrite {filename}? (y/n)"):
                self.set_status("Save cancelled.", timeout=2)
                return False

        # 自分自身への保存なら、:saveas ./file のような別表記でも
        # 外部変更チェックを行う
        if (is_self and self.file_mtime and os.path.exists(filename)):
            try:
                if os.path.getmtime(filename) != self.file_mtime:
                    if not self._prompt_for_confirmation(
                            "File changed on disk. Overwrite? (y/n)"):
                        self.set_status("Save cancelled.", timeout=2)
                        return False
            except OSError:
                pass
        orig_mode = None
        hard_linked = False
        if os.path.exists(write_path):
            try:
                orig_stat = os.stat(write_path)
                orig_mode = stat.S_IMODE(orig_stat.st_mode)
                hard_linked = orig_stat.st_nlink > 1
            except OSError:
                orig_mode = None
            if orig_mode is not None and not (orig_mode & 0o222):
                self.set_status(f"File is read-only: {filename}", timeout=4)
                return False

        # 保存時整形 (opt-in / EditorConfig) とフォーマッタ。
        # バッファ自体へ反映してから書く (保存内容と表示を一致させる)。
        ec = self._tab_editorconfig()
        trim = ec.get("trim_trailing_whitespace",
                      self.config.get(
                          "trim_trailing_whitespace_on_save", False))
        ensure_final = ec.get(
            "insert_final_newline",
            self.config.get("ensure_final_newline_on_save", False))
        if trim or ensure_final:
            new_lines, new_final = cleanup_on_save(
                self.buffer.lines, trim_trailing=bool(trim),
                ensure_final_newline=bool(ensure_final),
                final_newline=self.current_tab.final_newline)
            if new_lines != list(self.buffer.lines):
                self.save_history()
                self.buffer.lines = new_lines
            self.current_tab.final_newline = new_final
        _format_file_mode = None
        _format_warning = None
        if self.config.get("format_on_save", False):
            _cmd = command_for(self.config.get("formatters", {}),
                               filename, self._syntax_name(filename),
                               defaults=DEFAULT_FORMATTERS)
            if _cmd and "{filename}" in _cmd:
                _format_file_mode = _cmd  # 保存後に実行して読み直す
            elif _cmd:
                _text = join_content(
                    self.buffer.lines, self.current_tab.newline,
                    self.current_tab.final_newline,
                    getattr(self.current_tab, "line_endings", None))
                _formatted, _err = run_formatter(_cmd, _text, filename)
                if _err and _err.startswith("Formatter not found"):
                    # デフォルトのツールが入っていないだけなら
                    # 保存は止めず、警告として知らせる。
                    _format_warning = _err
                elif _err:
                    self.set_status(_err, timeout=5)
                    return False
                else:
                    self._apply_formatted_text(_formatted)
        # 元の文字コードで書けるか先に確かめる (書けない文字があれば
        # バックアップも書き込みもせず中止する)
        _content_for_encode = join_content(
            self.buffer.lines, self.current_tab.newline,
            self.current_tab.final_newline,
            getattr(self.current_tab, "line_endings", None))
        try:
            _encoded = encode_text(
                _content_for_encode,
                getattr(self.current_tab, "encoding", "utf-8"),
                getattr(self.current_tab, "bom", False))
        except UnicodeEncodeError as e:
            self.set_status(
                f"Cannot save as {encoding_label(getattr(self.current_tab, 'encoding', 'utf-8'))}: {e}",
                timeout=5)
            return False

        backup_warning = None
        try:
            backup_count = self.config.get("backup_count", 5)
            if make_backup and os.path.exists(write_path) and isinstance(backup_count, int) and backup_count > 0:
                try:
                    setting_dir = get_config_dir()
                    backup_subdir = self.config.get("backup_subdir", "backup")
                    if not isinstance(backup_subdir, str) or not backup_subdir:
                        backup_subdir = "backup"
                    backup_dir = os.path.join(setting_dir, backup_subdir)
                    os.makedirs(backup_dir, exist_ok=True)
                    timestamp = datetime.datetime.now().strftime('%Y%m%d%H%M%S%f')
                    # /a/b_c と /a_b/c のような衝突を避ける
                    existing_names = set(os.listdir(backup_dir))
                    bak_name = os.path.join(
                        backup_dir,
                        unique_backup_name(write_path, timestamp,
                                           existing_names))
                    shutil.copy2(write_path, bak_name)
                    # 新形式 (ハッシュ付き) だけを数える。旧形式や
                    # 別ファイルの同名バックアップを消さない。
                    # stem は経路表記に依らない実パス基準。
                    stem = backup_stem(write_path)
                    existing_backups = sorted(
                        os.path.join(backup_dir, name)
                        for name in os.listdir(backup_dir)
                        if name.startswith(stem + ".")
                        and name.endswith(".bak"))
                    if len(existing_backups) > backup_count:
                        for old_backup in existing_backups[:-backup_count]:
                            try: os.remove(old_backup)
                            except OSError: pass
                except (IOError, OSError) as e:
                    # 直後の Saved 表示に上書きされないよう保持し、
                    # 最終ステータスに含める
                    backup_warning = f"Backup warning: {e}"

            content = _encoded
            save_warning = write_file_bytes(write_path, content)

            self.filename = filename
            if _format_file_mode:
                _formatted, _err = run_formatter(
                    _format_file_mode, "", write_path)
                if _err:
                    backup_warning = _err
                elif _formatted is not None:
                    self._apply_formatted_text(_formatted)
            # 保存先の EditorConfig を読み直す (saveas 先の規約へ追随。
            # 文字コードはタブのものを維持する)
            if self.config.get("use_editorconfig", True):
                try:
                    self.current_tab.editorconfig = \
                        editorconfig_settings(filename)
                except Exception:
                    pass
            try:
                self.file_mtime = os.path.getmtime(write_path)
            except OSError:
                self.file_mtime = None
            self.current_syntax_rules = self.detect_syntax(filename)
            self.modified = False
            self.current_tab.mark_saved()
            self._record_recent_files([filename])
            self._update_tab_git_status(self.current_tab)
            saved_msg = f"Saved {len(self.buffer)} lines to {filename}."
            warnings = [w for w in (backup_warning, save_warning,
                                    _format_warning) if w]
            if warnings:
                saved_msg += f" ({'; '.join(warnings)})"
            self.set_status(saved_msg, timeout=5 if warnings else 3)

            if is_lsp_filename(filename) \
                    and getattr(self, "_lsp", None) is not None:
                _path = os.path.abspath(filename)
                _snapshot = self._lint_snapshot_key(self.current_tab)
                self._lsp.mark_saved(
                    _path,
                    join_content(
                        self.buffer.lines, self.current_tab.newline,
                        self.current_tab.final_newline,
                        getattr(self.current_tab,
                                "line_endings", None)),
                    _snapshot)
                self._lsp_synced[_path] = _snapshot
            if filename:
                csv_tab_name = f"csv://{os.path.basename(filename)}"
                for tab in self.tabs:
                    if tab.filename == csv_tab_name:
                        content_text = "\n".join(self.buffer.lines)
                        tab.buffer = Buffer(format_csv_to_table(content_text))
                        tab.final_newline = False
                        tab.mark_saved()
            return True
        except (IOError, OSError) as e:
            self.set_status(f"Error saving file: {e}", timeout=5)
            return False

    def select_all(self):
        self._clear_multicursor()
        had_mark = self.mark_pos is not None
        self._invalidate_transient_state()
        if had_mark:
            self.mark_pos = None
            self.set_status("Selection cleared.", timeout=2)
        else:
            last_y = len(self.buffer) - 1
            last_x = len(self.buffer[last_y]) if self.buffer.lines else 0
            self.mark_pos = (0, 0)
            self.move_cursor(last_y, last_x, update_desired_x=True)
            self.set_status("Selected all.", timeout=2)

    def goto_line(self):
        s = self._prompt_for_input("Goto line: ")
        if s is not None:
            try:
                n = int(s.strip())
                n = max(1, min(n, len(self.buffer)))
                self._invalidate_transient_state()
                self.move_cursor(n - 1, 0, update_desired_x=True)
                self.set_status(f"Goto {n}", timeout=2)
            except ValueError:
                self.set_status("Invalid line number.", timeout=2)
        else:
            self.set_status("Goto aborted.", timeout=2)

    def toggle_explorer(self):
        if self.show_explorer:
            if self.active_pane == 'explorer':
                self.show_explorer = False
                self.active_pane = 'editor'
            else:
                self.active_pane = 'explorer'
        else:
            self.show_explorer = True
            self.active_pane = 'explorer'
        self._ensure_cursor_visible()
        self.redraw_screen()

    def toggle_terminal(self):
        if self.show_terminal:
            if self.active_pane == 'terminal':
                self.show_terminal = False
                self.active_pane = 'editor'
            else:
                self.active_pane = 'terminal'
                if self.terminal and not self.terminal.is_alive():
                    self.terminal.restart()
        else:
            self.show_terminal = True
            self.active_pane = 'terminal'
            if self.terminal and not self.terminal.is_alive():
                self.terminal.restart()
        self._ensure_cursor_visible()
        self.redraw_screen()

    def toggle_relative_linenum(self):
        """相対行数表示のオン/オフを切り替える"""
        current_state = self.config.get("show_relative_linenum", False)
        self.config["show_relative_linenum"] = not current_state
        status = "ON" if not current_state else "OFF"
        self.set_status(f"Relative line numbers: {status}", timeout=2)

    def run_build_command(self):
        if not self.filename:
            self.set_status("Cannot run: No filename provided.")
            return
            
        # Run前に自動保存
        if self.modified:
            if not self.save_file():
                self.set_status("Build aborted: save failed.", timeout=4)
                return
            
        ext = os.path.splitext(self.filename)[1].lower()
        base = os.path.splitext(self.filename)[0]

        cmd_template = self.build_commands.get(ext)

        if cmd_template:
            cmd = cmd_template.format(filename=self.filename, base=base)
        else:
            self.set_status(f"No build command defined for {ext}")
            return

        if not self.show_terminal:
            self.toggle_terminal()
            
        self.active_pane = 'terminal'
        self.terminal.write_input(cmd + "\n")

    # 引数をファイルパスとして補完するコマンド
    _COMPLETION_FILE_COMMANDS = frozenset(
        {"open", "o", "saveas", "macro", "openall", "vsplit", "split"})

    def enter_command_mode(self):
        """コマンド入力モードを開始する"""
        command_str = self._prompt_for_input(
            ":", completer=self._complete_command)
        if command_str is not None:
            self.execute_command(command_str)

    @staticmethod
    def _openall_candidate_ok(candidate):
        """openall 補完候補として出してよいディレクトリか。

        隠し・node_modules 等の除外ディレクトリや symlink 経由の
        パスは :openall が拒否するので候補に出さない。
        """
        path = candidate.rstrip("/")
        if not path:
            return False
        for component in path.split("/"):
            if component in ("", ".", "..", "~"):
                continue
            if is_openall_excluded_root(component):
                return False
        expanded = os.path.expanduser(path)
        # 途中のコンポーネントが symlink の場合も拒否対象
        parts = expanded.split("/")
        prefix = "/" if expanded.startswith("/") else ""
        for part in parts:
            if part in ("", "."):
                continue
            prefix = os.path.join(prefix, part) if prefix else part
            if os.path.islink(prefix):
                return False
        return True

    def _complete_command(self, buffer, state, reverse=False):
        """コマンドモードのTab補完。(buffer, hint, state) を返す。"""
        if buffer != buffer.lstrip():
            return buffer, "", None
        if " " not in buffer:
            names = list(self.commands)
            word, candidates, index, state = complete_word(
                buffer, names, state, reverse=reverse)
            if len(candidates) == 1:
                return word + " ", "", None
            hint = format_completion_hint(
                candidates, index,
                max_width=max(10, self.width
                              - get_string_display_width(buffer) - 6))
            return word, hint, state

        cmd, _, rest = buffer.partition(" ")
        arg = rest.lstrip()
        head = buffer[:len(buffer) - len(arg)] if arg else buffer
        if cmd == "openall":
            # -r/--recursive/-- の後ろのディレクトリパスを補完する。
            # -- の後ろはフラグではなくディレクトリ名として扱う
            # (:openall -- -r は "-r" という名前のディレクトリ)。
            tail = rest
            after_dashdash = False
            while True:
                m = re.match(r"\s*(?:-r|--recursive)(\s+)(.*)\Z",
                             tail, re.DOTALL)
                if m and not after_dashdash:
                    tail = m.group(2)
                    continue
                m = re.match(r"\s*--(\s+)(.*)\Z", tail, re.DOTALL)
                if m and not after_dashdash:
                    after_dashdash = True
                    tail = m.group(2)
                    continue
                break
            arg = tail.lstrip()
            # tail が空白だけの場合はディレクトリ未入力
            if not tail.strip():
                arg = ""
            head = buffer[:len(buffer) - len(arg)] if arg else buffer
            if not after_dashdash and arg.startswith("-") \
                    and "/" not in arg:
                # フラグ自体の補完 (:openall - で -r/--recursive/-- 候補。
                # -- を候補に入れないと "--" が --recursive に化ける)
                word, candidates, index, state = complete_word(
                    arg, ["-r", "--recursive", "--"],
                    state, reverse=reverse)
                if len(candidates) == 1:
                    return head + word + " ", "", None
                hint = format_completion_hint(
                    candidates, index,
                    max_width=max(10, self.width
                                  - get_string_display_width(buffer) - 6))
                return head + word, hint, state
        if cmd in self._COMPLETION_FILE_COMMANDS:
            if arg.startswith(("'", '"')):
                return buffer, "", None
            candidates = path_completion_candidates(arg)
            if cmd == "openall":
                # ディレクトリだけを候補にし、openall が拒否する
                # 隠し/node_modules/symlink ディレクトリは出さない
                candidates = [
                    c for c in candidates if c.endswith("/")
                    and self._openall_candidate_ok(c)]
            if state is not None and arg.endswith("/") \
                    and state.get("candidates") == [arg]:
                # 一意ディレクトリへ補完済み: 次のTabで中身を補完する
                state = None
            elif cmd != "openall" and not reverse \
                    and state is not None \
                    and state.get("index") is not None \
                    and arg.endswith("/") \
                    and state.get("last_word") == arg \
                    and arg in (state.get("candidates") or []):
                # 巡回でディレクトリを選んだ状態でTabを押したら、
                # 次の候補へ進まずその中へ降りる (Shift+Tab で
                # 逆順巡回に戻れる)。openall はディレクトリ自体が
                # 対象なので巡回を続ける。
                state = None
            word, candidates, index, state = complete_word(
                arg, candidates, state, reverse=reverse)
            if len(candidates) == 1 and word.endswith("/"):
                # ディレクトリで止まらず、次のTabで中へ進める
                return head + word, "", None
            if len(candidates) == 1 and not word.endswith("/"):
                return head + word + " ", "", None
            hint = format_completion_hint(
                candidates, index,
                max_width=max(10, self.width
                              - get_string_display_width(buffer) - 6))
            return head + word, hint, state
        if " " in arg:
            return buffer, "", None
        if cmd == "snippet":
            candidates = list(self._current_snippets())
        elif cmd == "set":
            candidates = list(DEFAULT_CONFIG) + [
                f"colors.{name}"
                for name in DEFAULT_CONFIG.get("colors", {})]
        elif cmd == "template":
            candidates = list(self.config.get("templates", {}))
        else:
            return buffer, "", None
        word, candidates, index, state = complete_word(
            arg, candidates, state, reverse=reverse)
        if len(candidates) == 1:
            return head + word + " ", "", None
        hint = format_completion_hint(
            candidates, index,
            max_width=max(10, self.width
                              - get_string_display_width(buffer) - 6))
        return head + word, hint, state

    def execute_command(self, command_str):
        """コマンド文字列を解釈して実行する"""
        if not command_str.strip():
            return
        stripped = command_str.strip()
        cmd = stripped.split(None, 1)[0]
        rest = stripped[len(cmd):].strip()
        # ファイル名を取るコマンドは、空白入りパスをそのまま1引数として渡す
        if cmd in ('open', 'o', 'saveas', 'macro', 'grep', 'openall',
                   'find', 'replace', 'replaceall', 'vsplit', 'split'):
            args = [rest] if rest else []
            # 検索系は引用符を引数解釈側で処理するのでここでは剥がさない
            if (cmd in ('open', 'o', 'saveas', 'macro', 'vsplit', 'split')
                    and len(args) == 1 and len(args[0]) >= 2
                    and args[0][0] == args[0][-1]
                    and args[0][0] in ('"', "'")):
                args = [args[0][1:-1]]
        else:
            try:
                parts = shlex.split(stripped)
            except ValueError:
                parts = stripped.split()
            args = parts[1:]

        if cmd != "record":
            self._record_op(("command", stripped))
        if cmd in self.commands:
            try:
                self.commands[cmd](*args)
            except Exception as e:
                self.set_status(f"Command error: {e}", timeout=4)
        else:
            self.set_status(f"Unknown command: {cmd}", timeout=3)

    # --- Command Methods ---
    def _reject_extra_args(self, args, usage):
        """余分な引数があれば Usage を表示して True (生エラーを出さない)。"""
        if args:
            self.set_status(f"Usage: {usage}", timeout=3)
            return True
        return False

    def _command_dup(self, *args):
        if not self._reject_extra_args(args, "dup"):
            self.duplicate_current_line(1)

    def _command_moveup(self, *args):
        if not self._reject_extra_args(args, "moveup"):
            self.move_current_line(-1)

    def _command_movedown(self, *args):
        if not self._reject_extra_args(args, "movedown"):
            self.move_current_line(1)

    def _command_moveleft(self, *args):
        if not self._reject_extra_args(args, "moveleft"):
            self._move_current_tab(self.active_tab_idx - 1)

    def _command_moveright(self, *args):
        if not self._reject_extra_args(args, "moveright"):
            self._move_current_tab(self.active_tab_idx + 1)

    def _command_open(self, filename=None, *args, _bulk=False):
        """'open'コマンド: 新しいファイルを開く。成功したら True。

        _bulk=True (:openall 用) では最近ファイル・git状態・
        ステータス表示を個別に更新しない (呼び出し側が一括後に
        1回だけ更新する)。
        """
        if args or not filename:
            self.set_status("Usage: open <filename>", timeout=3)
            return False
        filename = os.path.expanduser(filename)

        # symlink / 別表記でも同一ファイルなら既存タブへ切り替える
        canon = canonical_path(filename)
        for i, tab in enumerate(self.tabs):
            if tab.filename and "://" not in tab.filename \
                    and canonical_path(tab.filename) == canon:
                self._session_restore_pending = False
                self._activate_tab(i)
                if not _bulk:
                    self.set_status(f"Switched to already open file: {filename}", timeout=3)
                return True

        _full = self.load_file_full(filename)
        new_lines, err = _full["lines"], _full["error"]
        nl, final_nl, endings = (_full["newline"],
                                 _full["final_newline"],
                                 _full["line_endings"])
        if err:
            if not _bulk:
                self.set_status(err, timeout=4)
            return False
        mtime = None
        try: mtime = os.path.getmtime(filename)
        except OSError: pass
        rules = self.detect_syntax(filename)
        new_tab = EditorTab(Buffer(new_lines), filename, rules, mtime)
        new_tab.newline = nl
        new_tab.final_newline = final_nl
        new_tab.line_endings = endings
        self._apply_file_metadata(new_tab, _full)
        new_tab.mark_saved()
        if not _bulk:
            self._update_tab_git_status(new_tab)
        current = self.current_tab
        if (not current.filename and not current.modified
                and not getattr(current, "pinned", False)
                and current.buffer.lines == [""] and not current.read_only):
            # 空の無名タブは差し替えて再利用する (状態残留を防ぐ)
            self.tabs[self.active_tab_idx] = new_tab
        else:
            self.tabs.append(new_tab)
            self._activate_tab(len(self.tabs) - 1)
        self._session_restore_pending = False
        if not _bulk:
            self._record_recent_files([filename])
            self.set_status(f"Opened {filename}", timeout=3)
        return True

    def _open_all_in_directory(self, directory, recursive=False,
                               only_files=None):
        """directory 内のファイルを全部タブで開く。1件以上開いたら True。

        実際に開けるファイルだけを候補にする (バイナリ・既開等は
        上限・確認件数に含めない)。件数・合計サイズの絶対上限を
        超えたら拒否する。
        only_files を渡すとそのファイルだけを対象にする
        (ファイラーの絞り込み表示から開く場合)。
        """
        if os.path.islink(directory):
            self.set_status(
                f"Refusing to open all in a symlinked directory: "
                f"{directory}", timeout=4)
            return False
        if not os.path.isdir(directory):
            self.set_status(f"Not a directory: {directory}", timeout=3)
            return False
        if is_openall_excluded_root(directory):
            self.set_status(
                f"Refusing to open all in excluded directory: "
                f"{directory}", timeout=4)
            return False
        already = {
            canonical_path(tab.filename)
            for tab in self.tabs if tab.filename and "://" not in tab.filename
        }
        if only_files is not None:
            candidates = []
            skipped = 0
            total_size = 0
            seen_only = set()
            for path in only_files:
                name = os.path.basename(path)
                # 除外対象・既に開いているものは上限判定に含めない
                if name.startswith(".") or is_secret_filename(name) \
                        or os.path.islink(path) \
                        or not os.path.isfile(path):
                    skipped += 1
                    continue
                canon = canonical_path(path)
                if canon in already or canon in seen_only:
                    skipped += 1
                    continue
                try:
                    size = os.path.getsize(path)
                except OSError:
                    skipped += 1
                    continue
                if self.config.get("respect_gitignore", True) and \
                        Gitignore(".").is_ignored(path):
                    skipped += 1
                    continue
                if size > OPENALL_MAX_FILE_SIZE \
                        or not openall_file_ok(path):
                    skipped += 1
                    continue
                if len(candidates) >= OPENALL_MAX_FILES or \
                        total_size + size > OPENALL_MAX_TOTAL_SIZE:
                    self.set_status(
                        "Too many files to open at once "
                        f"(limit {OPENALL_MAX_FILES} files / "
                        f"{OPENALL_MAX_TOTAL_SIZE // (1024 * 1024)}MB).",
                        timeout=4)
                    return False
                seen_only.add(canon)
                candidates.append((path, size))
                total_size += size
            candidates.sort()
        else:
            candidates, skipped, limit_error = \
                collect_openall_candidates(
                    directory, recursive, exclude_paths=already,
                    respect_gitignore=self.config.get(
                        "respect_gitignore", True))
            if limit_error:
                self.set_status(limit_error, timeout=4)
                return False
        seen = set()
        to_open = []
        for path, _size in candidates:
            canon = canonical_path(path)
            if canon in already or canon in seen:
                skipped += 1
                continue
            seen.add(canon)
            to_open.append(path)
        if not to_open:
            self.set_status(
                f"No files to open in {directory} ({skipped} skipped)",
                timeout=3)
            return False
        # 候補は実際に開けるものだけに絞ってあるので、確認件数は
        # 実数と一致する (バイナリ・既開ファイルは含まない)
        if len(to_open) > OPENALL_CONFIRM_THRESHOLD:
            if not self._prompt_for_confirmation(
                    f"Open {len(to_open)} files as tabs? (y/n)"):
                self.set_status("Openall cancelled.", timeout=2)
                return False
        opened_paths = []
        for path in to_open:
            if not openall_file_ok(path):
                skipped += 1
                continue
            if self._command_open(path, _bulk=True):
                opened_paths.append(path)
            else:
                skipped += 1
        if opened_paths:
            # 最近ファイルと git 状態は一括後に1回だけ更新する
            self._record_recent_files(opened_paths)
            opened_tabs = []
            by_canon = {}
            for i, tab in enumerate(self.tabs):
                if tab.filename and "://" not in tab.filename:
                    by_canon.setdefault(canonical_path(tab.filename), i)
            for path in opened_paths:
                idx = by_canon.get(canonical_path(path))
                if idx is not None:
                    opened_tabs.append(self.tabs[idx])
            self._update_tabs_git_status(opened_tabs)
            # アクティブタブは先頭ファイルにする
            first_idx = by_canon.get(canonical_path(opened_paths[0]))
            if first_idx is not None:
                self._activate_tab(first_idx)
        self.set_status(
            f"Opened {len(opened_paths)} files ({skipped} skipped)",
            timeout=4)
        return bool(opened_paths)

    def _command_openall(self, rest=""):
        """'openall'コマンド: ディレクトリ内のファイルを全部タブで開く。"""
        options, error = parse_openall_command(rest)
        if error:
            self.set_status(error, timeout=3)
            return False
        return self._open_all_in_directory(
            os.path.expanduser(options["directory"]),
            recursive=options["recursive"])

    def _command_save(self, *args):
        """'save'コマンド: 現在のファイルを保存"""
        if self._reject_extra_args(args, "save"):
            return
        self.save_file()

    def _command_saveas(self, filename=None, *args):
        """'saveas'コマンド: 名前を付けて保存 (上書き確認は save_file 共通)"""
        if args or not filename:
            self.set_status("Usage: saveas <filename>", timeout=3)
            return
        self.save_file(target_filename=os.path.expanduser(filename))

    def _command_explorer_width(self, width=None, *args):
        if self._reject_extra_args(args, "expw [width]"):
            return
        """'expw'コマンド: エクスプローラーの幅を設定"""
        if width is None:
            self.set_status(f"Current explorer_width: {self.explorer_width}", timeout=3)
            return
        try:
            self.explorer_width = clamp_config_value(
                "explorer_width", int(width))
            self.config["explorer_width"] = self.explorer_width
            self.set_status(f"Explorer width set to {self.explorer_width}")
            self.redraw_screen()
        except ValueError:
            self.set_status("Invalid width value.", timeout=3)

    def _command_terminal_height(self, height=None, *args):
        if self._reject_extra_args(args, "termh [height]"):
            return
        """'termh'コマンド: ターミナルの高さを設定"""
        if height is None:
            self.set_status(f"Current terminal_height: {self.terminal_height}", timeout=3)
            return
        try:
            self.terminal_height = clamp_config_value(
                "terminal_height", int(height))
            self.config["terminal_height"] = self.terminal_height
            if getattr(self, "terminal", None) is not None:
                self.terminal.height = self.terminal_height
            self.set_status(f"Terminal height set to {self.terminal_height}")
            self.redraw_screen()
        except ValueError:
            self.set_status("Invalid height value.", timeout=3)

    def _command_undo(self, *args):
        """'undo'コマンド: 元に戻す"""
        if self._reject_extra_args(args, "undo"):
            return
        self.undo()

    def _command_redo(self, *args):
        """'redo'コマンド: やり直し"""
        if self._reject_extra_args(args, "redo"):
            return
        self.redo()

    def _command_goto(self, line=None, *args):
        """'goto'コマンド: 指定行へ移動"""
        if args:
            self.set_status("Usage: goto [line]", timeout=3)
            return
        if line is None:
            self.goto_line()
        else:
            try:
                n = int(line)
                n = max(1, min(n, len(self.buffer)))
                self._invalidate_transient_state()
                self.move_cursor(n - 1, 0, update_desired_x=True)
                self.set_status(f"Goto {n}", timeout=2)
            except ValueError:
                self.set_status("Invalid line number.", timeout=2)

    def _command_copy(self, *args):
        """'copy'コマンド: 選択範囲をコピー"""
        if self._reject_extra_args(args, "copy"):
            return
        self.perform_copy()

    def _command_paste(self, *args):
        """'paste'コマンド: クリップボードから貼り付け"""
        if self._reject_extra_args(args, "paste"):
            return
        self.perform_paste()

    def _command_close(self, *args):
        """'close'コマンド: 現在のタブを閉じる"""
        if self._reject_extra_args(args, "close"):
            return
        if self.close_current_tab():
            self.should_exit = True

    def _command_find(self, rest=None):
        """'find'コマンド: 検索を開始する。

        使い方: :find [query]。バックスラッシュは保持される
        (:find \\d+)。空白を含む語は引用符で囲む (:find "foo bar")。
        引数が多すぎる場合は警告して何もしない。
        """
        args, error = parse_command_args(rest or "")
        if error:
            self.set_status(error, timeout=3)
            return
        if len(args) > 1:
            self.set_status(
                'Usage: find [query]  (quote queries with spaces: '
                'find "foo bar")', timeout=4)
            return
        if args:
            self.search_query = args[0]
            self._open_search(focus="search")
            self._record_search_history()
        else:
            self._open_search(focus="search")

    def _command_replace(self, rest=None):
        """'replace'コマンド: 置換UIを開く。

        使い方: :replace [old [new]]。new を省略した場合は
        前回の置換文字列を引き継がず空にする (誤って古い文字列で
        置換しないため)。削除したい場合は :replace old ""。
        """
        args, error = parse_command_args(rest or "")
        if error:
            self.set_status(error, timeout=3)
            return
        if len(args) > 2:
            self.set_status(
                'Usage: replace [old [new]]  (quote arguments with '
                'spaces)', timeout=4)
            return
        if not args:
            self._open_search(focus="search")
            return
        self.search_query = args[0]
        self.replace_query = args[1] if len(args) == 2 else ""
        self._open_search(focus="replace")

    def _command_grep(self, rest=None):
        """'grep'コマンド: ファイル横断検索して結果からジャンプする。

        使い方: :grep [-r] [-s] [-w] <query>
        デフォルトはリテラル・大文字小文字を区別しない。
        -r 正規表現、-s 大文字小文字を区別、-w 単語単位。
        ripgrep があれば候補列挙に使い、なければ Python 走査。
        どちらの経路でも対象・判定は同じ (caffee_search 参照)。
        現在のタブの検索状態 (クエリ・結果・トグル) は変更しない。
        """
        options, error = parse_grep_command(rest or "")
        if error:
            self.set_status(error, timeout=3)
            return
        results, truncated, error = grep_search(
            ".", options["query"], regex=options["regex"],
            case_sensitive=options["case_sensitive"],
            whole_word=options["whole_word"],
            respect_gitignore=self.config.get(
                "respect_gitignore", True))
        if error and not results:
            self.set_status(error, timeout=4)
            return
        # 不正な正規表現は履歴に残さない (ここまで来たら有効なクエリ)
        self._record_search_history(
            query=options["query"], regex=options["regex"],
            case_sensitive=options["case_sensitive"],
            whole_word=options["whole_word"])
        if not results:
            self.set_status(f"No matches for '{options['query']}'", timeout=3)
            return
        items = [f"{path}:{lineno}:{col + 1}: {text.strip()}"
                 for path, lineno, col, text in results]
        title = f"--- Grep: {options['query']} ({len(results)} matches"
        title += ", truncated" if truncated else ""
        title += f"; {error})" if error else ")"
        idx = self._select_from_list(title, items, return_index=True)
        if idx is None:
            return
        path, lineno, col, _text = results[idx]
        self._record_jump()
        if self._command_open(path):
            self.move_cursor_to(max(0, lineno - 1), col)
            if self.search_mode:
                # 開いたタブで検索UIが開いたままなら起点を合わせる
                self.current_tab.search_origin = (
                    max(0, lineno - 1), col)
                self.current_tab.search_jumped = True
            self._record_jump()
            self.set_status(f"{path}:{lineno}:{col + 1}", timeout=3)

    def _command_replaceall(self, rest=None):
        """'replaceall'コマンド: 全マッチを確認付きで一括置換する。

        使い方: :replaceall <old> <new>。new は必須で、削除する
        場合は :replaceall old "" と明示する (省略時に前回の
        置換文字列や空文字で勝手に置換しない)。引数なしの場合は
        現在の検索UIの状態を使う。
        """
        args, error = parse_command_args(rest or "")
        if error:
            self.set_status(error, timeout=3)
            return
        if len(args) > 2:
            self.set_status(
                'Usage: replaceall <old> <new>  (quote arguments with '
                'spaces)', timeout=4)
            return
        if len(args) == 1:
            self.set_status(
                'Usage: replaceall <old> <new>  '
                '(use replaceall <old> "" to delete)', timeout=4)
            return
        if len(args) == 2:
            self.search_query, self.replace_query = args
        elif not self.search_query:
            self.set_status("Usage: replaceall <old> <new>", timeout=3)
            return
        self._replace_all()

    def _command_delcomm(self, *args):
        """'delcomm' command: Delete all comments in the current buffer.

        文字列内のコメント記号は消さない。コメント概念のない言語
        (Markdown/JSON/テキスト等) では実行しない。行末空白は変えない。
        """
        if self._reject_extra_args(args, "delcomm"):
            return
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if not self.buffer.lines:
            return
        result = delete_comments(self.buffer.lines,
                                 self.current_syntax_rules)
        if result is None:
            self.set_status(
                "No comment syntax for this language; nothing deleted.",
                timeout=3)
            return
        new_lines, count = result
        if new_lines == list(self.buffer.lines):
            self.set_status("No comments found.", timeout=2)
            return
        self._invalidate_transient_state()
        self.save_history()
        self.buffer.lines = new_lines
        self.modified = True
        self.mark_pos = None
        self.search_results = []
        self.active_search_idx = -1
        self.move_cursor(self.cursor_y, self.cursor_x,
                         update_desired_x=True)
        self._ensure_cursor_visible()
        self.set_status(
            f"Deleted comments from {count} lines.", timeout=3)


    # --- 選択範囲変換 / ブックマーク / ジャンプ / 外部ツール / 記録 ---
    def _command_transform(self, kind, *args):
        """選択範囲 (なければ現在行) へ変換を適用する。

        sort/unique/join/trim は行単位、upper/lower/title は
        選択範囲の文字単位 (選択がなければ現在行全体)。
        :sort desc で降順。
        """
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if kind == "sort" and args and args[0] in ("desc", "-r", "reverse"):
            kind = "sort-desc"
            args = args[1:]
        if self._reject_extra_args(args, kind):
            return
        sel = self.get_selection_range()
        if kind in ("upper", "lower", "title") and sel and sel[0] != sel[1]:
            (sy, sx), (ey, ex) = sel
            lines = list(self.buffer.lines)
            if sy == ey:
                segment = lines[sy][sx:ex]
                lines[sy] = lines[sy][:sx] + transform_lines(
                    [segment], kind)[0] + lines[sy][ex:]
            else:
                middle = transform_lines(lines[sy:ey + 1], kind)
                middle[0] = lines[sy][:sx] + middle[0][sx:]
                middle[-1] = middle[-1][:ex] + lines[ey][ex:]
                lines[sy:ey + 1] = middle
            new_lines = lines
            start_y, end_y = sy, ey
        else:
            if sel and sel[0] != sel[1]:
                start_y, end_y = sel[0][0], sel[1][0]
                if sel[1][1] == 0 and end_y > start_y:
                    end_y -= 1
            else:
                start_y = end_y = self.cursor_y
            segment = transform_lines(
                self.buffer.lines[start_y:end_y + 1], kind)
            new_lines = (list(self.buffer.lines[:start_y]) + segment
                         + list(self.buffer.lines[end_y + 1:]))
        if new_lines == list(self.buffer.lines):
            self.set_status("No change.", timeout=2)
            return
        self._invalidate_transient_state()
        self.save_history()
        self.buffer.lines = new_lines
        self.modified = True
        self.mark_pos = None
        self.move_cursor(min(start_y, len(new_lines) - 1), 0,
                         update_desired_x=True)
        self.set_status(f"{kind}: {end_y - start_y + 1} line(s).",
                        timeout=2)

    def _command_bookmark(self, *args):
        """bookmark [next|prev|list]。引数なしで現在行を切り替える。"""
        key = self._bookmark_key()
        if not args:
            added = self.bookmarks.toggle(key, self.cursor_y)
            self.set_status(
                f"Bookmark {'set' if added else 'removed'}: "
                f"line {self.cursor_y + 1}", timeout=2)
            return
        if args[0] in ("next", "prev"):
            line = self.bookmarks.next_line(
                key, self.cursor_y,
                1 if args[0] == "next" else -1)
            if line is None:
                self.set_status("No bookmarks in this file.", timeout=2)
                return
            self._record_jump()
            self.move_cursor_to(min(line, len(self.buffer) - 1), 0)
            self._record_jump()
            return
        if args[0] == "list":
            self._command_bookmarks()
            return
        self.set_status("Usage: bookmark [next|prev|list]", timeout=3)

    def _command_bookmarks(self, *args):
        entries = self.bookmarks.all_entries()
        if not entries:
            self.set_status("No bookmarks.", timeout=2)
            return
        items = []
        for key, line in entries:
            name = os.path.basename(key) if not key.startswith("tab:") \
                else "(unnamed)"
            items.append(f"{name}:{line + 1}")
        deleted = []

        def delete_bookmark(idx):
            key, line = entries[idx]
            if not self.bookmarks.remove(key, line):
                return False
            del entries[idx]
            deleted.append((key, line))
            return True

        idx = self._select_from_list("--- Bookmarks", items,
                                     return_index=True,
                                     on_delete=delete_bookmark)
        if idx is None:
            if deleted:
                self.set_status(
                    f"Bookmark removed: {len(deleted)}", timeout=2)
            return
        key, line = entries[idx]
        self._record_jump()
        if self._jump_to((key, line, 0)):
            self._record_jump()

    def _command_jumpback(self, *args):
        if self._reject_extra_args(args, "jumpback"):
            return
        pos = self.jump_history.back(self._current_pos())
        if pos is None or not self._jump_to(pos):
            self.set_status("No earlier position.", timeout=2)

    def _command_jumpforward(self, *args):
        if self._reject_extra_args(args, "jumpforward"):
            return
        pos = self.jump_history.forward()
        if pos is None or not self._jump_to(pos):
            self.set_status("No later position.", timeout=2)

    def _apply_formatted_text(self, text):
        """整形後テキストをバッファへ反映しカーソル位置を保つ。"""
        lines, _nl, final_nl, _endings = split_content_detailed(text)
        if lines == list(self.buffer.lines) and \
                final_nl == self.current_tab.final_newline:
            return False
        cursor = (self.cursor_y, self.cursor_x)
        self.buffer.lines = lines
        self.current_tab.final_newline = final_nl
        self.cursor_y = max(0, min(cursor[0], len(lines) - 1))
        self.cursor_x = max(0, min(
            cursor[1], len(lines[self.cursor_y])))
        return True

    def _syntax_name(self, filename=None):
        """formatters/linters の言語キー用の言語名を返す。

        syntax_rules の辞書自体には言語名が入っていないので、
        ファイル名から逆引きする (プラグイン登録ルールも対象)。
        """
        rules = self.current_syntax_rules or {}
        name = rules.get("name") or rules.get("language")
        if name:
            return name
        filename = filename or self.filename
        if not filename:
            return None
        base = os.path.basename(filename)
        by_name = {
            "Makefile": "makefile", "makefile": "makefile",
            "GNUmakefile": "makefile",
            ".bashrc": "shell", ".zshrc": "shell",
            ".bash_profile": "shell", ".zprofile": "shell",
        }
        if base in by_name:
            return by_name[base]
        ext = os.path.splitext(filename)[1].lower()
        for lang, lang_rules in (
                getattr(self, "syntax_rules", None)
                or DEFAULT_SYNTAX_RULES).items():
            if ext in lang_rules.get("extensions", []):
                return lang
        return None

    def _command_format(self, *args):
        if self._reject_extra_args(args, "format"):
            return
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        command = command_for(self.config.get("formatters", {}),
                              self.filename, self._syntax_name(),
                              defaults=DEFAULT_FORMATTERS)
        if not command:
            self.set_status(
                "No formatter for this file type (setting.json: formatters).",
                timeout=4)
            return
        if "{filename}" in command:
            if not self.filename or self.modified:
                self.set_status(
                    "Save first: this formatter rewrites the file.",
                    timeout=3)
                return
            formatted, error = run_formatter(command, "", self.filename)
        else:
            text = join_content(
                self.buffer.lines, self.current_tab.newline,
                self.current_tab.final_newline,
                getattr(self.current_tab, "line_endings", None))
            formatted, error = run_formatter(
                command, text, self.filename)
        if error:
            self.set_status(error, timeout=5)
            return
        self.save_history()
        if self._apply_formatted_text(formatted):
            self.modified = True
            self.set_status("Formatted.", timeout=2)
        else:
            self._flush_pending_history()
            self.set_status("Already formatted.", timeout=2)

    def _command_lint(self, *args):
        if self._reject_extra_args(args, "lint"):
            return
        if self._lsp_active_for(self.current_tab):
            # LSP診断と二重表示しない。lintはLSPが落ちたときの代替。
            count = len(getattr(self.current_tab, "diagnostics", []))
            self.set_status(
                f"LSP diagnostics active ({count} problem(s)). "
                ":problems for next.", timeout=3)
            return
        command = command_for(self.config.get("linters", {}),
                              self.filename, self._syntax_name(),
                              defaults=DEFAULT_LINTERS)
        if not command:
            self.set_status(
                "No linter for this file type (setting.json: linters).",
                timeout=4)
            return
        if "{filename}" in command and not self.filename:
            self.set_status("Save first: this linter needs a file.",
                            timeout=3)
            return
        diagnostics, error = run_linter(command, self.filename)
        tab = self.current_tab
        self._apply_lint_result(tab, diagnostics, error,
                                always_notify=True)
        if not error and not tab.modified:
            # 保存済み内容への手動lintは自動lint済みとして扱い、
            # 直後に同じ内容を自動で再実行しない。未保存の変更が
            # ある場合はディスク上の内容への診断なので対象外。
            tab._auto_lint_done_snapshot = \
                self._lint_snapshot_key(tab)

    def _lint_snapshot_key(self, tab):
        """バッファ内容の識別子 (編集のたびに変わる)。"""
        lines = tab.buffer.lines
        return (id(lines), getattr(lines, "version", 0), tab.filename)

    def _apply_lint_result(self, tab, diagnostics, error,
                           always_notify=False, allow_notify=True):
        """lint結果をタブへ反映する。再描画が要れば True。

        一覧は出さない。問題行は下線・行番号の色・行末
        メッセージで分かるので、赤いメッセージバーに件数と
        最初の問題行を数秒出すだけにして作業を止めない。
        自動lint (always_notify=False) では、前回と結果が
        変わったときだけ通知し、毎回騒がない。
        """
        is_current = bool(getattr(self, "tabs", None)) and \
            tab is self.current_tab
        if error:
            already = getattr(tab, "_auto_lint_error", None) == error
            tab._auto_lint_error = error
            if allow_notify and is_current and \
                    (always_notify or not already) and \
                    (always_notify or not self._status_busy()):
                self.set_status(error, timeout=5)
                return True
            return False
        tab._auto_lint_error = None
        changed = diagnostics_signature(
            getattr(tab, "diagnostics", [])) != \
            diagnostics_signature(diagnostics)
        tab.diagnostics = diagnostics
        tab._lsp_diagnostics_active = False
        if not allow_notify or not is_current:
            return changed and is_current
        if not always_notify and (not changed or self._status_busy()):
            return changed
        if not diagnostics:
            self.set_status("Lint: no problems.", timeout=3)
            return True
        first = min(diagnostics,
                    key=lambda d: (d["line"], d["col"]))
        self.set_status(
            f"■ Lint: {len(diagnostics)} problem(s) — "
            f"line {first['line'] + 1}:{first['col'] + 1} "
            f"{diagnostic_inline_text(first)}"
            "  (:problems for next)",
            timeout=4)
        return True

    def _maybe_auto_lint(self, now=None):
        """auto_lint_interval 秒ごとに背景でlintをチェックする。

        デフォルト (0) はオフ。編集が止まって少し経ってから
        開始し、実行は別スレッドなので入力はブロックしない。
        未保存の変更は同じフォルダの一時コピーに対して
        チェックする (保存しなくてもVS Codeのように分かる)。
        内容が前回チェック時と変わっていなければ再実行しない。
        戻り値は再描画が要るかどうか。
        """
        interval = normalize_auto_lint_interval(
            self.config.get("auto_lint_interval", 0))
        redraw = False
        pending = getattr(self, "_pending_auto_lint_result", None)
        if pending is not None:
            self._pending_auto_lint_result = None
            redraw = self._apply_auto_lint_result(
                pending, allow_notify=interval > 0) or redraw
        if interval <= 0 or getattr(self, "_auto_lint_running", False):
            return redraw
        if not getattr(self, "tabs", None):
            return redraw
        tab = self.current_tab
        if not tab.filename or getattr(tab, "read_only", False):
            return redraw
        if self._lsp_active_for(tab):
            return redraw  # 診断はLSP側。lintと二重に出さない
        snapshot = self._lint_snapshot_key(tab)
        if snapshot == getattr(tab, "_auto_lint_done_snapshot", None):
            return redraw
        if now is None:
            now = time.time()
        # 編集が止まるまで待つ (最大1秒)。打ち続けている間は
        # 開始せず、止まったら間隔の範囲でチェックする。
        if getattr(self, "_auto_lint_pending_snapshot", None) != snapshot:
            self._auto_lint_pending_snapshot = snapshot
            self._auto_lint_pending_since = now
            return redraw
        if now - getattr(self, "_auto_lint_pending_since", now) < \
                min(1.0, interval):
            return redraw
        if now - getattr(self, "_auto_lint_last_check", 0.0) < interval:
            return redraw
        command = command_for(self.config.get("linters", {}),
                              tab.filename,
                              self._syntax_name(tab.filename),
                              defaults=DEFAULT_LINTERS)
        if not command:
            return redraw
        job = {
            "tab": tab,
            "filename": tab.filename,
            "command": command,
            "snapshot": snapshot,
            "modified": bool(tab.modified),
            "text": join_content(
                tab.buffer.lines, tab.newline, tab.final_newline,
                getattr(tab, "line_endings", None)),
            "encoding": getattr(tab, "encoding", "utf-8"),
            "bom": bool(getattr(tab, "bom", False)),
        }
        self._auto_lint_last_check = now
        self._auto_lint_running = True
        try:
            thread = threading.Thread(
                target=self._auto_lint_worker, args=(job,),
                daemon=True)
            thread.start()
        except Exception:
            self._auto_lint_running = False
            raise
        return redraw

    def _auto_lint_worker(self, job):
        """自動lintを背景で実行し、結果をメインループへ渡す。"""
        temp_path = None
        diagnostics, error = [], None
        try:
            target = job["filename"]
            if "{filename}" in job["command"] and job["modified"]:
                # 未保存の変更をチェックするため、同じフォルダに
                # 一時コピーを置く (lint設定の探索が実ファイルと
                # 同じ場所から効く)。終わったら必ず消す。
                temp_path = self._write_auto_lint_temp(job)
                target = temp_path
            diagnostics, error = run_linter(job["command"], target)
            if temp_path:
                temp_name = os.path.basename(temp_path)
                real_name = os.path.basename(job["filename"])
                for diag in diagnostics:
                    if os.path.basename(diag.get("path") or "") == \
                            temp_name:
                        diag["path"] = job["filename"]
                    if temp_name in (diag.get("message") or ""):
                        diag["message"] = diag["message"].replace(
                            temp_name, real_name)
        except Exception as e:
            diagnostics, error = [], f"Linter error: {e}"
        finally:
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
            self._pending_auto_lint_result = {
                "tab": job["tab"],
                "snapshot": job["snapshot"],
                "diagnostics": diagnostics,
                "error": error,
            }
            self._auto_lint_running = False

    @staticmethod
    def _write_auto_lint_temp(job):
        filename = job["filename"]
        directory = os.path.dirname(os.path.abspath(filename))
        stem, ext = os.path.splitext(os.path.basename(filename))
        try:
            raw = encode_text(job["text"], job["encoding"], job["bom"])
        except (UnicodeEncodeError, LookupError):
            raw = job["text"].encode("utf-8", errors="replace")
        for folder in (directory, None):
            try:
                fd, path = tempfile.mkstemp(
                    prefix=f"{stem}.caffee-lint-", suffix=ext,
                    dir=folder)
                break
            except OSError:
                if folder is None:
                    raise
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        return path

    def _apply_auto_lint_result(self, result, allow_notify=True):
        tab = result["tab"]
        if tab not in getattr(self, "tabs", []):
            return False
        if self._lsp_active_for(tab):
            return False  # チェック中にLSPが有効化されたら捨てる
        if result["snapshot"] != self._lint_snapshot_key(tab):
            # チェック中に編集された。古い内容への診断は捨て、
            # 次の間隔で新しい内容をチェックする。
            return False
        if not result["error"]:
            tab._auto_lint_done_snapshot = result["snapshot"]
        return self._apply_lint_result(
            tab, result["diagnostics"], result["error"],
            always_notify=False, allow_notify=allow_notify)

    def _command_problems(self, *args):
        """次の問題行へジャンプし、赤いバーに数秒だけ出す。

        一覧パネルは出さない。繰り返し打つと問題行を順に
        巡回し、:jumpback で戻れる。
        """
        if self._reject_extra_args(args, "problems"):
            return
        diagnostics = getattr(self.current_tab, "diagnostics", [])
        if not diagnostics:
            self.set_status("No problems. Run :lint first.", timeout=2)
            return
        ordered = sorted(diagnostics,
                           key=lambda d: (d["line"], d["col"]))
        # カーソルより後ろの最初の問題。無ければ先頭へ戻る。
        # カーソルが問題行そのものなら次へ進む。
        diag = next(
            (d for d in ordered
             if (d["line"], d["col"]) > (self.cursor_y, self.cursor_x)),
            ordered[0])
        path = diag["path"]
        # 診断はこのタブのファイルに対するもの。相対パスや
        # ファイル名だけの表記で解決がずれて同名の空ファイルを
        # 開かないよう、絶対パスで別ファイルと分かる場合以外は
        # 現在のファイル内のジャンプとして扱う。
        if self.filename and os.path.basename(path) == \
                os.path.basename(self.filename) and \
                not (os.path.isabs(path) and
                     canonical_path(path) !=
                     canonical_path(self.filename)):
            path = self.filename
        original_pos = self._current_pos()
        self._record_jump(original_pos)
        if self._jump_to((path, diag["line"], diag["col"])):
            self._record_jump()
            index = ordered.index(diag) + 1
            self.set_status(
                f"■ Problem {index}/{len(ordered)} — "
                f"line {diag['line'] + 1}:{diag['col'] + 1} "
                f"{diagnostic_inline_text(diag)}",
                timeout=4)

    # --- LSP (Python / Go。詳細は caffee_lsp.py) ---
    def _reset_lsp_client(self):
        """lsp_enabled / lsp_command の変更を反映する。"""
        enabled = bool(self.config.get("lsp_enabled", True))
        override = self.config.get("lsp_command", "")
        manager = getattr(self, "_lsp", None)
        if manager is not None and manager.enabled == enabled \
                and manager.command_overrides == \
                normalize_lsp_command(override):
            return
        if manager is not None:
            try:
                manager.shutdown()
            except Exception:
                pass
        for tab in getattr(self, "tabs", []) or []:
            if getattr(tab, "_lsp_diagnostics_active", False):
                tab.diagnostics = []
                tab._lsp_diagnostics_active = False
                tab._auto_lint_done_snapshot = None
        self._lsp_synced = {}
        self._lsp_completion_key = None
        self._lsp_reason_shown = {}
        self._lsp_completion_edits = {}
        self._lsp_completion_edits_context = None
        self._lsp = LspManager(enabled=enabled,
                               command_override=override,
                               root_path=os.getcwd(),
                               managed_dir=self._lsp_managed_dir())
        self._lsp.set_apply_edit_handler(
            self._lsp_apply_edit_request)

    def _lsp_managed_dir(self):
        """CAFFEE管理サーバーの保存先 (~/.caffee_setting/lsp)。"""
        return os.path.join(get_config_dir(), "lsp")

    def _lsp_install_declined(self):
        declined = self.config.get("lsp_install_declined") or []
        return {lang for lang in declined if isinstance(lang, str)}

    def _lsp_install_prompt_language(self, tab):
        """初回インストール確認を出してよい言語id。駄目なら None。

        サーバーが既にある / lsp_command で上書き・無効化されて
        いる / 断ったことがある / このセッションで確認済み /
        インストール中、のいずれかなら出さない。
        """
        manager = getattr(self, "_lsp", None)
        if manager is None or not manager.enabled:
            return None
        spec = language_for_filename(getattr(tab, "filename", None))
        if spec is None or spec.id not in MANAGED_INSTALLERS:
            return None
        if manager.language_override(spec.id) is not None:
            return None
        if spec.id in self._lsp_install_declined():
            return None
        if spec.id in getattr(self, "_lsp_install_prompted", set()):
            return None
        if spec.id in getattr(self, "_lsp_installing", set()):
            return None
        if server_available(spec.id,
                            managed_dir=self._lsp_managed_dir()):
            return None
        return spec.id

    def _maybe_lsp_install_prompt(self):
        """対象ファイルを開いた初回だけ、導入確認を出す。

        入力中に出してキー入力を奪わないよう、同じタブ・同じ内容・
        同じカーソル位置で少し落ち着いてから出す。検索UIや他ペイン、
        補完候補表示中、ステータス表示中は出さない。
        プロンプトを出したら True。
        """
        if getattr(self, "search_mode", False):
            return False
        if getattr(self, "active_pane", "editor") != "editor":
            return False
        if getattr(self, "suggestion_active", False):
            return False
        if self._status_busy():
            return False
        tab = self.current_tab
        if getattr(tab, "read_only", False):
            return False
        language_id = self._lsp_install_prompt_language(tab)
        if language_id is None:
            self._lsp_install_candidate = None
            return False
        if language_id == "go" and not shutil.which("go"):
            # gopls は公式バイナリ配布が無く go install でしか
            # 入れられない。toolchain が無い間は確認を出さず、
            # 一度だけ理由を伝える (断った扱いにはしないので、
            # Go を入れた後のセッションでは確認が出る)。
            self._lsp_install_prompted.add(language_id)
            self._lsp_install_candidate = None
            self.set_status(
                "LSP off: gopls is not installed and the Go "
                "toolchain ('go') was not found. Install Go, "
                "then run :lsp install go.", timeout=6)
            return True
        snapshot = (tab.filename, self.cursor_y, self.cursor_x,
                    self._lint_snapshot_key(tab))
        candidate = getattr(self, "_lsp_install_candidate", None)
        now = time.monotonic()
        if candidate is None or candidate[0] != language_id \
                or candidate[2] != snapshot:
            self._lsp_install_candidate = (language_id, now, snapshot)
            return False
        if now - candidate[1] < 0.8:
            return False
        self._lsp_install_candidate = None
        self._lsp_install_prompted.add(language_id)
        install_spec = MANAGED_INSTALLERS[language_id]
        dest = managed_language_dir(
            language_id, self._lsp_managed_dir())
        answer = self._prompt_for_confirmation(
            f"Install {install_spec.server_name} "
            f"({install_spec.source_label}) into {dest}? "
            f"Runs {install_spec.method_label}. (y/n)")
        if answer is True:
            self._start_lsp_install(language_id)
        elif answer is False:
            # 断ったら二度と聞かない (永続記録)。
            declined = sorted(
                self._lsp_install_declined() | {language_id})
            self.config["lsp_install_declined"] = declined
            self._update_and_save_user_config(
                {"lsp_install_declined": declined})
            self.set_status(
                f"LSP: will not ask again for "
                f"{LANGUAGE_REGISTRY[language_id].display_name}. "
                f"Run :lsp install {language_id} to install later.",
                timeout=5)
        # Esc (None) は今回だけ見送り。次回セッションでまた聞く。
        return True

    def _start_lsp_install(self, language_id):
        """管理サーバーをバックグラウンドで入れる。開始したら True。"""
        installing = getattr(self, "_lsp_installing", None)
        if installing is None:
            installing = self._lsp_installing = set()
        if language_id in installing:
            self.set_status(
                f"LSP: {MANAGED_INSTALLERS[language_id].server_name} "
                "install already running.", timeout=3)
            return False
        installing.add(language_id)
        events = getattr(self, "_lsp_install_events", None)
        if events is None:
            events = self._lsp_install_events = queue_module.Queue()
        managed_dir = self._lsp_managed_dir()
        server_name = MANAGED_INSTALLERS[language_id].server_name

        def work():
            try:
                path = install_managed_server(
                    language_id, base_dir=managed_dir,
                    progress=lambda stage: events.put(
                        ("progress", language_id, stage)))
                events.put(("done", language_id, path))
            except ManagedInstallError as e:
                events.put(("error", language_id, str(e)))
            except Exception as e:  # 導入失敗でエディタを落とさない
                events.put(("error", language_id, str(e)))

        threading.Thread(target=work, daemon=True,
                         name="caffee-lsp-install").start()
        self.set_status(
            f"LSP: installing {server_name} in the background...",
            timeout=5)
        return True

    def _poll_lsp_install_events(self):
        """インストール進捗/完了をステータスへ反映。再描画が要れば True。"""
        events = getattr(self, "_lsp_install_events", None)
        if events is None:
            return False
        redraw = False
        while True:
            try:
                kind, language_id, detail = events.get_nowait()
            except queue_module.Empty:
                break
            redraw = True
            server_name = MANAGED_INSTALLERS[language_id].server_name
            if kind == "progress":
                if not self._status_busy():
                    self.set_status(
                        f"LSP: installing {server_name} "
                        f"({detail})...", timeout=5)
            elif kind == "done":
                self._lsp_installing.discard(language_id)
                # 開いている該当言語ドキュメントで即有効化する。
                manager = getattr(self, "_lsp", None)
                if manager is not None:
                    manager.reset_language(language_id)
                for tab in getattr(self, "tabs", []) or []:
                    spec = language_for_filename(tab.filename)
                    if spec is not None and spec.id == language_id:
                        self._lsp_synced.pop(
                            os.path.abspath(tab.filename), None)
                        if getattr(tab, "_lsp_diagnostics_active",
                                   False):
                            tab.diagnostics = []
                            tab._lsp_diagnostics_active = False
                            tab._auto_lint_done_snapshot = None
                for key in list(
                        getattr(self, "_lsp_reason_shown", {})):
                    if key[0] == language_id:
                        del self._lsp_reason_shown[key]
                self.set_status(
                    f"LSP: {server_name} installed. "
                    "It is active now.", timeout=5)
            else:  # error
                self._lsp_installing.discard(language_id)
                self.set_status(
                    f"LSP: {server_name} install failed: {detail} "
                    f"(retry with :lsp install {language_id})",
                    timeout=8)
        return redraw

    def _lsp_client_for(self, tab):
        manager = getattr(self, "_lsp", None)
        if manager is None:
            return None
        return manager.client_for_file(
            getattr(tab, "filename", None), create=False)

    def _lsp_active_for(self, tab):
        manager = getattr(self, "_lsp", None)
        return bool(manager and manager.active_for_file(
            getattr(tab, "filename", None)))

    def _maybe_lsp(self):
        """メインループから毎回呼ぶ。サーバー起動・同期・結果反映。

        UIをブロックしない。再描画が要れば True。
        """
        redraw = self._poll_lsp_install_events()
        manager = getattr(self, "_lsp", None)
        if manager is None or not manager.enabled:
            return redraw
        tabs = getattr(self, "tabs", []) or []
        lsp_tabs = [t for t in tabs
                    if is_lsp_filename(t.filename)
                    and not getattr(t, "read_only", False)]
        if not lsp_tabs and not manager.clients:
            return redraw
        # 開いている対象タブと同期する (閉じたものは didClose)。
        # 言語・ルートごとの振り分けはマネージャ側。
        desired_paths = set()
        for tab in lsp_tabs:
            path = os.path.abspath(tab.filename)
            desired_paths.add(path)
            manager.ensure_started_for_file(path)
            snapshot = self._lint_snapshot_key(tab)
            if self._lsp_synced.get(path) != snapshot:
                text = join_content(
                    tab.buffer.lines, tab.newline, tab.final_newline,
                    getattr(tab, "line_endings", None))
                manager.set_document(path, text, snapshot)
                self._lsp_synced[path] = snapshot
        for path in list(self._lsp_synced):
            if path not in desired_paths:
                manager.remove_document(path)
                del self._lsp_synced[path]
        for event in manager.poll():
            redraw = self._lsp_apply_event(event) or redraw
        # サーバーが無い言語は初回だけ導入確認を出す
        if self._maybe_lsp_install_prompt():
            redraw = True
        # 状態表示の変化と、使えない理由の言語単位・一度だけの通知
        status_key = tuple(
            (c.language, c.root_path, c.status_text, c.reason)
            for c in manager.clients)
        if status_key != getattr(self, "_lsp_status_cache", None):
            self._lsp_status_cache = status_key
            redraw = True
        current_client = self._lsp_client_for(self.current_tab) \
            if tabs else None
        if current_client is not None \
                and current_client.state in ("unavailable", "failed") \
                and current_client.reason \
                and self._lsp_install_prompt_language(
                    self.current_tab) is None:
            shown_key = (current_client.language,
                         current_client.root_path)
            if self._lsp_reason_shown.get(shown_key) != \
                    current_client.reason:
                self._lsp_reason_shown[shown_key] = \
                    current_client.reason
                if not self._status_busy():
                    self.set_status(
                        f"LSP off: {current_client.reason} "
                        "(lint / predictive text still work)",
                        timeout=4)
                    redraw = True
        return redraw

    def _lsp_apply_event(self, event):
        kind = event.get("type")
        if kind == "diagnostics":
            path = event.get("path")
            for tab in getattr(self, "tabs", []) or []:
                if tab.filename and canonical_path(tab.filename) == \
                        canonical_path(path):
                    tab.diagnostics = event.get("diagnostics") or []
                    tab._lsp_diagnostics_active = True
                    return tab is self.current_tab
            return False
        if kind == "status":
            if event.get("reason"):
                # サーバーが落ちた。その言語・ルートの古いLSP診断だけ
                # 残さず lint へ戻す (他言語には触らない)。
                manager = getattr(self, "_lsp", None)
                for tab in getattr(self, "tabs", []) or []:
                    if not getattr(tab, "_lsp_diagnostics_active",
                                   False):
                        continue
                    spec = language_for_filename(tab.filename)
                    if spec is None or spec.id != event.get("language"):
                        continue
                    if manager is not None and event.get("root") \
                            and manager.root_for_file(tab.filename) \
                            != event.get("root"):
                        continue
                    tab.diagnostics = []
                    tab._lsp_diagnostics_active = False
                    tab._auto_lint_done_snapshot = None
            return True
        context = event.get("context") or {}
        if kind in ("prepare_rename", "rename", "references",
                    "code_action", "code_action_resolve",
                    "execute_command"):
            return self._lsp_feature_event(event, context)
        if kind == "completion":
            return self._lsp_apply_completion(event, context)
        if kind == "hover":
            text = event.get("result") or ""
            if text:
                self.set_status(text, timeout=6)
            else:
                self.set_status("No hover information.", timeout=2)
            return True
        if kind == "definition":
            targets = event.get("result") or []
            if targets:
                path, line, col = targets[0]
                self._record_jump(context.get("origin"))
                if self._jump_to((path, line, col)):
                    self._record_jump()
                    extra = f" (+{len(targets) - 1} more)" \
                        if len(targets) > 1 else ""
                    self.set_status(
                        f"{path}:{line + 1}:{col + 1}{extra}",
                        timeout=3)
                return True
            # 定義が取れなければ従来の grep 候補へ。カーソルが
            # 動いていたら勝手に画面を奪わない。
            if context.get("tab_id") == id(self.current_tab) \
                    and (self.cursor_y, self.cursor_x) == \
                    (context.get("y"), context.get("x")) \
                    and context.get("word"):
                self._definition_grep_fallback(context["word"])
            else:
                self.set_status("No definition found.", timeout=2)
            return True
        return False

    def _lsp_additional_edits_safe(self, edits, y, start_x):
        """additionalTextEdits を今のバッファへ当てて安全か。

        編集対象行が範囲外、補完中の単語と重なる、同じ行の単語より
        後ろを触る (挿入で列がずれる) 場合は安全でない。
        Go の自動 import は通常これらに当たらない。
        """
        lines = self.buffer.lines
        for edit in edits:
            (start_line, start_col), (end_line, end_col) = \
                edit["start"], edit["end"]
            if not (0 <= start_line < len(lines)
                    and 0 <= end_line < len(lines)):
                return False
            start_py = utf16_to_py_index(lines[start_line], start_col)
            end_py = utf16_to_py_index(lines[end_line], end_col)
            if start_line == y and start_py >= start_x:
                return False
            if start_line < y < end_line:
                return False
            if end_line == y and end_py > start_x:
                return False
        return True

    def _lsp_apply_completion(self, event, context):
        items = event.get("items")
        if items is None:
            items = [{"text": text, "additional_edits": []}
                     for text in (event.get("result") or [])]
        if not items:
            return False  # 予測変換の候補をそのまま残す
        if context.get("tab_id") != id(self.current_tab):
            return False
        y, start_x = context.get("y"), context.get("start_x")
        if y != self.cursor_y \
                or not (0 <= y < len(self.buffer.lines)):
            return False
        line = self.buffer.lines[y]
        if not (0 <= start_x <= self.cursor_x <= len(line)):
            return False
        if line[start_x:self.cursor_x] != context.get("prefix"):
            return False  # 入力が進んでいたら古い候補は捨てる
        # 安全に当てられない追加編集を持つ候補は、import なしで
        # 入って壊れるより候補ごと捨てる。
        safe_items = [
            item for item in items
            if self._lsp_additional_edits_safe(
                item.get("additional_edits") or [], y, start_x)]
        if not safe_items:
            return False
        candidates = [item["text"] for item in safe_items]
        merged = list(candidates)
        for suggestion in self.suggestions:
            if suggestion not in merged:
                merged.append(suggestion)
        self.suggestions = merged[:8]
        self.suggestion_active = True
        self.selected_suggestion_idx = 0
        self.suggestion_word_start = (y, start_x)
        self._lsp_completion_edits = {
            item["text"]: item.get("additional_edits") or []
            for item in safe_items
            if item.get("additional_edits")}
        self._lsp_completion_edits_context = (
            id(self.current_tab), y, start_x, context.get("prefix"))
        return True

    def _lsp_apply_additional_edits(self, edits, cursor_y):
        """補完確定時に additionalTextEdits を当てる。

        戻り値はカーソル行のずれ (import 行が増えた分など)。
        位置は後ろから当てるので、前の編集で後の座標がずれない。
        """
        line_shift = 0
        ordered = sorted(
            edits, key=lambda e: (e["start"], e["end"]), reverse=True)
        for edit in ordered:
            (start_line, start_col), (end_line, end_col) = \
                edit["start"], edit["end"]
            lines = self.buffer.lines
            if not (0 <= start_line < len(lines)
                    and 0 <= end_line < len(lines)):
                continue
            start_py = utf16_to_py_index(lines[start_line], start_col)
            end_py = utf16_to_py_index(lines[end_line], end_col)
            new_lines = edit["new_text"].replace(
                "\r\n", "\n").replace("\r", "\n").split("\n")
            merged = ([lines[start_line][:start_py] + new_lines[0]]
                      + new_lines[1:-1]
                      + [new_lines[-1] + lines[end_line][end_py:]]
                      if len(new_lines) > 1 else
                      [lines[start_line][:start_py]
                       + new_lines[0]
                       + lines[end_line][end_py:]])
            self.buffer.lines[start_line:end_line + 1] = merged
            if end_line < cursor_y:
                line_shift += len(merged) - (end_line - start_line + 1)
        return line_shift

    def _lsp_maybe_request_completion(self, prefix, start_x):
        client = getattr(self, "_lsp", None)
        if not self._lsp_active_for(self.current_tab):
            return
        key = (id(self.current_tab), self.cursor_y, start_x, prefix,
               self._lint_snapshot_key(self.current_tab))
        if key == self._lsp_completion_key:
            return
        self._lsp_completion_key = key
        line = self.buffer.lines[self.cursor_y]
        client.request_completion(
            os.path.abspath(self.filename), self.cursor_y,
            self.cursor_x, line,
            {"tab_id": id(self.current_tab), "y": self.cursor_y,
             "start_x": start_x, "prefix": prefix})

    def _word_at_cursor(self):
        if not (0 <= self.cursor_y < len(self.buffer.lines)):
            return ""
        # 単一行の選択が識別子そのものならそれを単語とする
        # (カーソルが選択末尾の記号上にあっても拾える)
        try:
            sel = self.get_selection_range()
        except Exception:
            sel = None
        if sel and sel[0][0] == sel[1][0] == self.cursor_y \
                and sel[0] != sel[1]:
            line0 = self.buffer.lines[self.cursor_y]
            text = line0[sel[0][1]:sel[1][1]]
            if text and all(c.isalnum() or c == "_" for c in text):
                return text
        line = self.buffer.lines[self.cursor_y]
        x = max(0, min(self.cursor_x, len(line)))
        start = x
        while start > 0 and (line[start - 1].isalnum()
                             or line[start - 1] == "_"):
            start -= 1
        end = x
        while end < len(line) and (line[end].isalnum()
                                   or line[end] == "_"):
            end += 1
        return line[start:end]

    def _command_definition(self, *args):
        if self._reject_extra_args(args, "definition"):
            return
        word = self._word_at_cursor()
        if self._lsp_active_for(self.current_tab):
            # 単語が取れない位置 (記号・空白上) でも、判定は
            # サーバーに任せて位置だけ渡す
            line = self.buffer.lines[self.cursor_y]
            sent = self._lsp.request_definition(
                os.path.abspath(self.filename), self.cursor_y,
                self.cursor_x, line,
                {"tab_id": id(self.current_tab),
                 "origin": self._current_pos(), "word": word,
                 "y": self.cursor_y, "x": self.cursor_x})
            if sent:
                self.set_status(
                    f"LSP: looking up '{word}'..." if word
                    else "LSP: looking up definition...",
                    timeout=3)
                return
        if not word:
            self.set_status("No word at cursor.", timeout=2)
            return
        self._definition_grep_fallback(word)

    def _definition_grep_fallback(self, word):
        """LSPが使えないときの定義候補 (grep)。定義行を先に出す。"""
        results, truncated, error = grep_search(
            ".", word, regex=False, case_sensitive=True,
            whole_word=True,
            respect_gitignore=self.config.get(
                "respect_gitignore", True))
        if not results:
            self.set_status(
                error or f"No definition candidates for '{word}'.",
                timeout=3)
            return
        spec = language_for_filename(self.filename)
        if spec is not None and spec.id == "go":
            definition_re = re.compile(
                r"^func\s+(\([^)]*\)\s*)?" + re.escape(word)
                + r"\b|^type\s+" + re.escape(word)
                + r"\b|^(var|const)\s+" + re.escape(word) + r"\b"
                + r"|^\s*" + re.escape(word) + r"\s*[:=]")
        else:
            definition_re = re.compile(
                r"^\s*(async\s+def|def|class)\s+" + re.escape(word)
                + r"\b|^\s*" + re.escape(word) + r"\s*[:=]")
        results = sorted(
            results,
            key=lambda r: (0 if definition_re.search(r[3]) else 1,
                           r[0], r[1]))
        items = [f"{path}:{lineno}:{col + 1}: {text.strip()}"
                 for path, lineno, col, text in results]
        title = f"--- Definition candidates: {word} " \
                f"({len(results)} matches" \
                + (", truncated)" if truncated else ")")
        idx = self._select_from_list(title, items, return_index=True)
        if idx is None:
            return
        path, lineno, col, _text = results[idx]
        self._record_jump()
        if self._command_open(path):
            self.move_cursor_to(max(0, lineno - 1), col)
            self._record_jump()
            self.set_status(f"{path}:{lineno}:{col + 1}", timeout=3)

    def _command_hover(self, *args):
        if self._reject_extra_args(args, "hover"):
            return
        if not self._lsp_active_for(self.current_tab):
            client = self._lsp_client_for(self.current_tab)
            if client is not None:
                reason = client.reason or client.state
            elif language_for_filename(self.filename) is None:
                reason = "not supported for this file type"
            else:
                reason = "not available"
            self.set_status(f"LSP off: {reason}", timeout=3)
            return
        line = self.buffer.lines[self.cursor_y]
        sent = self._lsp.request_hover(
            os.path.abspath(self.filename), self.cursor_y,
            self.cursor_x, line,
            {"tab_id": id(self.current_tab)})
        if sent:
            self.set_status("LSP: hover...", timeout=3)

    # --- LSP リネーム / 参照検索 / コードアクション ---

    def _lsp_unavailable_status(self, feature):
        client = self._lsp_client_for(self.current_tab)
        if client is not None:
            reason = client.reason or client.state
        elif language_for_filename(self.filename) is None:
            reason = "not supported for this file type"
        else:
            reason = "not available"
        self.set_status(
            f"LSP off: {reason} ({feature} needs a language "
            "server)", timeout=3)

    def _lsp_feature_context(self, word=""):
        return {
            "tab_id": id(self.current_tab),
            "path": os.path.abspath(self.filename),
            "y": self.cursor_y, "x": self.cursor_x,
            "word": word,
            "line_text": self.buffer.lines[self.cursor_y],
            "snapshot": self._lint_snapshot_key(self.current_tab),
        }

    def _lsp_context_fresh(self, context):
        return context.get("tab_id") == id(self.current_tab) \
            and context.get("snapshot") == \
            self._lint_snapshot_key(self.current_tab)

    def _command_rename(self, *args):
        if self._reject_extra_args(args, "rename"):
            return
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        word = self._word_at_cursor()
        if not self._lsp_active_for(self.current_tab):
            self._lsp_unavailable_status("rename")
            return
        client = self._lsp_client_for(self.current_tab)
        if client is not None and not client.supports_rename:
            self.set_status(
                f"LSP: {client.server_name} does not support "
                "rename.", timeout=3)
            return
        context = self._lsp_feature_context(word)
        if client is not None and client.supports_prepare_rename:
            sent = self._lsp.request_prepare_rename(
                context["path"], self.cursor_y, self.cursor_x,
                context["line_text"], context)
            if sent:
                self.set_status(
                    f"LSP: checking rename of '{word}'..."
                    if word else "LSP: checking rename...",
                    timeout=3)
                return
        if not word:
            # prepareRename が無いサーバーでは、単語が取れない
            # 位置では初期値を出せないのでここで止める
            self.set_status("No word at cursor.", timeout=2)
            return
        self._rename_prompt(context, word)

    def _rename_prompt(self, context, placeholder):
        if not self._lsp_context_fresh(context):
            self.set_status(
                "Buffer changed; rename cancelled.", timeout=3)
            return
        new_name = self.prompt_user(
            f"Rename '{placeholder}' to: ", placeholder)
        if new_name is None:
            self.set_status("Rename cancelled.", timeout=2)
            return
        new_name = new_name.strip()
        if not new_name or new_name == placeholder:
            self.set_status("Rename cancelled.", timeout=2)
            return
        if not self._lsp_context_fresh(context):
            self.set_status(
                "Buffer changed; rename cancelled.", timeout=3)
            return
        context = dict(context, new_name=new_name,
                       old_name=placeholder)
        sent = self._lsp.request_rename(
            context["path"], context["y"], context["x"],
            context["line_text"], new_name, context)
        if sent:
            self.set_status(
                f"LSP: renaming '{placeholder}' to "
                f"'{new_name}'...", timeout=5)
        else:
            self._lsp_unavailable_status("rename")

    def _command_references(self, *args):
        if self._reject_extra_args(args, "references"):
            return
        word = self._word_at_cursor()
        if not self._lsp_active_for(self.current_tab):
            self._lsp_unavailable_status("references")
            return
        client = self._lsp_client_for(self.current_tab)
        if client is not None and not client.supports_references:
            self.set_status(
                f"LSP: {client.server_name} does not support "
                "references.", timeout=3)
            return
        context = self._lsp_feature_context(word)
        context["origin"] = self._current_pos()
        # 単語が取れない位置でも即エラーにせず、位置を渡して
        # サーバーに判定させる (記号・空白上でも参照が返る
        # サーバーがある)
        sent = self._lsp.request_references(
            context["path"], self.cursor_y, self.cursor_x,
            context["line_text"], context)
        if sent:
            self.set_status(
                f"LSP: finding references to '{word}'..."
                if word else "LSP: finding references...",
                timeout=5)
        else:
            self._lsp_unavailable_status("references")

    def _command_code_action(self, *args):
        if self._reject_extra_args(args, "codeaction"):
            return
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if not self._lsp_active_for(self.current_tab):
            self._lsp_unavailable_status("code actions")
            return
        client = self._lsp_client_for(self.current_tab)
        if client is not None and not client.supports_code_action:
            self.set_status(
                f"LSP: {client.server_name} does not support "
                "code actions.", timeout=3)
            return
        sel = self.get_selection_range()
        if sel and sel[0] != sel[1]:
            start, end = sel
        else:
            start = end = (self.cursor_y, self.cursor_x)
        diagnostics = []
        for diag in getattr(self.current_tab, "diagnostics",
                            []) or []:
            raw = diag.get("lsp_diagnostic")
            if not isinstance(raw, dict):
                continue
            diag_start = (diag.get("line") or 0,
                          diag.get("col") or 0)
            diag_end = (diag.get("end_line", diag_start[0]),
                        diag.get("end_col", diag_start[1]))
            if diag_start <= end and start <= diag_end:
                diagnostics.append(raw)
        context = self._lsp_feature_context(self._word_at_cursor())
        sent = self._lsp.request_code_action(
            context["path"], start, end, self.buffer.lines,
            diagnostics, context)
        if sent:
            self.set_status("LSP: code actions...", timeout=5)

    def _run_code_action(self, action, context):
        """選択されたコードアクションを実行する。"""
        if not self._lsp_context_fresh(context):
            self.set_status(
                "Buffer changed; run the code action again.",
                timeout=3)
            return
        title = action.get("title") or "code action"
        edit = action.get("edit")
        command = action.get("command")
        if edit:
            applied, reason, counts = self._apply_workspace_edit(
                edit, confirm=False, label=title)
            if not applied:
                self.set_status(
                    f"Code action failed: {reason}", timeout=5)
                return
            if not command:
                self.set_status(
                    f"{title}: {counts[0]} file(s), "
                    f"{counts[1]} edit(s).", timeout=3)
                return
        if command:
            sent = self._lsp.request_execute_command(
                context["path"], command,
                dict(context, title=title))
            if sent:
                self.set_status(f"LSP: {title}...", timeout=5)
            else:
                self._lsp_unavailable_status("code actions")
            return
        client = self._lsp_client_for(self.current_tab)
        if client is not None \
                and client.supports_code_action_resolve:
            sent = self._lsp.request_code_action_resolve(
                context["path"], action.get("raw") or {},
                dict(context, title=title))
            if sent:
                self.set_status(f"LSP: {title}...", timeout=5)
                return
        self.set_status(
            f"Code action '{title}' has nothing to apply.",
            timeout=3)

    # --- WorkspaceEdit の安全な一括適用 ---

    def _tab_for_path(self, path):
        target = canonical_path(path)
        for tab in getattr(self, "tabs", []) or []:
            if tab.filename and \
                    canonical_path(tab.filename) == target:
                return tab
        return None

    def _lines_for_edit_path(self, path):
        tab = self._tab_for_path(path)
        if tab is not None:
            return (list(tab.buffer.lines),
                    bool(getattr(tab, "final_newline", False)))
        try:
            with open(path, "rb") as f:
                raw = f.read()
            text, encoding, bom, _label = decode_bytes(raw)
        except (OSError, UnicodeDecodeError):
            return None
        lines, newline, final_newline, endings = \
            split_content_detailed(text)
        cache = getattr(self, "_edit_disk_cache", None)
        if cache is not None:
            cache[canonical_path(path)] = (
                encoding, bom, newline, final_newline, endings)
        return lines, final_newline

    def _save_history_for_tab(self, tab):
        """現在タブ以外にも undo 履歴を積む (LSP編集用)。"""
        self._flush_pending_history(tab)
        lines, endings, final_newline, newline = \
            self._tab_content_state(tab)
        tab._pending_history = (
            lines, endings, final_newline, newline,
            tab.cursor_y, tab.cursor_x, tab.modified)
        tab.modified = True

    def _apply_workspace_edit(self, edit, confirm=False,
                              label="Edit"):
        """WorkspaceEdit を全件検証してから一括適用する。

        開いているバッファはバッファへ (未保存変更を壊さず、
        undo で戻せる)、開いていないファイルはディスクへ書く。
        1件でも不正なら何も適用しない。
        戻り値: (applied, reason, (files, edits))
        """
        self._edit_disk_cache = {}
        plan, error = plan_workspace_edit(
            edit, self._lines_for_edit_path)
        if error:
            return False, error, (0, 0)
        if not plan:
            return False, "no edits", (0, 0)
        edit_count = sum(len(item["edits"])
                         for item in plan.values())
        counts = (len(plan), edit_count)
        # 適用前の最終確認: 読み取り専用タブ・書けないファイルが
        # あれば、部分適用になる前に全体を中止する
        for path in plan:
            tab = self._tab_for_path(path)
            if tab is not None:
                if getattr(tab, "read_only", False):
                    return False, f"{path} is read-only", counts
            elif not os.access(path, os.W_OK):
                return False, f"{path} is not writable", counts
        if confirm:
            answer = self._prompt_for_confirmation(
                f"{label}: {counts[0]} file(s), "
                f"{counts[1]} edit(s). Apply? (y/n/Esc)")
            if not answer:
                return False, "cancelled", counts
        written = []
        for path, item in plan.items():
            tab = self._tab_for_path(path)
            if tab is not None:
                if list(item["new_lines"]) == \
                        list(tab.buffer.lines) and \
                        bool(getattr(tab, "final_newline",
                                     False)) == \
                        item.get("final_newline", False):
                    continue
                self._save_history_for_tab(tab)
                tab.buffer.lines = list(item["new_lines"])
                tab.final_newline = bool(
                    item.get("final_newline", False))
                tab.modified = not tab.matches_saved()
                self._clear_multicursor(tab)
                tab.cursor_y = max(
                    0, min(tab.cursor_y, len(tab.buffer) - 1))
                tab.cursor_x = max(0, min(
                    tab.cursor_x,
                    len(tab.buffer.lines[tab.cursor_y])))
                if tab.mark_pos is not None:
                    mark_y = max(0, min(
                        tab.mark_pos[0], len(tab.buffer) - 1))
                    tab.mark_pos = (
                        mark_y,
                        max(0, min(
                            tab.mark_pos[1],
                            len(tab.buffer.lines[mark_y]))))
                # 次の _maybe_lsp で didChange を送り直す
                synced = getattr(self, "_lsp_synced", None)
                if synced is not None:
                    synced.pop(os.path.abspath(path), None)
                written.append(path)
            else:
                encoding, bom, newline, final_newline, endings = \
                    self._edit_disk_cache.get(
                        canonical_path(path),
                        ("utf-8", False, "\n", True, None))
                text = join_content(
                    item["new_lines"], newline,
                    item.get("final_newline", final_newline),
                    endings)
                try:
                    raw = encode_text(text, encoding, bom)
                    # 通常保存と同じ経路 (権限・symlink・
                    # hardlink を壊さない)
                    write_file_bytes(path, raw)
                except (OSError, UnicodeEncodeError) as e:
                    return False, (
                        f"failed writing {path}: {e} "
                        f"({len(written)} file(s) already "
                        "applied)"), counts
                written.append(path)
        return True, "", counts

    def _lsp_apply_edit_request(self, edit, label=None):
        """サーバーからの workspace/applyEdit 要求を受ける。"""
        applied, reason, counts = self._apply_workspace_edit(
            edit, confirm=False, label=label or "applyEdit")
        if applied:
            self.set_status(
                f"LSP edit applied: {counts[0]} file(s), "
                f"{counts[1]} edit(s).", timeout=3)
            return {"applied": True}
        self.set_status(
            f"LSP edit not applied: {reason}", timeout=5)
        return {"applied": False, "failureReason": reason}

    def _lsp_feature_event(self, event, context):
        """リネーム/参照/コードアクション系イベントの処理。"""
        kind = event.get("type")
        error = event.get("error")
        if kind == "prepare_rename":
            if error:
                self.set_status(
                    f"Cannot rename here: {error}", timeout=4)
                return True
            result = event.get("result")
            if result is None:
                self.set_status(
                    "Cannot rename this symbol.", timeout=3)
                return True
            placeholder = context.get("word") or ""
            if isinstance(result, tuple) and len(result) == 3:
                placeholder = result[2] or placeholder
            self._rename_prompt(context, placeholder)
            return True
        if kind == "rename":
            if error:
                self.set_status(
                    f"Rename failed: {error}", timeout=5)
                return True
            if not self._lsp_context_fresh(context):
                self.set_status(
                    "Buffer changed; rename cancelled.",
                    timeout=3)
                return True
            label = (f"Rename '{context.get('old_name')}' to "
                     f"'{context.get('new_name')}'")
            applied, reason, counts = self._apply_workspace_edit(
                event.get("result"), confirm=True, label=label)
            if applied:
                self.set_status(
                    f"{label}: {counts[0]} file(s), "
                    f"{counts[1]} edit(s).", timeout=4)
            elif reason == "cancelled":
                self.set_status("Rename cancelled.", timeout=2)
            elif reason == "no edits":
                self.set_status(
                    "Rename produced no edits.", timeout=3)
            else:
                self.set_status(
                    f"Rename not applied: {reason}", timeout=5)
            return True
        if kind == "references":
            if error:
                self.set_status(
                    f"References failed: {error}", timeout=4)
                return True
            targets = event.get("result") or []
            word = context.get("word") or ""
            if not targets:
                self.set_status(
                    f"No references to '{word}'." if word
                    else "No references here.", timeout=3)
                return True
            items = []
            for path, line, col in targets:
                preview = ""
                tab = self._tab_for_path(path)
                if tab is not None and \
                        line < len(tab.buffer.lines):
                    preview = tab.buffer.lines[line].strip()
                else:
                    try:
                        with open(path, encoding="utf-8",
                                  errors="replace") as f:
                            for i, text in enumerate(f):
                                if i == line:
                                    preview = text.strip()
                                    break
                    except OSError:
                        pass
                items.append(
                    f"{path}:{line + 1}:{col + 1}: {preview}")
            title = (f"--- References: {word} "
                     f"({len(targets)} locations)" if word else
                     f"--- References ({len(targets)} locations)")
            idx = self._select_from_list(
                title, items, return_index=True)
            if idx is None:
                return True
            path, line, col = targets[idx]
            self._record_jump(context.get("origin"))
            if self._jump_to((path, line, col)):
                self._record_jump()
                self.set_status(
                    f"{path}:{line + 1}:{col + 1}", timeout=3)
            return True
        if kind == "code_action":
            if error:
                self.set_status(
                    f"Code actions failed: {error}", timeout=4)
                return True
            actions = event.get("result") or []
            if not actions:
                self.set_status(
                    "No code actions here.", timeout=3)
                return True
            items = [
                action["title"] + (
                    f"  [{action['kind']}]"
                    if action.get("kind") else "")
                for action in actions]
            idx = self._select_from_list(
                "--- Code actions", items, return_index=True)
            if idx is None:
                return True
            self._run_code_action(actions[idx], context)
            return True
        if kind == "code_action_resolve":
            if error:
                self.set_status(
                    f"Code action failed: {error}", timeout=4)
                return True
            action = event.get("result")
            if not action:
                self.set_status(
                    "Code action has nothing to apply.",
                    timeout=3)
                return True
            self._run_code_action(action, context)
            return True
        if kind == "execute_command":
            if error:
                self.set_status(
                    f"{context.get('title') or 'Command'} "
                    f"failed: {error}", timeout=5)
            else:
                self.set_status(
                    f"{context.get('title') or 'Command'} done.",
                    timeout=3)
            return True
        return False

    def _command_lsp_install(self, action, args):
        """:lsp install/uninstall [python|go]。管理サーバーの手動導入/削除。

        言語省略時は現在のファイルの言語。断った後・失敗後でも
        明示的に入れ直せる。uninstall は管理フォルダだけ消し、
        PATH 上の既存サーバーには触らない。
        """
        aliases = {"python": "python", "py": "python", "go": "go"}
        if len(args) > 1:
            self.set_status(
                f"Usage: lsp {action} [python|go]", timeout=3)
            return
        if args:
            language_id = aliases.get(args[0].lower())
            if language_id is None:
                self.set_status(
                    f"Usage: lsp {action} [python|go]", timeout=3)
                return
        else:
            spec = language_for_filename(self.filename)
            if spec is None or spec.id not in MANAGED_INSTALLERS:
                self.set_status(
                    f"Usage: lsp {action} [python|go] "
                    "(or open a Python/Go file)", timeout=4)
                return
            language_id = spec.id
        server_name = MANAGED_INSTALLERS[language_id].server_name
        if action == "install":
            # 明示実行なので、断った記録があっても入れる。
            # 記録自体は残す (確認を再開しないため)。
            self._start_lsp_install(language_id)
            return
        if language_id in getattr(self, "_lsp_installing", set()):
            self.set_status(
                f"LSP: {server_name} install is running; "
                "wait for it to finish.", timeout=4)
            return
        try:
            removed = uninstall_managed_server(
                language_id, base_dir=self._lsp_managed_dir())
        except OSError as e:
            self.set_status(
                f"LSP: could not remove managed {server_name}: {e}",
                timeout=5)
            return
        if not removed:
            self.set_status(
                f"LSP: no managed {server_name} installed "
                f"({managed_language_dir(language_id, self._lsp_managed_dir())}).",
                timeout=4)
            return
        manager = getattr(self, "_lsp", None)
        if manager is not None:
            manager.reset_language(language_id)
        for tab in getattr(self, "tabs", []) or []:
            spec = language_for_filename(tab.filename)
            if spec is not None and spec.id == language_id:
                self._lsp_synced.pop(
                    os.path.abspath(tab.filename), None)
                if getattr(tab, "_lsp_diagnostics_active", False):
                    tab.diagnostics = []
                    tab._lsp_diagnostics_active = False
                    tab._auto_lint_done_snapshot = None
        self.set_status(
            f"LSP: managed {server_name} removed.", timeout=4)

    def _command_lsp(self, *args):
        if args and args[0] in ("install", "uninstall"):
            self._command_lsp_install(args[0], args[1:])
            return
        if self._reject_extra_args(
                args, "lsp [install|uninstall [python|go]]"):
            return
        manager = getattr(self, "_lsp", None)
        if manager is None:
            self.set_status("LSP: not initialized.", timeout=3)
            return
        if not manager.enabled:
            self.set_status(
                "LSP off: disabled in settings "
                "(setting.json: lsp_enabled)", timeout=4)
            return
        client = self._lsp_client_for(self.current_tab)
        if client is None:
            spec = language_for_filename(self.filename)
            if spec is None:
                self.set_status(
                    "LSP: Python / Go files only. "
                    "F12 definition, Alt+H hover, F2 rename, "
                "Shift+F12 references, Alt+A code action.", timeout=4)
            else:
                self.set_status(
                    f"LSP: {spec.display_name} server not started yet.",
                    timeout=3)
            return
        others = [c for c in manager.clients if c is not client]
        suffix = ""
        if others:
            suffix = " | " + ", ".join(
                f"{c.spec.display_name}: "
                f"{c.server_name or c.state}" for c in others)
        if client.state == "ready":
            self.set_status(
                f"LSP: {client.server_name} "
                f"({client.spec.display_name}, {client.root_path}). "
                "F12 definition, Alt+H hover, F2 rename, "
                "Shift+F12 references, Alt+A code action." + suffix, timeout=5)
        elif client.state == "starting":
            self.set_status(
                f"LSP: starting {client.server_name} "
                f"({client.spec.display_name})..." + suffix,
                timeout=4)
        else:
            self.set_status(
                f"LSP off ({client.spec.display_name}): "
                f"{client.reason or client.state} "
                f"(:lsp install {client.language} to install, "
                "setting.json: lsp_enabled / lsp_command)" + suffix,
                timeout=5)

    # --- マルチカーソル / 矩形選択 ---
    # 主カーソルは従来通り cursor_y/x + mark_pos。副カーソルは
    # tab.multi_cursors、矩形選択は tab.rect_anchor (開始行, 開始
    # 表示列) で主カーソルが head。編集ロジックは
    # caffee_multicursor の純粋関数に任せ、ここでは状態の
    # 受け渡しと undo (全体で save_history 1回) を持つ。
    # キー: Ctrl+Alt+↑/↓ カーソル追加、Alt+N 次の同一単語、
    # Alt+R 矩形選択、Esc 解除。Ctrl+D は diff と衝突するため
    # 使わない。マウスは端末のテキスト選択を奪うため有効化しない。

    def _multi_active(self, tab=None):
        tab = tab if tab is not None else self.current_tab
        return bool(getattr(tab, "multi_cursors", None)
                    or getattr(tab, "rect_anchor", None))

    def _clear_multicursor(self, tab=None):
        tab = tab if tab is not None else self.current_tab
        tab.multi_cursors = []
        tab.rect_anchor = None

    def _gather_cursors(self):
        """(カーソル列, 主カーソルindex, 矩形か) を返す。"""
        tab = self.current_tab
        lines = self.buffer.lines
        rect = getattr(tab, "rect_anchor", None)
        if rect is not None:
            anchor_y, anchor_col = rect
            head_col = display_width_between(
                lines[self.cursor_y], 0, self.cursor_x,
                self._tab_width_value())
            cursors, primary = rect_cursors(
                lines, anchor_y, anchor_col,
                self.cursor_y, head_col,
                tab_width=self._tab_width_value())
            tagged = [(c, i == primary)
                      for i, c in enumerate(cursors)]
            tagged.sort(key=lambda item: (item[0][0], item[0][1]))
            cursors = [c for c, _is_primary in tagged]
            primary = next(
                i for i, (_c, is_primary) in enumerate(tagged)
                if is_primary)
            return cursors, primary, True
        primary = make_cursor(
            self.cursor_y, self.cursor_x,
            anchor=self.mark_pos,
            desired_col=self.desired_x)
        # コピー/貼り付けの配分が文書順になるよう整列し、
        # 主カーソルの位置を追跡する
        tagged = [(primary, True)] + [
            (c, False) for c in
            getattr(tab, "multi_cursors", []) or []]
        tagged.sort(key=lambda item: (item[0][0], item[0][1]))
        cursors = [c for c, _is_primary in tagged]
        primary_index = next(
            i for i, (_c, is_primary) in enumerate(tagged)
            if is_primary)
        return cursors, primary_index, False

    def _store_cursors(self, cursors, primary_index):
        """カーソル列を主/副へ振り分けて保存する (矩形は解除)。"""
        tab = self.current_tab
        tab.rect_anchor = None
        if not cursors:
            tab.multi_cursors = []
            return
        primary = cursors[primary_index]
        tab.multi_cursors = [
            c for i, c in enumerate(cursors) if i != primary_index]
        if primary[2] is not None:
            self.mark_pos = (primary[2], primary[3])
        else:
            self.mark_pos = None
        self.move_cursor(primary[0], primary[1],
                         update_desired_x=False)
        if primary[4] is not None:
            self.desired_x = primary[4]
        else:
            self.desired_x = display_width_between(
                self.buffer.lines[self.cursor_y], 0, self.cursor_x,
                self._tab_width_value())

    def _multi_edit(self, new_lines, cursors, primary_index):
        """マルチカーソル編集を undo 1回分として適用する。"""
        self._clear_snippet_session()
        self._clear_suggestions()
        self.save_history()
        if list(new_lines) != list(self.buffer.lines):
            self.buffer.lines = list(new_lines)
        self._store_cursors(cursors, primary_index)
        self.modified = True

    def _multi_insert(self, texts):
        cursors, primary, _rect = self._gather_cursors()
        new_lines, new_cursors, new_primary = insert_texts(
            self.buffer.lines, cursors, texts,
            primary_index=primary)
        self._multi_edit(new_lines, new_cursors, new_primary)

    def _multi_insert_char(self, char_input):
        """マルチカーソル中の文字入力 (括弧の自動クローズ含む)。"""
        cursors, primary, _rect = self._gather_cursors()
        lines = self.buffer.lines
        auto_close = self.config.get("auto_close_brackets", True)
        if auto_close and char_input in AUTO_CLOSE_PAIRS.values():
            # 全カーソルの次が同じ閉じ括弧なら、入力せず跨ぐ
            if all(cursor_selection(c) is None
                   and c[1] < len(lines[c[0]])
                   and lines[c[0]][c[1]] == char_input
                   for c in cursors):
                moved, new_primary = move_cursors(
                    lines, cursors, "right",
                    tab_width=self._tab_width_value(),
                    primary_index=primary)
                self._store_cursors(moved, new_primary)
                return
        if auto_close and char_input in AUTO_CLOSE_PAIRS \
                and char_input not in ('"', "'", '`'):
            closing = AUTO_CLOSE_PAIRS[char_input]
            new_lines, new_cursors, new_primary = insert_texts(
                lines, cursors, char_input + closing,
                primary_index=primary)
            # カーソルをペアの内側へ戻す
            new_cursors = [
                make_cursor(c[0], max(0, c[1] - 1),
                            desired_col=c[4])
                for c in new_cursors]
            self._multi_edit(new_lines, new_cursors, new_primary)
            return
        self._multi_insert(char_input)

    def _multi_paste_text(self, text):
        """マルチカーソルへ貼る。

        貼るテキストの行数がカーソル数と一致すれば1行ずつ配る
        (矩形コピーの貼り戻し)。合わなければ全文を各カーソルへ。
        """
        cursors, primary, _rect = self._gather_cursors()
        paste_lines = text.split("\n")
        if len(cursors) > 1 and len(paste_lines) == len(cursors):
            texts = paste_lines
        else:
            texts = text
        new_lines, new_cursors, new_primary = insert_texts(
            self.buffer.lines, cursors, texts,
            primary_index=primary)
        self._multi_edit(new_lines, new_cursors, new_primary)

    def _multi_backspace(self):
        cursors, primary, _rect = self._gather_cursors()
        new_lines, new_cursors, new_primary = delete_backward(
            self.buffer.lines, cursors, primary_index=primary)
        self._multi_edit(new_lines, new_cursors, new_primary)

    def _multi_delete_forward(self):
        cursors, primary, _rect = self._gather_cursors()
        new_lines, new_cursors, new_primary = delete_forward(
            self.buffer.lines, cursors, primary_index=primary)
        self._multi_edit(new_lines, new_cursors, new_primary)

    def _multi_delete_word(self, direction):
        cursors, primary, _rect = self._gather_cursors()
        lines = self.buffer.lines
        ranged = []
        for cursor in cursors:
            sel = cursor_selection(cursor)
            if sel and sel[0] != sel[1]:
                ranged.append(cursor)
                continue
            y, x = cursor[0], cursor[1]
            if direction < 0:
                if x > 0:
                    anchor = (y, word_left_index(lines[y], x))
                elif y > 0:
                    anchor = (y - 1, len(lines[y - 1]))
                else:
                    anchor = (y, x)
            else:
                if x < len(lines[y]):
                    end = word_right_index(lines[y], x)
                    anchor = (y, end if end > x else x + 1)
                elif y + 1 < len(lines):
                    anchor = (y + 1, 0)
                else:
                    anchor = (y, x)
            ranged.append(make_cursor(y, x, anchor=anchor))
        ranged, primary = normalize_cursors(
            ranged, lines, primary)
        new_lines, new_cursors, new_primary = insert_texts(
            lines, ranged, "", primary_index=primary)
        self._multi_edit(new_lines, new_cursors, new_primary)

    def _multi_move(self, action):
        """矢印/Home/End (shift_ 付きは選択拡張) を全カーソルへ。

        矩形選択中は主カーソル (head) だけ動かして矩形を伸縮する。
        """
        tab = self.current_tab
        self._invalidate_transient_state(keep_mark=True)
        if getattr(tab, "rect_anchor", None) is not None:
            base = action[6:] if action.startswith("shift_") \
                else action
            if base == "left":
                self.move_cursor(self.cursor_y, self.cursor_x - 1,
                                 update_desired_x=True)
            elif base == "right":
                self.move_cursor(self.cursor_y, self.cursor_x + 1,
                                 update_desired_x=True)
            elif base == "up":
                self.move_cursor(self.cursor_y - 1, self.desired_x,
                                 x_is_display_column=True)
            elif base == "down":
                self.move_cursor(self.cursor_y + 1, self.desired_x,
                                 x_is_display_column=True)
            elif base == "home":
                self.move_cursor(self.cursor_y, 0,
                                 update_desired_x=True)
            elif base == "end":
                self.move_cursor(
                    self.cursor_y,
                    len(self.buffer.lines[self.cursor_y]),
                    update_desired_x=True)
            return
        cursors, primary, _rect = self._gather_cursors()
        moved, new_primary = move_cursors(
            self.buffer.lines, cursors, action,
            tab_width=self._tab_width_value(),
            primary_index=primary)
        self._store_cursors(moved, new_primary)

    def _multi_add_vertical(self, direction):
        if getattr(self.current_tab, "rect_anchor", None) \
                is not None:
            self.set_status(
                "Rectangular selection is active (Esc to clear).",
                timeout=2)
            return
        self._clear_snippet_session(keep_mark=True)
        self._clear_suggestions()
        cursors, primary, _rect = self._gather_cursors()
        new_cursors, new_primary, added = add_cursor_vertical(
            self.buffer.lines, cursors, primary, direction,
            tab_width=self._tab_width_value())
        if not added:
            self.set_status("No line to add a cursor on.",
                            timeout=2)
            return
        self._store_cursors(new_cursors, new_primary)
        self.set_status(
            f"{len(new_cursors)} cursors (Esc to clear).",
            timeout=2)

    def _multi_next_occurrence(self):
        if getattr(self.current_tab, "rect_anchor", None) \
                is not None:
            self.set_status(
                "Rectangular selection is active (Esc to clear).",
                timeout=2)
            return
        self._clear_snippet_session(keep_mark=True)
        self._clear_suggestions()
        cursors, primary, _rect = self._gather_cursors()
        new_cursors, new_primary, target = \
            select_next_occurrence(
                self.buffer.lines, cursors, primary)
        if not target:
            self.set_status("No word at cursor.", timeout=2)
            return
        if len(new_cursors) == len(cursors) \
                and new_cursors == cursors:
            self.set_status(
                f"No more occurrences of '{target}'.", timeout=2)
            return
        self._store_cursors(new_cursors, new_primary)
        if len(new_cursors) > 1:
            self.set_status(
                f"{len(new_cursors)} cursors (Esc to clear).",
                timeout=2)

    def _toggle_rect_selection(self):
        tab = self.current_tab
        if getattr(tab, "rect_anchor", None) is not None:
            tab.rect_anchor = None
            self.set_status("Rectangular selection off.",
                            timeout=2)
            return
        self._clear_snippet_session()
        self._clear_suggestions()
        tab.multi_cursors = []
        self.mark_pos = None
        col = display_width_between(
            self.buffer.lines[self.cursor_y], 0, self.cursor_x,
            self._tab_width_value())
        tab.rect_anchor = (self.cursor_y, col)
        self.set_status(
            "Rectangular selection: arrows extend, type to edit "
            "all rows, Esc to clear.", timeout=3)

    def _command_multicursor(self, *args):
        action = args[0].lower() if args else ""
        if len(args) > 1 or action not in (
                "above", "below", "next", "rect", "clear"):
            self.set_status(
                "Usage: multicursor above|below|next|rect|clear",
                timeout=3)
            return
        if action == "above":
            self._multi_add_vertical(-1)
        elif action == "below":
            self._multi_add_vertical(1)
        elif action == "next":
            self._multi_next_occurrence()
        elif action == "rect":
            self._toggle_rect_selection()
        else:
            self._clear_multicursor()
            self.set_status("Multi-cursor cleared.", timeout=2)

    # --- マクロ記録 ---
    def _record_op(self, op):
        if getattr(self, "_macro_recording", False) and \
                not getattr(self, "_macro_replaying", False):
            self._macro_ops.append(op)

    def _command_record(self, *args):
        """record start|stop|play|save [name]。操作を記録して再生・保存。"""
        action = args[0] if args else "toggle"
        if action in ("start", "toggle") and \
                not self._macro_recording:
            self._macro_recording = True
            self._macro_ops = []
            self.set_status(
                "Recording macro. :record stop to finish.", timeout=3)
            return
        if action in ("stop", "toggle"):
            self._macro_recording = False
            self.set_status(
                f"Recorded {len(self._macro_ops)} op(s). "
                ":record play / :record save <name>", timeout=4)
            return
        if action == "play":
            if not self._macro_ops:
                self.set_status("Nothing recorded.", timeout=2)
                return
            self._macro_replaying = True
            try:
                for op in list(self._macro_ops):
                    kind = op[0]
                    if kind == "command":
                        self.execute_command(op[1])
                    elif kind == "text":
                        self.insert_text(op[1])
                    elif kind == "enter":
                        self.handle_enter_input()
                    elif kind == "tab":
                        self.handle_tab_input()
            finally:
                self._macro_replaying = False
            self.set_status("Macro played.", timeout=2)
            return
        if action == "save":
            if not self._macro_ops:
                self.set_status("Nothing recorded.", timeout=2)
                return
            name = args[1] if len(args) > 1 else "recorded"
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
                self.set_status("Invalid macro name.", timeout=3)
                return
            if not name.endswith(".caffeine"):
                name += ".caffeine"
            macro_dir = os.path.join(get_config_dir(), "macros")
            try:
                os.makedirs(macro_dir, exist_ok=True)
                lines = []
                for op in self._macro_ops:
                    if op[0] == "command":
                        lines.append(f'COMMAND "{op[1]}"')
                    elif op[0] == "text":
                        # burst 入力は改行・タブを含む全文が1操作に
                        # なるので、保存時もエスケープして1行に保つ
                        # (読み込み側 _decode_macro_escapes が戻す)
                        escaped = op[1].replace("\\", "\\\\") \
                            .replace('"', '\\"') \
                            .replace("\n", "\\n") \
                            .replace("\t", "\\t") \
                            .replace("\r", "\\r")
                        lines.append(f'INSERT "{escaped}"')
                    elif op[0] == "enter":
                        lines.append('INSERT "\\n"')
                    elif op[0] == "tab":
                        lines.append('INSERT "\\t"')
                path = os.path.join(macro_dir, name)
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")
            except OSError as e:
                self.set_status(f"Macro save error: {e}", timeout=4)
                return
            self.set_status(f"Saved macro: {path}", timeout=4)
            return
        self.set_status(
            "Usage: record start|stop|play|save [name]", timeout=3)

    # --- キーバインド変更 ---
    def _run_keybinding_action(self, action):
        """アクション名の操作を実行したら True。"""
        actions = {
            "close_tab": lambda: self.close_current_tab(),
            "quit_editor": self.quit_editor,
            "new_start": self.new_tab,
            "next_tab": self.next_tab,
            "save": self.save_file,
            "cut": self.perform_cut,
            "paste": self.perform_paste,
            "search": lambda: self._open_search(),
            "undo": self.undo,
            "redo": self.redo,
            "copy": self.perform_copy,
            "build": self.run_build_command,
            "select_all": self.select_all,
            "goto": self.goto_line,
            "delete_line": self.delete_line,
            "comment": self.toggle_comment,
            "explorer": self.toggle_explorer,
            "terminal": self.toggle_terminal,
            "line_home": lambda: self.move_cursor(
                self.cursor_y, 0, update_desired_x=True),
            "line_end": lambda: self.move_cursor(
                self.cursor_y, len(self.buffer.lines[self.cursor_y]),
                update_desired_x=True),
            "command": self.enter_command_mode,
            "diff": self.show_diff,
            "template": self._select_and_insert_template,
            "relative_linenum": self.toggle_relative_linenum,
            "split_pane": self.switch_split_pane,
            "lsp_definition": self._command_definition,
            "lsp_hover": self._command_hover,
            "lsp_rename": self._command_rename,
            "lsp_references": self._command_references,
            "lsp_code_action": self._command_code_action,
            "multicursor_next": self._multi_next_occurrence,
            "multicursor_rect": self._toggle_rect_selection,
        }
        if action == "mark":
            if self.mark_pos is not None:
                self.mark_pos = None
                self.set_status("Mark Unset", timeout=2)
            else:
                self.mark_pos = (self.cursor_y, self.cursor_x)
                self.set_status("Mark Set", timeout=2)
            return True
        func = actions.get(action)
        if func is None:
            return False
        result = func()
        if action == "close_tab" and result:
            self.should_exit = True
        return True

    def _dispatch_custom_keybinding(self, key_code=None,
                                    char_input=None, alt_char=None,
                                    shift_fkey=None):
        """設定で割り当て直したキーがあれば実行して True。"""
        bindings = getattr(self, "_custom_keybindings", None) or {}
        if not bindings or self.active_pane != 'editor':
            return False
        fkey = None
        if isinstance(key_code, int) and \
                curses.KEY_F1 <= key_code <= curses.KEY_F12:
            fkey = key_code - curses.KEY_F1 + 1
        elif isinstance(key_code, int) and \
                curses.KEY_F1 + 12 <= key_code <= curses.KEY_F1 + 23:
            # ncurses は Shift+F1〜F12 を F13〜F24 として渡す
            shift_fkey = key_code - curses.KEY_F1 - 11
        for action, parsed in bindings.items():
            if key_event_matches(parsed, key_code=key_code,
                                 char_input=char_input,
                                 alt_char=alt_char, fkey=fkey,
                                 shift_fkey=shift_fkey):
                return self._run_keybinding_action(action)
        return False

    def _default_key_suppressed(self, key_code=None,
                                char_input=None, alt_char=None,
                                shift_fkey=None):
        """移動済みアクションの既定キーなら True (実行しない)。"""
        bindings = getattr(self, "_custom_keybindings", None) or {}
        if not bindings:
            return False
        fkey = None
        if isinstance(key_code, int) and \
                curses.KEY_F1 <= key_code <= curses.KEY_F12:
            fkey = key_code - curses.KEY_F1 + 1
        elif isinstance(key_code, int) and \
                curses.KEY_F1 + 12 <= key_code <= curses.KEY_F1 + 23:
            shift_fkey = key_code - curses.KEY_F1 - 11
        return default_key_suppressed(
            bindings, key_code=key_code, char_input=char_input,
            alt_char=alt_char, fkey=fkey, shift_fkey=shift_fkey)

    def quit_editor(self):
        """エディタ全体を終了する。終了したら True、中止なら False。

        タブを1つずつ閉じるのではなく、未保存・ピン留めを最初に
        まとめて確認する。途中でキャンセルしてもタブは減らない
        (保存済みになったタブの変更だけが残る)。
        """
        tabs = list(getattr(self, "tabs", []) or [])
        unsaved = [i for i, tab in enumerate(tabs)
                   if getattr(tab, "modified", False)
                   and not getattr(tab, "read_only", False)]
        pinned = sum(1 for tab in tabs if getattr(tab, "pinned", False))
        if unsaved:
            note = f", {pinned} pinned" if pinned else ""
            answer = self._prompt_for_confirmation(
                f"Quit editor: {len(unsaved)} unsaved tab(s){note}. "
                "Save all and quit? (y/n/Esc)")
            if answer is None:
                self.set_status("Cancelled.", timeout=2)
                return False
            if answer:
                if not self._save_all_tabs(unsaved):
                    return False
            elif not self._prompt_for_confirmation(
                    "Discard unsaved changes and quit? (y/n/Esc)"):
                self.set_status("Cancelled.", timeout=2)
                return False
        elif pinned:
            if not self._prompt_for_confirmation(
                    f"Quit editor: {pinned} pinned tab(s). "
                    "Quit anyway? (y/n/Esc)"):
                self.set_status("Cancelled.", timeout=2)
                return False
        # 閉じたタブが次回起動時に蘇らないよう、空のセッションを
        # 保存してから終了する (最後のタブを閉じた場合と同じ)。
        self.tabs = []
        self.active_tab_idx = 0
        self.split_enabled = False
        self._split_tabs = [None, None]
        self._split_views = [None, None]
        self._save_session_now()
        self.should_exit = True
        return True

    def _save_all_tabs(self, indices):
        """指定タブを順に保存する。失敗・中止で False (タブは残る)。"""
        original = self.active_tab_idx
        try:
            for idx in indices:
                self._activate_tab(idx)
                if not self.save_file():
                    self.set_status(
                        "Save failed. Editor kept open.", timeout=3)
                    return False
            return True
        finally:
            if getattr(self, "tabs", None):
                self._activate_tab(original)

    def _command_quit(self, *args):
        """'quit'/'quitall'コマンド: エディタ全体を終了する"""
        if self._reject_extra_args(args, "quit"):
            return
        self.quit_editor()

    def _command_new(self, *args):
        """'new'コマンド: 新しい空のタブを作成"""
        if self._reject_extra_args(args, "new"):
            return
        self.new_tab()

    def _command_template(self, *args):
        """'template'コマンド: 言語名でテンプレートを挿入するか、選択画面を表示する"""
        if len(args) > 1:
            self.set_status("Usage: template [language]", timeout=3)
            return
        lang = args[0] if args else None
        templates = self.config.get("templates", {})
        if not templates:
            self.set_status("テンプレートが定義されていません。", timeout=3)
            return

        if lang:
            if lang in templates:
                self.insert_text(templates[lang])
                self.set_status(f"'{lang}' テンプレートを挿入しました。", timeout=3)
            else:
                self.set_status(f"'{lang}' テンプレートが見つかりません。", timeout=3)
        else:
            self._select_and_insert_template()

    def _command_macro(self, filename=None, *args):
        """'macro'コマンド: .caffeine マクロファイルを実行する"""
        if args or not filename:
            self.set_status("Usage: macro <filename>", timeout=3)
            return
        self.macro_manager.run_file(os.path.expanduser(filename))

    def _command_set(self, key=None, value=None, *args):
        """'set'コマンド: 設定値を変更する。

        :set <key> で現在値を表示、:set <key> <value> で変更する。
        session_restore は auto/manual/off も受け付ける。数値は
        許容範囲にクランプし、vim_mode 等は即座に反映する。
        show_minimap の変更は setting.json に保存される。
        色は :set colors.header_bg RED のように個別に変えられる
        (設定画面には colors 項目がないため)。保存は設定画面の
        ^O か setting.json の直接編集で行う。
        """
        if args or not key:
            self.set_status("Usage: set <key> [value]", timeout=3)
            return
        if key.startswith("colors."):
            color_key = key[len("colors."):]
            colors = self.config.get("colors")
            if not isinstance(colors, dict) or color_key not in colors:
                self.set_status(
                    f"Unknown color setting: '{key}'. "
                    f"Use one of: {', '.join(sorted(DEFAULT_CONFIG['colors']))}",
                    timeout=5)
                return
            if value is None:
                self.set_status(f"{key} = {colors[color_key]!r}",
                                timeout=3)
                return
            color_name = str(value).strip().upper()
            if color_name not in COLOR_MAP:
                self.set_status(
                    f"Invalid color '{value}'. Use one of: "
                    f"{', '.join(sorted(COLOR_MAP))}", timeout=5)
                return
            colors[color_key] = color_name
            self._apply_config_side_effects("colors")
            self.set_status(
                f"Set {key} = {color_name} "
                "(save via Settings ^O or setting.json)", timeout=4)
            return
        if key not in self.config:
            self.set_status(f"Unknown setting: '{key}'", timeout=3)
            return
        if value is None:
            self.set_status(f"{key} = {self.config[key]!r}", timeout=3)
            return
        if isinstance(self.config[key], (list, dict)):
            if key == "colors":
                guidance = ("use :set colors.<name> <COLOR> "
                            "(e.g. :set colors.header_bg RED), "
                            "or edit setting.json")
            else:
                guidance = "edit it in setting.json, then :reload"
            self.set_status(
                f"'{key}' cannot be set as a whole with :set; {guidance}.",
                timeout=5)
            return

        current = self.config[key]
        try:
            if key == "session_restore":
                new_value = normalize_session_restore_value(value)
                if new_value is None:
                    raise ValueError(value)
            elif isinstance(current, bool):
                lowered = str(value).strip().lower()
                if lowered not in ("true", "1", "yes", "on",
                                   "false", "0", "no", "off"):
                    raise ValueError(value)
                new_value = lowered in ("true", "1", "yes", "on")
            elif isinstance(current, int):
                new_value = clamp_config_value(key, int(value))
            elif isinstance(current, float):
                new_value = clamp_config_value(key, float(value))
            elif isinstance(current, str):
                # enum・backup_subdir 等は sanitize と同じ検証を通す
                checked = sanitize_config({key: value}, DEFAULT_CONFIG)
                if key in DEFAULT_CONFIG and checked[key] != value:
                    raise ValueError(value)
                new_value = value
            else:
                new_value = type(current)(value)
        except (ValueError, TypeError):
            if key == "session_restore":
                self.set_status(
                    "Invalid value for 'session_restore'. "
                    "Use auto/manual/off.", timeout=4)
            else:
                self.set_status(
                    f"Invalid value for '{key}'.", timeout=4)
            return

        previous_session_mode = session_restore_mode(
            self.config.get("session_restore", True))
        self.config[key] = new_value
        self._apply_config_side_effects(
            key, persist_minimap=(key == "show_minimap"),
            previous_session_mode=previous_session_mode)
        manager = getattr(self, "settings_manager", None)
        if manager is not None:
            manager.config = self.config
            manager.sync_values()
        self.set_status(f"Set {key} = {new_value}", timeout=3)
        if key in ("tab_width", "explorer_width", "terminal_height",
                   "show_minimap", "minimap_width", "tab_layout",
                   "vertical_tab_width", "show_breadcrumb",
                   "highlight_cursor_line", "show_current_function",
                   "show_diagnostics_inline",
                   "show_relative_linenum", "explorer_icon_theme",
                   "explorer_show_details", "show_explorer_default",
                   "show_terminal_default", "vim_mode"):
            if getattr(self, "stdscr", None) is not None:
                try:
                    self.redraw_screen()
                except Exception:
                    pass

    # --- Predictive Text Methods ---
    def _update_suggestions(self):
        """カーソル位置に基づいて補完候補を更新する (タブ単位)。

        予測変換を即座に出し、LSPが有効なら裏で候補を取りに行って
        届いたら差し替える (入力をもたつかせない)。
        """
        predictive = bool(
            self.config.get("enable_predictive_text", False))
        if not predictive and not self._lsp_active_for(
                self.current_tab):
            self._clear_suggestions()
            return
        if not (0 <= self.cursor_y < len(self.buffer.lines)):
            self._clear_suggestions()
            return

        line = self.buffer.lines[self.cursor_y]
        cursor_x = max(0, min(self.cursor_x, len(line)))
        if cursor_x == 0:
            self._clear_suggestions()
            return

        # Find the start of the current word
        start_x = cursor_x
        # 英数字かアンダースコアを単語構成文字とみなす
        while start_x > 0 and (line[start_x - 1].isalnum() or line[start_x - 1] == '_'):
            start_x -= 1

        current_word = line[start_x:cursor_x]

        if len(current_word) < 2: # 2文字以上入力されたら候補を探す
            self._clear_suggestions()
            return

        # Scan buffer for suggestions (予測変換。LSP候補は後から差し替え)
        candidates = set()
        if predictive:
            # \b is word boundary, re.escape escapes special characters in the word
            pattern = re.compile(r'\b' + re.escape(current_word) + r'\w*\b')
            for buffer_line in self.buffer.lines:
                for match in pattern.finditer(buffer_line):
                    # 自分自身は候補に含めない
                    if match.group(0) != current_word:
                        candidates.add(match.group(0))

        # Sort and limit suggestions
        sorted_candidates = sorted(list(candidates))

        if sorted_candidates:
            self.suggestions = sorted_candidates[:5] # 最大5件まで
            self.suggestion_active = True
            self.selected_suggestion_idx = 0
            self.suggestion_word_start = (self.cursor_y, start_x)
        else:
            self._clear_suggestions()
        self._lsp_maybe_request_completion(current_word, start_x)

    def _apply_suggestion(self):
        """選択された予測候補を適用する。位置が合わなければ何もしない。"""
        if not self.suggestion_active or not self.suggestions:
            return False
        if self.current_tab.read_only:
            self._clear_suggestions()
            return False
        word_start = self.suggestion_word_start
        if not word_start:
            self._clear_suggestions()
            return False
        y, start_x = word_start
        # 候補が別タブ/別位置のものなら適用しない (タブ跨ぎ破壊防止)
        if y != self.cursor_y or not (0 <= y < len(self.buffer.lines)):
            self._clear_suggestions()
            return False
        line = self.buffer.lines[y]
        if not (0 <= start_x <= self.cursor_x <= len(line)):
            self._clear_suggestions()
            return False
        if not (0 <= self.selected_suggestion_idx < len(self.suggestions)):
            self._clear_suggestions()
            return False

        current_word = line[start_x:self.cursor_x]
        selected_suggestion = self.suggestions[self.selected_suggestion_idx]

        # 候補が現在の単語と一致しなくなったらキャンセル
        if not current_word or not selected_suggestion.startswith(current_word):
            self._clear_suggestions()
            return False

        text_to_insert = selected_suggestion[len(current_word):]
        if not text_to_insert:
            self._clear_suggestions()
            return False

        # LSP候補の追加編集 (Goの自動import等)。文脈が一致するときだけ。
        additional_edits = []
        if getattr(self, "_lsp_completion_edits_context", None) == \
                (id(self.current_tab), y, start_x, current_word):
            additional_edits = getattr(
                self, "_lsp_completion_edits", {}).get(
                    selected_suggestion) or []
            if additional_edits and not \
                    self._lsp_additional_edits_safe(
                        additional_edits, y, start_x):
                additional_edits = []

        self.save_history()

        group = self._snippet_current
        if not additional_edits and group \
                and len(group.get("positions", [])) > 1 \
                and self._snippet_group_valid(group):
            # ミラー付きタブストップ編集中ならミラーにも反映する
            py, px, plen = group["positions"][0]
            if y == py and px <= self.cursor_x <= px + plen:
                offset = self.cursor_x - px
                new_text = group["text"][:offset] + text_to_insert \
                    + group["text"][offset:]
                if self._snippet_apply_text(group, new_text):
                    self.move_cursor(y, self.cursor_x + len(text_to_insert),
                                     update_desired_x=True)
                    self.modified = True
                    self._clear_suggestions()
                    return True

        # 単語の残りを挿入
        prefix = line[:self.cursor_x]
        suffix = line[self.cursor_x:]
        self.buffer.lines[y] = prefix + text_to_insert + suffix
        new_cursor_x = self.cursor_x + len(text_to_insert)

        # 追加編集 (自動import等) を当て、行ずれ分カーソルを追随させる
        line_shift = 0
        if additional_edits:
            line_shift = self._lsp_apply_additional_edits(
                additional_edits, y)
        self._lsp_completion_edits = {}
        self._lsp_completion_edits_context = None

        # カーソルを単語の末尾に移動
        self.move_cursor(y + line_shift, new_cursor_x,
                         update_desired_x=True)
        self.modified = True

        # 候補表示をリセット
        self._clear_suggestions()
        return True

    # -----------------------------

    # --- セッション復元 / 最近開いたファイル / 自動保存 ---
    def _has_restorable_session(self):
        """スタート画面に復元選択肢を出せるか。"""
        if session_restore_mode(self.config.get("session_restore", True)) == "off":
            return False
        return load_session(self._session_path) is not None

    def _restore_session(self):
        """前回終了時に開いていたタブを復元する。復元できたら True。

        既存タブは捨てずにマージする: 未保存タブや編集中のタブは残し、
        既に開いているファイルは重複させない。空の無名タブ1つだけの
        場合 (起動直後) はそれを置き換える。読込に失敗したタブが
        active だった場合は、最も近い復元タブを active にする。
        """
        if session_restore_mode(self.config.get("session_restore", True)) == "off":
            return False
        session = load_session(self._session_path)
        if not session:
            self._session_restore_pending = False
            return False
        restored = []        # (元の位置, EditorTab)
        for orig_idx, entry in enumerate(session["tabs"]):
            filename = entry["filename"]
            if filename is None:
                # ピン留め無名タブ: 保存された本文ごと復元する
                lines = entry.get("lines") or [""]
                tab = EditorTab(Buffer(list(lines)), None, None, None)
                tab.cursor_y = max(0, min(entry.get("cursor_y", 0),
                                          len(lines) - 1))
                tab.cursor_x = max(0, min(entry.get("cursor_x", 0),
                                          len(lines[tab.cursor_y])))
                tab.scroll_offset = max(
                    0, min(entry.get("scroll_offset", 0), len(lines) - 1))
                tab.pinned = True
                tab.modified = list(lines) != [""]
                tab.saved_lines = [""]
                tab.saved_line_endings = [""]
                tab.saved_final_newline = False
                tab.saved_newline = "\n"
                tab.desired_x = display_width_between(
                    lines[tab.cursor_y], 0, tab.cursor_x,
                    self._tab_width_value())
                tab.history_obj.limit = self.config.get("history_limit", 50)
                restored.append((orig_idx, tab))
                continue
            _full = self.load_file_full(filename)
            lines, err = _full["lines"], _full["error"]
            nl, final_nl, endings = (_full["newline"],
                                     _full["final_newline"],
                                     _full["line_endings"])
            if err:
                continue
            try:
                mtime = os.path.getmtime(filename)
            except OSError:
                mtime = None
            tab = EditorTab(Buffer(lines), filename, self.detect_syntax(filename), mtime)
            tab.newline = nl
            tab.final_newline = final_nl
            tab.line_endings = endings
            self._apply_file_metadata(tab, _full)
            tab.mark_saved()
            tab.cursor_y = max(0, min(entry.get("cursor_y", 0), len(lines) - 1))
            tab.cursor_x = max(0, min(entry.get("cursor_x", 0), len(lines[tab.cursor_y])))
            tab.scroll_offset = max(0, min(entry.get("scroll_offset", 0), len(lines) - 1))
            tab.col_offset = max(0, min(entry.get("col_offset", 0),
                                        len(lines[tab.cursor_y])))
            tab.pinned = bool(entry.get("pinned", False))
            tab.desired_x = display_width_between(
                lines[tab.cursor_y], 0, tab.cursor_x,
                self._tab_width_value())
            tab.history_obj.limit = self.config.get("history_limit", 50)
            self._update_tab_git_status(tab)
            restored.append((orig_idx, tab))
        if not restored:
            self._session_restore_pending = False
            return False

        # セッション自体に同一のピン留め無名タブが重複していたら
        # 先のものだけ残す (過去の増殖分もここで解消する)
        deduped = []
        dropped_to_kept = {}
        for orig_idx, tab in restored:
            kept_orig = None
            if tab.filename is None:
                for other_orig, other in deduped:
                    if other.filename is None \
                            and list(other.buffer.lines) == \
                            list(tab.buffer.lines) \
                            and other.cursor_y == tab.cursor_y \
                            and other.cursor_x == tab.cursor_x:
                        kept_orig = other_orig
                        break
            if kept_orig is not None:
                dropped_to_kept[orig_idx] = kept_orig
                continue
            deduped.append((orig_idx, tab))
        restored = deduped

        # active だったタブが読込失敗で落ちていたら最も近いものを選ぶ
        session_active = session.get("active_idx", 0)
        if not isinstance(session_active, int) \
                or isinstance(session_active, bool):
            session_active = 0
        session_active = dropped_to_kept.get(session_active,
                                             session_active)
        active_orig = None
        for orig_idx, _tab in restored:
            if orig_idx >= session_active:
                active_orig = orig_idx
                break
        if active_orig is None:
            active_orig = restored[-1][0]

        existing = list(getattr(self, "tabs", []) or [])
        pristine = (
            len(existing) == 1
            and not existing[0].filename
            and not existing[0].modified
            and not getattr(existing[0], "pinned", False)
            and existing[0].buffer.lines == [""]
            and not existing[0].read_only)
        if pristine or not existing:
            self.tabs = [tab for _orig, tab in restored]
            self.active_tab_idx = next(
                i for i, (orig, _t) in enumerate(restored)
                if orig == active_orig)
        else:
            # 既存タブ (未保存含む) を残してマージする
            by_path = {}
            for i, tab in enumerate(existing):
                if tab.filename and "://" not in tab.filename:
                    by_path.setdefault(canonical_path(tab.filename), i)
            merged = list(existing)
            active_idx = self.active_tab_idx
            for orig_idx, tab in restored:
                if tab.filename is None:
                    # ピン留め無名タブは本文+カーソルが同一なら
                    # 重複させない (:restore 繰り返しで増殖しない)
                    duplicate_idx = None
                    for i, other in enumerate(merged):
                        if other.filename is None \
                                and getattr(other, "pinned", False) \
                                and list(other.buffer.lines) == \
                                list(tab.buffer.lines) \
                                and other.cursor_y == tab.cursor_y \
                                and other.cursor_x == tab.cursor_x:
                            duplicate_idx = i
                            break
                    if duplicate_idx is None:
                        merged.append(tab)
                        duplicate_idx = len(merged) - 1
                    if orig_idx == active_orig:
                        active_idx = duplicate_idx
                    continue
                path = canonical_path(tab.filename)
                if path in by_path:
                    idx = by_path[path]
                else:
                    merged.append(tab)
                    idx = len(merged) - 1
                    by_path[path] = idx
                if orig_idx == active_orig:
                    active_idx = idx
            old_tab = self.current_tab
            self._clear_suggestions(old_tab)
            self._clear_snippet_selection(old_tab)
            self.tabs = merged
            self.active_tab_idx = max(0, min(active_idx, len(merged) - 1))
            self._clear_suggestions()
            self._clear_snippet_selection()
        # 保存時のスクロール位置がカーソルを含んでいなくても、
        # 復元直後にカーソルが見えるようクランプする
        for tab in self.tabs:
            tab.cursor_y = max(
                0, min(tab.cursor_y, len(tab.buffer.lines) - 1))
            tab.cursor_x = max(
                0, min(tab.cursor_x,
                       len(tab.buffer.lines[tab.cursor_y])))
            tab.scroll_offset = max(
                0, min(tab.scroll_offset, tab.cursor_y))
            tab.col_offset = max(
                0, min(tab.col_offset, tab.cursor_x))
        if getattr(self, "height", None) and getattr(self, "width", None):
            self._ensure_cursor_visible()
        self._session_restored = True
        self._session_restore_pending = False
        return True

    def _command_restore(self, *args):
        """'restore'コマンド: 前回セッションのタブをマージ復元する。"""
        if self._reject_extra_args(args, "restore"):
            return
        if session_restore_mode(self.config.get("session_restore", True)) == "off":
            self.set_status(
                "Session restore is off (session_restore).", timeout=3)
            return
        if self._restore_session():
            self.set_status("Session restored.", timeout=3)
        else:
            self.set_status("No session to restore.", timeout=3)

    def _save_session_now(self):
        if session_restore_mode(self.config.get("session_restore", True)) == "off":
            return
        if getattr(self, "_session_restore_pending", False):
            # 復元可否が決まるまで前回セッションを上書きしない
            return
        session_path = getattr(self, "_session_path", None)
        if not session_path:
            return
        tabs = []
        for tab in getattr(self, "tabs", []) or []:
            entry = {
                "filename": tab.filename,
                "cursor_y": tab.cursor_y,
                "cursor_x": tab.cursor_x,
                "scroll_offset": tab.scroll_offset,
                "col_offset": tab.col_offset,
                "pinned": getattr(tab, "pinned", False),
            }
            if not tab.filename and entry["pinned"]:
                # ピン留め無名タブは本文ごと保存する
                entry["lines"] = list(tab.buffer.lines)
            tabs.append(entry)
        # 変化がなければファイル書き込みをスキップ (2秒ごとの無駄なI/O回避)
        snapshot = (self.active_tab_idx,
                    tuple(tuple(sorted(
                        (k, tuple(v) if isinstance(v, list) else v)
                        for k, v in entry.items())) for entry in tabs))
        if snapshot != getattr(self, "_last_session_snapshot", None):
            if save_session(session_path, tabs, self.active_tab_idx):
                self._last_session_snapshot = snapshot
                self._session_save_failed = False
            else:
                # 失敗したらスナップショットを進めない: 次回の
                # 定期保存で同じ内容を再試行する。通知は連続失敗で
                # 一度だけ (2秒ごとに積まない)。
                if not getattr(self, "_session_save_failed", False):
                    self._queue_notice(
                        "Could not save session "
                        f"({session_path}); will retry.")
                self._session_save_failed = True
        self._last_session_save = time.time()

    def _maybe_autosave(self):
        """自動保存が有効で間隔を過ぎていれば、変更のあるタブを保存する。"""
        if not self.config.get("autosave", False):
            return
        interval = self.config.get("autosave_interval", 30)
        if not isinstance(interval, (int, float)) or interval <= 0:
            interval = 30
        now = time.time()
        if now - self._last_autosave < interval:
            return
        self._last_autosave = now
        current = self.active_tab_idx
        try:
            self._autosave_tabs()
        finally:
            self.active_tab_idx = current

    def _autosave_tabs(self):
        for idx, tab in enumerate(self.tabs):
            if tab.modified and tab.filename and not tab.read_only:
                # 外部で変更されていたら無言で上書きしない
                try:
                    disk_mtime = os.path.getmtime(tab.filename)
                except OSError:
                    disk_mtime = None
                if tab.file_mtime and disk_mtime and disk_mtime != tab.file_mtime:
                    self.set_status(f"Autosave skipped (changed on disk): {tab.filename}", timeout=4)
                    continue
                self.active_tab_idx = idx
                if self.save_file(make_backup=False):
                    self.set_status(f"Autosaved {tab.filename}", timeout=2)

    # --- 行の複製 / 移動 ---
    def duplicate_current_line(self, direction=1):
        self._clear_multicursor()
        if self.current_tab.read_only:
            return
        if not self.buffer.lines:
            return
        self._invalidate_transient_state()
        self.save_history()
        new_y = duplicate_line(self.buffer.lines, self.cursor_y, direction)
        self.move_cursor(new_y, self.cursor_x, update_desired_x=True)
        self.modified = True

    def move_current_line(self, direction):
        self._clear_multicursor()
        if self.current_tab.read_only:
            return
        target = self.cursor_y + direction
        if not (0 <= target < len(self.buffer.lines)):
            # 先頭行で Alt+↑ 等: 無変更なので modified にしない
            return
        if self.buffer.lines[self.cursor_y] == self.buffer.lines[target]:
            # 同じ内容の入れ替えも実質無変更 (カーソルだけ動かす)
            self.move_cursor(target, self.cursor_x,
                             update_desired_x=True)
            return
        self._invalidate_transient_state()
        self.save_history()
        new_y = move_line(self.buffer.lines, self.cursor_y, direction)
        self.move_cursor(new_y, self.cursor_x, update_desired_x=True)
        self.modified = True

    # --- 最近開いたファイル / ファジーファイルオープン ---
    def _command_recent(self, *args):
        if self._reject_extra_args(args, "recent"):
            return
        recent = load_recent_files(self._recent_path)
        if not recent:
            self.set_status("No recent files.", timeout=3)
            return
        choice = self._select_from_list("--- Recent Files ---", recent)
        if choice is not None:
            self._command_open(choice)

    def _command_fuzzy_open(self, query=None, *args):
        if args:
            query = " ".join([query] + list(args)) if query else " ".join(args)
        files = list_files_for_fuzzy(
            ".", respect_gitignore=self.config.get(
                "respect_gitignore", True))
        if not files:
            self.set_status("No files found.", timeout=3)
            return
        choice = self._fuzzy_select(files, initial_query=query or "")
        if choice is not None:
            self._command_open(choice)

    @staticmethod
    def _wrap_display_text(text, width):
        """表示幅 width で折り返す (全角文字を割らない)。"""
        if width <= 0:
            return []
        lines = []
        for paragraph in (text or "").split("\n"):
            if not paragraph:
                lines.append("")
                continue
            current = ""
            current_width = 0
            for word in paragraph.split(" "):
                word_width = get_string_display_width(word)
                if current and current_width + 1 + word_width > width:
                    lines.append(current)
                    current, current_width = "", 0
                # 幅より長い単語は表示幅で割る。
                while word_width > width:
                    head = slice_to_width(word, width)
                    if not head:
                        break
                    lines.append(head)
                    word = word[len(head):]
                    word_width = get_string_display_width(word)
                if current:
                    current += " " + word
                    current_width += 1 + word_width
                else:
                    current, current_width = word, word_width
            lines.append(current)
        return lines

    @staticmethod
    def _slice_display_from(text, start_width):
        """表示幅 start_width の位置から後ろを返す (横スクロール用)。"""
        if start_width <= 0:
            return text
        skipped = 0
        clusters = grapheme_clusters(text)
        for i, cluster in enumerate(clusters):
            if skipped >= start_width:
                return "".join(clusters[i:])
            skipped += cluster_display_width(cluster)
        return ""

    def _select_from_list(self, title, items, return_index=False,
                          on_delete=None, header=None, details=None):
        """リストから1件選ばせる。選択された項目か None を返す。

        return_index=True なら選択位置（int）か None を返す。
        on_delete(index) を渡すと d / Delete で選択中項目を消せる。
        on_delete が True を返した項目は items からも取り除く。
        header は項目の上に置く列見出し、details は項目ごとの
        詳細文字列で、選択中項目の分を下部に折り返して全文出す。
        左右キーで項目を横スクロールできる。
        """
        selected = 0
        hscroll = 0
        offset = 0
        # 非同期イベント (LSP応答) から呼ばれてもメインループの
        # 読み取りタイムアウトで空回りしないようブロッキングに
        try:
            self.stdscr.timeout(-1)
        except (curses.error, AttributeError):
            pass
        while True:
            self.stdscr.erase()
            self.height, self.width = self.stdscr.getmaxyx()
            self.safe_addstr(1, 2, title,
                             curses.color_pair(1) | curses.A_BOLD)
            detail_lines = []
            if details and items and self.height >= 12:
                detail_lines = self._wrap_display_text(
                    details[selected], max(10, self.width - 4))
                cap = min(8, self.height // 3)
                if len(detail_lines) > cap:
                    detail_lines = detail_lines[:cap]
                    detail_lines[-1] += " …"
            reserve = len(detail_lines) + 1 if detail_lines else 0
            max_items = max(1, self.height - 4 - reserve)
            if selected < offset:
                offset = selected
            elif selected >= offset + max_items:
                offset = selected - max_items + 1
            if header:
                self.safe_addstr(
                    2, 3,
                    self._slice_display_from(header, hscroll),
                    curses.color_pair(29) | curses.A_BOLD)
            for i in range(max_items):
                idx = offset + i
                if idx >= len(items):
                    break
                attr = curses.color_pair(1) | curses.A_REVERSE \
                    if idx == selected else curses.color_pair(1)
                text = self._slice_display_from(items[idx],
                                                hscroll)
                self.safe_addstr(3 + i, 2, f" {text} ", attr)
            if detail_lines:
                separator_y = self.height - 2 - len(detail_lines)
                self.safe_addstr(
                    separator_y, 2, "-" * max(0, self.width - 4),
                    curses.color_pair(29))
                for i, line in enumerate(detail_lines):
                    self.safe_addstr(
                        separator_y + 1 + i, 2, line,
                        curses.color_pair(1))
            footer = "[Up/Down] Select  [Enter] Open  [Esc] Cancel"
            if header or details:
                footer += "  [Left/Right] Scroll"
            if on_delete is not None:
                footer += "  [d/Delete] Delete"
            self.safe_addstr(self.height - 1, 2, footer,
                             curses.color_pair(29))
            self.stdscr.refresh()
            try:
                ch = self._get_ch()
            except curses.error:
                continue
            if self._modal_escape_consumed(ch):
                continue
            if ch == curses.KEY_UP:
                selected = (selected - 1) % len(items)
            elif ch == curses.KEY_DOWN:
                selected = (selected + 1) % len(items)
            elif ch == curses.KEY_PPAGE:
                selected = max(0, selected - max_items)
            elif ch == curses.KEY_NPAGE:
                selected = min(len(items) - 1, selected + max_items)
            elif ch == curses.KEY_HOME:
                selected = 0
            elif ch == curses.KEY_END:
                selected = len(items) - 1
            elif ch == curses.KEY_LEFT:
                hscroll = max(0, hscroll - 10)
            elif ch == curses.KEY_RIGHT:
                hscroll += 10
            elif ch in (KEY_ENTER, KEY_RETURN):
                return selected if return_index else items[selected]
            elif on_delete is not None and ch in (
                    ord("d"), curses.KEY_DC):
                if items and on_delete(selected):
                    del items[selected]
                    if details:
                        del details[selected]
                    if not items:
                        return None
                    selected = min(selected, len(items) - 1)
            elif ch == KEY_ESC or ch == CTRL_C:
                return None

    def _fuzzy_select(self, files, initial_query=""):
        """入力で絞り込みながらファイルを選ばせる。"""
        query = initial_query
        selected = 0
        while True:
            matches = fuzzy_filter(query, files, limit=200)
            if selected >= len(matches):
                selected = max(0, len(matches) - 1)
            self.stdscr.erase()
            self.height, self.width = self.stdscr.getmaxyx()
            self.safe_addstr(1, 2, f"Fuzzy open: {query}", curses.color_pair(1) | curses.A_BOLD)
            max_items = max(1, self.height - 5)
            offset = 0
            if selected >= max_items:
                offset = selected - max_items + 1
            for i in range(max_items):
                idx = offset + i
                if idx >= len(matches):
                    break
                attr = curses.color_pair(1) | curses.A_REVERSE if idx == selected else curses.color_pair(1)
                self.safe_addstr(3 + i, 2, f" {matches[idx]} ", attr)
            self.safe_addstr(self.height - 1, 2, "[Type] Filter  [Up/Down] Select  [Enter] Open  [Esc] Cancel", curses.color_pair(29))
            try:
                self.stdscr.move(1, 2 + len("Fuzzy open: ") + len(query))
            except curses.error:
                pass
            self.stdscr.refresh()
            try:
                ch = self._get_wch()
            except curses.error:
                continue
            if ch == "\x1b" or ch == KEY_ESC:
                kind, value = self._read_escape_sequence()
                if kind == "paste":
                    query += self._sanitize_single_line(value)
                    selected = 0
                    continue
                if kind != "esc":
                    continue
                return None
            if ch == curses.KEY_UP:
                if matches:
                    selected = (selected - 1) % len(matches)
            elif ch == curses.KEY_DOWN:
                if matches:
                    selected = (selected + 1) % len(matches)
            elif ch in (KEY_ENTER, KEY_RETURN, "\n", "\r"):
                return matches[selected] if matches else None
            elif ch in (CTRL_C, "\x03"):
                return None
            elif ch in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2, "\x7f", "\x08"):
                query = query[:-1]
                selected = 0
            elif isinstance(ch, str) and len(ch) == 1 and ord(ch) >= 32:
                query += ch
                selected = 0

    @staticmethod
    def _csi_action(seq):
        """CSI/SS3シーケンスを操作名へ変換する (未知なら None)。"""
        return {
            "[A": "up", "[B": "down", "[C": "right", "[D": "left",
            "OA": "up", "OB": "down", "OC": "right", "OD": "left",
            "[H": "home", "[F": "end", "OH": "home", "OF": "end",
            "[1~": "home", "[7~": "home", "[4~": "end", "[8~": "end",
            "[2~": "insert", "[3~": "delete",
            "[5~": "page_up", "[6~": "page_down",
            "[5;2~": "shift_page_up", "[6;2~": "shift_page_down",
            "[5;5~": "ctrl_page_up", "[6;5~": "ctrl_page_down",
            "[Z": "shift_tab",
            "[1;2A": "shift_up", "[1;2B": "shift_down",
            "[1;2C": "shift_right", "[1;2D": "shift_left",
            "[1;3A": "alt_up", "[1;3B": "alt_down",
            "[1;3C": "alt_right", "[1;3D": "alt_left",
            "[1;4A": "alt_shift_up", "[1;4B": "alt_shift_down",
            "[1;4C": "alt_shift_right", "[1;4D": "alt_shift_left",
            "[1;5A": "ctrl_up", "[1;5B": "ctrl_down",
            "[1;5C": "ctrl_right", "[1;5D": "ctrl_left",
            "[5C": "ctrl_right", "[5D": "ctrl_left",
            "[1;6A": "ctrl_shift_up", "[1;6B": "ctrl_shift_down",
            "[1;6C": "ctrl_shift_right", "[1;6D": "ctrl_shift_left",
            "[5;6~": "ctrl_shift_page_up",
            "[6;6~": "ctrl_shift_page_down",
            "[3;5~": "ctrl_delete", "[3;3~": "alt_delete",
            "[1;5H": "ctrl_home", "[1;5F": "ctrl_end",
            "[1;2H": "shift_home", "[1;2F": "shift_end",
            "[1;6H": "ctrl_shift_home", "[1;6F": "ctrl_shift_end",
            "[1;3H": "alt_home", "[1;3F": "alt_end",
            "[1;7A": "ctrl_alt_up", "[1;7B": "ctrl_alt_down",
            "[1;7C": "ctrl_alt_right", "[1;7D": "ctrl_alt_left",
        }.get(seq)

    @staticmethod
    def _special_key_action(key_code):
        """修飾キー付き矢印/Delete等のキーコードを操作名へ変換する。"""
        if not isinstance(key_code, int) or key_code < 0:
            return None
        if key_code == getattr(curses, "KEY_DC", -999):
            return "delete"
        if key_code == getattr(curses, "KEY_SLEFT", -999):
            return "shift_left"
        if key_code == getattr(curses, "KEY_SRIGHT", -999):
            return "shift_right"
        if key_code in (getattr(curses, "KEY_SR", -999),
                        getattr(curses, "KEY_SUP", -998)):
            return "shift_up"
        if key_code in (getattr(curses, "KEY_SF", -999),
                        getattr(curses, "KEY_SDOWN", -998)):
            return "shift_down"
        try:
            name = curses.keyname(key_code).decode()
        except (ValueError, UnicodeDecodeError, curses.error):
            return None
        # ncurses: kLFT2=Shift, 3=Alt, 4=Shift+Alt, 5=Ctrl, 6=Shift+Ctrl
        return {
            'kUP2': 'shift_up', 'kDN2': 'shift_down',
            'kLFT2': 'shift_left', 'kRIT2': 'shift_right',
            'kUP3': 'alt_up', 'kDN3': 'alt_down',
            'kLFT3': 'alt_left', 'kRIT3': 'alt_right',
            'kUP4': 'alt_shift_up', 'kDN4': 'alt_shift_down',
            'kLFT4': 'alt_shift_left', 'kRIT4': 'alt_shift_right',
            'kUP5': 'ctrl_up', 'kDN5': 'ctrl_down',
            'kLFT5': 'ctrl_left', 'kRIT5': 'ctrl_right',
            'kLFT6': 'ctrl_shift_left', 'kRIT6': 'ctrl_shift_right',
            'kDC3': 'alt_delete', 'kDC5': 'ctrl_delete',
            'kHOM2': 'shift_home', 'kEND2': 'shift_end',
            'kHOM5': 'ctrl_home', 'kEND5': 'ctrl_end',
            'kHOM6': 'ctrl_shift_home', 'kEND6': 'ctrl_shift_end',
            'kHOM3': 'alt_home', 'kEND3': 'alt_end',
            'kUP6': 'ctrl_shift_up', 'kDN6': 'ctrl_shift_down',
            'kUP7': 'ctrl_alt_up', 'kDN7': 'ctrl_alt_down',
            'kLFT7': 'ctrl_alt_left', 'kRIT7': 'ctrl_alt_right',
            'kPRV2': 'shift_page_up', 'kNXT2': 'shift_page_down',
            'kPRV5': 'ctrl_page_up', 'kNXT5': 'ctrl_page_down',
            'KEY_SR': 'shift_up', 'KEY_SUP': 'shift_up',
            'KEY_SF': 'shift_down', 'KEY_SDOWN': 'shift_down',
            'KEY_SLEFT': 'shift_left', 'KEY_SRIGHT': 'shift_right',
            'KEY_DC': 'delete',
        }.get(name)

    def _alt_arrow_action(self, key_code):
        """Alt+矢印のキーコードなら (操作, 方向) を返す。"""
        return {
            'alt_up': ('move', -1), 'alt_down': ('move', 1),
            'alt_shift_up': ('dup', -1), 'alt_shift_down': ('dup', 1),
        }.get(self._special_key_action(key_code))

    def _is_shift_up(self, key_code):
        """Shift+↑ のキーコードか (ncurses: KEY_SR / PDCurses: KEY_SUP)。"""
        return Editor._special_key_action(key_code) == "shift_up"

    # --- 単語移動 / 選択 / Delete (本文) ---
    def _word_move_target(self, direction):
        """単語移動の到達位置。移動・Shift選択で共通化し行境界を揃える。

        右: 次の単語先頭 (行末を跨いだら次行のインデント直後、
        空行ではその行頭で止まる)。
        左: 前の単語先頭 (インデント内からは前行の単語へ跨ぐ)。
        """
        y, x = self.cursor_y, self.cursor_x
        lines = self.buffer.lines
        if direction < 0:
            if x > 0:
                nx = word_left_index(lines[y], x)
                if nx > 0 or lines[y][:x].strip():
                    return y, nx
            if y == 0:
                return 0, 0
            prev = lines[y - 1]
            if not prev.strip():
                return y - 1, 0
            return y - 1, word_left_index(prev, len(prev))
        line = lines[y]
        if x < len(line):
            nx = word_right_index(line, x)
            if nx < len(line):
                return y, nx
        if y + 1 >= len(lines):
            return y, len(line)
        nxt = lines[y + 1]
        if not nxt.strip():
            return y + 1, 0
        return y + 1, len(nxt) - len(nxt.lstrip())

    def _move_word(self, direction):
        """Ctrl+←/→, Alt+b/f: 単語単位でカーソルを移動する (行跨ぎ可)。"""
        self._invalidate_transient_state()
        y, x = self._word_move_target(direction)
        self.move_cursor(y, x, update_desired_x=True)

    def _delete_selection_plain(self):
        """選択範囲をコピーせずに削除する。削除したら True。

        Delete/Backspace はカットではないので、システム
        クリップボードを上書きしない。スニペット選択中は
        ミラーへ同期してセッションを保つ。空選択はマークだけ
        解除して False (呼び出し側が通常削除へ落とす)。
        """
        sel = self.get_selection_range()
        if not sel:
            return False
        if sel[0] == sel[1]:
            self.mark_pos = None
            return False
        if getattr(self, "_snippet_selection", False) \
                and self._snippet_replace_selection(""):
            return True
        self._clear_snippet_session(keep_mark=True)
        self.save_history()
        self._delete_selection_for_input()
        self.modified = True
        self._update_suggestions()
        return True

    def _delete_word(self, direction):
        """Alt+Backspace / Alt+d: 単語単位で削除する。"""
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if self._multi_active():
            self._multi_delete_word(direction)
            return
        if self._delete_selection_plain():
            return
        line = self.buffer.lines[self.cursor_y]
        if direction < 0:
            if self.cursor_x == 0:
                if self.cursor_y == 0:
                    return
                # 行頭では前行と結合する (Backspace と同じ)
                self._clear_snippet_session()
                self.save_history()
                prev_len = len(self.buffer.lines[self.cursor_y - 1])
                self.buffer.lines[self.cursor_y - 1] += line
                # 結合後の改行は後ろの行のものを引き継ぐ
                self._merge_line_endings(self.cursor_y - 1,
                                         self.cursor_y)
                del self.buffer.lines[self.cursor_y]
                self.move_cursor(self.cursor_y - 1, prev_len,
                                 update_desired_x=True)
            else:
                start = word_left_index(line, self.cursor_x)
                self._clear_snippet_session()
                self.save_history()
                self.buffer.lines[self.cursor_y] = \
                    line[:start] + line[self.cursor_x:]
                self.move_cursor(self.cursor_y, start,
                                 update_desired_x=True)
        else:
            if self.cursor_x >= len(line):
                if self.cursor_y + 1 >= len(self.buffer):
                    return
                # 行末では次行と結合する (Delete と同じ)
                self._clear_snippet_session()
                self.save_history()
                self.buffer.lines[self.cursor_y] = \
                    line + self.buffer.lines[self.cursor_y + 1]
                self._merge_line_endings(self.cursor_y,
                                         self.cursor_y + 1)
                del self.buffer.lines[self.cursor_y + 1]
            else:
                end = word_right_index(line, self.cursor_x)
                if end == self.cursor_x:
                    end = self.cursor_x + 1
                self._clear_snippet_session()
                self.save_history()
                self.buffer.lines[self.cursor_y] = \
                    line[:self.cursor_x] + line[end:]
        self.modified = True
        self._update_suggestions()

    def _delete_char_forward(self):
        """Deleteキー: カーソル位置の文字 (行末なら次の行) を削除。"""
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if self._multi_active():
            self._multi_delete_forward()
            return
        if self._delete_selection_plain():
            return
        line = self.buffer.lines[self.cursor_y]
        if self.cursor_x < len(line):
            self._clear_snippet_session()
            self.save_history()
            self.buffer.lines[self.cursor_y] = (
                line[:self.cursor_x] + line[self.cursor_x + 1:])
            self.modified = True
        elif self.cursor_y + 1 < len(self.buffer):
            self._clear_snippet_session()
            self.save_history()
            self.buffer.lines[self.cursor_y] = \
                line + self.buffer.lines[self.cursor_y + 1]
            self._merge_line_endings(self.cursor_y, self.cursor_y + 1)
            del self.buffer.lines[self.cursor_y + 1]
            self.modified = True
        self._update_suggestions()

    def _shift_arrow_select(self, action):
        """Shift+矢印: マークを置いて選択範囲を広げる/縮める。"""
        self._invalidate_transient_state(keep_mark=True)
        if self.mark_pos is None:
            self.mark_pos = (self.cursor_y, self.cursor_x)
        if action == "shift_left":
            if self.cursor_x > 0:
                self.move_cursor(self.cursor_y, self.cursor_x - 1,
                                 update_desired_x=True)
            elif self.cursor_y > 0:
                prev_len = len(self.buffer.lines[self.cursor_y - 1])
                self.move_cursor(self.cursor_y - 1, prev_len,
                                 update_desired_x=True)
        elif action == "shift_right":
            line_len = len(self.buffer.lines[self.cursor_y])
            if self.cursor_x < line_len:
                self.move_cursor(self.cursor_y, self.cursor_x + 1,
                                 update_desired_x=True)
            elif self.cursor_y + 1 < len(self.buffer):
                self.move_cursor(self.cursor_y + 1, 0,
                                 update_desired_x=True)
        elif action in ("shift_page_up", "ctrl_shift_up",
                        "ctrl_shift_page_up"):
            self.move_cursor(
                self.cursor_y - self.get_edit_height(),
                self.desired_x, x_is_display_column=True)
        elif action in ("shift_page_down", "ctrl_shift_down",
                        "ctrl_shift_page_down"):
            self.move_cursor(
                self.cursor_y + self.get_edit_height(),
                self.desired_x, x_is_display_column=True)
        elif action == "shift_up":
            self.move_cursor(self.cursor_y - 1, self.desired_x,
                             x_is_display_column=True)
        elif action == "shift_down":
            self.move_cursor(self.cursor_y + 1, self.desired_x,
                             x_is_display_column=True)
        elif action == "shift_doc_home":
            self.move_cursor(0, 0, update_desired_x=True)
        elif action == "shift_doc_end":
            last = len(self.buffer) - 1
            self.move_cursor(last, len(self.buffer.lines[last]),
                             update_desired_x=True)
        elif action == "shift_home":
            self.move_cursor(self.cursor_y, 0, update_desired_x=True)
        elif action == "shift_end":
            self.move_cursor(
                self.cursor_y,
                len(self.buffer.lines[self.cursor_y]),
                update_desired_x=True)
        elif action in ("ctrl_shift_left", "alt_shift_left"):
            y, x = self._word_move_target(-1)
            self.move_cursor(y, x, update_desired_x=True)
        elif action in ("ctrl_shift_right", "alt_shift_right"):
            y, x = self._word_move_target(1)
            self.move_cursor(y, x, update_desired_x=True)

    def _handle_editor_key_action(self, action):
        """本文向けの特殊キー操作を実行したら True。"""
        if action in ("ctrl_alt_up", "ctrl_alt_down"):
            self._multi_add_vertical(
                -1 if action == "ctrl_alt_up" else 1)
        elif self._multi_active() and action in (
                "left", "right", "up", "down", "home", "end",
                "shift_left", "shift_right", "shift_up",
                "shift_down", "shift_home", "shift_end"):
            self._multi_move(action)
        elif action in ("ctrl_left", "alt_left"):
            self._move_word(-1)
        elif action in ("ctrl_right", "alt_right"):
            self._move_word(1)
        elif action in ("shift_left", "shift_right", "shift_up",
                        "shift_down", "shift_home", "shift_end",
                        "ctrl_shift_home", "ctrl_shift_end",
                        "ctrl_shift_left",
                        "ctrl_shift_right", "alt_shift_left",
                        "alt_shift_right", "shift_page_up",
                        "shift_page_down", "ctrl_shift_up",
                        "ctrl_shift_down", "ctrl_shift_page_up",
                        "ctrl_shift_page_down"):
            self._shift_arrow_select(
                {"ctrl_shift_home": "shift_doc_home",
                 "ctrl_shift_end": "shift_doc_end"}.get(action, action))
        elif action == "delete":
            self._delete_char_forward()
        elif action in ("ctrl_delete", "alt_delete"):
            self._delete_word(1)
        elif action == "alt_up":
            self.move_current_line(-1)
        elif action == "alt_down":
            self.move_current_line(1)
        elif action == "alt_shift_up":
            self.duplicate_current_line(-1)
        elif action == "alt_shift_down":
            self.duplicate_current_line(1)
        elif action == "left":
            self._invalidate_transient_state()
            self.move_cursor(self.cursor_y, self.cursor_x - 1,
                             update_desired_x=True)
        elif action == "right":
            self._invalidate_transient_state()
            self.move_cursor(self.cursor_y, self.cursor_x + 1,
                             update_desired_x=True)
        elif action == "up":
            self._invalidate_transient_state()
            self.move_cursor(self.cursor_y - 1, self.desired_x,
                             x_is_display_column=True)
        elif action == "down":
            self._invalidate_transient_state()
            self.move_cursor(self.cursor_y + 1, self.desired_x,
                             x_is_display_column=True)
        elif action == "home":
            self._invalidate_transient_state()
            self.move_cursor(self.cursor_y, 0, update_desired_x=True)
        elif action == "end":
            self._invalidate_transient_state()
            self.move_cursor(
                self.cursor_y,
                len(self.buffer.lines[self.cursor_y]),
                update_desired_x=True)
        elif action in ("page_up", "ctrl_up", "ctrl_page_up"):
            self._invalidate_transient_state()
            self.move_cursor(self.cursor_y - self.get_edit_height(),
                             self.desired_x, x_is_display_column=True)
        elif action in ("page_down", "ctrl_down", "ctrl_page_down"):
            self._invalidate_transient_state()
            self.move_cursor(self.cursor_y + self.get_edit_height(),
                             self.desired_x, x_is_display_column=True)
        elif action == "ctrl_home":
            self._invalidate_transient_state()
            self.move_cursor(0, 0, update_desired_x=True)
        elif action == "ctrl_end":
            self._invalidate_transient_state()
            last = len(self.buffer) - 1
            self.move_cursor(last, len(self.buffer.lines[last]),
                             update_desired_x=True)
        else:
            return False
        return True

    def _terminal_write(self, data):
        """ターミナルへ送る。入力したらスクロールバック表示を戻す。"""
        terminal = getattr(self, "terminal", None)
        if terminal is None:
            return False
        scroll = getattr(terminal, "scroll_to_bottom", None)
        if scroll is not None:
            scroll()
        return terminal.write_input(data)

    def _process_terminal_input(self, key_code, char_input):
        """ターミナルペインのキー入力。PgUp/PgDn はスクロールバック。"""
        terminal = getattr(self, "terminal", None)
        if terminal is None:
            return
        if key_code == KEY_ESC:
            self.active_pane = 'editor'
            return
        if not terminal.is_alive():
            terminal.restart()
            return
        action = self._special_key_action(key_code) \
            if isinstance(key_code, int) and key_code >= 0 else None
        if action in ("page_up", "shift_page_up", "ctrl_page_up") \
                or key_code == curses.KEY_PPAGE:
            scroll = getattr(terminal, "scroll_page", None)
            if scroll is not None:
                scroll(1)
            return
        if action in ("page_down", "shift_page_down", "ctrl_page_down") \
                or key_code == curses.KEY_NPAGE:
            scroll = getattr(terminal, "scroll_page", None)
            if scroll is not None:
                scroll(-1)
            return
        if action:
            seq = {
                "left": "\x1b[D", "right": "\x1b[C",
                "up": "\x1b[A", "down": "\x1b[B",
                "home": "\x1b[H", "end": "\x1b[F",
                "delete": "\x1b[3~",
                "shift_left": "\x1b[1;2D", "shift_right": "\x1b[1;2C",
                "shift_up": "\x1b[1;2A", "shift_down": "\x1b[1;2B",
                "shift_home": "\x1b[1;2H", "shift_end": "\x1b[1;2F",
                "alt_left": "\x1b[1;3D", "alt_right": "\x1b[1;3C",
                "alt_up": "\x1b[1;3A", "alt_down": "\x1b[1;3B",
                "alt_shift_left": "\x1b[1;4D",
                "alt_shift_right": "\x1b[1;4C",
                "alt_shift_up": "\x1b[1;4A",
                "alt_shift_down": "\x1b[1;4B",
                "ctrl_left": "\x1b[1;5D", "ctrl_right": "\x1b[1;5C",
                "ctrl_up": "\x1b[1;5A", "ctrl_down": "\x1b[1;5B",
                "ctrl_home": "\x1b[1;5H", "ctrl_end": "\x1b[1;5F",
                "ctrl_shift_left": "\x1b[1;6D",
                "ctrl_shift_right": "\x1b[1;6C",
                "ctrl_shift_up": "\x1b[1;6A",
                "ctrl_shift_down": "\x1b[1;6B",
                "ctrl_shift_home": "\x1b[1;6H",
                "ctrl_shift_end": "\x1b[1;6F",
                "alt_home": "\x1b[1;3H", "alt_end": "\x1b[1;3F",
                "ctrl_delete": "\x1b[3;5~", "alt_delete": "\x1b[3;3~",
            }.get(action)
            if seq:
                self._terminal_write(seq)
            return
        if char_input:
            self._terminal_write(char_input)
        elif key_code in (KEY_ENTER, KEY_RETURN):
            self._terminal_write("\r")
        elif key_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE,
                          KEY_BACKSPACE2):
            self._terminal_write("\x7f")
        elif key_code == KEY_TAB:
            self._terminal_write("\t")
        elif isinstance(key_code, int) and 0 <= key_code <= 31:
            # Ctrl+\\ (28) / Ctrl+] (29) / Ctrl+^ (30) / Ctrl+_ (31)
            # も含め制御キーをシェルへ転送する
            # (Ctrl+N はグローバル切替として先に処理済み)
            self._terminal_write(chr(key_code))
        elif key_code == curses.KEY_UP:
            self._terminal_write("\x1b[A")
        elif key_code == curses.KEY_DOWN:
            self._terminal_write("\x1b[B")
        elif key_code == curses.KEY_RIGHT:
            self._terminal_write("\x1b[C")
        elif key_code == curses.KEY_LEFT:
            self._terminal_write("\x1b[D")
        elif key_code == curses.KEY_HOME:
            self._terminal_write("\x1b[H")
        elif key_code == curses.KEY_END:
            self._terminal_write("\x1b[F")
        elif key_code == curses.KEY_DC:
            self._terminal_write("\x1b[3~")
        elif curses.KEY_F1 <= key_code <= curses.KEY_F12:
            self._terminal_write(
                terminal_fkey_sequence(key_code - curses.KEY_F1 + 1))

    def _dispatch_alt_key(self, char):
        """Alt+文字を現在のフォーカス先へ振り分ける (本文へ入れない)。"""
        if getattr(self, "search_mode", False) \
                and self.active_pane == 'editor':
            self._search_alt_key(char)
            return True
        if self.active_pane == 'settings_manager' \
                and getattr(self.settings_manager, "edit_mode", False):
            manager = self.settings_manager
            buffer = manager.edit_buffer
            cursor = max(0, min(manager.edit_cursor, len(buffer)))
            if char == "b":
                manager.edit_cursor = word_left_index(buffer, cursor)
            elif char == "f":
                manager.edit_cursor = word_right_index(buffer, cursor)
            elif char == "backspace":
                start = word_left_index(buffer, cursor)
                manager.edit_buffer = buffer[:start] + buffer[cursor:]
                manager.edit_cursor = start
            elif char == "d":
                end = word_right_index(buffer, cursor)
                manager.edit_buffer = buffer[:cursor] + buffer[end:]
            return True
        if self.active_pane == 'terminal':
            self._terminal_write(
                "\x1b\x7f" if char == "backspace" else "\x1b" + char)
            return True
        if self.active_pane != 'editor':
            return True  # 消費して捨てる
        if char == "|":
            self.switch_split_pane()
            return True
        # 終了だけは Vim normal でも効く従来動作を保つ。
        # ただし quit_editor を移動した場合は既定の Alt+X を
        # 無効化し、移動先キーで終了する
        bindings = getattr(self, "_custom_keybindings", None) or {}
        if char in ("x", "X") and not is_remapped(
                bindings, "quit_editor"):
            # Ctrl+X (タブを閉じる) に対して Alt+X はエディタ終了
            self.quit_editor()
            return True
        if getattr(self, "vim_mode", False) \
                and getattr(self, "vim_state", "insert") != 'insert':
            # Vim normal でも終了の移動先だけは受け付ける
            if is_remapped(bindings, "quit_editor") and \
                    key_event_matches(
                        bindings.get("quit_editor"), alt_char=char):
                self.quit_editor()
            return True
        if self._dispatch_custom_keybinding(alt_char=char):
            return True
        if self._default_key_suppressed(alt_char=char):
            return True  # 移動済みアクションの既定キーは無効
        if char in ("a", "A", "\r", "\n"):
            # Alt+A が主キー。Alt+Enter は端末に全画面切替等で
            # 取られることがあるため別名として残すだけ
            self._command_code_action()
        elif char in ("h", "H"):
            self._command_hover()
        elif char in ("n", "N"):
            self._multi_next_occurrence()
        elif char in ("r", "R"):
            self._toggle_rect_selection()
        elif char == "b":
            self._move_word(-1)
        elif char == "f":
            self._move_word(1)
        elif char == "backspace":
            self._delete_word(-1)
        elif char == "d":
            self._delete_word(1)
        # その他の Alt+文字は消費して捨てる (本文汚染防止)
        return True

    @staticmethod
    def _csi_fkey(seq):
        """F1〜F12 の CSI/SS3 シーケンスを番号にする (違えば None)。

        keypad 変換されない端末では F12 等が ESC[24~ の形で来る。
        """
        return {
            "OP": 1, "OQ": 2, "OR": 3, "OS": 4,
            "[11~": 1, "[12~": 2, "[13~": 3, "[14~": 4,
            "[15~": 5, "[17~": 6, "[18~": 7, "[19~": 8,
            "[20~": 9, "[21~": 10, "[23~": 11, "[24~": 12,
        }.get(seq)

    def _dispatch_csi_sequence(self, seq):
        """CSIシーケンスを現在のフォーカス先へ振り分ける。常に消費する。"""
        action = self._csi_action(seq)
        if self.active_pane == 'terminal' and not (
                getattr(self, "search_mode", False)):
            if action == "shift_up":
                self.active_pane = 'editor'
                return True
            if action in ("page_up", "shift_page_up", "ctrl_page_up",
                          "page_down", "shift_page_down",
                          "ctrl_page_down"):
                self._process_terminal_input(
                    curses.KEY_PPAGE if "up" in action
                    else curses.KEY_NPAGE, None)
                return True
            # Ctrl+←/→等も含め、そのままシェルへ転送する
            if getattr(self, "terminal", None) is not None \
                    and not self.terminal.is_alive():
                self.terminal.restart()
                return True
            self._terminal_write("\x1b" + seq)
            return True
        if seq == "[24;2~":
            # Shift+F12: 参照検索 (移動されていれば既定は無効)
            if self.active_pane == 'editor' \
                    and not getattr(self, "search_mode", False):
                if self._dispatch_custom_keybinding(shift_fkey=12):
                    return True
                if not self._default_key_suppressed(shift_fkey=12):
                    self._command_references()
            return True
        fkey = self._csi_fkey(seq)
        if fkey is not None:
            if self.active_pane == 'editor' \
                    and not getattr(self, "search_mode", False):
                if self._dispatch_custom_keybinding(
                        key_code=curses.KEY_F1 + fkey - 1):
                    return True
                if self._default_key_suppressed(
                        key_code=curses.KEY_F1 + fkey - 1):
                    return True
                if fkey == 12:
                    self._command_definition()
                elif fkey == 2:
                    self._command_rename()
                elif fkey == 6:
                    self.switch_split_pane()
            return True
        if action is None:
            return True
        if getattr(self, "search_mode", False) \
                and self.active_pane == 'editor':
            self._search_key_action(action)
            return True
        if action == "shift_up" and self.active_pane in (
                'explorer', 'terminal', 'full_screen_explorer'):
            self.active_pane = 'editor'
            return True
        if self.active_pane == 'settings_manager' \
                and getattr(self.settings_manager, "edit_mode", False):
            code = {
                "left": curses.KEY_LEFT, "right": curses.KEY_RIGHT,
                "shift_left": curses.KEY_LEFT,
                "shift_right": curses.KEY_RIGHT,
                "home": curses.KEY_HOME, "end": curses.KEY_END,
                "shift_home": curses.KEY_HOME,
                "shift_end": curses.KEY_END,
                "ctrl_home": curses.KEY_HOME,
                "ctrl_end": curses.KEY_END,
                "ctrl_shift_home": curses.KEY_HOME,
                "ctrl_shift_end": curses.KEY_END,
                "alt_home": curses.KEY_HOME,
                "alt_end": curses.KEY_END,
                "delete": getattr(curses, "KEY_DC", -999),
            }.get(action)
            if code is not None:
                self.settings_manager.handle_edit_input(code)
            elif action in ("ctrl_left", "alt_left"):
                self._dispatch_alt_key("b")
            elif action in ("ctrl_right", "alt_right"):
                self._dispatch_alt_key("f")
            elif action in ("ctrl_delete", "alt_delete"):
                self._dispatch_alt_key("d")
            return True
        if self.active_pane == 'editor':
            if getattr(self, "vim_mode", False) \
                    and getattr(self, "vim_state", "insert") != 'insert' \
                    and action in ("delete", "ctrl_delete", "alt_delete",
                                   "alt_up", "alt_down", "alt_shift_up",
                                   "alt_shift_down"):
                return True
            self._handle_editor_key_action(action)
            return True
        # マネージャー/ファイラー/ターミナルでは素の矢印等を
        # キーコードへ変換してメインループへ回す
        code = {
            "up": curses.KEY_UP, "down": curses.KEY_DOWN,
            "left": curses.KEY_LEFT, "right": curses.KEY_RIGHT,
            "home": curses.KEY_HOME, "end": curses.KEY_END,
            "delete": getattr(curses, "KEY_DC", -999),
            "page_up": curses.KEY_PPAGE,
            "page_down": curses.KEY_NPAGE,
        }.get(action)
        if code is not None:
            pending = getattr(self, "_pending_keys", None)
            if pending is None:
                pending = self._pending_keys = []
            pending.append(code)
        return True

    # --- 括弧の対応ハイライト ---
    def _draw_bracket_highlight(self):
        if self.active_pane != 'editor' or self.search_mode:
            return
        pair = bracket_at_cursor(self.buffer.lines, self.cursor_y, self.cursor_x)
        if not pair:
            return
        linenum_width = max(4, len(str(len(self.buffer)))) + 1
        edit_y, edit_x, edit_h, edit_w = self.get_edit_rect()
        for (by, bx) in pair:
            screen_y = by - self.scroll_offset + edit_y
            if not (edit_y <= screen_y < edit_y + edit_h):
                continue
            if bx < self.col_offset:
                continue
            screen_x = edit_x + linenum_width
            _tw = self.config.get("tab_width", 4)
            screen_x += display_width_between(
                self.buffer.lines[by], self.col_offset, bx,
                _tw if isinstance(_tw, int) and _tw >= 1 else 4)
            if screen_x >= edit_x + edit_w:
                continue
            try:
                self.stdscr.addstr(screen_y, screen_x, self.buffer.lines[by][bx],
                                   curses.color_pair(4) | curses.A_BOLD)
            except curses.error:
                pass

    # --- スニペット ---
    def _snippet_language(self):
        return snippet_language_for_filename(self.filename)

    def _current_snippets(self):
        return get_snippets(self.config.get("snippets"), self._snippet_language())

    def _expand_snippet_at_cursor(self, trigger, start_x=None):
        """トリガー語をスニペットに展開する。成功したら True。

        start_x を渡すと line[start_x:cursor_x] がトリガーであることを
        検証して置き換える (Tab展開用)。省略時はカーソル直前の語が
        トリガーと一致すれば置き換え、そうでなければカーソル位置に
        挿入する (:snippet コマンド用)。
        """
        snippets = self._current_snippets()
        body = snippets.get(trigger)
        if not isinstance(body, str) or self.current_tab.read_only:
            return False
        if not (0 <= self.cursor_y < len(self.buffer.lines)):
            return False
        line = self.buffer.lines[self.cursor_y]
        cursor_x = max(0, min(self.cursor_x, len(line)))
        if start_x is not None:
            if not (0 <= start_x <= cursor_x) \
                    or line[start_x:cursor_x] != trigger:
                return False
        else:
            found = find_snippet_trigger(line, cursor_x, {trigger: body})
            start_x = found[1] if found else cursor_x
        indent_match = re.match(r'^(\s*)', line)
        indent = indent_match.group(1) if indent_match else ""
        tab_width = self.config.get("tab_width", 4)
        if not isinstance(tab_width, int) or isinstance(tab_width, bool):
            tab_width = 4
        expanded, groups = expand_snippet_detailed(
            body, indent=indent,
            tab_width=clamp_config_value("tab_width", tab_width),
            use_soft_tabs=bool(self._use_soft_tabs()))
        prefix = line[:start_x]
        suffix = line[cursor_x:]
        new_lines = [prefix + expanded[0]] + expanded[1:]
        new_lines[-1] = new_lines[-1] + suffix
        base_y = self.cursor_y
        if new_lines != [line]:
            self.save_history()
            self.buffer.lines[base_y:base_y + 1] = new_lines
            self.modified = True
        # 空スニペット等で本文が変わらない場合は履歴も modified も
        # 付けない (タブストップへの着地だけ行う)
        # タブストップを絶対位置に変換（1行目の列は prefix 分ずれる）
        absolute_groups = []
        for group in groups:
            positions = []
            for dy, dx, length in group["positions"]:
                positions.append([
                    base_y + dy,
                    dx + (len(prefix) if dy == 0 else 0),
                    length,
                ])
            absolute_groups.append({
                "number": group["number"],
                "positions": positions,
                "text": group["text"],
            })
        self._clear_suggestions()
        if absolute_groups:
            self._snippet_tabstops = absolute_groups[1:]
            self._land_on_tabstop(absolute_groups[0])
        else:
            self._clear_snippet_session()
            self.move_cursor(base_y + len(new_lines) - 1,
                             len(new_lines[-1]) - len(suffix),
                             update_desired_x=True)
        return True

    def _clamp_tabstop_position(self, y, x, length):
        """タブストップ位置をバッファ範囲にクランプする。"""
        if not self.buffer.lines:
            return 0, 0, 0
        y = max(0, min(y, len(self.buffer.lines) - 1))
        line_len = len(self.buffer.lines[y])
        x = max(0, min(x, line_len))
        length = max(0, min(length, line_len - x))
        return y, x, length

    def _land_on_tabstop(self, group):
        """タブストップ群へ移動し、デフォルト文字列を選択状態にする。

        group は {"number", "positions", "text"} 形式。旧形式の
        (y, x, length) タプルも受け付ける。着地位置は必ずバッファ
        範囲にクランプする (タブ跨ぎや行削除後のクラッシュ防止)。
        """
        if isinstance(group, (tuple, list)):
            y, x, length = group
            group = {"number": 0, "positions": [[y, x, length]],
                     "text": self.buffer.lines[y][x:x + length]
                     if 0 <= y < len(self.buffer.lines) else ""}
        # 全出現位置をクランプしておく (ミラー置換時の範囲外防止)
        clamped = []
        for y, x, length in group["positions"]:
            cy, cx, clen = self._clamp_tabstop_position(y, x, length)
            clamped.append([cy, cx, clen])
        group["positions"] = clamped
        y, x, length = clamped[0]
        # クランプで長さが変わったら text も実バッファに合わせる
        if length != len(group.get("text", "")):
            group["text"] = self.buffer.lines[y][x:x + length]
        self._snippet_current = group
        # タブストップ移動後に古い補完候補が残ると Enter を食う
        self._clear_suggestions()
        self._snippet_land_y = y
        self._snippet_land_x = x
        self._snippet_land_line_len = len(self.buffer.lines[y])
        if length > 0:
            self.mark_pos = (y, x)
            self._snippet_selection = True
            self.move_cursor(y, x + length, update_desired_x=True)
        else:
            self.mark_pos = None
            self._snippet_selection = False
            self.move_cursor(y, x, update_desired_x=True)

    def _snippet_group_valid(self, group):
        """グループの主出現位置が現在のバッファと一致するか検証する。"""
        if not group or not group.get("positions"):
            return False
        y, x, length = group["positions"][0]
        text = group.get("text", "")
        if not (0 <= y < len(self.buffer.lines)):
            return False
        parts = text.split("\n")
        if y + len(parts) - 1 >= len(self.buffer.lines):
            return False
        if len(parts) == 1:
            line = self.buffer.lines[y]
            if not (0 <= x <= len(line)) or x + length > len(line):
                return False
            return line[x:x + length] == text
        if not self.buffer.lines[y].endswith(parts[0]) \
                or len(self.buffer.lines[y]) - len(parts[0]) != x:
            return False
        for i, part in enumerate(parts[1:-1], start=1):
            if self.buffer.lines[y + i] != part:
                return False
        return self.buffer.lines[y + len(parts) - 1].startswith(parts[-1])

    def _snippet_apply_text(self, group, new_text):
        """グループの全出現 (ミラー含む) を new_text に置き換える。

        置換前に主出現の現在テキストを検証し、合わなければ何もせず
        False を返す。new_text に改行が含まれてもよく、位置ずれは
        残りのタブストップにも反映する。
        """
        if not self._snippet_group_valid(group):
            return False
        tracked = []
        for g in [group] + list(self._snippet_tabstops):
            for pos in g["positions"]:
                tracked.append(pos)
        occurrences = sorted(group["positions"],
                             key=lambda p: (p[0], p[1]), reverse=True)
        old_parts = group.get("text", "").split("\n")
        new_parts = new_text.split("\n")
        for occ in occurrences:
            y, x, length = occ
            if not (0 <= y < len(self.buffer.lines)):
                continue
            line = self.buffer.lines[y]
            x = max(0, min(x, len(line)))
            # 主出現以外は現在の行内容から旧テキスト長を取る
            occ_old_len = length if len(old_parts) == 1 else None
            if occ_old_len is None:
                # 複数行の旧テキスト: 終端行・列を計算する
                end_y = y + len(old_parts) - 1
                end_x = len(old_parts[-1])
            else:
                end_y, end_x = y, x + occ_old_len
            suffix = ""
            if 0 <= end_y < len(self.buffer.lines):
                suffix = self.buffer.lines[end_y][end_x:]
            merged = [line[:x] + new_parts[0]] + new_parts[1:]
            merged[-1] = merged[-1] + suffix
            self.buffer.lines[y:end_y + 1] = merged
            delta_lines = len(new_parts) - 1 - (end_y - y)
            for pos in tracked:
                if pos is occ:
                    continue
                # 置換範囲の終端以降にある位置は後ろへずらす。
                # 終端ちょうどの位置も含める: 隣接する空ミラー
                # ($1$1) や同位置の空タブストップは、挿入された
                # テキストの後ろが本来の位置になる。同一位置の
                # 出現は主出現から順に処理される (sorted の安定性)
                # ので、処理済みの主出現が二重にずれることはない。
                if pos[0] > end_y or (pos[0] == end_y
                                      and pos[1] >= end_x):
                    if pos[0] == end_y:
                        suffix_x = len(new_parts[-1]) \
                            if len(new_parts) > 1 \
                            else x + len(new_text)
                        pos[1] = suffix_x + (pos[1] - end_x)
                    pos[0] += delta_lines
            occ[0], occ[1] = y, x
            occ[2] = len(new_parts[0])
        group["text"] = new_text
        land_y = group["positions"][0][0]
        self._snippet_land_y = land_y
        self._snippet_land_x = group["positions"][0][1]
        if 0 <= land_y < len(self.buffer.lines):
            self._snippet_land_line_len = len(self.buffer.lines[land_y])
        return True

    def _snippet_replace_selection(self, new_text):
        """スニペット選択中なら全出現を new_text に置換する。

        Delete/貼り付け/Enter でも Backspace/文字入力と同じく
        ミラー同期し、セッション (残りのタブストップ) を保つ。
        選択状態でない・検証失敗なら False (検証失敗時は失効)。
        """
        group = self._snippet_current
        if group is None or not self._snippet_selection:
            return False
        y, x, length = group["positions"][0] \
            if group.get("positions") else (None, None, None)
        if y is None or self.mark_pos != (y, x) \
                or self.cursor_y != y \
                or self.cursor_x != x + length \
                or not self._snippet_group_valid(group):
            self._clear_snippet_session()
            return False
        self.save_history()
        if not self._snippet_apply_text(group, new_text):
            self._clear_snippet_session()
            return False
        self.mark_pos = None
        self._snippet_selection = False
        parts = new_text.split("\n")
        if len(parts) > 1:
            self.move_cursor(y + len(parts) - 1, len(parts[-1]),
                             update_desired_x=True)
        else:
            self.move_cursor(y, x + len(new_text),
                             update_desired_x=True)
        self.modified = True
        self._update_suggestions()
        return True

    def _snippet_cursor_in_current(self):
        """カーソルが編集中グループの主出現範囲内ならそのグループを返す。"""
        group = self._snippet_current
        if not group or not self._snippet_group_valid(group):
            return None
        y, x, length = group["positions"][0]
        if self.cursor_y == y and x <= self.cursor_x <= x + length:
            return group
        return None

    def _snippet_handle_char(self, char_input):
        """スニペット選択/ミラー編集中の文字入力を処理する。

        処理したら True。位置検証に失敗したらセッションを失効させて
        False を返し、通常の文字入力に任せる (誤った範囲を置換しない)。
        """
        group = self._snippet_current
        if group is None:
            if self._snippet_selection:
                self._clear_snippet_session()
            return False
        if self._snippet_selection:
            y, x, length = group["positions"][0] \
                if group.get("positions") else (None, None, None)
            # 置換前にカーソル・選択範囲・現在テキストを検証する
            if y is None or self.mark_pos != (y, x) \
                    or self.cursor_y != y \
                    or self.cursor_x != x + length \
                    or not self._snippet_group_valid(group):
                self._clear_snippet_session()
                return False
            self.save_history()
            if not self._snippet_apply_text(group, char_input):
                self._clear_snippet_session()
                return False
            self.mark_pos = None
            self._snippet_selection = False
            self.move_cursor(y, x + len(char_input), update_desired_x=True)
            self.modified = True
            self._update_suggestions()
            return True
        if "\n" in group.get("text", ""):
            return False
        # 選択解除後の継続入力は、ミラーがある場合だけ同期する
        if len(group.get("positions", [])) > 1:
            current = self._snippet_cursor_in_current()
            if current is None:
                self._clear_snippet_session()
                return False
            y, x, _length = group["positions"][0]
            offset = self.cursor_x - x
            new_text = group["text"][:offset] + char_input \
                + group["text"][offset:]
            self.save_history()
            if not self._snippet_apply_text(group, new_text):
                self._clear_snippet_session()
                return False
            self.move_cursor(y, self.cursor_x + len(char_input),
                             update_desired_x=True)
            self.modified = True
            self._update_suggestions()
            return True
        return False

    def _snippet_handle_backspace(self):
        """スニペット選択/ミラー編集中の Backspace を処理する。"""
        group = self._snippet_current
        if group is None:
            if self._snippet_selection:
                self._clear_snippet_session()
            return False
        if self._snippet_selection:
            y, x, length = group["positions"][0] \
                if group.get("positions") else (None, None, None)
            if y is None or self.mark_pos != (y, x) \
                    or self.cursor_y != y \
                    or self.cursor_x != x + length \
                    or not self._snippet_group_valid(group):
                self._clear_snippet_session()
                return False
            self.save_history()
            if not self._snippet_apply_text(group, ""):
                self._clear_snippet_session()
                return False
            self.mark_pos = None
            self._snippet_selection = False
            self.move_cursor(y, x, update_desired_x=True)
            self.modified = True
            self._update_suggestions()
            return True
        if "\n" in group.get("text", ""):
            return False
        if len(group.get("positions", [])) > 1:
            current = self._snippet_cursor_in_current()
            if current is None:
                self._clear_snippet_session()
                return False
            y, x, _length = group["positions"][0]
            if self.cursor_x == x:
                # プレースホルダの手前を消す操作は通常処理に任せる
                self._clear_snippet_session()
                return False
            offset = self.cursor_x - x
            new_text = group["text"][:offset - 1] + group["text"][offset:]
            self.save_history()
            if not self._snippet_apply_text(group, new_text):
                self._clear_snippet_session()
                return False
            self.move_cursor(y, self.cursor_x - 1, update_desired_x=True)
            self.modified = True
            self._update_suggestions()
            return True
        return False

    def _jump_next_tabstop(self):
        """次のタブストップへ移動する。編集による位置ずれを補正する。"""
        if not self._snippet_tabstops:
            # 最終タブストップ ($0 等) にいる場合はセッションを終えて
            # 通常の Tab 処理 (展開/補完/タブ挿入) に任せる
            if self._snippet_current is not None:
                self._clear_snippet_session()
            return False
        # 着地行の長さ変化分だけ、同じ行の後続タブストップをずらす
        # (ミラー同期で調整済みの分は land_line_len に反映済み)
        land_y = self._snippet_land_y
        land_x = self._snippet_land_x
        if land_y is not None and 0 <= land_y < len(self.buffer.lines):
            delta = len(self.buffer.lines[land_y]) \
                - self._snippet_land_line_len
            if delta:
                for group in self._snippet_tabstops:
                    for pos in group["positions"]:
                        if pos[0] == land_y and (
                                land_x is None or pos[1] > land_x):
                            pos[1] = max(0, pos[1] + delta)
        next_group = self._snippet_tabstops.pop(0)
        self._land_on_tabstop(next_group)
        return True

    def _command_snippet(self, name=None, *args):
        if self._reject_extra_args(args, "snippet [name]"):
            return
        snippets = self._current_snippets()
        if not name:
            choice = self._select_from_list("--- Snippets ---", sorted(snippets.keys()))
            if choice is None:
                return
            name = choice
        if not self._expand_snippet_at_cursor(name):
            self.set_status(f"Snippet not found: {name}", timeout=3)

    def _try_snippet_tab_expand(self):
        """カーソル直前の語がスニペットのトリガーなら展開する。

        単語の途中 (前後に単語構成文字がある場合) は展開しない。
        ハイフン入りのトリガーにも対応する。
        """
        if not self.config.get("snippet_tab_expand", True):
            return False
        if not (0 <= self.cursor_y < len(self.buffer.lines)):
            return False
        line = self.buffer.lines[self.cursor_y]
        found = find_snippet_trigger(
            line, self.cursor_x, self._current_snippets())
        if not found:
            return False
        trigger, start_x = found
        return self._expand_snippet_at_cursor(trigger, start_x=start_x)

    # --- タブのピン留め / 並び替え ---
    def _command_pin(self, *args):
        if self._reject_extra_args(args, "pin"):
            return
        tab = self.current_tab
        tab.pinned = not getattr(tab, "pinned", False)
        self.set_status("Tab pinned." if tab.pinned else "Tab unpinned.", timeout=2)
        self._save_session_now()

    def _move_current_tab(self, new_index):
        if not self.tabs:
            return
        current = self.tabs[self.active_tab_idx]
        self.tabs = move_item(self.tabs, self.active_tab_idx, new_index)
        self.active_tab_idx = self.tabs.index(current)
        self._save_session_now()

    def _command_tabmove(self, position=None, *args):
        if self._reject_extra_args(args, "tabmove <position>"):
            return
        try:
            new_index = int(position) - 1
        except (TypeError, ValueError):
            self.set_status("Usage: tabmove <position>", timeout=3)
            return
        self._move_current_tab(new_index)

    # --- 垂直タブ ---
    def _vertical_tab_width(self):
        """左側垂直タブ列の実効幅。水平レイアウトでは 0。

        tab_layout が "vertical" でも、編集領域を最低20列残して
        8列確保できない狭い端末では 0 を返し、水平タブバーに
        フォールバックする。全画面ペイン (設定/プラグイン/
        フルスクリーンエクスプローラー/セレクタ) でも 0。
        幅は vertical_tab_width 設定 (8〜40) を画面幅の1/3で
        頭打ちにしたもの。
        """
        config = getattr(self, "config", None) or {}
        if config.get("tab_layout", "horizontal") != "vertical":
            return 0
        if getattr(self, "active_pane", "editor") in (
                "plugin_manager", "settings_manager",
                "keybinding_settings", "full_screen_explorer",
                "asset_selector", "template_selector"):
            return 0
        width = config.get("vertical_tab_width", 20)
        if isinstance(width, bool) or not isinstance(width, int):
            try:
                width = int(width)
            except (TypeError, ValueError):
                width = 20
        width = clamp_config_value("vertical_tab_width", width)
        terminal_width = getattr(self, "width", 80)
        effective = min(width, max(0, terminal_width // 3))
        # ミニマップと合わせて編集領域を最低20列残す
        effective = min(
            effective,
            terminal_width - self._minimap_width() - 20)
        if effective < 8:
            return 0
        return effective

    def _command_tablayout(self, layout=None, *args):
        """'tablayout'コマンド: タブ配置を切り替える。

        引数なしで horizontal/vertical をトグルし、
        :tablayout vertical のように直接指定もできる。
        切替は setting.json に保存される。
        """
        if args:
            self.set_status(
                "Usage: tablayout [horizontal|vertical]", timeout=3)
            return
        current = self.config.get("tab_layout", "horizontal")
        if layout is None:
            new_layout = "horizontal" if current == "vertical" \
                else "vertical"
        elif layout in ("horizontal", "vertical"):
            new_layout = layout
        else:
            self.set_status(
                "Usage: tablayout [horizontal|vertical]", timeout=3)
            return
        self.config["tab_layout"] = new_layout
        self._update_and_save_user_config({"tab_layout": new_layout})
        if new_layout == "vertical" and self._vertical_tab_width() == 0:
            self.set_status(
                "Tab layout: vertical "
                "(terminal too narrow, showing horizontal for now).",
                timeout=4)
        else:
            self.set_status(f"Tab layout: {new_layout}.", timeout=2)
        self._ensure_cursor_visible()

    # --- ミニマップ ---
    def _minimap_width(self):
        """ミニマップの実効幅。表示しない場合は 0。

        幅1では境界線しか描けず描画が落ちるため、最小幅は2とし、
        端末が狭くて2列確保できない場合は表示しない。全画面ペイン
        (設定/プラグイン/フルスクリーンエクスプローラー) では
        空白帯を作らないよう 0 にする。エクスプローラー/ターミナルに
        フォーカス中もミニマップは表示する (空白帯防止)。
        """
        if not self.config.get("show_minimap", False):
            return 0
        if getattr(self, "active_pane", "editor") in (
                "plugin_manager", "settings_manager",
                "keybinding_settings", "full_screen_explorer",
                "asset_selector", "template_selector"):
            return 0
        width = self.config.get("minimap_width", 12)
        if isinstance(width, bool) or not isinstance(width, int):
            try:
                width = int(width)
            except (TypeError, ValueError):
                width = 12
        width = clamp_config_value("minimap_width", width)
        effective = min(width, max(0, self.width // 4))
        if effective < 2:
            return 0
        return effective

    def _command_minimap(self, *args):
        if self._reject_extra_args(args, "minimap"):
            return
        self.config["show_minimap"] = not self.config.get("show_minimap", False)
        # 切替を setting.json に保存して次回起動時も維持する
        self._update_and_save_user_config(
            {"show_minimap": bool(self.config["show_minimap"])})
        self.set_status(f"Minimap {'on' if self.config['show_minimap'] else 'off'}.", timeout=2)
        self._ensure_cursor_visible()

    # --- 左右分割 ---
    def _capture_pane_view(self, tab):
        """ペインのビュー (カーソル/スクロール/マーク) を控える。"""
        return {
            "cursor_y": getattr(tab, "cursor_y", 0),
            "cursor_x": getattr(tab, "cursor_x", 0),
            "scroll_offset": getattr(tab, "scroll_offset", 0),
            "col_offset": getattr(tab, "col_offset", 0),
            "desired_x": getattr(tab, "desired_x", 0),
            "mark_pos": getattr(tab, "mark_pos", None),
            "multi_cursors": list(
                getattr(tab, "multi_cursors", []) or []),
            "rect_anchor": getattr(tab, "rect_anchor", None),
        }

    def _apply_pane_view(self, tab, view):
        """控えたビューをタブへ戻す (バッファ範囲にクランプ)。"""
        if not view:
            return
        lines = tab.buffer.lines or [""]
        tab.cursor_y = max(0, min(view.get("cursor_y", 0),
                                  len(lines) - 1))
        tab.cursor_x = max(0, min(view.get("cursor_x", 0),
                                  len(lines[tab.cursor_y])))
        tab.scroll_offset = max(0, min(view.get("scroll_offset", 0),
                                       len(lines) - 1))
        tab.col_offset = max(0, view.get("col_offset", 0))
        tab.desired_x = max(0, view.get("desired_x", 0))
        tab.mark_pos = view.get("mark_pos")
        tab.multi_cursors = list(view.get("multi_cursors") or [])
        tab.rect_anchor = view.get("rect_anchor")

    def _split_sync(self):
        """分割状態を現在のタブ構成に合わせる。

        アクティブペインのタブは常に current_tab (タブ切替・
        ファイルを開く等はアクティブペインに反映される)。
        非アクティブペインのタブが閉じられていたら現在の
        タブに寄せる。分割OFFなら何もしない。
        """
        if not getattr(self, "split_enabled", False):
            return False
        tabs = getattr(self, "tabs", None)
        if not tabs:
            return False
        if not isinstance(getattr(self, "_split_tabs", None), list) \
                or len(self._split_tabs) != 2:
            self._split_tabs = [None, None]
        if not isinstance(getattr(self, "_split_views", None), list) \
                or len(self._split_views) != 2:
            self._split_views = [None, None]
        self.split_active_pane = getattr(
            self, "split_active_pane", 0)
        if self.split_active_pane not in (0, 1):
            self.split_active_pane = 0
        current = self.current_tab
        self._split_tabs[self.split_active_pane] = current
        other = 1 - self.split_active_pane
        if not any(tab is self._split_tabs[other] for tab in tabs):
            self._split_tabs[other] = current
            self._split_views[other] = self._capture_pane_view(current)
        return True

    def _split_status_suffix(self):
        if self._split_pane_rects() is None:
            return " (terminal too narrow; split hidden for now)"
        return ""

    def switch_split_pane(self, target=None):
        """反対側のペインへフォーカスを移す。成功したら True。

        同じタブが両ペインにある場合も、ペインごとに控えた
        カーソル/スクロールを入れ替えるので独立に編集できる。
        """
        if not getattr(self, "split_enabled", False):
            self.set_status(
                "Split is off. Use :vsplit to split.", timeout=3)
            return False
        self._split_sync()
        active = self.split_active_pane
        if target is None:
            target = 1 - active
        if target not in (0, 1) or target == active:
            return False
        # 現在ペインのビューを控えてから切り替える
        self._split_views[active] = self._capture_pane_view(
            self.current_tab)
        self._clear_suggestions(self.current_tab)
        self._clear_snippet_selection(self.current_tab)
        self.split_active_pane = target
        target_tab = self._split_tabs[target]
        index = next((i for i, tab in enumerate(self.tabs)
                      if tab is target_tab), self.active_tab_idx)
        if index != self.active_tab_idx:
            self._activate_tab(index)
        self._apply_pane_view(self.current_tab,
                              self._split_views[target])
        self._clear_suggestions(self.current_tab)
        self._clear_snippet_selection(self.current_tab)
        self._ensure_cursor_visible()
        name = os.path.basename(self.filename) \
            if self.filename else "untitled"
        self.set_status(
            f"Pane {'left' if target == 0 else 'right'}: {name}"
            + self._split_status_suffix(), timeout=2)
        return True

    def _command_pane(self, where=None, *args):
        """'pane'コマンド: ペイン移動 (:pane [left|right])。"""
        if args or where not in (None, "left", "right"):
            self.set_status("Usage: pane [left|right]", timeout=3)
            return
        target = {"left": 0, "right": 1}.get(where)
        self.switch_split_pane(target)

    def _command_vsplit(self, arg=None, *args):
        """'vsplit'/'split'コマンド: 左右2分割する。

        引数なし: 次のタブ (なければ同じタブ) を右ペインに出す。
        数字: その番号のタブ。ファイル名: 開いて右ペインに出す
        (空白入りパス可、数字だけのファイル名は ./2 のように)。
        既に分割中なら反対ペインへ出し、引数なしはペイン移動。
        フォーカスは新しいペインへ移る。分割状態はセッションに
        保存しない。
        """
        if args:
            self.set_status("Usage: vsplit [tab-number|file]",
                            timeout=3)
            return
        if arg is not None:
            arg = arg.strip() or None
        was_split = bool(getattr(self, "split_enabled", False))
        if was_split:
            self._split_sync()
        if arg is None and was_split:
            self.switch_split_pane()
            return
        prev_tab = self.current_tab
        prev_view = self._capture_pane_view(prev_tab)
        prev_pane = self.split_active_pane if was_split else 0

        if arg is None:
            if len(self.tabs) > 1:
                target = self.tabs[
                    (self.active_tab_idx + 1) % len(self.tabs)]
            else:
                target = prev_tab
        elif arg.isdigit():
            number = int(arg)
            if not 1 <= number <= len(self.tabs):
                self.set_status(
                    f"vsplit: no tab {number} "
                    f"(1-{len(self.tabs)}).", timeout=3)
                return
            target = self.tabs[number - 1]
        else:
            # ファイルを開く (既存タブならそのタブへ切替)。
            # 空の無名タブが差し替えで消えた場合は左ペインも
            # 開いたタブに寄せる。
            if not self._command_open(arg):
                return
            target = self.current_tab
            if not any(tab is prev_tab for tab in self.tabs):
                prev_tab = target
                prev_view = self._capture_pane_view(target)

        if was_split:
            other = 1 - prev_pane
            self._split_tabs[prev_pane] = prev_tab
            self._split_views[prev_pane] = prev_view
            self._split_tabs[other] = target
            self._split_views[other] = (
                dict(prev_view) if target is prev_tab
                else self._capture_pane_view(target))
            if self.current_tab is target:
                # ファイルを開いた直後は既に target が現在タブ
                self.split_active_pane = other
                self._apply_pane_view(target,
                                      self._split_views[other])
                self._ensure_cursor_visible()
            else:
                self.switch_split_pane(other)
                return
        else:
            self.split_enabled = True
            self.split_active_pane = 1
            self._split_tabs = [prev_tab, target]
            self._split_views = [
                prev_view,
                dict(prev_view) if target is prev_tab
                else self._capture_pane_view(target)]
            if target is not prev_tab:
                index = next(i for i, tab in enumerate(self.tabs)
                             if tab is target)
                self._activate_tab(index)
            self._apply_pane_view(self.current_tab,
                                  self._split_views[1])
            self._ensure_cursor_visible()
        name = os.path.basename(target.filename) \
            if target.filename else "untitled"
        self.set_status(
            f"Split: right pane shows {name}. "
            "Ctrl+\\ switches panes."
            + self._split_status_suffix(), timeout=3)

    def _close_split(self, keep_active):
        """分割を閉じて単一ペインに戻す (タブは閉じない)。"""
        if not getattr(self, "split_enabled", False):
            self.set_status("Split is off.", timeout=2)
            return False
        self._split_sync()
        active = self.split_active_pane
        if keep_active:
            keep_tab = self.current_tab
            keep_view = self._capture_pane_view(keep_tab)
        else:
            keep_tab = self._split_tabs[1 - active]
            keep_view = self._split_views[1 - active] \
                or self._capture_pane_view(keep_tab)
        if not any(tab is keep_tab for tab in self.tabs):
            keep_tab = self.current_tab
            keep_view = self._capture_pane_view(keep_tab)
        self.split_enabled = False
        self.split_active_pane = 0
        self._split_tabs = [None, None]
        self._split_views = [None, None]
        index = next(i for i, tab in enumerate(self.tabs)
                     if tab is keep_tab)
        if index != self.active_tab_idx:
            self._activate_tab(index)
        self._apply_pane_view(self.current_tab, keep_view)
        self._ensure_cursor_visible()
        self.set_status("Split closed.", timeout=2)
        return True

    def _command_splitclose(self, *args):
        """'splitclose'コマンド: アクティブペインを閉じる。"""
        if not self._reject_extra_args(args, "splitclose"):
            self._close_split(keep_active=False)

    def _command_only(self, *args):
        """'only'コマンド: アクティブペインだけ残す。"""
        if not self._reject_extra_args(args, "only"):
            self._close_split(keep_active=True)

    # --- Git blame ---
    def _command_blame(self, *args):
        if self._reject_extra_args(args, "blame"):
            return
        if not self.filename or "://" in self.filename:
            self.set_status("Blame: no file.", timeout=3)
            return
        origin_y = self.cursor_y
        origin_x = self.cursor_x
        was_modified = self.modified
        # symlink 経由で開いた場合は実パス側が git 管理下にあることが
        # 多い (リンク自体は未追跡でも中身は追跡対象)。実パスを先に
        # 試し、失敗したら元のパスでも試す (追跡対象の symlink 自体を
        # blame したい場合のフォールバック)。
        abs_path = os.path.abspath(self.filename)
        real_path = os.path.realpath(self.filename)
        attempts = [real_path, abs_path] \
            if real_path != abs_path else [abs_path]
        result = None
        try:
            for attempt in attempts:
                result = subprocess.run(
                    ['git', 'blame', '--line-porcelain', '--',
                     os.path.basename(attempt)],
                    capture_output=True, text=True, check=False,
                    timeout=10, encoding="utf-8", errors="replace",
                    cwd=os.path.dirname(attempt),
                )
                if result.returncode == 0:
                    break
        except FileNotFoundError:
            self.set_status("Blame: git command not found.", timeout=3)
            return
        except subprocess.TimeoutExpired:
            self.set_status("Blame: git timed out.", timeout=3)
            return
        except OSError as e:
            self.set_status(f"Blame: could not run git ({e}).", timeout=3)
            return
        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            detail = stderr.splitlines()[-1] if stderr else ""
            if "not a git repository" in stderr:
                msg = "Blame: not a git repository."
            elif "no such path" in stderr or "does not exist" in stderr \
                    or "no such file" in stderr.lower():
                msg = "Blame: file is not tracked by git."
            elif "no commit" in stderr.lower() \
                    or "bad revision" in stderr.lower() \
                    or "ambiguous argument 'HEAD'" in stderr:
                msg = "Blame: no commits yet."
            elif detail:
                msg = f"Blame failed: {detail[:100]}"
            else:
                msg = "Blame failed."
            self.set_status(msg, timeout=4)
            return
        blame_lines = parse_git_blame_porcelain(result.stdout)
        if not blame_lines:
            self.set_status(
                "Blame: no output (empty or untracked file?).", timeout=3)
            return
        if was_modified:
            blame_lines.append(
                "(note: buffer has unsaved changes; "
                "blame shows the saved file)")
        blame_tab_name = f"blame://{os.path.realpath(self.filename)}"
        for i, tab in enumerate(self.tabs):
            if tab.filename == blame_tab_name:
                # 再実行: 古いカーソル/スクロール/選択を持ち越さず、
                # 元ファイルの行位置に合わせ直す
                tab.buffer = Buffer(blame_lines)
                tab.read_only = True
                tab.modified = False
                tab.final_newline = False
                tab.mark_saved()
                tab.mark_pos = None
                tab.cursor_y = max(0, min(origin_y, len(blame_lines) - 1))
                tab.cursor_x = 0
                tab.scroll_offset = tab.cursor_y
                tab.col_offset = 0
                tab.desired_x = 0
                self._invalidate_transient_state(tab)
                self._activate_tab(i)
                self.move_cursor(tab.cursor_y, 0, update_desired_x=True)
                return
        new_tab = EditorTab(Buffer(blame_lines), blame_tab_name, None, None)
        new_tab.read_only = True
        # 新規でも元ファイルの行位置から開く
        new_tab.cursor_y = max(0, min(origin_y, len(blame_lines) - 1))
        new_tab.scroll_offset = new_tab.cursor_y
        self.tabs.append(new_tab)
        self._activate_tab(len(self.tabs) - 1)
        self.move_cursor(new_tab.cursor_y, 0, update_desired_x=True)

    # --- Tetris (hidden mini game) ---
    def _command_tetris(self, *args):
        """隠しコマンド :tetris。モーダルで遊んで Esc でエディタに戻る。

        エディタのタブ・バッファには一切触れない。終了後はメインループが
        通常通り再描画するので元の画面に戻る。
        """
        if self._reject_extra_args(args, "tetris"):
            return
        self.height, self.width = self.stdscr.getmaxyx()
        if self.height < TETRIS_HEIGHT + 2 or self.width < 38:
            self.set_status("Tetris: terminal too small.", timeout=3)
            return
        game = TetrisGame()
        paused = False
        last_tick = time.monotonic()
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        try:
            self.stdscr.timeout(30)
            while True:
                self.height, self.width = self.stdscr.getmaxyx()
                too_small = (self.height < TETRIS_HEIGHT + 2
                             or self.width < 38)
                if too_small:
                    # リサイズで小さくなったら盤面を描かず待機する
                    # (落下も止める)。大きく戻れば再開する。
                    self.stdscr.erase()
                    self.safe_addstr(
                        max(0, self.height // 2), 0,
                        "Tetris: terminal too small."[:max(0, self.width)],
                        curses.color_pair(2) | curses.A_BOLD)
                else:
                    self._draw_tetris(game, paused)
                self.stdscr.refresh()
                try:
                    ch = self._get_ch()
                except (curses.error, KeyboardInterrupt):
                    ch = -1
                now = time.monotonic()
                if self._modal_escape_consumed(ch, restore_timeout=30):
                    continue
                # 大文字 (Shift/CapsLock) でも操作できるようにする
                if 0 <= ch < 128 and chr(ch).isalpha():
                    ch = ord(chr(ch).lower())
                if ch in (KEY_ESC, CTRL_C, ord('q')):
                    break
                if too_small:
                    last_tick = now
                    continue
                elif ch == ord('p'):
                    paused = not paused
                    last_tick = now
                elif ch == ord('r'):
                    game.reset()
                    paused = False
                    last_tick = now
                elif not paused and not game.game_over:
                    if ch in (curses.KEY_LEFT, ord('h'), ord('a')):
                        game.move(-1)
                    elif ch in (curses.KEY_RIGHT, ord('l'), ord('d')):
                        game.move(1)
                    elif ch in (curses.KEY_UP, ord('k'), ord('w')):
                        game.rotate()
                    elif ch in (curses.KEY_DOWN, ord('j'), ord('s')):
                        game.soft_drop()
                        last_tick = now
                    elif ch == ord(' '):
                        game.hard_drop()
                        last_tick = now
                if (not paused and not game.game_over
                        and now - last_tick >= tetris_drop_interval(game.level)):
                    game.tick()
                    last_tick = now
        finally:
            self.stdscr.timeout(-1)
            try:
                curses.curs_set(1)
            except curses.error:
                pass
            self.stdscr.erase()

    def _draw_tetris(self, game, paused):
        self.stdscr.erase()
        board_w = TETRIS_WIDTH * 2
        origin_y = max(0, (self.height - (TETRIS_HEIGHT + 2)) // 2)
        origin_x = max(1, (self.width - (board_w + 20)) // 2)
        border_attr = curses.color_pair(10)
        title = " TETRIS "
        self.safe_addstr(origin_y, origin_x + 1,
                         "┌" + "─" * board_w + "┐", border_attr)
        self.safe_addstr(origin_y, origin_x + 2, title,
                         curses.color_pair(1) | curses.A_BOLD)
        self.safe_addstr(origin_y + TETRIS_HEIGHT + 1, origin_x + 1,
                         "└" + "─" * board_w + "┘", border_attr)
        ghost = set(game.ghost_cells())
        current = set(game.current_cells())
        current_id = TETRIS_PIECE_IDS[game.piece]
        for y in range(TETRIS_HEIGHT):
            row_y = origin_y + 1 + y
            self.safe_addstr(row_y, origin_x + 1, "│", border_attr)
            self.safe_addstr(row_y, origin_x + 2 + board_w, "│", border_attr)
            for x in range(TETRIS_WIDTH):
                cell_x = origin_x + 2 + x * 2
                if (x, y) in current:
                    self.safe_addstr(
                        row_y, cell_x, "  ",
                        curses.color_pair(21 + current_id))
                elif game.board[y][x]:
                    self.safe_addstr(
                        row_y, cell_x, "  ",
                        curses.color_pair(21 + game.board[y][x]))
                elif (x, y) in ghost:
                    self.safe_addstr(row_y, cell_x, "..", curses.A_DIM)
                else:
                    self.safe_addstr(row_y, cell_x, " .", curses.A_DIM)
        # サイドパネル: スコア / 次のピース / 操作方法
        panel_x = origin_x + board_w + 5
        panel = [
            ("SCORE", str(game.score)),
            ("LINES", str(game.lines)),
            ("LEVEL", str(game.level)),
        ]
        for i, (label, value) in enumerate(panel):
            self.safe_addstr(origin_y + 1 + i * 2, panel_x, label,
                             curses.color_pair(29))
            self.safe_addstr(origin_y + 2 + i * 2, panel_x, value,
                             curses.A_BOLD)
        next_y = origin_y + 8
        self.safe_addstr(next_y, panel_x, "NEXT", curses.color_pair(29))
        next_id = TETRIS_PIECE_IDS[game.next_piece]
        for dx, dy in TETRIS_SHAPES[game.next_piece]:
            self.safe_addstr(next_y + 2 + dy, panel_x + 2 + dx * 2, "  ",
                             curses.color_pair(21 + next_id))
        help_lines = [
            "←→/hl  move",
            "↓/j    soft drop",
            "↑/k    rotate",
            "Space  hard drop",
            "p      pause",
            "r      restart",
            "Esc    quit",
        ]
        help_y = origin_y + 13
        for i, line in enumerate(help_lines):
            if help_y + i < self.height:
                self.safe_addstr(help_y + i, panel_x, line, curses.A_DIM)
        if paused or game.game_over:
            message = " PAUSED " if paused else " GAME OVER "
            sub = "p: resume" if paused else "r: restart / Esc: quit"
            msg_y = origin_y + TETRIS_HEIGHT // 2
            msg_x = origin_x + 2 + (board_w - len(message)) // 2
            self.safe_addstr(msg_y, msg_x, message,
                             curses.color_pair(2) | curses.A_BOLD)
            self.safe_addstr(msg_y + 1,
                             origin_x + 2 + (board_w - len(sub)) // 2,
                             sub, curses.color_pair(2))

    def _global_shortcut_action(self, key_code):
        """ペイン横断ショートカットのアクション名を返す (なければ None)。

        検索UIが開いている間は一切返さない。Ctrl+N は次マッチ、
        Ctrl+P は前マッチ、Ctrl+S は大文字小文字切替など、検索UI側の
        キーとして扱うため、ターミナル切替やタブ切替へ漏らさない。
        """
        if getattr(self, "tabs", None) and self.search_mode:
            return None
        pane = getattr(self, "active_pane", "editor")
        if pane == 'editor' and getattr(self, "vim_mode", False) \
                and getattr(self, "vim_state", "insert") != 'insert' \
                and key_code in (CTRL_V, CTRL_T):
            # Vim normal では貼り付け/テンプレート挿入で本文を変えない
            return None
        bindings = getattr(self, "_custom_keybindings", None) or {}
        if key_code == CTRL_F and pane in (
                'editor', 'explorer', 'full_screen_explorer'):
            return None if is_remapped(bindings, 'explorer') \
                else 'explorer'
        if key_code == CTRL_N and pane in ('editor', 'terminal'):
            return None if is_remapped(bindings, 'terminal') \
                else 'terminal'
        if pane != 'editor':
            return None
        if key_code == CTRL_BACKSLASH or key_code == getattr(
                curses, "KEY_F6", -999):
            # F6 は split_pane の別名。移動時は両方無効
            return None if is_remapped(bindings, 'split_pane') \
                else 'split_pane'
        action = {
            CTRL_T: 'template',
            CTRL_B: 'build',
            CTRL_S: 'new_tab',
            CTRL_V: 'paste',
            CTRL_L: 'next_tab',
        }.get(key_code)
        if action and is_remapped(bindings, action):
            return None
        return action

    def main_loop(self):
        # アイドル時は再描画しない (キー/ターミナル出力/状態変化があった時だけ)
        needs_redraw = True
        last_size = None
        while not self.should_exit:
            status_before = self.status_message
            self._maybe_show_update_notice()
            self._maybe_show_upgrade_result()
            self._maybe_show_pending_notice()
            if (self.show_explorer
                    or self.active_pane == 'full_screen_explorer'):
                if self.explorer.maybe_auto_refresh():
                    needs_redraw = True
            self._maybe_autosave()
            if self._maybe_lsp():
                needs_redraw = True
            if self._maybe_auto_lint():
                needs_redraw = True
            if time.time() - self._last_session_save > 2:
                self._save_session_now()
            if self.status_message != status_before:
                needs_redraw = True
            # ステータス表示の期限切れも再描画対象
            if (self.status_message and self.status_expire_time
                    and datetime.datetime.now() > self.status_expire_time):
                self.status_message = ""
                self.status_expire_time = None
                needs_redraw = True
            self.height, self.width = self.stdscr.getmaxyx()
            if (self.height, self.width) != last_size:
                needs_redraw = True
                last_size = (self.height, self.width)
                # リサイズでカーソルが画面外に残らないよう再クランプ
                self._ensure_cursor_visible()
                if self.show_terminal and self.terminal:
                    _ty, _tx, _th, _tw = self.get_terminal_rect()
                    self.terminal.resize(max(1, _th - 1), _tw)

            if self.filename and os.path.exists(self.filename):
                _before = self.status_message
                if self._check_external_change():
                    needs_redraw = True
                elif self.status_message != _before:
                    needs_redraw = True

            if self.terminal is not None and getattr(
                    self.terminal, "master_fd", None) is not None:
                # 隠している間も読み続ける (pty バッファが詰まって
                # 大量出力するコマンドが止まるのを防ぐ)
                if self.terminal.read_output() and self.show_terminal:
                    needs_redraw = True

            if needs_redraw:
                self.stdscr.erase()
                self.draw_ui()
                # レイアウト変更後もカーソルがミニマップ/
                # ファイラー上に残らないよう再クランプ
                self._ensure_cursor_visible()
                self.draw_content()
                if self.active_pane in ('plugin_manager',
                                        'settings_manager',
                                        'keybinding_settings',
                                        'full_screen_explorer'):
                    # マネージャー画面は draw_content が画面を消すため、
                    # ステータス/プロンプト行を後から重ねて描く
                    self.draw_ui()
                self._draw_bracket_highlight()
                self._draw_minimap()
                self._draw_suggestions()
                needs_redraw = False
            
            if self.active_pane == 'editor':
                linenum_width = max(4, len(str(len(self.buffer)))) + 1
                edit_y, edit_x, _, edit_w = self.get_edit_rect()
                screen_y = self.cursor_y - self.scroll_offset + edit_y
                
                # カーソル表示位置の計算（横スクロール考慮）
                screen_x = edit_x + linenum_width
                
                # col_offset（左端）からcursor_xまでの文字幅を計算して加算
                if self.cursor_y < len(self.buffer):
                    # col_offsetより左にある場合は画面外なので計算しない（ただしロジック上はmove_cursorでクランプされているはず）
                    # cursor_xがcol_offset以上のときのみ描画位置を計算
                    if self.cursor_x >= self.col_offset:
                        tab_w = self.config.get("tab_width", 4)
                        screen_x += display_width_between(
                            self.buffer.lines[self.cursor_y],
                            self.col_offset, self.cursor_x,
                            tab_w if isinstance(tab_w, int) and tab_w >= 1 else 4)
                
                edit_height = self.get_edit_height()
                if edit_y <= screen_y < edit_y + edit_height:
                    try: self.stdscr.move(
                        screen_y,
                        max(edit_x, min(screen_x,
                                        edit_x + edit_w - 1,
                                        self.width - 1)))
                    except curses.error: pass
                curses.curs_set(1)
            elif self.active_pane == 'explorer':
                curses.curs_set(0)
            elif self.active_pane == 'terminal':
                ty, tx, th, tw = self.get_terminal_rect()
                if th > 0 and ty + th - 1 < self.height:
                    try: self.stdscr.move(ty + th - 1,
                                          min(tx + 2, self.width - 1))
                    except curses.error: pass
                curses.curs_set(1)
            elif self.active_pane == 'plugin_manager':
                curses.curs_set(0)
            elif self.active_pane == 'settings_manager':
                curses.curs_set(0)
            elif self.active_pane == 'keybinding_settings':
                curses.curs_set(0)
            elif self.active_pane == 'full_screen_explorer':
                curses.curs_set(0)

            try:
                if self.show_terminal or (
                        self.terminal is not None and getattr(
                            self.terminal, "master_fd", None) is not None):
                    self.stdscr.timeout(50)
                else:
                    self.stdscr.timeout(100)
                    
                key_in = self._get_wch()
                self.stdscr.timeout(-1)
                
                # ESC: ブラケットペースト / Alt+文字 / CSIシーケンスを判別。
                # Alt+b 等が本文へ漏れないよう、判別したものはここで
                # フォーカス先へ振り分けて消費する。
                if key_in == '\x1b' or key_in == 27:
                    kind, value = self._read_escape_sequence()
                    if kind == "paste":
                        self._handle_bracketed_paste(value)
                        needs_redraw = True
                        continue
                    elif kind == "alt":
                        self._dispatch_alt_key(value)
                        needs_redraw = True
                        continue
                    elif kind == "seq":
                        self._dispatch_csi_sequence(value)
                        needs_redraw = True
                        continue
                    elif kind == "key":
                        key_in = value
                    # kind == "esc" は ESC単体として通常処理へ

            except KeyboardInterrupt:
                key_in = CTRL_C
            except curses.error: 
                key_in = -1
            
            key_code = -1
            char_input = None

            if isinstance(key_in, int):
                key_code = key_in
            elif isinstance(key_in, str):
                if len(key_in) == 1:
                    code = ord(key_in)
                    if code < 32 or code == 127:
                        key_code = code
                    else:
                        char_input = key_in
            
            if key_code == -1 and char_input is None: continue
            needs_redraw = True

            # 検索UIが開いている間は全キーを検索UIで処理する。
            # Ctrl+N/F/L 等がターミナル/エクスプローラー/タブ切替へ
            # 漏れず、Ctrl+N=次マッチ・Ctrl+P=前マッチとして働く。
            if self.search_mode and self.active_pane == 'editor':
                self._process_search_input(key_code, char_input)
                continue

            # Shift+Up: ファイラー/ターミナルからエディタへ戻る (Escの判別待ち回避)
            if key_code != -1 and self._is_shift_up(key_code) and self.active_pane in (
                    'explorer', 'terminal', 'full_screen_explorer'):
                self.active_pane = 'editor'
                continue

            # プラグインのキーバインドは、エディタ画面では組み込みの
            # キー処理・文字入力より優先する (bind_key のドキュメント
            # 通り。ord('a') なら 'a' は入力されずプラグインが呼ばれる)。
            # 検索UI (上) と他ペインでは呼ばれない。Alt+文字や CSI
            # シーケンスはこの前に振り分け済み。
            if self.active_pane == 'editor' \
                    and self._dispatch_plugin_key(key_code, char_input):
                continue

            if self.active_pane == 'editor' and not self.search_mode \
                    and self._dispatch_custom_keybinding(
                        key_code if key_code != -1 else None,
                        char_input):
                continue

            # 移動済みアクションの既定キーは無効 (追加ではなく置き換え)
            if self.active_pane == 'editor' and not self.search_mode \
                    and self._default_key_suppressed(
                        key_code if key_code != -1 else None,
                        char_input):
                continue

            # Ctrl+←/→単語移動、Shift+矢印選択、Delete、Alt+矢印など
            special_action = self._special_key_action(key_code) \
                if key_code != -1 else None
            if special_action:
                if self.active_pane == 'settings_manager' \
                        and self.settings_manager.edit_mode:
                    code = {
                        "left": curses.KEY_LEFT, "right": curses.KEY_RIGHT,
                        "shift_left": curses.KEY_LEFT,
                        "shift_right": curses.KEY_RIGHT,
                        "home": curses.KEY_HOME, "end": curses.KEY_END,
                        "shift_home": curses.KEY_HOME,
                        "shift_end": curses.KEY_END,
                        "ctrl_home": curses.KEY_HOME,
                        "ctrl_end": curses.KEY_END,
                        "ctrl_shift_home": curses.KEY_HOME,
                        "ctrl_shift_end": curses.KEY_END,
                        "alt_home": curses.KEY_HOME,
                        "alt_end": curses.KEY_END,
                        "delete": getattr(curses, "KEY_DC", -999),
                    }.get(special_action)
                    if code is not None:
                        self.settings_manager.handle_edit_input(code)
                    elif special_action in ("ctrl_left", "alt_left"):
                        self._dispatch_alt_key("b")
                    elif special_action in ("ctrl_right", "alt_right"):
                        self._dispatch_alt_key("f")
                    elif special_action in ("ctrl_delete", "alt_delete"):
                        self._dispatch_alt_key("d")
                    continue
                if self.active_pane == 'editor':
                    if self.current_tab.read_only and special_action in (
                            "delete", "ctrl_delete", "alt_delete",
                            "alt_up", "alt_down", "alt_shift_up",
                            "alt_shift_down"):
                        self.set_status("This is a read-only buffer.",
                                        timeout=2)
                    elif self.vim_mode and self.vim_state != 'insert' \
                            and special_action in (
                                "delete", "ctrl_delete", "alt_delete",
                                "alt_up", "alt_down", "alt_shift_up",
                                "alt_shift_down"):
                        pass
                    else:
                        self._handle_editor_key_action(special_action)
                    continue
                if self.active_pane == 'terminal':
                    self._process_terminal_input(key_code, None)
                    continue
                if self.active_pane in ('plugin_manager',
                                        'settings_manager',
                                        'keybinding_settings',
                                        'explorer',
                                        'full_screen_explorer'):
                    continue  # 消費して捨てる

            # Alt+Up/Down = 行移動, Alt+Shift+Up/Down = 行複製
            alt_action = self._alt_arrow_action(key_code) if key_code != -1 else None
            if alt_action and self.active_pane == 'editor' and not self.search_mode:
                action, direction = alt_action
                if action == 'move':
                    self.move_current_line(direction)
                else:
                    self.duplicate_current_line(direction)
                continue

            global_action = self._global_shortcut_action(key_code)
            if global_action == 'explorer':
                self.toggle_explorer()
                continue
            elif global_action == 'terminal':
                self.toggle_terminal()
                continue
            elif global_action == 'template':
                self._select_and_insert_template()
                continue
            elif global_action == 'build':
                self.run_build_command()
                continue
            elif global_action == 'new_tab':
                self.new_tab()
                continue
            elif global_action == 'paste':
                self.perform_paste()
                continue
            elif global_action == 'next_tab':
                self.next_tab()
                continue
            elif global_action == 'split_pane':
                self.switch_split_pane()
                continue

            
            # --- Handle Plugin Manager Input ---
            if self.active_pane == 'plugin_manager':
                if key_code == curses.KEY_UP:
                    self.plugin_manager.navigate(-1)
                elif key_code == curses.KEY_DOWN:
                    self.plugin_manager.navigate(1)
                elif key_code in (KEY_ENTER, KEY_RETURN) or char_input == ' ':
                    msg = self.plugin_manager.toggle_current()
                    if msg: self.set_status(msg, timeout=4)
                elif key_code == KEY_ESC:
                    self.active_pane = 'editor'
                continue

            # --- Handle Keybinding Settings Input ---
            if self.active_pane == 'keybinding_settings':
                if key_code == curses.KEY_UP:
                    self.keybinding_settings_manager.navigate(-1)
                elif key_code == curses.KEY_DOWN:
                    self.keybinding_settings_manager.navigate(1)
                elif key_code in (KEY_ENTER, KEY_RETURN) or char_input == ' ':
                    msg = self.keybinding_settings_manager.toggle_current()
                    if msg: self.set_status(msg, timeout=3)
                elif key_code == KEY_ESC:
                    self.active_pane = 'settings_manager' # Go back to the main settings
                continue

            # --- Handle Settings Manager Input ---
            if self.active_pane == 'settings_manager':
                if self.settings_manager.edit_mode:
                    if key_code == CTRL_V:
                        clip = self._get_system_clipboard()
                        if clip:
                            self.settings_manager.insert_edit_text(clip)
                    elif key_code in (KEY_ENTER, KEY_RETURN, KEY_ESC, KEY_BACKSPACE, KEY_BACKSPACE2, curses.KEY_LEFT, curses.KEY_RIGHT, curses.KEY_HOME, curses.KEY_END, CTRL_A, CTRL_E, CTRL_U, CTRL_K, CTRL_W, getattr(curses, "KEY_DC", -999)) or (char_input and ord(char_input) >= 32):
                       previous_session_mode = session_restore_mode(
                           self.config.get("session_restore", True))
                       res = self.settings_manager.handle_edit_input(key_code if key_code != -1 else ord(char_input))
                       if res:
                           item = self.settings_manager.get_current_item()
                           if item:
                               self._apply_config_side_effects(
                                   item["key"],
                                   persist_minimap=(item["key"] == "show_minimap"),
                                   previous_session_mode=previous_session_mode)
                           self.set_status(res, timeout=3)
                else:
                    if key_code == curses.KEY_UP:
                        self.settings_manager.navigate(-1)
                    elif key_code == curses.KEY_DOWN:
                        self.settings_manager.navigate(1)
                    elif key_code in (KEY_ENTER, KEY_RETURN):
                        self.settings_manager.start_edit(self)
                    elif char_input == ' ':
                        previous_session_mode = session_restore_mode(
                            self.config.get("session_restore", True))
                        res = self.settings_manager.toggle_bool()
                        if res:
                            item = self.settings_manager.get_current_item()
                            if item:
                                self._apply_config_side_effects(
                                    item["key"],
                                    persist_minimap=(item["key"] == "show_minimap"),
                                    previous_session_mode=previous_session_mode)
                            self.set_status(res, timeout=3)
                    elif key_code == CTRL_O:
                        res = self.settings_manager.save_settings()
                        self.set_status(res, timeout=5)
                        # Ask to reload (保存失敗時は聞かない)
                        if not res.startswith("Error") and \
                                self._prompt_for_confirmation("Reload config to apply changes now? (y/n)"):
                            self.reload_config()

                    elif key_code == KEY_ESC:
                        self.active_pane = 'editor'
                continue
            
            if self.active_pane == 'full_screen_explorer':
                self._process_explorer_input(key_code, char_input)
                continue
            # -----------------------------------

            if self.active_pane == 'explorer':
                self._process_explorer_input(key_code, char_input)
                continue

            if self.search_mode:
                self._process_search_input(key_code, char_input)
                continue

            if self.active_pane == 'terminal':
                self._process_terminal_input(key_code, char_input)
                continue

            if self.vim_mode and self.vim_state == 'insert' and key_code == KEY_ESC:
                # Vim normal では副カーソルが陳腐化するので解除する
                self._clear_multicursor()
                self.vim_state = 'normal'
                continue

            if self.vim_mode and self.vim_state != 'insert' and self.active_pane == 'editor':
                self._process_vim_input(key_code, char_input)
                continue

            # Block editing in read-only tabs, but allow navigation/closing
            if self.current_tab.read_only:
                if key_code not in (
                        CTRL_X, CTRL_L, CTRL_W, CTRL_P, CTRL_C, CTRL_G,
                        CTRL_A, CTRL_MARK, CTRL_Q, CTRL_E, CTRL_U, CTRL_D,
                        curses.KEY_UP, curses.KEY_DOWN,
                        curses.KEY_LEFT, curses.KEY_RIGHT,
                        curses.KEY_HOME, curses.KEY_END,
                        curses.KEY_PPAGE, curses.KEY_NPAGE,
                        curses.KEY_F12):
                    self.set_status("This is a read-only buffer.", timeout=2)
                    continue

            if key_code == curses.KEY_F12:
                self._command_definition()
            elif key_code == curses.KEY_F2:
                self._command_rename()
            elif key_code == curses.KEY_F1 + 23:
                # Shift+F12 (ncurses は F24 として渡す)
                self._command_references()
            elif key_code == KEY_ESC and self._multi_active():
                self._clear_multicursor()
                self.set_status("Multi-cursor cleared.", timeout=2)
            elif key_code == CTRL_D:
                self.show_diff()
            elif key_code == CTRL_C:
                self.perform_copy()
            elif key_code == CTRL_X:
                # Tab Close Logic
                if self.close_current_tab():
                    return
            elif key_code == CTRL_O: self.save_file()
            elif key_code == CTRL_W:
                self._invalidate_transient_state()
                if self.search_mode:
                    self._close_search()
                else:
                    # 再オープン時は現在のバッファで再検索する
                    self._open_search()
            elif key_code == CTRL_MARK:
                had_mark = self.mark_pos is not None
                self._clear_snippet_session()
                self._clear_suggestions()
                if had_mark:
                    self.mark_pos = None
                    self.set_status("Mark Unset", timeout=2)
                else: 
                    self.mark_pos = (self.cursor_y, self.cursor_x)
                    self.set_status("Mark Set", timeout=2)
            elif key_code == CTRL_G: self.goto_line()
            elif key_code == CTRL_A: self.select_all()
            elif key_code == CTRL_Q:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y, 0, update_desired_x=True)
            elif key_code == CTRL_E:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y, len(self.buffer.lines[self.cursor_y]), update_desired_x=True)
            elif key_code == CTRL_SLASH: self.toggle_comment()
            elif key_code == CTRL_Y: self.delete_line()
            elif key_code == CTRL_P: self.enter_command_mode()
            elif key_code == CTRL_K: self.perform_cut()
            elif key_code == CTRL_U: self.toggle_relative_linenum()
            elif key_code == CTRL_Z: self.undo()
            elif key_code == CTRL_R: self.redo()
            elif key_code == curses.KEY_UP:
                if self._multi_active():
                    self._multi_move("up")
                elif self.suggestion_active and self.suggestions:
                    self.selected_suggestion_idx = (self.selected_suggestion_idx - 1 + len(self.suggestions)) % len(self.suggestions)
                else:
                    self._invalidate_transient_state()
                    self.move_cursor(self.cursor_y - 1, self.desired_x,
                                     x_is_display_column=True)
            elif key_code == curses.KEY_DOWN:
                if self._multi_active():
                    self._multi_move("down")
                elif self.suggestion_active and self.suggestions:
                    self.selected_suggestion_idx = (self.selected_suggestion_idx + 1) % len(self.suggestions)
                else:
                    self._invalidate_transient_state()
                    self.move_cursor(self.cursor_y + 1, self.desired_x,
                                     x_is_display_column=True)
            elif key_code == curses.KEY_LEFT:
                if self._multi_active():
                    self._multi_move("left")
                else:
                    self._invalidate_transient_state()
                    self.move_cursor(self.cursor_y, self.cursor_x - 1, update_desired_x=True)
            elif key_code == curses.KEY_RIGHT:
                if self._multi_active():
                    self._multi_move("right")
                else:
                    self._invalidate_transient_state()
                    self.move_cursor(self.cursor_y, self.cursor_x + 1, update_desired_x=True)
            elif key_code == curses.KEY_HOME:
                if self._multi_active():
                    self._multi_move("home")
                else:
                    self._invalidate_transient_state()
                    self.move_cursor(self.cursor_y, 0, update_desired_x=True)
            elif key_code == curses.KEY_END:
                if self._multi_active():
                    self._multi_move("end")
                else:
                    self._invalidate_transient_state()
                    self.move_cursor(self.cursor_y, len(self.buffer.lines[self.cursor_y]), update_desired_x=True)
            elif key_code == curses.KEY_PPAGE:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y - self.get_edit_height(),
                                 self.desired_x, x_is_display_column=True)
            elif key_code == curses.KEY_NPAGE:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y + self.get_edit_height(),
                                 self.desired_x, x_is_display_column=True)
            elif key_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2):
                if self._multi_active():
                    self._multi_backspace()
                    continue
                if self._snippet_handle_backspace():
                    continue
                _sel = self.get_selection_range()
                if _sel and _sel[0] != _sel[1]:
                    self._delete_selection_plain()
                elif (self.config.get("auto_close_brackets", True)
                        and 0 < self.cursor_x < len(self.buffer.lines[self.cursor_y])
                        and AUTO_CLOSE_PAIRS.get(self.buffer.lines[self.cursor_y][self.cursor_x - 1])
                            == self.buffer.lines[self.cursor_y][self.cursor_x]):
                    # 空の括弧ペアの内側では両方消す
                    self.save_history()
                    line = self.buffer.lines[self.cursor_y]
                    self.buffer.lines[self.cursor_y] = line[:self.cursor_x - 1] + line[self.cursor_x + 1:]
                    self.move_cursor(self.cursor_y, self.cursor_x - 1, update_desired_x=True)
                    self.modified = True
                elif self.cursor_x > 0:
                    self.save_history()
                    line = self.buffer.lines[self.cursor_y]
                    self.buffer.lines[self.cursor_y] = line[:self.cursor_x-1] + line[self.cursor_x:]
                    self.move_cursor(self.cursor_y, self.cursor_x - 1, update_desired_x=True)
                    self.modified = True
                elif self.cursor_y > 0:
                    # 行を結合するとタブストップ位置が合わない
                    self._clear_snippet_session()
                    self.save_history()
                    prev_len = len(self.buffer.lines[self.cursor_y - 1])
                    self.buffer.lines[self.cursor_y - 1] += self.buffer.lines[self.cursor_y]
                    self._merge_line_endings(self.cursor_y - 1,
                                             self.cursor_y)
                    del self.buffer.lines[self.cursor_y]
                    self.move_cursor(self.cursor_y - 1, prev_len, update_desired_x=True)
                    self.modified = True
                self._update_suggestions()
            elif key_code == KEY_ENTER or key_code == KEY_RETURN:
                if self.suggestion_active and not self._multi_active():
                    self._apply_suggestion()
                    continue
                # キューに本文入力が溜まっていればまとめて1回挿入。
                # 溜まっていなければ通常の Enter (自動インデント)。
                # 本文以外のキーが溜まっている場合も従来通り
                # burst として自動インデントを抑える。
                coalesced, had_queued = \
                    self._try_coalesce_burst("\n")
                if not coalesced:
                    self.handle_enter_input(is_burst=had_queued)
            elif key_code == KEY_TAB:
                if self._jump_next_tabstop():
                    continue
                if self._try_snippet_tab_expand():
                    continue
                if self.suggestion_active:
                    self._apply_suggestion()
                    continue
                coalesced, _had_queued = \
                    self._try_coalesce_burst("\t")
                if not coalesced:
                    self.handle_tab_input()

            elif char_input:
                if self._snippet_handle_char(char_input):
                    continue
                coalesced, _had_queued = \
                    self._try_coalesce_burst(char_input)
                if not coalesced:
                    self.insert_char_input(char_input)


def main(stdscr, start_time):
    # Esc単体の判別待ちを短くする。ESCDELAY環境変数は initscr 時点で
    # 読まれるため、ここで setdefault しても効かない (既定1000msのまま)。
    # set_escdelay があれば直接設定する (start_app 側でも環境変数を先に設定)。
    if hasattr(curses, "set_escdelay") and "ESCDELAY" not in os.environ:
        try:
            curses.set_escdelay(25)
        except curses.error:
            pass
    curses.raw()
    # ブラケットペーストモードを有効化
    sys.stdout.write("\x1b[?200h")
    sys.stdout.flush()

    fn = sys.argv[1] if len(sys.argv) > 1 else None
    editor = None
    exit_code = 0
    try:
        editor = Editor(stdscr, fn, start_time=start_time)
        editor.main_loop()
    except Exception as e:
        # Ensure curses is ended before printing
        curses.endwin()
        print(f"An unexpected error occurred: {e}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        exit_code = 1
    finally:
        if editor is not None:
            try:
                # 終了時点のタブ構成を保存 (復元待ち中は上書きしない)
                editor._save_session_now()
            except Exception:
                pass
            try:
                # LSPサーバーを残さない
                if getattr(editor, "_lsp", None) is not None:
                    editor._lsp.shutdown()
            except Exception:
                pass
        # ブラケットペーストモードを無効化
        sys.stdout.write("\x1b[?200l")
        sys.stdout.flush()
    return exit_code

def start_app():
    # curses初期化 (initscr) より前に設定しないとESCDELAYは効かない
    os.environ.setdefault('ESCDELAY', '25')
    start_time = time.time()
    term = os.environ.get("TERM", "")
    if "ish" in term:
        # Attempt to make iSH compatible by setting a common TERM value
        os.environ['TERM'] = 'xterm'
    elif "dumb" in term:
        print("Caffee editor is not supported in 'dumb' terminal environments.", file=sys.stderr)
        return 1

    try:
        # main() の戻り値 (正常終了0 / 例外1) をそのまま終了コードにする。
        # console script (caffee = caffee:start_app) でも戻り値が
        # sys.exit() に渡るため、両方の起動方法で効く。
        return curses.wrapper(main, start_time) or 0
    except curses.error as e:
        print(f"Failed to start Caffee editor due to a curses error: {e}", file=sys.stderr)
        print("Your terminal might not be fully compatible.", file=sys.stderr)
        return 1
    except Exception as e:
        # Fallback for other exceptions
        print(f"An unexpected error occurred: {e}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(start_app())

