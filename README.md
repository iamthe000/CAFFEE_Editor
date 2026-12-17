<div align="center">

# ☕ CAFFEE Terminal Text Editor

<img src="preview.png" width="600px">

**A lightweight, modern, and extensible text editor that runs in your terminal.**

</div>

<div align="center">
 PyPI total downloads exceeded 20K! 🎉<br>
 PyPI total downloads exceeded 10K! 🎉<br>
 PyPI total downloads exceeded 5K! 🎉
    
[![PyPI Version](https://img.shields.io/pypi/v/caffee.svg)](https://pypi.org/project/caffee/)
[![Python Version](https://img.shields.io/pypi/pyversions/caffee.svg)](https://pypi.org/project/caffee/)
[![License](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
  []([![Downloads](https://img.shields.io/pypi/dm/caffee.svg)](https://pypi.org/project/caffee/))
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/caffee?period=total&units=INTERNATIONAL_SYSTEM&left_color=GRAY&right_color=GREEN&left_text=TotalDownloads)](https://pepy.tech/projects/caffee)

</div>

<div align="center">

<a href="ja-README.md">🇯🇵 日本語</a> | <a href="TECHNICAL_ja.md">Technical Specs (JP)</a> | <a href="PLUGINS_ja.md">Plugin Dev (JP)</a> | <a href="Nuitka_Step.md">Nuitka Guide</a> | <a href="Setup_PATH.md">PATH Setup</a>

</div>

<div align="center">

<a href="https://github.com/iamthe000/CAFFEE_Editor_Japanese_UI_plugin_Official.git">Official Japanese UI Plugin</a> | <a href="https://github.com/iamthe000/CAFFEETERIA">Light version(CAFFEETERIA)</a>

</div>

---

**CAFFEE** is a terminal text editor written in Python, designed for a simple, extensible, and efficient editing experience with modern IDE-like features.

## Table of Contents
- [💡 Features](#-features)
- [💻 Installation](#-installation)
- [⌨️ Keybindings](#️-keybindings)
- [🚀 Command Mode](#-command-mode)
- [⚙️ Configuration](#️-configuration)
- [🧩 Plugin System](#-plugin-system)
- [📜 Technical Documentation](#-technical-documentation)
- [🛠️ Troubleshooting](#️-troubleshooting)
- [🤝 Contributing](#-contributing)
- [📄 License](#-license)


---

## 💡 Features

### 🎨 **Modern UI & Navigation**
- **Multi-Tab Editing** - Handle multiple files simultaneously with a visual tab system (`Ctrl+S`, `Ctrl+L`, `Ctrl+X`).
- **Breadcrumb Bar** - Real-time display of file paths and code symbols (functions/classes) for better context.
- **Vim Mode** - Optional modal editing support for high-efficiency navigation and text manipulation.
- **Relative Line Numbers** (`Ctrl+U`) - Toggle relative line numbers to speed up navigation.
- **Nerd Font Integration** - High-quality icons with an automated font installation helper.
- **Smart Horizontal Scrolling** - Nano-style smooth scrolling for long lines.

### 🚀 **Productivity & Editing**
- **Interactive Search & Replace** (`Ctrl+W`) - VSCode-style interface for finding and replacing text, including "Replace All" (`Ctrl+A`).
- **System Clipboard Sync** - Seamless copy-paste synchronization across Windows, macOS, and Linux.
- **Predictive Text** - Intelligent auto-completion suggestions powered by buffer content.
- **Git Integration** - View branch names, file status markers (`~`: modified, `+`: new), and unified diffs (`Ctrl+D`).
- **Enhanced File Explorer** (`Ctrl+F`) - Browse and manage files with sorting, wildcard search, and full-screen mode.
- **Integrated Terminal** (`Ctrl+N`) - Execute shell commands directly from the editor.
- **CAFFEINE Macro Language** - Automate editor tasks with a dedicated, simple macro language.
- **Command Mode** (`Ctrl+P`) - Execute powerful commands like `:open`, `:saveas`, `:set`, and `:delcomm`.

### ⚙️ **Extensibility & Advanced Support**
- **Automated Build & Run** (`Ctrl+B`) - Optimized templates and build commands for 20+ programming languages.
- **Advanced Syntax Highlighting** - Support for Python, JS/TS, C/C++, Go, Rust, Java, Ruby, Swift, and more.
- **Plugin System** - Extend functionality with custom Python scripts.
- **Atomic File Saving** - Safe file operations with automatic backup creation.
- **Undo/Redo** - Comprehensive history management with configurable limits.
- **Session Restore** - The start screen offers `[^R] Restore Session` to reopen the tabs, cursor positions, and pinned state from your last session (`:restore` does the same from the editor). Restoring merges into your current tabs, so unsaved tabs are kept and already-open files are not duplicated. Until you restore or start working (open/edit a file), session saving is paused so the previous session is not overwritten. `session_restore`: `true` (default) saves the session and offers restore on the start screen, `"auto"` restores automatically on startup when no file is given (with a file argument, use `:restore`), `false` disables saving and restoring (also via `:set session_restore auto`).
- **Recent Files** - Shown on the start screen (number keys to open), or via the `:recent` command.
- **Line Duplicate/Move** - `Alt+Up/Down` moves a line, `Alt+Shift+Up/Down` duplicates it (`:dup` / `:moveup` / `:movedown` also work).
- **Character Count** - Total and selected character counts in the status bar.
- **Autosave** - Periodically saves modified tabs (`autosave` / `autosave_interval`, off by default).
- **Bracket Support** - Auto-closing brackets/quotes and matching-bracket highlighting.
- **Fuzzy File Open** - Open files by fuzzy name search with `:ff`.
- **Snippets** - Expand trigger words with Tab (or `:snippet`), with `$1`/`$0` tabstops. Repeated tabstops are mirrored (editing the `for` loop variable updates every occurrence), `$$` inserts a literal `$`, and hyphenated custom triggers (e.g. `my-snip`) work. Snippet expansion takes priority over predictive text on Tab, and triggers do not expand in the middle of a word. The common comment snippets (`todo`, etc.) use each language's comment syntax (`//`, `/* */`, `<!-- -->`, `--`, `#`). Customizable via the `snippets` config (`{"common": {"my-snip": "hello $0"}, "python": {...}}`). Built-in triggers by language:
  - **common**: `todo`, `fixme`, `note`, `hack`, `license`, `date`, `sep`
  - **python**: `def`, `class`, `ifmain`, `for`, `try`, `while`, `with`, `imp`, `from`, `print`, `lambda`, `listcomp`, `dictcomp`, `dataclass`, `property`, `if`, `elif`, `main`
  - **javascript**: `func`, `arrow`, `clog`, `for`, `forof`, `foreach`, `if`, `try`, `class`, `imp`, `exp`, `async`, `fetch`, `addevent`, `qs`, `qsa`, `promise`, `map`
  - **go**: `func`, `iferr`, `main`, `for`, `range`, `if`, `struct`, `interface`, `print`, `printf`, `method`, `goroutine`, `defer`, `switch`
  - **html**: `html5`, `div`, `span`, `a`, `img`, `ul`, `ol`, `li`, `table`, `form`, `input`, `button`, `script`, `link`, `section`, `p`
  - **css**: `flex`, `grid`, `media`, `keyframes`, `center`, `reset`, `var`, `root`, `hover`, `transition`, `shadow`, `radius`
  - **php**: `func`, `class`, `foreach`, `for`, `if`, `try`, `echo`, `vardump`, `method`, `array`, `pdo`, `php`
  - **lua**: `func`, `if`, `for`, `forpairs`, `foripairs`, `while`, `local`, `print`, `table`, `require`, `repeat`
  - **shell**: `shebang`, `if`, `for`, `while`, `case`, `func`, `echo`, `read`, `exists`, `dir`, `args`, `trap`
  - **c**: `main`, `for`, `if`, `printf`, `include`, `struct`, `func`, `while`, `switch`, `malloc`, `guard`
  - **cpp**: `main`, `for`, `forrange`, `if`, `cout`, `include`, `class`, `struct`, `func`, `vector`, `lambda`, `namespace`, `guard`
  - **java**: `main`, `class`, `method`, `for`, `foreach`, `if`, `try`, `sout`, `scanner`, `arraylist`
  - **rust**: `main`, `func`, `for`, `if`, `match`, `struct`, `impl`, `println`, `let`, `letmut`
  - **ruby**: `def`, `class`, `if`, `each`, `puts`, `require`, `begin`, `attr`
  - **markdown**: `link`, `img`, `code`, `table`, `h1`, `quote`, `task`, `bold`
  - **makefile**: `all`, `target`, `phony`, `var`, `clean`, `test`
- **Minimap** - Overview of the whole buffer on the right edge (`show_minimap`, toggle with `:minimap`; the toggle is saved to `setting.json`).
- **Tab Pinning/Reordering** - `:pin` to pin a tab (asks before closing), `:tabmove <position>` / `:moveleft` / `:moveright` to reorder.
- **Regex Search** - Toggle regex/literal in the search UI with `Ctrl+R`; replacements support `\1` backreferences. In regex mode, `\n` in the replacement inserts a line break (splitting the line) and `\t` a tab; in literal mode `\n` stays as two literal characters. Whole-word search (`Ctrl+W` in the UI) also works for Japanese text (e.g. `猫` in `私は猫が好き`) and symbol-edged words (e.g. `C++`, `-foo`). Catastrophic patterns such as `(a+)+$` are cut off by a time limit and reported as partial results instead of freezing the editor; matches are capped at 10,000 in the UI.
- **Search Highlight & Count** - All matches are highlighted (current match in a different color) with a `(current/total)` count in the search UI. While the search UI is open, `Enter`/`Ctrl+N` jumps to the next match and `Ctrl+P` to the previous (wraps around); global shortcuts such as `Ctrl+F`/`Ctrl+L` do not leak through. Live search is anchored at the cursor position where search was opened, and reopening search re-runs it against the current buffer. Editing the buffer invalidates stale highlights. `↑`/`↓` recalls search history (kept across sessions; leading/trailing spaces are preserved, invalid regexes are not recorded). Closing search clears the highlight unless `keep_search_highlight` is set. Search also opens in read-only tabs and Vim normal mode (replacement stays disabled in read-only tabs).
- **Search Toggles** - In the search UI: `Ctrl+R` regex/literal, `Ctrl+S` case-sensitive, `Ctrl+W` whole-word. Replacing one by one is `Enter` in the replace field and advances past the replacement (so `foo` -> `foofoo` does not loop on the same spot); `Ctrl+A` replaces all after a confirmation showing the match count (`:replaceall <old> <new>` also works). Replacement re-searches immediately beforehand and verifies the match span, so stale results cannot corrupt the buffer; an invalid backreference changes nothing and does not mark the buffer modified.
- **Project Grep** - `:grep [-r] [-s] [-w] <query>` searches the current directory tree and jumps to the chosen match. Literal and case-insensitive by default; `-r` regex, `-s` case-sensitive, `-w` whole-word. Uses ripgrep for candidate lines when available, otherwise a Python scan; both paths apply the same rules and Python-pattern verification, so results (counted per match, columns in characters) agree. Python-specific regex features (lookahead, backreferences) automatically use the Python scan. `.env*` files, binaries, hidden files/directories, symlinks, `node_modules` and similar, and files over 1MB are excluded; `.gitignore` is not respected by either path. Results are capped at 500 matches. Grep does not disturb the current tab's search state.
- **Git Blame** - `:blame` shows per-line last change (hash, author, date) in a read-only tab.
- **Update Check** - On startup, checks PyPI in the background (at most once a day) and shows a status-bar notice when a newer stable release is available; run `:upgrade` (Ctrl+P) to update via pip. Silent when offline; disable with the `check_updates` config.

---

## 💻 Installation

### Requirements
- **Python 3.8+**
- Unix-like terminal (Linux, macOS, ChromeOS Linux shell)
- `curses` library (usually included with Python)

### Quick Start
```bash
# Install from PyPI
pip install caffee

# Run the editor
caffee

# Or open a specific file
caffee /path/to/file.py
```

### Upgrade
```bash
pip install caffee --upgrade
```

### Optional: Speed Up with Nuitka
For significantly faster startup, compile with Nuitka. See the [Nuitka Compilation Guide](Nuitka_Step.md) for detailed instructions.

---

## ⌨️ Keybindings

### File Operations
| Key | Action |
|-----|--------|
| `Ctrl+O` | Save current file |
| `Ctrl+X` | Close current tab / Exit |
| `Ctrl+S` | New tab / Start screen |
| `Ctrl+L` | Switch to next tab |

### Editing
| Key | Action |
|-----|--------|
| `Ctrl+Z` | Undo |
| `Ctrl+R` | Redo |
| `Ctrl+K` | Cut (line or selection) |
| `Ctrl+V` | Paste (System Clipboard Sync) |
| `Ctrl+C` | Copy selection |
| `Ctrl+U` | Toggle relative line numbers |
| `Ctrl+Y` | Delete current line |
| `Ctrl+/` | Toggle comment |

### Navigation & Search
| Key | Action |
|-----|--------|
| `Ctrl+W` | Search (with regex support; also in read-only tabs / Vim normal mode. In the search UI, `Ctrl+W` toggles whole-word, `Ctrl+N`/`Ctrl+P` jump to next/previous match) |
| `Ctrl+G` | Go to line number |
| `Ctrl+Q` | Move to beginning of line |
| `Ctrl+E` | Move to end of line |
| `Ctrl+A` | Select all / Clear selection |
| `Ctrl+6` | Set/Unset mark (selection start) |

### Panels & Tools
| Key | Action |
|-----|--------|
| `Ctrl+F` | Toggle file explorer |
| `Ctrl+N` | Toggle integrated terminal |
| `Ctrl+U` | Toggle relative line numbers |
| `Ctrl+T` | Insert template |
| `Ctrl+B` | Build/Run current file |
| `Ctrl+D` | Show Git diff for the current file |
| `Ctrl+P` | Enter Command Mode (or Open Plugin Manager on Start Screen) |
| `Esc` / `Shift+↑` | Return to editor from panels (file explorer / terminal) |

---

## 🚀 Command Mode
Press `Ctrl+P` to enter Command Mode, then type a command and press Enter.

| Command | Alias | Description |
|---------|-------|-------------|
| `open <file>`| `o <file>` | Open a file in a new tab. |
| `save` | `w` | Save the current file. |
| `saveas <file>` | | Save the current file with a new name. |
| `copy` | | Copy the selected range to the system clipboard. |
| `paste` | | Paste content from the system clipboard. |
| `close` | `q` | Close the current tab. |
| `quit` | `qa` | Exit the editor (prompts for unsaved files). |
| `new` | | Create a new empty tab. |
| `set <key> <val>` | | Change a setting (e.g., `set tab_width 2`, `set vim_mode true`, `set session_restore auto`). `set <key>` shows the current value. |
| `snippet [name]` | | Expand a snippet (list if no name). |
| `minimap` | | Toggle the minimap (saved to `setting.json`). |
| `restore` | | Restore the previous session, merging into current tabs. |
| `undo` | | Undo the last action. |
| `redo` | | Redo the last undone action. |
| `goto <line>` | | Jump to the specified line number. |
| `next` | `tabn` | Switch to the next tab. |
| `prev` | `tabp` | Switch to the previous tab. |
| `find [query]` | | Search for the specified query. Backslashes are preserved (`find \d+`); quote queries with spaces (`find "foo bar"`). Extra arguments are an error. |
| `replace [old [new]]` | | Open the replace UI for `<old>` / `<new>`. Omitting `<new>` clears the previous replacement text; use `replace <old> ""` to delete. |
| `grep [-r] [-s] [-w] <query>` | | Search the directory tree and jump to a match (literal/case-insensitive by default; backslashes preserved, e.g. `grep -r \d+`). |
| `replaceall <old> <new>` | | Replace all matches after a confirmation. `<new>` is required (`replaceall <old> ""` deletes); with no arguments, uses the current search UI state. |
| `expw <width>` | `explorer_width` | Set the file explorer width. |
| `termh <height>` | `terminal_height` | Set the integrated terminal height. |
| `diff` | | Show a Git diff of the current file in a new tab. |
| `delcomm` | | Remove all comments from the current buffer. |
| `template <lang>` | | Insert a template for the specified language. |
| `macro <file>` | | Execute a CAFFEINE macro file. |
| `csv` | | Show a formatted table preview of the current CSV buffer. |
| `gemini <prompt>` | | Ask Google's Gemini AI a question using the buffer as context. |
| `openai <prompt>` | | Ask OpenAI's ChatGPT a question using the buffer as context. |
| `claude <prompt>` | | Ask Anthropic's Claude AI a question using the buffer as context. |

---

## ⚙️ Configuration

User settings are stored in `~/.caffee_setting/setting.json`. You can edit this file directly or use the interactive settings manager from the start screen (`Ctrl+S` -> `[2] Choice setting`).

### Example Configuration

```json
{
  "tab_width": 4,
  "history_limit": 50,
  "use_soft_tabs": true,
  "auto_indent": true,
  "backup_count": 5,
  "enable_predictive_text": true,
  "session_restore": true,
  "show_minimap": false,
  "snippets": {
    "common": {"my-snip": "hello $0"},
    "python": {"def": "def ${1:name}(${2:args}):\n    $0"}
  },
  
  "templates": {
    "python": "def main():\\n    print(\"Hello, world!\")\\n\\nif __name__ == \"__main__\":\\n    main()",
    "javascript": "function main() {\\n    console.log('Hello, world!');\\n}\\n\\nmain();"
  },

  "start_screen_mode": true,
  "show_explorer_default": true,
  "explorer_show_details": true,
  
  "colors": {
    "header_text": "BLACK",
    "header_bg": "WHITE",
    "keyword": "YELLOW",
    "string": "GREEN",
    "comment": "MAGENTA",
    "number": "BLUE",
    "diff_add": "GREEN",
    "diff_remove": "RED"
  }
}
```

### Key Configuration Options
- **`auto_indent`**: Enable/disable automatic indentation.
- **`enable_predictive_text`**: Enable/disable auto-completion suggestions.
- **`session_restore`**: `true` (offer restore on the start screen), `"auto"` (restore on startup), or `false` (no saving/restoring).
- **`show_minimap` / `minimap_width`**: Minimap visibility (toggled with `:minimap`, saved) and width (minimum 2).
- **`snippets`**: Custom snippets as `{"common": {trigger: body}, "<language>": {...}}`; language entries override common ones.
- **`vim_mode`**: Modal editing; `:set vim_mode true` applies immediately. Numeric settings are clamped to safe ranges.
- **`explorer_show_details`**: Show file size and modification date in the explorer.
- **`displayed_keybindings`**: Customize which keybindings appear in the footer bar.
- **`colors`**: Comprehensive color customization for all UI elements.

### AI Configuration
To use the AI commands (`:gemini`, `:openai`, `:claude`), you must configure your API keys. Create a file named `~/.caffee_setting/ai_api.json` with the following format:

```json
{
  "gemini_api_key": "your_google_gemini_api_key",
  "openai_api_key": "your_openai_api_key",
  "claude_api_key": "your_anthropic_claude_api_key"
}
```

You can pass the prompt directly, for example `:openai Explain this code`, or run the command without arguments and enter the prompt when asked. If text is selected, the selection is sent as context.

The default models are `gemini-3.5-flash-lite`, `gpt-4o-mini`, and `claude-haiku-4-5-20251001`. You can override them by adding `gemini_model`, `openai_model`, and/or `claude_model` to the same JSON file.

---

## ☕ CAFFEINE Macro Language
CAFFEINE is a simple macro language designed specifically for CAFFEE. Macros allow you to automate repetitive tasks by defining a sequence of editor actions.

### Macro Syntax
Macros are stored in `.caffeine` files. Each line can be a command, a cursor movement, or text insertion.

| Command | Description |
|---------|-------------|
| `# comment` | Lines starting with `#` are ignored. |
| `:command` | Execute any CAFFEE editor command. |
| `MOVE <y> <x>` | Move the cursor to the specified row and column. |
| `INSERT "text"` | Insert the specified text at the cursor position. |
| `TYPE "text"` | Simulate typing text character by character. |
| `WAIT <ms>` | Pause execution for the specified number of milliseconds. |
| `COMMAND "cmd"` | Alias for executing an editor command. |
| `SET <var> <expr>` | Set a variable to the result of an expression. |
| `IF <expr>` | Conditional block. Starts with `IF`, ends with `ENDIF`. |
| `ELSE` | Optional block within an `IF` statement. |
| `LOOP <count>` | Repeat a block of commands for the specified number of times. |
| `ENDLOOP` | End of a `LOOP` block. |

### Variable Substitution
You can use variables in your macro commands using the `{var_name}` syntax. For example, `INSERT "Iteration {i}"` will insert the current value of variable `i`. Variables are also automatically substituted in editor commands (lines starting with `:`).

### Advanced Macro Example
```caffeine
# Simple loop with variables and arithmetic
SET i 1
LOOP 5
  INSERT "Line {i}\n"
  SET i i + 1
ENDLOOP

# Conditional logic
SET x 10
IF x > 5
  INSERT "x is greater than 5\n"
ELSE
  INSERT "x is 5 or less\n"
ENDIF
```

### Usage
To run a macro, use the `:macro <filename>` command in Command Mode (`Ctrl+P`). CAFFEE will look for the file in the current directory or in `~/.caffee_setting/macros/`.

---

## 📜 Technical Documentation

For more in-depth technical information and extension guides, please refer to the following documents (currently in Japanese):

- [**Technical Specifications (TECHNICAL_ja.md)**](TECHNICAL_ja.md) - Details on architecture, rendering pipeline, and macro engine.
- [**Plugin Development Guide (PLUGINS_ja.md)**](PLUGINS_ja.md) - Instructions for creating plugins and API reference.
- [**Nuitka Compilation Guide**](Nuitka_Step.md) - Procedures for standalone binary creation and startup acceleration.

---

## 🧩 Plugin System
Extend CAFFEE's functionality with custom Python scripts placed in `~/.caffee_setting/plugins/`. Use the interactive Plugin Manager (Start Screen -> `Ctrl+P`) to enable or disable plugins.

### Plugin API
Plugins can access the editor's state and functions via an `init(editor)` entry point, allowing you to:
- Bind custom key combinations.
- Register new syntax highlighting rules.
- Add new build commands.
- Manipulate buffers and the cursor.
- Display custom messages in the status bar.

---

## 🛠️ Troubleshooting

- **Display Issues**: If colors or special characters don't render correctly, ensure your terminal supports 256 colors and UTF-8. For environments like iSH, CAFFEE attempts to set a compatible `TERM` variable automatically.
- **File Access**: If you encounter errors saving files or creating backups, check the permissions for `~/.caffee_setting/`.
- **Terminal Not Working**: The integrated terminal requires `pty` support (standard on Linux and macOS).

---

## 🤝 Contributing / Branching Strategy
Contributions are always welcome! To ensure the stability of the editor and prevent accidental deployments to PyPI, this project uses a standard branching model. 

Please do **not** push directly to the `main` branch.

* **`main`**: The stable, release-ready branch. (Tags created here trigger automatic PyPI deployment).
* **`develop`**: The main development and integration branch. All new features and bug fixes should be merged here first for testing.

**How to contribute:**
1. Fork the repository.
2. Create a new feature branch branching off from **`develop`** (e.g., `feature/add-new-theme` or `fix/typo`).
3. Make your changes and commit them.
4. Push your branch to your forked repository.
5. Submit a Pull Request (PR) targeting the **`develop`** branch of this original repository.

---

## 📄 License
This project is licensed under the GNU General Public License v3. See the [LICENSE](LICENSE) file for details.

---

*Made with ☕ and Python.*
