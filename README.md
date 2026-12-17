# CAFFEE

<img src="preview.png" width="600px">

A text editor that runs in the terminal. Written in Python, distributed on PyPI.

[![PyPI Version](https://img.shields.io/pypi/v/caffee.svg)](https://pypi.org/project/caffee/)
[![Python Version](https://img.shields.io/pypi/pyversions/caffee.svg)](https://pypi.org/project/caffee/)
[![License](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/caffee?period=total&units=INTERNATIONAL_SYSTEM&left_color=GRAY&right_color=GREEN&left_text=TotalDownloads)](https://pepy.tech/projects/caffee)

Total downloads on PyPI passed 20,000. Thanks to everyone who tried it.

[日本語](ja-README.md) | [Technical specs (JP)](TECHNICAL_ja.md) | [Plugin development (JP)](PLUGINS_ja.md) | [Nuitka guide](Nuitka_Step.md) | [PATH setup](Setup_PATH.md)

There's also an [official Japanese UI plugin](https://github.com/iamthe000/CAFFEE_Editor_Japanese_UI_plugin_Official.git) and a lighter version, [CAFFEETERIA](https://github.com/iamthe000/CAFFEETERIA).

## Install

Needs Python 3.8+ and a Unix-like terminal (Linux, macOS, the ChromeOS Linux shell). `curses` is part of the standard library, so there's nothing else to install.

```bash
pip install caffee
caffee            # start with the start screen
caffee file.py    # or open a file directly
```

To update: `pip install caffee --upgrade`. CAFFEE also checks PyPI once a day in the background and shows a notice in the status bar when a newer stable release is out; `:upgrade` then updates it via pip. If the check fails (e.g. you're offline) it says so in the status bar and retries in about an hour instead of waiting a full day. On PEP 668 systems where pip refuses to install into the system Python, `:upgrade` explains the pipx/venv alternatives. Set `check_updates` to `false` if you don't want this.

Startup is a bit slow because it's Python. If that bothers you, compiling with Nuitka helps a lot — see [Nuitka_Step.md](Nuitka_Step.md).

## What's in it

The basics are covered: tabs, syntax highlighting (Python, JS/TS, C/C++, Go, Rust, Java, Ruby, Swift, and more), undo/redo, system clipboard sync on Windows/macOS/Linux, and predictive text based on what's already in the buffer. Saving is atomic and keeps backups, so a crash mid-save shouldn't eat your file.

A few things worth knowing about:

- **File explorer and terminal** — `Ctrl+F` and `Ctrl+N` toggle them. `Esc` or `Shift+↑` takes you back to the editor. The explorer has sorting (directories stay first even in descending order), glob wildcard search (`*.py`; no wildcard means substring), `PgUp`/`PgDn`/`Home`/`End`, `Backspace`/`←`/`-` for the parent directory, automatic refresh when the directory changes, and a full-screen mode. Broken symlinks are shown and can be deleted with `d`.
- **Search** — `Ctrl+W` opens the search UI. All matches are highlighted with a `(current/total)` count; `Enter`/`Ctrl+N` and `Ctrl+P` move between matches, `↑`/`↓` recalls history including the regex/case/whole-word toggles it was recorded with (kept across sessions). Toggles inside the UI: `Ctrl+R` regex/literal, `Ctrl+S` case-sensitive, `Ctrl+W` whole-word. Whole-word also works for Japanese text and things like `C++` or `-foo`. Replacement supports `\1` backreferences; in regex mode `\n` in the replacement splits the line, in literal mode it stays as two characters. `Ctrl+A` replaces all after a confirmation that shows the count, the mode, and `'old' -> 'new'`. Search works in read-only tabs and Vim normal mode too (replacing doesn't, in read-only tabs). Patterns that would hang the editor, like `(a+)+$`, are cut off by a time limit instead of freezing everything. Matches are capped at 10,000 in the UI.
- **Project grep** — `:grep [-r] [-s] [-w] <query>` searches the current directory tree and jumps to the match you pick. Literal and case-insensitive by default. It uses ripgrep to find candidate lines when available and falls back to a Python scan; either way the final matching and file filtering are done with the Python pattern in path order, so both paths agree (regex dialects that could differ are scanned in Python from the start). Quote a flag-like query to search it literally: `:grep '-r'`. `.env*` files, binaries, hidden files, symlinks, `node_modules`, and files over 1MB are skipped. `.gitignore` is not respected. Results cap at 500 matches.
- **Snippets** — type a trigger word and press Tab (or use `:snippet`). `$1`/`$0` are tabstops, repeated tabstops are mirrored while you type, `$$` and `\$` give a literal `$`, and `${1|a,b|}` choices expand to the first option. There are 186 built-in triggers across 16 languages (listed below), and you can add your own in the `snippets` config. Comment snippets like `todo` adapt to each language's comment syntax.
- **Git** — the branch name and file status (`~` modified, `+` new) show in the UI, `Ctrl+D` shows a diff of the current file, and `:blame` opens per-line blame in a read-only tab.
- **Session restore** — the start screen offers `[^R] Restore Session` to reopen last time's tabs, cursor positions, and pinned tabs (`:restore` does the same from inside the editor). Restoring merges into your current tabs instead of replacing them, so unsaved work isn't thrown away. `session_restore` in the config: `true` (default, offer it on the start screen), `"auto"` (restore on startup when no file is given), `false` (don't save or restore).
- **Open a whole directory** — `:openall` opens every file in the current directory as a tab (`:openall <dir>` for another directory, `-r` to recurse). Hidden files, `.env*`, binaries, symlinks, and files over 1MB are skipped, as are `node_modules` and similar when recursing. Files already open aren't duplicated, and it asks first when there are more than 50. In the file explorer, `A` opens everything in the selected directory.
- **Tabs** — `:pin` pins a tab (it asks before closing), `:tabmove <position>`, `:moveleft`, and `:moveright` reorder them. Recent files are listed on the start screen and under `:recent`. `:ff` opens a file by fuzzy name search.
- **Editing extras** — `Alt+↑/↓` moves a line, `Alt+Shift+↑/↓` duplicates it. Brackets and quotes auto-close, the matching bracket is highlighted, and the status bar shows the character count (total, and selected when there's a selection). Autosave exists but is off by default (`autosave`, `autosave_interval`).
- **Minimap** — `:minimap` toggles an overview on the right edge. Off by default; the toggle is saved.
- **Vim mode** — optional modal editing (`vim_mode` in the config, or `:set vim_mode true`). Relative line numbers toggle with `Ctrl+U`.
- **Build & run** — `Ctrl+B` runs the current file using per-language templates (20+ languages).
- **Macros and plugins** — CAFFEINE, a small macro language (below), and Python plugins from `~/.caffee_setting/plugins/`.
- **AI commands** — `:gemini`, `:openai`, `:claude` send the buffer (or the selection) as context. Needs API keys, see Configuration.

The breadcrumb bar shows the file path and the function/class you're in. If you use a Nerd Font you get proper icons; there's a helper that offers to install one.

### Built-in snippet triggers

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

## Keybindings

| Key | Action |
|-----|--------|
| `Ctrl+O` | Save |
| `Ctrl+X` | Close tab / exit |
| `Ctrl+S` | New tab / start screen |
| `Ctrl+L` | Next tab |
| `Ctrl+Z` / `Ctrl+R` | Undo / redo |
| `Ctrl+K` | Cut (line or selection) |
| `Ctrl+C` / `Ctrl+V` | Copy / paste (system clipboard) |
| `Ctrl+Y` | Delete line |
| `Ctrl+/` | Toggle comment |
| `Alt+↑/↓` | Move line |
| `Alt+Shift+↑/↓` | Duplicate line |
| `Ctrl+W` | Search (inside the search UI: `Ctrl+W` whole-word, `Ctrl+R` regex, `Ctrl+S` case, `Ctrl+N`/`Ctrl+P` next/previous match, `Ctrl+A` replace all) |
| `Ctrl+G` | Go to line |
| `Ctrl+Q` / `Ctrl+E` | Start / end of line |
| `Ctrl+A` | Select all / clear selection |
| `Ctrl+6` | Set/unset mark |
| `Ctrl+F` | File explorer |
| `Ctrl+N` | Integrated terminal |
| `Esc` / `Shift+↑` | Back to the editor from a panel |
| `Ctrl+U` | Relative line numbers |
| `Ctrl+T` | Insert template |
| `Ctrl+B` | Build/run current file |
| `Ctrl+D` | Git diff of current file |
| `Ctrl+P` | Command mode (plugin manager on the start screen) |

## Command mode

`Ctrl+P`, type a command, Enter. Tab completes command names: with several candidates it fills in the common prefix and lists them in the status bar, and pressing Tab again cycles through them (Shift+Tab goes the other way). Arguments complete too where it makes sense — file paths for `open`/`saveas`/`macro`, snippet names, setting keys, template names.

| Command | Alias | What it does |
|---------|-------|--------------|
| `open <file>` | `o` | Open a file in a new tab |
| `save` | `w` | Save |
| `saveas <file>` | | Save under a new name |
| `copy` / `paste` | | System clipboard |
| `close` | `q` | Close the tab |
| `quit` | `qa` | Exit (asks about unsaved files) |
| `new` | | New empty tab |
| `set <key> <val>` | | Change a setting, e.g. `set tab_width 2` or `set colors.header_bg RED`. `set <key>` shows the current value |
| `reload` | | Reload setting.json |
| `find [query]` | | Search. Backslashes are kept (`find \d+`); quote queries with spaces |
| `replace [old [new]]` | | Open the replace UI. Omitting `<new>` clears the old replacement; `replace <old> ""` deletes |
| `replaceall <old> <new>` | | Replace all, with a confirmation. `<new>` is required (`""` deletes). No arguments = use the search UI state |
| `grep [-r] [-s] [-w] <query>` | | Search the directory tree, jump to a match |
| `snippet [name]` | | Expand a snippet (no name = list) |
| `pin` | | Pin/unpin the tab |
| `tabmove <position>` / `moveleft` / `moveright` | | Reorder tabs |
| `minimap` | | Toggle the minimap |
| `restore` | | Restore the previous session |
| `openall [-r] [directory]` | | Open every file in a directory as tabs |
| `recent` | | Pick from recent files |
| `ff [query]` | `fuzzy` | Fuzzy file open |
| `dup` / `moveup` / `movedown` | | Duplicate/move the current line |
| `blame` | | Git blame in a read-only tab |
| `diff` | | Git diff in a new tab |
| `upgrade` | | Update CAFFEE via pip |
| `undo` / `redo` | | |
| `goto <line>` | | Jump to a line |
| `next` / `prev` | `tabn` / `tabp` | Switch tabs |
| `expw <width>` | `explorer_width` | Explorer width |
| `termh <height>` | `terminal_height` | Terminal height |
| `delcomm` | | Remove all comments from the buffer |
| `template <lang>` | | Insert a language template |
| `macro <file>` | | Run a CAFFEINE macro |
| `csv` | | Table preview of a CSV buffer |
| `gemini` / `openai` / `claude <prompt>` | | Ask an AI, with the buffer as context |

## Configuration

Settings live in `~/.caffee_setting/setting.json`. Edit it directly, or use the settings manager on the start screen (`Ctrl+S`, then `[2] Choice setting`). Most things can also be changed on the fly with `:set`.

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
    "python": "def main():\n    print(\"Hello, world!\")\n\nif __name__ == \"__main__\":\n    main()",
    "javascript": "function main() {\n    console.log('Hello, world!');\n}\n\nmain();"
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

Options you'll most likely touch:

- `session_restore` — `true` (offer on the start screen), `"auto"`, or `false`; in the settings manager, Space cycles manual/auto/off
- `show_minimap` / `minimap_width` — minimap on/off and width (minimum 2)
- `snippets` — `{"common": {trigger: body}, "<language>": {...}}`; language entries win over common ones
- `vim_mode` — modal editing; `:set vim_mode true` applies immediately
- `autosave` / `autosave_interval` — off by default, interval in seconds
- `auto_close_brackets`, `enable_predictive_text`, `auto_indent` — the usual editing helpers
- `check_updates` — the PyPI check (daily on success; failures are reported and retried after about an hour)
- `keep_search_highlight` — leave match highlights up after closing search
- `explorer_show_details` — file size and date in the explorer
- `displayed_keybindings` — which keys show in the footer bar
- `colors` — UI colors; change one with `:set colors.header_bg RED` (the settings manager has no colors entry), then save with Settings `^O` or edit setting.json

Numeric values are clamped to sane ranges, so a typo won't break startup.

For the AI commands, put your keys in `~/.caffee_setting/ai_api.json`:

```json
{
  "gemini_api_key": "your_google_gemini_api_key",
  "openai_api_key": "your_openai_api_key",
  "claude_api_key": "your_anthropic_claude_api_key"
}
```

`:openai Explain this code` works, and so does running it with no argument and typing the prompt when asked. A selection, if you have one, is sent as context. Default models are `gemini-3.5-flash-lite`, `gpt-4o-mini`, and `claude-haiku-4-5-20251001`; override them with `gemini_model`, `openai_model`, `claude_model` in the same file.

## CAFFEINE macros

CAFFEINE is a small macro language for scripting editor actions. Macros are `.caffeine` files, run with `:macro <file>` (looked up in the current directory, then `~/.caffee_setting/macros/`).

| Syntax | Meaning |
|--------|---------|
| `# comment` | Ignored |
| `:command` | Run an editor command |
| `MOVE <y> <x>` | Move the cursor |
| `INSERT "text"` | Insert text at the cursor |
| `TYPE "text"` | Type it character by character |
| `WAIT <ms>` | Pause |
| `COMMAND "cmd"` | Same as `:command` |
| `SET <var> <expr>` | Set a variable |
| `IF <expr>` … `ELSE` … `ENDIF` | Conditional |
| `LOOP <count>` … `ENDLOOP` | Repeat |

Variables expand as `{name}`, including inside `:` commands.

```caffeine
SET i 1
LOOP 5
  INSERT "Line {i}\n"
  SET i i + 1
ENDLOOP

SET x 10
IF x > 5
  INSERT "x is greater than 5\n"
ELSE
  INSERT "x is 5 or less\n"
ENDIF
```

## Plugins

Drop Python scripts in `~/.caffee_setting/plugins/` and toggle them from the plugin manager (start screen, `Ctrl+P`). A plugin defines `init(editor)` and can bind keys, add syntax highlighting rules and build commands, manipulate buffers, and post status messages. Details in [PLUGINS_ja.md](PLUGINS_ja.md) (Japanese).

More docs, also in Japanese: [TECHNICAL_ja.md](TECHNICAL_ja.md) for architecture and the macro engine, [Nuitka_Step.md](Nuitka_Step.md) for compiling a standalone binary, [Setup_PATH.md](Setup_PATH.md) for PATH setup.

## Troubleshooting

- **Colors or glyphs look wrong** — check that your terminal does 256 colors and UTF-8. On iSH, CAFFEE tries to set a compatible `TERM` by itself.
- **Save/backup errors** — check permissions on `~/.caffee_setting/`.
- **Integrated terminal doesn't work** — it needs `pty` support, standard on Linux and macOS.

## Contributing

PRs are welcome. Please don't push to `main` directly — tags on `main` trigger the PyPI release. Branch off `develop` and open your PR against `develop`.

## License

GPLv3. See [LICENSE](LICENSE).
