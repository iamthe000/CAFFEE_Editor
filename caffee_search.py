"""検索・置換・:grep・検索履歴。

パターンコンパイル (単語単位の境界処理含む)、マッチ列挙、
ファイル横断検索、blame 出力のパースなど。検索状態そのものは
タブ/Editor 本体側が持つ。
"""
import contextlib
import datetime
import os
import re
import select
import shutil
import signal
import subprocess
import threading
import time

from caffee_completion import parse_command_args_detailed
from caffee_files import _is_secret_filename
from caffee_state import _load_json, _save_json
from caffee_text import split_content_detailed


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


def _regex_class_end(text, i):
    """text[i] == '[' の文字クラスの終端 (']' の次) を返す。なければ None。"""
    j = i + 1
    if j < len(text) and text[j] == "^":
        j += 1
    if j < len(text) and text[j] == "]":
        j += 1  # 先頭の ] はリテラル
    while j < len(text):
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == "]":
            return j + 1
        j += 1
    return None


def _regex_matching_paren(text, i):
    """text[i] == '(' に対応する ')' の位置を返す。なければ None。"""
    depth = 0
    j = i
    while j < len(text):
        char = text[j]
        if char == "\\":
            j += 2
            continue
        if char == "[":
            end = _regex_class_end(text, j)
            if end is None:
                return None
            j = end
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return None


def _regex_group_prefix(text, i=0):
    """text[i] == '(' のグループ種別とプレフィックス長を返す。

    種別: capture / noncapture / named / flags_group / flags_only /
    lookahead / lookbehind / atomic / conditional / comment / backref
    """
    rest = text[i:]
    for prefix, kind in (("(?<=", "lookbehind"), ("(?<!", "lookbehind"),
                         ("(?=", "lookahead"), ("(?!", "lookahead"),
                         ("(?:", "noncapture"), ("(?>", "atomic"),
                         ("(?#", "comment")):
        if rest.startswith(prefix):
            return kind, len(prefix)
    m = re.match(r"\(\?P<[^>]*>", rest)
    if m:
        return "named", m.end()
    if re.match(r"\(\?P=[^)]*\)", rest):
        return "backref", 1
    if rest.startswith("(?("):
        return "conditional", 3
    m = re.match(r"\(\?[aiLmsux]*(?:-[aiLmsux]*)?([:)])", rest)
    if m:
        return ("flags_group" if m.group(1) == ":" else "flags_only"), m.end()
    return "capture", 1


def _split_top_level_alternation(text):
    """最上位の | で分割する (グループ/クラス/エスケープ内は除く)。"""
    parts = []
    depth = 0
    current = []
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\\" and i + 1 < len(text):
            current.append(text[i:i + 2])
            i += 2
            continue
        if char == "[":
            end = _regex_class_end(text, i)
            if end is not None:
                current.append(text[i:end])
                i = end
                continue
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


def _escaped_at(text, i):
    """text[i] が奇数個のバックスラッシュでエスケープされているか。"""
    count = 0
    j = i - 1
    while j >= 0 and text[j] == "\\":
        count += 1
        j -= 1
    return count % 2 == 1


def _whole_word_edge_char(query, regex_mode, at_start):
    """クエリの端の文字を推定する。不明なら None (境界条件なし)。

    正規表現では文字クラス・インラインフラグ・先読み/後読み・
    選択肢の端の種類が枝ごとに違う場合も扱う。枝ごとに端の種類が
    食い違う場合は、片方の枝を誤って弾かないよう境界条件なし
    (None) にする (compile_search_pattern は枝ごとに境界を付ける)。
    先読み (?=...) は前方の条件なので開始側の境界は後続の消費部分で
    決め、後読み (?<=...) は後方の条件なので終了側の境界は前方の
    消費部分で決める。入れ子の括弧を含む先読み/後読みも対応する。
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
        while text:
            if text.startswith("^"):
                text = text[1:]
                continue
            if text.startswith(("\\b", "\\A")):
                text = text[2:]
                continue
            if text.startswith("\\B"):
                return None
            if text.startswith("("):
                kind, prefix_len = _regex_group_prefix(text)
                if kind in ("flags_only", "comment", "lookahead"):
                    close = _regex_matching_paren(text, 0)
                    if close is None:
                        return None
                    text = text[close + 1:]
                    continue
                if kind in ("lookbehind", "conditional", "backref"):
                    return None
                # 通常グループの中へ降りる (入れ子も繰り返し処理)
                text = text[prefix_len:]
                # グループ内の選択肢は枝ごとの端で判定する
                inner_branches = _split_top_level_alternation(text)
                if len(inner_branches) > 1:
                    edges = [_whole_word_edge_char(b, True, True)
                             for b in inner_branches]
                    kinds = {_edge_kind(e) for e in edges}
                    if len(kinds) == 1 and None not in kinds:
                        return edges[0]
                    return None
                continue
            break
        if not text:
            return None
        if text[0] == "\\" and len(text) > 1:
            return _escape_edge_char(text[1])
        if text[0] == "[":
            end = _regex_class_end(text, 0)
            if end is None:
                return None
            return _class_edge_char(text[1:end - 1])
        if text[0] in ".|*+?":
            return None
        return text[0]
    # 末尾側
    while text:
        if text.endswith("$") and not _escaped_at(text, len(text) - 1):
            text = text[:-1]
            continue
        if text.endswith(("\\Z", "\\z", "\\b")):
            text = text[:-2]
            continue
        if text.endswith("\\B"):
            return None
        if text[-1] in "+*?" and not _escaped_at(text, len(text) - 1):
            text = text[:-1]
            continue
        m = re.search(r"\{\d*(?:,\d*)?\}$", text)
        if m and not _escaped_at(text, m.start()):
            text = text[:m.start()]
            continue
        break
    if not text:
        return None
    if text.endswith(")") and not _escaped_at(text, len(text) - 1):
        # 最後の ) に対応する ( を探す
        open_idx = None
        i = 0
        while i < len(text):
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == "[":
                end = _regex_class_end(text, i)
                i = end if end is not None else i + 1
                continue
            if text[i] == "(" and _regex_matching_paren(text, i) \
                    == len(text) - 1:
                open_idx = i
                break
            i += 1
        if open_idx is None:
            return None
        kind, prefix_len = _regex_group_prefix(text, open_idx)
        if kind == "lookahead":
            # 後続条件が既に付いている (入れ子括弧の先読みも含む)
            return None
        if kind in ("lookbehind", "comment", "flags_only"):
            return _whole_word_edge_char(text[:open_idx], True, False)
        if kind in ("conditional", "backref"):
            return None
        inner = text[open_idx + prefix_len:-1]
        return _whole_word_edge_char(inner, True, False)
    if text.endswith("]") and not _escaped_at(text, len(text) - 1):
        # 末尾で終わる文字クラスを探す
        i = 0
        while i < len(text):
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == "[":
                end = _regex_class_end(text, i)
                if end == len(text):
                    return _class_edge_char(text[i + 1:end - 1])
                i = end if end is not None else i + 1
                continue
            i += 1
        return "]"
    if len(text) >= 2 and _escaped_at(text, len(text) - 1):
        return _escape_edge_char(text[-1])
    if text[-1] in ".|":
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


def _has_alternation(text):
    """最上位、または全体を包むグループの中に選択肢があるか。"""
    if len(_split_top_level_alternation(text)) > 1:
        return True
    if text.startswith("(") \
            and _regex_matching_paren(text, 0) == len(text) - 1:
        kind, prefix_len = _regex_group_prefix(text)
        if kind in ("capture", "noncapture", "named",
                    "flags_group", "atomic"):
            return _has_alternation(text[prefix_len:-1])
    return False


def _whole_word_wrap(source):
    """パターン全体を単語境界アサーションで囲んだソースを返す。

    選択肢 (foo|bar! のように枝ごとに端の種類が違うもの) は
    枝ごとに境界を付ける。全体を包むグループの中の選択肢も
    グループ (キャプチャ含む) を保ったまま枝ごとに付ける。
    """
    if not source:
        return "(?:)"
    branches = _split_top_level_alternation(source)
    if len(branches) > 1:
        return "(?:%s)" % "|".join(
            _whole_word_wrap(branch) for branch in branches)
    if source.startswith("(") \
            and _regex_matching_paren(source, 0) == len(source) - 1:
        kind, prefix_len = _regex_group_prefix(source)
        if kind in ("capture", "noncapture", "named",
                    "flags_group", "atomic"):
            inner = source[prefix_len:-1]
            if _has_alternation(inner):
                return (source[:prefix_len] + _whole_word_wrap(inner)
                        + ")")
    # 枝先頭の全体フラグ (?i) はアサーションの外へ持ち上げる
    flag_prefix = ""
    m = re.match(r"(\(\?[aiLmsux]*(?:-[aiLmsux]*)?\))", source)
    if m:
        flag_prefix = m.group(1)
        source = source[m.end():]
        if not source:
            return flag_prefix + "(?:)"
    return (flag_prefix
            + _whole_word_assertion(
                _whole_word_edge_char(source, True, True), True)
            + r"(?:" + source + r")"
            + _whole_word_assertion(
                _whole_word_edge_char(source, True, False), False))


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
        # エラーになるため、境界アサーションの外へ持ち上げる。
        # 選択肢は枝ごとに境界を付ける (_whole_word_wrap)。
        flag_prefix = ""
        if regex_mode:
            m = re.match(r"(\(\?[aiLmsux]*(?:-[aiLmsux]*)?\))", source)
            if m:
                flag_prefix = m.group(1)
                source = source[m.end():]
        source = flag_prefix + _whole_word_wrap(source)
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


def search_history_entry_key(entry):
    """履歴1件の同一性キー (検索語 + トグル状態) を返す。

    同じ語でも正規表現/リテラル等のトグルが違えば別の履歴として
    共存させるため、同一判定は検索語だけでは行わない。
    """
    normalized = normalize_search_history_entry(entry)
    if normalized is None:
        return None
    return (normalized["query"], normalized["regex"],
            normalized["case_sensitive"], normalized["whole_word"])


def load_search_history_entries(path):
    """検索履歴 (新しい順、トグル付き dict のリスト) を返す。"""
    data = _load_json(path, [])
    if not isinstance(data, list):
        return []
    entries = []
    seen = set()
    for raw in data:
        entry = normalize_search_history_entry(raw)
        if entry is None:
            continue
        key = search_history_entry_key(entry)
        if key in seen:
            continue
        seen.add(key)
        entries.append(entry)
        if len(entries) >= SEARCH_HISTORY_LIMIT:
            break
    return entries


def load_search_history(path):
    """検索履歴（新しい順の文字列リスト）を返す。壊れていれば空。"""
    return [e["query"] for e in load_search_history_entries(path)]


def add_search_history_entry(path, query, regex=None,
                             case_sensitive=None, whole_word=None,
                             limit=SEARCH_HISTORY_LIMIT,
                             return_status=False):
    """検索語とトグル状態を履歴の先頭に追加して保存し、全件を返す。

    同じ語・同じトグルの履歴が既にあれば先頭へ繰り上げる。同じ語でも
    トグル (正規表現/リテラル等) が違えば別の履歴として共存する。
    None のトグルは、矛盾しない既存履歴の値を保持する。
    前後の空白は保持する。
    """
    entries = load_search_history_entries(path)
    if not query:
        return (entries, True) if return_status else entries
    new_flags = {"regex": regex, "case_sensitive": case_sensitive,
                 "whole_word": whole_word}
    old = None
    for entry in entries:
        if entry["query"] != query:
            continue
        if all(not isinstance(new_flags[key], bool)
               or entry[key] is None or entry[key] == new_flags[key]
               for key in new_flags):
            old = entry
            break
    if old is not None:
        entries = [e for e in entries if e is not old]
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
    saved = _save_json(path, entries)
    return (entries, saved) if return_status else entries


def add_search_history(path, query, limit=SEARCH_HISTORY_LIMIT,
                       regex=None, case_sensitive=None, whole_word=None):
    """検索語を履歴の先頭に追加して保存し、新しい履歴 (文字列) を返す。

    トグルを渡せば一緒に保存される (呼び戻し時に復元するため)。
    """
    entries = add_search_history_entry(
        path, query, regex=regex, case_sensitive=case_sensitive,
        whole_word=whole_word, limit=limit)
    return [e["query"] for e in entries]


GREP_RESULT_LIMIT = 500


GREP_MAX_FILE_SIZE = 1024 * 1024


GREP_TIMEOUT_SEC = 5.0


_GREP_SKIP_DIRS = {"__pycache__", "node_modules", ".venv", "venv"}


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


def _read_grep_file(root, rel):
    """grep 対象ファイルの (行リスト, CR単独改行を含むか) を返す。

    対象外・読めない場合は None。行分割はエディタ本体と同じ
    split_content_detailed を使う (splitlines は \\f \\v \\x85
    \\u2028 等でも割ってしまい、エディタの行番号とずれる)。
    バイナリ判定は先頭8192バイト中の NUL の有無で、rg 経路でも
    この判定に統一する (_grep_rg の --text 参照)。
    """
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
    if not text:
        return [], False
    lines = split_content_detailed(text)[0]
    has_cr_only = re.search(rb"\r(?!\n)", raw) is not None
    return lines, has_cr_only


def _read_grep_lines(root, rel):
    """grep 対象ファイルの行リストを返す。対象外・読めない場合は None。"""
    got = _read_grep_file(root, rel)
    return got[0] if got is not None else None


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
    # --text: rg 独自のバイナリ判定 (NUL の位置によらずファイル全体を
    # 除外する) を無効化し、候補を広く列挙させる。対象かどうかの判定は
    # _read_grep_file (先頭8192バイトの NUL) に統一するので、
    # Python 経路と結果がずれない。
    cmd = ["rg", "--no-heading", "--line-number", "--column", "--null",
           "--color=never", "--no-ignore", "--sort", "path", "--text",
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
    fallback = False
    # 候補ファイルの行キャッシュは上限付き (--sort path なので同じ
    # ファイルの候補は連続し、小さいキャッシュで足りる)。上限なしだと
    # 候補ファイル数だけ全行を保持してメモリを圧迫する。
    lines_cache = {}
    lines_cache_limit = 32
    last_record = None        # 同一行の候補レコード重複除去用
    last_cr_scanned = None    # CR改行ファイルを全行走査済みか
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
                try:
                    ready, _, _ = select.select(
                        [proc.stdout], [], [], min(remaining, 0.5))
                except (OSError, ValueError, AttributeError):
                    # Windows ではパイプに対する select が使えない。
                    # 例外で落とさず Python 走査へフォールバックする。
                    fallback = True
                    break
                if not ready:
                    if proc.poll() is not None:
                        break
                    continue
                try:
                    chunk = os.read(proc.stdout.fileno(), 65536)
                except OSError:
                    fallback = True
                    break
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
                    if (path, lineno) == last_record:
                        continue
                    last_record = (path, lineno)
                    if path not in lines_cache:
                        if len(lines_cache) >= lines_cache_limit:
                            lines_cache.pop(next(iter(lines_cache)))
                        lines_cache[path] = _read_grep_file(root, path)
                    got = lines_cache[path]
                    if got is None:
                        continue
                    file_lines, has_cr_only = got
                    if has_cr_only:
                        # rg は CR 単独改行を行区切りとみなさないので
                        # 候補行番号がエディタの行番号と合わない。
                        # そのファイルは全行を Python 側で走査する
                        # (候補はパス順に連続するので1回で足りる)。
                        if last_cr_scanned == path:
                            continue
                        last_cr_scanned = path
                        for no, line in enumerate(file_lines, 1):
                            if _grep_line_matches(path, no, line,
                                                  pattern, results,
                                                  limit):
                                truncated = True
                                break
                        if truncated:
                            buffer = b""
                            break
                        continue
                    if not (1 <= lineno <= len(file_lines)):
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
    if fallback:
        return None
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


def parse_git_blame_porcelain(output):
    """`git blame --line-porcelain` の出力を整形済み行リストにする。

    各行は "短縮ハッシュ 作者名 日付 | 元の行" 形式。
    """
    entries = []
    current = {}
    # splitlines は行内容中の \f \x85 等でも割ってしまうため、
    # エディタと同じ split_content_detailed で割る
    raw_lines = split_content_detailed(output)[0] if output else []
    for raw in raw_lines:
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


