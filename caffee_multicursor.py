"""マルチカーソル / 矩形選択の編集ロジック。

カーソルはタプル (y, x, anchor_y, anchor_x, desired_col) で表す。
- y, x: カーソル位置 (x は文字インデックス。矩形選択では行末を
  超えることがあり、その分は空白として扱う)
- anchor_y, anchor_x: 選択の起点。選択が無ければ (None, None)
- desired_col: 上下移動で保ちたい表示列。無ければ None

ここは純粋関数だけを置き、描画・キー入力・undo は caffee.py 側が
持つ。編集は「全カーソル分を1回の操作」として lines の新しい
リストと新しいカーソル列を返すので、呼び出し側が save_history()
を1回だけ呼べば undo 1回分になる。
"""
import re

from caffee_text import display_column_to_index, display_width_between


def make_cursor(y, x, anchor=None, desired_col=None):
    if anchor is None:
        return (y, x, None, None, desired_col)
    return (y, x, anchor[0], anchor[1], desired_col)


def cursor_selection(cursor):
    """選択範囲 ((sy, sx), (ey, ex))。選択が無ければ None。"""
    y, x, ay, ax, _desired = cursor
    if ay is None:
        return None
    start, end = (ay, ax), (y, x)
    if end < start:
        start, end = end, start
    return start, end


def _clamp_cursor(cursor, lines, allow_virtual_x=False):
    y, x, ay, ax, desired = cursor
    y = max(0, min(y, len(lines) - 1)) if lines else 0
    if not allow_virtual_x:
        x = max(0, min(x, len(lines[y]))) if lines else 0
    else:
        x = max(0, x)
    if ay is not None:
        ay = max(0, min(ay, len(lines) - 1)) if lines else 0
        if not allow_virtual_x:
            ax = max(0, min(ax, len(lines[ay]))) if lines else 0
        else:
            ax = max(0, ax)
    return (y, x, ay, ax, desired)


def normalize_cursors(cursors, lines, primary_index=0):
    """クランプ・整列し、重なる選択/同一位置のカーソルを統合する。

    戻り値: (cursors, primary_index)。主カーソルが統合で消えた
    場合は、統合先が主カーソルになる。
    """
    if not lines:
        lines = [""]
    clamped = [_clamp_cursor(c, lines) for c in cursors]
    if not clamped:
        return [make_cursor(0, 0)], 0
    primary = clamped[max(0, min(primary_index, len(clamped) - 1))]
    # 選択範囲の開始位置で整列 (選択なしはカーソル位置)
    def sort_key(cursor):
        sel = cursor_selection(cursor)
        return sel[0] if sel else (cursor[0], cursor[1])

    ordered = sorted(clamped, key=sort_key)
    merged = []
    for cursor in ordered:
        sel = cursor_selection(cursor)
        start = sel[0] if sel else (cursor[0], cursor[1])
        end = sel[1] if sel else (cursor[0], cursor[1])
        if merged:
            prev = merged[-1]
            prev_sel = cursor_selection(prev)
            prev_start = prev_sel[0] if prev_sel \
                else (prev[0], prev[1])
            prev_end = prev_sel[1] if prev_sel \
                else (prev[0], prev[1])
            overlaps = start < prev_end or (
                start == prev_end == prev_start == end)
            contained = prev_start <= start and end <= prev_end \
                and prev_sel is not None
            if overlaps or contained:
                new_start = min(prev_start, start)
                new_end = max(prev_end, end)
                if new_start == new_end:
                    merged[-1] = make_cursor(
                        new_end[0], new_end[1],
                        desired_col=prev[4])
                else:
                    merged[-1] = make_cursor(
                        new_end[0], new_end[1], anchor=new_start,
                        desired_col=prev[4])
                continue
        merged.append(cursor)
    # 主カーソルの行き先を探す (位置が一致するもの、無ければ
    # 主カーソル位置を含む選択、最後は先頭)
    primary_pos = (primary[0], primary[1])
    for i, cursor in enumerate(merged):
        if (cursor[0], cursor[1]) == primary_pos:
            return merged, i
    for i, cursor in enumerate(merged):
        sel = cursor_selection(cursor)
        if sel and sel[0] <= primary_pos <= sel[1]:
            return merged, i
    return merged, 0


def _offset_of(lines, y, x):
    offset = 0
    for i in range(y):
        offset += len(lines[i]) + 1
    return offset + x


def _position_of(lines, offset):
    for y, line in enumerate(lines):
        if offset <= len(line):
            return y, offset
        offset -= len(line) + 1
    return len(lines) - 1, len(lines[-1])


def _apply_edits(lines, edits):
    """edits: [(start, end, text)] を当てた新しい lines を返す。

    start/end は (y, x)。x が行末を超える場合は空白で埋める
    (矩形選択で短い行へ入力したときの VS Code 流儀)。
    編集同士は重ならない前提 (normalize 済みカーソル由来)。
    """
    new_lines = list(lines)
    for (sy, sx), (ey, ex), text in sorted(
            edits, key=lambda e: e[0], reverse=True):
        prefix = new_lines[sy][:sx]
        if text and sx > len(new_lines[sy]):
            # 空白埋めは入力時のみ。削除 (text="") で短い行に
            # 空白が増えてはいけない
            prefix += " " * (sx - len(new_lines[sy]))
        suffix = new_lines[ey][ex:] if ex <= len(new_lines[ey]) \
            else ""
        parts = text.split("\n")
        if len(parts) == 1:
            merged = [prefix + parts[0] + suffix]
        else:
            merged = [prefix + parts[0]] + parts[1:-1] + \
                [parts[-1] + suffix]
        new_lines[sy:ey + 1] = merged
    return new_lines


def _edit_ranges_for_insert(cursors):
    ranges = []
    for cursor in cursors:
        sel = cursor_selection(cursor)
        if sel:
            ranges.append(sel)
        else:
            ranges.append(((cursor[0], cursor[1]),
                           (cursor[0], cursor[1])))
    return ranges


def insert_texts(lines, cursors, texts, primary_index=0):
    """各カーソルへ texts[i] を挿入 (選択があれば置換) する。

    texts が文字列なら全カーソルへ同じものを入れる。
    戻り値: (new_lines, new_cursors, primary_index)。
    新カーソルは挿入テキストの直後、選択なし。
    """
    if isinstance(texts, str):
        texts = [texts] * len(cursors)
    ranges = _edit_ranges_for_insert(cursors)
    edits = [(start, end, text)
             for (start, end), text in zip(ranges, texts)]
    new_lines = _apply_edits(lines, edits)
    # 新カーソル位置はオフセットで計算する (前の編集の増減を足す)
    order = sorted(range(len(cursors)),
                   key=lambda i: ranges[i][0])
    new_cursors = [None] * len(cursors)
    delta = 0
    for i in order:
        start, end = ranges[i]
        start_offset = _offset_of(lines, start[0],
                                  min(start[1],
                                      len(lines[start[0]])))
        # 行末を超える矩形カーソルは空白で埋めた分も進む
        virtual = max(0, start[1] - len(lines[start[0]]))
        end_offset = _offset_of(lines, end[0],
                                min(end[1], len(lines[end[0]])))
        new_offset = start_offset + virtual + delta \
            + len(texts[i])
        y, x = _position_of(new_lines, new_offset)
        new_cursors[i] = make_cursor(y, x)
        delta += virtual + len(texts[i]) - (end_offset
                                            - start_offset)
    normalized, primary = normalize_cursors(
        new_cursors, new_lines, primary_index)
    return new_lines, normalized, primary


def delete_backward(lines, cursors, primary_index=0):
    """Backspace。全カーソルで選択削除 / 1文字削除 / 行結合。"""
    edits = []
    for cursor in cursors:
        sel = cursor_selection(cursor)
        y, x = cursor[0], cursor[1]
        if sel and sel[0] != sel[1]:
            edits.append((sel[0], sel[1], ""))
        elif x > 0:
            edits.append(((y, x - 1), (y, x), ""))
        elif y > 0:
            edits.append(((y - 1, len(lines[y - 1])), (y, 0), ""))
        else:
            edits.append(((0, 0), (0, 0), ""))
    return _delete_edits(lines, cursors, edits, primary_index)


def delete_forward(lines, cursors, primary_index=0):
    """Delete。全カーソルで選択削除 / 1文字削除 / 行結合。"""
    edits = []
    for cursor in cursors:
        sel = cursor_selection(cursor)
        y, x = cursor[0], cursor[1]
        if sel and sel[0] != sel[1]:
            edits.append((sel[0], sel[1], ""))
        elif x < len(lines[y]):
            edits.append(((y, x), (y, x + 1), ""))
        elif x == len(lines[y]) and y + 1 < len(lines):
            # 行末ちょうどなら行結合。矩形選択で短い行の行末を
            # 超えたカーソル (x > 行長) では結合しない
            edits.append(((y, x), (y + 1, 0), ""))
        else:
            edits.append(((y, x), (y, x), ""))
    return _delete_edits(lines, cursors, edits, primary_index)


def _delete_edits(lines, cursors, edits, primary_index):
    # 重なる削除範囲 (隣り合うカーソル等) は統合してから当てる
    ranges = sorted((start, end) for start, end, _t in edits
                    if start != end)
    merged_ranges = []
    for start, end in ranges:
        if merged_ranges and start < merged_ranges[-1][1]:
            if end > merged_ranges[-1][1]:
                merged_ranges[-1] = (merged_ranges[-1][0], end)
        else:
            merged_ranges.append((start, end))
    new_lines = _apply_edits(
        lines, [(s, e, "") for s, e in merged_ranges])
    new_cursors = []
    for cursor, (start, _end, _t) in zip(cursors, edits):
        # 削除開始位置から、そこより前の削除分を引く
        offset = _offset_of(lines, start[0],
                            min(start[1], len(lines[start[0]])))
        removed_before = 0
        for s, e in merged_ranges:
            s_off = _offset_of(lines, s[0],
                               min(s[1], len(lines[s[0]])))
            e_off = _offset_of(lines, e[0],
                               min(e[1], len(lines[e[0]])))
            if e_off <= offset:
                removed_before += e_off - s_off
            elif s_off < offset:
                removed_before += offset - s_off
        y, x = _position_of(new_lines, offset - removed_before)
        new_cursors.append(make_cursor(y, x))
    normalized, primary = normalize_cursors(
        new_cursors, new_lines, primary_index)
    return new_lines, normalized, primary


def selection_texts(lines, cursors):
    """各カーソルの選択テキスト (選択なしは "")。"""
    texts = []
    for cursor in cursors:
        sel = cursor_selection(cursor)
        if not sel or sel[0] == sel[1]:
            texts.append("")
            continue
        (sy, sx), (ey, ex) = sel
        if sy == ey:
            texts.append(lines[sy][sx:ex])
        else:
            parts = [lines[sy][sx:]]
            parts.extend(lines[sy + 1:ey])
            parts.append(lines[ey][:ex])
            texts.append("\n".join(parts))
    return texts


def _display_col(lines, y, x, tab_width):
    line = lines[y]
    col = display_width_between(
        line, 0, min(x, len(line)), tab_width)
    if x > len(line):
        col += x - len(line)
    return col


def _index_at_display_col(lines, y, col, tab_width):
    line = lines[y]
    width = display_width_between(line, 0, len(line), tab_width)
    if col > width:
        return len(line) + (col - width)
    return display_column_to_index(line, col, tab_width)


def move_cursors(lines, cursors, action, tab_width=4,
                 primary_index=0):
    """全カーソルを移動する。action は left/right/up/down/home/end
    と shift_ 付き (選択拡張)。戻り値: (cursors, primary_index)。
    lines は変わらない。
    """
    extend = action.startswith("shift_")
    base = action[6:] if extend else action
    moved = []
    for cursor in cursors:
        y, x, ay, ax, desired = cursor
        sel = cursor_selection(cursor)
        if extend and ay is None:
            ay, ax = y, x
        if not extend:
            ay = ax = None
            if sel and sel[0] != sel[1] and base in ("left",
                                                     "right"):
                # 選択があるときの左右は選択端へ畳む (VS Code流儀)
                y, x = sel[0] if base == "left" else sel[1]
                moved.append(make_cursor(
                    y, x, desired_col=_display_col(
                        lines, y, x, tab_width)))
                continue
        if base == "left":
            if x > 0:
                x -= 1
            elif y > 0:
                y -= 1
                x = len(lines[y])
            desired = _display_col(lines, y, x, tab_width)
        elif base == "right":
            if x < len(lines[y]):
                x += 1
            elif y + 1 < len(lines):
                y += 1
                x = 0
            desired = _display_col(lines, y, x, tab_width)
        elif base in ("up", "down"):
            if desired is None:
                desired = _display_col(lines, y, x, tab_width)
            y = max(0, min(y + (-1 if base == "up" else 1),
                           len(lines) - 1))
            x = min(_index_at_display_col(lines, y, desired,
                                          tab_width),
                    len(lines[y]))
        elif base == "home":
            x = 0
            desired = 0
        elif base == "end":
            x = len(lines[y])
            desired = _display_col(lines, y, x, tab_width)
        anchor = (ay, ax) if ay is not None else None
        moved.append(make_cursor(y, x, anchor=anchor,
                                 desired_col=desired))
    return normalize_cursors(moved, lines, primary_index)


def add_cursor_vertical(lines, cursors, primary_index, direction,
                        tab_width=4):
    """主カーソルの上/下の行、同じ表示列へカーソルを追加する。

    追加できたら (cursors, primary_index, True)。端の行や
    既にカーソルがある位置では (元のまま, primary_index, False)。
    主カーソルは元のまま (追加分が副カーソル)。
    """
    primary = cursors[primary_index]
    # 連打で下/上へ伸びるよう、方向側の端のカーソルを基準にする
    if direction > 0:
        base = max(cursors, key=lambda c: (c[0], c[1]))
    else:
        base = min(cursors, key=lambda c: (c[0], c[1]))
    y = base[0] + direction
    if not (0 <= y < len(lines)):
        return cursors, primary_index, False
    col = base[4]
    if col is None:
        col = _display_col(lines, base[0], base[1], tab_width)
    x = min(_index_at_display_col(lines, y, col, tab_width),
            len(lines[y]))
    for cursor in cursors:
        if cursor[0] == y and cursor[1] == x \
                and cursor_selection(cursor) is None:
            return cursors, primary_index, False
    new_cursors = list(cursors) + [
        make_cursor(y, x, desired_col=col)]
    normalized, new_primary = normalize_cursors(
        new_cursors, lines, primary_index)
    return normalized, new_primary, True


# 英数字、ひらがな、カタカナ、漢字はそれぞれ別の単語として扱う
# (「これはテストです」全体が1単語にならないように)
_WORD_RE = re.compile(
    r"[A-Za-z0-9_]+"
    r"|[\u3040-\u309f]+"
    r"|[\u30a0-\u30ff\uff66-\uff9f]+"
    r"|[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")


def _word_class_pattern(ch):
    """ch と同じ文字種1文字にマッチする正規表現を返す。"""
    code = ord(ch)
    if ch.isascii() and (ch.isalnum() or ch == "_"):
        return r"[A-Za-z0-9_]"
    if 0x3040 <= code <= 0x309F:
        return r"[\u3040-\u309f]"
    if 0x30A0 <= code <= 0x30FF or 0xFF66 <= code <= 0xFF9F:
        return r"[\u30a0-\u30ff\uff66-\uff9f]"
    return r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]"


def word_range_at(line, x):
    """x の位置の単語範囲 (start, end)。無ければ None。"""
    for match in _WORD_RE.finditer(line):
        if match.start() <= x <= match.end() \
                and match.start() < match.end():
            # 単語の直後 (end) は、その単語を指すものとして扱う。
            # ただし次の単語の先頭でもある場合はそちらを優先する
            if x == match.end():
                following = _WORD_RE.match(line, x)
                if following:
                    continue
            return match.start(), match.end()
    return None


def select_next_occurrence(lines, cursors, primary_index=0):
    """次の同一単語/選択をマルチ選択に追加する (VS Code Ctrl+D)。

    主カーソルに選択が無ければ、まずカーソル位置の単語を選択する
    だけ。選択があれば、最後の選択より後ろ (無ければ先頭へ回る)
    の次の出現を追加し、それが主カーソルになる。
    戻り値: (cursors, primary_index, found_text)。
    found_text が "" なら対象が無い (単語の上にいない等)。
    """
    primary = cursors[primary_index]
    sel = cursor_selection(primary)
    if not sel or sel[0] == sel[1]:
        line = lines[primary[0]]
        found = word_range_at(line, primary[1])
        if not found:
            return cursors, primary_index, ""
        start, end = found
        new_cursors = list(cursors)
        new_cursors[primary_index] = make_cursor(
            primary[0], end, anchor=(primary[0], start))
        return new_cursors, primary_index, line[start:end]
    texts = selection_texts(lines, [primary])
    target = texts[0]
    if not target or "\n" in target:
        return cursors, primary_index, ""
    whole_word = bool(_WORD_RE.fullmatch(target))
    selected_ranges = set()
    last_end = sel[1]
    for cursor in cursors:
        other = cursor_selection(cursor)
        if other:
            selected_ranges.add(other)
            if other[1] > last_end:
                last_end = other[1]
    if whole_word:
        # \b は日本語の単語境界で効かないので、対象と同じ
        # 文字種が前後に続いていないことを直接見る
        # (「これはテストです」のテストも単語として拾う)
        wc = _word_class_pattern(target[0])
        pattern = re.compile(
            "(?<!" + wc + ")" + re.escape(target)
            + "(?!" + wc + ")")
    else:
        pattern = re.compile(re.escape(target))
    occurrences = []
    for y, line in enumerate(lines):
        for match in pattern.finditer(line):
            occurrences.append(((y, match.start()),
                                (y, match.end())))
    if not occurrences:
        return cursors, primary_index, target
    ordered = [o for o in occurrences if o[0] >= last_end] + \
        [o for o in occurrences if o[0] < last_end]
    for start, end in ordered:
        if (start, end) in selected_ranges:
            continue
        new_cursors = list(cursors) + [
            make_cursor(end[0], end[1], anchor=start)]
        normalized, new_primary = normalize_cursors(
            new_cursors, lines, len(new_cursors) - 1)
        return normalized, new_primary, target
    return cursors, primary_index, target


def rect_cursors(lines, anchor_y, anchor_col, head_y, head_col,
                 tab_width=4):
    """矩形選択の各行カーソル列を作る。

    anchor_col / head_col は表示列。各行で anchor 側の列が選択
    起点、head 側がカーソル位置になる。短い行では x が行末を
    超える (入力時に空白で埋まる)。
    戻り値: (cursors, primary_index)。主カーソルは head の行。
    """
    cursors = []
    step = 1 if head_y >= anchor_y else -1
    primary_index = 0
    for y in range(anchor_y, head_y + step, step):
        anchor_x = _index_at_display_col(
            lines, y, anchor_col, tab_width)
        head_x = _index_at_display_col(
            lines, y, head_col, tab_width)
        if y == head_y:
            primary_index = len(cursors)
        cursors.append(make_cursor(
            y, head_x, anchor=(y, anchor_x),
            desired_col=head_col))
    return cursors, primary_index
