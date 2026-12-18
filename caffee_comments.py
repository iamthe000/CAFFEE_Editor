"""コメント削除 (:delcomm) の文字列処理。

言語ごとのコメント構文判定と、文字列・heredoc 等を壊さないための
スキャナ。判定できない構文は触らない方針。
"""
import re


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


_COMMENT_LANGUAGE_BY_EXT = {
    ".py": "python", ".pyw": "python", ".pyi": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".jsx": "javascript", ".ts": "typescript", ".tsx": "typescript",
    ".mts": "typescript", ".cts": "typescript",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell",
    ".mk": "makefile", ".pl": "perl", ".pm": "perl",
    ".rb": "ruby", ".php": "php", ".lua": "lua",
    ".rs": "rust", ".kt": "kotlin", ".kts": "kotlin",
    ".swift": "swift", ".dart": "dart", ".go": "go",
    ".java": "java", ".c": "c_cpp", ".cpp": "c_cpp", ".cc": "c_cpp",
    ".cxx": "c_cpp", ".h": "c_cpp", ".hpp": "c_cpp",
    ".css": "css", ".scss": "css", ".less": "css",
    ".html": "html", ".htm": "html", ".vue": "html",
    ".ex": "elixir", ".exs": "elixir", ".caffeine": "caffeine",
}


_NESTED_BLOCK_LANGUAGES = {"rust", "kotlin", "swift", "dart"}


_JS_LANGUAGES = {"javascript", "typescript"}


def _comment_language(rules, line_tokens, blocks):
    """ルールから言語名を推定する。判定できなければ None。

    heredoc・正規表現リテラル・入れ子ブロックコメントのような
    言語固有構文の判定に使う。comment_language フィールドが
    あればそれを優先し、なければ拡張子・コメント記号から推定する。
    """
    lang = rules.get("comment_language") or rules.get("language_name")
    if lang:
        return lang
    for ext in rules.get("extensions") or []:
        if ext in _COMMENT_LANGUAGE_BY_EXT:
            return _COMMENT_LANGUAGE_BY_EXT[ext]
    starts = {start for start, _end in blocks}
    if "--[[" in starts or "--" in line_tokens:
        return "lua"
    if "<!--" in starts:
        return "html"
    if "#" in line_tokens and "//" in line_tokens:
        return "php"
    return None


def _needs_space_between(prev_char, next_char):
    """ブロックコメント削除で前後のトークンが結合してしまうか。

    int/**/x; を intx; に、a-/**/-b を a--b にしないため。
    a/**/.b (CSS セレクタ) のように空白を入れると意味が変わる
    結合は対象にしない。
    """
    if not prev_char or not next_char:
        return False
    if prev_char.isspace() or next_char.isspace():
        return False
    if (prev_char.isalnum() or prev_char in "_$") and \
            (next_char.isalnum() or next_char in "_$"):
        return True
    if prev_char.isdigit() and next_char == ".":
        return True
    if prev_char == "." and next_char.isdigit():
        return True
    pair = prev_char + next_char
    if pair in ("++", "--", "<<", ">>", "==", "!=", "<=", ">=",
                "&&", "||", "+=", "-=", "*=", "/=", "%=", "&=",
                "|=", "^=", "->", "::", "=>", "**", "//", "/*",
                "..", "??", "?.", "##"):
        return True
    return prev_char == next_char and prev_char in "+-<>!&|=*/%#@^~"


def _in_bare_url(line, i):
    """line[i] が裸の URL (https://... の途中) の中にあるか。

    curl https://example.com/#frag の # や、URL 中の2つ目の // を
    コメントと誤認しないため。空白で区切られたトークン内に
    scheme:// があり、その後ろにある場合だけ真。
    """
    start = i
    while start > 0 and not line[start - 1].isspace():
        start -= 1
    segment = line[start:i]
    return re.search(r"[A-Za-z][A-Za-z0-9+.-]*://", segment) is not None


def _parse_heredoc(line, i, lang, prev_char, prev_word):
    """line[i:] の heredoc 開始を解釈する。

    戻り値は (終端位置, エントリ) または None。エントリは
    {delim, indent_ok, strip_tabs, closing_remainder}。
    シフト演算子 (<<) と紛らわしい場合は None (触らない側) にする。
    """
    rest = line[i:]
    if lang == "php":
        m = re.match(r"<<<[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", rest)
        if not m:
            return None
        return i + m.end(), {"delim": m.group(2), "indent_ok": True,
                             "strip_tabs": False,
                             "closing_remainder": True}
    if lang == "shell":
        if rest.startswith("<<<") or not rest.startswith("<<"):
            return None
        m = re.match(
            r"<<(-)?[ \t]*(?:(['\"])([^'\"]+)\2|\\?([^\s;&|()<>]+))",
            rest)
        if not m:
            return None
        delim = m.group(3) or m.group(4)
        return i + m.end(), {"delim": delim,
                             "indent_ok": bool(m.group(1)),
                             "strip_tabs": bool(m.group(1)),
                             "closing_remainder": False}
    if lang == "perl":
        # $a<<EOF はシフト演算子。直前がオペランド (変数・数値・
        # 閉じ括弧等) なら heredoc でない。print <<EOF のような
        # 関数名の後ろは heredoc。
        before = line[:i].rstrip()
        if before and (before[-1] in ")]}"
                       or before[-1].isdigit()
                       or re.search(r"[$@%][A-Za-z_][\w:]*$", before)
                       or re.search(r"[$@%]\{[^}]*\}$", before)):
            return None
        if before and prev_word and before.endswith(prev_word) \
                and not re.search(
                    r"(?:^|[=(:,;{]\s*)" + re.escape(prev_word) + r"$",
                    before) \
                and prev_word not in ("print", "say", "printf",
                                      "return"):
            # return foo <<EOF のような判定不能な形は触らない
            return None
        m = re.match(
            r"<<(~)?[ \t]*(?:(['\"`])([A-Za-z_][A-Za-z0-9_]*)\2"
            r"|([A-Za-z_][A-Za-z0-9_]*))", rest)
        if not m:
            return None
        return i + m.end(), {"delim": m.group(3) or m.group(4),
                             "indent_ok": bool(m.group(1)),
                             "strip_tabs": False,
                             "closing_remainder": False}
    if lang == "ruby":
        m = re.match(
            r"<<([~-])?(['\"`]?)([A-Za-z_][A-Za-z0-9_]*)\2", rest)
        if not m:
            return None
        squiggly = bool(m.group(1))
        quoted = bool(m.group(2))
        delim = m.group(3)
        if not squiggly and not quoted:
            # arr << item (追加) / a << b (シフト) との区別。
            # 大文字の区切り子か、項の位置 (= ( , 等の後ろ) なら
            # heredoc とみなす。判定できないものは触らない。
            operand_before = prev_char and (
                prev_char in ")]}" or prev_char.isdigit())
            term_position = (
                prev_char is None
                or prev_char in "=(:,[!&|?+-*/%<>~^;"
                or prev_word in ("return", "puts", "print", "p",
                                 "raise", "yield", "if", "unless",
                                 "while", "until", "when", "and",
                                 "or", "not", "then", "do"))
            if operand_before:
                return None
            if not term_position and not (
                    delim.isupper() and len(delim) >= 2):
                return None
        return i + m.end(), {"delim": delim, "indent_ok": squiggly,
                             "strip_tabs": False,
                             "closing_remainder": False}
    return None


def _heredoc_delimiter_end(line, entry):
    """line が heredoc 終端行なら区切り子の終端位置を返す。

    終端でなければ None。PHP のように終端子の後ろにコードが
    続く言語では、その開始位置として使える。
    """
    delim = entry["delim"]
    if entry["strip_tabs"]:
        stripped = line.lstrip("\t")
        if stripped == delim:
            return len(line)
        return None
    if entry["indent_ok"]:
        m = re.match(r"[ \t]*" + re.escape(delim) + r"(?![A-Za-z0-9_])",
                     line)
        if not m:
            return None
        if entry["closing_remainder"]:
            return m.end()
        return len(line) if not line[m.end():].strip() else None
    return len(line) if line == delim else None


_JS_REGEX_KEYWORDS = {
    "return", "typeof", "case", "delete", "void", "in", "of",
    "instanceof", "new", "yield", "await", "else", "do",
}


def _scan_js_regex(line, i):
    """line[i] == '/' の正規表現リテラルの終端位置を返す。

    閉じていない (判定不能) 場合は None。
    """
    j = i + 1
    in_class = False
    while j < len(line):
        char = line[j]
        if char == "\\":
            j += 2
            continue
        if in_class:
            if char == "]":
                in_class = False
        elif char == "[":
            in_class = True
        elif char == "/":
            j += 1
            while j < len(line) and line[j].isalpha():
                j += 1
            return j
        j += 1
    return None


_DELIMITER_PAIRS = {"(": ")", "[": "]", "{": "}", "<": ">"}


def _quoted_frame(open_delim, interp=False, regex=False,
                  second_part=False, end_delim=None):
    """quote演算子・sigil・正規表現リテラル用のフレームを作る。

    open_delim が括弧系なら入れ子を数え、それ以外は同じ文字が
    終端になる。end_delim を渡すと三重引用符 sigil のような
    複数文字の終端にできる。second_part は Perl の s/// / tr///
    の後半 (置換側) が続くことを表す。
    """
    if end_delim is None:
        end_delim = _DELIMITER_PAIRS.get(open_delim, open_delim)
    return {
        "type": "quoted",
        "open_delim": open_delim if open_delim in _DELIMITER_PAIRS
        and end_delim == _DELIMITER_PAIRS[open_delim] else None,
        "end_delim": end_delim,
        "depth": 0,
        "escape": True,
        "interp": bool(interp),
        "regex": bool(regex),
        "in_class": False,
        "class_first": False,
        "brace_depth": 0,
        "second_part": bool(second_part),
        "can_span": True,
    }


def _term_position(prev_char, prev_word, keywords=()):
    """直前のトークンから見て項 (リテラル) が来得る位置か。"""
    if prev_word in keywords:
        return True
    if prev_char is None:
        return True
    return prev_char in "(,=:[!&|?{};+-*%<>^~"


_RUBY_REGEX_KEYWORDS = {
    "return", "if", "unless", "while", "until", "when", "and", "or",
    "not", "then", "do", "elsif", "case", "in", "yield", "raise",
    "puts", "print", "p",
}

_PERL_REGEX_KEYWORDS = {
    "return", "if", "unless", "while", "until", "split", "grep",
    "map", "sort", "print", "say", "printf", "and", "or", "not",
    "elsif", "when", "given",
}


def _parse_quote_operator(line, i, lang, prev_char, prev_word):
    """line[i:] の quote演算子/sigil を解釈する。

    戻り値は (終端位置, フレーム) または None。Ruby の
    %w[]/%q{}/%r{}、Perl の q{}/qq{}/qw()/qr//s///、Elixir の
    ~s()/~w[]/~r// 等の中にある # をコメントと誤認しないため。
    判定できない形 (剰余演算子と紛らわしい % 等) は None を返し、
    通常走査に任せる。
    """
    rest = line[i:]
    space_before = i == 0 or line[i - 1].isspace()
    if lang == "ruby":
        m = re.match(r"%([wWiIqQrsx])([^A-Za-z0-9\s])", rest)
        if m:
            # a%w[b] のようにオペランドに密着した % は剰余の可能性が
            # 高い。空白を挟む場合はメソッド引数の %w[] として守る
            # (剰余だったとしても終端の後ろのコメントは消える)。
            if not space_before and prev_char is not None and (
                    prev_char.isalnum() or prev_char in "_$)]}'\"`"):
                return None
            kind = m.group(1)
            return i + m.end(), _quoted_frame(
                m.group(2), interp=kind in "WIQrx",
                regex=(kind == "r"))
        m = re.match(r"%([^A-Za-z0-9\s%])", rest)
        if m and _term_position(prev_char, prev_word,
                                _RUBY_REGEX_KEYWORDS):
            # %(...) は二重引用符相当の文字列
            return i + m.end(), _quoted_frame(m.group(1), interp=True)
        return None
    if lang == "perl":
        if i > 0 and (line[i - 1].isalnum() or line[i - 1] in "_$@%&"):
            return None
        if line[:i].endswith("->"):
            return None
        m = re.match(r"(qq|qw|qr|qx|q|m|s|tr|y)([^A-Za-z0-9\s])", rest)
        if not m:
            return None
        op, delim = m.group(1), m.group(2)
        before = line[:i].rstrip()
        if before.endswith("{") and len(before) >= 2 and (
                before[-2].isalnum() or before[-2] in "_$@%)]}") \
                and delim in "})]=,":
            # $h{q} / $h{q=>1} の q はハッシュキーの裸語で、
            # quote演算子ではない
            return None
        if delim == "=" and op in ("m", "s", "y", "tr"):
            # =~ の = を区切り子と誤認しない
            return None
        # オペランドの直後に密着する単文字演算子は、変数・裸語との
        # 除算等の可能性が高いので触らない (例: $a s/b/ は不正だが
        # foo(s/2) のような形)。=~ の後ろ等は prev_char が演算子。
        if op in ("m", "s", "y") and not space_before \
                and prev_char is not None and (
                    prev_char.isalnum() or prev_char in "_$)]}"):
            return None
        return i + m.end(), _quoted_frame(
            delim, interp=False,  # Perl の補間は $var 形式で #{ ではない
            regex=op in ("qr", "m", "s"),
            second_part=op in ("s", "tr", "y"))
    if lang == "elixir":
        m = re.match(r"~([A-Za-z])(\"\"\"|'''|[\(\[\{<\|/\"'])", rest)
        if not m:
            return None
        letter, delim = m.group(1), m.group(2)
        interp = letter.islower()
        if len(delim) == 3:
            return i + m.end(), _quoted_frame(
                delim, interp=interp, end_delim=delim)
        return i + m.end(), _quoted_frame(
            delim, interp=interp, regex=(letter in "rR"))
    return None


def delete_comments(lines, rules):
    """コメントを削除した (新しい行リスト, 変更行数) を返す。

    文字列リテラル・テンプレートリテラル・正規表現リテラル・
    heredoc・長文字列の中のコメント記号は消さない。判定できない
    行・構文は触らない (安全側)。コメント概念のない言語
    (Markdown/JSON 等) では None を返す。行末空白は変更しない:
    コメント部分だけを取り除き、それ以外の文字はそのまま残す。
    行全体がコメントの行 (ブロックコメントの中間行・空行を含む)
    は行ごと削除する。ブロックコメント削除でトークンが結合する
    場合 (int/**/x;) は空白を1つ入れる。
    """
    syntax = comment_syntax_for_rules(rules)
    if syntax is None:
        return None
    line_tokens, blocks, quotes = syntax
    # 長いトークンを優先 (--[[ を -- より先に判定する等)
    line_tokens = sorted(line_tokens, key=len, reverse=True)
    blocks = sorted(blocks, key=lambda b: len(b[0]), reverse=True)
    lang = _comment_language(rules, line_tokens, blocks)
    nested_blocks = lang in _NESTED_BLOCK_LANGUAGES
    triple_langs = {"python", "kotlin", "swift", "java", "dart",
                    "elixir"}
    span_string_langs = {"ruby", "php", "shell", "perl", "elixir",
                         "rust", "html"}

    out_lines = []
    changed = 0
    # フレームスタック: block / string / template / fstring /
    # interp / longstring。template・fstring・interp は
    # brace_depth > 0 の間は式の中 (コードとして走査) 。
    stack = []
    heredoc_queue = []
    heredoc_active = None
    ruby_block = False      # =begin ... =end
    perl_pod = False        # =pod ... =cut (触らない)
    make_define = False     # define ... endef (触らない)
    end_section = False     # __END__ / __DATA__ 以降 (触らない)
    prev_char = None        # 直前の有意なコード文字
    prev_word = ""          # 直前の識別子
    prev_word_boundary = True
    make_depth = 0          # Makefile の $(...) / ${...} の深さ
    shell_arith_depth = 0   # shell の $((...)) の深さ
    php_mode = False        # PHP: <?php ... ?> の中か (外は HTML)
    php_html_tag = False    # PHP の HTML 部分でタグ <...> の中か
    php_attr_quote = None   # 属性値の中で PHP に入った場合の引用符

    def note_copied(text):
        nonlocal prev_char, prev_word, prev_word_boundary
        for char in text:
            if char.isspace():
                prev_word_boundary = True
                continue
            if char.isalnum() or char in "_$":
                if prev_word_boundary:
                    prev_word = char
                else:
                    prev_word += char
                prev_word_boundary = False
            else:
                prev_word = ""
                prev_word_boundary = True
            prev_char = char

    for line_idx, line in enumerate(lines):
        recipe = lang == "makefile" and line.startswith("\t")
        # --- 行単位の逐語モード (heredoc 本体など) ---
        if heredoc_active is not None:
            end = _heredoc_delimiter_end(line, heredoc_active)
            if end is None:
                out_lines.append(line)
                continue
            entry = heredoc_active
            heredoc_active = heredoc_queue.pop(0) \
                if heredoc_queue else None
            if not entry["closing_remainder"] or end >= len(line):
                out_lines.append(line)
                note_copied(line)
                continue
            # PHP: 終端子の後ろのコードは通常走査する
            result = [line[:end]]
            i = end
            kept_code = True
            removed_comment = False
            block_consumed = False
            note_copied(line[:end])
        elif ruby_block:
            changed += 1
            if line.startswith("=end") and (
                    len(line) == 4 or line[4].isspace()):
                ruby_block = False
            continue
        elif perl_pod:
            out_lines.append(line)
            if line.startswith("=cut"):
                perl_pod = False
            continue
        elif make_define:
            out_lines.append(line)
            if re.match(r"\s*endef\b", line):
                make_define = False
            continue
        elif end_section:
            out_lines.append(line)
            continue
        elif not stack and lang == "ruby" and line.startswith("=begin") \
                and (len(line) == 6 or line[6].isspace()):
            ruby_block = True
            changed += 1
            continue
        elif not stack and lang == "perl" \
                and re.match(r"=[a-zA-Z]", line) \
                and not line.startswith("=cut"):
            perl_pod = True
            out_lines.append(line)
            continue
        elif not stack and lang == "makefile" and not recipe \
                and re.match(r"\s*define\s+\S", line):
            make_define = True
            out_lines.append(line)
            continue
        elif not stack and lang in ("ruby", "perl") \
                and line in ("__END__", "__DATA__"):
            end_section = True
            out_lines.append(line)
            continue
        else:
            result = []
            i = 0
            kept_code = False
            removed_comment = False
            block_consumed = bool(
                stack and stack[-1]["type"] == "block")
            if block_consumed:
                removed_comment = True
            prev_word_boundary = True

        # --- 文字単位の走査 ---
        while i < len(line):
            frame = stack[-1] if stack else None
            if frame is not None and frame["type"] == "block":
                removed_comment = True
                block_consumed = True
                if frame["nested"] and line.startswith(frame["start"], i):
                    frame["depth"] += 1
                    i += len(frame["start"])
                    continue
                if line.startswith(frame["end"], i):
                    frame["depth"] -= 1
                    i += len(frame["end"])
                    if frame["depth"] <= 0:
                        stack.pop()
                        if frame["start_line"] == line_idx and result \
                                and i < len(line) and _needs_space_between(
                                    result[-1][-1:], line[i]):
                            result.append(" ")
                    continue
                i += 1
                continue
            if frame is not None and frame["type"] == "longstring":
                end = line.find(frame["end"], i)
                if end == -1:
                    result.append(line[i:])
                    note_copied(line[i:])
                    kept_code = kept_code or bool(line[i:].strip())
                    i = len(line)
                else:
                    text = line[i:end + len(frame["end"])]
                    result.append(text)
                    note_copied(text)
                    kept_code = True
                    i = end + len(frame["end"])
                    stack.pop()
                continue
            if frame is not None and frame["type"] == "string":
                quote = frame["quote"]
                if frame.get("escape_next"):
                    result.append(line[i])
                    note_copied(line[i])
                    kept_code = True
                    frame["escape_next"] = False
                    i += 1
                    continue
                if frame["escape"] and line[i] == "\\":
                    if i + 1 < len(line):
                        result.append(line[i:i + 2])
                        note_copied(line[i:i + 2])
                        i += 2
                    else:
                        result.append(line[i])
                        note_copied(line[i])
                        frame["escape_next"] = True
                        i += 1
                    kept_code = True
                    continue
                if frame.get("php_attr"):
                    # 属性値の中でも <?php は PHP として解釈される
                    opening = None
                    if line.startswith("<?php", i) and (
                            i + 5 >= len(line)
                            or line[i + 5].isspace()):
                        opening = "<?php"
                    elif line.startswith("<?=", i):
                        opening = "<?="
                    if opening:
                        result.append(opening)
                        note_copied(opening)
                        kept_code = True
                        php_attr_quote = quote
                        php_mode = True
                        prev_char = None
                        prev_word = ""
                        stack.pop()
                        i += len(opening)
                        continue
                if line.startswith(quote, i):
                    result.append(quote)
                    note_copied(quote)
                    kept_code = True
                    i += len(quote)
                    stack.pop()
                    continue
                result.append(line[i])
                note_copied(line[i])
                if not line[i].isspace():
                    kept_code = True
                i += 1
                continue
            if frame is not None and frame["type"] == "quoted" \
                    and frame["brace_depth"] == 0:
                # quote演算子/sigil/正規表現リテラルのテキスト部分。
                # 中の # 等はコメントではない。
                if frame.get("escape_next"):
                    result.append(line[i])
                    note_copied(line[i])
                    kept_code = True
                    frame["escape_next"] = False
                    i += 1
                    continue
                if line[i] == "\\":
                    if i + 1 < len(line):
                        result.append(line[i:i + 2])
                        note_copied(line[i:i + 2])
                        i += 2
                    else:
                        result.append(line[i])
                        note_copied(line[i])
                        frame["escape_next"] = True
                        i += 1
                    kept_code = True
                    continue
                if frame["interp"] and line.startswith("#{", i) \
                        and not frame["in_class"]:
                    result.append("#{")
                    note_copied("#{")
                    kept_code = True
                    frame["brace_depth"] = 1
                    i += 2
                    continue
                if frame["regex"] and line[i] == "[" \
                        and not frame["in_class"]:
                    frame["in_class"] = True
                    frame["class_first"] = True
                    result.append(line[i])
                    note_copied(line[i])
                    kept_code = True
                    i += 1
                    continue
                if frame["in_class"]:
                    if line[i] == "]" and not frame["class_first"]:
                        frame["in_class"] = False
                    elif not (frame["class_first"]
                              and line[i] in "^]"):
                        frame["class_first"] = False
                    result.append(line[i])
                    note_copied(line[i])
                    kept_code = True
                    i += 1
                    continue
                if frame["open_delim"] and line[i] == frame["open_delim"]:
                    frame["depth"] += 1
                    result.append(line[i])
                    note_copied(line[i])
                    kept_code = True
                    i += 1
                    continue
                if line.startswith(frame["end_delim"], i):
                    if frame["depth"] > 0:
                        frame["depth"] -= 1
                        result.append(frame["end_delim"])
                        note_copied(frame["end_delim"])
                        kept_code = True
                        i += len(frame["end_delim"])
                        continue
                    result.append(frame["end_delim"])
                    note_copied(frame["end_delim"])
                    kept_code = True
                    i += len(frame["end_delim"])
                    stack.pop()
                    if frame["second_part"]:
                        # Perl s/// の置換側。括弧区切りなら次の
                        # 開き括弧を消費し、それ以外は同じ区切りで
                        # そのまま後半が始まる。
                        if frame["open_delim"]:
                            if i < len(line) and line[i] in \
                                    _DELIMITER_PAIRS:
                                result.append(line[i])
                                note_copied(line[i])
                                stack.append(_quoted_frame(
                                    line[i], interp=False))
                                i += 1
                            elif i < len(line) and not (
                                    line[i].isalnum()
                                    or line[i].isspace()):
                                # s{pat}/rep/ のような混在
                                result.append(line[i])
                                note_copied(line[i])
                                stack.append(_quoted_frame(
                                    line[i], interp=False))
                                i += 1
                        else:
                            stack.append(_quoted_frame(
                                frame["end_delim"], interp=False))
                    continue
                result.append(line[i])
                note_copied(line[i])
                if not line[i].isspace():
                    kept_code = True
                i += 1
                continue
            if frame is not None and frame["type"] in (
                    "template", "fstring", "interp") \
                    and frame["brace_depth"] == 0:
                # 文字列/テンプレートのテキスト部分
                if frame.get("escape_next"):
                    result.append(line[i])
                    note_copied(line[i])
                    kept_code = True
                    frame["escape_next"] = False
                    i += 1
                    continue
                if frame["escape"] and line[i] == "\\":
                    if i + 1 < len(line):
                        result.append(line[i:i + 2])
                        note_copied(line[i:i + 2])
                        i += 2
                    else:
                        result.append(line[i])
                        note_copied(line[i])
                        frame["escape_next"] = True
                        i += 1
                    kept_code = True
                    continue
                if frame["type"] == "template":
                    if line.startswith("${", i):
                        result.append("${")
                        note_copied("${")
                        kept_code = True
                        frame["brace_depth"] = 1
                        i += 2
                        continue
                    if line[i] == "`":
                        result.append("`")
                        note_copied("`")
                        kept_code = True
                        i += 1
                        stack.pop()
                        continue
                elif frame["type"] == "fstring":
                    if line.startswith(frame["quote"], i):
                        result.append(frame["quote"])
                        note_copied(frame["quote"])
                        kept_code = True
                        i += len(frame["quote"])
                        stack.pop()
                        continue
                    if line[i] == "{":
                        if line.startswith("{{", i):
                            result.append("{{")
                            note_copied("{{")
                            i += 2
                        else:
                            result.append("{")
                            note_copied("{")
                            frame["brace_depth"] = 1
                            i += 1
                        kept_code = True
                        continue
                    if line.startswith("}}", i):
                        result.append("}}")
                        note_copied("}}")
                        kept_code = True
                        i += 2
                        continue
                else:  # interp (Ruby/PHP 等の二重引用符内補間)
                    if line.startswith(frame["quote"], i):
                        result.append(frame["quote"])
                        note_copied(frame["quote"])
                        kept_code = True
                        i += len(frame["quote"])
                        stack.pop()
                        continue
                    opener = next(
                        (op for op in frame["openers"]
                         if line.startswith(op, i)), None)
                    if opener:
                        result.append(opener)
                        note_copied(opener)
                        kept_code = True
                        frame["brace_depth"] = 1
                        i += len(opener)
                        continue
                result.append(line[i])
                note_copied(line[i])
                if not line[i].isspace():
                    kept_code = True
                i += 1
                continue

            # --- コード部分 (スタック空、または補間式の中) ---
            in_expr = frame is not None  # 補間式の中
            char = line[i]

            # 補間式の括弧
            if in_expr and char == "}":
                result.append(char)
                note_copied(char)
                kept_code = True
                frame["brace_depth"] -= 1
                i += 1
                continue
            if in_expr and char == "{":
                result.append(char)
                note_copied(char)
                kept_code = True
                frame["brace_depth"] += 1
                i += 1
                continue

            # PHP のモード切替。<?php ... ?> の外は HTML なので
            # # / // / /* */ はコメントではなく、HTML コメント
            # <!-- --> だけを消す。?> は文字列・ブロックコメント・
            # heredoc の中ではモードを切り替えない (フレーム側で
            # 処理されるためここには来ない)。// と # の行コメントは
            # ?> で終わる (行コメント側で処理)。
            if lang == "php" and not in_expr and not stack:
                if not php_mode:
                    opening = None
                    if line.startswith("<?php", i) and (
                            i + 5 >= len(line)
                            or line[i + 5].isspace()):
                        opening = "<?php"
                    elif line.startswith("<?=", i):
                        opening = "<?="
                    elif line.startswith("<?", i) and not \
                            line.startswith("<?xml", i) and (
                                i + 2 >= len(line)
                                or not line[i + 2].isalpha()):
                        opening = "<?"
                    if opening:
                        result.append(opening)
                        note_copied(opening)
                        kept_code = True
                        php_mode = True
                        php_html_tag = False
                        prev_char = None
                        prev_word = ""
                        i += len(opening)
                        continue
                    if line.startswith("<!--", i) and not php_html_tag:
                        removed_comment = True
                        block_consumed = True
                        stack.append({
                            "type": "block", "start": "<!--",
                            "end": "-->", "depth": 1, "nested": False,
                            "start_line": line_idx})
                        i += 4
                        continue
                    if php_html_tag and char in ("'", '"'):
                        # タグ内の属性値。中の <!-- や <?php は
                        # 属性値の一部として守る (ただし <?php は
                        # 実際には PHP として解釈されるため、属性値の
                        # 中でも開きタグだけは先に判定する)。
                        result.append(char)
                        note_copied(char)
                        kept_code = True
                        stack.append({"type": "string", "quote": char,
                                      "escape": False,
                                      "can_span": True,
                                      "php_attr": True})
                        i += 1
                        continue
                    if char == "<" and i + 1 < len(line) and (
                            line[i + 1].isalpha()
                            or line[i + 1] in "/!"):
                        php_html_tag = True
                    elif char == ">":
                        php_html_tag = False
                    result.append(char)
                    note_copied(char)
                    if not char.isspace():
                        kept_code = True
                    i += 1
                    continue
                if line.startswith("?>", i):
                    result.append("?>")
                    note_copied("?>")
                    kept_code = True
                    php_mode = False
                    php_html_tag = php_attr_quote is not None
                    if php_attr_quote is not None:
                        stack.append({"type": "string",
                                      "quote": php_attr_quote,
                                      "escape": False,
                                      "can_span": True,
                                      "php_attr": True})
                        php_attr_quote = None
                    prev_char = None
                    prev_word = ""
                    i += 2
                    continue

            # quote演算子 / sigil (Ruby %w[]、Perl q{}、Elixir ~s() 等)
            if lang in ("ruby", "perl", "elixir"):
                parsed_quote = _parse_quote_operator(
                    line, i, lang, prev_char, prev_word)
                if parsed_quote:
                    end, quoted_frame = parsed_quote
                    text = line[i:end]
                    result.append(text)
                    note_copied(text)
                    kept_code = True
                    stack.append(quoted_frame)
                    i = end
                    continue
                # Ruby/Elixir の文字リテラル ?# 等
                if lang in ("ruby", "elixir") and char == "?" \
                        and i + 1 < len(line) \
                        and line[i + 1] in "#/\\" \
                        and _term_position(
                            prev_char, prev_word,
                            _RUBY_REGEX_KEYWORDS):
                    text = line[i:i + 2]
                    result.append(text)
                    note_copied(text)
                    kept_code = True
                    i += 2
                    continue
                # Ruby/Perl の裸の正規表現リテラル /.../
                if lang in ("ruby", "perl") and char == "/" \
                        and not line.startswith("/=", i):
                    keywords = _RUBY_REGEX_KEYWORDS \
                        if lang == "ruby" else _PERL_REGEX_KEYWORDS
                    strong_term = _term_position(
                        prev_char, prev_word, keywords)
                    method_arg = (
                        i > 0 and line[i - 1].isspace()
                        and prev_word
                        and prev_word not in keywords)
                    if strong_term or method_arg:
                        end = _scan_js_regex(line, i)
                        if end is not None:
                            text = line[i:end]
                            result.append(text)
                            note_copied(text)
                            kept_code = True
                            i = end
                            continue
                        if strong_term and prev_char in (
                                "=", "(", ",", "~", "!", "[", "{",
                                ":", ";", "&", "|", "?", None):
                            # 複数行の正規表現。項の位置が明確な
                            # 場合だけフレームで守る。
                            result.append(char)
                            note_copied(char)
                            kept_code = True
                            stack.append(_quoted_frame(
                                "/", interp=(lang == "ruby"),
                                regex=True))
                            i += 1
                            continue

            # Lua の長コメント / 長文字列 (レベル付き)
            if lang == "lua":
                m = re.match(r"--\[(=*)\[", line[i:])
                if m:
                    removed_comment = True
                    block_consumed = True
                    stack.append({
                        "type": "block", "start": m.group(0),
                        "end": "]" + m.group(1) + "]", "depth": 1,
                        "nested": False, "start_line": line_idx})
                    i += len(m.group(0))
                    continue
                m = re.match(r"\[(=*)\[", line[i:])
                if m:
                    text = m.group(0)
                    result.append(text)
                    note_copied(text)
                    kept_code = True
                    stack.append({"type": "longstring",
                                  "end": "]" + m.group(1) + "]"})
                    i += len(text)
                    continue

            # ブロックコメント開始
            block = next((b for b in blocks
                          if line.startswith(b[0], i)), None)
            if block and not (lang in _JS_LANGUAGES and i > 0
                              and line[i - 1] == "\\"):
                removed_comment = True
                block_consumed = True
                stack.append({
                    "type": "block", "start": block[0], "end": block[1],
                    "depth": 1, "nested": nested_blocks,
                    "start_line": line_idx})
                i += len(block[0])
                continue

            # 行コメント開始
            token = next((t for t in line_tokens
                          if line.startswith(t, i)), None)
            if token:
                is_comment = True
                if token in ("//", "#") and _in_bare_url(line, i):
                    is_comment = False
                elif token == "//":
                    if i > 0 and line[i - 1] in ":\\":
                        # https:// の //、正規表現中の \//
                        is_comment = False
                elif token == "#":
                    if lang == "shell" or recipe:
                        # 単語の途中・$#・${#...}・\# はコメントでない。
                        # # は単語の先頭でのみコメントになる。
                        if i > 0 and line[i - 1] not in " \t;&|()<>":
                            is_comment = False
                    elif lang == "makefile":
                        if make_depth > 0 or (i > 0
                                              and line[i - 1] == "\\"):
                            is_comment = False
                    elif lang == "perl":
                        # $#array / $# / ${#...} は最終添字
                        if i > 0 and line[i - 1] == "$":
                            is_comment = False
                        elif i > 1 and line[i - 1] == "{" \
                                and line[i - 2] == "$":
                            is_comment = False
                    elif lang == "php":
                        # #[Route(...)] は属性 (PHP 8)
                        if re.match(r"#\[\s*[A-Za-z_\\][\w\\]*\s*(\(|])",
                                    line[i:]):
                            is_comment = False
                if is_comment:
                    removed_comment = True
                    if lang == "php" and php_mode \
                            and token in ("//", "#"):
                        # PHP の行コメントは ?> で終わり、そこから
                        # HTML に戻る
                        close = line.find("?>", i)
                        if close != -1:
                            result.append("?>")
                            note_copied("?>")
                            kept_code = True
                            php_mode = False
                            php_html_tag = php_attr_quote is not None
                            if php_attr_quote is not None:
                                stack.append({"type": "string",
                                              "quote": php_attr_quote,
                                              "escape": False,
                                              "can_span": True,
                                              "php_attr": True})
                                php_attr_quote = None
                            prev_char = None
                            prev_word = ""
                            i = close + 2
                            continue
                    i = len(line)
                    break
                # コメントでない記号はコードとして1文字進める
                result.append(char)
                note_copied(char)
                kept_code = True
                i += 1
                continue

            # heredoc 開始 (補間式の中では起きない)
            if not in_expr and lang in ("shell", "perl", "ruby", "php") \
                    and line.startswith("<<", i) \
                    and shell_arith_depth == 0:
                parsed = _parse_heredoc(line, i, lang,
                                        prev_char, prev_word)
                if parsed:
                    end, entry = parsed
                    text = line[i:end]
                    result.append(text)
                    note_copied(text)
                    kept_code = True
                    heredoc_queue.append(entry)
                    i = end
                    continue

            # JS/TS の正規表現リテラル
            if lang in _JS_LANGUAGES and char == "/" \
                    and i + 1 < len(line) and line[i + 1] not in "/*=":
                regex_allowed = (
                    prev_word in _JS_REGEX_KEYWORDS
                    or prev_char is None
                    or prev_char in "(,=:[!&|?{};+-*%<>^~")
                if regex_allowed and prev_char in "+-":
                    # 後置 ++ / -- の後ろの / は除算 (x++ / 2)。
                    # x+++ /re/ (後置++ と二項+) のように符号が
                    # 3つ以上続く場合は正規表現を許可する。
                    copied = "".join(result).rstrip()
                    trailing = len(copied) - len(
                        copied.rstrip(prev_char))
                    if trailing == 2 and len(copied) > 2 and (
                            copied[-3].isalnum()
                            or copied[-3] in "_$)]}'\"`"):
                        regex_allowed = False
                if regex_allowed:
                    end = _scan_js_regex(line, i)
                    if end is None:
                        # 判定不能: 行の残りは触らない
                        result.append(line[i:])
                        note_copied(line[i:])
                        kept_code = True
                        i = len(line)
                        continue
                    text = line[i:end]
                    result.append(text)
                    note_copied(text)
                    kept_code = True
                    i = end
                    continue

            # Rust / C++ の raw 文字列
            if lang == "rust" and char == "r" and (
                    i == 0 or not (line[i - 1].isalnum()
                                   or line[i - 1] == "_")):
                m = re.match(r'r(#+)"', line[i:]) or \
                    re.match(r'r"', line[i:])
                if m:
                    hashes = m.group(1) if m.lastindex else ""
                    text = m.group(0)
                    result.append(text)
                    note_copied(text)
                    kept_code = True
                    stack.append({"type": "string",
                                  "quote": '"' + hashes,
                                  "escape": False, "can_span": True})
                    i += len(text)
                    continue
            if lang == "c_cpp" and char == "R" \
                    and line.startswith('R"', i):
                m = re.match(r'R"([^ ()\\]{0,16})\(', line[i:])
                if m:
                    text = m.group(0)
                    result.append(text)
                    note_copied(text)
                    kept_code = True
                    stack.append({"type": "string",
                                  "quote": ")" + m.group(1) + '"',
                                  "escape": False, "can_span": True})
                    i += len(text)
                    continue

            # 文字列開始
            quote = None
            if lang == "makefile" and not recipe:
                quote = None  # Makefile の引用符はただの文字
            elif char in quotes or (
                    char == "`" and lang in ("php", "ruby", "shell",
                                             "perl")) or (
                    lang == "python" and char in ("'", '"')):
                quote = char
                # アポストロフィ (don't) を文字列開始と誤認しない
                if char == "'" and i > 0 and (
                        line[i - 1].isalnum() or line[i - 1] == "_") \
                        and lang not in ("shell", "perl") \
                        and not recipe:
                    # Python の b'...' / f'...' 等の接頭辞は例外
                    prefix_m = re.search(
                        r"(?<![A-Za-z0-9_])([A-Za-z]{1,2})$", line[:i])
                    prefix = prefix_m.group(1).lower() \
                        if prefix_m else ""
                    if not (lang == "python" and prefix in (
                            "r", "b", "f", "u", "rb", "br", "rf",
                            "fr", "bf", "fb")) and not (
                            lang == "dart" and prefix == "r"):
                        quote = None
            if quote:
                triple = None
                if lang in triple_langs and quote in ("'", '"') \
                        and line.startswith(quote * 3, i):
                    triple = quote * 3
                # Python の接頭辞 (r/b/f/u の組み合わせ)
                py_prefix = ""
                if lang == "python":
                    prefix_m = re.search(
                        r"(?<![A-Za-z0-9_])([A-Za-z]{1,2})$", line[:i])
                    if prefix_m and prefix_m.group(1).lower() in (
                            "r", "b", "f", "u", "rb", "br", "rf",
                            "fr", "bf", "fb"):
                        py_prefix = prefix_m.group(1).lower()
                raw = "r" in py_prefix or (
                    lang == "dart" and i > 0 and line[i - 1] == "r"
                    and (i < 2 or not (line[i - 2].isalnum()
                                       or line[i - 2] == "_")))
                if lang in _JS_LANGUAGES and quote == "`":
                    result.append("`")
                    note_copied("`")
                    kept_code = True
                    stack.append({"type": "template", "brace_depth": 0,
                                  "escape": True})
                    i += 1
                    continue
                if lang == "python" and "f" in py_prefix:
                    text = triple or quote
                    result.append(text)
                    note_copied(text)
                    kept_code = True
                    stack.append({"type": "fstring", "quote": text,
                                  "brace_depth": 0,
                                  "escape": not raw})
                    i += len(text)
                    continue
                if quote == '"' and lang in ("ruby", "elixir"):
                    result.append(quote)
                    note_copied(quote)
                    kept_code = True
                    stack.append({"type": "interp", "quote": quote,
                                  "brace_depth": 0, "escape": True,
                                  "can_span": True,
                                  "openers": ("#{",)})
                    i += 1
                    continue
                if quote in ('"', "`") and lang == "php":
                    result.append(quote)
                    note_copied(quote)
                    kept_code = True
                    stack.append({"type": "interp", "quote": quote,
                                  "brace_depth": 0, "escape": True,
                                  "can_span": True,
                                  "openers": ("{$", "${")})
                    i += 1
                    continue
                if quote == '"' and lang in ("kotlin", "dart") \
                        and not triple:
                    result.append(quote)
                    note_copied(quote)
                    kept_code = True
                    stack.append({"type": "interp", "quote": quote,
                                  "brace_depth": 0,
                                  "escape": not raw,
                                  "can_span": False,
                                  "openers": ("${",)})
                    i += 1
                    continue
                if quote == "`" and lang == "ruby":
                    result.append(quote)
                    note_copied(quote)
                    kept_code = True
                    stack.append({"type": "interp", "quote": quote,
                                  "brace_depth": 0, "escape": True,
                                  "can_span": True,
                                  "openers": ("#{",)})
                    i += 1
                    continue
                text = triple or quote
                escape = not raw
                if lang == "shell" or recipe:
                    if quote == "'":
                        # $'...' (ANSI-C 引用) だけエスケープが効く
                        escape = i > 0 and line[i - 1] == "$"
                elif lang == "go" and quote == "`":
                    escape = False
                elif lang == "html":
                    escape = False
                elif lang == "kotlin" and triple:
                    escape = False
                can_span = bool(triple) or quote == "`" \
                    or lang in span_string_langs or recipe
                result.append(text)
                note_copied(text)
                kept_code = True
                stack.append({"type": "string", "quote": text,
                              "escape": escape, "can_span": can_span})
                i += len(text)
                continue

            # shell の算術展開 / Makefile の変数参照の深さ
            if lang == "shell" and line.startswith("$((", i):
                result.append("$((")
                note_copied("$((")
                kept_code = True
                shell_arith_depth += 1
                i += 3
                continue
            if lang == "shell" and shell_arith_depth > 0 \
                    and line.startswith("))", i):
                result.append("))")
                note_copied("))")
                kept_code = True
                shell_arith_depth -= 1
                i += 2
                continue
            if lang == "makefile" and not recipe:
                if line.startswith("$(", i) or line.startswith("${", i):
                    make_depth += 1
                elif char in ")}" and make_depth > 0:
                    make_depth -= 1

            result.append(char)
            note_copied(char)
            if not char.isspace():
                kept_code = True
            i += 1

        # 行をまたげない文字列フレームは行末で捨てる (未終端文字列)
        while stack and stack[-1]["type"] in ("string", "interp") \
                and not stack[-1].get("can_span"):
            stack.pop()
        while stack and stack[-1]["type"] == "fstring" \
                and len(stack[-1]["quote"]) == 1 \
                and stack[-1]["brace_depth"] == 0:
            stack.pop()
        # heredoc 本体は次の行から (文字列等の途中では始まらない)
        if heredoc_queue and not stack and heredoc_active is None:
            heredoc_active = heredoc_queue.pop(0)

        new_line = "".join(result)
        if removed_comment:
            changed += 1
            if not kept_code and (line.strip() or block_consumed):
                # 行全体がコメントだった行は削除する
                # (ブロックコメントの中間行・空行を含む)
                continue
        out_lines.append(new_line)
    if not out_lines:
        out_lines = [""]
    return out_lines, changed


