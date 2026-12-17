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


def strip_ansi(text):
    return _ANSI_PARTIAL.sub('', ANSI_ESCAPE.sub('', text))


def truncate_to_display_width(s, max_width, tab_width=4):
    if max_width <= 0:
        return ""
    col = 0
    out = []
    for char in s:
        w = char_display_width(char, col, tab_width)
        if col + w > max_width:
            break
        out.append(char)
        col += w
    return "".join(out)

def get_char_width(char):
    """文字の表示幅を返す（半角=1, 全角=2）"""
    # 'A' (Ambiguous) characters like box drawings are often 1 in modern terminals.
    # Treating them as 2 can cause broken frames with gaps.
    if unicodedata.combining(char) or unicodedata.category(char) in (
            "Mn", "Me", "Cf", "Cc"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ('F', 'W') else 1

def get_string_display_width(s):
    """文字列の合計表示幅を計算する"""
    return sum(get_char_width(c) for c in s)

def truncate_to_width(s, max_width):
    """文字列を指定された表示幅に切り詰める"""
    if get_string_display_width(s) <= max_width:
        return s
    
    # 省略文字「…」の幅を考慮
    max_width -= 1 
    if max_width < 0: return "…"[:max_width+1]

    current_width = 0
    end_pos = 0
    for char in s:
        char_w = get_char_width(char)
        if current_width + char_w > max_width:
            break
        current_width += char_w
        end_pos += 1
    return s[:end_pos] + "…"

def slice_to_width(s, max_width):
    """文字列を表示幅 max_width 以内に切り詰める (省略記号なし)。"""
    if max_width <= 0:
        return ""
    current_width = 0
    end_pos = 0
    for char in s:
        char_w = get_char_width(char)
        if current_width + char_w > max_width:
            break
        current_width += char_w
        end_pos += 1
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
    for i in range(len(s) - 1, -1, -1):
        char_w = get_char_width(s[i])
        if current_width + char_w > budget:
            break
        current_width += char_w
        start_pos = i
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
    """line[start:end] の表示幅 (タブは行頭基準のタブストップで計算)。"""
    col = 0
    width = 0
    for i, char in enumerate(line[:end]):
        w = char_display_width(char, col, tab_width)
        if i >= start:
            width += w
            if max_width is not None and width > max_width:
                return width
        col += w
    return width
