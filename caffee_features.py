"""新機能の純粋ロジックと永続化ヘルパー。

セッション復元・最近開いたファイル・行の複製/移動・文字数カウント・
括弧の対応検索・ファジーマッチなど、curses に依存しない部分を集める。
Editor 本体 (caffee.py) から呼ばれるほか、tests/ から直接テストできる。
"""
import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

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


def save_session(path, tabs, active_idx):
    """開いているタブ (ファイル名とカーソル位置) を保存する。

    tabs は {"filename", "cursor_y", "cursor_x", "scroll_offset"} の
    dict のリスト。ファイル名のないタブは保存しない。
    """
    kept = []
    new_active = 0
    for i, t in enumerate(tabs):
        fn = t.get("filename")
        if not fn or "://" in fn:
            continue
        if i == active_idx:
            new_active = len(kept)
        kept.append(t)
    data = {"tabs": kept, "active_idx": new_active}
    return _save_json(path, data)


def load_session(path):
    """保存されたセッションを返す。なければ None。

    存在しないファイルのタブは除外する。
    """
    data = _load_json(path, None)
    if not isinstance(data, dict):
        return None
    raw = data.get("tabs", [])
    if not isinstance(raw, list):
        return None
    tabs = []
    active = 0
    orig_active = data.get("active_idx", 0)
    for i, t in enumerate(raw):
        if not isinstance(t, dict):
            continue
        fn = t.get("filename")
        if not isinstance(fn, str) or not fn or "://" in fn:
            continue
        if not os.path.isfile(fn):
            continue
        if i == orig_active:
            active = len(tabs)
        # カーソル位置などが型違いでも落ちないよう正規化する
        entry = {"filename": fn}
        for key in ("cursor_y", "cursor_x", "scroll_offset"):
            v = t.get(key, 0)
            entry[key] = v if isinstance(v, int) and not isinstance(v, bool) else 0
        entry["pinned"] = bool(t.get("pinned", False))
        tabs.append(entry)
    if not tabs:
        return None
    if not (0 <= active < len(tabs)):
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
        "array": "$${1:arr} = [\n    ${2:key} => $0,\n];",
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
        "println": "println!(\"${1:{}}\", $0);",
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
}

# 拡張子 -> スニペットの言語キー
SNIPPET_LANGUAGE_BY_EXT = {
    ".py": "python",
    ".js": "javascript", ".mjs": "javascript", ".ts": "javascript",
    ".jsx": "javascript", ".tsx": "javascript", ".cjs": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".c": "c", ".h": "c",
    ".cpp": "cpp", ".cc": "cpp", ".hpp": "cpp",
    ".java": "java",
    ".rb": "ruby",
    ".php": "php",
    ".lua": "lua",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell",
    ".html": "html", ".htm": "html",
    ".css": "css", ".scss": "css",
}


def get_snippets(config_snippets, language=None):
    """デフォルトとユーザー設定をマージしたスニペット辞書を返す。

    config_snippets は {"common": {トリガー: 本文}, "python": {...}} 形式。
    言語固有のものが common を上書きする。
    """
    merged = dict(DEFAULT_SNIPPETS.get("common", {}))
    if language:
        merged.update(DEFAULT_SNIPPETS.get(language, {}))
    if isinstance(config_snippets, dict):
        common = config_snippets.get("common")
        if isinstance(common, dict):
            merged.update(common)
        if language:
            lang = config_snippets.get(language)
            if isinstance(lang, dict):
                merged.update(lang)
    return merged


def expand_snippet(body, indent=""):
    """スニペット本文を展開する。

    $1..$9 / ${1:デフォルト} / $0 のタブストップを処理し、
    (行リスト, タブストップ位置リスト) を返す。位置は (行オフセット,
    列, デフォルト文字列の長さ) で、$1, $2, ..., $0 の順。2行目以降には indent を付ける。
    """
    tabstops = {}  # 番号 -> (dy, dx)
    lines = []
    for dy, raw_line in enumerate(body.split("\n")):
        prefix = indent if dy > 0 else ""
        out = prefix
        pos = 0
        for m in re.finditer(r"\$\{(\d+)(?::([^}]*))?\}|\$(\d+)", raw_line):
            out += raw_line[pos:m.start()]
            number = int(m.group(1) or m.group(3))
            default = m.group(2) or ""
            if number not in tabstops:
                tabstops[number] = (dy, len(out), len(default))
            out += default
            pos = m.end()
        out += raw_line[pos:]
        lines.append(out)
    ordered = [tabstops[n] for n in sorted(tabstops, key=lambda n: (n == 0, n))]
    return lines, ordered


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
        start = r * total // height
        end = max(start + 1, (r + 1) * total // height)
        segment = lines[start:end]
        if not segment or all(not line.strip() for line in segment):
            rows.append("")
            continue
        max_len = max(len(line) for line in segment)
        # 80文字で全幅になるようにスケール
        filled = max(1, min(width, round(max_len / 80 * width)))
        rows.append("▮" * filled)
    return rows


def minimap_visible_range(total_lines, scroll_offset, edit_height, minimap_height):
    """ミニマップ上で現在の表示範囲に対応する行範囲 (start, end) を返す。"""
    if total_lines <= 0 or minimap_height <= 0:
        return (0, 0)
    start = scroll_offset * minimap_height // total_lines
    end = (scroll_offset + edit_height) * minimap_height // total_lines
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

def compile_search_pattern(query, regex_mode, case_sensitive=False,
                           whole_word=False):
    """検索パターンをコンパイルする。(pattern, error) を返す。

    regex_mode が False ならクエリをリテラルとして扱う。
    case_sensitive が False なら大文字小文字を区別しない（従来動作）。
    whole_word が True なら単語境界で囲む。
    """
    source = query if regex_mode else re.escape(query)
    if whole_word:
        source = r"\b(?:" + source + r")\b"
    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        return re.compile(source, flags), None
    except re.error as e:
        return None, str(e)


def find_all_matches(lines, pattern):
    """lines 中の全マッチを (y, start, end) のリストで返す。"""
    results = []
    for y, line in enumerate(lines):
        for match in pattern.finditer(line):
            results.append((y, match.start(), match.end()))
    return results


def next_match_index(current, total, direction=1):
    """次のマッチ番号を返す（末尾/先頭で回り込む）。total=0 なら -1。"""
    if total <= 0:
        return -1
    if current < 0:
        return 0 if direction >= 0 else total - 1
    return (current + direction) % total


# --- 検索履歴 ---

SEARCH_HISTORY_LIMIT = 50


def load_search_history(path):
    """検索履歴（新しい順の文字列リスト）を返す。壊れていれば空。"""
    data = _load_json(path, [])
    if not isinstance(data, list):
        return []
    return [q for q in data if isinstance(q, str) and q][:SEARCH_HISTORY_LIMIT]


def add_search_history(path, query, limit=SEARCH_HISTORY_LIMIT):
    """検索語を履歴の先頭に追加して保存し、新しい履歴を返す。

    空文字は追加しない。同じ語が既にあれば先頭へ繰り上げる。
    """
    history = load_search_history(path)
    query = (query or "").strip()
    if not query:
        return history
    history = [q for q in history if q != query]
    history.insert(0, query)
    history = history[:limit]
    _save_json(path, history)
    return history


# --- ファイル横断検索 (:grep) ---

GREP_RESULT_LIMIT = 500
GREP_MAX_FILE_SIZE = 1024 * 1024
_GREP_SKIP_DIRS = {"__pycache__", "node_modules", ".venv", "venv"}


def _is_secret_filename(name):
    return name == ".env" or name.startswith(".env.")


def parse_grep_command(rest):
    """`:grep` の引数文字列を解釈する。

    戻り値: (options dict, error)。options は query / regex /
    case_sensitive / whole_word。デフォルトはリテラル・大文字小文字を
    区別しない。-r/--regex、-s/--case-sensitive、-w/--whole-word、
    `--` 以降はそのまま検索語（空白入り可）。
    """
    options = {"query": "", "regex": False,
               "case_sensitive": False, "whole_word": False}
    rest = (rest or "").strip()
    if not rest:
        return options, "Usage: grep [-r] [-s] [-w] <query>"
    try:
        parts = shlex.split(rest)
    except ValueError:
        parts = rest.split()
    query_parts = []
    i = 0
    while i < len(parts):
        part = parts[i]
        if part == "--":
            query_parts.extend(parts[i + 1:])
            break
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
    options["query"] = " ".join(query_parts).strip()
    if not options["query"]:
        return options, "Usage: grep [-r] [-s] [-w] <query>"
    return options, None


def _grep_python(root, pattern, limit):
    """Python走査で grep する。(results, truncated) を返す。

    results は (相対パス, 行番号1始まり, 列0始まり, 行テキスト)。
    隠しディレクトリ・.env系・バイナリ・1MB超は除外する。
    """
    results = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith(".") and d not in _GREP_SKIP_DIRS)
        for name in sorted(filenames):
            if _is_secret_filename(name):
                continue
            full = os.path.join(dirpath, name)
            try:
                if not os.path.isfile(full) or os.path.getsize(full) > GREP_MAX_FILE_SIZE:
                    continue
                with open(full, "rb") as f:
                    raw = f.read()
            except OSError:
                continue
            if b"\x00" in raw[:8192]:
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            rel = os.path.relpath(full, root)
            for lineno, line in enumerate(text.splitlines(), 1):
                match = pattern.search(line)
                if match:
                    results.append((rel, lineno, match.start(), line))
                    if len(results) > limit:
                        return results[:limit], True
    return results, False


def parse_rg_output(output):
    """`rg --null --line-number --column` の出力を結果リストにする。"""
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
            col = max(0, int(parts[1]) - 1)
        except ValueError:
            continue
        if _is_secret_filename(os.path.basename(path)):
            continue
        if path.startswith("./"):
            path = path[2:]
        results.append((path, lineno, col, parts[2]))
    return results


def _grep_rg(root, options, limit):
    """ripgrep で grep する。失敗時は None（フォールバック用）。"""
    cmd = ["rg", "--no-heading", "--line-number", "--column", "--null",
           "--color=never", "--max-filesize", "1M",
           "--glob", "!.env", "--glob", "!.env.*"]
    if not options["regex"]:
        cmd.append("--fixed-strings")
    if not options["case_sensitive"]:
        cmd.append("--ignore-case")
    if options["whole_word"]:
        cmd.append("--word-regexp")
    cmd += ["--", options["query"], "."]
    try:
        proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True,
                                errors="replace")
    except OSError:
        return None
    lines = []
    truncated = False
    try:
        for line in proc.stdout:
            lines.append(line.rstrip("\n"))
            if len(lines) > limit:
                truncated = True
                proc.kill()
                break
        proc.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        try:
            proc.kill()
        except OSError:
            pass
        return None
    if proc.returncode not in (0, 1, -9) and not lines:
        return None
    results = parse_rg_output("\n".join(lines))
    if len(results) > limit:
        return results[:limit], True
    return results, truncated


def grep_search(root, query, regex=False, case_sensitive=False,
                whole_word=False, limit=GREP_RESULT_LIMIT, use_rg=True):
    """root 以下を横断検索する。(results, truncated, error) を返す。

    results は (相対パス, 行番号1始まり, 列0始まり, 行テキスト)。
    ripgrep があれば使い（.gitignore 尊重）、なければ Python 走査。
    """
    pattern, error = compile_search_pattern(
        query, regex, case_sensitive=case_sensitive, whole_word=whole_word)
    if error:
        return [], False, f"Regex Error: {error}"
    options = {"query": query, "regex": regex,
               "case_sensitive": case_sensitive, "whole_word": whole_word}
    if use_rg and shutil.which("rg"):
        got = _grep_rg(root, options, limit)
        if got is not None:
            results, truncated = got
            return results, truncated, None
    results, truncated = _grep_python(root, pattern, limit)
    return results, truncated, None


def expand_replacement(match, template, regex_mode):
    """置換文字列を展開する。regex_mode なら \\1 等の後方参照を解決する。

    不正な後方参照の場合は (None, エラー文字列) を返す。
    """
    if not regex_mode:
        return template, None
    try:
        return match.expand(template), None
    except Exception as e:  # re.error / IndexError 等
        return None, str(e)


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
                    ts = int(value)
                    current["date"] = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                except (ValueError, OverflowError, OSError):
                    current["date"] = ""
            elif len(key) >= 7 and all(c in "0123456789abcdef" for c in key):
                current["hash"] = key[:7]
    lines = []
    for e in entries:
        lines.append(
            f"{e.get('hash', '???????')} {e.get('author', '?')} "
            f"{e.get('date', '')} | {e.get('content', '')}"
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
        self.limit = max(1, limit) if isinstance(limit, int) else 50
        self._undo = []
        self._redo = []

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

def sanitize_config(user_config, defaults):
    """ユーザー設定をデフォルトの型に合わせて検証し、安全な dict を返す。

    型が合わない値はデフォルトに戻す。数値文字列 ("4") は数値へ変換する。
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
            # bool に加えて "auto" 等の文字列も受ける
            if isinstance(value, bool):
                result[key] = value
            elif isinstance(value, str) and value.strip().lower() in (
                    "auto", "manual", "off", "true", "false"):
                result[key] = value.strip().lower()
        elif isinstance(default, bool):
            if isinstance(value, bool):
                result[key] = value
            elif isinstance(value, str) and value.lower() in ("true", "false", "1", "0", "yes", "no"):
                result[key] = value.lower() in ("true", "1", "yes")
        elif isinstance(default, int):
            if isinstance(value, bool):
                pass
            elif isinstance(value, int):
                result[key] = value
            elif isinstance(value, str):
                try:
                    result[key] = int(value)
                except ValueError:
                    pass
        elif isinstance(default, float):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                result[key] = float(value)
            elif isinstance(value, str):
                try:
                    result[key] = float(value)
                except ValueError:
                    pass
        elif isinstance(default, str):
            if isinstance(value, str):
                result[key] = value
        elif isinstance(default, list):
            if isinstance(value, list):
                result[key] = [v for v in value if isinstance(v, str)]
        elif isinstance(default, dict):
            if isinstance(value, dict):
                merged = _copy.deepcopy(default)
                for k, v in value.items():
                    if isinstance(v, str):
                        merged[k] = v
                result[key] = merged
        else:
            result[key] = value
    return result


# --- 改行の保持 ---

def split_content(text):
    """テキストを (行リスト, 改行コード, 末尾改行の有無) に分解する。"""
    if "\r\n" in text:
        newline = "\r\n"
    elif "\r" in text:
        newline = "\r"
    else:
        newline = "\n"
    final_newline = text.endswith(("\n", "\r"))
    lines = text.splitlines()
    return (lines if lines else [""]), newline, final_newline


def join_content(lines, newline="\n", final_newline=True):
    """行リストを改行コードと末尾改行を保って結合する。"""
    text = newline.join(lines)
    if final_newline:
        text += newline
    return text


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
UPDATE_CHECK_INTERVAL = 24 * 60 * 60  # 確認は1日1回まで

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


def should_check_update(last_checked, now, interval=UPDATE_CHECK_INTERVAL):
    """前回確認から interval 秒以上経っていれば True。"""
    if not isinstance(last_checked, (int, float)) or isinstance(last_checked, bool):
        return True
    return now - last_checked >= interval


def load_update_state(path):
    """前回確認時刻と最新正式版のキャッシュを読む。壊れていれば空 dict。"""
    data = _load_json(path, {})
    return data if isinstance(data, dict) else {}


def save_update_state(path, last_checked, latest_version):
    return _save_json(path, {
        "last_checked": last_checked,
        "latest_version": latest_version,
    })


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
            "--upgrade", "caffee"]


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
    lines = [line.strip() for line in (stderr or "").splitlines()
             if line.strip()]
    detail = lines[-1] if lines else f"pip exited with code {returncode}"
    if len(detail) > 120:
        detail = detail[:117] + "..."
    return False, f"Upgrade failed: {detail}"
