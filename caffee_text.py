"""Pure text helpers for CAFFEE_Editor.

Kept free of curses and editor state so they can be unit-tested
without a terminal. Extracted from caffee.py; behavior is unchanged.
"""
import csv
import io
import re
import unicodedata

ANSI_ESCAPE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

_ANSI_PARTIAL = re.compile(r'\x1B(?:\[[0-?]*[ -/]*)?$')


def _ansi_sequence_end(text, i):
    """text[i] の ESC から始まるシーケンスの終端 (排他) を返す。

    文字列末尾で途切れている場合は None。CSI だけでなく OSC
    (ESC ] ... BEL/ST)、DCS/SOS/PM/APC (ESC P/X/^/_ ... ST)、
    文字セット指定などの nF シーケンス (ESC ( B 等) も扱う。
    これらを落とさないとタイトル文字列等が本文に漏れる。
    """
    if i + 1 >= len(text):
        return None
    nxt = text[i + 1]
    if nxt == "[":  # CSI: パラメータ/中間文字の後に終端 @-~
        j = i + 2
        while j < len(text) and " " <= text[j] <= "?":
            j += 1
        if j >= len(text):
            return None
        return j + 1 if "@" <= text[j] <= "~" else j
    if nxt in "]PX^_":  # 文字列系: OSC は BEL でも終わる
        j = i + 2
        while j < len(text):
            if nxt == "]" and text[j] == "\x07":
                return j + 1
            if text[j] == "\x1b":
                if j + 1 >= len(text):
                    return None
                if text[j + 1] == "\\":
                    return j + 2
            j += 1
        return None
    if " " <= nxt <= "/":  # nF: 中間文字の後に終端 0-~
        j = i + 1
        while j < len(text) and " " <= text[j] <= "/":
            j += 1
        if j >= len(text):
            return None
        return j + 1 if "0" <= text[j] <= "~" else j
    # Fe/Fs: ESC + 1文字
    return i + 2


def strip_ansi(text):
    """ANSI エスケープシーケンスを取り除く (末尾の未完分も落とす)。"""
    out = []
    i = 0
    while i < len(text):
        if text[i] == "\x1b":
            end = _ansi_sequence_end(text, i)
            if end is None:
                break
            i = end
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def split_incomplete_ansi(text):
    """末尾で途切れたエスケープシーケンスを分離する。

    戻り値: (確定部分, 保留部分)。チャンク境界で OSC/CSI が
    分割されても、保留分を次のチャンクと繋げば漏れない。
    """
    i = 0
    while i < len(text):
        if text[i] == "\x1b":
            end = _ansi_sequence_end(text, i)
            if end is None:
                return text[:i], text[i:]
            i = end
        else:
            i += 1
    return text, ""


def truncate_to_display_width(s, max_width, tab_width=4):
    if max_width <= 0:
        return ""
    col = 0
    out = []
    for cluster in grapheme_clusters(s):
        if cluster == "\t":
            w = char_display_width(cluster, col, tab_width)
        else:
            w = cluster_display_width(cluster)
        if col + w > max_width:
            break
        out.append(cluster)
        col += w
    return "".join(out)

def get_char_width(char):
    """文字の表示幅を返す（半角=1, 全角=2）"""
    # 'A' (Ambiguous) characters like box drawings are often 1 in modern terminals.
    # Treating them as 2 can cause broken frames with gaps.
    if char == "\t":
        # タブストップ依存。char_display_width / display_width_between
        # が列位置から正確に計算する。列不明の文脈では最小幅として扱う
        # (0 だとミニマップ等でタブ字下げ行が潰れて見える)。
        return 1
    if unicodedata.category(char) == "Cc":
        # 制御文字は本文中では ^A 形式 (2セル) で描く。0 にすると
        # 後続の本文・カーソル位置が上書きでずれる。C1 制御は
        # 置換文字1セル分として数える。
        return 2 if ord(char) < 0x20 or ord(char) == 0x7f else 1
    if unicodedata.combining(char) or unicodedata.category(char) in (
            "Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ('F', 'W') else 1


def control_char_notation(char):
    """制御文字の ^A 形式表記。制御文字でなければ None。"""
    if len(char) != 1:
        return None
    code = ord(char)
    if code < 0x20:
        return "^" + chr(code + 0x40)
    if code == 0x7f:
        return "^?"
    if 0x80 <= code < 0xa0:
        return "�"
    return None

_SKIN_TONES = {chr(c) for c in range(0x1F3FB, 0x1F400)}
_ZWJ = "\u200d"
_VS16 = "\ufe0f"


def _is_regional_indicator(char):
    return "\U0001f1e6" <= char <= "\U0001f1ff"


def grapheme_clusters(s):
    """表示幅計算用の簡易クラスタ分割。

    ZWJ 絵文字 (家族・職業など)、肌色修飾子、国旗 (地域表示子ペア)、
    VS16、結合文字を1クラスタにまとめる。完全な UAX #29 ではないが、
    端末で1セル/2セルに描かれる絵文字シーケンスを分断しない。
    """
    clusters = []
    i = 0
    while i < len(s):
        start = i
        if _is_regional_indicator(s[i]) and i + 1 < len(s) \
                and _is_regional_indicator(s[i + 1]):
            i += 2
        else:
            i += 1
        # 結合文字・VS・肌色修飾子・キーキャップを取り込む
        while i < len(s) and (
                unicodedata.combining(s[i])
                or unicodedata.category(s[i]) in ("Mn", "Me")
                or s[i] in _SKIN_TONES):
            i += 1
        # ZWJ でつながる後続クラスタも同じ表示単位
        while i + 1 < len(s) and s[i] == _ZWJ:
            i += 2
            while i < len(s) and (
                    unicodedata.combining(s[i])
                    or unicodedata.category(s[i]) in ("Mn", "Me")
                    or s[i] in _SKIN_TONES):
                i += 1
        clusters.append(s[start:i])
    return clusters


def snap_to_cluster_boundary(line, index, direction=0):
    """index が絵文字クラスタ内部なら境界へ寄せた位置を返す。

    direction < 0 ならクラスタ先頭、> 0 なら末尾、0 なら近い方
    (同距離は先頭)。カーソルが ZWJ 絵文字・国旗・結合文字の
    途中に止まって表示位置と食い違うのを防ぐ。
    """
    index = max(0, min(index, len(line)))
    if index in (0, len(line)):
        return index
    pos = 0
    for cluster in grapheme_clusters(line):
        end = pos + len(cluster)
        if pos < index < end:
            if direction < 0:
                return pos
            if direction > 0:
                return end
            return pos if index - pos <= end - index else end
        pos = end
        if pos >= index:
            break
    return index


def split_clipboard_lines(text):
    """クリップボード文字列を行へ割る。

    splitlines() は U+2028 / U+0085 / \\v / \\f でも割ってしまい、
    本文中のそれらが貼り付けで改行に化ける。実際の改行
    (CRLF / CR / LF) だけで割る。末尾改行は空の最終行として残す。
    """
    return re.split(r"\r\n|\r|\n", text)


def cluster_display_width(cluster):
    """1クラスタの表示幅。ZWJ/国旗/VS16 絵文字は2セル。"""
    if not cluster:
        return 0
    if _ZWJ in cluster:
        # どれか1つでも絵文字/全角なら全体で2セル
        return 2 if any(get_char_width(c) == 2 or ord(c) >= 0x2000
                        for c in cluster if c != _ZWJ) else 1
    if len(cluster) >= 2 and _is_regional_indicator(cluster[0]):
        return 2
    if _VS16 in cluster:
        return 2
    # 肌色修飾子は基底文字に吸収される
    return sum(get_char_width(c) for c in cluster
               if c not in _SKIN_TONES)


def get_string_display_width(s):
    """文字列の合計表示幅を計算する (絵文字シーケンス対応)。"""
    return sum(cluster_display_width(c) for c in grapheme_clusters(s))

def truncate_to_width(s, max_width):
    """文字列を指定された表示幅に切り詰める"""
    if get_string_display_width(s) <= max_width:
        return s
    
    # 省略文字「…」の幅を考慮
    max_width -= 1 
    if max_width < 0: return "…"[:max_width+1]

    current_width = 0
    end_pos = 0
    for cluster in grapheme_clusters(s):
        char_w = cluster_display_width(cluster)
        if current_width + char_w > max_width:
            break
        current_width += char_w
        end_pos += len(cluster)
    return s[:end_pos] + "…"

def slice_to_width(s, max_width):
    """文字列を表示幅 max_width 以内に切り詰める (省略記号なし)。"""
    if max_width <= 0:
        return ""
    current_width = 0
    end_pos = 0
    for cluster in grapheme_clusters(s):
        char_w = cluster_display_width(cluster)
        if current_width + char_w > max_width:
            break
        current_width += char_w
        end_pos += len(cluster)
    return s[:end_pos]


def visible_tail(s, max_width):
    """末尾が見えるよう横スクロールした表示文字列を返す。

    表示幅 max_width に収まらない場合は先頭側を切り捨て、
    切れたことを示す「…」を頭に付ける。検索UIのように
    カーソルが末尾にある入力欄向け。
    """
    if max_width <= 0:
        return ""
    if get_string_display_width(s) <= max_width:
        return s
    if max_width == 1:
        return "…"
    budget = max_width - 1  # 「…」の分
    current_width = 0
    start_pos = len(s)
    pos = len(s)
    for cluster in reversed(grapheme_clusters(s)):
        pos -= len(cluster)
        char_w = cluster_display_width(cluster)
        if current_width + char_w > budget:
            break
        current_width += char_w
        start_pos = pos
    return "…" + s[start_pos:]


def format_csv_to_table(content):
    """CSVテキストを表形式のテーブルに変換する"""
    if not content.strip():
        return ["(Empty)"]
    
    try:
        # デリミタの自動判別を試みる。スペース誤爆を避けるため候補を絞る。
        dialect = csv.Sniffer().sniff(content[:2048], delimiters=',\t;|')
        f = io.StringIO(content)
        reader = csv.reader(f, dialect)
    except Exception:
        # 失敗した場合は | が含まれていれば | を試す、そうでなければカンマ
        if '|' in content:
            f = io.StringIO(content)
            reader = csv.reader(f, delimiter='|')
        else:
            f = io.StringIO(content)
            reader = csv.reader(f)
    
    try:
        rows = []
        for row in reader:
            # 各セルの前後空白を削除して整形
            rows.append([cell.strip() for cell in row])
        
        # すべての行で最後の列が空なら削除する（パイプ区切りで最後に | がある場合などの対策）
        if rows and len(rows[0]) > 1:
            max_cols = max(len(row) for row in rows)
            if max_cols > 1:
                all_empty = True
                for row in rows:
                    if len(row) == max_cols and row[-1]:
                        all_empty = False
                        break
                if all_empty:
                    for i in range(len(rows)):
                        if len(rows[i]) == max_cols:
                            rows[i].pop()
    except Exception as e:
        return [f"Error parsing CSV: {e}"]
        
    if not rows:
        return ["(No data)"]
    
    # 最大列数を計算
    num_cols = max(len(row) for row in rows)
    # 各列の最大表示幅を計算
    col_widths = [0] * num_cols
    is_numeric_col = [True] * num_cols
    
    for i, row in enumerate(rows):
        for j in range(num_cols):
            cell = row[j] if j < len(row) else ""
            col_widths[j] = max(col_widths[j], get_string_display_width(cell))
            # 数値列かどうかの判定 (ヘッダー以外でチェック)
            if i > 0 and cell.strip():
                try:
                    float(cell.strip().replace(',', ''))
                except ValueError:
                    is_numeric_col[j] = False
            elif i > 0 and not cell.strip():
                # 空セルは無視するか、とりあえず保留
                pass
            
    # 全くデータがない列や、ヘッダーしかない列の数値判定を調整
    if len(rows) <= 1:
        is_numeric_col = [False] * num_cols

    # 罫線作成
    top = "┌" + "┬".join("─" * (w + 2) for w in col_widths) + "┐"
    sep = "├" + "┼".join("─" * (w + 2) for w in col_widths) + "┤"
    bottom = "└" + "┴".join("─" * (w + 2) for w in col_widths) + "┘"
    
    table_lines = [top]
    for i, row in enumerate(rows):
        # 列数が足りない場合は補完
        full_row = row + [""] * (num_cols - len(row))
        
        line = "│"
        for j, cell in enumerate(full_row):
            padding_size = col_widths[j] - get_string_display_width(cell)
            if is_numeric_col[j] and i > 0:
                # 数値列は右寄せ
                line += " " + (" " * padding_size) + cell + " │"
            else:
                # それ以外（ヘッダー含む）は左寄せ
                line += " " + cell + (" " * padding_size) + " │"
        table_lines.append(line)
        
        # ヘッダーの下に区切り線を引く
        if i == 0 and len(rows) > 1:
            table_lines.append(sep)
            
    table_lines.append(bottom)
    return table_lines

def human_readable_size(size, decimal_places=1):
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024.0:
            break
        size /= 1024.0
    return f"{size:.{decimal_places}f}{unit}"

def char_display_width(char, col=0, tab_width=4):
    """タブストップを考慮した1文字の表示幅。col は行頭からの表示列。"""
    if char == '\t':
        if not isinstance(tab_width, int) or tab_width < 1:
            tab_width = 4
        return tab_width - (col % tab_width)
    return get_char_width(char)

def display_width_between(line, start, end, tab_width=4, max_width=None):
    """line[start:end] の表示幅 (タブは行頭基準のタブストップで計算)。

    絵文字クラスタは全体で数える。start/end がクラスタ内部を指す
    場合は、そのクラスタ分を近似として含める。
    """
    col = 0
    width = 0
    pos = 0
    for cluster in grapheme_clusters(line[:end]):
        if cluster == "\t":
            w = char_display_width(cluster, col, tab_width)
        else:
            w = cluster_display_width(cluster)
        if pos + len(cluster) > start:
            width += w
            if max_width is not None and width > max_width:
                return width
        col += w
        pos += len(cluster)
    return width


def visible_window(s, cursor, max_width):
    """カーソル位置が見えるよう横スクロールした表示文字列を返す。

    戻り値: (表示文字列, カーソルの表示列オフセット)。
    表示文字列の表示幅は max_width 以内、カーソル列も
    max_width 以内 (末尾カーソル用の1セルを含む想定で
    呼び出し側が幅を確保する)。切れた側には「…」を付ける。
    ZWJ絵文字・国旗などのクラスタは分断せず幅2として数える。
    """
    cursor = max(0, min(cursor, len(s)))
    if max_width <= 0:
        return "", 0
    if get_string_display_width(s) <= max_width:
        return s, get_string_display_width(s[:cursor])
    if max_width == 1:
        return "…", 0
    # クラスタ境界 (文字index, そのクラスタの表示幅) の列
    units = []
    pos = 0
    for cluster in grapheme_clusters(s):
        units.append((pos, pos + len(cluster),
                      cluster_display_width(cluster)))
        pos += len(cluster)
    # カーソル直前までのユニット数 (カーソルがクラスタ内部なら
    # そのクラスタは右側として扱う)
    ci = 0
    while ci < len(units) and units[ci][1] <= cursor:
        ci += 1
    budget = max_width
    front_budget = max(1, budget * 2 // 3)
    lo = hi = ci
    width = 0
    while lo > 0 and width + units[lo - 1][2] <= front_budget:
        width += units[lo - 1][2]
        lo -= 1
    while hi < len(units) and width + units[hi][2] <= budget:
        width += units[hi][2]
        hi += 1
    while lo > 0 and width + units[lo - 1][2] <= budget:
        width += units[lo - 1][2]
        lo -= 1
    start = units[lo][0] if lo < len(units) else len(s)
    end = units[hi - 1][1] if hi > 0 else start
    visible = s[start:end]
    cursor_offset = get_string_display_width(s[start:cursor])
    if start > 0:
        # 先頭1クラスタを省略記号に置き換える (幅は増やさない)
        first = grapheme_clusters(visible)[0] if visible else ""
        visible = "…" + visible[len(first):] if visible else "…"
        if cursor > start:
            cursor_offset -= cluster_display_width(first) - 1
            cursor_offset = max(1, cursor_offset)
        else:
            cursor_offset = 1
    if end < len(s):
        if get_string_display_width(visible) >= budget:
            visible = slice_to_width(visible, budget - 1) + "…"
        else:
            visible = visible + "…"
    return visible, min(cursor_offset, max_width)


def fit_status_message(msg, max_width):
    """ステータス行に収まるようメッセージを短縮する。

    先頭だけ残すと確認プロンプトの (y/n) や対処コマンドなど
    末尾の重要部分が見えなくなるため、中央を省略して
    先頭と末尾の両方を残す。
    """
    if max_width <= 0:
        return ""
    if get_string_display_width(msg) <= max_width:
        return msg
    if max_width == 1:
        return "…"
    head_w = max(1, (max_width - 1) // 3)
    tail_w = max_width - 1 - head_w
    return slice_to_width(msg, head_w) + "…" + visible_tail(
        msg, tail_w + 1)[1:]


def display_column_to_index(line, column, tab_width=4):
    """表示列 column に最も近い文字インデックスを返す。

    全角文字の途中 (左半分) を指す場合はその文字の前、右半分以降は
    その文字の後ろに寄せる。desired_x (表示列) からカーソル位置を
    決めるために使う。
    """
    if column <= 0:
        return 0
    col = 0
    pos = 0
    for cluster in grapheme_clusters(line):
        if cluster == "\t":
            w = char_display_width(cluster, col, tab_width)
        else:
            w = cluster_display_width(cluster)
        if col + w > column:
            # クラスタ内部: 半分未満なら前、以上なら後ろ
            if column - col >= (w + 1) // 2 and w > 1:
                return pos + len(cluster)
            return pos
        col += w
        pos += len(cluster)
    return len(line)


# --- 改行分割/結合・単語境界 ---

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


