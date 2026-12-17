"""新機能の純粋ロジックと永続化ヘルパー。

セッション復元・最近開いたファイル・行の複製/移動・文字数カウント・
括弧の対応検索・ファジーマッチなど、curses に依存しない部分を集める。
Editor 本体 (caffee.py) から呼ばれるほか、tests/ から直接テストできる。
"""
import contextlib
import fnmatch
import datetime
import json
import os
import random
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import unicodedata

from caffee_text import get_string_display_width, slice_to_width

# --- 括弧 ---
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


# --- 行操作 (lines をその場で変更し、新しいカーソル行を返す) ---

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


# --- 文字数 ---

def count_characters(lines):
    """バッファ全体の文字数 (改行を除く) を返す。"""
    return sum(map(len, lines))


def count_selection_characters(lines, start, end):
    """選択範囲 (start, end) の文字数 (改行を除く) を返す。

    start/end は (y, x) で、順序はどちらでもよい。
    """
    if start is None or end is None:
        return 0
    def clamp(pos):
        y = max(0, min(pos[0], len(lines) - 1)) if lines else 0
        x = max(0, min(pos[1], len(lines[y]))) if lines else 0
        return (y, x)
    (sy, sx), (ey, ex) = sorted([clamp(start), clamp(end)])
    if sy == ey:
        return max(0, ex - sx)
    total = len(lines[sy]) - sx
    for y in range(sy + 1, ey):
        total += len(lines[y])
    total += ex
    return total


# --- ファジーマッチ ---

def fuzzy_score(query, candidate):
    """query が candidate に部分列として一致すればスコア、しなければ None。

    連続一致と単語境界 (区切り文字の直後・大文字) での一致を優遇し、
    短い候補を少し優遇する。大文字小文字は区別しない。
    """
    if not query:
        return 0
    q = query.lower()
    score = 0
    pos = 0
    prev_matched = False
    for i, ch in enumerate(candidate):
        if pos < len(q) and ch.lower()[:1] == q[pos]:
            bonus = 10
            if prev_matched:
                bonus += 15
            if i == 0 or candidate[i - 1] in "/_-. " or candidate[i].isupper():
                bonus += 10
            score += bonus
            pos += 1
            prev_matched = True
        else:
            prev_matched = False
    if pos < len(q):
        return None
    return score - len(candidate) // 10


def fuzzy_filter(query, candidates, limit=50):
    """候補をファジースコア順に並べて返す。"""
    scored = []
    for cand in candidates:
        s = fuzzy_score(query, cand)
        if s is not None:
            scored.append((s, cand))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [cand for _, cand in scored[:limit]]


def list_files_for_fuzzy(root=".", limit=5000):
    """root 以下を走査してファイルの相対パス一覧を返す。

    .git などの隠しディレクトリと __pycache__ / node_modules は除く。
    """
    skip_dirs = {"__pycache__", "node_modules", ".venv", "venv"}
    results = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if not d.startswith(".") and d not in skip_dirs
        ]
        for name in filenames:
            if name == ".env" or name.startswith(".env."):
                continue
            full = os.path.join(dirpath, name)
            if not os.path.isfile(full):
                continue
            path = full
            if root != ".":
                path = os.path.relpath(path, root)
            else:
                path = os.path.relpath(path, ".")
            results.append(path)
            if len(results) >= limit:
                return sorted(results)
    return sorted(results)


# --- ディレクトリ一括オープン (:openall) ---
# 除外方針は :grep / ファジーオープンに合わせる:
# 隠しファイル/隠しディレクトリ・.env系・バイナリ (UTF-8で読めない
# もの含む)・1MB超・シンボリックリンクは開かない。
# __pycache__/node_modules/.venv/venv も再帰時に除外する。

OPENALL_MAX_FILE_SIZE = 1024 * 1024
OPENALL_CONFIRM_THRESHOLD = 50
_OPENALL_SKIP_DIRS = {"__pycache__", "node_modules", ".venv", "venv"}


def parse_openall_command(rest):
    """`:openall` の引数を解釈する。

    戻り値: (options dict, error)。options は directory / recursive。
    -r/--recursive で再帰。ディレクトリ省略時はカレント。
    空白を含むパスは引用符で囲むか、そのまま続けて書ける
    (:openall -r my dir は "my dir" として扱う)。
    """
    options = {"directory": ".", "recursive": False}
    parts, error = parse_command_args(rest)
    if error:
        return options, error
    dir_parts = []
    i = 0
    while i < len(parts):
        part = parts[i]
        if part == "--" and not dir_parts:
            dir_parts.extend(parts[i + 1:])
            break
        if part in ("-r", "--recursive") and not dir_parts:
            options["recursive"] = True
        elif part.startswith("-") and part != "-" and not dir_parts:
            return options, f"Unknown option: {part} (Usage: openall [-r] [directory])"
        else:
            dir_parts.append(part)
        i += 1
    if dir_parts:
        options["directory"] = " ".join(dir_parts)
    return options, None


def _openall_file_ok(path, max_size=OPENALL_MAX_FILE_SIZE):
    """path が :openall で開いてよい通常のテキストファイルか。"""
    name = os.path.basename(path)
    if name.startswith(".") or _is_secret_filename(name):
        return False
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        if os.path.getsize(path) > max_size:
            return False
        with open(path, "rb") as fh:
            data = fh.read(max_size + 1)
    except OSError:
        return False
    if b"\0" in data[:8192]:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def collect_openall_files(root=".", recursive=False,
                          max_size=OPENALL_MAX_FILE_SIZE):
    """root 内の開く対象ファイル一覧とスキップ件数を返す。

    戻り値: (files, skipped)。files はソート済みパス一覧
    (root を前置した形)。skipped は除外条件に当たったファイル数
    (ディレクトリ自体は数えない)。root が存在しない/ディレクトリで
    ない場合は ([], 0) を返す (呼び出し側で存在確認すること)。
    """
    files = []
    skipped = 0
    if not os.path.isdir(root):
        return files, skipped
    if not recursive:
        try:
            names = sorted(os.listdir(root))
        except OSError:
            return files, skipped
        for name in names:
            path = os.path.join(root, name)
            if os.path.isdir(path) and not os.path.islink(path):
                continue
            if _openall_file_ok(path, max_size):
                files.append(path)
            else:
                skipped += 1
        return files, skipped
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith(".") and d not in _OPENALL_SKIP_DIRS
            and not os.path.islink(os.path.join(dirpath, d)))
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            if _openall_file_ok(path, max_size):
                files.append(path)
            else:
                skipped += 1
    return sorted(files), skipped


# --- 永続化 (セッション / 最近開いたファイル) ---

def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def session_restore_mode(value):
    """session_restore 設定値を "auto" / "manual" / "off" に正規化する。

    True (デフォルト): セッションを保存し、スタート画面で選んだ時だけ復元。
    "auto": 起動時に自動復元 (従来動作)。
    False / "off": セッションを保存も復元もしない。
    不明な値は "manual" に寄せる。
    """
    if value is True:
        return "manual"
    if value is False:
        return "off"
    if isinstance(value, str):
        v = value.strip().lower()
        if v == "auto":
            return "auto"
        if v in ("off", "false", "no", "0", "none"):
            return "off"
        return "manual"
    return "manual"


def normalize_session_restore_value(value):
    """session_restore を保存用の正規形 (True / "auto" / False) にする。

    sanitize_config・:set・設定画面で同じ正規化を使うための共通処理。
    解釈できない値は None を返す (呼び出し側でデフォルト/エラーにする)。
    """
    if value is True:
        return True
    if value is False:
        return False
    if isinstance(value, str):
        v = value.strip().lower()
        if v == "auto":
            return "auto"
        if v in ("manual", "true", "on", "yes", "1"):
            return True
        if v in ("off", "false", "no", "0", "none"):
            return False
    return None


def _nearest_kept_index(kept_orig_indices, orig_active):
    """除外された active の代わりに、最も近い残存タブの位置を返す。

    kept_orig_indices は残ったタブの元インデックスのリスト。
    active 自身が残っていればそれ、なければ直後の残存タブ、
    それもなければ最後の残存タブを選ぶ。
    """
    if not kept_orig_indices:
        return 0
    if not isinstance(orig_active, int) or isinstance(orig_active, bool):
        orig_active = 0
    for pos, orig in enumerate(kept_orig_indices):
        if orig >= orig_active:
            return pos
    return len(kept_orig_indices) - 1


def save_session(path, tabs, active_idx):
    """開いているタブ (ファイル名とカーソル位置) を保存する。

    tabs は {"filename", "cursor_y", "cursor_x", "scroll_offset"} の
    dict のリスト。ファイル名のないタブは原則保存しないが、
    ピン留めされた無名タブだけは本文 ("lines") ごと保存して
    次回起動時に復元できるようにする (ピン留めしたのに消える
    事故防止)。ファイル名は絶対パスで保存する (次回起動時の
    カレントディレクトリに依存しない)。
    同じファイルの重複タブは先のものを残す。active タブが保存対象外
    (無名・疑似ファイル・重複) の場合は最も近い残存タブを active にする。
    """
    kept = []
    kept_orig = []
    seen = {}
    forced_active = None
    for i, t in enumerate(tabs):
        if not isinstance(t, dict):
            continue
        fn = t.get("filename")
        pinned_unnamed = (
            (not isinstance(fn, str) or not fn)
            and bool(t.get("pinned", False)))
        if not pinned_unnamed and (
                not isinstance(fn, str) or not fn or "://" in fn):
            continue
        if pinned_unnamed:
            entry = {"filename": None, "pinned": True}
            lines = t.get("lines")
            entry["lines"] = [str(line) for line in lines] \
                if isinstance(lines, list) and lines else [""]
        else:
            abs_fn = os.path.abspath(fn)
            if abs_fn in seen:
                if i == active_idx:
                    forced_active = seen[abs_fn]
                continue
            seen[abs_fn] = len(kept)
            entry = dict(t)
            entry.pop("lines", None)
            entry["filename"] = abs_fn
            entry["pinned"] = bool(entry.get("pinned", False))
        for key in ("cursor_y", "cursor_x", "scroll_offset", "col_offset"):
            v = t.get(key, 0)
            entry[key] = max(0, v) if isinstance(v, int) \
                and not isinstance(v, bool) else 0
        kept.append(entry)
        kept_orig.append(i)
    data = {"tabs": kept,
            "active_idx": forced_active if forced_active is not None
            else _nearest_kept_index(kept_orig, active_idx)}
    return _save_json(path, data)


def load_session(path):
    """保存されたセッションを返す。なければ None。

    存在しないファイルのタブは除外する。active タブが除外された場合は
    最も近い残存タブ (直後、なければ最後) を active にする。相対パスで
    保存された旧セッションは現在のカレントディレクトリ基準で解決し、
    絶対パスに直して返す。ピン留め無名タブ (filename=None, lines付き)
    はそのまま残す。
    """
    data = _load_json(path, None)
    if not isinstance(data, dict):
        return None
    raw = data.get("tabs", [])
    if not isinstance(raw, list):
        return None
    tabs = []
    kept_orig = []
    seen = {}
    forced_active = None
    orig_active = data.get("active_idx", 0)
    for i, t in enumerate(raw):
        if not isinstance(t, dict):
            continue
        fn = t.get("filename")
        pinned_unnamed = (
            (fn is None or fn == "")
            and bool(t.get("pinned", False))
            and isinstance(t.get("lines"), list))
        if pinned_unnamed:
            entry = {"filename": None, "pinned": True,
                     "lines": [str(line) for line in t["lines"]] or [""]}
        else:
            if not isinstance(fn, str) or not fn or "://" in fn:
                continue
            if not os.path.isfile(fn):
                continue
            abs_fn = os.path.abspath(fn)
            if abs_fn in seen:
                if i == orig_active:
                    forced_active = seen[abs_fn]
                continue
            seen[abs_fn] = len(tabs)
            entry = {"filename": abs_fn,
                     "pinned": bool(t.get("pinned", False))}
        # カーソル位置などが型違いでも落ちないよう正規化する
        for key in ("cursor_y", "cursor_x", "scroll_offset", "col_offset"):
            v = t.get(key, 0)
            entry[key] = max(0, v) if isinstance(v, int) \
                and not isinstance(v, bool) else 0
        tabs.append(entry)
        kept_orig.append(i)
    if not tabs:
        return None
    active = forced_active if forced_active is not None \
        else _nearest_kept_index(kept_orig, orig_active)
    return {"tabs": tabs, "active_idx": active}


def load_recent_files(path):
    """最近開いたファイルの一覧 (新しい順) を返す。存在しないものは除外。"""
    data = _load_json(path, [])
    if not isinstance(data, list):
        return []
    return [p for p in data if isinstance(p, str) and os.path.exists(p)]


def add_recent_file(path, filename, limit=20):
    """filename を最近開いたファイルの先頭に追加して保存する。"""
    if not filename:
        return load_recent_files(path)
    abs_path = os.path.abspath(filename)
    recent = [p for p in load_recent_files(path) if os.path.abspath(p) != abs_path]
    recent.insert(0, abs_path)
    recent = recent[:limit]
    _save_json(path, recent)
    return recent



# --- スタート画面レイアウト / ファイラー補助 ---

def start_screen_layout(height, width, recent_count=0, interactive=True,
                        has_session=False, has_status=False,
                        show_startup_time=False):
    """スタート画面の行配置を返す (80x24 でも切れないように詰める)。

    戻り値 dict: logo_y / logo_lines (描くロゴ行数、末尾側を優先) /
    version_y / startup_y / menu_y / menu_lines / status_y /
    recent_y / recent_visible / recent_width。-1 は描かない。
    メニューは幅に収まるよう折り返し、最近ファイルは残り行数分だけ
    出す (選べる番号と表示が食い違わないよう呼び出し側もこの件数で
    切り取ること)。
    """
    height = max(1, int(height or 1))
    width = max(1, int(width or 1))
    if interactive:
        items = ["[^F] File Explorer", "[^S] Settings", "[^P] Plugins"]
        if has_session:
            items.append("[^R] Restore Session")
        items.append("[Any Key] Empty Buffer")
        menu_lines = []
        line = ""
        for item in items:
            cand = f"{line} {item}" if line else item
            if len(cand) <= max(10, width - 2) or not line:
                line = cand
            else:
                menu_lines.append(line)
                line = item
        if line:
            menu_lines.append(line)
    else:
        menu_lines = []
    recent_want = min(5, max(0, recent_count)) if interactive else 0

    def _pack(logo_lines, recent_visible):
        rows = 1  # タブバー
        layout = {"logo_y": rows, "logo_lines": logo_lines}
        rows += logo_lines
        layout["version_y"] = rows + 1
        rows = layout["version_y"] + 1
        if show_startup_time:
            layout["startup_y"] = rows
            rows += 1
        else:
            layout["startup_y"] = -1
        if menu_lines:
            layout["menu_y"] = rows + 1
            layout["menu_lines"] = menu_lines
            rows = layout["menu_y"] + len(menu_lines)
        else:
            layout["menu_y"] = -1
            layout["menu_lines"] = []
            if not interactive:
                layout["menu_y"] = rows + 1  # Press any key 行
                rows = layout["menu_y"] + 1
        if has_status and interactive:
            layout["status_y"] = rows
            rows += 1
        else:
            layout["status_y"] = -1
        if recent_visible:
            layout["recent_y"] = rows + 1
            rows = layout["recent_y"] + 1 + recent_visible
        else:
            layout["recent_y"] = -1
        layout["recent_visible"] = recent_visible
        layout["recent_width"] = max(10, min(60, width - 2))
        layout["total_rows"] = rows
        return layout

    for logo_lines in (9, 5, 0):
        layout = _pack(logo_lines, recent_want)
        if layout["total_rows"] <= height:
            return layout
    # それでも入らなければ最近ファイルを減らす (メニュー優先)
    for recent_visible in range(recent_want - 1, -1, -1):
        layout = _pack(0, recent_visible)
        if layout["total_rows"] <= height:
            return layout
    return _pack(0, 0)


def format_recent_label(index, path, width):
    """最近ファイルの表示ラベル。長いパスは basename を残して省略する。"""
    label = f"[{index + 1}] {path}"
    if len(label) <= width:
        return label
    base = os.path.basename(str(path).rstrip("/")) or str(path)
    short = f"[{index + 1}] .../{base}"
    if len(short) <= width:
        return short
    return short[:max(0, width)]


def explorer_name_matches(name, query):
    """ファイラーの絞り込み判定。

    ワイルドカード (* ? [..]) を含めば glob として全体一致、
    含まなければ部分一致。どちらも大文字小文字を区別しない。
    '.' 等の正規表現メタ文字はリテラルとして扱う。
    """
    if not query:
        return True
    if any(c in query for c in "*?["):
        return fnmatch.fnmatchcase(name.lower(), query.lower())
    return query.lower() in name.lower()


def sort_explorer_items(items, sort_by="name", sort_order="asc"):
    """ディレクトリ優先を保ったままソートする (降順でも dirs が先)。"""
    reverse = sort_order == "desc"
    # 同点時は名前順で安定させる
    ordered = sorted(items, key=lambda f: f["name"].lower())
    if sort_by == "mtime":
        key = lambda f: f.get("mtime", 0)
    elif sort_by == "size":
        key = lambda f: f.get("size", 0) if not f.get("is_dir") else -1
    else:
        key = lambda f: f["name"].lower()
    ordered.sort(key=key, reverse=reverse)
    # 安定ソートでディレクトリを前へ (降順の反転を受けない)
    ordered.sort(key=lambda f: not f.get("is_dir"))
    return ordered


# --- スニペット ---

DEFAULT_SNIPPETS = {
    "common": {
        "todo": "# TODO: $0",
        "fixme": "# FIXME: $0",
        "note": "# NOTE: $0",
        "hack": "# HACK: $0",
        "license": "# Copyright (c) ${1:year} ${2:name}\n# Licensed under the ${3:MIT} License.\n$0",
        "date": "${1:YYYY}-${2:MM}-${3:DD}$0",
        "sep": "# ------------------------------------------------------------\n# $0",
    },
    "python": {
        "def": "def ${1:name}(${2:args}):\n    $0",
        "class": "class ${1:Name}:\n    def __init__(self$2):\n        $0",
        "ifmain": "if __name__ == \"__main__\":\n    $0",
        "for": "for ${1:item} in ${2:items}:\n    $0",
        "try": "try:\n    $1\nexcept ${2:Exception} as e:\n    $0",
        "while": "while ${1:condition}:\n    $0",
        "with": "with open(${1:path}, \"${2:r}\") as ${3:f}:\n    $0",
        "imp": "import ${1:module}$0",
        "from": "from ${1:module} import ${2:name}$0",
        "print": "print($0)",
        "lambda": "lambda ${1:x}: $0",
        "listcomp": "[${1:expr} for ${2:item} in ${3:items}$0]",
        "dictcomp": "{${1:key}: ${2:value} for ${3:item} in ${4:items}$0}",
        "dataclass": "@dataclass\nclass ${1:Name}:\n    ${2:field}: ${3:str}$0",
        "property": "@property\ndef ${1:name}(self):\n    return self._${1:name}$0",
        "if": "if ${1:condition}:\n    $0",
        "elif": "elif ${1:condition}:\n    $0",
        "main": "def main():\n    $0\n\n\nif __name__ == \"__main__\":\n    main()",
    },
    "javascript": {
        "func": "function ${1:name}(${2:args}) {\n    $0\n}",
        "arrow": "const ${1:name} = (${2:args}) => {\n    $0\n};",
        "clog": "console.log($0);",
        "for": "for (let ${1:i} = 0; ${1:i} < ${2:length}; ${1:i}++) {\n    $0\n}",
        "forof": "for (const ${1:item} of ${2:items}) {\n    $0\n}",
        "foreach": "${1:items}.forEach((${2:item}) => {\n    $0\n});",
        "if": "if (${1:condition}) {\n    $0\n}",
        "try": "try {\n    $1\n} catch (${2:e}) {\n    $0\n}",
        "class": "class ${1:Name} {\n    constructor(${2:args}) {\n        $0\n    }\n}",
        "imp": "import ${1:name} from \"${2:module}\";$0",
        "exp": "export ${1:default} $0",
        "async": "async function ${1:name}(${2:args}) {\n    $0\n}",
        "fetch": "const ${1:res} = await fetch(${2:url});\nconst ${3:data} = await ${1:res}.json();\n$0",
        "addevent": "${1:element}.addEventListener(\"${2:click}\", (${3:e}) => {\n    $0\n});",
        "qs": "document.querySelector(\"${1:selector}\")$0",
        "qsa": "document.querySelectorAll(\"${1:selector}\")$0",
        "promise": "new Promise((resolve, reject) => {\n    $0\n})",
        "map": "${1:items}.map((${2:item}) => $0)",
    },
    "go": {
        "func": "func ${1:name}(${2:args}) {\n    $0\n}",
        "iferr": "if err != nil {\n    return $0\n}",
        "main": "package main\n\nimport \"fmt\"\n\nfunc main() {\n    $0\n}",
        "for": "for ${1:i} := 0; ${1:i} < ${2:n}; ${1:i}++ {\n    $0\n}",
        "range": "for ${1:i}, ${2:v} := range ${3:items} {\n    $0\n}",
        "if": "if ${1:condition} {\n    $0\n}",
        "struct": "type ${1:Name} struct {\n    ${2:Field} ${3:string}\n}$0",
        "interface": "type ${1:Name} interface {\n    ${2:Method}() ${3:error}\n}$0",
        "print": "fmt.Println($0)",
        "printf": "fmt.Printf(\"${1:%v}\\n\", $0)",
        "method": "func (${1:r} *${2:Type}) ${3:Method}(${4:args}) {\n    $0\n}",
        "goroutine": "go func() {\n    $0\n}()",
        "defer": "defer ${1:func}()$0",
        "switch": "switch ${1:value} {\ncase ${2:case}:\n    $0\ndefault:\n}",
    },
    "html": {
        "html5": "<!DOCTYPE html>\n<html lang=\"ja\">\n<head>\n    <meta charset=\"UTF-8\">\n    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n    <title>${1:title}</title>\n</head>\n<body>\n    $0\n</body>\n</html>",
        "div": "<div class=\"${1:class}\">\n    $0\n</div>",
        "span": "<span class=\"${1:class}\">$0</span>",
        "a": "<a href=\"${1:url}\">$0</a>",
        "img": "<img src=\"${1:src}\" alt=\"${2:alt}\">$0",
        "ul": "<ul>\n    <li>$0</li>\n</ul>",
        "ol": "<ol>\n    <li>$0</li>\n</ol>",
        "li": "<li>$0</li>",
        "table": "<table>\n    <thead>\n        <tr><th>${1:head}</th></tr>\n    </thead>\n    <tbody>\n        <tr><td>$0</td></tr>\n    </tbody>\n</table>",
        "form": "<form action=\"${1:action}\" method=\"${2:post}\">\n    $0\n    <button type=\"submit\">送信</button>\n</form>",
        "input": "<input type=\"${1:text}\" name=\"${2:name}\" placeholder=\"${3:placeholder}\">$0",
        "button": "<button type=\"${1:button}\">$0</button>",
        "script": "<script src=\"${1:src}\"></script>$0",
        "link": "<link rel=\"stylesheet\" href=\"${1:style.css}\">$0",
        "section": "<section class=\"${1:class}\">\n    $0\n</section>",
        "p": "<p>$0</p>",
    },
    "css": {
        "flex": "display: flex;\njustify-content: ${1:center};\nalign-items: ${2:center};\ngap: ${3:1rem};$0",
        "grid": "display: grid;\ngrid-template-columns: repeat(${1:3}, 1fr);\ngap: ${2:1rem};$0",
        "media": "@media (max-width: ${1:768px}) {\n    ${2:selector} {\n        $0\n    }\n}",
        "keyframes": "@keyframes ${1:name} {\n    from { $2 }\n    to { $0 }\n}",
        "center": "position: absolute;\ntop: 50%;\nleft: 50%;\ntransform: translate(-50%, -50%);$0",
        "reset": "* {\n    margin: 0;\n    padding: 0;\n    box-sizing: border-box;\n}$0",
        "var": "var(--${1:name})$0",
        "root": ":root {\n    --${1:color}: ${2:#333};\n}$0",
        "hover": "${1:selector}:hover {\n    $0\n}",
        "transition": "transition: ${1:all} ${2:0.3s} ease;$0",
        "shadow": "box-shadow: 0 ${1:2px} ${2:8px} rgba(0, 0, 0, ${3:0.1});$0",
        "radius": "border-radius: ${1:8px};$0",
    },
    "php": {
        "func": "function ${1:name}(${2:args}) {\n    $0\n}",
        "class": "class ${1:Name} {\n    public function __construct(${2:args}) {\n        $0\n    }\n}",
        "foreach": "foreach (${1:$items} as ${2:$item}) {\n    $0\n}",
        "for": "for (${1:$i} = 0; ${1:$i} < ${2:$n}; ${1:$i}++) {\n    $0\n}",
        "if": "if (${1:condition}) {\n    $0\n}",
        "try": "try {\n    $1\n} catch (${2:Exception} $e) {\n    $0\n}",
        "echo": "echo $0;",
        "vardump": "var_dump($0);",
        "method": "public function ${1:name}(${2:args}) {\n    $0\n}",
        "array": "$$${1:arr} = [\n    ${2:key} => $0,\n];",
        "pdo": "$pdo = new PDO(\"mysql:host=${1:localhost};dbname=${2:db};charset=utf8mb4\", ${3:$user}, ${4:$pass});\n$0",
        "php": "<?php\n$0",
    },
    "lua": {
        "func": "local function ${1:name}(${2:args})\n    $0\nend",
        "if": "if ${1:condition} then\n    $0\nend",
        "for": "for ${1:i} = 1, ${2:n} do\n    $0\nend",
        "forpairs": "for ${1:k}, ${2:v} in pairs(${3:table}) do\n    $0\nend",
        "foripairs": "for ${1:i}, ${2:v} in ipairs(${3:table}) do\n    $0\nend",
        "while": "while ${1:condition} do\n    $0\nend",
        "local": "local ${1:name} = $0",
        "print": "print($0)",
        "table": "local ${1:t} = {\n    $0\n}",
        "require": "local ${1:name} = require(\"${2:module}\")$0",
        "repeat": "repeat\n    $1\nuntil ${2:condition}$0",
    },
    "shell": {
        "shebang": "#!/bin/bash\nset -euo pipefail\n$0",
        "if": "if [ ${1:condition} ]; then\n    $0\nfi",
        "for": "for ${1:item} in ${2:list}; do\n    $0\ndone",
        "while": "while [ ${1:condition} ]; do\n    $0\ndone",
        "case": "case \"${1:$var}\" in\n    ${2:pattern})\n        $0\n        ;;\n    *)\n        ;;\nesac",
        "func": "${1:name}() {\n    $0\n}",
        "echo": "echo \"$0\"",
        "read": "read -r ${1:var}$0",
        "exists": "if [ -e \"${1:path}\" ]; then\n    $0\nfi",
        "dir": "cd \"$(dirname \"${BASH_SOURCE[0]}\")\" || exit 1$0",
        "args": "for arg in \"$@\"; do\n    echo \"$arg\"\ndone$0",
        "trap": "trap '${1:cleanup}' EXIT$0",
    },
    "c": {
        "main": "#include <stdio.h>\n\nint main(void) {\n    $0\n    return 0;\n}",
        "for": "for (int ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n    $0\n}",
        "if": "if (${1:condition}) {\n    $0\n}",
        "printf": "printf(\"${1:%d}\\n\", $0);",
        "include": "#include <${1:stdio.h}>$0",
        "struct": "typedef struct {\n    ${1:int} ${2:field};\n} ${3:Name};$0",
        "func": "${1:void} ${2:name}(${3:void}) {\n    $0\n}",
        "while": "while (${1:condition}) {\n    $0\n}",
        "switch": "switch (${1:value}) {\n    case ${2:1}:\n        $0\n        break;\n    default:\n        break;\n}",
        "malloc": "${1:int} *${2:ptr} = malloc(sizeof(${1:int}) * ${3:n});\nif (!${2:ptr}) return ${4:1};\n$0\nfree(${2:ptr});",
        "guard": "#ifndef ${1:HEADER_H}\n#define ${1:HEADER_H}\n\n$0\n\n#endif /* ${1:HEADER_H} */",
    },
    "cpp": {
        "main": "#include <iostream>\n\nint main() {\n    $0\n    return 0;\n}",
        "for": "for (int ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n    $0\n}",
        "forrange": "for (const auto& ${1:item} : ${2:items}) {\n    $0\n}",
        "if": "if (${1:condition}) {\n    $0\n}",
        "cout": "std::cout << $0 << std::endl;",
        "include": "#include <${1:iostream}>$0",
        "class": "class ${1:Name} {\npublic:\n    ${1:Name}(${2:args});\n    $0\nprivate:\n};",
        "struct": "struct ${1:Name} {\n    ${2:int} ${3:field};\n};$0",
        "func": "${1:void} ${2:name}(${3:args}) {\n    $0\n}",
        "vector": "std::vector<${1:int}> ${2:v};$0",
        "lambda": "auto ${1:f} = [${2:&}](${3:args}) {\n    $0\n};",
        "namespace": "namespace ${1:name} {\n$0\n}  // namespace ${1:name}",
        "guard": "#pragma once\n\n$0",
    },
    "java": {
        "main": "public class ${1:Main} {\n    public static void main(String[] args) {\n        $0\n    }\n}",
        "class": "public class ${1:Name} {\n    $0\n}",
        "method": "public ${1:void} ${2:name}(${3:args}) {\n    $0\n}",
        "for": "for (int ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n    $0\n}",
        "foreach": "for (${1:String} ${2:item} : ${3:items}) {\n    $0\n}",
        "if": "if (${1:condition}) {\n    $0\n}",
        "try": "try {\n    $1\n} catch (${2:Exception} e) {\n    $0\n}",
        "sout": "System.out.println($0);",
        "scanner": "Scanner ${1:sc} = new Scanner(System.in);\n$0",
        "arraylist": "ArrayList<${1:String}> ${2:list} = new ArrayList<>();$0",
    },
    "rust": {
        "main": "fn main() {\n    $0\n}",
        "func": "fn ${1:name}(${2:args}) {\n    $0\n}",
        "for": "for ${1:item} in ${2:items} {\n    $0\n}",
        "if": "if ${1:condition} {\n    $0\n}",
        "match": "match ${1:value} {\n    ${2:pattern} => $0,\n    _ => {}\n}",
        "struct": "struct ${1:Name} {\n    ${2:field}: ${3:String},\n}$0",
        "impl": "impl ${1:Name} {\n    fn ${2:new}() -> Self {\n        $0\n    }\n}",
        "println": "println!(\"${1:\\{\\}}\", $0);",
        "let": "let ${1:name} = $0;",
        "letmut": "let mut ${1:name} = $0;",
    },
    "ruby": {
        "def": "def ${1:name}(${2:args})\n  $0\nend",
        "class": "class ${1:Name}\n  def initialize(${2:args})\n    $0\n  end\nend",
        "if": "if ${1:condition}\n  $0\nend",
        "each": "${1:items}.each do |${2:item}|\n  $0\nend",
        "puts": "puts $0",
        "require": "require \"${1:library}\"$0",
        "begin": "begin\n  $1\nrescue ${2:StandardError} => e\n  $0\nend",
        "attr": "attr_accessor :${1:name}$0",
    },
    "markdown": {
        "link": "[${1:text}](${2:url})$0",
        "img": "![${1:alt}](${2:src})$0",
        "code": "```${1:lang}\n$0\n```",
        "table": "| ${1:head} | ${2:head} |\n| --- | --- |\n| $0 |  |",
        "h1": "# ${1:title}\n\n$0",
        "quote": "> $0",
        "task": "- [ ] $0",
        "bold": "**${1:text}**$0",
    },
    "makefile": {
        "all": "all: ${1:target}\n$0",
        "target": "${1:target}:\n\t$0",
        "phony": ".PHONY: ${1:all}\n$0",
        "var": "${1:CC} = ${2:gcc}$0",
        "clean": "clean:\n\trm -f ${1:*.o}$0",
        "test": "test:\n\t${1:pytest}$0",
    },
}

# 拡張子 -> スニペットの言語キー
SNIPPET_LANGUAGE_BY_EXT = {
    ".py": "python", ".pyi": "python", ".pyw": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "javascript", ".mts": "javascript", ".cts": "javascript",
    ".jsx": "javascript", ".tsx": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".c": "c", ".h": "c",
    ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp",
    ".hh": "cpp", ".hxx": "cpp",
    ".java": "java",
    ".rb": "ruby",
    ".php": "php",
    ".lua": "lua",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell",
    ".html": "html", ".htm": "html", ".vue": "html",
    ".css": "css", ".scss": "css", ".sass": "css", ".less": "css",
    ".md": "markdown", ".markdown": "markdown",
    ".mk": "makefile",
}

# 拡張子を持たないファイル名 -> スニペットの言語キー
SNIPPET_LANGUAGE_BY_FILENAME = {
    "Makefile": "makefile",
    "makefile": "makefile",
    "GNUmakefile": "makefile",
    ".bashrc": "shell",
    ".zshrc": "shell",
    ".bash_profile": "shell",
    ".zprofile": "shell",
}


def snippet_language_for_filename(filename):
    """ファイル名からスニペットの言語キーを返す。判定できなければ None。"""
    if not filename or not isinstance(filename, str):
        return None
    base = os.path.basename(filename)
    if base in SNIPPET_LANGUAGE_BY_FILENAME:
        return SNIPPET_LANGUAGE_BY_FILENAME[base]
    ext = os.path.splitext(base)[1].lower()
    return SNIPPET_LANGUAGE_BY_EXT.get(ext)


# common スニペット (# コメント) を言語のコメント記法に合わせるための表。
# JS/CSS/HTML 等で "# TODO" をそのまま挿入すると構文エラーになるため、
# get_snippets() が言語に応じて変換する。値が None の言語は # のまま。
_SNIPPET_COMMENT_STYLE = {
    "javascript": ("// ", ""),
    "go": ("// ", ""),
    "php": ("// ", ""),
    "c": ("// ", ""),
    "cpp": ("// ", ""),
    "java": ("// ", ""),
    "rust": ("// ", ""),
    "lua": ("-- ", ""),
    "css": ("/* ", " */"),
    "html": ("<!-- ", " -->"),
    "markdown": ("<!-- ", " -->"),
}


def _common_snippets_for_language(language):
    """common スニペットを language のコメント記法に変換して返す。"""
    common = dict(DEFAULT_SNIPPETS.get("common", {}))
    style = _SNIPPET_COMMENT_STYLE.get(language)
    if not style:
        return common
    prefix, suffix = style
    converted = {}
    for trigger, body in common.items():
        lines = []
        for line in body.split("\n"):
            if line.startswith("# "):
                lines.append(prefix + line[2:] + suffix)
            elif line.startswith("#"):
                lines.append(prefix + line[1:].lstrip() + suffix)
            else:
                lines.append(line)
        converted[trigger] = "\n".join(lines)
    return converted


def get_snippets(config_snippets, language=None):
    """デフォルトとユーザー設定をマージしたスニペット辞書を返す。

    config_snippets は {"common": {トリガー: 本文}, "python": {...}} 形式。
    言語固有のものが common を上書きする。common のコメント系スニペット
    (todo 等) は言語のコメント記法に変換される。型の合わないユーザー
    定義 (文字列でないトリガー/本文) は無視する。
    """
    merged = _common_snippets_for_language(language)
    if language:
        merged.update(DEFAULT_SNIPPETS.get(language, {}))
    if isinstance(config_snippets, dict):
        for section in ("common", language):
            if not section:
                continue
            entries = config_snippets.get(section)
            if isinstance(entries, dict):
                for trigger, body in entries.items():
                    if isinstance(trigger, str) and trigger \
                            and isinstance(body, str):
                        merged[trigger] = body
    return merged


# トリガーの直前にあると「単語の途中」とみなして展開しない文字。
# 例: xdef (識別子の一部) / obj.def (メンバー) / my-def (ハイフン語の一部)
#     #todo (コメント記号直後) / <div (タグ名) / :hover (擬似クラス)
_SNIPPET_GUARD_BEFORE = set("._-#$</:@\\")
# トリガーの直後にあると単語の途中とみなす文字 (def|x, def-x, def.x)
_SNIPPET_GUARD_AFTER = set("_-.")


def find_snippet_trigger(line, cursor_x, triggers):
    """カーソル直前のスニペットトリガーを探す。

    戻り値は (トリガー, 開始列) または None。ハイフン入りのトリガー
    (my-snip 等) に対応し、単語の途中では展開しない。
    """
    if not isinstance(line, str) or not triggers:
        return None
    cursor_x = max(0, min(cursor_x, len(line)))
    if cursor_x < len(line):
        nxt = line[cursor_x]
        if nxt.isalnum() or nxt in _SNIPPET_GUARD_AFTER:
            return None
    before = line[:cursor_x]
    # 長いトリガーを優先する (my-snip と snip の両方がある場合など)
    candidates = sorted(
        (t for t in triggers if isinstance(t, str) and t),
        key=len, reverse=True)
    for trigger in candidates:
        if not before.endswith(trigger):
            continue
        start_x = cursor_x - len(trigger)
        if start_x > 0:
            prev = line[start_x - 1]
            if prev.isalnum() or prev in _SNIPPET_GUARD_BEFORE:
                continue
        return trigger, start_x
    return None


# $$ / \$ はリテラルの $、${1|a,b|} は選択肢 (先頭が既定値)、
# ${1:${2:x}} のような入れ子プレースホルダも1トークンとして読む
_SNIPPET_TOKEN_RE = re.compile(
    r"\$\$|\\\$|\$\{(\d+)(?:\|((?:\\.|[^}])*)\|"
    r"|:((?:\\.|\$\{[^}]*\}|[^}])*))?\}|\$(\d+)")


def _unescape_snippet_default(text):
    """${1:\\{\\}} のようなデフォルト値中のエスケープを戻す。

    入れ子の ${2:x} はその既定値 x に平坦化する (内側のタブストップ
    までは作らないが、記号がそのまま残るよりはましなため)。
    """
    text = re.sub(r"\$\{\d+(?::([^}]*))?\}",
                  lambda m: m.group(1) or "", text)
    return re.sub(r"\\([{} \\$|,])", r"\1", text)


def _snippet_choice_default(text):
    """${1|a,b,c|} の選択肢文字列から先頭の選択肢を取り出す。"""
    parts = []
    current = []
    i = 0
    while i < len(text or ""):
        char = text[i]
        if char == "\\" and i + 1 < len(text):
            current.append(text[i + 1])
            i += 2
            continue
        if char == ",":
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
        i += 1
    parts.append("".join(current))
    return parts[0] if parts else ""


def _reindent_snippet_body(body, tab_width, use_soft_tabs):
    """スニペット本文のインデント単位を設定のタブ幅に合わせる。

    本文中の行頭スペースの最小単位 (2 or 4 等) を1レベルとみなし、
    tab_width スペース (use_soft_tabs=False ならタブ1文字) に置き換える。
    """
    counts = []
    for line in body.split("\n"):
        stripped = line.lstrip(" ")
        if stripped and len(line) > len(stripped):
            counts.append(len(line) - len(stripped))
    if not counts:
        return body
    source_unit = min(counts)
    if source_unit > 4:
        source_unit = 4
    if use_soft_tabs:
        width = tab_width if isinstance(tab_width, int) \
            and not isinstance(tab_width, bool) else 4
        unit = " " * max(1, min(width, 16))
    else:
        unit = "\t"
    out_lines = []
    for line in body.split("\n"):
        stripped = line.lstrip(" ")
        indent_len = len(line) - len(stripped)
        if indent_len and stripped:
            levels, rest = divmod(indent_len, source_unit)
            line = unit * levels + " " * rest + stripped
        out_lines.append(line)
    return "\n".join(out_lines)


def expand_snippet_detailed(body, indent="", tab_width=None,
                            use_soft_tabs=True):
    """スニペット本文を展開し、ミラー付きタブストップ群も返す。

    戻り値は (行リスト, グループリスト)。グループは
    {"number": 番号, "positions": [(行オフセット, 列, 長さ), ...],
     "text": デフォルト文字列} で、同じ番号の出現 (ミラー) を全て含む。
    順序は $1, $2, ..., $0。$$ はリテラルの $ になる。
    tab_width を渡すと本文のインデント単位を設定に合わせる
    (use_soft_tabs=False ならタブ)。2行目以降には indent を付ける。
    """
    if not isinstance(body, str):
        return [""], []
    if tab_width is not None or not use_soft_tabs:
        body = _reindent_snippet_body(body, tab_width, use_soft_tabs)
    # 1周目: 番号ごとの正規デフォルト (最初に現れた空でないもの) を決める
    canonical = {}
    parsed_lines = []
    for raw_line in body.split("\n"):
        tokens = []
        pos = 0
        for m in _SNIPPET_TOKEN_RE.finditer(raw_line):
            if m.start() > pos:
                tokens.append(("text", raw_line[pos:m.start()]))
            if m.group(0) in ("$$", "\\$"):
                tokens.append(("text", "$"))
            else:
                number = int(m.group(1) or m.group(4))
                if m.group(2) is not None:
                    default = _snippet_choice_default(m.group(2))
                else:
                    default = _unescape_snippet_default(m.group(3) or "")
                tokens.append(("stop", number, default))
                if default and not canonical.get(number):
                    canonical[number] = default
            pos = m.end()
        if pos < len(raw_line):
            tokens.append(("text", raw_line[pos:]))
        parsed_lines.append(tokens)
    # 2周目: 行を組み立て、出現位置を全て記録する
    groups = {}
    lines = []
    for dy, tokens in enumerate(parsed_lines):
        out = indent if dy > 0 else ""
        for token in tokens:
            if token[0] == "text":
                out += token[1]
            else:
                _, number, _default = token
                text = canonical.get(number, "")
                group = groups.setdefault(
                    number, {"number": number, "positions": [], "text": text})
                group["positions"].append((dy, len(out), len(text)))
                out += text
        lines.append(out)
    ordered = [groups[n] for n in sorted(groups, key=lambda n: (n == 0, n))]
    return lines, ordered


def expand_snippet(body, indent="", tab_width=None, use_soft_tabs=True):
    """スニペット本文を展開する。

    $1..$9 / ${1:デフォルト} / $0 のタブストップを処理し、
    (行リスト, タブストップ位置リスト) を返す。位置は (行オフセット,
    列, デフォルト文字列の長さ) で、$1, $2, ..., $0 の順 (ミラーの
    2つ目以降の出現は含まない)。2行目以降には indent を付ける。
    """
    lines, groups = expand_snippet_detailed(
        body, indent=indent, tab_width=tab_width,
        use_soft_tabs=use_soft_tabs)
    return lines, [group["positions"][0] for group in groups]


# --- ミニマップ ---

def minimap_rows(lines, height, width):
    """バッファ全体を height 行 x width 列の縮小表示文字列にする。

    各行は、対応する範囲の行のうち最も長いものの長さを
    ブロック文字の密度で表す。空行は空白。
    """
    if height <= 0 or width <= 0:
        return []
    total = len(lines)
    rows = []
    for r in range(height):
        if total <= height:
            # 行数が表示高さ以下なら1行=1行で対応させ、残りは空白にする
            # (1行ファイルで全行が同じ内容で埋まるのを防ぐ)
            segment = lines[r:r + 1] if r < total else []
        else:
            start = r * total // height
            end = max(start + 1, (r + 1) * total // height)
            segment = lines[start:end]
        if not segment or all(not line.strip() for line in segment):
            rows.append("")
            continue
        # 全角は2セル分として数える (len だと全角行が半分の長さになる)
        max_len = max(get_string_display_width(line) for line in segment)
        # 80セルで全幅になるようにスケール
        filled = max(1, min(width, round(max_len / 80 * width)))
        rows.append("▮" * filled)
    return rows


def minimap_visible_range(total_lines, scroll_offset, edit_height, minimap_height):
    """ミニマップ上で現在の表示範囲に対応する行範囲 (start, end) を返す。

    minimap_rows と同じ対応付けにする: 行数がミニマップ高さ以下なら
    1行=1行、それ以外は比例配分。スクロール位置は範囲内にクランプする。
    """
    if total_lines <= 0 or minimap_height <= 0:
        return (0, 0)
    scroll_offset = max(0, min(scroll_offset, total_lines - 1))
    edit_height = max(1, edit_height)
    if total_lines <= minimap_height:
        start = scroll_offset
        end = min(total_lines - 1, scroll_offset + edit_height - 1)
        return (start, max(start, end))
    start = scroll_offset * minimap_height // total_lines
    # 表示最終行 (排他的終端-1) の行で決める。終端そのままだと
    # 次のミニマップ行までハイライトして1行ずれる。
    last_visible = min(total_lines - 1, scroll_offset + edit_height - 1)
    end = last_visible * minimap_height // total_lines
    return (max(0, start), min(minimap_height - 1, max(start, end)))


# --- タブ並び替え ---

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


# --- 正規表現検索 ---

# ライブ検索の安全上限。件数・行長・時間のどれかを超えたら打ち切り、
# 「部分結果」であることを呼び出し側へ伝える (フリーズ防止)。
SEARCH_MATCH_LIMIT = 10000
REPLACE_ALL_MATCH_LIMIT = 100000
SEARCH_TIMEOUT_SEC = 0.5
REPLACE_ALL_TIMEOUT_SEC = 5.0
SEARCH_MAX_LINE_LENGTH = 200000
SEARCH_MAX_QUERY_LENGTH = 1000


class SearchTimeout(Exception):
    """検索の時間上限を超えたときに送出する内部例外。"""


@contextlib.contextmanager
def search_time_limit(seconds):
    """seconds 秒で SearchTimeout を送出する (Unix・メインスレッドのみ)。

    Python の re はタイムアウトを持たないため SIGALRM で割り込む。
    (a+)+$ のような破滅的バックトラッキングでも UI が固まり続けない。
    シグナルが使えない環境では何もしない (件数・行長上限のみで守る)。
    """
    if (not seconds or seconds <= 0
            or not hasattr(signal, "setitimer")
            or threading.current_thread() is not threading.main_thread()):
        yield
        return
    previous_handler = signal.getsignal(signal.SIGALRM)
    try:
        previous_timer = signal.getitimer(signal.ITIMER_REAL)
    except (ValueError, OSError):
        previous_timer = (0.0, 0.0)

    def _handler(signum, frame):
        raise SearchTimeout()

    signal.signal(signal.SIGALRM, _handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        # 元々タイマーが張られていた場合は概ね復元する
        if previous_timer and previous_timer[0] > 0:
            signal.setitimer(signal.ITIMER_REAL,
                             previous_timer[0], previous_timer[1])


def _is_cjk_char(char):
    """日本語・中国語・韓国語の文字か (単語境界の扱いを変えるため)。"""
    if not char:
        return False
    code = ord(char)
    return (0x3040 <= code <= 0x30FF      # ひらがな・カタカナ
            or 0x3400 <= code <= 0x4DBF   # CJK拡張A
            or 0x4E00 <= code <= 0x9FFF   # CJK統合漢字
            or 0xF900 <= code <= 0xFAFF   # CJK互換漢字
            or 0xAC00 <= code <= 0xD7AF   # ハングル
            or 0xFF66 <= code <= 0xFF9D)  # 半角カタカナ


def _escape_edge_char(esc):
    """\\d 等のエスケープが表す端の文字の代表を返す。

    \\w \\d は単語文字、\\s は空白 (境界条件なし)、
    \\W \\D \\S は何にでもなり得るので不明 (None)。
    \\b \\B \\A \\Z はゼロ幅なので境界条件を足さない (None)。
    """
    if esc in "wd":
        return "a"
    if esc == "s":
        return " "
    if esc in "WDSbBAZz":
        return None
    if esc == "n":
        return "\n"
    if esc == "t":
        return "\t"
    if esc == "r":
        return "\r"
    return esc


def _class_edge_char(class_body):
    """[...] の中身から端の文字の代表を推定する。不明なら None。

    単語文字を含み得るクラス ([a-z], [\\w-], [0-9] 等) は単語文字
    として、記号だけのクラス ([+-]) はその記号として扱う。
    否定クラス [^...] は何にでもなり得るので不明。
    """
    if not class_body or class_body.startswith("^"):
        return None
    body = class_body
    if "\\w" in body or "\\d" in body:
        return "a"
    if "\\s" in body and len(body) == 2:
        return " "
    # 範囲 a-z / A-Z / 0-9 や英数字そのものがあれば単語文字
    if re.search(r"[A-Za-z0-9]-[A-Za-z0-9]", body):
        return "a"
    plain = re.sub(r"\\.", "", body)
    if any(c.isalnum() or c == "_" for c in plain):
        return "a"
    if plain:
        return plain[0]
    m = re.search(r"\\(.)", body)
    return _escape_edge_char(m.group(1)) if m else None


def _split_top_level_alternation(text):
    """最上位の | で分割する (グループ/クラス/エスケープ内は除く)。"""
    parts = []
    depth = 0
    in_class = False
    current = []
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\\" and i + 1 < len(text):
            current.append(text[i:i + 2])
            i += 2
            continue
        if in_class:
            if char == "]":
                in_class = False
        elif char == "[":
            in_class = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "|" and depth == 0:
            parts.append("".join(current))
            current = []
            i += 1
            continue
        current.append(char)
        i += 1
    parts.append("".join(current))
    return parts


def _edge_kind(edge_char):
    if edge_char is None:
        return None
    if edge_char.isspace() or _is_cjk_char(edge_char):
        return "none"
    if edge_char == "_" or edge_char.isalnum():
        return "word"
    return ("symbol", edge_char)


def _whole_word_edge_char(query, regex_mode, at_start):
    """クエリの端の文字を推定する。不明なら None (境界条件なし)。

    正規表現では文字クラス・インライン フラグ・先読み/後読み・
    選択肢 (foo|bar!) の端の種類が枝ごとに違う場合も扱う。
    枝ごとに端の種類が食い違う場合は、片方の枝を誤って弾かない
    よう境界条件なし (None) にする。
    """
    if not query:
        return None
    if not regex_mode:
        return query[0] if at_start else query[-1]
    branches = _split_top_level_alternation(query)
    if len(branches) > 1:
        edges = [_whole_word_edge_char(b, True, at_start)
                 for b in branches]
        kinds = {_edge_kind(e) for e in edges}
        if len(kinds) == 1 and None not in kinds:
            return edges[0]
        return None
    text = query
    if at_start:
        # アンカーとインラインフラグ (?i) / (?i:...) を剥がす
        while True:
            if text.startswith("^"):
                text = text[1:]
                continue
            m = re.match(r"\(\?[aiLmsux]*(?:-[aiLmsux]*)?([:)])", text)
            if m:
                if m.group(1) == ")":
                    text = text[m.end():]
                    continue
                text = text[m.end():]
                break
            break
        for prefix in ("(?:", "(?P<", "("):
            if text.startswith(prefix):
                text = text[len(prefix):]
                if prefix == "(?P<":
                    close = text.find(">")
                    if close == -1:
                        return None
                    text = text[close + 1:]
                break
        else:
            if text.startswith(("(?=", "(?!", "(?<=", "(?<!")):
                # 先読み/後読みで始まる場合は既に条件が付いている
                return None
        if not text:
            return None
        if text[0] == "\\" and len(text) > 1:
            return _escape_edge_char(text[1])
        if text[0] == "[":
            close = text.find("]", 1)
            if close == -1:
                return None
            return _class_edge_char(text[1:close])
        if text[0] in ".({|*+?":
            return None
        return text[0]
    # 末尾: 先読みで終わる場合は既に条件が付いている
    if re.search(r"\(\?[=!][^()]*\)$", text):
        return None
    while text.endswith("$") and not text.endswith("\\$"):
        text = text[:-1]
    # 末尾の量化子・グループ閉じは端の文字ではないので剥がす
    while text and ((text[-1] in "+*?"
                      and not text.endswith("\\" + text[-1]))
                     or text[-1] == ")"):
        text = text[:-1]
    if text.endswith("}") and "{" in text:
        # {m,n} 量化子。ただし \{ のようなリテラルは除く
        open_idx = text.rindex("{")
        if re.fullmatch(r"\{\d*(,\d*)?\}", text[open_idx:]):
            text = text[:open_idx]
            while text and text[-1] == ")":
                text = text[:-1]
    if not text:
        return None
    if text.endswith("]") and "[" in text:
        open_idx = text.rindex("[")
        # \] リテラルでないこと
        if open_idx == 0 or text[open_idx - 1] != "\\":
            return _class_edge_char(text[open_idx + 1:-1])
    if len(text) >= 2 and text[-2] == "\\":
        # 末尾文字の直前のバックスラッシュが奇数個ならエスケープ
        prefix = text[:-1]
        backslashes = len(prefix) - len(prefix.rstrip("\\"))
        if backslashes % 2 == 1:
            return _escape_edge_char(text[-1])
        return "\\"
    if text[-1] in ".}|":
        return None
    return text[-1]


def _whole_word_assertion(edge_char, at_start):
    """単語単位検索の境界アサーションを返す。

    - CJK の端: 日本語には空白区切りがないため境界条件を付けない
      (「私は猫が好き」の 猫 が単語単位でも見つかる)。
    - 英数字・_ の端: 前後が単語文字なら不可 (通常の \\b 相当)。
    - 記号の端 (C++ の +、-foo の - など): 前後が単語文字か同じ記号
      なら不可。括弧や空白に隣接する場合は可。
    """
    if not edge_char or edge_char.isspace() or _is_cjk_char(edge_char):
        return ""
    if edge_char == "_" or edge_char.isalnum():
        return r"(?<!\w)" if at_start else r"(?!\w)"
    escaped = re.escape(edge_char)
    if at_start:
        return r"(?<![\w" + escaped + r"])"
    return r"(?![\w" + escaped + r"])"


def compile_search_pattern(query, regex_mode, case_sensitive=False,
                           whole_word=False):
    """検索パターンをコンパイルする。(pattern, error) を返す。

    regex_mode が False ならクエリをリテラルとして扱う。
    case_sensitive が False なら大文字小文字を区別しない（従来動作）。
    whole_word が True なら単語境界で囲む (日本語・記号対応)。
    """
    if query is None:
        query = ""
    if len(query) > SEARCH_MAX_QUERY_LENGTH:
        return None, f"query too long (max {SEARCH_MAX_QUERY_LENGTH} chars)"
    source = query if regex_mode else re.escape(query)
    if whole_word and query:
        # (?i) 等の全体フラグは (?:...) で包むと先頭でなくなり
        # エラーになるため、境界アサーションの外へ持ち上げる
        flag_prefix = ""
        if regex_mode:
            m = re.match(r"(\(\?[aiLmsux]*(?:-[aiLmsux]*)?\))", source)
            if m:
                flag_prefix = m.group(1)
                source = source[m.end():]
        source = (flag_prefix + _whole_word_assertion(
                      _whole_word_edge_char(query, regex_mode, True), True)
                  + r"(?:" + source + r")"
                  + _whole_word_assertion(
                      _whole_word_edge_char(query, regex_mode, False), False))
    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        return re.compile(source, flags), None
    except re.error as e:
        return None, str(e)


def find_all_matches_limited(lines, pattern, limit=SEARCH_MATCH_LIMIT,
                             timeout=SEARCH_TIMEOUT_SEC,
                             max_line_length=SEARCH_MAX_LINE_LENGTH):
    """全マッチを探す。(results, truncated, timed_out, skipped) を返す。

    results は (y, start, end) のリストで最大 limit 件。limit を超える
    マッチがある・時間上限を超えた・長すぎる行を飛ばした場合は
    truncated / timed_out / skipped でその旨を伝える。置換系は
    truncated な結果を「全部」として扱ってはいけない。
    """
    results = []
    skipped = 0
    if limit is None or limit < 0:
        limit = SEARCH_MATCH_LIMIT
    try:
        with search_time_limit(timeout):
            for y, line in enumerate(lines):
                if max_line_length and len(line) > max_line_length:
                    skipped += 1
                    continue
                for match in pattern.finditer(line):
                    if len(results) >= limit:
                        return results, True, False, skipped
                    results.append((y, match.start(), match.end()))
    except SearchTimeout:
        return results, True, True, skipped
    return results, False, False, skipped


def find_all_matches(lines, pattern, limit=SEARCH_MATCH_LIMIT,
                     timeout=SEARCH_TIMEOUT_SEC):
    """lines 中の全マッチを (y, start, end) のリストで返す (上限付き)。"""
    return find_all_matches_limited(
        lines, pattern, limit=limit, timeout=timeout)[0]


def next_match_index(current, total, direction=1):
    """次のマッチ番号を返す（末尾/先頭で回り込む）。total=0 なら -1。"""
    if total <= 0:
        return -1
    if current < 0:
        return 0 if direction >= 0 else total - 1
    return (current + direction) % total


def nearest_match_index(results, y, x, direction=1, strict=False):
    """(y, x) 以降 (direction<0 なら以前) の最初のマッチ番号を返す。

    なければ反対端へ回り込む。results が空なら -1。
    strict=True なら (y, x) ちょうどのマッチは含めない。
    """
    if not results:
        return -1
    if direction >= 0:
        for i, (my, start, _end) in enumerate(results):
            if (my, start) > (y, x) or (not strict and (my, start) == (y, x)):
                return i
        return 0
    for i in range(len(results) - 1, -1, -1):
        my, start, _end = results[i]
        if (my, start) < (y, x) or (not strict and (my, start) == (y, x)):
            return i
    return len(results) - 1


def next_match_after_replace(results, threshold_y, threshold_x,
                             replaced_span=None, strict=False):
    """1件置換後に次に選択すべきマッチ番号を返す。なければ -1。

    threshold は置換後のテキスト末尾位置。それより前 (置換結果の
    内側を含む) のマッチは飛ばすので foo->foofoo でも同じ場所を
    繰り返し置換しない。末尾までなければ回り込まず -1 を返す
    (置換で生まれたマッチを際限なく置換し続けないため。
    先頭へ戻りたい場合は Ctrl+N で回り込める)。
    strict=True なら threshold ちょうどのマッチも飛ばす
    (ゼロ幅マッチへの挿入直後、その位置は同じ文字の直前なので)。
    """
    if not results:
        return -1
    for i, (my, start, end) in enumerate(results):
        pos = (my, start)
        threshold = (threshold_y, threshold_x)
        if pos > threshold or (pos == threshold and not strict):
            if replaced_span is not None and (my, start, end) == replaced_span:
                continue
            return i
    return -1


def parse_command_args_detailed(rest):
    """検索系コマンドの引数を解釈する。(args, error) を返す。

    shlex と違いバックスラッシュを保持するので :find \\d+ が
    そのまま正規表現として渡る。空白を含む引数は '...' か "..."
    で囲む。二重引用符の中では \\" と \\\\ だけをエスケープとして
    扱い、\\d や \\n はそのまま残す。空の引数は "" で表せる。
    戻り値の各要素は (文字列, 引用符で囲まれていたか)。
    引用符付きの '-r' 等をフラグと区別するために使う。
    """
    args = []
    current = []
    started = False
    quoted = False
    in_single = False
    in_double = False
    text = rest or ""
    i = 0
    while i < len(text):
        char = text[i]
        if in_single:
            if char == "'":
                in_single = False
            else:
                current.append(char)
        elif in_double:
            if char == '"':
                in_double = False
            elif char == "\\" and i + 1 < len(text) and text[i + 1] in '"\\':
                current.append(text[i + 1])
                i += 1
            else:
                current.append(char)
        elif char in " \t":
            if started:
                args.append(("".join(current), quoted))
                current = []
                started = False
                quoted = False
        elif char == "'":
            in_single = True
            started = True
            quoted = True
        elif char == '"':
            in_double = True
            started = True
            quoted = True
        else:
            current.append(char)
            started = True
        i += 1
    if in_single or in_double:
        return [], "Unterminated quote in command arguments."
    if started:
        args.append(("".join(current), quoted))
    return args, None


def parse_command_args(rest):
    """parse_command_args_detailed の文字列だけ版。"""
    detailed, error = parse_command_args_detailed(rest)
    return [text for text, _quoted in detailed], error


# --- 検索履歴 ---

SEARCH_HISTORY_LIMIT = 50


def normalize_search_history_entry(entry):
    """履歴1件を {query, regex, case_sensitive, whole_word} に正規化。

    旧形式 (文字列だけ) はトグル不明として None を入れる。
    不正な要素は None を返す。
    """
    if isinstance(entry, str):
        if not entry:
            return None
        return {"query": entry, "regex": None,
                "case_sensitive": None, "whole_word": None}
    if isinstance(entry, dict):
        query = entry.get("query")
        if not isinstance(query, str) or not query:
            return None
        def _flag(key):
            value = entry.get(key)
            return value if isinstance(value, bool) else None
        return {"query": query, "regex": _flag("regex"),
                "case_sensitive": _flag("case_sensitive"),
                "whole_word": _flag("whole_word")}
    return None


def load_search_history_entries(path):
    """検索履歴 (新しい順、トグル付き dict のリスト) を返す。"""
    data = _load_json(path, [])
    if not isinstance(data, list):
        return []
    entries = []
    seen = set()
    for raw in data:
        entry = normalize_search_history_entry(raw)
        if entry is None or entry["query"] in seen:
            continue
        seen.add(entry["query"])
        entries.append(entry)
        if len(entries) >= SEARCH_HISTORY_LIMIT:
            break
    return entries


def load_search_history(path):
    """検索履歴（新しい順の文字列リスト）を返す。壊れていれば空。"""
    return [e["query"] for e in load_search_history_entries(path)]


def add_search_history_entry(path, query, regex=None,
                             case_sensitive=None, whole_word=None,
                             limit=SEARCH_HISTORY_LIMIT):
    """検索語とトグル状態を履歴の先頭に追加して保存し、全件を返す。

    同じ語が既にあれば先頭へ繰り上げ、トグルは新しい値で更新する
    (None のトグルは既存値を保持)。前後の空白は保持する。
    """
    entries = load_search_history_entries(path)
    if not query:
        return entries
    old = next((e for e in entries if e["query"] == query), None)
    entries = [e for e in entries if e["query"] != query]
    def _pick(value, key):
        if isinstance(value, bool):
            return value
        return old[key] if old else None
    entries.insert(0, {
        "query": query,
        "regex": _pick(regex, "regex"),
        "case_sensitive": _pick(case_sensitive, "case_sensitive"),
        "whole_word": _pick(whole_word, "whole_word"),
    })
    entries = entries[:limit]
    _save_json(path, entries)
    return entries


def add_search_history(path, query, limit=SEARCH_HISTORY_LIMIT,
                       regex=None, case_sensitive=None, whole_word=None):
    """検索語を履歴の先頭に追加して保存し、新しい履歴 (文字列) を返す。

    トグルを渡せば一緒に保存される (呼び戻し時に復元するため)。
    """
    entries = add_search_history_entry(
        path, query, regex=regex, case_sensitive=case_sensitive,
        whole_word=whole_word, limit=limit)
    return [e["query"] for e in entries]


# --- ファイル横断検索 (:grep) ---
#
# rg 経路と Python 経路で結果が食い違わないよう、方針を統一する:
# - 結果は「マッチ1件」単位 (同じ行に複数あれば複数件)。列は文字単位。
# - 隠しファイル/隠しディレクトリ・.env系・バイナリ・1MB超・
#   シンボリックリンク・UTF-8で読めないファイルは除外。
#   __pycache__/node_modules/.venv/venv も除外。
# - .gitignore はどちらの経路でも尊重しない (rg には --no-ignore)。
# - rg は候補行の列挙だけに使い、最終的なマッチ判定・列計算は
#   Python のパターンで行う。単語単位や大文字小文字の判定も
#   Python 側に寄せるので、方言差で結果が変わらない。
#   Python 固有の正規表現 (先読み・後方参照等) は最初から Python 走査。

GREP_RESULT_LIMIT = 500
GREP_MAX_FILE_SIZE = 1024 * 1024
GREP_TIMEOUT_SEC = 5.0
_GREP_SKIP_DIRS = {"__pycache__", "node_modules", ".venv", "venv"}


def _is_secret_filename(name):
    return name == ".env" or name.startswith(".env.")


def _grep_rel_path_skipped(rel):
    """相対パスが grep 対象外か (隠し・除外ディレクトリ・.env系)。"""
    parts = rel.replace(os.sep, "/").split("/")
    for part in parts[:-1]:
        if part.startswith(".") and part not in (".", ".."):
            return True
        if part in _GREP_SKIP_DIRS:
            return True
    name = parts[-1] if parts else ""
    return name.startswith(".") or _is_secret_filename(name)


def parse_grep_command(rest):
    """`:grep` の引数文字列を解釈する。

    戻り値: (options dict, error)。options は query / regex /
    case_sensitive / whole_word。デフォルトはリテラル・大文字小文字を
    区別しない。-r/--regex、-s/--case-sensitive、-w/--whole-word、
    `--` 以降はそのまま検索語。'-r' のように引用符で囲めば
    フラグではなくリテラルの検索語になる。バックスラッシュは保持する
    (parse_command_args 参照) ので :grep -r \\d+ がそのまま使える。
    空白を含む検索語は引用符で囲むか、そのまま続けて書く
    (単語間の空白は1つに正規化される)。
    """
    options = {"query": "", "regex": False,
               "case_sensitive": False, "whole_word": False}
    if not (rest or "").strip():
        return options, "Usage: grep [-r] [-s] [-w] <query>"
    detailed, error = parse_command_args_detailed(rest)
    if error:
        return options, error
    query_parts = []
    i = 0
    while i < len(detailed):
        part, quoted = detailed[i]
        # 引用符で囲んだ '-r' / '--' はフラグではなく検索語そのもの
        if part == "--" and not quoted and not query_parts:
            query_parts.extend(text for text, _q in detailed[i + 1:])
            break
        if quoted and not query_parts:
            query_parts.append(part)
            i += 1
            continue
        if query_parts:
            query_parts.append(part)
        elif part in ("-r", "--regex"):
            options["regex"] = True
        elif part in ("-s", "--case-sensitive"):
            options["case_sensitive"] = True
        elif part in ("-w", "--whole-word"):
            options["whole_word"] = True
        elif part.startswith("-") and len(part) > 1 and all(
                c in "rsw" for c in part[1:]):
            for c in part[1:]:
                if c == "r":
                    options["regex"] = True
                elif c == "s":
                    options["case_sensitive"] = True
                else:
                    options["whole_word"] = True
        else:
            query_parts.append(part)
        i += 1
    # 前後の空白を含む検索語は引用符で囲んだ場合に保持されるよう、
    # ここでは strip しない (引用符なしの語に前後の空白は付かない)。
    options["query"] = " ".join(query_parts)
    if not options["query"]:
        return options, "Usage: grep [-r] [-s] [-w] <query>"
    return options, None


def _read_grep_lines(root, rel):
    """grep 対象ファイルの行リストを返す。対象外・読めない場合は None。"""
    if _grep_rel_path_skipped(rel):
        return None
    full = os.path.join(root, rel)
    try:
        if os.path.islink(full) or not os.path.isfile(full):
            return None
        if os.path.getsize(full) > GREP_MAX_FILE_SIZE:
            return None
        with open(full, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    if b"\x00" in raw[:8192]:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text.splitlines()


def _grep_line_matches(rel, lineno, line, pattern, results, limit):
    """1行分のマッチを results に足す。上限超過なら True を返す。"""
    if len(line) > SEARCH_MAX_LINE_LENGTH:
        return False
    for match in pattern.finditer(line):
        if len(results) >= limit:
            return True
        results.append((rel, lineno, match.start(), line))
    return False


def _grep_python(root, pattern, limit):
    """Python走査で grep する。(results, truncated, timed_out) を返す。

    results はマッチ1件ごとに (相対パス, 行番号1始まり,
    列0始まり・文字単位, 行テキスト)。
    """
    results = []
    try:
        with search_time_limit(GREP_TIMEOUT_SEC):
            # rg 経路 (--sort path) と順序・上限で切れる部分集合を
            # 揃えるため、相対パス順に走査する (os.walk の順だと
            # ルート直下のファイルがサブディレクトリより先になる)
            rel_paths = []
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = sorted(
                    d for d in dirnames
                    if not d.startswith(".") and d not in _GREP_SKIP_DIRS
                    and not os.path.islink(os.path.join(dirpath, d)))
                for name in filenames:
                    rel_paths.append(os.path.relpath(
                        os.path.join(dirpath, name), root))
            for rel in sorted(rel_paths):
                lines = _read_grep_lines(root, rel)
                if lines is None:
                    continue
                for lineno, line in enumerate(lines, 1):
                    if _grep_line_matches(rel, lineno, line, pattern,
                                          results, limit):
                        return results, True, False
    except SearchTimeout:
        return results, True, True
    return results, False, False


def parse_rg_output(output):
    """`rg --null --line-number --column` の出力を結果リストにする。

    rg の列はバイト単位なので、行テキストを使って文字単位に直す。
    隠しファイル・.env系は除外する。
    """
    results = []
    for record in output.split("\n"):
        if not record or "\x00" not in record:
            continue
        path, _, rest = record.partition("\x00")
        parts = rest.split(":", 2)
        if len(parts) != 3:
            continue
        try:
            lineno = int(parts[0])
            byte_col = max(0, int(parts[1]) - 1)
        except ValueError:
            continue
        if path.startswith("./"):
            path = path[2:]
        if _grep_rel_path_skipped(path):
            continue
        text = parts[2]
        char_col = len(text.encode("utf-8", errors="replace")
                       [:byte_col].decode("utf-8", errors="ignore"))
        results.append((path, lineno, char_col, text))
    return results


def _rg_compatible(query, regex):
    """rg (Rust regex) で候補列挙しても Python と結果がずれにくいか。

    先読み・後読み・後方参照・所有量化子など Python 固有の構文は
    rg が解釈できない/意味が違うので Python 走査に回す。
    """
    if not regex:
        return True
    for token in ("(?=", "(?!", "(?<=", "(?<!", "(?P=", "(?#", "(?>",
                  "(?(", r"\Z", r"\A", r"\g<", r"\k<", r"\b{",
                  "[[:"):
        if token in query:
            return False
    if re.search(r"\\[1-9]", query):
        return False
    if re.search(r"(?<!\\)(?:\+\+|\*\+|\?\+)", query):
        return False
    # Python の \\d \\w \\s は Unicode、rg も既定で Unicode だが、
    # (?a) ASCII フラグや \\x.. の解釈差で候補を取りこぼし得る
    if re.search(r"\(\?[aiLmsux]*a", query):
        return False
    return True


def _grep_rg(root, options, pattern, limit):
    """ripgrep で候補行を列挙し、Python パターンで検証する。

    (results, truncated, timed_out) を返す。rg が使えない/失敗した
    場合は None (Python 走査へのフォールバック用)。
    """
    cmd = ["rg", "--no-heading", "--line-number", "--column", "--null",
           "--color=never", "--no-ignore", "--sort", "path",
           "--max-filesize", str(GREP_MAX_FILE_SIZE),
           "--glob", "!.env", "--glob", "!.env.*"]
    for skip in sorted(_GREP_SKIP_DIRS):
        cmd += ["--glob", f"!{skip}/**"]
    if not options["regex"]:
        cmd.append("--fixed-strings")
    if not options["case_sensitive"]:
        cmd.append("--ignore-case")
    # 単語単位は rg の -w を使わず Python 側で判定する (日本語・記号対応)
    cmd += ["--", options["query"], "."]
    try:
        proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
    except OSError:
        return None
    results = []
    truncated = False
    timed_out = False
    saw_candidate = False
    lines_cache = {}
    deadline = time.monotonic() + GREP_TIMEOUT_SEC + 5.0
    buffer = b""
    try:
        with search_time_limit(GREP_TIMEOUT_SEC):
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    truncated = True
                    timed_out = True
                    break
                ready, _, _ = select.select(
                    [proc.stdout], [], [], min(remaining, 0.5))
                if not ready:
                    if proc.poll() is not None:
                        break
                    continue
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                buffer += chunk
                while b"\n" in buffer:
                    raw_line, buffer = buffer.split(b"\n", 1)
                    record = raw_line.decode("utf-8", errors="replace")
                    if "\x00" not in record:
                        continue
                    path, _, rest = record.partition("\x00")
                    fields = rest.split(":", 2)
                    if len(fields) != 3:
                        continue
                    try:
                        lineno = int(fields[0])
                    except ValueError:
                        continue
                    if path.startswith("./"):
                        path = path[2:]
                    saw_candidate = True
                    if path not in lines_cache:
                        lines_cache[path] = _read_grep_lines(root, path)
                    file_lines = lines_cache[path]
                    if file_lines is None or not (1 <= lineno <= len(file_lines)):
                        continue
                    if _grep_line_matches(path, lineno,
                                          file_lines[lineno - 1],
                                          pattern, results, limit):
                        truncated = True
                        buffer = b""
                        break
                if truncated:
                    break
    except SearchTimeout:
        truncated = True
        timed_out = True
    finally:
        try:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            proc.stdout.close()
        except OSError:
            pass
    if proc.returncode not in (0, 1, -9) and not saw_candidate and not results:
        return None
    results.sort(key=lambda r: (r[0], r[1], r[2]))
    return results, truncated, timed_out


def grep_search(root, query, regex=False, case_sensitive=False,
                whole_word=False, limit=GREP_RESULT_LIMIT, use_rg=True):
    """root 以下を横断検索する。(results, truncated, error) を返す。

    results はマッチ1件ごとに (相対パス, 行番号1始まり,
    列0始まり・文字単位, 行テキスト)。limit はマッチ件数の上限。
    ripgrep があれば候補列挙に使い、なければ Python 走査するが、
    どちらの経路でも対象ファイル方針とマッチ判定は同じ。
    時間上限を超えた場合は部分結果と error メッセージを返す。
    """
    pattern, error = compile_search_pattern(
        query, regex, case_sensitive=case_sensitive, whole_word=whole_word)
    if error:
        return [], False, f"Regex Error: {error}"
    options = {"query": query, "regex": regex,
               "case_sensitive": case_sensitive, "whole_word": whole_word}
    got = None
    if use_rg and shutil.which("rg") and _rg_compatible(query, regex):
        got = _grep_rg(root, options, pattern, limit)
    if got is None:
        got = _grep_python(root, pattern, limit)
    results, truncated, timed_out = got
    if timed_out:
        return results, truncated, "Search timed out; showing partial results."
    return results, truncated, None


def expand_replacement(match, template, regex_mode):
    """置換文字列を展開する。regex_mode なら \\1 等の後方参照を解決する。

    正規表現モードでは \\n は改行、\\t はタブとして展開される
    (呼び出し側は改行を含む結果を行分割してバッファへ入れること)。
    リテラルモードではテンプレートをそのまま使う (\\n は2文字のまま)。
    不正な後方参照の場合は (None, エラー文字列) を返す。
    """
    if not regex_mode:
        text = template
    else:
        try:
            text = match.expand(template)
        except Exception as e:  # re.error / IndexError 等
            return None, str(e)
    # 行内に生の CR を埋め込まないよう改行へ正規化する
    return text.replace("\r\n", "\n").replace("\r", "\n"), None


# --- Git blame ---

def parse_git_blame_porcelain(output):
    """`git blame --line-porcelain` の出力を整形済み行リストにする。

    各行は "短縮ハッシュ 作者名 日付 | 元の行" 形式。
    """
    entries = []
    current = {}
    for raw in output.splitlines():
        if raw.startswith("\t"):
            current["content"] = raw[1:]
            entries.append(current)
            current = {}
        elif " " in raw:
            key, _, value = raw.partition(" ")
            if key == "author":
                current["author"] = value
            elif key == "author-time":
                try:
                    current["author_time"] = int(value)
                except ValueError:
                    current["author_time"] = None
            elif key == "author-tz":
                current["author_tz"] = value
            elif len(key) >= 7 and all(c in "0123456789abcdef" for c in key):
                current["hash"] = key[:7]
    lines = []
    for e in entries:
        date = ""
        ts = e.get("author_time")
        if ts is not None:
            # author-tz (+0900 等) の現地日付で表示する。実行環境の
            # TZ で変換すると日付が1日ずれることがある。
            tz = datetime.timezone.utc
            m = re.match(r"^([+-])(\d{2})(\d{2})$",
                         e.get("author_tz", "") or "")
            if m:
                sign = 1 if m.group(1) == "+" else -1
                offset = datetime.timedelta(
                    hours=int(m.group(2)), minutes=int(m.group(3)))
                tz = datetime.timezone(sign * offset)
            try:
                date = datetime.datetime.fromtimestamp(
                    ts, tz).strftime("%Y-%m-%d")
            except (OverflowError, OSError, ValueError):
                date = ""
        lines.append(
            f"{e.get('hash', '???????')} {e.get('author', '?')} "
            f"{date} | {e.get('content', '')}"
        )
    return lines
# --- Undo/Redo 履歴 ---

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
    def _snap(lines, cursor_y, cursor_x):
        return (list(lines), cursor_y, cursor_x)

    def reset(self):
        self._undo.clear()
        self._redo.clear()

    def record(self, lines, cursor_y, cursor_x):
        snap = self._snap(lines, cursor_y, cursor_x)
        if self._undo and self._undo[-1][0] == snap[0]:
            # 同じ内容の連続記録はカーソル位置だけ更新する
            self._undo[-1] = snap
        else:
            self._undo.append(snap)
            if len(self._undo) > self.limit:
                del self._undo[:len(self._undo) - self.limit]
        self._redo.clear()

    def undo(self, lines, cursor_y, cursor_x):
        if not self._undo:
            return None
        self._redo.append(self._snap(lines, cursor_y, cursor_x))
        lines_out, y, x = self._undo.pop()
        return (list(lines_out), y, x)

    def redo(self, lines, cursor_y, cursor_x):
        if not self._redo:
            return None
        self._undo.append(self._snap(lines, cursor_y, cursor_x))
        lines_out, y, x = self._redo.pop()
        return (list(lines_out), y, x)

    @property
    def can_undo(self):
        return bool(self._undo)

    @property
    def can_redo(self):
        return bool(self._redo)


# --- 設定の検証 ---

# 数値設定の許容範囲 (最小, 最大)。範囲外は端にクランプする。
# history_limit=0/負数で履歴が壊れたり、tab_width=0 で描画が
# 破綻したり、minimap_width=1 でミニマップ描画が落ちたりしないため。
CONFIG_RANGES = {
    "tab_width": (1, 16),
    "history_limit": (1, 10000),
    "backup_count": (0, 100),
    "splash_duration": (0, 10000),
    "explorer_width": (10, 200),
    "terminal_height": (1, 100),
    "autosave_interval": (1, 3600),
    "minimap_width": (2, 50),
}

# 文字列設定の許容値。範囲外はデフォルトに戻す。
CONFIG_ENUMS = {
    "explorer_icon_theme": ("emoji", "nerd_font"),
}


def clamp_config_value(key, value):
    """数値設定を CONFIG_RANGES の範囲にクランプして返す。"""
    bounds = CONFIG_RANGES.get(key)
    if bounds and isinstance(value, (int, float)) \
            and not isinstance(value, bool):
        low, high = bounds
        return max(low, min(value, high))
    return value


def sanitize_config(user_config, defaults):
    """ユーザー設定をデフォルトの型に合わせて検証し、安全な dict を返す。

    型が合わない値はデフォルトに戻す。数値文字列 ("4") は数値へ変換する。
    数値は CONFIG_RANGES にクランプする。snippets は
    {言語: {トリガー: 本文}} の2段 dict として検証する (1段 dict として
    扱うとユーザー定義スニペットが全て消えてしまう)。
    defaults にないキーはそのまま残す (プラグイン設定など)。
    """
    import copy as _copy
    result = _copy.deepcopy(defaults)
    if not isinstance(user_config, dict):
        return result
    for key, value in user_config.items():
        if key not in defaults:
            result[key] = value
            continue
        default = defaults[key]
        if key == "session_restore":
            # bool に加えて "auto" 等の文字列も受け、正規形に揃える
            normalized = normalize_session_restore_value(value)
            if normalized is not None:
                result[key] = normalized
        elif key == "snippets":
            if isinstance(value, dict):
                cleaned = {}
                for language, entries in value.items():
                    if not (isinstance(language, str) and language
                            and isinstance(entries, dict)):
                        continue
                    cleaned[language] = {
                        trigger: body
                        for trigger, body in entries.items()
                        if isinstance(trigger, str) and trigger
                        and isinstance(body, str)
                    }
                result[key] = cleaned
        elif isinstance(default, bool):
            if isinstance(value, bool):
                result[key] = value
            elif isinstance(value, str) and value.strip().lower() in (
                    "true", "false", "1", "0", "yes", "no", "on", "off"):
                result[key] = value.strip().lower() in (
                    "true", "1", "yes", "on")
        elif isinstance(default, int):
            parsed = None
            if isinstance(value, bool):
                parsed = None
            elif isinstance(value, int):
                parsed = value
            elif isinstance(value, str):
                try:
                    parsed = int(value.strip())
                except ValueError:
                    parsed = None
            if parsed is not None:
                result[key] = clamp_config_value(key, parsed)
        elif isinstance(default, float):
            parsed = None
            if isinstance(value, (int, float)) \
                    and not isinstance(value, bool):
                parsed = float(value)
            elif isinstance(value, str):
                try:
                    parsed = float(value.strip())
                except ValueError:
                    parsed = None
            if parsed is not None:
                result[key] = clamp_config_value(key, parsed)
        elif isinstance(default, str):
            if isinstance(value, str):
                if key in CONFIG_ENUMS \
                        and value not in CONFIG_ENUMS[key]:
                    pass  # デフォルトのまま
                elif key == "backup_subdir" \
                        and not is_safe_child_name(value):
                    # 設定ディレクトリの外へバックアップを書かない
                    pass
                else:
                    result[key] = value
        elif isinstance(default, list):
            if isinstance(value, list):
                result[key] = [v for v in value if isinstance(v, str)]
        elif isinstance(default, dict):
            if isinstance(value, dict):
                merged = _copy.deepcopy(default)
                for k, v in value.items():
                    if isinstance(k, str) and isinstance(v, str):
                        merged[k] = v
                result[key] = merged
        else:
            result[key] = value
    return result


# --- 改行の保持 ---

_NEWLINE_RE = re.compile(r"\r\n|\r|\n")


def split_content_detailed(text):
    """(行, 主改行, 末尾改行有無, 行ごとの改行リスト) に分解する。

    分割するのは \r\n / \r / \n のみ。\f \v \u2028 \x85 等は
    行内容として保持する (splitlines はこれらも改行にしてしまう)。
    改行リストは各行の直後の改行 (最終行は末尾改行がなければ "")。
    混在改行ファイルはこれを join_content に渡せば元のまま戻る。
    """
    parts = _NEWLINE_RE.split(text)
    endings = _NEWLINE_RE.findall(text)
    if endings:
        # 最も多い改行を主改行にする (同数なら最初に現れたもの)
        newline = max(dict.fromkeys(endings),
                      key=lambda e: endings.count(e))
    else:
        newline = "\n"
    final_newline = bool(endings) and parts[-1] == ""
    if final_newline:
        lines = parts[:-1]
        line_endings = list(endings)
    else:
        lines = parts
        line_endings = list(endings) + [""]
    if not lines:
        lines = [""]
        line_endings = [""]
    return lines, newline, final_newline, line_endings


def split_content(text):
    """テキストを (行リスト, 改行コード, 末尾改行の有無) に分解する。"""
    lines, newline, final_newline, _ = split_content_detailed(text)
    return lines, newline, final_newline


def join_content(lines, newline="\n", final_newline=True,
                 line_endings=None):
    """行リストを改行コードと末尾改行を保って結合する。

    line_endings (split_content_detailed の行ごと改行) があれば
    混在改行をそのまま再現する。行数が変わって対応が崩れた分は
    主改行で補う。
    """
    if not lines:
        return newline if final_newline else ""
    out = []
    for i, line in enumerate(lines):
        out.append(line)
        if i < len(lines) - 1:
            ending = None
            if line_endings and i < len(line_endings):
                ending = line_endings[i]
            out.append(ending if ending in ("\n", "\r\n", "\r")
                       else newline)
    if final_newline:
        ending = None
        if line_endings and len(line_endings) >= len(lines):
            ending = line_endings[len(lines) - 1]
        out.append(ending if ending in ("\n", "\r\n", "\r")
                   else newline)
    return "".join(out)


# --- パス検証 (エクスプローラー) ---

def is_safe_child_name(name):
    """エクスプローラーで作成/リネームする名前として安全か。

    パス区切りや .. を含む名前は、現在のディレクトリの外へ
    出てしまうため拒否する。末尾の / はディレクトリ作成用に許可。
    """
    if not name or not name.strip():
        return False
    stripped = name.rstrip("/")
    if not stripped or stripped in (".", ".."):
        return False
    if "/" in stripped or "\\" in stripped:
        return False
    if os.path.isabs(name):
        return False
    return True


# --- アップデート確認 (PyPI) ---

PYPI_JSON_URL = "https://pypi.org/pypi/caffee/json"
UPDATE_CHECK_INTERVAL = 24 * 60 * 60  # 成功時の確認は1日1回まで
UPDATE_RETRY_INTERVAL = 60 * 60  # 失敗時は1時間後に再確認する

_PRE_LABELS = {
    "a": 0, "alpha": 0,
    "b": 1, "beta": 1,
    "c": 2, "rc": 2, "pre": 2, "preview": 2,
}
_VERSION_RE = re.compile(
    r"^\s*(?:(\d+)!)?"                       # epoch
    r"(\d+(?:\.\d+)*)"                       # release segment
    r"(?:[-_.]?(alpha|beta|preview|pre|rc|a|b|c)[-_.]?(\d*))?"  # pre-release
    r"(?:(?:-(\d+))|(?:[-_.]?post[-_.]?(\d*)))?"                # post-release
    r"(?:[-_.]?dev[-_.]?(\d*))?"             # dev-release
    r"(?:\+([0-9a-z]+(?:[-_.][0-9a-z]+)*))?"  # local version
    r"\s*$",
    re.IGNORECASE,
)


def parse_version(version):
    """PEP 440 のバージョン文字列を比較可能なキーに変換する。

    解析できない文字列には None を返す。packaging に依存しない
    自前実装で、epoch / pre / post / dev / local を扱う。
    例: 2.12.0b1 < 2.12.0 < 2.12.0.post1、2.11.0 < 2.12.0b1
    """
    if not isinstance(version, str):
        return None
    m = _VERSION_RE.match(version)
    if not m:
        return None
    epoch_s, release_s, pre_label, pre_num, post_dash, post_num, dev_num, local = m.groups()
    epoch = int(epoch_s) if epoch_s else 0
    release = tuple(int(p) for p in release_s.split("."))
    while release and release[-1] == 0:
        release = release[:-1]
    post = None
    if post_dash is not None:
        post = int(post_dash)
    elif post_num is not None:
        post = int(post_num) if post_num else 0
    dev = None
    if dev_num is not None:
        dev = int(dev_num) if dev_num else 0
    if pre_label is None and post is None and dev is not None:
        # 1.0.dev1 は 1.0a1 より前
        pre_key = (-1, 0)
    elif pre_label is None:
        # 正式版・post は pre より後
        pre_key = (3, 0)
    else:
        pre_key = (_PRE_LABELS[pre_label.lower()], int(pre_num) if pre_num else 0)
    post_key = -1 if post is None else post
    dev_key = float("inf") if dev is None else dev
    if local is None:
        local_key = (-1,)
    else:
        parts = []
        for part in re.split(r"[-_.]", local.lower()):
            if part.isdigit():
                parts.append((1, int(part), ""))
            else:
                parts.append((0, 0, part))
        local_key = (0, tuple(parts))
    return (epoch, release, pre_key, post_key, dev_key, local_key)


def is_prerelease(version):
    """pre / dev リリースなら True。解析不能な文字列も True 扱い
    (正式版として採用しない)。"""
    if not isinstance(version, str):
        return True
    m = _VERSION_RE.match(version)
    if not m:
        return True
    return m.group(3) is not None or m.group(7) is not None


def latest_stable_from_pypi(data):
    """PyPI JSON API のレスポンスから最新「正式版」バージョンを返す。

    releases のキーからプレリリースを除外し、ファイルが1つもない
    (または全て yanked の) バージョンも除外する。releases が使えない
    場合は info.version にフォールバックする。なければ None。
    """
    if not isinstance(data, dict):
        return None
    releases = data.get("releases")
    candidates = []
    if isinstance(releases, dict):
        for version, files in releases.items():
            if is_prerelease(version):
                continue
            if isinstance(files, list):
                if not files:
                    continue
                if all(isinstance(f, dict) and f.get("yanked") for f in files):
                    continue
            candidates.append(version)
    if not candidates:
        info = data.get("info")
        if isinstance(info, dict):
            version = info.get("version")
            if isinstance(version, str) and not is_prerelease(version):
                candidates.append(version)
    best = None
    best_key = None
    for version in candidates:
        key = parse_version(version)
        if key is not None and (best_key is None or key > best_key):
            best, best_key = version, key
    return best


def update_available(current_version, latest_version):
    """latest が current より新しい正式版なら True。"""
    if not latest_version or is_prerelease(latest_version):
        return False
    cur_key = parse_version(current_version)
    lat_key = parse_version(latest_version)
    if cur_key is None or lat_key is None:
        return False
    return lat_key > cur_key


def should_check_update(last_checked, now, interval=UPDATE_CHECK_INTERVAL,
                        last_failed=None,
                        retry_interval=UPDATE_RETRY_INTERVAL):
    """前回確認から interval 秒以上経っていれば True。

    前回が失敗 (last_failed が last_checked 以降) なら、成功時より
    短い retry_interval で再確認する。オフラインで起動した日は
    翌日まで確認できない、という状態を避けるため。
    """
    def _valid(value):
        return (isinstance(value, (int, float))
                and not isinstance(value, bool)
                and value == value and value <= now)
    if _valid(last_failed) and (not _valid(last_checked)
                                or last_failed >= last_checked):
        return now - last_failed >= retry_interval
    if not _valid(last_checked):
        return True
    return now - last_checked >= interval


def load_update_state(path):
    """前回確認時刻と最新正式版のキャッシュを読む。壊れていれば空 dict。"""
    data = _load_json(path, {})
    return data if isinstance(data, dict) else {}


def save_update_state(path, last_checked, latest_version, last_failed=None):
    state = {
        "last_checked": last_checked,
        "latest_version": latest_version,
    }
    if last_failed is not None:
        state["last_failed"] = last_failed
    return _save_json(path, state)


def update_check_failed_message():
    """アップデート確認に失敗したときの通知文。"""
    return ("Update check failed (offline?). "
            "Will retry in about an hour.")


def fetch_latest_stable_version(url=PYPI_JSON_URL, timeout=3, opener=None):
    """PyPI から最新正式版を取得する。失敗時は黙って None。

    opener はテスト用の差し替え口: opener(url, timeout) が
    bytes か read() を持つオブジェクトを返す想定。
    """
    try:
        if opener is not None:
            raw = opener(url, timeout)
        else:
            import urllib.request
            request = urllib.request.Request(
                url, headers={"User-Agent": "caffee-update-check"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        if hasattr(raw, "read"):
            raw = raw.read()
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return latest_stable_from_pypi(json.loads(raw))
    except Exception:
        return None


def update_notice_message(version):
    """アップデート通知のステータス文 (UIに合わせて英語)。"""
    return (f"caffee {version} is available. "
            "Run :upgrade (Ctrl+P) to update.")


def build_upgrade_command(executable=None):
    """pip で caffee を最新正式版へ更新するコマンドを組み立てる。

    プレリリースは含めない (beta 利用者が正式版へ移る想定)。
    """
    return [executable or sys.executable, "-m", "pip", "install",
            "--no-input", "--disable-pip-version-check",
            "--upgrade", "caffee"]


def is_frozen_executable():
    return bool(getattr(sys, "frozen", False)
                or "__compiled__" in globals()
                or os.environ.get("NUITKA_ONEFILE_PARENT"))


def parse_pip_upgrade_result(returncode, stdout, stderr):
    """pip install の結果を (成功か, ステータス文) に変換する。"""
    if returncode == 0:
        match = re.search(r"Successfully installed caffee-(\S+)", stdout or "")
        if match:
            return True, (f"Updated to caffee {match.group(1)}. "
                          "Please restart CAFFEE.")
        if "already satisfied" in (stdout or ""):
            return True, "caffee is already up to date."
        return True, "Upgrade finished. Please restart CAFFEE."
    combined = f"{stdout or ''}\n{stderr or ''}"
    if "externally-managed-environment" in combined:
        # PEP 668: システム Python への pip install が禁止されている
        return False, (
            "Upgrade blocked by PEP 668 (externally managed Python). "
            "Use pipx: 'pipx upgrade caffee' (or 'pipx install caffee'), "
            "or install into a venv: 'python3 -m venv ~/.venv/caffee && "
            "~/.venv/caffee/bin/pip install caffee'.")
    lines = [line.strip() for line in (stderr or "").splitlines()
             if line.strip()]
    errors = [l for l in lines if "ERROR" in l or "error:" in l]
    detail = (errors[0] if errors else
              lines[-1] if lines else f"pip exited with code {returncode}")
    if len(detail) > 120:
        detail = detail[:117] + "..."
    return False, f"Upgrade failed: {detail}"


# --- テトリス (隠しミニゲーム :tetris) ---
# 盤面・衝突・ライン消去・スコアの純粋ロジック。描画と入力は
# caffee.py 側のモーダルループが担当する。

TETRIS_WIDTH = 10
TETRIS_HEIGHT = 20

# テトリミノの初期形状 (回転中心を原点とした相対座標)。
# 値は盤面セルに保存するピースID (1..7) に対応する。
TETRIS_SHAPES = {
    "I": [(-1, 0), (0, 0), (1, 0), (2, 0)],
    "O": [(0, 0), (1, 0), (0, 1), (1, 1)],
    "T": [(-1, 0), (0, 0), (1, 0), (0, 1)],
    "S": [(0, 0), (1, 0), (-1, 1), (0, 1)],
    "Z": [(-1, 0), (0, 0), (0, 1), (1, 1)],
    "J": [(-1, 0), (0, 0), (1, 0), (-1, 1)],
    "L": [(-1, 0), (0, 0), (1, 0), (1, 1)],
}
TETRIS_PIECE_IDS = {name: i + 1 for i, name in enumerate(
    ("I", "O", "T", "S", "Z", "J", "L"))}
# ライン消去スコア (1/2/3/4ライン)。レベル倍率を掛ける。
TETRIS_LINE_SCORES = (0, 100, 300, 500, 800)


def tetris_drop_interval(level):
    """レベルに応じた落下間隔 (秒)。レベルが上がるほど速くなる。"""
    return max(0.05, 0.8 * (0.85 ** (max(1, level) - 1)))


class TetrisGame:
    """テトリスの状態遷移だけを持つクラス (curses 非依存)。

    board は TETRIS_HEIGHT 行 x TETRIS_WIDTH 列で、0=空、1..7=ピースID。
    落下中ピースは board に含めず、current_cells() で重ねて描画する。
    """

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.reset()

    def reset(self):
        self.board = [[0] * TETRIS_WIDTH for _ in range(TETRIS_HEIGHT)]
        self.score = 0
        self.lines = 0
        self.game_over = False
        self._bag = []
        self.next_piece = self._draw_piece()
        self._spawn()

    @property
    def level(self):
        return self.lines // 10 + 1

    def _draw_piece(self):
        # 7種を1巡するバッグ方式 (偏りを抑える)
        if not self._bag:
            self._bag = list(TETRIS_SHAPES)
            self.rng.shuffle(self._bag)
        return self._bag.pop()

    def _spawn(self):
        self.piece = self.next_piece
        self.next_piece = self._draw_piece()
        self.cells = list(TETRIS_SHAPES[self.piece])
        self.x = TETRIS_WIDTH // 2 - 1
        self.y = 0
        if self._collides(self.cells, self.x, self.y):
            self.game_over = True

    def _collides(self, cells, x, y):
        for dx, dy in cells:
            bx, by = x + dx, y + dy
            if bx < 0 or bx >= TETRIS_WIDTH or by >= TETRIS_HEIGHT:
                return True
            if by >= 0 and self.board[by][bx]:
                return True
        return False

    def current_cells(self):
        """落下中ピースの絶対座標 [(x, y), ...]。"""
        return [(self.x + dx, self.y + dy) for dx, dy in self.cells]

    def ghost_cells(self):
        """ハードドロップした場合の着地位置 [(x, y), ...]。"""
        y = self.y
        while not self._collides(self.cells, self.x, y + 1):
            y += 1
        return [(self.x + dx, y + dy) for dx, dy in self.cells]

    def move(self, dx):
        if self.game_over:
            return False
        if self._collides(self.cells, self.x + dx, self.y):
            return False
        self.x += dx
        return True

    def rotate(self):
        if self.game_over or self.piece == "O":
            return False
        # y軸下向き画面での時計回り: (x, y) -> (-y, x)
        rotated = [(-dy, dx) for dx, dy in self.cells]
        # 簡易ウォールキック: その場 → 左右1 → 左右2 の順に試す
        for kick in (0, -1, 1, -2, 2):
            if not self._collides(rotated, self.x + kick, self.y):
                self.cells = rotated
                self.x += kick
                return True
        return False

    def soft_drop(self):
        """1段落とす。着地したら固定して True を返す。"""
        if self.game_over:
            return False
        if self._collides(self.cells, self.x, self.y + 1):
            self._lock()
            return True
        self.y += 1
        self.score += 1
        return False

    def hard_drop(self):
        if self.game_over:
            return
        distance = 0
        while not self._collides(self.cells, self.x, self.y + 1):
            self.y += 1
            distance += 1
        self.score += distance * 2
        self._lock()

    def tick(self):
        """重力で1段落とす (ソフトドロップと違いスコアは付かない)。"""
        if self.game_over:
            return
        if self._collides(self.cells, self.x, self.y + 1):
            self._lock()
        else:
            self.y += 1

    def _lock(self):
        piece_id = TETRIS_PIECE_IDS[self.piece]
        for bx, by in self.current_cells():
            if by < 0:
                self.game_over = True
                return
            self.board[by][bx] = piece_id
        self._clear_lines()
        if not self.game_over:
            self._spawn()

    def _clear_lines(self):
        kept = [row for row in self.board if not all(row)]
        cleared = TETRIS_HEIGHT - len(kept)
        if cleared:
            self.score += TETRIS_LINE_SCORES[cleared] * self.level
            self.lines += cleared
            self.board = ([[0] * TETRIS_WIDTH for _ in range(cleared)]
                          + kept)
        return cleared


# --- コマンドモードのTab補完 ---

def common_prefix(words):
    """文字列リストの共通プレフィックスを返す。"""
    words = list(words)
    if not words:
        return ""
    prefix = words[0]
    for word in words[1:]:
        while not word.startswith(prefix):
            prefix = prefix[:-1]
            if not prefix:
                return ""
    return prefix


def completion_candidates(word, candidates):
    """word で始まる候補を重複なし・ソート済みで返す。"""
    return sorted({c for c in candidates if c.startswith(word)})


def complete_word(word, candidates, state=None, reverse=False):
    """1語分の補完を進める。

    state は前回の戻り値の state をそのまま渡す (Tab連打の巡回用)。
    戻り値: (新しい語, 候補リスト, 選択中インデックス or None, 新しい state)

    - 候補1つ: その候補に補完する
    - 候補複数で共通プレフィックスが伸びる: そこまで補完して候補を返す
    - それ以外 (Tab連打): 候補を順に巡回する
    """
    if state is not None and word == state.get("last_word"):
        cands = state["candidates"]
        if not cands:
            return word, [], None, state
        if len(cands) == 1:
            return word, cands, 0, state
        index = state.get("index")
        if index is None:
            index = len(cands) - 1 if reverse else 0
        else:
            index = (index - 1) % len(cands) if reverse \
                else (index + 1) % len(cands)
        new_word = cands[index]
        return new_word, cands, index, {
            "candidates": cands, "index": index, "last_word": new_word}

    cands = completion_candidates(word, candidates)
    if not cands:
        return word, [], None, {
            "candidates": [], "index": None, "last_word": word}
    if len(cands) == 1:
        return cands[0], cands, 0, {
            "candidates": cands, "index": 0, "last_word": cands[0]}
    prefix = common_prefix(cands)
    new_word = prefix if len(prefix) > len(word) else word
    return new_word, cands, None, {
        "candidates": cands, "index": None, "last_word": new_word}


def _display_width(text):
    """全角=2 の表示幅 (caffee_text.get_string_display_width と同じ規則)。"""
    width = 0
    for char in text:
        if unicodedata.combining(char) or unicodedata.category(char) in (
                "Mn", "Me", "Cf", "Cc"):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("F", "W") else 1
    return width


def format_completion_hint(candidates, index=None, max_width=80):
    """候補一覧をステータスバー表示用に整形する。

    選択中の候補は [候補] と括る。max_width (表示幅。全角=2) に
    収まらない場合は選択中を中心に前後を切り取り、省略記号を付ける。
    """
    if not candidates:
        return ""
    parts = [
        f"[{c}]" if i == index else c for i, c in enumerate(candidates)]
    text = " ".join(parts)
    if _display_width(text) <= max_width:
        return text
    center = index if index is not None else 0
    # 選択中を含む範囲を、幅に収まるまで広げる
    lo = hi = center
    width = _display_width(parts[center])
    while True:
        grew = False
        if hi + 1 < len(parts) and width + 1 + _display_width(parts[hi + 1]) <= max_width - 4:
            hi += 1
            width += 1 + _display_width(parts[hi])
            grew = True
        if lo - 1 >= 0 and width + 1 + _display_width(parts[lo - 1]) <= max_width - 4:
            lo -= 1
            width += 1 + _display_width(parts[lo])
            grew = True
        if not grew:
            break
    text = " ".join(parts[lo:hi + 1])
    if lo > 0:
        text = "... " + text
    if hi < len(parts) - 1:
        text = text + " ..."
    return text


def path_completion_candidates(partial, base_dir=None):
    """パス断片に対する補完候補 (partial と同じ接頭辞を持つ完全なパス)。

    ディレクトリには末尾に / を付ける。隠しファイルは断片が
    ドットで始まる時だけ含める。"/" から始まる絶対パスと
    "~" / "~/..." / "~user/..." も補完でき、候補は入力した
    接頭辞 ("/" や "~/") を保った形で返す。
    """
    base_dir = base_dir or os.getcwd()
    if partial == "~":
        return ["~/"] if os.path.isdir(os.path.expanduser("~")) else []
    if partial.startswith("~") and "/" not in partial:
        # ~user の途中: ユーザー名を補完する
        try:
            import pwd
            names = [entry.pw_name for entry in pwd.getpwall()]
        except Exception:
            names = []
        return sorted("~" + name + "/" for name in names
                      if ("~" + name).startswith(partial))
    # 表示用の接頭辞と、実際に列挙するディレクトリを分ける
    if partial.startswith("~/") or (
            partial.startswith("~") and "/" in partial):
        head, _, rest = partial.partition("/")
        home = os.path.expanduser(head)
        if home == head:  # 展開できない ~user
            return []
        dir_part, _, name_part = rest.rpartition("/")
        if dir_part:
            list_dir = os.path.join(home, dir_part)
            prefix = head + "/" + dir_part + "/"
        else:
            list_dir = home
            prefix = head + "/"
    elif partial.startswith("/"):
        dir_part, _, name_part = partial.rpartition("/")
        list_dir = dir_part or "/"
        prefix = (dir_part + "/") if dir_part else "/"
    else:
        dir_part, _, name_part = partial.rpartition("/")
        if dir_part:
            list_dir = os.path.join(base_dir, dir_part)
            prefix = dir_part + "/"
        else:
            list_dir = base_dir
            prefix = ""
    try:
        entries = os.listdir(list_dir)
    except OSError:
        return []
    results = []
    for entry in entries:
        if entry.startswith(".") and not name_part.startswith("."):
            continue
        if not entry.startswith(name_part):
            continue
        candidate = prefix + entry
        if os.path.isdir(os.path.join(list_dir, entry)):
            candidate += "/"
        results.append(candidate)
    if name_part in (".", "..") and not dir_part:
        # "." -> "./"、".." -> "../" へ進めるようにする
        results.append(name_part + "/")
    return sorted(results)


# --- 単語移動 (Ctrl+←/→, Alt+b/f, Alt+Backspace 用) ---

def _char_class(char):
    if char.isspace():
        return "space"
    if char == "_" or char.isalnum():
        return "word"
    return "punct"


def word_left_index(text, index):
    """index から左の単語先頭位置を返す (行内)。"""
    i = max(0, min(index, len(text)))
    while i > 0 and _char_class(text[i - 1]) == "space":
        i -= 1
    if i == 0:
        return 0
    cls = _char_class(text[i - 1])
    while i > 0 and _char_class(text[i - 1]) == cls:
        i -= 1
    return i


def word_right_index(text, index):
    """index から右の単語先頭 (なければ行末) 位置を返す (行内)。"""
    i = max(0, min(index, len(text)))
    if i < len(text) and _char_class(text[i]) != "space":
        cls = _char_class(text[i])
        while i < len(text) and _char_class(text[i]) == cls:
            i += 1
    while i < len(text) and _char_class(text[i]) == "space":
        i += 1
    return i

# --- コメント削除 (:delcomm) ---

def comment_syntax_for_rules(rules):
    """シンタックスルールから (行コメント, ブロックコメント, 文字列引用符)
    を取り出す。コメント概念がなければ None。

    ルールに明示フィールド (line_comments / block_comments /
    no_comments) があればそれを使い、なければ従来の comments 正規表現と
    line_comment から推定する。Markdown の引用 (^>.*) のような
    「コメントではないハイライト」はコメントとして扱わない。
    """
    if not rules or rules.get("no_comments"):
        return None
    if "line_comments" in rules or "block_comments" in rules:
        line_tokens = [t for t in rules.get("line_comments", []) if t]
        blocks = [(a, b) for a, b in rules.get("block_comments", [])
                  if a and b]
        if not line_tokens and not blocks:
            return None
        quotes = rules.get("string_quotes", ("'", '"', "`"))
        return line_tokens, blocks, tuple(quotes)
    line_tokens = []
    if rules.get("line_comment"):
        line_tokens.append(rules["line_comment"])
    blocks = []
    pattern = rules.get("comments") or ""
    for start, end in (("/*", "*/"), ("<!--", "-->"),
                       ("--[[", "]]"), ("{-", "-}")):
        if re.escape(start) in pattern or start in pattern:
            blocks.append((start, end))
    # php の # のような併用行コメント
    if "#.*" in pattern and "#" not in line_tokens and line_tokens:
        line_tokens.append("#")
    if not line_tokens and not blocks:
        return None
    return line_tokens, blocks, ("'", '"', "`")


def delete_comments(lines, rules):
    """コメントを削除した (新しい行リスト, 変更行数) を返す。

    文字列リテラル内のコメント記号は消さない。コメント概念のない
    言語 (Markdown/JSON 等) では None を返す。行末空白は変更しない:
    コメント部分だけを取り除き、それ以外の文字はそのまま残す。
    行全体がコメントの行は行ごと削除する。
    """
    syntax = comment_syntax_for_rules(rules)
    if syntax is None:
        return None
    line_tokens, blocks, quotes = syntax
    # 長いトークンを優先 (--[[ を -- より先に判定する等)
    line_tokens = sorted(line_tokens, key=len, reverse=True)
    blocks = sorted(blocks, key=lambda b: len(b[0]), reverse=True)
    triple = [q * 3 for q in quotes if q in ("'", '"')]

    out_lines = []
    changed = 0
    in_block = None       # ブロックコメントの終了トークン
    in_string = None      # 複数行文字列の終了引用符 (三重/バッククォート)
    for line in lines:
        result = []
        i = 0
        removed_comment = False
        kept_code = False
        while i < len(line):
            if in_block:
                end = line.find(in_block, i)
                if end == -1:
                    i = len(line)
                    break
                i = end + len(in_block)
                in_block = None
                removed_comment = True
                continue
            if in_string:
                end = line.find(in_string, i)
                if end == -1:
                    result.append(line[i:])
                    kept_code = True
                    i = len(line)
                    break
                result.append(line[i:end + len(in_string)])
                kept_code = True
                i = end + len(in_string)
                in_string = None
                continue
            # ブロックコメント開始 (行コメントより先に判定)
            block = next((b for b in blocks
                          if line.startswith(b[0], i)), None)
            if block:
                removed_comment = True
                end = line.find(block[1], i + len(block[0]))
                if end == -1:
                    in_block = block[1]
                    i = len(line)
                    break
                i = end + len(block[1])
                continue
            # 行コメント開始
            token = next((t for t in line_tokens
                          if line.startswith(t, i)), None)
            if token:
                # URL の // や除算と紛らわしい場合の最低限の回避:
                # 直前が ':' の // (https://) はコメントにしない
                if token == "//" and i > 0 and line[i - 1] == ":":
                    result.append(line[i])
                    kept_code = True
                    i += 1
                    continue
                removed_comment = True
                i = len(line)
                break
            char = line[i]
            # 文字列開始
            quote = None
            for q in triple:
                if line.startswith(q, i):
                    quote = q
                    break
            if quote is None and char in quotes:
                # アポストロフィ (don't) を文字列開始と誤認しない:
                # 単一引用符の直前が英数字なら文字として扱う
                if not (char == "'" and i > 0
                        and (line[i - 1].isalnum()
                             or line[i - 1] == "_")):
                    quote = char
            if quote:
                # Python の raw 文字列 r"..." ではエスケープが効かない
                raw = i > 0 and line[i - 1] in "rR" and (
                    i < 2 or not (line[i - 2].isalnum()
                                  or line[i - 2] == "_"))
                j = i + len(quote)
                closed = False
                while j < len(line):
                    if not raw and line[j] == "\\":
                        j += 2
                        continue
                    if line.startswith(quote, j):
                        closed = True
                        break
                    j += 1
                if closed:
                    result.append(line[i:j + len(quote)])
                    kept_code = True
                    i = j + len(quote)
                elif len(quote) == 3 or quote == "`":
                    # 複数行文字列として次行へ持ち越す
                    result.append(line[i:])
                    kept_code = True
                    in_string = quote
                    i = len(line)
                else:
                    # 閉じていない通常文字列は行末まで文字列とみなす
                    result.append(line[i:])
                    kept_code = True
                    i = len(line)
                continue
            result.append(char)
            if not char.isspace():
                kept_code = True
            i += 1
        new_line = "".join(result)
        if removed_comment:
            changed += 1
            if not kept_code and line.strip():
                # 行全体がコメントだった行は削除する。
                # ただしブロックコメントの途中行もここに含まれる。
                continue
        out_lines.append(new_line)
    if not out_lines:
        out_lines = [""]
    return out_lines, changed


# --- タブバー配置 ---

def layout_tab_bar(labels, width, active_idx, offset=0):
    """タブバーの (index, x, 表示文字列) リストと新しい offset を返す。

    全角ファイル名は表示幅で数え (len だと重なる)、アクティブタブが
    画面外なら offset をずらして必ず見えるようにする。
    """
    if width <= 0 or not labels:
        return [], 0
    widths = [get_string_display_width(label) for label in labels]
    total = sum(widths)
    active_idx = max(0, min(active_idx, len(labels) - 1))
    offset = max(0, min(offset, max(0, total - width)))
    active_start = sum(widths[:active_idx])
    active_end = active_start + widths[active_idx]
    if active_start < offset:
        offset = active_start
    elif active_end > offset + width:
        offset = active_end - width
    offset = max(0, min(offset, max(0, total - width)))
    # offset がタブの途中なら、そのタブの先頭まで戻す
    pos = 0
    for w in widths:
        if pos <= offset < pos + w:
            offset = pos
            break
        pos += w
    items = []
    pos = 0
    for i, (label, w) in enumerate(zip(labels, widths)):
        if pos + w > offset and pos < offset + width:
            x = pos - offset
            text = slice_to_width(label, width - x)
            if text:
                items.append((i, x, text))
        pos += w
    return items, offset


# --- 言語表示名 / ブレッドクラム / パス ---

def syntax_display_name(filename, rules):
    """ヘッダーに出す言語名。JSON を JS、Makefile を MK と出さない。"""
    if filename:
        base = os.path.basename(filename)
        if base in ("Makefile", "makefile", "GNUmakefile"):
            return "Make"
        ext = os.path.splitext(base)[1].lower()
        special = {".json": "JSON", ".mk": "Make", ".md": "Markdown",
                   ".markdown": "Markdown"}
        if ext in special:
            return special[ext]
        if rules:
            if rules.get("display_name"):
                return rules["display_name"]
            if ext and ext in rules.get("extensions", []):
                return ext[1:].upper()
    if rules:
        if rules.get("display_name"):
            return rules["display_name"]
        ext_list = rules.get("extensions", [])
        if ext_list:
            return ext_list[0].upper().replace(".", "")
        if rules.get("language_name"):
            return rules["language_name"]
    return "Text"


_GENERIC_SYMBOL_PATTERNS = (
    r"^\s*(?:async\s+def|def|class)\s+([A-Za-z_]\w*)",
    r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)",
    r"^\s*func\s+(?:\([^)]+\)\s+)?([A-Za-z_]\w*)",
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+([A-Za-z_$][\w$]*)",
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>",
    r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)",
    r"^\s*([A-Za-z_][\w-]*)\s*\(\)\s*\{",          # shell 関数
    r"^#{1,6}\s+(.+?)\s*$",                        # Markdown 見出し
)


def find_current_symbol(lines, cursor_y, pattern_str=None):
    """カーソルが属する関数/クラス/見出し名を返す。

    関数を抜けて字下げが戻った行では、その関数名を返さない。
    ルールの symbol_pattern で見つからなければ汎用パターンも試す
    (async def、矢印関数、shell 関数、見出し等)。
    """
    if not lines:
        return None
    cursor_y = max(0, min(cursor_y, len(lines) - 1))
    patterns = []
    if pattern_str:
        try:
            patterns.append(re.compile(pattern_str))
        except re.error:
            pass
    patterns.extend(re.compile(p) for p in _GENERIC_SYMBOL_PATTERNS)
    cursor_line = lines[cursor_y]
    cursor_indent = len(cursor_line) - len(cursor_line.lstrip())
    for i in range(cursor_y, -1, -1):
        line = lines[i]
        for pattern in patterns:
            match = pattern.search(line)
            if not match:
                continue
            groups = [g for g in match.groups() if g]
            if not groups:
                continue
            if i == cursor_y:
                return groups[-1]
            indent = len(line) - len(line.lstrip())
            # 見出しは字下げでスコープが切れない
            if line.lstrip().startswith("#") and pattern_str is None:
                return groups[-1]
            if cursor_line.strip() and cursor_indent <= indent:
                # 関数/クラスを抜けた位置。外側の候補を探し続ける。
                break
            return groups[-1]
    return None


def shorten_home_path(path, home=None):
    """ホーム配下のパスだけを ~/... に短縮する (前方一致の誤爆防止)。"""
    if not path:
        return path
    home = home or os.path.expanduser("~")
    if not home or home == os.sep:
        return path
    path_abs = os.path.abspath(path)
    home_abs = os.path.abspath(home)
    if path_abs == home_abs:
        return "~"
    if path_abs.startswith(home_abs + os.sep):
        return os.path.join("~", os.path.relpath(path_abs, home_abs))
    return path


def unique_backup_name(filename, timestamp, existing=()):
    """衝突しないバックアップ名を作る。

    パス区切りを _ に潰すだけだと /a/b_c と /a_b/c が衝突するので
    絶対パスのハッシュを付け、既存名と重なれば連番を足す。
    """
    import hashlib
    abs_path = os.path.abspath(filename)
    digest = hashlib.sha1(abs_path.encode("utf-8")).hexdigest()[:8]
    safe = filename.replace(os.path.sep, "_").replace(":", "_")
    base = f"{safe}.{digest}.{timestamp}"
    name = base + ".bak"
    taken = set(existing)
    counter = 1
    while name in taken:
        counter += 1
        name = f"{base}.{counter}.bak"
    return name
