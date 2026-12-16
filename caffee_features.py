"""新機能の純粋ロジックと永続化ヘルパー。

セッション復元・最近開いたファイル・行の複製/移動・文字数カウント・
括弧の対応検索・ファジーマッチなど、curses に依存しない部分を集める。
Editor 本体 (caffee.py) から呼ばれるほか、tests/ から直接テストできる。
"""
import json
import os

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
    return sum(len(line) for line in lines)


def count_selection_characters(lines, start, end):
    """選択範囲 (start, end) の文字数 (改行を除く) を返す。

    start/end は (y, x) で、順序はどちらでもよい。
    """
    if start is None or end is None:
        return 0
    (sy, sx), (ey, ex) = sorted([start, end])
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
    c = candidate.lower()
    score = 0
    pos = 0
    prev_matched = False
    for i, ch in enumerate(c):
        if pos < len(q) and ch == q[pos]:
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
            path = os.path.join(dirpath, name)
            if root != ".":
                path = os.path.relpath(path, root)
            else:
                path = os.path.relpath(path, ".")
            results.append(path)
            if len(results) >= limit:
                return sorted(results)
    return sorted(results)


# --- 永続化 (セッション / 最近開いたファイル) ---

def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def _save_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def save_session(path, tabs, active_idx):
    """開いているタブ (ファイル名とカーソル位置) を保存する。

    tabs は {"filename", "cursor_y", "cursor_x", "scroll_offset"} の
    dict のリスト。ファイル名のないタブは保存しない。
    """
    data = {
        "tabs": [t for t in tabs if t.get("filename")],
        "active_idx": active_idx,
    }
    return _save_json(path, data)


def load_session(path):
    """保存されたセッションを返す。なければ None。

    存在しないファイルのタブは除外する。
    """
    data = _load_json(path, None)
    if not isinstance(data, dict):
        return None
    tabs = [
        t for t in data.get("tabs", [])
        if isinstance(t, dict) and t.get("filename") and os.path.exists(t["filename"])
    ]
    if not tabs:
        return None
    active = data.get("active_idx", 0)
    if not isinstance(active, int) or not (0 <= active < len(tabs)):
        active = 0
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
