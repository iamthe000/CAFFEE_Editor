"""Editor の描画メソッド群 (ミックスイン)。

caffee.py の Editor クラスから draw_* メソッドをそのまま移したもの。
self 経由で Editor の状態にアクセスするため、単体では使わない。
"""
import curses
import datetime
import os
import re

from caffee_constants import DEFAULT_KEYBINDINGS, EDITOR_NAME, VERSION
from caffee_external import (
    diagnostic_inline_text, diagnostic_span, diagnostics_by_line)
from caffee_files import shorten_home_path
from caffee_multicursor import cursor_selection, rect_cursors
from caffee_text import (
    char_display_width,
    cluster_display_width,
    control_char_notation,
    display_width_between,
    fit_status_message,
    get_char_width,
    get_string_display_width,
    grapheme_clusters,
    slice_to_width,
    truncate_to_width,
    visible_tail,
    visible_window,
)


# --- 表示まわりの純粋計算 ---
# 文字数・ミニマップ・タブバー配置・スタート画面配置など、描画にだけ使うもの。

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
    """最近ファイルの表示ラベル。長いパスは basename を残して省略する。

    日本語パスは文字数ではなく表示幅で数える (len だと幅の
    2倍まで溢れて画面を壊す)。
    """
    if width <= 0:
        return ""
    label = f"[{index + 1}] {path}"
    if get_string_display_width(label) <= width:
        return label
    base = os.path.basename(str(path).rstrip("/")) or str(path)
    short = f"[{index + 1}] .../{base}"
    if get_string_display_width(short) <= width:
        return short
    return truncate_to_width(short, width)


def minimap_rows(lines, height, width, tab_width=4):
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
        # 全角は2セル分、タブはタブストップ分として数える
        # (len/幅0だと全角行・タブ字下げ行が短く見える)
        max_len = max(display_width_between(line, 0, len(line), tab_width)
                      for line in segment)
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


def layout_tab_bar(labels, width, active_idx, offset=0):
    """タブバーの (index, x, 表示文字列) リストと新しい offset を返す。

    全角ファイル名は表示幅で数え (len だと重なる)、アクティブタブが
    画面外なら offset をずらして必ず見えるようにする。
    """
    if width <= 0 or not labels:
        return [], 0
    # 画面幅より長いタブは中央を省略し、末尾の変更マーク (*) や
    # ファイル名末尾が見えるようにする (先頭数文字だけにしない)
    labels = [
        slice_to_width(label, max(1, width // 2)) + "…"
        + visible_tail(label, width - width // 2)[1:]
        if get_string_display_width(label) > width and width >= 8
        else label
        for label in labels]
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
    # 寄せ戻しでアクティブタブが右端の外へ押し出されることがある
    # (幅の広いタブの後に細いアクティブタブが続く場合)。その場合は
    # アクティブタブ先頭を左端にして必ず見えるようにする。
    if active_start >= offset + width or active_end <= offset:
        offset = active_start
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


def truncate_tab_label(label, width):
    """タブ表示文字列を width 列に収める。

    水平タブバーと同じく、長い名前は中央を省略して末尾の
    変更マーク (*) やファイル名末尾が見えるようにする。
    """
    if width <= 0:
        return ""
    if get_string_display_width(label) <= width:
        return label
    if width < 8:
        return slice_to_width(label, width)
    return (slice_to_width(label, max(1, width // 2)) + "…"
            + visible_tail(label, width - width // 2)[1:])


def layout_vertical_tabs(count, height, active_idx, offset=0):
    """垂直タブ列の (表示する index リスト, 新しい offset) を返す。

    1タブ1行で、アクティブタブが常に見えるよう縦スクロールする。
    """
    if count <= 0 or height <= 0:
        return [], 0
    active_idx = max(0, min(active_idx, count - 1))
    offset = max(0, min(offset, max(0, count - height)))
    if active_idx < offset:
        offset = active_idx
    elif active_idx >= offset + height:
        offset = active_idx - height + 1
    offset = max(0, min(offset, max(0, count - height)))
    end = min(count, offset + height)
    return list(range(offset, end)), offset


# 左右分割の最小ペイン幅 (行番号込み)。これ未満では分割を
# 描かず単一ペインにフォールバックする (状態は保持する)。
MIN_SPLIT_PANE_WIDTH = 20


def split_pane_rects(rect):
    """編集領域 rect を左右2ペインに分けた [左, 右] を返す。

    各ペインはタイトル行1行を含む rect (y, x, h, w) で、
    ペイン間には区切り線1列を取る。幅が足りない
    (各ペイン MIN_SPLIT_PANE_WIDTH 未満) か高さが
    タイトル+本文2行に足りない場合は None。
    """
    y, x, h, w = rect
    if h < 3 or w < MIN_SPLIT_PANE_WIDTH * 2 + 1:
        return None
    left_w = (w - 1) // 2
    right_w = w - left_w - 1
    return [(y, x, h, left_w), (y, x + left_w + 1, h, right_w)]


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


# 汎用シンボルパターン。言語別 symbol_pattern (caffee.py) で
# 見つからない場合の受け皿で、対応言語を増やすときはここにも
# 足す。順序が優先順位: 具体的な宣言を先に、C/Java 風の
# 「型 名前(...)」のような誤検出しやすい形は後ろに置く。
_GENERIC_SYMBOL_PATTERNS = (
    # Python / Ruby (def self.name・def name? 含む) / Elixir
    r"^\s*(?:async\s+def|defp?|defmodule)\s+(?:[A-Za-z_]\w*\.)?([A-Za-z_]\w*[?!=]?)",
    r"^\s*(?:class|module)\s+([A-Za-z_]\w*)",
    # Rust (pub(crate) / async / unsafe / const fn、impl)
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+|unsafe\s+|const\s+)*fn\s+([A-Za-z_]\w*)",
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait|mod|union)\s+([A-Za-z_]\w*)",
    r"^\s*impl(?:<[^>]*>)?\s+(?:[A-Za-z_]\w*\s+for\s+)?([A-Za-z_]\w*)",
    # Go (レシーバ付きメソッド、type 宣言)
    r"^\s*func\s+(?:\([^)]+\)\s+)?([A-Za-z_]\w*)",
    r"^\s*type\s+([A-Za-z_]\w*)\s+(?:struct|interface)\b",
    # JS/TS/PHP/Lua の function 宣言 (Lua の a.b:c 形式含む)
    r"^\s*(?:local\s+function\s+|function\s+(?:[A-Za-z_]\w*[.:])+)([A-Za-z_]\w*)",
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+([A-Za-z_$][\w$]*)",
    r"^\s*(?:public|private|protected|static|abstract|final|async|override|\s)+function\s+&?([A-Za-z_]\w*)",
    # JS/TS: const f = () => / const f = function() {} / f = function() {}
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>",
    r"^\s*(?:export\s+)?(?:const|let|var|local)?\s*([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?function\b",
    # class / interface / enum / namespace / trait / type (TS・PHP・C++ 等)
    r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+|final\s+|sealed\s+|data\s+|open\s+)*(?:class|interface|enum|namespace|trait|record|object)\s+([A-Za-z_$][\w$]*)",
    r"^\s*(?:export\s+)?(?:declare\s+)?type\s+([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*=",
    # Kotlin fun / Swift func / Perl sub
    r"^\s*(?:public|private|protected|internal|open|final|override|suspend|inline|\s)*fun\s+(?:<[^>]*>\s*)?(?:[A-Za-z_]\w*\.)?([A-Za-z_]\w*)",
    r"^\s*(?:public|private|internal|fileprivate|open|final|static|class|override|\s)*func\s+([A-Za-z_]\w*)",
    r"^\s*sub\s+([A-Za-z_]\w*)",
    # shell: function name { / function name() {
    r"^\s*function\s+([A-Za-z_][\w-]*)\s*(?:\(\))?\s*\{?",
    # JS/TS/Java/C# 風メソッド: 修飾子付き name(args) { (get/set/async 含む)
    r"^\s*(?:public|private|protected|static|async|abstract|final|override|synchronized|get|set|\s)+([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*(?:throws\s+[\w.,\s]+)?\{",
    # JS オブジェクト/クラス内メソッド: name(args) { (制御構文は除外)
    r"^\s*(?!(?:if|for|while|switch|catch|return|else|do|with)\b)(?:async\s+|static\s+|get\s+|set\s+|\*\s*)*([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*\{",
    # C++: Class::method(args) { / Class::~Class(args)
    r"^\s*(?:[A-Za-z_][\w:<>,~*&]*\s+)?(?:[A-Za-z_]\w*::)+~?([A-Za-z_]\w*)\s*\([^;{}]*\)\s*(?:const\s*)?(?:noexcept\s*)?(?:\{|$|:)",
    # C/C++/Java/Dart 風: 戻り値型 name(args) { または { が次行。
    # 宣言 (;) で終わる行と制御構文・return 等は除外する。
    r"^\s*(?!(?:if|for|while|switch|catch|return|sizeof|else|do|new|delete|throw|case)\b)(?:[A-Za-z_][\w:<>,~*&?\[\]]*\s+)+([A-Za-z_~]\w*)\s*\([^;{}]*\)\s*(?:const\s*)?(?:noexcept\s*)?(?:throws\s+[\w.,\s]+)?(?:\{.*)?$",
    # shell 関数: name() {
    r"^\s*([A-Za-z_][\w-]*)\s*\(\)\s*\{",
    # Markdown 見出し
    r"^#{1,6}\s+(.+?)\s*$",
)


# 1行ごとに全パターンを回すと重いので、1本の正規表現に束ねる
# (全パターンが ^ 固定で、選択肢の順序が優先順位になる)。
_GENERIC_SYMBOL_RE = re.compile(
    "|".join(f"(?:{p})" for p in _GENERIC_SYMBOL_PATTERNS))
_SYMBOL_PATTERN_CACHE = {}
# ブレッドクラムは毎フレーム呼ばれる。巨大ファイルでカーソルより
# 上を全行走査すると描画が重くなるため、遡る範囲に上限を置く
# (これより長い関数/見出し区間ではシンボル表示を諦める)。
_SYMBOL_SCAN_LIMIT = 5000
_SYMBOL_HINTS = ("def", "class", "fn", "func", "function",
                 "const", "let", "var", "export", "abstract",
                 "pub", "async", "(", "module", "trait",
                 "interface", "enum", "struct", "namespace",
                 "type", "impl", "sub", "fun", "local",
                 "record", "object", "mod")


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
        compiled = _SYMBOL_PATTERN_CACHE.get(pattern_str, False)
        if compiled is False:
            try:
                compiled = re.compile(pattern_str)
            except re.error:
                compiled = None
            if len(_SYMBOL_PATTERN_CACHE) > 32:
                _SYMBOL_PATTERN_CACHE.clear()
            _SYMBOL_PATTERN_CACHE[pattern_str] = compiled
        if compiled is not None:
            patterns.append(compiled)
    has_custom = bool(patterns)
    patterns.append(_GENERIC_SYMBOL_RE)
    cursor_line = lines[cursor_y]
    cursor_indent = len(cursor_line) - len(cursor_line.lstrip())
    scan_floor = max(-1, cursor_y - _SYMBOL_SCAN_LIMIT)
    for i in range(cursor_y, scan_floor, -1):
        line = lines[i]
        if not has_custom:
            # 汎用パターンに当たる可能性のない行は正規表現を回さない
            stripped = line.lstrip()
            if not stripped.startswith("#") and not any(
                    hint in line for hint in _SYMBOL_HINTS):
                continue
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



class EditorDrawMixin:
    def draw_content(self):
        # Plugin Manager Draw Handling
        if self.active_pane == 'plugin_manager':
            colors = {
                "header": curses.color_pair(1),
                "ui_border": curses.color_pair(10)
            }
            self.plugin_manager.draw(self.stdscr, self.height, self.width, colors)
            return

        if self.active_pane == 'settings_manager':
            colors = {
                "header": curses.color_pair(1),
                "ui_border": curses.color_pair(10)
            }
            self.settings_manager.draw(self.stdscr, self.height, self.width, colors)
            return

        if self.active_pane == 'keybinding_settings':
            colors = {
                "header": curses.color_pair(1),
                "ui_border": curses.color_pair(10)
            }
            self.keybinding_settings_manager.draw(self.stdscr, self.height, self.width, colors)
            return
            
        if self.active_pane == 'full_screen_explorer':
            colors = {
                "ui_border": curses.color_pair(10),
                "header": curses.color_pair(1),
                "dir": curses.color_pair(11),
                "file": curses.color_pair(12)
            }
            # フルスクリーンなのでy=0, x=0, h=self.height-1, w=self.width
            self.explorer.draw(self.stdscr, 1, 0, self.height - 2, self.width, colors)
            return

        # 分割中は左右ペインを、そうでなければ単一ペインを描く。
        # アクティブペインのタイトルは ● と強調色で示す。
        rects = self._split_pane_rects() \
            if hasattr(self, "_split_pane_rects") else None
        if rects:
            area_y, area_x, area_h, area_w = self._get_edit_area_rect()
            sep_x = rects[0][1] + rects[0][3]
            for row in range(area_h):
                self.safe_addstr(area_y + row, sep_x, "│",
                                 curses.color_pair(10) | curses.A_BOLD)
            for pane_idx, rect in enumerate(rects):
                tab = self._split_tabs[pane_idx]
                is_active_pane = pane_idx == self.split_active_pane
                if is_active_pane:
                    view = self._capture_pane_view(tab)
                else:
                    view = self._split_views[pane_idx] \
                        or self._capture_pane_view(tab)
                tab_number = next(
                    (n + 1 for n, t in enumerate(self.tabs)
                     if t is tab), 0)
                name = os.path.basename(tab.filename) \
                    if getattr(tab, "filename", None) else "untitled"
                mod = "*" if getattr(tab, "modified", False) else ""
                title = (f" {'●' if is_active_pane else '○'} "
                         f"{'L' if pane_idx == 0 else 'R'} "
                         f"{tab_number}:{name}{mod} ")
                title = truncate_to_width(title, rect[3])
                title += " " * max(
                    0, rect[3] - get_string_display_width(title))
                title_attr = curses.color_pair(14) | curses.A_BOLD \
                    if is_active_pane else curses.color_pair(15)
                self.safe_addstr(rect[0], rect[1], title, title_attr)
                content_rect = (rect[0] + 1, rect[1],
                                max(1, rect[2] - 1), rect[3])
                self._draw_editor_pane(tab, content_rect, view,
                                       is_active_pane)
        else:
            tab = self.current_tab
            self._draw_editor_pane(
                tab, self.get_edit_rect(),
                self._capture_pane_view(tab), True)

        # --- Explorer & Terminal Draw ---
        if self.show_explorer and self.get_explorer_rect()[3] > 0:
            ey, ex, eh, ew = self.get_explorer_rect()
            colors = {
                "ui_border": curses.color_pair(10),
                "header": curses.color_pair(1),
                "dir": curses.color_pair(11),
                "file": curses.color_pair(12)
            }
            if self.active_pane == 'explorer':
                colors["ui_border"] = colors["ui_border"] | curses.A_BOLD
            self.explorer.draw(self.stdscr, ey, ex, eh, ew, colors)

        if self.show_terminal:
            ty, tx, th, tw = self.get_terminal_rect()
            colors = {
                "ui_border": curses.color_pair(10),
                "header": curses.color_pair(1),
                "bg": curses.color_pair(13)
            }
            if self.active_pane == 'terminal':
                colors["ui_border"] = colors["ui_border"] | curses.A_BOLD
            self.terminal.draw(self.stdscr, ty, tx, th, tw, colors)


    def _draw_editor_pane(self, tab, rect, view, is_active_pane):
        """1ペイン分の本文を描く (単一表示でも分割でも共通)。"""
        edit_y, edit_x, edit_h, edit_w = rect
        buffer = tab.buffer
        syntax_rules = getattr(tab, "current_syntax_rules", None)
        cursor_y = view.get("cursor_y", 0)
        cursor_x = view.get("cursor_x", 0)
        scroll_offset = view.get("scroll_offset", 0)
        linenum_width = max(4, len(str(len(buffer)))) + 1
        # 狭い端末では行番号が編集領域を食い潰さないようにする
        linenum_width = min(linenum_width, max(1, edit_w - 1))
        
        ATTR_NORMAL = 0
        ATTR_KEYWORD = curses.color_pair(5)
        ATTR_STRING = curses.color_pair(6)
        ATTR_COMMENT = curses.color_pair(7)
        ATTR_NUMBER = curses.color_pair(8)
        ATTR_ZENKAKU = curses.color_pair(9)
        ATTR_SELECT = curses.color_pair(4)
        ATTR_DIFF_ADD = curses.color_pair(16)
        ATTR_DIFF_REMOVE = curses.color_pair(17)

        is_diff_view = syntax_rules and syntax_rules.get("language_name") == "diff"
        is_csv_preview = syntax_rules and syntax_rules.get("language_name") == "csv_preview"

        # フレーム単位で一度だけ計算するもの (行・文字ごとの再計算を避ける)
        syntax_patterns = []
        if syntax_rules:
            for key, attr in (("keywords", ATTR_KEYWORD), ("numbers", ATTR_NUMBER),
                              ("strings", ATTR_STRING), ("comments", ATTR_COMMENT)):
                pat = syntax_rules.get(key)
                if pat:
                    try:
                        syntax_patterns.append((re.compile(pat), attr))
                    except re.error:
                        pass
        # 選択・検索ハイライトはアクティブペインだけ
        # (非アクティブペインはカーソル位置の表示に留める)
        sel_range = None
        extra_sel_ranges = []
        extra_cursors = []
        if is_active_pane and view.get("mark_pos"):
            def _clamp(pos):
                y = max(0, min(pos[0], len(buffer) - 1)) if len(buffer) else 0
                x = max(0, min(pos[1], len(buffer[y]))) if len(buffer) else 0
                return (y, x)
            sel_range = tuple(sorted(
                [_clamp(view["mark_pos"]), _clamp((cursor_y, cursor_x))]))
        if is_active_pane and len(buffer):
            # マルチカーソル副カーソル / 矩形選択の各行
            _tab_w = self.config.get("tab_width", 4)
            if not isinstance(_tab_w, int) or _tab_w < 1:
                _tab_w = 4
            _rect = view.get("rect_anchor")
            if _rect is not None:
                _head_col = display_width_between(
                    buffer[cursor_y], 0, cursor_x, _tab_w)
                _cursors, _primary = rect_cursors(
                    buffer.lines, _rect[0], _rect[1],
                    cursor_y, _head_col, tab_width=_tab_w)
                for _i, _cursor in enumerate(_cursors):
                    _sel = cursor_selection(_cursor)
                    if _sel and _sel[0] != _sel[1]:
                        extra_sel_ranges.append(_sel)
                    if _i != _primary:
                        extra_cursors.append(
                            (_cursor[0], _cursor[1]))
            else:
                for _cursor in view.get("multi_cursors") or []:
                    _sel = cursor_selection(_cursor)
                    if _sel and _sel[0] != _sel[1]:
                        extra_sel_ranges.append(_sel)
                    extra_cursors.append((_cursor[0], _cursor[1]))
        # 検索ハイライトは表示中の行分だけ集める (全件走査しない)。
        # 古い結果は search_results プロパティ側で無効化済み。
        search_by_line = {}
        visible_start = scroll_offset
        visible_end = scroll_offset + edit_h
        search_results = getattr(self, "search_results", []) \
            if is_active_pane else []
        for idx, (res_y, s0, e0) in enumerate(search_results or []):
            if res_y < visible_start:
                continue
            if res_y >= visible_end:
                break
            search_by_line.setdefault(res_y, []).append(
                (s0, e0, idx == self.active_search_idx))
        tab_width = (getattr(tab, "editorconfig", {}) or {}).get(
            "tab_width", self.config.get("tab_width", 4))
        if not isinstance(tab_width, int) or tab_width < 1:
            tab_width = 4
        show_relative = self.config.get("show_relative_linenum", False)
        # ブックマーク (*) と診断 (!) の行マーク。
        # 診断は重大度順に行ごとにまとめ、下線・行末メッセージ・
        # 行番号の色付けに使う (show_diagnostics_inline で切替)。
        _diag_by_line = diagnostics_by_line(
            getattr(tab, "diagnostics", []) or [])
        show_diag_inline = bool(
            self.config.get("show_diagnostics_inline", True))
        diag_attrs = {
            "ERROR": curses.color_pair(38),
            "WARN": curses.color_pair(39),
            "INFO": curses.color_pair(40),
        }

        def _diag_attr(diag):
            return diag_attrs.get(diag.get("severity") or "",
                                  diag_attrs["ERROR"])
        _bm = getattr(self, "bookmarks", None)
        _bm_lines = set(_bm.lines_for(
            tab.filename or f"tab:{id(tab)}")) if _bm else set()
        col_offset = view.get("col_offset", 0)
        attr_search = curses.color_pair(20)
        attr_search_active = curses.color_pair(21)
        attr_linenum = curses.color_pair(3)
        # カーソル行強調: 背景だけ差し替えたペア群 (30-37)。
        # 描画順は カーソル行 < シンタックス前景 < 検索 < 選択
        # で、検索・選択・全角空白の属性はそのまま勝つ。
        highlight_cursor = bool(
            self.config.get("highlight_cursor_line", True))
        attr_cursor_line = curses.color_pair(30)
        attr_cursor_linenum = curses.color_pair(35) | curses.A_BOLD
        cursor_line_attr_map = {
            ATTR_NORMAL: attr_cursor_line,
            ATTR_KEYWORD: curses.color_pair(31),
            ATTR_STRING: curses.color_pair(32),
            ATTR_COMMENT: curses.color_pair(33),
            ATTR_NUMBER: curses.color_pair(34),
            ATTR_DIFF_ADD: curses.color_pair(36),
            ATTR_DIFF_REMOVE: curses.color_pair(37),
        }

        for i in range(edit_h):
            file_line_idx = scroll_offset + i
            draw_y = edit_y + i

            on_cursor_line = (highlight_cursor
                              and file_line_idx == cursor_y
                              and file_line_idx < len(buffer))
            try:
                self.stdscr.addstr(
                    draw_y, edit_x, " " * edit_w,
                    attr_cursor_line if on_cursor_line else 0)
            except curses.error: pass

            if file_line_idx >= len(buffer):
                self.safe_addstr(draw_y, edit_x, "~", attr_linenum)
            else:
                # --- 相対行数表示の処理 ---
                if show_relative and file_line_idx != cursor_y:
                    ln_str = str(abs(file_line_idx - cursor_y)).rjust(linenum_width - 1) + " "
                else:
                    ln_str = str(file_line_idx + 1).rjust(linenum_width - 1) + " "

                line_diags = _diag_by_line.get(file_line_idx) or []
                if line_diags:
                    ln_str = ln_str[:-1] + "!"
                elif file_line_idx in _bm_lines:
                    ln_str = ln_str[:-1] + "*"
                if line_diags and show_diag_inline:
                    # 行番号ごと重大度の色に (カーソル行でも色は残す)
                    ln_attr = _diag_attr(line_diags[0]) | curses.A_BOLD
                elif on_cursor_line:
                    ln_attr = attr_cursor_linenum
                else:
                    ln_attr = attr_linenum
                self.safe_addstr(draw_y, edit_x, ln_str, ln_attr)

                line = buffer[file_line_idx]

                # --- 横スクロール対応: 表示領域に合わせて文字列をスライス ---
                max_content_width = edit_w - linenum_width
                display_line = line[col_offset : col_offset + max_content_width]

                # --- シンタックスハイライト (表示範囲分だけ属性を持つ) ---
                attr_len = min(len(line),
                               col_offset + max_content_width)
                line_attrs = [(attr_cursor_line if on_cursor_line
                               else ATTR_NORMAL)] * attr_len

                if is_diff_view:
                    if line.startswith('+'):
                        line_attrs = [ATTR_DIFF_ADD] * attr_len
                    elif line.startswith('-'):
                        line_attrs = [ATTR_DIFF_REMOVE] * attr_len
                elif is_csv_preview:
                    if file_line_idx == 1: # Header row
                        line_attrs = [ATTR_STRING] * attr_len

                for pattern, pat_attr in syntax_patterns:
                    for match in pattern.finditer(line):
                        for j in range(match.start(), min(match.end(), len(line_attrs))):
                            line_attrs[j] = pat_attr

                if on_cursor_line:
                    line_attrs = [cursor_line_attr_map.get(a, a)
                                  for a in line_attrs]

                # 診断の下線 (VS Code の波線の代わり)。問題箇所の
                # 単語に重大度の色 + 下線を付ける。検索・選択の
                # ハイライトはこの後で上書きするのでそちらが勝つ。
                if line_diags and show_diag_inline:
                    for diag in line_diags:
                        s0, e0 = diagnostic_span(
                            line, diag.get("col") or 0)
                        attr = _diag_attr(diag) | curses.A_UNDERLINE
                        for j in range(s0, min(e0, len(line_attrs))):
                            line_attrs[j] = attr

                # 検索ハイライト・選択範囲をこの行の表示列分だけ反映
                for s0, e0, is_current_match in search_by_line.get(file_line_idx, ()):
                    hl = attr_search_active if is_current_match else attr_search
                    for j in range(max(s0, col_offset),
                                   min(e0, len(line_attrs))):
                        line_attrs[j] = hl
                for _range in ([sel_range] if sel_range else []) \
                        + extra_sel_ranges:
                    (sy, sx), (ey, ex) = _range
                    if sy <= file_line_idx <= ey:
                        lo = sx if file_line_idx == sy else 0
                        hi = ex if file_line_idx == ey else len(line_attrs)
                        for j in range(max(lo, 0), min(hi, len(line_attrs))):
                            line_attrs[j] = ATTR_SELECT

                # --- 描画ループ (同じ属性の連続文字はまとめてaddstr) ---
                # ZWJ絵文字・国旗はクラスタ単位で幅2として描く
                # (1文字ずつ数えると本文とカーソルがずれる)
                base_x = edit_x + linenum_width
                current_screen_x = base_x
                tab_width = self.config.get("tab_width", 4)
                if not isinstance(tab_width, int) or tab_width < 1:
                    tab_width = 4
                # col_offset 時点の表示列 (タブストップ計算用)
                line_col = display_width_between(
                    line, 0, col_offset, tab_width)
                run_text = []
                run_x = current_screen_x
                run_attr = None

                def flush_run():
                    nonlocal run_x, run_attr
                    if run_text:
                        self.safe_addstr(draw_y, run_x, "".join(run_text), run_attr)
                        run_text.clear()
                    # タブ/全角空白を挟んだ後の本文が、古い run_x の
                    # まま行頭へ上書き描画されないよう必ずリセットする
                    run_x = current_screen_x
                    run_attr = None

                real_index = col_offset
                for cluster in grapheme_clusters(display_line):
                    if current_screen_x >= edit_x + edit_w:
                        break
                    attr = line_attrs[real_index] \
                        if real_index < len(line_attrs) else ATTR_NORMAL
                    if cluster == "\t":
                        char_width = char_display_width(
                            cluster, line_col, tab_width)
                    else:
                        char_width = cluster_display_width(cluster)
                    if current_screen_x + char_width > edit_x + edit_w:
                        break
                    if cluster == '\t':
                        flush_run()
                        self.safe_addstr(draw_y, current_screen_x, " " * char_width, attr)
                    elif cluster == '\u3000':
                        flush_run()
                        self.safe_addstr(draw_y, current_screen_x, "　", ATTR_ZENKAKU)
                    else:
                        if run_attr != attr:
                            flush_run()
                            run_x = current_screen_x
                            run_attr = attr
                        # 制御文字は ^A 形式で描く (生のまま addstr
                        # すると端末側の描画幅と計算が食い違う)
                        notation = control_char_notation(cluster)
                        run_text.append(notation if notation is not None
                                        else cluster)
                    current_screen_x += char_width
                    line_col += char_width
                    real_index += len(cluster)
                flush_run()

                # 行末の診断メッセージ (仮想テキスト)。本文が画面
                # 端まで来ている行では出さない (カーソル行なら
                # ステータスバー側で全文が見える)。
                if line_diags and show_diag_inline:
                    diag = line_diags[0]
                    extra = f" (+{len(line_diags) - 1})" \
                        if len(line_diags) > 1 else ""
                    text = "  ■ " + diagnostic_inline_text(diag) + extra
                    avail = edit_x + edit_w - current_screen_x
                    if avail >= 10:
                        self.safe_addstr(
                            draw_y, current_screen_x,
                            truncate_to_width(text, avail),
                            _diag_attr(diag) | curses.A_DIM)

        if not is_active_pane and len(buffer):
            # 非アクティブペインのカーソル位置を反転ブロックで示す
            cy = max(0, min(cursor_y, len(buffer) - 1))
            screen_y = edit_y + cy - scroll_offset
            if edit_y <= screen_y < edit_y + edit_h \
                    and cursor_x >= col_offset:
                tab_w = self.config.get("tab_width", 4)
                if not isinstance(tab_w, int) or tab_w < 1:
                    tab_w = 4
                screen_x = edit_x + linenum_width + \
                    display_width_between(
                        buffer[cy], col_offset, cursor_x, tab_w)
                if screen_x < edit_x + edit_w:
                    ch = buffer[cy][cursor_x] \
                        if cursor_x < len(buffer[cy]) else " "
                    if ch == "\t" or cluster_display_width(ch) != 1:
                        ch = " "
                    self.safe_addstr(screen_y, screen_x, ch,
                                     curses.A_REVERSE)

        if is_active_pane and extra_cursors and len(buffer):
            # 副カーソルを反転ブロックで示す (主カーソルは端末カーソル)
            _tab_w = self.config.get("tab_width", 4)
            if not isinstance(_tab_w, int) or _tab_w < 1:
                _tab_w = 4
            for _cy, _cx in extra_cursors:
                if not (0 <= _cy < len(buffer)):
                    continue
                _screen_y = edit_y + _cy - scroll_offset
                if not (edit_y <= _screen_y < edit_y + edit_h):
                    continue
                _line = buffer[_cy]
                _clamped_x = max(0, min(_cx, len(_line)))
                if _clamped_x < col_offset:
                    continue
                _screen_x = edit_x + linenum_width + \
                    display_width_between(
                        _line, col_offset, _clamped_x, _tab_w)
                if _cx > len(_line):
                    _screen_x += _cx - len(_line)
                if _screen_x >= edit_x + edit_w:
                    continue
                _ch = _line[_clamped_x] \
                    if _clamped_x < len(_line) else " "
                if _ch == "\t" or cluster_display_width(_ch) != 1:
                    _ch = " "
                self.safe_addstr(_screen_y, _screen_x, _ch,
                                 curses.A_REVERSE)

    def draw_search_ui(self):
        """Draws the search/replace UI at the bottom of the screen."""
        if not self.search_mode:
            return

        # 検索UIは画面最下部の2行 (編集領域側でこの分を予約済み)
        ui_h = 2
        start_y = max(0, self.height - ui_h)

        # トグル状態: [regex] のように括弧付きがON。Ctrl+R/S/W で切替
        def _toggle(label, on):
            return f"[{label}]" if on else label
        toggles = " ".join([
            _toggle("regex", getattr(self, "search_regex", True)),
            _toggle("case", getattr(self, "search_case_sensitive", False)),
            _toggle("word", getattr(self, "search_whole_word", False)),
        ])
        total = len(getattr(self, "search_results", []) or [])
        active = getattr(self, "active_search_idx", -1)
        suffix = "+" if getattr(self, "search_truncated", False) else ""
        count_label = f"({active + 1 if active >= 0 else 0}/{total}{suffix})"
        search_label = f"Search {toggles} {count_label}: "
        replace_label = "Replace: "

        def _draw_field(y, label, text, focused, cursor=None):
            """ラベル+入力欄を描く。全角幅と長文の横スクロール対応。

            カーソル位置 (省略時は末尾) が見えるよう横スクロールし、
            フォーカス中はカーソル位置に "_" を描く。
            """
            attr = curses.color_pair(19)
            self.safe_addstr(y, 0, " " * self.width, attr)
            # 狭い端末ではラベルが入力欄を食い潰さないよう短縮
            if get_string_display_width(label) > max(4, self.width // 2):
                label = slice_to_width(label, max(4, self.width // 2))
            label_w = get_string_display_width(label)
            self.safe_addstr(y, 0, label, attr)
            # カーソル "_" の1セルを残して入力欄に使える幅
            available = max(0, self.width - label_w - 1)
            if cursor is None:
                cursor = len(text)
            cursor = max(0, min(cursor, len(text)))
            visible, cursor_offset = visible_window(
                text, cursor, available)
            self.safe_addstr(y, label_w, visible, attr)
            if focused:
                cursor_x = label_w + cursor_offset
                self.safe_addstr(
                    y, min(cursor_x, max(0, self.width - 1)), "_",
                    attr | curses.A_BLINK)
            return label_w + get_string_display_width(visible)

        tab = getattr(self, "current_tab", None)
        _draw_field(start_y, search_label, self.search_query,
                    self.search_input_focused == "search",
                    cursor=getattr(tab, "search_cursor", None))
        replace_end = _draw_field(
            start_y + 1, replace_label, self.replace_query,
            self.search_input_focused == "replace",
            cursor=getattr(tab, "replace_cursor", None))

        # キー案内（右端、幅が足りる場合のみ。狭ければ短縮版）
        hints = [
            "Tab:field Enter/^N:next ^P:prev Up/Dn:history "
            "^R:regex ^S:case ^W:word ^A:replace-all Esc:close",
            "Tab:field Enter:next ^P:prev ^R/S/W:toggle ^A:all Esc:close",
            "Tab Enter ^P ^A Esc",
        ]
        for hint in hints:
            if self.width > len(hint) + replace_end + 2:
                self.safe_addstr(start_y + 1, self.width - len(hint), hint,
                                 curses.color_pair(19))
                break

    def _current_status_message(self):
        """期限切れを処理した現在のステータスメッセージを返す。"""
        if not getattr(self, "status_message", ""):
            return ""
        expire = getattr(self, "status_expire_time", None)
        if expire and datetime.datetime.now() > expire:
            self.status_message = ""
            self.status_expire_time = None
            return ""
        return self.status_message

    def _draw_pane_status_line(self, y=None):
        """ペインに依らず最下行にステータス/プロンプト/確認を描く。

        全画面ファイラーやマネージャー画面では通常のステータス行が
        描かれず、プロンプトや確認 (y/n) が見えないまま入力待ちに
        なっていた。どのペインでもこの行だけは必ず描く。
        """
        if y is None:
            y = self.height - 1
        if y < 0 or self.width <= 0:
            return
        msg = self._current_status_message()
        self.safe_addstr(y, 0, " " * self.width, curses.color_pair(2))
        if msg:
            self.safe_addstr(
                y, 0, fit_status_message(msg, self.width),
                curses.color_pair(2))

    def draw_ui(self):
        # 全画面ペインでもステータス行 (プロンプト・確認含む) は描く。
        # マネージャー画面は draw_content 側が画面を消すため、
        # メインループが描画後に draw_ui を重ねて呼ぶ。
        if self.active_pane in ('plugin_manager', 'settings_manager',
                                'keybinding_settings'):
            self._draw_pane_status_line()
            return

        if self.active_pane == 'full_screen_explorer':
            self.draw_tab_bar()
            self._draw_pane_status_line()
            return

        tab_h, header_h, breadcrumb_h = self._chrome_heights()
        self.tab_bar_height = tab_h
        self.header_height = header_h
        # --- Tab Bar Drawing ---
        if tab_h:
            self.draw_tab_bar()
        elif self._vertical_tab_width() > 0:
            self.draw_vertical_tabs()

        # --- Breadcrumb ---
        if breadcrumb_h:
            self.draw_breadcrumb()

        mark_status = "[MARK]" if self.mark_pos else ""
        menu_lines = []

        if self.search_mode:
            self.menu_height = 2 # 検索UIの2行分を予約 (キーバインドヒントの代わり)
        else:
            current_line_text = ""
            
            displayed_ids = self.config.get("displayed_keybindings", [])
            
            for binding_id in displayed_ids:
                binding_info = DEFAULT_KEYBINDINGS.get(binding_id)
                if not binding_info: continue

                custom = self.config.get("keybindings", {}) or {}
                key_str = custom.get(binding_id) \
                    or binding_info["key"]
                label = binding_info["label"]
                item_str = f"{key_str} {label}  "
                if get_string_display_width(current_line_text) \
                        + get_string_display_width(item_str) > self.width:
                    menu_lines.append(current_line_text)
                    current_line_text = item_str
                else:
                    current_line_text += item_str
            if current_line_text:
                menu_lines.append(current_line_text)

            # 小さい端末ではフッターが画面を埋めないよう行数を制限する
            # (タブバー/ヘッダー/ブレッドクラム/編集/ステータスを残す)
            max_menu = max(0, self.height - 5)
            if len(menu_lines) > max_menu:
                menu_lines = menu_lines[:max_menu]
            self.menu_height = len(menu_lines)

            for i, line in enumerate(reversed(menu_lines)):
                y = self.height - 1 - i
                if y < 0:
                    break
                text = slice_to_width(line, self.width)
                pad = max(0, self.width - get_string_display_width(text))
                self.safe_addstr(y, 0, text + " " * pad,
                                 curses.color_pair(1))

        mod_char = " *" if self.modified else ""
        syntax_name = syntax_display_name(
            self.filename, self.current_syntax_rules)
        if hasattr(self, "_refresh_git_branch"):
            self._refresh_git_branch()

        focus_map = {'editor': 'EDT', 'explorer': 'EXP', 'terminal': 'TRM', 'full_screen_explorer': 'F-EXP'}
        focus_str = f"[{focus_map.get(self.active_pane, '---')}]"
        if self.active_pane == 'editor' and getattr(
                self, "split_enabled", False):
            side = 'L' if getattr(
                self, "split_active_pane", 0) == 0 else 'R'
            focus_str = f"[EDT {side}]"

        branch_info = f" ({self.git_branch})" if self.git_branch else ""
        header = f" {EDITOR_NAME} v{VERSION}{branch_info} | {self.filename or 'New Buffer'} {mod_char} | {syntax_name} | {focus_str} {mark_status}"
        header = slice_to_width(header, self.width)
        header += " " * max(
            0, self.width - get_string_display_width(header))
        if header_h:
            self.safe_addstr(tab_h, 0, header,
                             curses.color_pair(1) | curses.A_BOLD)
        self.status_height = 1

        status_y = self.height - self.menu_height - 1
        
        display_msg = self._current_status_message()

        # カーソル行の診断は、他のメッセージが無い間ステータス
        # バーに出す (行末表示が切れる長い行でも全文が読める)。
        if not display_msg and self.config.get(
                "show_diagnostics_inline", True):
            cursor_diags = diagnostics_by_line(
                getattr(self.current_tab, "diagnostics", []) or []
            ).get(self.cursor_y) or []
            if cursor_diags:
                extra = f" (+{len(cursor_diags) - 1} more)" \
                    if len(cursor_diags) > 1 else ""
                display_msg = "■ " + diagnostic_inline_text(
                    cursor_diags[0]) + extra

        pos_info = f" {self.cursor_y + 1}:{self.cursor_x + 1} "
        _tab = getattr(self, "current_tab", None)
        if getattr(_tab, "rect_anchor", None) is not None:
            _rows = abs(self.cursor_y - _tab.rect_anchor[0]) + 1
            pos_info = f" RECT:{_rows} " + pos_info
        elif getattr(_tab, "multi_cursors", None):
            pos_info = f" MC:{len(_tab.multi_cursors) + 1} " \
                + pos_info
        _lsp = getattr(self, "_lsp", None)
        if _lsp is not None and _lsp.enabled:
            from caffee_lsp import is_lsp_filename
            if is_lsp_filename(self.filename):
                pos_info = f" {_lsp.status_text_for(self.filename)} " \
                    + pos_info
        if self.config.get("show_diagnostics_inline", True):
            _diags = getattr(self.current_tab, "diagnostics", []) or []
            if _diags:
                _err = sum(1 for d in _diags
                           if (d.get("severity") or "") == "ERROR")
                _warn = sum(1 for d in _diags
                            if (d.get("severity") or "") == "WARN")
                _other = len(_diags) - _err - _warn
                _counts = " ".join(
                    part for part in (
                        f"E:{_err}" if _err else "",
                        f"W:{_warn}" if _warn else "",
                        f"I:{_other}" if _other else "") if part)
                pos_info = f" {_counts} " + pos_info
        _enc = getattr(self.current_tab, "encoding", "utf-8")
        if _enc != "utf-8" or getattr(self.current_tab, "bom", False):
            from caffee_encoding import encoding_label
            pos_info = f" {encoding_label(_enc, getattr(self.current_tab, 'bom', False))} " + pos_info
        if self.config.get("show_char_count", True):
            total_chars = count_characters(self.buffer.lines)
            if self.mark_pos:
                sel_chars = count_selection_characters(
                    self.buffer.lines, self.mark_pos, (self.cursor_y, self.cursor_x))
                pos_info = f" {sel_chars}/{total_chars} chars " + pos_info
            else:
                pos_info = f" {total_chars} chars " + pos_info
        
        vim_status_str = ""
        if self.vim_mode:
            vim_status_str = f" -- {self.vim_state.upper()} -- "

        # 現在の関数/クラス名。ブレッドクラムOFFでも見えるよう
        # ステータスバーにも出す (show_current_function で切替)。
        func_str = ""
        if self.config.get("show_current_function", True):
            try:
                symbol = self._get_current_symbol()
            except Exception:
                symbol = None
            if symbol:
                func_str = f" fn:{truncate_to_width(symbol, 24)} "

        status_y = max(0, min(status_y, self.height - 1)) \
            if self.height > 0 else 0
        # 長い確認/案内は位置情報より優先し、末尾 (y/n) 等を残す。
        # 関数名は最初に落とす。
        if get_string_display_width(display_msg) > max(
                0, self.width - get_string_display_width(pos_info)
                - get_string_display_width(func_str)
                - get_string_display_width(vim_status_str) - 1):
            func_str = ""
        if get_string_display_width(display_msg) > max(
                0, self.width - get_string_display_width(pos_info)
                - get_string_display_width(vim_status_str) - 1):
            pos_info = f" {self.cursor_y + 1}:{self.cursor_x + 1} "
        if get_string_display_width(display_msg) > max(
                0, self.width - get_string_display_width(pos_info)
                - get_string_display_width(vim_status_str) - 1):
            pos_info = ""
        pos_info = slice_to_width(pos_info, max(0, self.width))
        func_str = slice_to_width(
            func_str,
            max(0, self.width - get_string_display_width(pos_info)))
        vim_status_str = slice_to_width(
            vim_status_str,
            max(0, self.width - get_string_display_width(pos_info)
                - get_string_display_width(func_str)))
        max_msg_w = max(0, self.width
                        - get_string_display_width(pos_info)
                        - get_string_display_width(func_str)
                        - get_string_display_width(vim_status_str) - 1)
        display_msg = fit_status_message(display_msg, max_msg_w)

        if not (self.search_mode and self.height <= 4):
            self.safe_addstr(status_y, 0, " " * self.width,
                             curses.color_pair(2))
            self.safe_addstr(status_y, 0, display_msg,
                             curses.color_pair(2))
            right_status_x = self.width \
                - get_string_display_width(pos_info)
            if pos_info and right_status_x >= 0:
                self.safe_addstr(status_y, right_status_x, pos_info,
                                 curses.color_pair(1))
            func_x = right_status_x \
                - get_string_display_width(func_str)
            if func_str and func_x >= 0:
                self.safe_addstr(status_y, func_x, func_str,
                                 curses.color_pair(1))
            if vim_status_str:
                vim_x = func_x \
                    - get_string_display_width(vim_status_str)
                if vim_x >= 0:
                    self.safe_addstr(status_y, vim_x, vim_status_str,
                                     curses.color_pair(1))

        if self.search_mode:
            self.draw_search_ui()

    def _tab_labels(self):
        """水平/垂直タブ共通の表示文字列リスト。

        番号・ピン留め [P]・ファイル名・未保存 *・git 状態 ~ / +
        を含む。blame:// 等の仮想タブは接頭辞を残す (basename
        だけだと元ファイルのタブと見分けがつかない)。
        """
        labels = []
        for i, tab in enumerate(self.tabs):
            if tab.filename and "://" in tab.filename:
                scheme, _, rest = tab.filename.partition("://")
                name = f"{scheme}:{os.path.basename(rest) or rest}"
            elif tab.filename:
                name = os.path.basename(tab.filename)
            else:
                name = "untitled"
            mod = "*" if tab.modified else ""
            git_mod = ""
            if tab.git_status == 'M':
                git_mod = "~"
            elif tab.git_status == 'A':
                git_mod = "+"
            pin = "[P]" if getattr(tab, "pinned", False) else ""
            labels.append(f" {i+1}:{pin}{name}{mod}{git_mod} ")
        return labels

    def draw_tab_bar(self):
        """Draws the tab bar at the top of the screen.

        全角ファイル名は表示幅で配置し、アクティブタブが画面外に
        ならないよう横スクロールする。
        """
        if self.height <= 0 or self.width <= 0:
            return
        self.safe_addstr(0, 0, " " * self.width, curses.color_pair(10))
        labels = self._tab_labels()
        items, offset = layout_tab_bar(
            labels, self.width, self.active_tab_idx,
            getattr(self, "_tab_bar_offset", 0))
        self._tab_bar_offset = offset
        for i, x, text in items:
            pair = curses.color_pair(14) if i == self.active_tab_idx \
                else curses.color_pair(15)
            self.safe_addstr(0, x, text, pair)

    def draw_vertical_tabs(self):
        """左側にタブを縦に並べて描く (tab_layout: vertical)。

        編集領域とターミナルの左に列を取り、1タブ1行。
        アクティブタブが常に見えるよう縦スクロールし、長い名前は
        中央省略して未保存マーク等を残す。右端1列は区切り線。
        """
        width = self._vertical_tab_width()
        if width <= 0 or self.height <= 0:
            return
        top = sum(self._chrome_heights())
        bottom = self.height - self._bottom_reserved()
        height = bottom - top
        if height <= 0:
            return
        labels = self._tab_labels()
        indices, offset = layout_vertical_tabs(
            len(labels), height, self.active_tab_idx,
            getattr(self, "_vertical_tab_offset", 0))
        self._vertical_tab_offset = offset
        label_width = max(1, width - 1)
        for row in range(height):
            y = top + row
            idx = offset + row
            if idx < len(labels):
                pair = curses.color_pair(14) \
                    if idx == self.active_tab_idx \
                    else curses.color_pair(15)
                text = truncate_tab_label(labels[idx], label_width)
            else:
                pair = curses.color_pair(10)
                text = ""
            pad = max(0, label_width
                      - get_string_display_width(text))
            self.safe_addstr(y, 0, text + " " * pad, pair)
            self.safe_addstr(y, width - 1, "│", curses.color_pair(10))

    def draw_breadcrumb(self):
        """Draws the breadcrumb bar below the header"""
        if not self.config.get("show_breadcrumb", True):
            return

        tab_h, header_h, breadcrumb_h = self._chrome_heights()
        if not breadcrumb_h:
            return
        breadcrumb_y = tab_h + header_h

        path_str = self.filename or "untitled"
        if self.filename and "://" not in self.filename:
            # /home/user2 を ~/2 にしないよう境界を見て短縮する
            path_str = shorten_home_path(self.filename)

        path_parts = path_str.split(os.sep)
        breadcrumb_text = " › ".join(path_parts)

        symbol = self._get_current_symbol()
        if symbol:
            breadcrumb_text += f" › {symbol}"

        # 描画属性を新しいカラーペアに設定
        breadcrumb_attr = curses.color_pair(18)
        
        # 背景をクリアし、テキストを描画
        self.safe_addstr(breadcrumb_y, 0, " " * self.width, breadcrumb_attr)
        self.safe_addstr(breadcrumb_y, 0, f" {truncate_to_width(breadcrumb_text, self.width - 2)}", breadcrumb_attr)

    def _draw_minimap(self):
        """右端にバッファ全体の縮小表示を描く。

        エクスプローラー/ターミナルにフォーカス中も描く (編集領域の
        右に空白帯が残らないように)。全画面ペインでは
        _minimap_width() が 0 を返すので描かない。
        """
        width = self._minimap_width()
        if width < 2:
            return
        edit_y, edit_x, edit_h, edit_w = self.get_edit_rect()
        map_x = max(0, self.width - width)
        # 同じ長さの編集 (1文字置換等) でも古くならないよう
        # 行リストの version をキーにする
        _tw = self.config.get("tab_width", 4)
        _tw = _tw if isinstance(_tw, int) and _tw >= 1 else 4
        _mm_key = (getattr(self.buffer.lines, "version", 0),
                   len(self.buffer.lines), edit_h, width, _tw)
        # id() は解放後に再利用され得るため、行リスト自体への
        # 参照を保持して同一性で判定する (前のバッファが残らない)
        if getattr(self, "_minimap_cache_lines", None) is self.buffer.lines \
                and getattr(self, "_minimap_cache_key", None) == _mm_key:
            rows = list(self._minimap_cache_rows)
        else:
            rows = minimap_rows(self.buffer.lines, edit_h, width - 1,
                                tab_width=_tw)
            self._minimap_cache_lines = self.buffer.lines
            self._minimap_cache_key = _mm_key
            self._minimap_cache_rows = list(rows)
        if len(rows) < edit_h:
            rows = rows + [""] * (edit_h - len(rows))
        vis_start, vis_end = minimap_visible_range(
            len(self.buffer.lines), self.scroll_offset, edit_h, edit_h)
        for i in range(edit_h):
            y = edit_y + i
            in_view = vis_start <= i <= vis_end
            attr = curses.color_pair(3) | (curses.A_REVERSE if in_view else curses.A_DIM)
            self.safe_addstr(y, map_x,
                             slice_to_width("|" + rows[i].ljust(width - 1), width), attr)
