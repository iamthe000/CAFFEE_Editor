"""Editor の描画メソッド群 (ミックスイン)。

caffee.py の Editor クラスから draw_* メソッドをそのまま移したもの。
self 経由で Editor の状態にアクセスするため、単体では使わない。
"""
import curses
import datetime
import os
import re

from caffee_constants import DEFAULT_KEYBINDINGS, EDITOR_NAME, VERSION
from caffee_features import (
    count_characters,
    count_selection_characters,
    layout_tab_bar,
    minimap_rows,
    minimap_visible_range,
    shorten_home_path,
    syntax_display_name,
)
from caffee_text import (
    char_display_width,
    cluster_display_width,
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

        edit_y, edit_x, edit_h, edit_w = self.get_edit_rect()
        linenum_width = max(4, len(str(len(self.buffer)))) + 1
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

        is_diff_view = self.current_syntax_rules and self.current_syntax_rules.get("language_name") == "diff"
        is_csv_preview = self.current_syntax_rules and self.current_syntax_rules.get("language_name") == "csv_preview"

        # フレーム単位で一度だけ計算するもの (行・文字ごとの再計算を避ける)
        syntax_patterns = []
        if self.current_syntax_rules:
            for key, attr in (("keywords", ATTR_KEYWORD), ("numbers", ATTR_NUMBER),
                              ("strings", ATTR_STRING), ("comments", ATTR_COMMENT)):
                pat = self.current_syntax_rules.get(key)
                if pat:
                    try:
                        syntax_patterns.append((re.compile(pat), attr))
                    except re.error:
                        pass
        sel_range = self.get_selection_range()
        # 検索ハイライトは表示中の行分だけ集める (全件走査しない)。
        # 古い結果は search_results プロパティ側で無効化済み。
        search_by_line = {}
        visible_start = self.scroll_offset
        visible_end = self.scroll_offset + edit_h
        for idx, (res_y, s0, e0) in enumerate(
                getattr(self, "search_results", []) or []):
            if res_y < visible_start:
                continue
            if res_y >= visible_end:
                break
            search_by_line.setdefault(res_y, []).append(
                (s0, e0, idx == self.active_search_idx))
        tab_width = self.config.get("tab_width", 4)
        if not isinstance(tab_width, int) or tab_width < 1:
            tab_width = 4
        show_relative = self.config.get("show_relative_linenum", False)
        col_offset = self.col_offset
        attr_search = curses.color_pair(20)
        attr_search_active = curses.color_pair(21)
        attr_linenum = curses.color_pair(3)

        for i in range(edit_h):
            file_line_idx = self.scroll_offset + i
            draw_y = edit_y + i

            try:
                self.stdscr.addstr(draw_y, edit_x, " " * edit_w)
            except curses.error: pass

            if file_line_idx >= len(self.buffer):
                self.safe_addstr(draw_y, edit_x, "~", attr_linenum)
            else:
                # --- 相対行数表示の処理 ---
                if show_relative and file_line_idx != self.cursor_y:
                    ln_str = str(abs(file_line_idx - self.cursor_y)).rjust(linenum_width - 1) + " "
                else:
                    ln_str = str(file_line_idx + 1).rjust(linenum_width - 1) + " "

                self.safe_addstr(draw_y, edit_x, ln_str, attr_linenum)

                line = self.buffer[file_line_idx]

                # --- 横スクロール対応: 表示領域に合わせて文字列をスライス ---
                max_content_width = edit_w - linenum_width
                display_line = line[col_offset : col_offset + max_content_width]

                # --- シンタックスハイライト (表示範囲分だけ属性を持つ) ---
                attr_len = min(len(line),
                               col_offset + max_content_width)
                line_attrs = [ATTR_NORMAL] * attr_len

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

                # 検索ハイライト・選択範囲をこの行の表示列分だけ反映
                for s0, e0, is_active in search_by_line.get(file_line_idx, ()):
                    hl = attr_search_active if is_active else attr_search
                    for j in range(max(s0, col_offset),
                                   min(e0, len(line_attrs))):
                        line_attrs[j] = hl
                if sel_range:
                    (sy, sx), (ey, ex) = sel_range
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
                    if run_text:
                        self.safe_addstr(draw_y, run_x, "".join(run_text), run_attr)
                        run_text.clear()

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
                        run_text.append(cluster)
                    current_screen_x += char_width
                    line_col += char_width
                    real_index += len(cluster)
                flush_run()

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

                key_str = binding_info["key"]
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
        
        pos_info = f" {self.cursor_y + 1}:{self.cursor_x + 1} "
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

        status_y = max(0, min(status_y, self.height - 1)) \
            if self.height > 0 else 0
        # 長い確認/案内は位置情報より優先し、末尾 (y/n) 等を残す
        if get_string_display_width(display_msg) > max(
                0, self.width - get_string_display_width(pos_info)
                - get_string_display_width(vim_status_str) - 1):
            pos_info = f" {self.cursor_y + 1}:{self.cursor_x + 1} "
        if get_string_display_width(display_msg) > max(
                0, self.width - get_string_display_width(pos_info)
                - get_string_display_width(vim_status_str) - 1):
            pos_info = ""
        pos_info = slice_to_width(pos_info, max(0, self.width))
        vim_status_str = slice_to_width(
            vim_status_str,
            max(0, self.width - get_string_display_width(pos_info)))
        max_msg_w = max(0, self.width
                        - get_string_display_width(pos_info)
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
            if vim_status_str:
                vim_x = right_status_x \
                    - get_string_display_width(vim_status_str)
                if vim_x >= 0:
                    self.safe_addstr(status_y, vim_x, vim_status_str,
                                     curses.color_pair(1))

        if self.search_mode:
            self.draw_search_ui()

    def draw_tab_bar(self):
        """Draws the tab bar at the top of the screen.

        全角ファイル名は表示幅で配置し、アクティブタブが画面外に
        ならないよう横スクロールする。
        """
        if self.height <= 0 or self.width <= 0:
            return
        self.safe_addstr(0, 0, " " * self.width, curses.color_pair(10))
        labels = []
        for i, tab in enumerate(self.tabs):
            if tab.filename and "://" in tab.filename:
                # blame://<path> 等の仮想タブは接頭辞を残して表示する
                # (basename だけだと元ファイルのタブと見分けがつかない)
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
        items, offset = layout_tab_bar(
            labels, self.width, self.active_tab_idx,
            getattr(self, "_tab_bar_offset", 0))
        self._tab_bar_offset = offset
        for i, x, text in items:
            pair = curses.color_pair(14) if i == self.active_tab_idx \
                else curses.color_pair(15)
            self.safe_addstr(0, x, text, pair)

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
        _mm_key = (getattr(self.buffer.lines, "version", 0),
                   len(self.buffer.lines), edit_h, width)
        # id() は解放後に再利用され得るため、行リスト自体への
        # 参照を保持して同一性で判定する (前のバッファが残らない)
        if getattr(self, "_minimap_cache_lines", None) is self.buffer.lines \
                and getattr(self, "_minimap_cache_key", None) == _mm_key:
            rows = list(self._minimap_cache_rows)
        else:
            rows = minimap_rows(self.buffer.lines, edit_h, width - 1)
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
