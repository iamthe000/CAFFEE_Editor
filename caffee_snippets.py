"""スニペット定義と展開。

デフォルトスニペット (DEFAULT_SNIPPETS) と、トリガー判定・
タブストップ付き展開の純粋処理。展開後のカーソル/ミラー管理は
Editor 本体 (caffee.py) 側にある。
"""
import os
import re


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
    # 優先順位: commonデフォルト < ユーザーcommon
    #           < 言語固有デフォルト < ユーザー言語固有。
    # ユーザーの common 定義が言語固有デフォルト (python の def 等) を
    # 上書きしてしまうと、その言語では意図しない本文が展開されるため、
    # 言語固有デフォルトをユーザー common より優先する。言語固有で
    # 上書きしたい場合はユーザー側も言語セクションに書く。
    merged = _common_snippets_for_language(language)
    user = {}
    if isinstance(config_snippets, dict):
        for section in ("common", language):
            if not section:
                continue
            entries = config_snippets.get(section)
            if isinstance(entries, dict):
                user[section] = {
                    trigger: body for trigger, body in entries.items()
                    if isinstance(trigger, str) and trigger
                    and isinstance(body, str)}
    merged.update(user.get("common", {}))
    if language:
        merged.update(DEFAULT_SNIPPETS.get(language, {}))
        merged.update(user.get(language, {}))
    return merged


_SNIPPET_GUARD_BEFORE = set("._-#$</:@\\")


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


def _unescape_snippet_default(text):
    """${1:\\{\\}} のようなデフォルト値中のエスケープを戻す。

    $$ と \\$ はリテラルの $ になる (${1:$$} は $)。
    入れ子の ${2:x} はその既定値 x に平坦化する (内側のタブストップ
    までは作らないが、記号がそのまま残るよりはましなため)。
    左から1回だけ走査するので、\\$ の後ろの $ と合わせて $$ に
    化けるような二重変換はしない。
    """
    out = []
    i = 0
    text = text or ""
    while i < len(text):
        if text.startswith("$$", i):
            out.append("$")
            i += 2
            continue
        m = re.match(r"\$\{(\d+)(?::|\||\})", text[i:])
        if m:
            # 入れ子プレースホルダを対応する } まで読み、既定値へ平坦化
            depth = 1
            j = i + 2
            while j < len(text) and depth:
                if text[j] == "\\":
                    j += 2
                    continue
                if text.startswith("${", j):
                    depth += 1
                    j += 2
                    continue
                if text[j] == "}":
                    depth -= 1
                j += 1
            inner = text[i + m.end():j - 1] if depth == 0 else ""
            if text[i + m.end() - 1] == "|":
                inner = inner[:-1] if inner.endswith("|") else inner
                out.append(_snippet_choice_default(inner))
            elif text[i + m.end() - 1] == ":":
                out.append(_unescape_snippet_default(inner))
            i = j if depth == 0 else len(text)
            continue
        if text[i] == "\\" and i + 1 < len(text) \
                and text[i + 1] in "{} \\$|,":
            out.append(text[i + 1])
            i += 2
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _snippet_choice_default(text):
    """${1|a,b,c|} の選択肢文字列から先頭の選択肢を取り出す。"""
    parts = []
    current = []
    i = 0
    while i < len(text or ""):
        char = text[i]
        if text.startswith("$$", i):
            current.append("$")
            i += 2
            continue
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

    本文中の行頭スペースの最小インデントを1レベルとみなし、
    tab_width スペース (use_soft_tabs=False ならタブ1文字) に置き換える。
    最小インデントが単位で割り切れない行 (6, 12 のような6スペース
    単位) は最大公約数を単位にする。単位に満たない端数 (整列用の
    追加スペース) は比率で換算し、そのまま残して崩れないようにする。
    タブ字下げの本文は use_soft_tabs ならスペースへ変換する。
    空白だけの行は空行にする (行末空白を残さない)。
    1スペース字下げのように単位を判定できない本文は触らない。
    """
    width = tab_width if isinstance(tab_width, int) \
        and not isinstance(tab_width, bool) else 4
    width = max(1, min(width, 16))
    lines = body.split("\n")
    counts = []
    for line in lines:
        stripped = line.lstrip(" ")
        if stripped and len(line) > len(stripped) \
                and not line.startswith("\t"):
            counts.append(len(line) - len(stripped))
    source_unit = None
    if counts:
        smallest = min(counts)
        if smallest >= 2:
            if smallest <= 4 or all(c % smallest == 0 for c in counts):
                # 4と6 (整列) のような場合は最小値が単位
                source_unit = smallest
            else:
                # 8と12 のように途中レベルから始まる本文は公約数が単位
                gcd = counts[0]
                for c in counts[1:]:
                    gcd = _math_gcd(gcd, c)
                source_unit = gcd if gcd >= 2 else smallest
    unit = " " * width if use_soft_tabs else "\t"
    out_lines = []
    for line in lines:
        if not line.strip():
            out_lines.append("")
            continue
        if line.startswith("\t"):
            if use_soft_tabs:
                tabs = len(line) - len(line.lstrip("\t"))
                rest = line[tabs:]
                line = " " * (width * tabs) + rest
            out_lines.append(line)
            continue
        stripped = line.lstrip(" ")
        indent_len = len(line) - len(stripped)
        if indent_len and source_unit:
            levels, rest = divmod(indent_len, source_unit)
            # 整列用の端数は新しい単位との比率で換算する
            scaled_rest = round(rest * width / source_unit)
            line = unit * levels + " " * scaled_rest + stripped
        out_lines.append(line)
    return "\n".join(out_lines)


def _math_gcd(a, b):
    while b:
        a, b = b, a % b
    return a


def _snippet_matching_brace(body, start):
    """body[start:start+2] == '${' に対応する '}' の位置を返す。

    入れ子の ${...} とエスケープを数える。対応がなければ None。
    """
    depth = 1
    i = start + 2
    while i < len(body):
        if body[i] == "\\":
            i += 2
            continue
        if body.startswith("${", i):
            depth += 1
            i += 2
            continue
        if body[i] == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _parse_snippet_body(body):
    """スニペット本文をトークン列にする。

    トークンは ("text", 文字列) / ("stop", 番号, デフォルト)。
    入れ子のプレースホルダ ${1:${2:${3:x}}} は対応する } まで
    読み、デフォルトへ平坦化する。変数 ($TM_FILENAME 等) と
    変換 (${1/regex/format/}) は未対応で、そのままリテラルとして
    残す (README 参照)。
    """
    tokens = []
    text = []
    i = 0

    def flush():
        if text:
            tokens.append(("text", "".join(text)))
            text.clear()

    while i < len(body):
        if body.startswith("$$", i) or body.startswith("\\$", i):
            text.append("$")
            i += 2
            continue
        if body.startswith("${", i):
            close = _snippet_matching_brace(body, i)
            if close is None:
                text.append(body[i:])
                break
            inner = body[i + 2:close]
            m = re.match(r"(\d+)(.*)\Z", inner, re.DOTALL)
            if m and (not m.group(2) or m.group(2).startswith(":")
                      or (m.group(2).startswith("|")
                          and m.group(2).endswith("|")
                          and len(m.group(2)) >= 2)):
                flush()
                number = int(m.group(1))
                rest = m.group(2)
                if rest.startswith("|"):
                    default = _snippet_choice_default(rest[1:-1])
                elif rest.startswith(":"):
                    default = _unescape_snippet_default(rest[1:])
                else:
                    default = ""
                tokens.append(("stop", number, default))
            else:
                # 変数・変換は未対応: そのまま残す
                text.append(body[i:close + 1])
            i = close + 1
            continue
        m = re.match(r"\$(\d+)", body[i:])
        if m:
            flush()
            tokens.append(("stop", int(m.group(1)), ""))
            i += m.end()
            continue
        text.append(body[i])
        i += 1
    flush()
    return tokens


def expand_snippet_detailed(body, indent="", tab_width=None,
                            use_soft_tabs=True):
    """スニペット本文を展開し、ミラー付きタブストップ群も返す。

    戻り値は (行リスト, グループリスト)。グループは
    {"number": 番号, "positions": [(行オフセット, 列, 長さ), ...],
     "text": デフォルト文字列} で、同じ番号の出現 (ミラー) を全て含む。
    順序は $1, $2, ..., $0。$$ はリテラルの $ になる。
    入れ子のデフォルト ${1:${2:x}} は内側のデフォルトに平坦化する
    (内側のタブストップは作らない)。変数と変換は未対応で
    リテラルのまま残る。
    tab_width を渡すと本文のインデント単位を設定に合わせる
    (use_soft_tabs=False ならタブ)。2行目以降には indent を付ける。
    """
    if not isinstance(body, str):
        return [""], []
    if tab_width is not None or not use_soft_tabs:
        body = _reindent_snippet_body(body, tab_width, use_soft_tabs)
    tokens = _parse_snippet_body(body)
    # 番号ごとの正規デフォルト (最初に現れた空でないもの) を決める
    canonical = {}
    for token in tokens:
        if token[0] == "stop" and token[2] \
                and not canonical.get(token[1]):
            canonical[token[1]] = token[2]
    groups = {}
    lines = [""]
    fresh_line = False  # 改行直後で indent 未付与

    def append_text(segment):
        nonlocal fresh_line
        parts = segment.split("\n")
        for index, part in enumerate(parts):
            if index > 0:
                lines.append("")
                fresh_line = True
            if part:
                if fresh_line and len(lines) > 1:
                    lines[-1] += indent
                fresh_line = False
                lines[-1] += part

    for token in tokens:
        if token[0] == "text":
            append_text(token[1])
        else:
            _, number, _default = token
            text = canonical.get(number, "")
            if fresh_line and len(lines) > 1:
                lines[-1] += indent
                fresh_line = False
            group = groups.setdefault(
                number, {"number": number, "positions": [],
                         "text": text})
            group["positions"].append(
                (len(lines) - 1, len(lines[-1]), len(text)))
            append_text(text)
    # 空白だけの行は空行にする (行末空白を残さない)。ただし
    # タブストップの位置がある行は触らない。
    stop_lines = {pos[0] for group in groups.values()
                  for pos in group["positions"]}
    for index, line in enumerate(lines):
        if index not in stop_lines and not line.strip():
            lines[index] = ""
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


