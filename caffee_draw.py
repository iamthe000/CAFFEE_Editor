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
    minimap_rows,
    minimap_visible_range,
)
from caffee_text import char_display_width, get_char_width, truncate_to_width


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

        linenum_width = max(4, len(str(len(self.buffer)))) + 1
        edit_y, edit_x, edit_h, edit_w = self.get_edit_rect()
        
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

        for i in range(edit_h):
            file_line_idx = self.scroll_offset + i
            draw_y = edit_y + i
            
            try:
                self.stdscr.addstr(draw_y, edit_x, " " * edit_w)
            except curses.error: pass
            
            if file_line_idx >= len(self.buffer):
                self.safe_addstr(draw_y, edit_x, "~", curses.color_pair(3))
            else:
                # --- 相対行数表示の処理 ---
                show_relative = self.config.get("show_relative_linenum", False)
                ln_str = ""
                if show_relative:
                    if file_line_idx == self.cursor_y:
                        # カーソル行は絶対行数を表示
                        ln_str = str(file_line_idx + 1).rjust(linenum_width - 1) + " "
                    else:
                        # それ以外は相対行数を表示
                        relative_num = abs(file_line_idx - self.cursor_y)
                        ln_str = str(relative_num).rjust(linenum_width - 1) + " "
                else:
                    # 通常の絶対行数表示
                    ln_str = str(file_line_idx + 1).rjust(linenum_width - 1) + " "
                
                self.safe_addstr(draw_y, edit_x, ln_str, curses.color_pair(3))
                
                line = self.buffer[file_line_idx]
                
                # --- 横スクロール対応: 表示領域に合わせて文字列をスライス ---
                max_content_width = edit_w - linenum_width
                
                # col_offsetに基づいて表示部分を切り出し
                display_line = line[self.col_offset : self.col_offset + max_content_width]
                
                # --- シンタックスハイライト (全体に対して計算し、表示時にシフト) ---
                line_attrs = [ATTR_NORMAL] * len(line)
                
                if is_diff_view:
                    if line.startswith('+'):
                        for j in range(len(line_attrs)): line_attrs[j] = ATTR_DIFF_ADD
                    elif line.startswith('-'):
                        for j in range(len(line_attrs)): line_attrs[j] = ATTR_DIFF_REMOVE
                elif is_csv_preview:
                    if file_line_idx == 1: # Header row
                        for j in range(len(line_attrs)): line_attrs[j] = ATTR_STRING
                
                if self.current_syntax_rules:
                    if "keywords" in self.current_syntax_rules:
                        for match in re.finditer(self.current_syntax_rules["keywords"], line):
                            for j in range(match.start(), match.end()):
                                if j < len(line_attrs): line_attrs[j] = ATTR_KEYWORD
                    if "numbers" in self.current_syntax_rules:
                        for match in re.finditer(self.current_syntax_rules["numbers"], line):
                             for j in range(match.start(), match.end()):
                                if j < len(line_attrs): line_attrs[j] = ATTR_NUMBER
                    if "strings" in self.current_syntax_rules:
                        for match in re.finditer(self.current_syntax_rules["strings"], line):
                            for j in range(match.start(), match.end()):
                                if j < len(line_attrs): line_attrs[j] = ATTR_STRING
                    if "comments" in self.current_syntax_rules:
                         for match in re.finditer(self.current_syntax_rules["comments"], line):
                            for j in range(match.start(), match.end()):
                                if j < len(line_attrs): line_attrs[j] = ATTR_COMMENT

                # --- 描画ループ ---
                base_x = edit_x + linenum_width
                current_screen_x = base_x

                tab_width = self.config.get("tab_width", 4)
                if not isinstance(tab_width, int) or tab_width < 1:
                    tab_width = 4
                # col_offset 時点の表示列 (タブストップ計算用)
                line_col = 0
                for _ch in line[:self.col_offset]:
                    line_col += char_display_width(_ch, line_col, tab_width)
                for cx, char in enumerate(display_line):
                    if current_screen_x >= edit_x + edit_w:
                        break

                    # 実際のバッファ上のインデックス
                    real_index = self.col_offset + cx
                    
                    attr = ATTR_NORMAL
                    if real_index < len(line_attrs):
                        attr = line_attrs[real_index]

                    # Apply search highlighting, but allow selection to override it
                    highlight_type = self._get_search_highlight_at(file_line_idx, real_index)
                    if highlight_type == 'active':
                        attr = curses.color_pair(21)
                    elif highlight_type == 'normal':
                        attr = curses.color_pair(20)
                    
                    if self.is_in_selection(file_line_idx, real_index):
                        attr = ATTR_SELECT

                    char_width = char_display_width(char, line_col, tab_width)

                    if current_screen_x + char_width > edit_x + edit_w:
                        break

                    if char == '\t':
                        self.safe_addstr(draw_y, current_screen_x, " " * char_width, attr)
                    elif char == '\u3000':
                        self.safe_addstr(draw_y, current_screen_x, "　", ATTR_ZENKAKU)
                    else:
                        self.safe_addstr(draw_y, current_screen_x, char, attr)

                    current_screen_x += char_width
                    line_col += char_width

        # --- Explorer & Terminal Draw ---
        if self.show_explorer:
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
        total = len(getattr(self, "search_results", []))
        active = getattr(self, "active_search_idx", -1)
        count_label = f"({active + 1 if active >= 0 else 0}/{total})"
        search_label = f"Search {toggles} {count_label}: "
        replace_label = "Replace: "

        # 検索ボックス
        self.safe_addstr(start_y, 0, " " * self.width, curses.color_pair(19))
        self.safe_addstr(start_y, 0, search_label, curses.color_pair(19))
        self.safe_addstr(start_y, len(search_label), self.search_query, curses.color_pair(19))
        if self.search_input_focused == "search":
            self.safe_addstr(start_y, len(search_label) + len(self.search_query), "_", curses.color_pair(19) | curses.A_BLINK)

        # 置換ボックス
        self.safe_addstr(start_y + 1, 0, " " * self.width, curses.color_pair(19))
        self.safe_addstr(start_y + 1, 0, replace_label, curses.color_pair(19))
        self.safe_addstr(start_y + 1, len(replace_label), self.replace_query, curses.color_pair(19))
        if self.search_input_focused == "replace":
            self.safe_addstr(start_y + 1, len(replace_label) + len(self.replace_query), "_", curses.color_pair(19) | curses.A_BLINK)

        # キー案内（右端、幅が足りる場合のみ）
        hint = "Enter:next ^P:prev ^R:regex ^S:case ^W:word ^A:all"
        if self.width > len(hint) + len(replace_label) + len(self.replace_query) + 2:
            self.safe_addstr(start_y + 1, self.width - len(hint), hint,
                             curses.color_pair(19))

    def draw_ui(self):
        # Plugin Manager Mode doesn't use standard UI
        if self.active_pane in ('plugin_manager', 'settings_manager'):
            return
            
        if self.active_pane == 'full_screen_explorer':
            # This pane now uses the explorer's own draw method which includes headers/footers
            return

        # --- Tab Bar Drawing ---
        self.draw_tab_bar()
        
        # --- Breadcrumb ---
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
                if len(current_line_text) + len(item_str) > self.width:
                    menu_lines.append(current_line_text)
                    current_line_text = item_str
                else:
                    current_line_text += item_str
            if current_line_text:
                menu_lines.append(current_line_text)

            self.menu_height = len(menu_lines)
            
            for i, line in enumerate(reversed(menu_lines)):
                y = self.height - 1 - i
                self.safe_addstr(y, 0, line.ljust(self.width), curses.color_pair(1))

        mod_char = " *" if self.modified else ""
        syntax_name = "Text"
        if self.current_syntax_rules:
            ext_list = self.current_syntax_rules.get("extensions", [])
            if ext_list: syntax_name = ext_list[0].upper().replace(".", "")

        focus_map = {'editor': 'EDT', 'explorer': 'EXP', 'terminal': 'TRM', 'full_screen_explorer': 'F-EXP'}
        focus_str = f"[{focus_map.get(self.active_pane, '---')}]"

        branch_info = f" ({self.git_branch})" if self.git_branch else ""
        header = f" {EDITOR_NAME} v{VERSION}{branch_info} | {self.filename or 'New Buffer'} {mod_char} | {syntax_name} | {focus_str} {mark_status}"
        header = header.ljust(self.width)
        self.safe_addstr(1, 0, header, curses.color_pair(1) | curses.A_BOLD)
        self.header_height = 1
        self.status_height = 1

        status_y = self.height - self.menu_height - 1
        
        now = datetime.datetime.now()
        display_msg = ""
        if self.status_message:
            if not self.status_expire_time or now <= self.status_expire_time:
                display_msg = self.status_message
            else:
                self.status_message = ""
                self.status_expire_time = None
        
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

        max_msg_len = self.width - len(pos_info) - len(vim_status_str) - 1
        if len(display_msg) > max_msg_len:
            display_msg = display_msg[:max_msg_len]
            
        self.safe_addstr(status_y, 0, " " * self.width, curses.color_pair(2))
        self.safe_addstr(status_y, 0, display_msg, curses.color_pair(2))
        
        # Draw vim status then position
        right_status_x = self.width - len(pos_info)
        self.safe_addstr(status_y, right_status_x, pos_info, curses.color_pair(1))
        
        if vim_status_str:
            right_status_x -= len(vim_status_str)
            self.safe_addstr(status_y, right_status_x, vim_status_str, curses.color_pair(1))

        if self.search_mode:
            self.draw_search_ui()

    def draw_tab_bar(self):
        """Draws the tab bar at the top of the screen"""
        self.safe_addstr(0, 0, " " * self.width, curses.color_pair(10))
        current_x = 0
        for i, tab in enumerate(self.tabs):
            name = os.path.basename(tab.filename) if tab.filename else "untitled"
            mod = "*" if tab.modified else ""

            git_mod = ""
            if tab.git_status == 'M': git_mod = "~"
            elif tab.git_status == 'A': git_mod = "+"

            pin = "[P]" if getattr(tab, "pinned", False) else ""
            display = f" {i+1}:{pin}{name}{mod}{git_mod} "
            
            pair = curses.color_pair(14) if i == self.active_tab_idx else curses.color_pair(15)
            self.safe_addstr(0, current_x, display, pair)
            current_x += len(display)
            if current_x >= self.width: break

    def draw_breadcrumb(self):
        """Draws the breadcrumb bar below the header"""
        if not self.config.get("show_breadcrumb", True):
            return

        breadcrumb_y = self.tab_bar_height + self.header_height

        path_str = self.filename or "untitled"
        
        # パスを読みやすくする
        home = os.path.expanduser("~")
        if self.filename and self.filename.startswith(home):
            path_str = os.path.join("~", os.path.relpath(self.filename, home))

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
        """右端にバッファ全体の縮小表示を描く。"""
        width = self._minimap_width()
        if width <= 0 or self.active_pane != 'editor':
            return
        edit_y, edit_x, edit_h, edit_w = self.get_edit_rect()
        map_x = self.width - width
        rows = minimap_rows(self.buffer.lines, edit_h, width - 1)
        vis_start, vis_end = minimap_visible_range(
            len(self.buffer.lines), self.scroll_offset, edit_h, edit_h)
        for i in range(edit_h):
            y = edit_y + i
            in_view = vis_start <= i <= vis_end
            attr = curses.color_pair(3) | (curses.A_REVERSE if in_view else curses.A_DIM)
            self.safe_addstr(y, map_x, "|" + rows[i].ljust(width - 1), attr)
