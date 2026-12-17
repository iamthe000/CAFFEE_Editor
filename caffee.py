#!/usr/bin/env python3
import bisect
import curses
import sys
import os
import re
import json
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

from caffee_text import (
    char_display_width,
    display_width_between,
    format_csv_to_table,
    get_char_width,
    get_string_display_width,
    human_readable_size,
    slice_to_width,
    strip_ansi,
    truncate_to_width,
)
from caffee_constants import DEFAULT_KEYBINDINGS, EDITOR_NAME, VERSION
from caffee_draw import EditorDrawMixin
from caffee_features import (
    AUTO_CLOSE_PAIRS,
    UndoHistory,
    add_recent_file,
    bracket_at_cursor,
    duplicate_line,
    fuzzy_filter,
    is_safe_child_name,
    join_content,
    list_files_for_fuzzy,
    OPENALL_CONFIRM_THRESHOLD,
    collect_openall_files,
    parse_openall_command,
    load_recent_files,
    clamp_config_value,
    load_session,
    move_line,
    normalize_session_restore_value,
    sanitize_config,
    save_session,
    session_restore_mode,
    snippet_language_for_filename,
    SNIPPET_LANGUAGE_BY_EXT,
    REPLACE_ALL_MATCH_LIMIT,
    REPLACE_ALL_TIMEOUT_SEC,
    SEARCH_MATCH_LIMIT,
    SEARCH_TIMEOUT_SEC,
    SearchTimeout,
    add_search_history,
    compile_search_pattern,
    expand_replacement,
    find_all_matches,
    find_all_matches_limited,
    grep_search,
    load_search_history,
    nearest_match_index,
    next_match_after_replace,
    next_match_index,
    parse_command_args,
    parse_grep_command,
    search_time_limit,
    expand_snippet,
    expand_snippet_detailed,
    find_snippet_trigger,
    get_snippets,
    move_item,
    parse_git_blame_porcelain,
    split_content,
    build_upgrade_command,
    is_frozen_executable,
    fetch_latest_stable_version,
    load_update_state,
    parse_pip_upgrade_result,
    save_update_state,
    should_check_update,
    update_available,
    update_notice_message,
    TETRIS_HEIGHT,
    TETRIS_PIECE_IDS,
    TETRIS_SHAPES,
    TETRIS_WIDTH,
    TetrisGame,
    tetris_drop_interval,
    complete_word,
    format_completion_hint,
    path_completion_candidates,
)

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
    "vim_mode": False, # vimモードを有効にするか
    "session_restore": True, # True=スタート画面で選んで復元 / "auto"=起動時に自動復元 / False=保存も復元もしない
    "autosave": False, # 自動保存を有効にするか
    "autosave_interval": 30, # 自動保存の間隔(秒)
    "auto_close_brackets": True, # 括弧・クォートを自動で閉じるか
    "show_char_count": True, # ステータスバーに文字数を表示するか
    "show_minimap": False, # ミニマップを表示するか (:minimap で切替)
    "minimap_width": 12, # ミニマップの幅
    "snippet_tab_expand": True, # Tabキーでスニペットを展開するか
    "check_updates": True, # 起動時にPyPIで新しい正式版を確認するか (1日1回、失敗時は無言)
    "keep_search_highlight": False, # 検索UIを閉じた後もマッチのハイライトを残すか
    "snippets": {}, # ユーザースニペット {"common": {"todo": "..."}, "python": {...}}
    # --------------------------
    # --- Keybinding Display ---
    "displayed_keybindings": [
        "close_tab", "new_start", "next_tab", "save", "cut", "paste", "search",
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
        "active_search_highlight_bg": "MAGENTA"
    }
}

SETTING_ASSETS = {
    "Color: Default (Coffee)": {
        "colors": {
            "header_text": "BLACK", "header_bg": "WHITE",
            "linenum_text": "CYAN", "selection_bg": "CYAN"
        }
    },
    "Color: Midnight Blue": {
        "colors": {
            "header_text": "WHITE", "header_bg": "BLUE",
            "linenum_text": "BLUE", "selection_bg": "BLUE",
            "keyword": "CYAN", "string": "YELLOW"
        }
    },
    "Color: Emerald Forest": {
        "colors": {
            "header_text": "WHITE", "header_bg": "GREEN",
            "linenum_text": "GREEN", "selection_bg": "GREEN",
            "keyword": "YELLOW", "string": "CYAN"
        }
    },
    "Color: Sakura Pink": {
        "colors": {
            "header_text": "BLACK", "header_bg": "MAGENTA",
            "linenum_text": "MAGENTA", "selection_bg": "MAGENTA",
            "keyword": "RED", "string": "WHITE"
        }
    },
    "Color: High Contrast": {
        "colors": {
            "header_text": "BLACK", "header_bg": "WHITE",
            "linenum_text": "WHITE", "linenum_bg": "BLACK",
            "selection_text": "BLACK", "selection_bg": "WHITE",
            "keyword": "WHITE", "string": "WHITE", "comment": "WHITE"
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
        "symbol_pattern": r"^\s*(?:def|class)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
        "keywords": r"\b(and|as|assert|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|not|or|pass|raise|return|try|while|with|yield|None|True|False|self)\b",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "javascript": {
        "extensions": [".js", ".json", ".mjs", ".cjs", ".jsx"],
        "symbol_pattern": r"^\s*(?:function|class|const|let|var)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*(?:=|\(|{)",
        "keywords": r"\b(function|return|var|let|const|if|else|for|while|break|switch|case|default|import|export|true|false|null)\b",
        "comments": r"//.*",
        "line_comment": "//",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "c_cpp": {
        "extensions": [".c", ".cpp", ".h", ".hpp", ".cc", ".cxx", ".hh", ".hxx"],
        "symbol_pattern": r"^\s*(?:[\w\s\*&]+?)\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\([^)]*\)\s*\{?",
        "keywords": r"\b(int|float|double|char|void|if|else|for|while|return|struct|class|public|private|protected|include)\b",
        "comments": r"//.*",
        "line_comment": "//",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "go": {
        "extensions": [".go"],
        "symbol_pattern": r"^\s*func\s+(?:\([^)]+\)\s+)?([a-zA-Z_][a-zA-Z0-9_]*)",
        "keywords": r"\b(break|case|chan|const|continue|default|defer|else|fallthrough|for|func|go|goto|if|import|interface|map|package|range|return|select|struct|switch|type|var|true|false|nil|append|cap|close|complex|copy|delete|imag|len|make|new|panic|print|println|real|recover|bool|byte|complex64|complex128|error|float32|float64|int|int8|int16|int32|int64|rune|string|uint|uint8|uint16|uint32|uint64|uintptr)\b",
        "comments": r"//.*",
        "line_comment": "//",
        "strings": r"(['\"`])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "rust": {
        "extensions": [".rs"],
        "symbol_pattern": r"^\s*(?:fn|struct|enum|trait|impl)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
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
        "symbol_pattern": r"^\s*(?:public|private|protected)?\s*(?:static\s+)?\w+\s+([a-zA-Z_]\w*)\s*\(",
        "keywords": r"\b(abstract|continue|for|new|switch|assert|default|goto|package|synchronized|boolean|do|if|private|this|break|double|implements|protected|throw|byte|else|import|public|throws|case|enum|instanceof|return|transient|catch|extends|int|short|try|char|final|interface|static|void|class|finally|long|strictfp|volatile|const|float|native|super|while|true|false|null)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(\".*?\")",
        "numbers": r"\b\d+\b"
    },
    "ruby": {
        "extensions": [".rb"],
        "symbol_pattern": r"^\s*(?:def|class|module)\s+([a-zA-Z_]\w*)",
        "keywords": r"\b(BEGIN|END|alias|and|begin|break|case|class|def|defined|do|else|elsif|end|ensure|false|for|if|in|module|next|nil|not|or|redo|rescue|retry|return|self|super|then|true|undef|unless|until|when|while|yield|__FILE__|__LINE__)\b",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "php": {
        "extensions": [".php"],
        "symbol_pattern": r"^\s*(?:function|class|trait|interface)\s+([a-zA-Z_]\w*)",
        "keywords": r"\b(abstract|and|array|as|break|case|catch|class|clone|const|continue|declare|default|die|do|echo|else|elseif|empty|enddeclare|endfor|endforeach|endif|endswitch|endwhile|eval|exit|extends|final|for|foreach|function|global|if|implements|include|include_once|instanceof|interface|isset|list|namespace|new|or|print|private|protected|public|require|require_once|return|static|switch|throw|try|unset|use|var|while|xor|__FILE__|__LINE__|__DIR__|__FUNCTION__|__CLASS__|__METHOD__|__NAMESPACE__)\b",
        "comments": r"//.*|#.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "typescript": {
        "extensions": [".ts", ".tsx", ".mts", ".cts"],
        "symbol_pattern": r"^\s*(?:export\s+)?(?:abstract\s+)?(?:async\s+)?(?:function|class|interface|enum|type)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)",
        "keywords": r"\b(break|case|catch|class|const|continue|debugger|default|delete|do|else|enum|export|extends|false|finally|for|function|if|import|in|instanceof|new|null|return|super|switch|this|throw|true|try|typeof|var|void|while|with|as|implements|interface|let|package|private|protected|public|static|yield|any|boolean|constructor|declare|get|module|require|number|set|string|symbol|type|from|of)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(['\"`])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "shell": {
        "extensions": [".sh", ".bash", ".zsh"],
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
        "keywords": r"\b(and|break|do|else|elseif|end|false|for|function|if|in|local|nil|not|or|repeat|return|then|true|until|while)\b",
        "comments": r"--.*",
        "line_comment": "--",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "perl": {
        "extensions": [".pl", ".pm"],
        "keywords": r"\b(my|our|local|sub|if|else|elsif|for|foreach|while|until|use|require|package|print|say)\b",
        "comments": r"#.*",
        "line_comment": "#",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "kotlin": {
        "extensions": [".kt", ".kts"],
        "keywords": r"\b(fun|val|var|if|else|when|for|while|return|class|interface|package|import|true|false|null|object|is|in)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(\".*?\")",
        "numbers": r"\b\d+\b"
    },
    "swift": {
        "extensions": [".swift"],
        "keywords": r"\b(let|var|func|if|else|for|in|while|switch|case|return|class|struct|enum|protocol|import|true|false|nil|public|private|internal|fileprivate|open)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(\".*?\")",
        "numbers": r"\b\d+\b"
    },
    "dart": {
        "extensions": [".dart"],
        "keywords": r"\b(var|final|const|if|else|for|in|while|do|switch|case|break|continue|return|void|import|as|show|hide|true|false|null|class|extends|with|implements|enum|mixin)\b",
        "comments": r"//.*|/\*[\s\S]*?\*/",
        "line_comment": "//",
        "strings": r"(['\"])(?:(?<!\\)\1|.)*?\1",
        "numbers": r"\b\d+\b"
    },
    "elixir": {
        "extensions": [".ex", ".exs"],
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


class _TrackedLines(list):
    """変更のたびに version が増える行リスト。

    検索結果のような「バッファ位置を指すキャッシュ」が、編集後に
    古い位置を指したままになっていないか判定するために使う。
    直接 buffer.lines[...] = ... と書く既存コードでも検知できる。
    """

    def __init__(self, iterable=()):
        super().__init__(iterable)
        self.version = 0

    def _bump(self):
        self.version += 1

    def __setitem__(self, index, value):
        super().__setitem__(index, value)
        self._bump()

    def __delitem__(self, index):
        super().__delitem__(index)
        self._bump()

    def __iadd__(self, other):
        result = super().__iadd__(other)
        self._bump()
        return result

    def __imul__(self, n):
        result = super().__imul__(n)
        self._bump()
        return result

    def append(self, item):
        super().append(item)
        self._bump()

    def extend(self, iterable):
        super().extend(iterable)
        self._bump()

    def insert(self, index, item):
        super().insert(index, item)
        self._bump()

    def pop(self, index=-1):
        result = super().pop(index)
        self._bump()
        return result

    def remove(self, item):
        super().remove(item)
        self._bump()

    def clear(self):
        super().clear()
        self._bump()

    def sort(self, **kwargs):
        super().sort(**kwargs)
        self._bump()

    def reverse(self):
        super().reverse()
        self._bump()


class Buffer:
    """エディタのテキスト内容を保持するクラス"""
    def __init__(self, lines=None):
        self._lines = _TrackedLines(lines if lines else [""])

    @property
    def lines(self):
        return self._lines

    @lines.setter
    def lines(self, value):
        # 差し替え自体も変更として扱う (オブジェクト同一性で検知)
        self._lines = _TrackedLines(value if value else [""])

    def __len__(self):
        return len(self.lines)

    def __getitem__(self, index):
        return self.lines[index]

    def get_content(self):
        return self.lines[:]

    def set_content(self, lines):
        self.lines = list(lines) if lines else [""]

    def clone(self):
        return Buffer([line for line in self.lines])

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

    def _eval_expression(self, expr):
        """式を評価して値を返す。変数展開も行う。"""
        # 変数をその値で置換（長い名前から順に置換して部分一致を避ける）
        processed_expr = expr
        for var in sorted(self.variables.keys(), key=len, reverse=True):
            # 単語境界を考慮して置換
            processed_expr = re.sub(r'\b' + re.escape(var) + r'\b', str(self.variables[var]), processed_expr)
        
        try:
            # 許可される文字のみが含まれているか確認（セキュリティのため）
            if re.match(r'^[0-9\s\+\-\*\/\(\)\%\>\<\=\!\&\|\.]+$', processed_expr):
                return eval(processed_expr)
        except Exception:
            pass
        return processed_expr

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
        if os.path.exists(self.disabled_dir):
            for f in glob.glob(os.path.join(self.disabled_dir, "*.py")):
                self.items.append({
                    "name": os.path.basename(f),
                    "path": f,
                    "enabled": False
                })
        
        self.items.sort(key=lambda x: x["name"])
        # インデックス範囲の修正
        if self.selected_index >= len(self.items) and len(self.items) > 0:
            self.selected_index = len(self.items) - 1

    def navigate(self, delta):
        if not self.items: return
        self.selected_index += delta
        if self.selected_index < 0: self.selected_index = 0
        if self.selected_index >= len(self.items): self.selected_index = len(self.items) - 1

    def toggle_current(self):
        if not self.items: return None
        
        item = self.items[self.selected_index]
        src = item["path"]
        
        try:
            if item["enabled"]:
                # Disable it (move to disabled_dir)
                dst = os.path.join(self.disabled_dir, item["name"])
                shutil.move(src, dst)
            else:
                # Enable it (move to plugin_dir)
                dst = os.path.join(self.plugin_dir, item["name"])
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
        self.config = editor.config
        self.items = []
        self.selected_index = 0
        self.scroll_offset = 0
        self.refresh_list()

    def refresh_list(self):
        self.items = []
        displayed = self.config.get("displayed_keybindings", [])
        
        # DEFAULT_KEYBINDINGS のキーの順序を保持するために sorted を使う
        for key_id in sorted(DEFAULT_KEYBINDINGS.keys()):
            binding = DEFAULT_KEYBINDINGS[key_id]
            self.items.append({
                "id": key_id,
                "key": binding["key"],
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
        
        # Update the config list
        displayed_list = self.config.get("displayed_keybindings", [])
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
    def __init__(self, config):
        self.config = config
        self.items = []
        self.selected_index = 0
        self.scroll_offset = 0
        self.edit_mode = False
        self.edit_buffer = ""
        self.refresh_list()

    def refresh_list(self):
        self.items = []
        # settings.jsonに保存したい項目を列挙
        for key, value in self.config.items():
            # dict/list 項目は設定画面では編集できない (setting.jsonで編集)
            if key in ["colors", "displayed_keybindings",
                       "snippets", "templates"]: continue
            self.items.append({"key": key, "value": value, "type": "setting"})
        
        # カスタム項目
        self.items.append({"key": "Keybindings...", "value": "", "type": "action"})
        
        self.items.sort(key=lambda x: x["key"])

    def navigate(self, delta):
        if self.edit_mode: return
        self.selected_index = max(0, min(self.selected_index + delta, len(self.items) - 1))

    def get_current_item(self):
        if not self.items: return None
        return self.items[self.selected_index]

    def toggle_bool(self):
        item = self.get_current_item()
        if item and item["type"] == "setting" and isinstance(item["value"], bool):
            item["value"] = not item["value"]
            self.config[item["key"]] = item["value"]
            return "Value changed. Press ^O to save."
        return None

    def start_edit(self, editor):
        item = self.get_current_item()
        if not item: return

        if item["type"] == "action" and item["key"] == "Keybindings...":
            editor.active_pane = 'keybinding_settings'
            return

        if item["type"] == "setting" and (
                isinstance(item["value"], str)
                or (isinstance(item["value"], int)
                    and not isinstance(item["value"], bool))):
            # bool は Space のトグルで変更する (Enter編集の対象外)
            self.edit_mode = True
            self.edit_buffer = str(item["value"])

    def handle_edit_input(self, char_code):
        if char_code in (KEY_ENTER, KEY_RETURN):
            return self.apply_edit()
        elif char_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2):
            self.edit_buffer = self.edit_buffer[:-1]
        elif char_code == KEY_ESC:
            self.edit_mode = False
        # Check if it's a printable character
        elif 32 <= char_code <= 126:
            self.edit_buffer += chr(char_code)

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
        setting_dir = get_config_dir()
        setting_file = os.path.join(setting_dir, "setting.json")

        # DEFAULT_CONFIGと比較し、変更された項目のみ保存
        user_config = {}
        for key, value in self.config.items():
            if key in DEFAULT_CONFIG and DEFAULT_CONFIG[key] != value:
                user_config[key] = value
            elif key not in DEFAULT_CONFIG:
                 user_config[key] = value

        try:
            os.makedirs(setting_dir, exist_ok=True)
            tmp_file = f"{setting_file}.{os.getpid()}.tmp"
            with open(tmp_file, 'w', encoding='utf-8') as f:
                json.dump(user_config, f, indent=4, ensure_ascii=False)
            os.replace(tmp_file, setting_file)
            return "Settings saved to setting.json"
        except OSError as e:
            return f"Error saving settings: {e}"

    def draw(self, stdscr, height, width, colors):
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
            val_str = str(item['value'])

            if idx == self.selected_index and self.edit_mode:
                val_str = self.edit_buffer + "_"

            display_str = f"{prefix}{key_str}{val_str}".ljust(width)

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

    def refresh_list(self):
        try:
            items = os.listdir(self.current_path)
            
            # --- フィルタリング ---
            if not self.show_hidden:
                items = [f for f in items if not f.startswith('.')]
            if self.search_query:
                try:
                    # 簡易的なワイルドカードをサポート
                    query_re = re.compile(self.search_query.replace('*', '.*'), re.IGNORECASE)
                    items = [f for f in items if query_re.search(f)]
                except re.error:
                    # 無効な正規表現の場合は検索しない
                    pass

            # --- ファイル情報取得 ---
            file_details = []
            for item in items:
                try:
                    path = os.path.join(self.current_path, item)
                    stat = os.stat(path)
                    is_dir = os.path.isdir(path)
                    file_details.append({
                        "name": item,
                        "is_dir": is_dir,
                        "mtime": stat.st_mtime,
                        "size": stat.st_size
                    })
                except OSError:
                    continue # アクセス権がないファイルなどはスキップ

            # --- ソート ---
            is_reverse = (self.sort_order == "desc")

            # ソートキーを選択
            if self.sort_by == "name":
                sort_key_func = lambda f: f["name"].lower()
            elif self.sort_by == "mtime":
                sort_key_func = lambda f: f["mtime"]
            elif self.sort_by == "size":
                sort_key_func = lambda f: f["size"] if not f["is_dir"] else -1 # ディレクトリはサイズでソートされないように
            else:
                sort_key_func = lambda f: f["name"].lower()

            # (is_dir, sort_key)のタプルでソート。not f['is_dir'] はディレクトリでTrue
            sorted_items = sorted(file_details, key=lambda f: (not f['is_dir'], sort_key_func(f)), reverse=is_reverse)


            # self.filesの構造を詳細辞書に変更
            self.files = [{"name": "..", "is_dir": True, "mtime": 0, "size": 0}] + sorted_items
            # ヘッダー表示用の件数は描画のたびに数え直さずここでキャッシュ
            self._dirs_count = sum(1 for f in sorted_items if f["is_dir"])
            self._files_count = len(sorted_items) - self._dirs_count

            if self.selected_index >= len(self.files):
                self.selected_index = max(0, len(self.files) - 1)

        except OSError:
            self.files = [{"name": "..", "is_dir": True, "mtime": 0, "size": 0}]
            self._dirs_count = 0
            self._files_count = 0

    def navigate(self, delta):
        self.selected_index += delta
        if self.selected_index < 0: self.selected_index = 0
        if self.selected_index >= len(self.files): self.selected_index = len(self.files) - 1

    def enter(self):
        if not self.files: return None
        
        selected_item = self.files[self.selected_index]
        selected_name = selected_item["name"]
        target = os.path.abspath(os.path.join(self.current_path, selected_name))
        
        if selected_item["is_dir"]:
            self.current_path = target
            self.search_query = "" # ディレクトリ移動時に検索をリセット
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

        if not self.editor._prompt_for_confirmation(f"Delete '{name}'? (y/n)"):
             return "Deletion cancelled."

        target_path = os.path.join(self.current_path, name)
        try:
            if item["is_dir"]:
                shutil.rmtree(target_path)
            else:
                os.remove(target_path)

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
            for tab in self.editor.tabs:
                if tab.filename and os.path.abspath(tab.filename) == os.path.abspath(old_path):
                    tab.filename = new_path
            # Try to re-select the renamed item
            for i, f in enumerate(self.files):
                if f["name"] == new_name:
                    self.selected_index = i
                    break
            return f"Renamed to '{new_name}'."
        except OSError as e:
            return f"Error: {e}"

    def draw(self, stdscr, y, x, h, w, colors):
        # --- 1. ヘッダー情報の準備 ---
        path_str = self.current_path
        if len(path_str) > w - 4:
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

            # 上部ヘッダー
            stdscr.addstr(y, x, header_l.ljust(w), colors["header"] | curses.A_BOLD)
            stdscr.addstr(y, x + w - len(header_r) - 1, header_r, colors["header"] | curses.A_BOLD)

            # 検索情報と区切り線
            stdscr.addstr(y + 1, x, ("─" * (w-1))[:w-1], colors["ui_border"])
            if search_info:
                stdscr.addstr(y + 1, x + 2, search_info, colors["header"])

        except curses.error: pass

        # --- 3. ファイルリストの描画 ---
        list_h = h - 4 # Header, separator, footer
        list_start_y = y + 2
        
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
            name_col = f" {icon} {f_name}"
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
        try:
            footer_y = y + h - 1
            stdscr.addstr(footer_y, x, "─" * (w-1), colors["ui_border"])
            help_text = " [a/d/r]File [s/o]Sort [h]Hid [i]Info [/]Srch [Ent]Open "
            stdscr.addstr(footer_y, x + 2, help_text[:w-3], colors["header"])
        except curses.error: pass


class Terminal:
    def __init__(self, height):
        self.master_fd = None
        self.slave_fd = None
        self.pid = None
        self.lines = []
        self.height = height
        self.scroll_offset = 0
        self.buffer_limit = 1000
        self._decoder = None
        self._pending_ansi = ""
        
        if HAS_PTY:
            self.start_shell()
        else:
            self.lines = ["Terminal not supported on this OS (requires pty)."]

    def start_shell(self):
        env = os.environ.copy()
        env["TERM"] = "dumb"
        
        self.pid, self.master_fd = pty.fork()
        if self.pid == 0:
            shell = env.get("SHELL", "/bin/sh")
            try:
                os.execvpe(shell, [shell], env)
            except:
                sys.exit(1)
        else:
            os.set_blocking(self.master_fd, False)

    def write_input(self, data):
        if self.master_fd:
            try:
                os.write(self.master_fd, data.encode('utf-8'))
            except OSError:
                pass

    def read_output(self):
        if not self.master_fd: return False
        try:
            chunks = []
            # 溜まっている分をまとめて読む (1KBずつだと大量出力時に
            # フレームを何度も消費して切替や入力が遅れる)
            for _ in range(64):
                r, _, _ = select.select([self.master_fd], [], [], 0)
                if self.master_fd not in r:
                    break
                data = os.read(self.master_fd, 65536)
                if not data:
                    break
                chunks.append(data)
                if len(data) < 65536:
                    break
            if chunks:
                if getattr(self, '_decoder', None) is None:
                    import codecs
                    self._decoder = codecs.getincrementaldecoder(
                        'utf-8')(errors='replace')
                text = self._decoder.decode(b"".join(chunks))
                # iSH環境で発生するNULL文字(\x00)を除去
                text = text.replace('\0', '')
                text = getattr(self, '_pending_ansi', '') + text
                self._pending_ansi = ""
                esc = text.rfind('\x1b')
                if esc != -1 and not any(
                        c.isalpha() or c == '~' for c in text[esc + 1:]):
                    self._pending_ansi = text[esc:]
                    text = text[:esc]
                text = strip_ansi(text)
                if not text:
                    return True
                
                new_lines = text.replace('\r\n', '\n').split('\n')
                
                if self.lines:
                    self.lines[-1] += new_lines[0]
                else:
                    self.lines.append(new_lines[0])
                
                self.lines.extend(new_lines[1:])
                
                self.lines = [l[-10000:] if len(l) > 10000 else l
                              for l in self.lines]
                if len(self.lines) > self.buffer_limit:
                    self.lines = self.lines[-self.buffer_limit:]
                
                return True
        except OSError:
            pass
        return False

    def draw(self, stdscr, y, x, h, w, colors):
        try:
            stdscr.addstr(y, x, "─" * w, colors["ui_border"])
            title = " Terminal "
            stdscr.addstr(y, x + 2, title, colors["header"])
        except curses.error: pass
        
        content_h = h - 1
        content_y = y + 1
        
        total_lines = len(self.lines)
        end_idx = total_lines - self.scroll_offset
        start_idx = max(0, end_idx - content_h)
        
        display_lines = self.lines[start_idx:end_idx]
        
        for i, line in enumerate(display_lines):
            draw_line_y = content_y + i
            if draw_line_y >= y + h: break
            try:
                stdscr.addstr(draw_line_y, x, " " * w, colors["bg"])
                stdscr.addstr(draw_line_y, x, line[:w], colors["bg"])
            except curses.error: pass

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
        self.newline = "\n"
        self.final_newline = False
        # 検索状態はタブ単位 (別タブを置換で壊さない)
        self.search_mode = False
        self.search_query = ""
        self.replace_query = ""
        self.search_results = []
        self.active_search_idx = -1
        self.search_input_focused = "search"
        self.search_regex = True # 正規表現検索 (検索UIでCtrl+R切替、タブ単位)
        self.search_case_sensitive = False # 大文字小文字を区別 (Ctrl+S切替、タブ単位)
        self.search_whole_word = False # 単語単位検索 (Ctrl+W切替、タブ単位)
        self.search_truncated = False # 上限・タイムアウトで部分結果か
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
        self.status_message = ""
        self.status_expire_time = None
        self._pending_update_version = None # アップデート通知待ちの新バージョン
        self._upgrade_running = False # :upgrade 実行中か
        self._pending_upgrade_result = None # :upgrade 完了通知待ち (成功か, 文)

        # プラグインをロードして、カスタム設定とシンタックスを登録
        self.load_plugins()

        # ユーザー設定をロード（プラグイン設定を上書き可能）
        user_config, config_error = load_config()
        plugin_defaults = {k: v for k, v in self.config.items()
                           if k not in DEFAULT_CONFIG}
        plugin_templates = dict(self.config.get("templates", {}) or {})
        self.config = sanitize_config(user_config, DEFAULT_CONFIG)
        for k, v in plugin_defaults.items():
            self.config.setdefault(k, v)
        merged_templates = dict(plugin_templates)
        merged_templates.update(self.config.get("templates", {}) or {})
        if merged_templates:
            self.config["templates"] = merged_templates

        # AI API設定をロード
        self.ai_api_config, ai_api_error = load_ai_api_config()

        # アップデート確認 (バックグラウンド、UIをブロックしない)
        self._start_update_check()

        self.vim_mode = self.config.get("vim_mode", False)
        self.vim_state = 'normal' if self.vim_mode else 'insert'
        self.vim_last_key = None
        self.vim_clipboard_type = 'char' # 'char' or 'line'

        self.git_branch = self._get_git_branch()

        # タブ管理の初期化
        self.tabs = []
        self.active_tab_idx = 0
        
        # 最初のタブを作成
        initial_lines, load_err, nl, final_nl = self.load_file_detailed(filename)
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
        self._update_tab_git_status(first_tab)
        self.tabs.append(first_tab)
        
        # 最初のタブの履歴初期化
        self.save_history(init=True)

        # --- セッション復元 / 最近開いたファイル / 自動保存 ---
        self._session_path = os.path.join(get_config_dir(), "session.json")
        self._recent_path = os.path.join(get_config_dir(), "recent.json")
        self._search_history_path = os.path.join(get_config_dir(), "search_history.json")
        self._search_history = load_search_history(self._search_history_path)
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
            add_recent_file(self._recent_path, filename)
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
        
        self.explorer = FileExplorer(self, ".")
        self.terminal = Terminal(self.terminal_height)
        self.plugin_manager = PluginManager(get_config_dir())
        self.macro_manager = MacroManager(self)
        self.settings_manager = SettingsManager(self.config)
        self.keybinding_settings_manager = KeybindingSettingsManager(self)
        
        self.clipboard = []
        
        # 予測変換・スニペット・検索の状態はタブ単位 (EditorTab 参照)。
        # Editor 側の同名属性はプロパティで現在タブへ委譲する。

        self.height, self.width = stdscr.getmaxyx()
        
        self.should_exit = False
        self.start_time = start_time
        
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
            'dup': lambda: self.duplicate_current_line(1),
            'moveup': lambda: self.move_current_line(-1),
            'movedown': lambda: self.move_current_line(1),
            'snippet': self._command_snippet,
            'pin': self._command_pin,
            'tabmove': self._command_tabmove,
            'moveleft': lambda: self._move_current_tab(self.active_tab_idx - 1),
            'moveright': lambda: self._move_current_tab(self.active_tab_idx + 1),
            'minimap': self._command_minimap,
            'blame': self._command_blame,
            'upgrade': self._command_upgrade,
            'grep': self._command_grep,
            'replaceall': self._command_replaceall,
            'restore': self._command_restore,
            'openall': self._command_openall,
            'tetris': self._command_tetris
        }

        self.init_colors()

        # Check for Nerd Font support after colors are initialized
        self._check_nerd_font_support()

        if config_error:
            self.set_status(config_error, timeout=5)
        elif load_err:
            self.set_status(load_err, timeout=5)
        elif ai_api_error:
            self.set_status(ai_api_error, timeout=5)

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

    def new_tab(self):
        """Open a new empty tab and switch to it"""
        # 新規タブを開くのは「前回セッションは復元しない」意思表示とみなす
        self._session_restore_pending = False
        new_tab = EditorTab(Buffer([""]), None, None, None)
        self._update_tab_git_status(new_tab)
        self.tabs.append(new_tab)
        self._activate_tab(len(self.tabs) - 1)
        self.save_history(init=True)
        self.run_interactive_start_screen()

    def close_current_tab(self):
        """Close current tab. Returns True if exited editor, False if more tabs remain, None if cancelled"""
        if getattr(self.current_tab, "pinned", False):
            if not self._prompt_for_confirmation("Pinned tab. Close anyway? (y/n)"):
                self.set_status("Cancelled.", timeout=2)
                return None
        if self.modified:
            self.status_message = "Close tab: Save changes? (y/n/Esc)"
            self.draw_ui()
            while True:
                try: ch = self.stdscr.getch()
                except: ch = -1
                if ch in (ord('y'), ord('Y')):
                    if not self.save_file():
                        self.status_message = "Save failed. Tab kept open."
                        return None
                    break
                elif ch in (ord('n'), ord('N')):
                    break
                elif ch == 27 or ch == CTRL_C:
                    self.status_message = "Cancelled."
                    return None
        
        self._session_restore_pending = False
        self.tabs.pop(self.active_tab_idx)
        if not self.tabs:
            return True # No tabs left, exit

        if self.active_tab_idx >= len(self.tabs):
            self.active_tab_idx = len(self.tabs) - 1
        # 閉じた後に表示されるタブの補完/スニペット選択は失効させる
        self._clear_suggestions()
        self._clear_snippet_selection()
        return False

    def next_tab(self, *args):
        if not self.tabs: return
        self._activate_tab((self.active_tab_idx + 1) % len(self.tabs))

    def prev_tab(self, *args):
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
        lines, err, _nl, _final = self.load_file_detailed(filename)
        return lines, err

    def load_file_detailed(self, filename):
        """(lines, error, newline, final_newline) を返す。

        存在しないファイルは新規作成としてエラーなし。FIFO/デバイス/
        ディレクトリ等の通常ファイル以外はハング回避のためエラーにする。
        """
        if not filename:
            return [""], None, "\n", False
        try:
            st = os.stat(filename)
        except FileNotFoundError:
            return [""], None, "\n", False
        except OSError as e:
            return [""], f"Error loading file: {e}", "\n", False
        if not stat.S_ISREG(st.st_mode):
            return [""], f"Not a regular file: {filename}", "\n", False
        try:
            with open(filename, 'r', encoding='utf-8', newline='') as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            return [""], f"Error loading file: {e}", "\n", False
        lines, newline, final_newline = split_content(text)
        return lines, None, newline, final_newline
    
    def load_plugins(self):
        plugin_dir = os.path.join(get_config_dir(), "plugins")
        if not os.path.exists(plugin_dir):
            try: 
                os.makedirs(plugin_dir, exist_ok=True)
            except OSError as e:
                pass 
                return

        plugin_files = glob.glob(os.path.join(plugin_dir, "*.py"))
        loaded_count = 0
        
        for file_path in plugin_files:
            try:
                base = os.path.basename(file_path)
                if base.startswith("_"): continue
                module_name = base[:-3]
                spec = importlib.util.spec_from_file_location(module_name, file_path)
                if spec and spec.loader:
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    if hasattr(module, 'init'):
                        module.init(self)
                        loaded_count += 1
            except Exception as e:
                self.set_status(f"Plugin load error ({os.path.basename(file_path)}): {e}", timeout=5)

        if loaded_count > 0:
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

    def reload_config(self):
        """設定を再読み込みして、関連コンポーネントを更新する"""
        new_config, load_error = load_config()
        if load_error:
            self.set_status(f"Reload Error: {load_error}", timeout=5)
            return

        plugin_defaults = {k: v for k, v in self.config.items()
                           if k not in DEFAULT_CONFIG}
        previous_session_mode = session_restore_mode(
            self.config.get("session_restore", True))
        self.config = sanitize_config(new_config, DEFAULT_CONFIG)
        for k, v in plugin_defaults.items():
            self.config.setdefault(k, v)
        self._apply_config_side_effects(
            previous_session_mode=previous_session_mode)

        # Update components
        self.init_colors() # Recalculate color pairs

        # Refresh settings manager's view of the config
        self.settings_manager = SettingsManager(self.config)
        self.keybinding_settings_manager.config = self.config
        self.keybinding_settings_manager.refresh_list()

        self.set_status("Configuration reloaded.", timeout=3)
        self.redraw_screen()

    def bind_key(self, key_code, func):
        self.plugin_key_bindings[key_code] = func

    def register_syntax_rule(self, lang_name, rule_dict):
        """プラグインから新しいシンタックスルールを登録する"""
        if lang_name and isinstance(rule_dict, dict) and "extensions" in rule_dict:
            self.syntax_rules[lang_name] = rule_dict
            self.set_status(f"Syntax for '{lang_name}' registered.", timeout=2)
        else:
            self.set_status(f"Invalid syntax rule for '{lang_name}'.", timeout=4)

    def register_config(self, key, default_value):
        """プラグインから新しい設定項目とデフォルト値を登録する"""
        if key not in self.config:
            self.config[key] = default_value

    # ==========================================
    # --- Plugin API ---
    # ==========================================
    def register_build_command(self, extension, command):
        """プラグインから新しいビルドコマンドを登録する"""
        if extension.startswith('.') and command:
            self.build_commands[extension] = command
            self.set_status(f"Build command for '{extension}' registered.", timeout=2)
        else:
            self.set_status(f"Invalid build command for '{extension}'.", timeout=4)

    def register_template(self, language, template_string):
        """プラグインから新しいテンプレートを登録する"""
        if language and isinstance(template_string, str):
            self.config.setdefault('templates', {})[language] = template_string
            self.set_status(f"Template for '{language}' registered.", timeout=2)
        else:
            self.set_status(f"Invalid template for '{language}'.", timeout=4)
            
    def _update_and_save_user_config(self, updates):
        """Updates and saves specific keys to setting.json"""
        setting_dir = get_config_dir()
        setting_file = os.path.join(setting_dir, "setting.json")
        user_config = {}

        if os.path.exists(setting_file):
            try:
                with open(setting_file, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                if not isinstance(loaded, dict):
                    # 壊れた設定ファイルを上書きして他項目を消さない
                    return False
                user_config = loaded
            except (json.JSONDecodeError, OSError):
                return False

        user_config.update(updates)

        try:
            os.makedirs(setting_dir, exist_ok=True)
            tmp_file = f"{setting_file}.{os.getpid()}.tmp"
            with open(tmp_file, 'w', encoding='utf-8') as f:
                json.dump(user_config, f, indent=4, ensure_ascii=False)
            os.replace(tmp_file, setting_file)
            return True
        except OSError:
            return False

    def _install_nerd_font(self):
        """Downloads and installs Hack Nerd Font for the current user."""
        font_url = "https://github.com/ryanoasis/nerd-fonts/raw/master/patched-fonts/Hack/Regular/HackNerdFont-Regular.ttf"
        font_filename = "HackNerdFont-Regular.ttf"
        system = platform.system()
        font_dir = ""

        if system == "Linux":
            font_dir = os.path.join(os.path.expanduser("~"), ".local", "share", "fonts")
        elif system == "Darwin": # macOS
            font_dir = os.path.join(os.path.expanduser("~"), "Library", "Fonts")
        else:
            self._draw_message("Automatic font installation not supported on this OS.", 5)
            return

        os.makedirs(font_dir, exist_ok=True)
        font_path = os.path.join(font_dir, font_filename)

        self._draw_message(f"Downloading {font_filename}...", delay_seconds=1)
        try:
            with urllib.request.urlopen(font_url) as response, open(font_path, 'wb') as out_file:
                shutil.copyfileobj(response, out_file)
            
            if system == "Linux":
                self._draw_message("Updating font cache...", delay_seconds=1)
                try:
                    subprocess.run(['fc-cache', '-f', '-v'], check=True, capture_output=True)
                except (subprocess.CalledProcessError, FileNotFoundError):
                    self._draw_message("fc-cache failed. Please run it manually.", 5)
            
            self._draw_message("Font installed! Please set it in your terminal settings.", 5)
        except Exception as e:
            self._draw_message(f"Error installing font: {e}", 5)

    def _draw_message(self, message, delay_seconds=0):
        """Helper to draw a centered message and wait."""
        self.stdscr.clear()
        y = self.height // 2
        x = self.width // 2 - len(message) // 2
        try:
            # Use color pair 3 (linenum_text) for visibility
            self.safe_addstr(y, x, message, curses.color_pair(3))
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
        
        updates_to_save = {"nerd_font_check_done": True}

        if use_nerd_font:
            self.config["explorer_icon_theme"] = "nerd_font"
            updates_to_save["explorer_icon_theme"] = "nerd_font"
        else:
            install_font = self._prompt_for_confirmation("Download and install Hack Nerd Font? (y/n)")
            if install_font:
                self._install_nerd_font()
                self.config["explorer_icon_theme"] = "nerd_font"
                updates_to_save["explorer_icon_theme"] = "nerd_font"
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
        if not self.current_syntax_rules:
            return None

        pattern_str = self.current_syntax_rules.get("symbol_pattern")
        if not pattern_str:
            return None

        try:
            pattern = re.compile(pattern_str)
        except re.error:
            return None

        # カーソル行から上に向かってスキャン
        for i in range(self.cursor_y, -1, -1):
            line = self.buffer.lines[i]
            match = pattern.search(line)
            if match:
                # 複数のキャプチャグループがある場合を考慮し、最後のものを優先
                return match.groups()[-1]
        
        return None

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

    def _prompt_for_input(self, prompt_msg, default_text="", completer=None):
        """Draws a prompt on the status bar and waits for user text input.

        completer(buffer, state, reverse) -> (buffer, hint, state) を渡すと
        Tab (Shift+Tab で逆順) 補完が効く。hint は入力欄の右に表示される。
        """
        buffer = default_text
        cursor_char = "_"
        completion_state = None
        completion_hint = ""

        while True:
            display = f"{prompt_msg}{buffer}{cursor_char}"
            if completion_hint:
                display += f"  {completion_hint}"
            self.set_status(display, timeout=None)
            self.draw_ui()
            self.stdscr.refresh()

            try:
                key_in = self.stdscr.get_wch()
            except (curses.error, KeyboardInterrupt):
                continue

            key_code = -1
            char_input = None

            if isinstance(key_in, int):
                key_code = key_in
            elif isinstance(key_in, str) and len(key_in) == 1:
                code = ord(key_in)
                if code < 32 or code == 127: key_code = code
                else: char_input = key_in

            if key_code in (KEY_ENTER, KEY_RETURN):
                self.set_status("")
                return buffer
            elif key_code == KEY_ESC or key_code == CTRL_C:
                self.set_status("")
                return None # Cancelled
            elif completer is not None and key_code in (
                    KEY_TAB, getattr(curses, "KEY_BTAB", -999)):
                buffer, completion_hint, completion_state = completer(
                    buffer, completion_state,
                    reverse=(key_code != KEY_TAB))
            elif key_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2):
                buffer = buffer[:-1]
                completion_state = None
                completion_hint = ""
            elif char_input:
                buffer += char_input
                completion_state = None
                completion_hint = ""

    def _prompt_for_confirmation(self, prompt_msg):
        """Displays a confirmation prompt and waits for 'y' or 'n'."""
        self.set_status(prompt_msg, timeout=None)
        self.draw_ui()
        self.stdscr.refresh()

        while True:
            try:
                ch = self.stdscr.getch()
                if ch in (ord('y'), ord('Y')):
                    self.set_status("")
                    return True
                elif ch in (ord('n'), ord('N'), KEY_ESC, CTRL_C):
                    self.set_status("")
                    return False
            except (curses.error, KeyboardInterrupt):
                self.set_status("")
                return False

    def _get_git_branch(self):
        """現在のGitブランチ名を取得する"""
        try:
            result = subprocess.run(
                ['git', 'rev-parse', '--abbrev-ref', 'HEAD'],
                capture_output=True, text=True, check=True, cwd=os.getcwd()
            )
            return result.stdout.strip()
        except (subprocess.CalledProcessError, FileNotFoundError):
            return None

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
        if self.filename and self.git_branch and os.path.exists(self.filename):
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

    def show_diff(self):
        """Show the git diff for the current file in a new tab."""
        diff_lines = self._get_diff()

        diff_tab_name = f"diff://{os.path.basename(self.filename) if self.filename else 'untitled'}"

        # Check if a diff tab for this file already exists
        for i, tab in enumerate(self.tabs):
            if tab.filename == diff_tab_name:
                self._activate_tab(i)
                # Optionally refresh content
                tab.buffer = Buffer(diff_lines)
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
        content = "\n".join(self.buffer.lines)
        table_lines = format_csv_to_table(content)
        
        csv_tab_name = f"csv://{os.path.basename(self.filename) if self.filename else 'untitled'}"
        
        # すでにプレビュータブが開いているか確認
        for i, tab in enumerate(self.tabs):
            if tab.filename == csv_tab_name:
                self._activate_tab(i)
                tab.buffer = Buffer(table_lines)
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
        """Get the git status for a specific file."""
        if not filepath or not self.git_branch:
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
            self.git_branch = None
            return None
        except subprocess.CalledProcessError:
            return 'A'

    def _update_tab_git_status(self, tab):
        """Update the git status for a specific tab."""
        if self.git_branch:
            tab.git_status = self._get_git_file_status(tab.filename)
        else:
            tab.git_status = None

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

            # Reset sequence if another key is pressed
            self.vim_last_key = None

            if char_input == 'h':
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y, self.cursor_x - 1, update_desired_x=True)
            elif char_input == 'j':
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y + 1, self.desired_x)
            elif char_input == 'k':
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y - 1, self.desired_x)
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
            self.set_status(f"Show Details: {self.explorer.show_details}", timeout=2)
        elif cmd_key == ord('A'):
            # 選択中のディレクトリ内 (ファイル選択時は表示中) を全部タブで開く
            target = self.explorer.current_path
            if self.explorer.files:
                item = self.explorer.files[self.explorer.selected_index]
                if item["is_dir"] and item["name"] != "..":
                    target = os.path.join(target, item["name"])
            if self._open_all_in_directory(target):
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
        if not query:
            return False
        _pattern, error = compile_search_pattern(
            query, bool(regex), case_sensitive=bool(case_sensitive),
            whole_word=bool(whole_word))
        if error:
            return False
        self._search_history = add_search_history(
            self._search_history_path, query)
        return True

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
                self.set_status("No matches.", timeout=2)
                return
            tab.active_search_idx = nearest_match_index(
                results, self.cursor_y, self.cursor_x,
                direction=direction, strict=True)
        elif not tab.search_results:
            self.set_status("No matches.", timeout=2)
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
        書き換えることはない。
        """
        if not self._search_history:
            self.set_status("No search history.", timeout=2)
            return
        if self._search_history_idx is None:
            if direction > 0:
                return
            self._search_history_draft = self.search_query
            self._search_history_idx = 0
        else:
            self._search_history_idx -= direction
            if self._search_history_idx < 0:
                # 最新より新しい側へ戻ったら入力中だったクエリを復元
                self._search_history_idx = None
                self.search_query = self._search_history_draft
                self._live_research()
                return
            if self._search_history_idx >= len(self._search_history):
                self._search_history_idx = len(self._search_history) - 1
        self.search_query = self._search_history[self._search_history_idx]
        self._live_research()

    def _close_search(self):
        """検索UIを閉じる。履歴に記録し、設定次第でハイライトを残す。"""
        self._record_search_history()
        self.search_mode = False
        self.current_tab.search_jumped = False
        if not self.config.get("keep_search_highlight", False):
            self._clear_search_results()

    def _process_search_input(self, key_code, char_input):
        """Handles key presses when the search UI is active.

        Enter/Ctrl+N: 次のマッチ、Ctrl+P: 前のマッチ（回り込み）。
        ↑/↓: 検索履歴。Tab: 検索/置換フィールド切替。
        Ctrl+R: 正規表現、Ctrl+S: 大文字小文字区別、Ctrl+W: 単語単位。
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
        elif key_code == CTRL_A: # Ctrl+A for Replace All (確認付き)
            self._replace_all()
        elif key_code == KEY_TAB:
            self.search_input_focused = "replace" if self.search_input_focused == "search" else "search"
        elif key_code == KEY_ESC:
            self._close_search()
            self.set_status("Search closed.", timeout=2)
        elif key_code == curses.KEY_UP and self.search_input_focused == "search":
            self._search_history_move(-1)
        elif key_code == curses.KEY_DOWN and self.search_input_focused == "search":
            self._search_history_move(1)
        elif char_input:
            self._search_history_idx = None
            if self.search_input_focused == "search":
                self.search_query += char_input
                self._live_research() # Live search
            else: # "replace"
                self.replace_query += char_input
        elif key_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2):
            self._search_history_idx = None
            if self.search_input_focused == "search":
                if self.search_query:
                    self.search_query = self.search_query[:-1]
                    self._live_research() # Live search
            else: # "replace"
                if self.replace_query:
                    self.replace_query = self.replace_query[:-1]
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
            self.set_status("No matches to replace.", timeout=2)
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
            self.set_status("No matches to replace.", timeout=2)
            return
        if truncated:
            self.set_status(
                f"Too many matches (over {REPLACE_ALL_MATCH_LIMIT}) or "
                "search timed out; replace-all aborted. "
                "Narrow the query.", timeout=5)
            return
        oy, ox = tab.search_origin or (self.cursor_y, self.cursor_x)
        tab.active_search_idx = nearest_match_index(results, oy, ox)
        self._invalidate_transient_state()
        if not self._prompt_for_confirmation(
                f"Replace all {len(results)} matches? (y/n)"):
            self.set_status("Replace all cancelled.", timeout=2)
            return

        pattern, error = self._search_pattern()
        if error:
            self.set_status(f"Regex Error: {error}", timeout=4)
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
        """Creates or overwrites the setting.json file with default values."""
        setting_dir = get_config_dir()
        setting_file = os.path.join(setting_dir, "setting.json")

        if os.path.exists(setting_file):
            if not self._prompt_for_confirmation("setting.json already exists. Overwrite? (y/n)"):
                self.set_status("Operation cancelled.", timeout=3)
                return

        try:
            with open(setting_file, 'w', encoding='utf-8') as f:
                json.dump(DEFAULT_CONFIG, f, indent=4, ensure_ascii=False)
            self.set_status("Default setting.json created successfully.", timeout=3)
        except OSError as e:
            self.set_status(f"Error creating file: {e}", timeout=5)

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
                ch = self.stdscr.getch()
            except (curses.error, KeyboardInterrupt):
                ch = -1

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
            self.config = sanitize_config(merged, DEFAULT_CONFIG)
            for k, v in plugin_values.items():
                self.config.setdefault(k, v)
            self._apply_config_side_effects()
            self.init_colors()

            # ユーザーの設定ファイルに保存 (デフォルトとの差分のみ)
            setting_dir = get_config_dir()
            setting_file = os.path.join(setting_dir, "setting.json")
            os.makedirs(setting_dir, exist_ok=True)
            user_config = {}
            for key, value in self.config.items():
                if key in DEFAULT_CONFIG and DEFAULT_CONFIG[key] != value:
                    user_config[key] = value
                elif key not in DEFAULT_CONFIG:
                    user_config[key] = value
            with open(setting_file, 'w', encoding='utf-8') as f:
                json.dump(user_config, f, indent=4, ensure_ascii=False)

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
                ch = self.stdscr.getch()
            except (curses.error, KeyboardInterrupt):
                ch = -1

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

    def insert_text(self, text):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        self._invalidate_transient_state()
        self.save_history()
        lines_to_insert = text.split('\n')
        current_line = self.buffer.lines[self.cursor_y]
        prefix = current_line[:self.cursor_x]
        suffix = current_line[self.cursor_x:]
        if len(lines_to_insert) == 1:
            self.buffer.lines[self.cursor_y] = prefix + lines_to_insert[0] + suffix
            self.move_cursor(self.cursor_y, self.cursor_x + len(lines_to_insert[0]))
        else:
            self.buffer.lines[self.cursor_y] = prefix + lines_to_insert[0]
            for i in range(1, len(lines_to_insert) - 1):
                self.buffer.lines.insert(self.cursor_y + i, lines_to_insert[i])
            self.buffer.lines.insert(self.cursor_y + len(lines_to_insert) - 1, lines_to_insert[-1] + suffix)
            new_y = self.cursor_y + len(lines_to_insert) - 1
            new_x = len(lines_to_insert[-1])
            self.move_cursor(new_y, new_x)
        self.modified = True

    def save_history(self, init=False):
        """編集直前に呼ぶ。init=True は履歴リセット+保存済み状態の記録。"""
        tab = self.current_tab
        if init:
            tab.history_obj = UndoHistory(self.config.get("history_limit", 50))
            tab.saved_lines = list(self.buffer.lines)
            return
        # 編集を始めたら「前回セッションは復元しない」ことが決まったと
        # みなし、セッション保存のガードを解除する
        self._session_restore_pending = False
        tab.history_obj.limit = self.config.get("history_limit", 50)
        tab.history_obj.record(self.buffer.lines, self.cursor_y, self.cursor_x)
        self.modified = True

    def _apply_snapshot(self, snapshot):
        lines, y, x = snapshot
        # undo/redo 後はタブストップ位置が合わないので失効させる
        self._invalidate_transient_state()
        self.buffer.set_content(lines)
        self.move_cursor(y, x, update_desired_x=True, check_bounds=True)
        self.scroll_offset = max(0, min(self.scroll_offset, max(0, len(self.buffer) - 1)))
        if self.cursor_y < self.scroll_offset:
            self.scroll_offset = self.cursor_y
        # 保存済み内容と一致するかで未保存マークを決める
        self.modified = list(self.buffer.lines) != list(self.current_tab.saved_lines)
        self.mark_pos = None
        self.search_results = []
        self.active_search_idx = -1

    def undo(self):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        snapshot = self.current_tab.history_obj.undo(
            self.buffer.lines, self.cursor_y, self.cursor_x)
        if snapshot is None:
            self.status_message = "Nothing to undo."
        else:
            self._apply_snapshot(snapshot)
            self.status_message = "Undo."

    def redo(self):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        snapshot = self.current_tab.history_obj.redo(
            self.buffer.lines, self.cursor_y, self.cursor_x)
        if snapshot is None:
            self.status_message = "Nothing to redo."
        else:
            self._apply_snapshot(snapshot)
            self.status_message = "Redo."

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
                ch = self.stdscr.getch()
            except KeyboardInterrupt:
                break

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
                recent = load_recent_files(self._recent_path)[:5]
                idx = ch - ord('1')
                if idx < len(recent):
                    self._command_open(recent[idx])
                # 最近開いたファイルを選ぶ/空バッファへ進むのは
                # 「セッションは復元しない」決定とみなす
                self._session_restore_pending = False
                break
            elif ch != -1:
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
                ch = self.stdscr.getch()
            except curses.error:
                ch = -1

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

    def show_start_screen(self, duration_ms=None, interactive=False):
        self.stdscr.clear()
        self.draw_tab_bar()
        # Pair 3 is CYAN (Text)
        logo_attr = curses.color_pair(3) | curses.A_BOLD
        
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
        my = self.height // 2 - 6
        mx = self.width // 2 
        start_x_offset = 28

        for i, l in enumerate(logo):
            if my + i < self.height - 2:
                self.safe_addstr(my + i, max(0, mx - start_x_offset), l.rstrip(), logo_attr)
                
        self.safe_addstr(my + len(logo) + 1, max(0, mx - 12), f"CAFFEE Editor v{VERSION}", logo_attr)

        if self.config.get("show_startup_time") and self.start_time:
            elapsed = time.time() - self.start_time
            startup_msg = f"Startup time: {elapsed:.3f} seconds"
            self.safe_addstr(my + len(logo) + 2, max(0, mx - len(startup_msg)//2), startup_msg, logo_attr)
        
        # --- インタラクティブモードの場合の表示 ---
        if interactive:
            menu_y = my + len(logo) + 4
            menu_text = "[^F] File Explorer [^S] Settings [^P] Plugins"
            if self._has_restorable_session():
                menu_text += " [^R] Restore Session"
            menu_text += " [Any Key] Empty Buffer"
            self.safe_addstr(menu_y, max(0, mx - len(menu_text)//2), menu_text, curses.color_pair(3))
            if getattr(self, "status_message", ""):
                msg = self.status_message
                self.safe_addstr(menu_y + 1, max(0, mx - len(msg)//2), msg,
                                 curses.color_pair(3) | curses.A_BOLD)
            recent = load_recent_files(self._recent_path)[:5]
            if recent:
                self.safe_addstr(menu_y + 2, max(0, mx - 30), "Recent files:", curses.color_pair(3) | curses.A_BOLD)
                for i, path in enumerate(recent):
                    label = f"[{i + 1}] {path}"
                    self.safe_addstr(menu_y + 3 + i, max(0, mx - 30),
                                     truncate_to_width(label, 60), curses.color_pair(3))
        
        # --- 通常のメッセージ ---
        elif not duration_ms:
            self.safe_addstr(my + len(logo) + 3, max(0, mx - 15), "Press any key to brew...", curses.A_DIM | curses.color_pair(3))
        
        self.stdscr.refresh()
        
        if duration_ms:
             curses.napms(duration_ms)
        elif not interactive:
             self.stdscr.getch()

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

    def _bottom_reserved(self):
        # ステータス行 + メニュー/検索UI の行数
        if getattr(self, 'tabs', None) and self.search_mode:
            return self.status_height + 2
        return self.status_height + self.menu_height

    def get_edit_rect(self):
        breadcrumb_h = 1 if self.config.get("show_breadcrumb", True) else 0
        y = self.tab_bar_height + self.header_height + breadcrumb_h
        x = 0
        h = self.height - y - self._bottom_reserved()
        w = self.width

        if self.show_terminal:
            term_h = max(0, min(self.terminal_height, h - 5))
            h -= term_h

        if self.show_explorer:
            exp_w = max(0, min(self.explorer_width, w - 20))
            w -= exp_w

        w -= self._minimap_width()

        return y, x, max(1, h), max(1, w)

    def get_explorer_rect(self):
        if not self.show_explorer: return 0,0,0,0
        
        breadcrumb_h = 1 if self.config.get("show_breadcrumb", True) else 0
        y = self.tab_bar_height + self.header_height + breadcrumb_h
        w = max(1, min(self.explorer_width,
                       self.width - 20 - self._minimap_width()))
        x = max(0, self.width - w - self._minimap_width())
        h = self.height - y - self._bottom_reserved()
        if self.show_terminal:
            term_h = max(0, min(self.terminal_height, h - 5))
            h -= term_h

        return y, x, max(1, h), max(1, w)

    def get_terminal_rect(self):
        if not self.show_terminal: return 0,0,0,0
        breadcrumb_h = 1 if self.config.get("show_breadcrumb", True) else 0
        edit_y, _, edit_h, _ = self.get_edit_rect()
        y = edit_y + edit_h
        x = 0
        # ミニマップと重ならないよう右端を空ける
        w = max(1, self.width - self._minimap_width())
        total_h = self.height - self.tab_bar_height - self.header_height - breadcrumb_h - self._bottom_reserved()
        h = max(1, min(self.terminal_height, total_h - 5))
        return y, x, h, w

    def get_edit_height(self):
        _, _, h, _ = self.get_edit_rect()
        return max(1, h)

    def _draw_suggestions(self):
        """Draw the predictive text suggestions box if active."""
        if not self.suggestion_active or not self.suggestions:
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
        
        max_len = max(len(s) for s in self.suggestions)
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
            
            display_str = f" {suggestion.ljust(max_len)} "[:popup_width]
            self.safe_addstr(y, popup_x, display_str, attr | bg_attr)

    def move_cursor(self, y, x, update_desired_x=False, check_bounds=False):
        new_y = max(0, min(y, len(self.buffer) - 1))
        line_len = len(self.buffer[new_y])
        new_x = max(0, min(x, line_len))
        
        if check_bounds:
            if new_x > line_len: new_x = line_len
            if new_y >= len(self.buffer): new_y = max(0, len(self.buffer) - 1)
        
        self.cursor_y = new_y
        self.cursor_x = new_x
        if update_desired_x: self.desired_x = self.cursor_x

        edit_height = self.get_edit_height()
        
        # 縦スクロール調整
        if self.cursor_y < self.scroll_offset:
            self.scroll_offset = self.cursor_y
        elif self.cursor_y >= self.scroll_offset + edit_height:
            self.scroll_offset = self.cursor_y - edit_height + 1

        # 横スクロール調整: 表示幅 (全角=2, タブ=タブストップ) で計算する
        edit_w = self.get_edit_rect()[3]
        linenum_width = max(4, len(str(len(self.buffer)))) + 1
        actual_edit_w = max(1, edit_w - linenum_width)
        tab_width = self.config.get("tab_width", 4)
        if not isinstance(tab_width, int) or tab_width < 1:
            tab_width = 4
        line = self.buffer.lines[self.cursor_y]
        if self.cursor_x < self.col_offset:
            self.col_offset = self.cursor_x
        # カーソルが右端を超える間、左端を1文字ずつ進める
        width = display_width_between(
            line, self.col_offset, self.cursor_x, tab_width,
            max_width=actual_edit_w)
        if width >= actual_edit_w:
            acc = 0
            new_offset = self.cursor_x
            while new_offset > 0 and acc < actual_edit_w:
                new_offset -= 1
                acc += char_display_width(line[new_offset], 0, tab_width)
            self.col_offset = new_offset
            while self.col_offset < self.cursor_x and display_width_between(
                    line, self.col_offset, self.cursor_x, tab_width,
                    max_width=actual_edit_w) >= actual_edit_w:
                self.col_offset += 1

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
                self.clipboard = sys_clip.splitlines()
                if sys_clip.endswith('\n'):
                    self.clipboard.append('')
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

    def perform_copy(self):
        sel = self.get_selection_range()
        if not sel:
            self.status_message = "No selection to copy."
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
        self.status_message = f"Copied {len(lines) if not is_line else len(lines)-1} lines."
        self.mark_pos = None
        self._snippet_selection = False

    def perform_cut(self):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        # 選択範囲自体はカット対象なので mark は残して失効させる
        self._invalidate_transient_state(keep_mark=True)
        self.save_history()
        sel = self.get_selection_range()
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

        if not self.clipboard:
            self.status_message = "Clipboard empty."
            return

        self._invalidate_transient_state()
        self.save_history()
        current_line = self.buffer.lines[self.cursor_y]
        prefix = current_line[:self.cursor_x]
        suffix = current_line[self.cursor_x:]
        
        if len(self.clipboard) == 1:
            new_line = prefix + self.clipboard[0] + suffix
            self.buffer.lines[self.cursor_y] = new_line
            self.move_cursor(self.cursor_y, self.cursor_x + len(self.clipboard[0]), update_desired_x=True)
        else:
            self.buffer.lines[self.cursor_y] = prefix + self.clipboard[0]
            for i in range(1, len(self.clipboard) - 1):
                self.buffer.lines.insert(self.cursor_y + i, self.clipboard[i])
            self.buffer.lines.insert(self.cursor_y + len(self.clipboard) - 1, self.clipboard[-1] + suffix)
            new_y = self.cursor_y + len(self.clipboard) - 1
            new_x = len(self.clipboard[-1])
            self.move_cursor(new_y, new_x, update_desired_x=True)
            
        self.modified = True
        self.set_status("Pasted from system clipboard.", timeout=2)

    def _handle_bracketed_paste(self):
        """ブラケットペーストモードでの入力を処理する"""
        text = ""
        self.stdscr.nodelay(True)
        start_time = time.time()
        while time.time() - start_time < 2.0: # 2秒タイムアウト
            try:
                ch = self.stdscr.get_wch()
                if isinstance(ch, str):
                    text += ch
                    if text.endswith("\x1b[201~"):
                        text = text[:-6]
                        break
                start_time = time.time() # 入力がある間はタイムアウトをリセット
            except curses.error:
                time.sleep(0.01)
        self.stdscr.nodelay(False)
        
        if text:
            if self.current_tab.read_only or self.active_pane != 'editor' or self.search_mode:
                self.set_status("This is a read-only buffer.", timeout=2)
                return
            # 改行コードの正規化
            text = text.replace('\r\n', '\n').replace('\r', '\n')
            self._insert_text_at_cursor(text)

    def _insert_text_at_cursor(self, text):
        """カーソル位置にテキストを挿入する（自動インデントなし）"""
        if not text: return
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        self._invalidate_transient_state()
        self.save_history()
        lines = text.split('\n')
        
        current_line = self.buffer.lines[self.cursor_y]
        prefix = current_line[:self.cursor_x]
        suffix = current_line[self.cursor_x:]
        
        if len(lines) == 1:
            self.buffer.lines[self.cursor_y] = prefix + lines[0] + suffix
            self.move_cursor(self.cursor_y, self.cursor_x + len(lines[0]), update_desired_x=True)
        else:
            self.buffer.lines[self.cursor_y] = prefix + lines[0]
            for i in range(1, len(lines) - 1):
                self.buffer.lines.insert(self.cursor_y + i, lines[i])
            self.buffer.lines.insert(self.cursor_y + len(lines) - 1, lines[-1] + suffix)
            self.move_cursor(self.cursor_y + len(lines) - 1, len(lines[-1]), update_desired_x=True)
            
        self.modified = True
        self.set_status(f"Pasted {len(lines)} lines from terminal.", timeout=2)

    def toggle_comment(self):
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

        self.save_history()
        sel = self.get_selection_range()
        if sel:
            start, end = sel
            start_y, end_y = start[0], end[0]
            # If selection ends at the beginning of a line, don't include that line
            if end[1] == 0 and end_y > start_y:
                end_y -= 1
        else:
            start_y = end_y = self.cursor_y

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
        self.desired_x = self.cursor_x
        self.set_status(("Commented" if any_not_commented else "Uncommented") + " lines.")

    def delete_line(self):
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if not self.buffer.lines: return
        self._invalidate_transient_state()
        self.save_history()
        if len(self.buffer.lines) > 1:
            del self.buffer.lines[self.cursor_y]
            self.move_cursor(self.cursor_y, 0)
        elif self.buffer.lines and len(self.buffer.lines[0]) > 0:
             self.buffer.lines[0] = ""
             self.move_cursor(0, 0)
        self.modified = True
        self.status_message = "Deleted line."

    # --- アップデート確認 ---
    def _start_update_check(self):
        """PyPIで新しい正式版が出ていないか、控えめに確認する。

        ネットワーク確認はバックグラウンドスレッドで行い、UIは
        ブロックしない。オフライン・失敗・タイムアウト時は無言。
        確認は1日1回までで、それ以外はキャッシュした最新版で判定する。
        """
        if not self.config.get("check_updates", True):
            return
        state_path = os.path.join(get_config_dir(), "update_check.json")
        state = load_update_state(state_path)
        if not should_check_update(state.get("last_checked"), time.time()):
            cached = state.get("latest_version")
            if update_available(VERSION, cached):
                self._pending_update_version = cached
            return
        thread = threading.Thread(
            target=self._update_check_worker, args=(state_path,), daemon=True)
        thread.start()

    def _update_check_worker(self, state_path):
        latest = fetch_latest_stable_version(timeout=3)
        if latest is None:
            state = load_update_state(state_path)
            save_update_state(state_path, time.time(),
                              state.get("latest_version"))
            return
        save_update_state(state_path, time.time(), latest)
        if update_available(VERSION, latest):
            self._pending_update_version = latest

    def _maybe_show_update_notice(self):
        """確認結果が届いていれば、ステータスバーに一度だけ通知する。"""
        version = self._pending_update_version
        if not version:
            return
        # 他の重要なステータス表示中は上書きせず、次の機会に回す
        if self.status_message and self.status_expire_time \
                and datetime.datetime.now() < self.status_expire_time:
            return
        self._pending_update_version = None
        self.set_status(update_notice_message(version), timeout=10)

    def _command_upgrade(self, *args):
        """'upgrade'コマンド: pip で caffee を最新正式版へ更新する。

        実行はバックグラウンドスレッドで行い、UIは固めない。
        完了/失敗はメインループでステータス表示する。
        """
        if is_frozen_executable():
            self.set_status("Upgrade via pip is not available in the standalone binary.", timeout=4)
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
        """':upgrade' の結果が届いていれば、ステータスバーに表示する。"""
        if self._pending_upgrade_result is None:
            return
        _ok, message = self._pending_upgrade_result
        self._pending_upgrade_result = None
        self.set_status(message, timeout=10)

    def set_status(self, msg, timeout=3):
        self.status_message = msg
        try:
            self.status_expire_time = datetime.datetime.now() + datetime.timedelta(seconds=timeout)
        except Exception:
            self.status_expire_time = None

    def save_file(self, target_filename=None, make_backup=True):
        """保存する。成功したら True、中止・失敗なら False。"""
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=3)
            return False
        filename = target_filename or self.filename
        if not filename:
            fn = self._prompt_for_input("Filename: ")
            if fn is not None and fn.strip():
                filename = fn.strip()
            else:
                self.set_status("Aborted", timeout=2)
                return False

        if (target_filename is None and filename == self.filename
                and self.file_mtime and os.path.exists(filename)):
            try:
                if os.path.getmtime(filename) != self.file_mtime:
                    if not self._prompt_for_confirmation(
                            "File changed on disk. Overwrite? (y/n)"):
                        self.set_status("Save cancelled.", timeout=2)
                        return False
            except OSError:
                pass
        # シンボリックリンクはリンク先へ書き、リンク自体を残す
        write_path = os.path.realpath(filename) if os.path.islink(filename) else filename
        orig_mode = None
        if os.path.exists(write_path):
            try:
                orig_mode = stat.S_IMODE(os.stat(write_path).st_mode)
            except OSError:
                orig_mode = None
            if orig_mode is not None and not (orig_mode & 0o222):
                self.set_status(f"File is read-only: {filename}", timeout=4)
                return False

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
                    safe_filename = filename.replace(os.path.sep, '_').replace(':', '_')
                    timestamp = datetime.datetime.now().strftime('%Y%m%d%H%M%S%f')
                    bak_name = os.path.join(backup_dir, f"{safe_filename}.{timestamp}.bak")
                    shutil.copy2(write_path, bak_name)
                    backup_pattern = os.path.join(
                        backup_dir, glob.escape(safe_filename) + ".*.bak")
                    existing_backups = sorted(glob.glob(backup_pattern))
                    if len(existing_backups) > backup_count:
                        for old_backup in existing_backups[:-backup_count]:
                            try: os.remove(old_backup)
                            except OSError: pass
                except (IOError, OSError) as e:
                    self.set_status(f"Backup warning: {e}", timeout=4)

            content = join_content(self.buffer.lines,
                                   self.current_tab.newline,
                                   self.current_tab.final_newline)
            directory = os.path.dirname(os.path.abspath(write_path))
            fd, tmp_name = tempfile.mkstemp(
                dir=directory, prefix=".caffee-", suffix=".tmp")
            try:
                with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
                    f.write(content)
                    f.flush()
                    try: os.fsync(f.fileno())
                    except OSError: pass
                if orig_mode is not None:
                    try: os.chmod(tmp_name, orig_mode)
                    except OSError: pass
                os.replace(tmp_name, write_path)
            except BaseException:
                try: os.remove(tmp_name)
                except OSError: pass
                raise

            self.filename = filename
            try:
                self.file_mtime = os.path.getmtime(write_path)
            except OSError:
                self.file_mtime = None
            self.current_syntax_rules = self.detect_syntax(filename)
            self.modified = False
            self.current_tab.saved_lines = list(self.buffer.lines)
            add_recent_file(self._recent_path, filename)
            self._update_tab_git_status(self.current_tab)
            self.set_status(f"Saved {len(self.buffer)} lines to {filename}.", timeout=3)

            if filename:
                csv_tab_name = f"csv://{os.path.basename(filename)}"
                for tab in self.tabs:
                    if tab.filename == csv_tab_name:
                        content_text = "\n".join(self.buffer.lines)
                        tab.buffer = Buffer(format_csv_to_table(content_text))
                        tab.saved_lines = list(tab.buffer.lines)
            return True
        except (IOError, OSError) as e:
            self.set_status(f"Error saving file: {e}", timeout=5)
            return False

    def select_all(self):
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
                self._invalidate_transient_state()
                self.move_cursor(max(0, min(n - 1, len(self.buffer) - 1)), 0, update_desired_x=True)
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
        self.redraw_screen()

    def toggle_terminal(self):
        if self.show_terminal:
            if self.active_pane == 'terminal':
                self.show_terminal = False
                self.active_pane = 'editor'
            else:
                self.active_pane = 'terminal'
        else:
            self.show_terminal = True
            self.active_pane = 'terminal'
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
    _COMPLETION_FILE_COMMANDS = frozenset({"open", "o", "saveas", "macro", "openall"})

    def enter_command_mode(self):
        """コマンド入力モードを開始する"""
        command_str = self._prompt_for_input(
            ":", completer=self._complete_command)
        if command_str is not None:
            self.execute_command(command_str)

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
                max_width=max(10, self.width - len(buffer) - 6))
            return word, hint, state

        cmd, _, rest = buffer.partition(" ")
        arg = rest.lstrip()
        head = buffer[:len(buffer) - len(arg)] if arg else buffer
        if cmd == "openall":
            # -r/--recursive の後ろのディレクトリパスを補完する
            m = re.match(r"(-r|--recursive)\s+(.*)$", rest.lstrip(),
                         re.DOTALL)
            if m:
                arg = m.group(2)
                head = buffer[:len(buffer) - len(arg)] if arg else buffer
        if cmd in self._COMPLETION_FILE_COMMANDS:
            if arg.startswith(("'", '"')):
                return buffer, "", None
            candidates = path_completion_candidates(arg)
            if cmd == "openall":
                # ディレクトリだけを候補にする
                candidates = [c for c in candidates if c.endswith("/")]
            word, candidates, index, state = complete_word(
                arg, candidates, state, reverse=reverse)
            if len(candidates) == 1 and not word.endswith("/"):
                return head + word + " ", "", None
            hint = format_completion_hint(
                candidates, index,
                max_width=max(10, self.width - len(buffer) - 6))
            return head + word, hint, state
        if " " in arg:
            return buffer, "", None
        if cmd == "snippet":
            candidates = list(self._current_snippets())
        elif cmd == "set":
            candidates = list(DEFAULT_CONFIG)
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
            max_width=max(10, self.width - len(buffer) - 6))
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
                   'find', 'replace', 'replaceall'):
            args = [rest] if rest else []
            # 検索系は引用符を引数解釈側で処理するのでここでは剥がさない
            if (cmd in ('open', 'o', 'saveas', 'macro')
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

        if cmd in self.commands:
            try:
                self.commands[cmd](*args)
            except Exception as e:
                self.set_status(f"Command error: {e}", timeout=4)
        else:
            self.set_status(f"Unknown command: {cmd}", timeout=3)

    # --- Command Methods ---
    def _command_open(self, filename=None):
        """'open'コマンド: 新しいファイルを開く。成功したら True。"""
        if not filename:
            self.set_status("Usage: open <filename>", timeout=3)
            return False

        abs_path = os.path.abspath(filename)
        for i, tab in enumerate(self.tabs):
            if tab.filename and os.path.abspath(tab.filename) == abs_path:
                self._session_restore_pending = False
                self._activate_tab(i)
                self.set_status(f"Switched to already open file: {filename}", timeout=3)
                return True

        new_lines, err, nl, final_nl = self.load_file_detailed(filename)
        if err:
            self.set_status(err, timeout=4)
            return False
        mtime = None
        try: mtime = os.path.getmtime(filename)
        except OSError: pass
        rules = self.detect_syntax(filename)
        new_tab = EditorTab(Buffer(new_lines), filename, rules, mtime)
        new_tab.newline = nl
        new_tab.final_newline = final_nl
        self._update_tab_git_status(new_tab)
        current = self.current_tab
        if (not current.filename and not current.modified
                and current.buffer.lines == [""] and not current.read_only):
            # 空の無名タブは差し替えて再利用する (状態残留を防ぐ)
            self.tabs[self.active_tab_idx] = new_tab
        else:
            self.tabs.append(new_tab)
            self._activate_tab(len(self.tabs) - 1)
        self._session_restore_pending = False
        add_recent_file(self._recent_path, filename)
        self.set_status(f"Opened {filename}", timeout=3)
        return True

    def _open_all_in_directory(self, directory, recursive=False):
        """directory 内のファイルを全部タブで開く。1件以上開いたら True。"""
        if not os.path.isdir(directory):
            self.set_status(f"Not a directory: {directory}", timeout=3)
            return False
        files, skipped = collect_openall_files(directory, recursive)
        already = {
            os.path.abspath(tab.filename)
            for tab in self.tabs if tab.filename
        }
        to_open = [p for p in files if os.path.abspath(p) not in already]
        skipped += len(files) - len(to_open)
        if not to_open:
            self.set_status(
                f"No files to open in {directory} ({skipped} skipped)",
                timeout=3)
            return False
        if len(to_open) > OPENALL_CONFIRM_THRESHOLD:
            if not self._prompt_for_confirmation(
                    f"Open {len(to_open)} files as tabs? (y/n)"):
                self.set_status("Openall cancelled.", timeout=2)
                return False
        opened = 0
        for path in to_open:
            if self._command_open(path):
                opened += 1
            else:
                skipped += 1
        self.set_status(
            f"Opened {opened} files ({skipped} skipped)", timeout=4)
        return opened > 0

    def _command_openall(self, rest=""):
        """'openall'コマンド: ディレクトリ内のファイルを全部タブで開く。"""
        options, error = parse_openall_command(rest)
        if error:
            self.set_status(error, timeout=3)
            return False
        return self._open_all_in_directory(
            os.path.expanduser(options["directory"]),
            recursive=options["recursive"])

    def _command_save(self):
        """'save'コマンド: 現在のファイルを保存"""
        self.save_file()

    def _command_saveas(self, filename=None):
        """'saveas'コマンド: 名前を付けて保存"""
        if not filename:
            self.set_status("Usage: saveas <filename>", timeout=3)
            return
        if os.path.exists(filename) and os.path.abspath(filename) != os.path.abspath(self.filename or ""):
            if not self._prompt_for_confirmation(f"Overwrite {filename}? (y/n)"):
                self.set_status("Saveas cancelled.", timeout=2)
                return
        self.save_file(target_filename=filename)

    def _command_explorer_width(self, width=None):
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

    def _command_terminal_height(self, height=None):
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
        self.undo()

    def _command_redo(self, *args):
        """'redo'コマンド: やり直し"""
        self.redo()

    def _command_goto(self, line=None, *args):
        """'goto'コマンド: 指定行へ移動"""
        if line is None:
            self.goto_line()
        else:
            try:
                n = int(line)
                self._invalidate_transient_state()
                self.move_cursor(max(0, min(n - 1, len(self.buffer) - 1)), 0, update_desired_x=True)
                self.set_status(f"Goto {n}", timeout=2)
            except ValueError:
                self.set_status("Invalid line number.", timeout=2)

    def _command_copy(self, *args):
        """'copy'コマンド: 選択範囲をコピー"""
        self.perform_copy()

    def _command_paste(self, *args):
        """'paste'コマンド: クリップボードから貼り付け"""
        self.perform_paste()

    def _command_close(self, *args):
        """'close'コマンド: 現在のタブを閉じる"""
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
        どちらの経路でも対象・判定は同じ (caffee_features 参照)。
        現在のタブの検索状態 (クエリ・結果・トグル) は変更しない。
        """
        options, error = parse_grep_command(rest or "")
        if error:
            self.set_status(error, timeout=3)
            return
        results, truncated, error = grep_search(
            ".", options["query"], regex=options["regex"],
            case_sensitive=options["case_sensitive"],
            whole_word=options["whole_word"])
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
        if self._command_open(path):
            self.move_cursor_to(max(0, lineno - 1), col)
            if self.search_mode:
                # 開いたタブで検索UIが開いたままなら起点を合わせる
                self.current_tab.search_origin = (
                    max(0, lineno - 1), col)
                self.current_tab.search_jumped = True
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
        """'delcomm' command: Delete all comments in the current buffer."""
        if self.current_tab.read_only:
            self.set_status("This is a read-only buffer.", timeout=2)
            return
        if not self.buffer.lines: return

        rules = self.current_syntax_rules
        
        # We try to use the 'comments' regex if available
        comment_regex = None
        if rules and "comments" in rules:
            comment_regex = rules["comments"]
        
        # Fallback to line_comment
        if not comment_regex:
            symbol = rules.get("line_comment") if rules else None
            if not symbol:
                symbol = self._prompt_for_input("Comment symbol (e.g. #): ")
                if not symbol:
                    self.set_status("Operation cancelled.", timeout=2)
                    return
                # Cache it
                if self.current_syntax_rules is None:
                    self.current_syntax_rules = {"line_comment": symbol}
                else:
                    self.current_syntax_rules["line_comment"] = symbol
            comment_regex = re.escape(symbol) + ".*"

        try:
            regex = re.compile(comment_regex)
        except Exception as e:
            self.set_status(f"Invalid comment pattern: {e}", timeout=3)
            return

        new_lines = []
        count = 0
        for line in self.buffer.lines:
            new_line = regex.sub('', line).rstrip()
            if new_line != line.rstrip():
                count += 1
            
            # If the line was entirely a comment (or empty), and we're not keeping empty lines from comments
            if line.strip() and not new_line.strip():
                continue
                
            new_lines.append(new_line)
            
        if not new_lines:
            new_lines = [""]
            
        if new_lines == self.buffer.lines:
            self.set_status("No comments found.", timeout=2)
            return
        self._invalidate_transient_state()
        self.save_history()
        self.buffer.lines = new_lines
        self.modified = True
        self.mark_pos = None
        self.search_results = []
        self.active_search_idx = -1
        self.move_cursor(self.cursor_y, self.cursor_x, update_desired_x=True)
        self.scroll_offset = max(0, min(self.scroll_offset, len(self.buffer) - 1))
        self.set_status(f"Deleted comments from {count} lines.", timeout=3)

    def _command_quit(self):
        """'quit'コマンド: エディタを終了する"""
        # Loop until all tabs are closed or the user cancels.
        while self.tabs:
            result = self.close_current_tab()

            if result is None:
                # User cancelled the save prompt. Abort quitting.
                break

            if result is True:
                # This was the last tab, editor should exit.
                self.should_exit = True
                break
            
            # if result is False, a tab was closed, but more remain.
            # The loop will continue.
    
    def _command_new(self):
        """'new'コマンド: 新しい空のタブを作成"""
        self.new_tab()

    def _command_template(self, *args):
        """'template'コマンド: 言語名でテンプレートを挿入するか、選択画面を表示する"""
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
        if not filename:
            self.set_status("Usage: macro <filename>", timeout=3)
            return
        self.macro_manager.run_file(filename)

    def _command_set(self, key=None, value=None):
        """'set'コマンド: 設定値を変更する。

        :set <key> で現在値を表示、:set <key> <value> で変更する。
        session_restore は auto/manual/off も受け付ける。数値は
        許容範囲にクランプし、vim_mode 等は即座に反映する。
        show_minimap の変更は setting.json に保存される。
        """
        if not key:
            self.set_status("Usage: set <key> <value>", timeout=3)
            return
        if key not in self.config:
            self.set_status(f"Unknown setting: '{key}'", timeout=3)
            return
        if value is None:
            self.set_status(f"{key} = {self.config[key]!r}", timeout=3)
            return
        if isinstance(self.config[key], (list, dict)):
            self.set_status(
                f"'{key}' cannot be set with :set. Use Settings.",
                timeout=4)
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
        self.set_status(f"Set {key} = {new_value}", timeout=3)
        if key in ("tab_width", "explorer_width", "terminal_height",
                   "show_minimap", "minimap_width", "show_breadcrumb",
                   "show_relative_linenum", "explorer_icon_theme",
                   "vim_mode"):
            if getattr(self, "stdscr", None) is not None:
                try:
                    self.redraw_screen()
                except Exception:
                    pass

    # --- Predictive Text Methods ---
    def _update_suggestions(self):
        """カーソル位置に基づいて予測変換の候補を更新する (タブ単位)。"""
        if not self.config.get("enable_predictive_text", False):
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

        # Scan buffer for suggestions
        candidates = set()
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

        self.save_history()

        group = self._snippet_current
        if group and len(group.get("positions", [])) > 1 \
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

        # カーソルを単語の末尾に移動
        self.move_cursor(y, self.cursor_x + len(text_to_insert), update_desired_x=True)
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
            lines, err, nl, final_nl = self.load_file_detailed(filename)
            if err:
                continue
            try:
                mtime = os.path.getmtime(filename)
            except OSError:
                mtime = None
            tab = EditorTab(Buffer(lines), filename, self.detect_syntax(filename), mtime)
            tab.newline = nl
            tab.final_newline = final_nl
            tab.cursor_y = max(0, min(entry.get("cursor_y", 0), len(lines) - 1))
            tab.cursor_x = max(0, min(entry.get("cursor_x", 0), len(lines[tab.cursor_y])))
            tab.scroll_offset = max(0, min(entry.get("scroll_offset", 0), len(lines) - 1))
            tab.pinned = bool(entry.get("pinned", False))
            tab.desired_x = tab.cursor_x
            tab.history_obj.limit = self.config.get("history_limit", 50)
            self._update_tab_git_status(tab)
            restored.append((orig_idx, tab))
        if not restored:
            self._session_restore_pending = False
            return False

        # active だったタブが読込失敗で落ちていたら最も近いものを選ぶ
        session_active = session.get("active_idx", 0)
        if not isinstance(session_active, int) \
                or isinstance(session_active, bool):
            session_active = 0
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
                    by_path.setdefault(os.path.abspath(tab.filename), i)
            merged = list(existing)
            active_idx = self.active_tab_idx
            for orig_idx, tab in restored:
                path = os.path.abspath(tab.filename)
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
        self._session_restored = True
        self._session_restore_pending = False
        return True

    def _command_restore(self, *args):
        """'restore'コマンド: 前回セッションのタブをマージ復元する。"""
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
        tabs = [
            {
                "filename": tab.filename,
                "cursor_y": tab.cursor_y,
                "cursor_x": tab.cursor_x,
                "scroll_offset": tab.scroll_offset,
                "pinned": getattr(tab, "pinned", False),
            }
            for tab in self.tabs
        ]
        # 変化がなければファイル書き込みをスキップ (2秒ごとの無駄なI/O回避)
        snapshot = (self.active_tab_idx,
                    tuple(tuple(sorted(t.items())) for t in tabs))
        if snapshot != getattr(self, "_last_session_snapshot", None):
            save_session(self._session_path, tabs, self.active_tab_idx)
            self._last_session_snapshot = snapshot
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
        if self.current_tab.read_only:
            return
        self._invalidate_transient_state()
        self.save_history()
        new_y = duplicate_line(self.buffer.lines, self.cursor_y, direction)
        self.move_cursor(new_y, self.cursor_x, update_desired_x=True)
        self.modified = True

    def move_current_line(self, direction):
        if self.current_tab.read_only:
            return
        self._invalidate_transient_state()
        self.save_history()
        new_y = move_line(self.buffer.lines, self.cursor_y, direction)
        self.move_cursor(new_y, self.cursor_x, update_desired_x=True)
        self.modified = True

    # --- 最近開いたファイル / ファジーファイルオープン ---
    def _command_recent(self):
        recent = load_recent_files(self._recent_path)
        if not recent:
            self.set_status("No recent files.", timeout=3)
            return
        choice = self._select_from_list("--- Recent Files ---", recent)
        if choice is not None:
            self._command_open(choice)

    def _command_fuzzy_open(self, query=None):
        files = list_files_for_fuzzy(".")
        if not files:
            self.set_status("No files found.", timeout=3)
            return
        choice = self._fuzzy_select(files, initial_query=query or "")
        if choice is not None:
            self._command_open(choice)

    def _select_from_list(self, title, items, return_index=False):
        """リストから1件選ばせる。選択された項目か None を返す。

        return_index=True なら選択位置（int）か None を返す。
        """
        selected = 0
        while True:
            self.stdscr.erase()
            self.height, self.width = self.stdscr.getmaxyx()
            self.safe_addstr(1, 2, title, curses.color_pair(1) | curses.A_BOLD)
            max_items = max(1, self.height - 4)
            offset = 0
            if selected >= max_items:
                offset = selected - max_items + 1
            for i in range(max_items):
                idx = offset + i
                if idx >= len(items):
                    break
                attr = curses.color_pair(1) | curses.A_REVERSE if idx == selected else curses.color_pair(1)
                self.safe_addstr(3 + i, 2, f" {items[idx]} ", attr)
            self.safe_addstr(self.height - 1, 2, "[Up/Down] Select  [Enter] Open  [Esc] Cancel", curses.color_pair(3))
            self.stdscr.refresh()
            try:
                ch = self.stdscr.getch()
            except curses.error:
                continue
            if ch == curses.KEY_UP:
                selected = (selected - 1) % len(items)
            elif ch == curses.KEY_DOWN:
                selected = (selected + 1) % len(items)
            elif ch in (KEY_ENTER, KEY_RETURN):
                return selected if return_index else items[selected]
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
            self.safe_addstr(self.height - 1, 2, "[Type] Filter  [Up/Down] Select  [Enter] Open  [Esc] Cancel", curses.color_pair(3))
            try:
                self.stdscr.move(1, 2 + len("Fuzzy open: ") + len(query))
            except curses.error:
                pass
            self.stdscr.refresh()
            try:
                ch = self.stdscr.get_wch()
            except curses.error:
                continue
            if ch == curses.KEY_UP:
                if matches:
                    selected = (selected - 1) % len(matches)
            elif ch == curses.KEY_DOWN:
                if matches:
                    selected = (selected + 1) % len(matches)
            elif ch in (KEY_ENTER, KEY_RETURN, "\n", "\r"):
                return matches[selected] if matches else None
            elif ch in (KEY_ESC, CTRL_C, "\x1b", "\x03"):
                return None
            elif ch in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2, "\x7f", "\x08"):
                query = query[:-1]
                selected = 0
            elif isinstance(ch, str) and len(ch) == 1 and ord(ch) >= 32:
                query += ch
                selected = 0

    def _alt_arrow_action(self, key_code):
        """Alt+矢印のキーコードなら (操作, 方向) を返す。"""
        try:
            name = curses.keyname(key_code).decode()
        except (ValueError, UnicodeDecodeError, curses.error):
            return None
        return {
            'kUP3': ('move', -1), 'kDN3': ('move', 1),
            'kUP4': ('dup', -1), 'kDN4': ('dup', 1),
        }.get(name)

    def _is_shift_up(self, key_code):
        """Shift+↑ のキーコードか (ncurses: KEY_SR / PDCurses: KEY_SUP)。"""
        if key_code == getattr(curses, "KEY_SR", -999):
            return True
        sup = getattr(curses, "KEY_SUP", None)
        if sup is not None and key_code == sup:
            return True
        try:
            return curses.keyname(key_code).decode() in ("KEY_SR", "KEY_SUP")
        except (ValueError, UnicodeDecodeError, curses.error):
            return False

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
            use_soft_tabs=bool(self.config.get("use_soft_tabs", True)))
        self.save_history()
        prefix = line[:start_x]
        suffix = line[cursor_x:]
        new_lines = [prefix + expanded[0]] + expanded[1:]
        new_lines[-1] = new_lines[-1] + suffix
        base_y = self.cursor_y
        self.buffer.lines[base_y:base_y + 1] = new_lines
        self.modified = True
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
        if not (0 <= y < len(self.buffer.lines)):
            return False
        line = self.buffer.lines[y]
        if not (0 <= x <= len(line)) or x + length > len(line):
            return False
        return line[x:x + length] == group.get("text", "")

    def _snippet_apply_text(self, group, new_text):
        """グループの全出現 (ミラー含む) を new_text に置き換える。

        置換前に主出現の現在テキストを検証し、合わなければ何もせず
        False を返す。位置ずれは残りのタブストップにも反映する。
        """
        if not self._snippet_group_valid(group):
            return False
        # 追跡中の全位置 (現在グループ + 未訪問グループ)
        tracked = []
        for g in [group] + list(self._snippet_tabstops):
            for pos in g["positions"]:
                tracked.append(pos)
        # 後ろの出現から置換すると前の出現の座標がずれない
        occurrences = sorted(group["positions"],
                             key=lambda p: (p[0], p[1]), reverse=True)
        for y, x, length in occurrences:
            if not (0 <= y < len(self.buffer.lines)):
                continue
            line = self.buffer.lines[y]
            x = max(0, min(x, len(line)))
            length = max(0, min(length, len(line) - x))
            delta = len(new_text) - length
            self.buffer.lines[y] = line[:x] + new_text + line[x + length:]
            for pos in tracked:
                if pos[0] == y and pos[1] > x:
                    pos[1] += delta
                elif pos[0] == y and pos[1] == x and pos[2] == 0 \
                        and delta and pos not in group["positions"]:
                    # 同位置にある空の次タブストップは後ろへずらす
                    pos[1] += delta
        for pos in group["positions"]:
            pos[2] = len(new_text)
        group["text"] = new_text
        land_y = self._snippet_land_y
        if land_y is not None and 0 <= land_y < len(self.buffer.lines):
            self._snippet_land_line_len = len(self.buffer.lines[land_y])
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

    def _command_snippet(self, name=None):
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
    def _command_pin(self):
        self._session_restore_pending = False
        tab = self.current_tab
        tab.pinned = not getattr(tab, "pinned", False)
        self.set_status("Tab pinned." if tab.pinned else "Tab unpinned.", timeout=2)
        self._save_session_now()

    def _move_current_tab(self, new_index):
        if not self.tabs:
            return
        self._session_restore_pending = False
        current = self.tabs[self.active_tab_idx]
        self.tabs = move_item(self.tabs, self.active_tab_idx, new_index)
        self.active_tab_idx = self.tabs.index(current)
        self._save_session_now()

    def _command_tabmove(self, position=None):
        try:
            new_index = int(position) - 1
        except (TypeError, ValueError):
            self.set_status("Usage: tabmove <position>", timeout=3)
            return
        self._move_current_tab(new_index)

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

    def _command_minimap(self):
        self.config["show_minimap"] = not self.config.get("show_minimap", False)
        # 切替を setting.json に保存して次回起動時も維持する
        self._update_and_save_user_config(
            {"show_minimap": bool(self.config["show_minimap"])})
        self.set_status(f"Minimap {'on' if self.config['show_minimap'] else 'off'}.", timeout=2)

    # --- Git blame ---
    def _command_blame(self):
        if not self.filename or "://" in self.filename:
            self.set_status("Blame: no file.", timeout=3)
            return
        try:
            result = subprocess.run(
                ['git', 'blame', '--line-porcelain', '--',
                 os.path.basename(self.filename)],
                capture_output=True, text=True, check=True, timeout=10,
                encoding="utf-8", errors="replace",
                cwd=os.path.dirname(os.path.abspath(self.filename)),
            )
        except (subprocess.CalledProcessError, FileNotFoundError,
                subprocess.TimeoutExpired):
            self.set_status("Blame: not a git-tracked file.", timeout=3)
            return
        blame_lines = parse_git_blame_porcelain(result.stdout)
        if not blame_lines:
            self.set_status("Blame: no output (untracked file?).", timeout=3)
            return
        if self.modified:
            blame_lines.append("(note: buffer has unsaved changes; blame shows the saved file)")
        blame_tab_name = f"blame://{os.path.abspath(self.filename)}"
        for i, tab in enumerate(self.tabs):
            if tab.filename == blame_tab_name:
                self._activate_tab(i)
                tab.buffer = Buffer(blame_lines)
                self._invalidate_transient_state(tab)
                return
        new_tab = EditorTab(Buffer(blame_lines), blame_tab_name, None, None)
        new_tab.read_only = True
        self.tabs.append(new_tab)
        self._activate_tab(len(self.tabs) - 1)

    # --- Tetris (hidden mini game) ---
    def _command_tetris(self):
        """隠しコマンド :tetris。モーダルで遊んで Esc でエディタに戻る。

        エディタのタブ・バッファには一切触れない。終了後はメインループが
        通常通り再描画するので元の画面に戻る。
        """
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
                self._draw_tetris(game, paused)
                self.stdscr.refresh()
                try:
                    ch = self.stdscr.getch()
                except (curses.error, KeyboardInterrupt):
                    ch = -1
                now = time.monotonic()
                if ch in (KEY_ESC, CTRL_C, ord('q')):
                    break
                elif ch == ord('p'):
                    paused = not paused
                    last_tick = now
                elif ch == ord('r'):
                    game.reset()
                    paused = False
                    last_tick = now
                elif not paused and not game.game_over:
                    if ch in (curses.KEY_LEFT, ord('h')):
                        game.move(-1)
                    elif ch in (curses.KEY_RIGHT, ord('l')):
                        game.move(1)
                    elif ch in (curses.KEY_UP, ord('k')):
                        game.rotate()
                    elif ch in (curses.KEY_DOWN, ord('j')):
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
                             curses.color_pair(3))
            self.safe_addstr(origin_y + 2 + i * 2, panel_x, value,
                             curses.A_BOLD)
        next_y = origin_y + 8
        self.safe_addstr(next_y, panel_x, "NEXT", curses.color_pair(3))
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
        if key_code == CTRL_F and pane in (
                'editor', 'explorer', 'full_screen_explorer'):
            return 'explorer'
        if key_code == CTRL_N and pane in ('editor', 'terminal'):
            return 'terminal'
        if pane != 'editor':
            return None
        return {
            CTRL_T: 'template',
            CTRL_B: 'build',
            CTRL_S: 'new_tab',
            CTRL_V: 'paste',
            CTRL_L: 'next_tab',
        }.get(key_code)

    def main_loop(self):
        # アイドル時は再描画しない (キー/ターミナル出力/状態変化があった時だけ)
        needs_redraw = True
        last_size = None
        while not self.should_exit:
            status_before = self.status_message
            self._maybe_show_update_notice()
            self._maybe_show_upgrade_result()
            self._maybe_autosave()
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

            if self.filename and os.path.exists(self.filename):
                try:
                    mtime = os.path.getmtime(self.filename)
                    if self.file_mtime and mtime != self.file_mtime:
                        if getattr(self, "_disk_change_notified_mtime", None) != mtime:
                            self._disk_change_notified_mtime = mtime
                            self.set_status("File changed on disk.", timeout=5)
                            needs_redraw = True
                except OSError:
                    pass

            if self.show_terminal and self.terminal:
                if self.terminal.read_output():
                    needs_redraw = True

            if needs_redraw:
                self.stdscr.erase()
                self.draw_ui()
                self.draw_content()
                self._draw_bracket_highlight()
                self._draw_minimap()
                self._draw_suggestions()
                needs_redraw = False
            
            if self.active_pane == 'editor':
                linenum_width = max(4, len(str(len(self.buffer)))) + 1
                edit_y, edit_x, _, _ = self.get_edit_rect()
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
                    try: self.stdscr.move(screen_y, min(screen_x, self.width - 1))
                    except curses.error: pass
                curses.curs_set(1)
            elif self.active_pane == 'explorer':
                curses.curs_set(0)
            elif self.active_pane == 'terminal':
                ty, tx, th, tw = self.get_terminal_rect()
                try: self.stdscr.move(ty + th - 1, tx + 2)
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
                if self.show_terminal:
                    self.stdscr.timeout(50) 
                else:
                    self.stdscr.timeout(100)
                    
                key_in = self.stdscr.get_wch()
                self.stdscr.timeout(-1)
                
                # ブラケットペースト開始シーケンス \x1b[200~ と Alt+矢印 の検知
                if key_in == '\x1b' or key_in == 27:
                    self.stdscr.nodelay(True)
                    paste_detected = False
                    alt_handled = False
                    consumed = []
                    try:
                        seq = ""
                        for _ in range(8):
                            ch = self.stdscr.get_wch()
                            consumed.append(ch)
                            if isinstance(ch, str):
                                seq += ch
                            else:
                                break

                            if seq == "[200~":
                                self._handle_bracketed_paste()
                                paste_detected = True
                                break
                            elif seq in ("[1;3A", "[1;3B", "[1;4A", "[1;4B"):
                                # Alt+Up/Down = 行移動, Alt+Shift+Up/Down = 行複製
                                if self.active_pane == 'editor' and not self.search_mode:
                                    if seq == "[1;3A":
                                        self.move_current_line(-1)
                                    elif seq == "[1;3B":
                                        self.move_current_line(1)
                                    elif seq == "[1;4A":
                                        self.duplicate_current_line(-1)
                                    else:
                                        self.duplicate_current_line(1)
                                alt_handled = True
                                break
                            elif seq in ("[1;2A", "[1;2B"):
                                # Shift+Up/Down (KEY_SRに変換されない端末向け)
                                # Shift+Up はパネルからエディタへ戻る
                                if seq == "[1;2A" and self.active_pane in (
                                        'explorer', 'terminal', 'full_screen_explorer'):
                                    self.active_pane = 'editor'
                                alt_handled = True
                                break
                            elif not ("[200~".startswith(seq) or "[1;3A".startswith(seq)
                                      or "[1;3B".startswith(seq) or "[1;4A".startswith(seq)
                                      or "[1;4B".startswith(seq) or "[1;2A".startswith(seq)
                                      or "[1;2B".startswith(seq)):
                                break
                    except curses.error:
                        pass

                    self.stdscr.nodelay(False)
                    if paste_detected or alt_handled:
                        needs_redraw = True
                        continue
                    else:
                        # 読みすぎた文字をキューに戻す
                        for ch in reversed(consumed):
                            try: curses.unget_wch(ch)
                            except curses.error: pass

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
                    if key_code in (KEY_ENTER, KEY_RETURN, KEY_ESC, KEY_BACKSPACE, KEY_BACKSPACE2) or (char_input and ord(char_input) >= 32):
                       res = self.settings_manager.handle_edit_input(key_code if key_code != -1 else ord(char_input))
                       if res:
                           item = self.settings_manager.get_current_item()
                           if item:
                               self._apply_config_side_effects(
                                   item["key"],
                                   persist_minimap=(item["key"] == "show_minimap"))
                           self.set_status(res, timeout=3)
                else:
                    if key_code == curses.KEY_UP:
                        self.settings_manager.navigate(-1)
                    elif key_code == curses.KEY_DOWN:
                        self.settings_manager.navigate(1)
                    elif key_code in (KEY_ENTER, KEY_RETURN):
                        self.settings_manager.start_edit(self)
                    elif char_input == ' ':
                        res = self.settings_manager.toggle_bool()
                        if res:
                            item = self.settings_manager.get_current_item()
                            if item:
                                self._apply_config_side_effects(
                                    item["key"],
                                    persist_minimap=(item["key"] == "show_minimap"))
                            self.set_status(res, timeout=3)
                    elif key_code == CTRL_O:
                        res = self.settings_manager.save_settings()
                        self.set_status(res, timeout=3)
                        # Ask to reload
                        if self._prompt_for_confirmation("Reload config to apply changes now? (y/n)"):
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
                if key_code == KEY_ESC:
                    self.active_pane = 'editor'
                    continue
                
                if char_input:
                    self.terminal.write_input(char_input)
                elif key_code == KEY_ENTER or key_code == KEY_RETURN:
                    self.terminal.write_input("\n")
                elif key_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2):
                    self.terminal.write_input("\x7f") # DEL
                elif key_code == KEY_TAB:
                    self.terminal.write_input("\t")
                elif key_code == CTRL_C:
                    self.terminal.write_input("\x03")
                elif key_code == curses.KEY_UP: self.terminal.write_input("\x1b[A")
                elif key_code == curses.KEY_DOWN: self.terminal.write_input("\x1b[B")
                elif key_code == curses.KEY_RIGHT: self.terminal.write_input("\x1b[C")
                elif key_code == curses.KEY_LEFT: self.terminal.write_input("\x1b[D")
                
                continue

            if self.vim_mode and self.vim_state == 'insert' and key_code == KEY_ESC:
                self.vim_state = 'normal'
                continue

            if self.vim_mode and self.vim_state != 'insert' and self.active_pane == 'editor':
                self._process_vim_input(key_code, char_input)
                continue

            if key_code in self.plugin_key_bindings:
                try: self.plugin_key_bindings[key_code](self)
                except Exception as e: self.set_status(f"Plugin Error: {e}", timeout=5)
                continue

            # Block editing in read-only tabs, but allow navigation/closing
            if self.current_tab.read_only:
                if key_code not in (CTRL_X, CTRL_L, CTRL_W, CTRL_P,
                                    curses.KEY_UP, curses.KEY_DOWN,
                                    curses.KEY_LEFT, curses.KEY_RIGHT, curses.KEY_PPAGE,
                                    curses.KEY_NPAGE):
                    self.set_status("This is a read-only buffer.", timeout=2)
                    continue

            if key_code == CTRL_D:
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
                if self.suggestion_active and self.suggestions:
                    self.selected_suggestion_idx = (self.selected_suggestion_idx - 1 + len(self.suggestions)) % len(self.suggestions)
                else:
                    self._invalidate_transient_state()
                    self.move_cursor(self.cursor_y - 1, self.desired_x)
            elif key_code == curses.KEY_DOWN:
                if self.suggestion_active and self.suggestions:
                    self.selected_suggestion_idx = (self.selected_suggestion_idx + 1) % len(self.suggestions)
                else:
                    self._invalidate_transient_state()
                    self.move_cursor(self.cursor_y + 1, self.desired_x)
            elif key_code == curses.KEY_LEFT:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y, self.cursor_x - 1, update_desired_x=True)
            elif key_code == curses.KEY_RIGHT:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y, self.cursor_x + 1, update_desired_x=True)
            elif key_code == curses.KEY_HOME:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y, 0, update_desired_x=True)
            elif key_code == curses.KEY_END:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y, len(self.buffer.lines[self.cursor_y]), update_desired_x=True)
            elif key_code == curses.KEY_PPAGE:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y - self.get_edit_height(), self.cursor_x, update_desired_x=True)
            elif key_code == curses.KEY_NPAGE:
                self._invalidate_transient_state()
                self.move_cursor(self.cursor_y + self.get_edit_height(), self.cursor_x, update_desired_x=True)
            elif key_code in (curses.KEY_BACKSPACE, KEY_BACKSPACE, KEY_BACKSPACE2):
                if self._snippet_handle_backspace():
                    continue
                if self.mark_pos: self.perform_cut()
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
                    del self.buffer.lines[self.cursor_y]
                    self.move_cursor(self.cursor_y - 1, prev_len, update_desired_x=True)
                    self.modified = True
                self._update_suggestions()
            elif key_code == KEY_ENTER or key_code == KEY_RETURN:
                if self.suggestion_active:
                    self._apply_suggestion()
                    continue
                self._invalidate_transient_state()
                self.save_history()
                line = self.buffer.lines[self.cursor_y]
                indent = ""
                
                if self.config.get("auto_indent", True):
                    # ペースト検知のヒューリスティック：直後に別の入力（バースト）があるか確認
                    self.stdscr.nodelay(True)
                    try:
                        peek = self.stdscr.get_wch()
                        try: curses.unget_wch(peek)
                        except curses.error: pass
                        is_burst = True
                    except curses.error:
                        is_burst = False
                    self.stdscr.nodelay(False)

                    if not is_burst:
                        match = re.match(r'^(\s*)', line)
                        if match:
                            indent = match.group(1)

                self.buffer.lines.insert(self.cursor_y + 1, indent + line[self.cursor_x:])
                self.buffer.lines[self.cursor_y] = line[:self.cursor_x]
                self.move_cursor(self.cursor_y + 1, len(indent), update_desired_x=True)
                self.modified = True
            elif key_code == KEY_TAB:
                if self._jump_next_tabstop():
                    continue
                # 予測テキストよりスニペット展開を優先する
                # (トリガー語を打ったのに補完に横取りされない)
                if self._try_snippet_tab_expand():
                    continue
                if self.suggestion_active:
                    self._apply_suggestion()
                    continue
                self.save_history()
                _tw = self.config.get("tab_width", 4)
                if self.config.get("use_soft_tabs", True):
                    tab_spaces = " " * clamp_config_value(
                        "tab_width", _tw if isinstance(_tw, int)
                        and not isinstance(_tw, bool) else 4)
                else:
                    tab_spaces = "\t"
                line = self.buffer.lines[self.cursor_y]
                self.buffer.lines[self.cursor_y] = line[:self.cursor_x] + tab_spaces + line[self.cursor_x:]
                self.move_cursor(self.cursor_y, self.cursor_x + len(tab_spaces), update_desired_x=True)
                self.modified = True
            
            elif char_input:
                # スニペットのデフォルト選択置換/ミラー同期
                # (位置検証付き。合わなければ通常入力に落ちる)
                if self._snippet_handle_char(char_input):
                    continue
                line = self.buffer.lines[self.cursor_y]
                next_char = line[self.cursor_x] if self.cursor_x < len(line) else ""
                if (self.config.get("auto_close_brackets", True)
                        and char_input in AUTO_CLOSE_PAIRS.values()
                        and next_char == char_input):
                    # 閉じ括弧/クォートの直前で同じ文字を打ったら乗り越える
                    self.move_cursor(self.cursor_y, self.cursor_x + 1, update_desired_x=True)
                elif (self.config.get("auto_close_brackets", True)
                        and char_input in AUTO_CLOSE_PAIRS
                        and not (char_input in ('"', "'", '`')
                                 and (line[:self.cursor_x].count(char_input) % 2 == 1
                                      or (self.cursor_x > 0
                                          and line[self.cursor_x - 1].isalnum())))):
                    self.save_history()
                    closing = AUTO_CLOSE_PAIRS[char_input]
                    self.buffer.lines[self.cursor_y] = (
                        line[:self.cursor_x] + char_input + closing + line[self.cursor_x:]
                    )
                    self.move_cursor(self.cursor_y, self.cursor_x + 1, update_desired_x=True)
                    self.modified = True
                else:
                    self.save_history()
                    self.buffer.lines[self.cursor_y] = line[:self.cursor_x] + char_input + line[self.cursor_x:]
                    self.move_cursor(self.cursor_y, self.cursor_x + 1, update_desired_x=True)
                    self.modified = True
                self._update_suggestions()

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
    try:
        Editor(stdscr, fn, start_time=start_time).main_loop()
    except Exception as e:
        # Ensure curses is ended before printing
        curses.endwin()
        print(f"An unexpected error occurred: {e}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
    finally:
        # ブラケットペーストモードを無効化
        sys.stdout.write("\x1b[?200l")
        sys.stdout.flush()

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
        return

    try:
        curses.wrapper(main, start_time)
    except curses.error as e:
        print(f"Failed to start Caffee editor due to a curses error: {e}", file=sys.stderr)
        print("Your terminal might not be fully compatible.", file=sys.stderr)
    except Exception as e:
        # Fallback for other exceptions
        print(f"An unexpected error occurred: {e}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)

if __name__ == "__main__":
    start_app()

