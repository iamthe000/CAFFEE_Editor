# CAFFEE

<img src="preview.png" width="600px">

A text editor that runs in the terminal. Written in Python, distributed on PyPI.

[![PyPI Version](https://img.shields.io/pypi/v/caffee.svg)](https://pypi.org/project/caffee/)
[![Python Version](https://img.shields.io/pypi/pyversions/caffee.svg)](https://pypi.org/project/caffee/)
[![License](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/caffee?period=total&units=INTERNATIONAL_SYSTEM&left_color=GRAY&right_color=GREEN&left_text=TotalDownloads)](https://pepy.tech/projects/caffee)

Total downloads on PyPI passed 30,000. Thanks to everyone who tried it.

[日本語](ja-README.md) | [Technical specs (JP)](TECHNICAL_ja.md) | [Plugin development (JP)](PLUGINS_ja.md) | [Nuitka guide](Nuitka_Step.md) | [PATH setup](Setup_PATH.md)

There's also an [official Japanese UI plugin](https://github.com/iamthe000/CAFFEE_Editor_Japanese_UI_plugin_Official.git) and a lighter version, [CAFFEETERIA](https://github.com/iamthe000/CAFFEETERIA).

## Install

Needs Python 3.10+. On Linux, macOS, and the ChromeOS Linux shell, `curses` is part of the standard library, so there's nothing else to install. Native Windows works too: Windows Python doesn't ship `curses`, so pip pulls in `windows-curses` automatically (the integrated terminal needs a Unix pty and isn't available there — use WSL if you want that).

pipx is the recommended way: no venv to activate, `caffee` just works from anywhere. `pip install caffee` also works if you want it inside an existing environment.

```bash
pipx install caffee
caffee            # start with the start screen
caffee file.py    # or open a file directly
```

To update: `pipx upgrade caffee` (or `pip install caffee --upgrade` / `uv tool upgrade caffee` if you installed it that way). CAFFEE also checks PyPI in the background at startup and shows a notice in the status bar when a newer stable release is out; `:upgrade` then updates it via pip. The check only runs at startup: after a successful check it won't check again for 24 hours, and if the check fails (e.g. you're offline) it says so in the status bar and retries on a later startup, after about an hour, instead of waiting a full day. Leaving CAFFEE open for days doesn't trigger a new check — restart it. On PEP 668 systems where pip refuses to install into the system Python, and on pipx/uv installs, `:upgrade` explains the alternative instead of running pip. In the standalone binary, the notice tells you to download the new binary. Set `check_updates` to `false` if you don't want this.

If you copy the files by hand instead of using pipx/pip, put all the `caffee_*.py` modules next to `caffee.py` — it imports them at startup, so `caffee.py` alone won't run. On native Windows, hand-copying also needs `pip install windows-curses` first.

Startup is a bit slow because it's Python. If that bothers you, compiling with Nuitka helps a lot — see [Nuitka_Step.md](Nuitka_Step.md).

## What's in it

The basics are covered: tabs, syntax highlighting (Python, JS/TS, C/C++, Go, Rust, Java, Ruby, Swift, and more), undo/redo, system clipboard sync on Windows/macOS/Linux, and predictive text based on what's already in the buffer. Saving is atomic and keeps backups, so a crash mid-save shouldn't eat your file.

A few things worth knowing about:

- **File explorer and terminal** — `Ctrl+F` and `Ctrl+N` toggle the side explorer and the terminal. From either, `Esc` or `Shift+↑` takes you back to the editor. The full-screen explorer is separate: press `Ctrl+F` on the start screen (shown at launch with no file, or after `Ctrl+S` opens a new tab, as long as `show_splash`/`start_screen_mode` are on — both are by default). In the editor `Ctrl+F` only toggles the side explorer. From full-screen, `Esc`/`Shift+↑` returns to the editor, `Enter` opens the selected file, and `Ctrl+F` switches to the side explorer. Explorer keys: `s` sort field (name/mtime/size), `o` sort order (directories stay first even in descending order), `h` hidden files, `/` glob wildcard search (`*.py`; no wildcard means substring), `a` create (a trailing `/` makes a directory), `d` delete, `r` rename, `i` details, `A` open-all (below), `PgUp`/`PgDn`/`Home`/`End`, and `Backspace`/`←`/`-` for the parent directory. It also refreshes automatically when the directory changes. Broken symlinks are shown and can be deleted with `d`.
- **Search** — `Ctrl+W` opens the search UI. All matches are highlighted with a `(current/total)` count; `Enter`/`Ctrl+N` and `Ctrl+P` move between matches, `↑`/`↓` recalls history including the regex/case/whole-word toggles it was recorded with (kept across sessions). Toggles inside the UI: `Ctrl+R` regex/literal, `Ctrl+S` case-sensitive, `Ctrl+W` whole-word. Whole-word also works for Japanese text and things like `C++` or `-foo`. Replacement supports `\1` backreferences; in regex mode `\n` in the replacement splits the line, in literal mode it stays as two characters. `Ctrl+A` replaces all after a confirmation that shows the count, the mode, and `'old' -> 'new'`. Search works in read-only tabs and Vim normal mode too (replacing doesn't, in read-only tabs). Patterns that would hang the editor, like `(a+)+$`, are cut off by a time limit instead of freezing everything. Matches are capped at 10,000 in the UI.
- **Project grep** — `:grep [-r] [-s] [-w] <query>` searches the current directory tree and jumps to the match you pick. Literal and case-insensitive by default. It uses ripgrep to find candidate lines when available and falls back to a Python scan; either way the final matching and file filtering are done with the Python pattern in path order, so both paths agree (regex dialects that could differ are scanned in Python from the start). Long forms `--regex`/`--case-sensitive`/`--whole-word` work too, and short flags combine (`-rsw`). Quote a flag-like query to search it literally: `:grep '-r'`. `.env*` files, binaries, hidden files, symlinks, `node_modules`, and files over 1MB are skipped. `.gitignore` is respected by default (`respect_gitignore`). Results cap at 500 matches.
- **Snippets** — type a trigger word and press Tab (or use `:snippet`). `$1`/`$0` are tabstops, repeated tabstops are mirrored while you type, `$$` and `\$` give a literal `$`, and `${1|a,b|}` choices expand to the first option; nested defaults like `${1:${2:x}}` flatten to the inner default. Variables (`$TM_FILENAME`) and transforms (`${1/regex/format/}`) are not supported and are left as literal text. There are 186 built-in triggers in total: 15 languages plus a `common` set (listed below), and you can add your own in the `snippets` config. Set `snippet_tab_expand` to `false` if Tab should not expand them. Comment snippets like `todo` adapt to each language's comment syntax.
- **Git** — the branch name and file status (`~` modified, `+` new) show in the UI, `Ctrl+D` shows a diff of the current file, and `:blame` opens per-line blame in a read-only tab (shown as `blame:<file>` in the tab bar, so it doesn't look like the file itself; diff/CSV/AI tabs get `diff:`/`csv:`/`ai:` prefixes the same way).
- **Session restore** — the start screen offers `[^R] Restore Session` to reopen last time's tabs, cursor positions, and pinned tabs (`:restore` does the same from inside the editor). Restoring merges into your current tabs instead of replacing them, so unsaved work isn't thrown away. `session_restore` in the config: `true` (default, offer it on the start screen), `"auto"` (restore on startup when no file is given), `false` (don't save or restore).
- **Open a whole directory** — `:openall` opens every file in the current directory as a tab (`:openall <dir>` for another directory, `-r` to recurse). Hidden files, `.env*`, binaries, symlinks, and files over 1MB are skipped, as are `node_modules` and similar when recursing. Files already open aren't duplicated, and it asks first when there are more than 50 (hard limit 500 files / 32MB total, refused beyond that). `--recursive` is the long form of `-r`. In the file explorer (side or full-screen), `A` is the non-recursive version: with a directory selected it opens that directory, and with a file selected it opens the files currently shown (only the filtered ones while a search filter is active). `..`, hidden/excluded directories such as `.git`, and symlinked directories are refused. If anything opened, focus moves to the editor; if nothing did or you cancel, you stay in the explorer.
- **Tabs** — `:pin` pins a tab (it asks before closing), `:tabmove <position>`, `:moveleft`, and `:moveright` reorder them. Recent files are listed on the start screen and under `:recent`. `:ff` opens a file by fuzzy name search. Tabs normally sit in a bar at the top; `:tablayout vertical` moves them to a column on the left instead (the choice is saved, `:tablayout` alone toggles). The column is `vertical_tab_width` wide (default 20, config range 8–40, capped at a third of the terminal width); on a terminal too narrow to keep 20 columns of editing space it falls back to the top bar. Number, `[P]` pin mark, unsaved `*`, and git `~`/`+` show the same as in the top bar, and the list scrolls so the active tab stays visible.
- **Editing extras** — `Alt+↑/↓` moves a line, `Alt+Shift+↑/↓` duplicates it. Brackets and quotes auto-close, the matching bracket is highlighted, and the status bar shows the character count (total, and selected when there's a selection). Multi-cursor: `Ctrl+Alt+↑/↓` adds a cursor above/below, `Alt+N` selects the word at the cursor and then adds the next occurrence of it each press (`Ctrl+D` stays git diff), and `Alt+R` starts rectangular selection (arrow keys extend the rectangle; typing replaces the rectangle on every row, padding short lines with spaces). Typing, Backspace/Delete, Enter, arrows/Home/End, Shift+arrows, and copy/cut/paste act on all cursors at once and undo as one step; pasting text whose line count matches the cursor count distributes one line per cursor (so a rectangular copy pastes back row by row). The status bar shows `MC:<count>` (or `RECT:<rows>`), and `Esc` returns to a single cursor. There is no mouse support: CAFFEE doesn't capture the mouse, so terminal text selection keeps working. Autosave exists but is off by default (`autosave`, `autosave_interval`).
- **Split view** — `:vsplit` (or `:split`) splits the editor into left and right panes, each showing its own tab; the active pane is marked `●` in its title bar and `[EDT L]`/`[EDT R]` in the header. With no argument the right pane shows the next tab (or the same buffer when there's only one tab); `:vsplit 2` shows tab 2, and `:vsplit file.py` opens that file in the other pane (paths with spaces work; a file named just `2` needs `./2`). Already split? `:vsplit` again switches panes, and `:vsplit <tab|file>` loads it into the other pane. `Ctrl+\`, `Alt+|`, `F6`, or `:pane [left|right]` moves focus; `:splitclose` closes the active pane and `:only` keeps only it (tabs themselves stay open — `Ctrl+X`/`:close` still closes the tab). The same buffer can sit in both panes with independent cursors and scrolling. Tab switching, opening files, search, and saving act on the active pane. The explorer shrinks to keep both panes at least 20 columns; on a terminal too narrow for that the split hides (state kept) and comes back when there's room. Split state isn't saved in the session.
- **Cursor line and current function** — the cursor line is highlighted (`highlight_cursor_line`, on by default; colors are `cursor_line_text`/`cursor_line_bg`, and syntax foregrounds, search matches, and the selection still win over it). The status bar shows `fn:<name>` for the function/class you're in (`show_current_function`, on by default), so it stays visible with the breadcrumb off. Detection covers Python, JavaScript/TypeScript (including methods and arrow functions), Go, C/C++, Java, Rust, Ruby, PHP, Lua, shell, and more.
- **Minimap** — `:minimap` toggles an overview on the right edge. Off by default; the toggle is saved. `minimap_width` defaults to 12 (config range 2–50), but the effective width is capped at a quarter of the terminal width, and on a terminal too narrow for 2 columns it isn't drawn at all.
- **Vim mode** — optional modal editing (`vim_mode` in the config, or `:set vim_mode true`). Relative line numbers toggle with `Ctrl+U`.
- **Build & run** — `Ctrl+B` saves the current file if it's modified, then runs it in the integrated terminal using a per-extension build command. There are built-in commands for 17 languages (22 extensions; C++ `.cpp`/`.cc`, TypeScript `.ts`/`.tsx`, shell `.sh`/`.bash`, Kotlin `.kt`/`.kts`, and Elixir `.ex`/`.exs` share one each). Plugins can add more.
- **Macros and plugins** — CAFFEINE, a small macro language (below), and Python plugins from `~/.caffee_setting/plugins/`.
- **AI commands** — `:gemini`, `:openai`, `:claude` ask an AI. Only the current selection is sent as context, and only if you have one; with no selection, just your prompt is sent — the buffer is not sent. Needs API keys, see Configuration.
- **LSP (Python and Go)** — if a language server is installed (Python: `basedpyright-langserver`, `pyright-langserver`, or `pylsp`, in that order; Go: `gopls`), CAFFEE uses it automatically, per language and per project root (Python and Go tabs can run both servers at once; the Go root is the nearest `go.work`/`go.mod`, otherwise the file's directory). Go completion also applies the server's auto-import edit when you accept a candidate: diagnostics in the usual inline style, `F12` (or `:definition`) jumps to the definition, `Alt+H` (or `:hover`) shows type/documentation in the status bar, `F2` (or `:rename`) renames the symbol at the cursor across files, `Shift+F12` (or `:references`) lists references to jump to, `Alt+A` (or `:codeaction`; `Alt+Enter` also works where the terminal passes it through — some terminals use it for fullscreen) lists code actions (quick fixes, refactors, organize imports) for the cursor/selection, and completion candidates come from the server (predictive text shows first and is replaced when the server answers). Rename and code-action edits are validated as a whole before anything is applied — an overlapping or out-of-range edit aborts everything — and rename asks first with the file/edit counts; open buffers are edited in place (undoable, unsaved changes kept) and files that aren't open are written to disk. Edits that create/rename/delete files are not supported and abort with a message. The status bar shows `LSP:<server>` while it is active. If no server is found for a language, CAFFEE asks once whether to install one for you (`pylsp` from PyPI into a dedicated venv, `gopls` via `go install` — the Go toolchain must already be installed), into `~/.caffee_setting/lsp/<language>/` without touching your PATH; it only downloads if you answer yes, installs in the background, and becomes active without a restart. Declining is remembered per language (`lsp_install_declined` in setting.json) and never asked again; `:lsp install [python|go]` installs later anyway, and `:lsp uninstall [python|go]` removes the managed copy (servers on your PATH are never touched). Detection order is `lsp_command` override, then the managed server, then PATH. With no server, or if the server dies or stops answering, CAFFEE quietly falls back to lint, predictive text, and grep-based definition candidates, and the status bar shows `LSP:off` with the reason once (`:lsp` shows the current state). While LSP diagnostics are active, `:lint`/auto-lint don't also run, so problems aren't shown twice. Turn it off with `"lsp_enabled": false`. `lsp_command` points at a specific server: a string is the Python server as before (`"lsp_command": "pyright-langserver --stdio"`), or use a per-language object (`"lsp_command": {"python": "pylsp", "go": "gopls"}`; an empty string disables that language).

The breadcrumb bar shows the file path and the function/class you're in; the same name also appears in the status bar as `fn:<name>` (see `show_current_function` below), so turning the breadcrumb off doesn't lose it. If you use a Nerd Font you get proper icons; there's a helper that offers to install one.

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
| `Ctrl+X` | Close tab |
| `Alt+X` | Quit the editor (asks once about unsaved/pinned tabs) |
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
| `Esc` | Back to the editor from the explorer, terminal, settings, or plugin manager (in the keybinding-display settings it goes back to settings; while editing a settings value it cancels the edit first) |
| `Shift+↑` | Back to the editor from the explorer, terminal, or full-screen explorer only — it does not work in the settings or plugin screens (use `Esc` there). In the editor it extends/shrinks the selection |
| `Ctrl+U` | Relative line numbers |
| `Ctrl+T` | Insert template |
| `Ctrl+B` | Build/run current file |
| `Ctrl+D` | Git diff of current file |
| `Ctrl+P` | Command mode (plugin manager on the start screen) |
| `F12` / `Alt+H` | LSP definition / hover (Python/Go) |
| `F2` | LSP rename symbol (Python/Go; `:rename`) |
| `Shift+F12` | LSP references (Python/Go; `:references`) |
| `Alt+A` | LSP code actions (Python/Go; `:codeaction`. `Alt+Enter` is an alias, but some terminals capture it for fullscreen) |
| `Ctrl+Alt+↑/↓` | Add cursor above/below (multi-cursor) |
| `Alt+N` | Select word, then add next occurrence (multi-cursor) |
| `Alt+R` | Rectangular selection on/off (arrows extend it) |
| `Esc` (multi-cursor) | Back to a single cursor |

## Command mode

`Ctrl+P`, type a command, Enter. Tab completes command names: with several candidates it fills in the common prefix and lists them in the status bar, and pressing Tab again cycles through them (Shift+Tab goes the other way). Arguments complete too where it makes sense — file paths for `open`/`saveas`/`macro`/`openall`, snippet names, setting keys, template names. For file arguments, pressing Tab again after cycling to a directory descends into it (Shift+Tab cycles back); `:openall` completion only offers directories it would accept.

| Command | Alias | What it does |
|---------|-------|--------------|
| `open <file>` | `o` | Open a file (switches to its tab if it's already open) |
| `save` | `w` | Save |
| `saveas <file>` | | Save under a new name |
| `copy` / `paste` | | System clipboard |
| `close` | `q` | Close the tab |
| `quit` / `quitall` | `qa` / `qall` / `exit` | Quit the editor. Unsaved tabs are asked about once, up front: save all, discard all, or cancel (cancelling keeps every tab) |
| `new` | | New empty tab |
| `set <key> [val]` | | Change a setting, e.g. `set tab_width 2` or `set colors.header_bg RED`. `set <key>` shows the current value. List/dict settings can't be set as a whole (colors go one at a time via `colors.<name>`) |
| `reload` | | Reload setting.json |
| `find [query]` | | Search. Backslashes are kept (`find \d+`); quote queries with spaces |
| `replace [old [new]]` | | Open the replace UI. Omitting `<new>` clears the old replacement; `replace <old> ""` deletes |
| `replaceall <old> <new>` | | Replace all, with a confirmation. `<new>` is required (`""` deletes). No arguments = use the search UI state |
| `grep [-r] [-s] [-w] <query>` | | Search the directory tree, jump to a match (long forms `--regex`/`--case-sensitive`/`--whole-word`) |
| `snippet [name]` | | Expand a snippet (no name = list) |
| `pin` | | Pin/unpin the tab |
| `tabmove <position>` / `moveleft` / `moveright` | | Reorder tabs |
| `minimap` | | Toggle the minimap |
| `tablayout [horizontal\|vertical]` | | Tab placement: top bar or left column (no argument = toggle; saved) |
| `vsplit [tab-number\|file]` | `split` | Split into left/right panes (no argument = next tab, or switch panes when already split) |
| `splitclose` / `only` | | Close the active pane / keep only the active pane (tabs stay open) |
| `pane [left\|right]` | | Move focus between split panes (also `Ctrl+\`, `Alt+\|`, `F6`) |
| `restore` | | Restore the previous session |
| `openall [-r\|--recursive] [directory]` | | Open every file in a directory as tabs |
| `recent` | | Pick from recent files |
| `ff [query]` | `fuzzy` | Fuzzy file open |
| `dup` / `moveup` / `movedown` | | Duplicate/move the current line |
| `blame` | | Git blame in a read-only tab (`blame:<file>` in the tab bar) |
| `diff` | | Git diff in a new tab |
| `upgrade` | | Update CAFFEE via pip |
| `undo` / `redo` | | |
| `goto [line]` | | Jump to a line (no argument = prompt for one) |
| `next` / `prev` | `tabn` / `tabp` | Switch tabs |
| `expw [width]` | `explorer_width` | Explorer width (no argument = show the current value) |
| `termh [height]` | `terminal_height` | Terminal height (no argument = show the current value) |
| `delcomm` | `deletecomments` | Remove all comments from the buffer (does nothing for languages with no comment syntax, e.g. Markdown/JSON) |
| `template [lang]` | | Insert a language template (no argument = pick from a list) |
| `macro <file>` | | Run a CAFFEINE macro |
| `csv` | | Table preview of a CSV buffer |
| `sort [desc]` / `unique` / `join` / `trim` | | Transform the selected lines (or current line): sort, drop duplicates, join into one line, strip trailing whitespace |
| `upper` / `lower` / `title` | | Case-transform the selection (or current line) |
| `bookmark [next\|prev\|list]` / `bookmarks` | | Toggle a bookmark on the current line (`*` in the gutter), jump between bookmarks, list them (in the list, `d` / Delete removes the selected bookmark) |
| `jumpback` / `jumpforward` | | Go back/forward through jump history (grep, bookmarks, problems) |
| `format` | | Format with the default tool for the language (ruff, prettier, gofmt, …; override in `formatters`) |
| `lint` / `problems` | | Lint with the default tool for the language (override in `linters`), mark problem lines (`!` in the gutter, severity-colored underline on the problem word, message at end of line, cursor-line problem in the status bar; `show_diagnostics_inline` toggles this), no list is shown: `:lint` only flashes the count and first problem line in the red message bar for a few seconds, and `:problems` jumps to the next problem line (repeat to cycle, `:jumpback` to return) |
| `definition` / `def` | | Jump to the definition of the word at the cursor (LSP for Python/Go, grep candidates otherwise; `F12`) |
| `hover` | | Show type/documentation for the word at the cursor (LSP, Python/Go; `Alt+H`) |
| `rename` | | Rename the symbol at the cursor across files (LSP, Python/Go; `F2`) |
| `references` | `refs` | List references to the symbol at the cursor and jump (LSP, Python/Go; `Shift+F12`) |
| `codeaction` | | List code actions for the cursor/selection (LSP, Python/Go; `Alt+A`) |
| `multicursor [above\|below\|next\|rect\|clear]` | `mc` | Multi-cursor: add above/below, add next occurrence, rectangular selection, or clear (same as `Ctrl+Alt+↑/↓`, `Alt+N`, `Alt+R`, `Esc`) |
| `lsp` | | Show LSP state (server name, or why it is off) |
| `lsp install [python|go]` / `lsp uninstall [python|go]` | | Install/remove the CAFFEE-managed language server under `~/.caffee_setting/lsp/` (language defaults to the current file) |
| `record start\|stop\|play\|save [name]` | | Record editing ops, replay them, or save as a `.caffeine` macro |
| `gemini` / `openai` / `claude [prompt]` | | Ask an AI; the selection, if any, is sent as context (the buffer is not). No prompt = asked for one |

## Configuration

Settings live in `~/.caffee_setting/setting.json`. Edit it directly, or use the settings manager: on the start screen press `Ctrl+S`, then `2` (`[2] Choice setting`). From the editor, `Ctrl+S` first opens a new tab/start screen, so it's `Ctrl+S` there and then `Ctrl+S` again. Most things can also be changed on the fly with `:set`. In the settings manager, Space toggles booleans, Enter edits numbers/strings, `^O` saves, and `Esc` goes back (`Shift+↑` doesn't work there). `colors`, `snippets`, and `templates` have no settings-manager entry; `displayed_keybindings` is edited via its `Keybindings...` entry.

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
  "tab_layout": "horizontal",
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
- `show_minimap` / `minimap_width` — minimap on/off and width (default 12, config range 2–50, but capped at a quarter of the terminal width; not drawn if that cap is under 2)
- `highlight_cursor_line` / `show_current_function` — cursor-line highlight and the status-bar `fn:<name>` display (both `true` by default; toggle with `:set highlight_cursor_line false` etc. or in the settings manager)
- `tab_layout` / `vertical_tab_width` — `"horizontal"` (default, tabs in the top bar) or `"vertical"` (tabs in a column on the left); `:tablayout` toggles and saves it. The column width defaults to 20 (config range 8–40, capped at a third of the terminal width, and the top bar comes back on terminals too narrow for it)
- `snippets` — `{"common": {trigger: body}, "<language>": {...}}`; language entries win over common ones
- `vim_mode` — modal editing; `:set vim_mode true` applies immediately
- `autosave` / `autosave_interval` — off by default, interval in seconds
- `auto_close_brackets`, `enable_predictive_text`, `auto_indent` — the usual editing helpers
- `check_updates` — the PyPI check at startup (after a success it waits 24 hours before checking again; failures are reported and retried on a later startup, after about an hour)
- `keep_search_highlight` — leave match highlights up after closing search
- `explorer_show_details` — file size and date in the explorer
- `displayed_keybindings` — which keys show in the footer bar (edit via Settings → `Keybindings...`, or the list in setting.json)
- `colors` — UI colors; change one with `:set colors.header_bg RED` (the settings manager has no colors entry), then save with Settings `^O` or edit setting.json. The example above is only a subset — there are also `error_*`, `linenum_*`, `selection_*`, `zenkaku_bg`, `ui_border`, `explorer_dir`/`explorer_file`, `terminal_bg`, `tab_active_*`/`tab_inactive_*`, `breadcrumb_*`, `search_*`/`active_search_highlight_bg`, and `cursor_line_text`/`cursor_line_bg` keys, and entries you write are merged over the defaults, so you only list what you change. `templates` merges the same way (19 built-in templates; the example shows two)
- Other keys: `backup_subdir` (`"backup"`, under `~/.caffee_setting/`), `show_splash` / `start_screen_mode` (both `true`; turning either off also removes the start screen, and with it the full-screen explorer and plugin/settings entry points), `splash_duration` (500 ms, for the non-interactive splash when a file is given), `show_startup_time` (`false`), `explorer_width` (50) / `terminal_height` (7), `explorer_icon_theme` (`"nerd_font"` or `"emoji"`), `show_explorer_default` / `show_terminal_default` (both `true`), `show_relative_linenum` (`false`), `show_breadcrumb` (`true`), `show_char_count` (`true`), `snippet_tab_expand` (`true`)

- `respect_gitignore` — `:grep` / `:ff` / `:openall` skip `.gitignore`d files (default `true`)
- `use_editorconfig` — read `.editorconfig` for indent width/style, line endings, trailing-whitespace/final-newline rules and charset for new files (default `true`)
- `auto_reload_external` — when a file changes on disk, reload it automatically if the tab is unmodified; modified tabs just get a notice (default `true`)
- `trim_trailing_whitespace_on_save` / `ensure_final_newline_on_save` — save-time cleanup (both `false` by default; EditorConfig can turn them on per file)
- `format_on_save` / `formatters` / `linters` — external tools by extension or language. Supported languages have defaults, so no configuration is needed if the tool is installed: Python ruff, JavaScript/TypeScript/JSON/HTML/CSS/Markdown prettier + eslint/stylelint/htmlhint/markdownlint, C/C++ clang-format + clang-tidy, Go gofmt + go vet, Rust rustfmt + cargo clippy, Java google-java-format, Ruby rubocop, PHP php-cs-fixer + phpstan, shell shfmt + shellcheck, Lua stylua + luacheck, Perl perltidy + perlcritic, Kotlin ktlint, Swift swift-format + swiftlint, Dart dart format/analyze, Elixir mix format + credo, Makefile mbake. A missing tool is only reported, never blocks saving. Override per extension or language, e.g. `"formatters": {".py": "black -"}` or `"formatters": {"python": "black -"}`, or disable a default with `""`, `false`, or `null`. Without `{filename}` the buffer goes to stdin and stdout replaces it; with it, the tool rewrites the file. `:format` runs the formatter on demand, `:lint` + `:problems` for diagnostics
- `auto_lint_interval` — automatic lint checking in seconds, e.g. `"auto_lint_interval": 5` (or `:set auto_lint_interval 5`). Default `0` (off). When set, the current file is checked in the background at most once per interval, shortly after editing stops; unsaved changes are checked via a temporary copy next to the file, input is never blocked, and the red message bar only flashes when the results change. Set it back to `0` to turn it off
- `keybindings` — move an action to another key, e.g. `"keybindings": {"save": "^S", "quit_editor": "M-q", "search": "F5"}` (`^X`/`Ctrl+X`, `M-x`/`Alt+x`, `F1`–`F12`, `S-F12`/`Shift+F12`, single characters). This replaces the default key rather than adding a second one: remapping `save` to `^S` disables `^O` for saving, and the footer shows the new key
- `lsp_enabled` / `lsp_command` / `lsp_install_declined` — LSP for Python/Go (default on; if no server is found, CAFFEE asks once whether to install one into `~/.caffee_setting/lsp/` — see "What's in it"). `lsp_command` overrides server detection: a string for Python (`"lsp_command": "pylsp"`), or a per-language object (`"lsp_command": {"go": "gopls"}`; an empty string disables that language and suppresses the install prompt). `lsp_install_declined` lists languages whose install prompt you declined (they are never asked again; `:lsp install` still works)
- Files are read with encoding auto-detection (UTF-8, BOM, Shift_JIS, EUC-JP, UTF-16/32) and saved back in the same encoding; non-UTF-8 shows in the status bar

Numeric values are clamped to sane ranges, so a typo won't break startup.

For the AI commands, put your keys in `~/.caffee_setting/ai_api.json`:

```json
{
  "gemini_api_key": "your_google_gemini_api_key",
  "openai_api_key": "your_openai_api_key",
  "claude_api_key": "your_anthropic_claude_api_key"
}
```

`:openai Explain this code` works, and so does running it with no argument and typing the prompt when asked. A selection, if you have one, is sent as context; with no selection nothing from the buffer is sent, so select the code first if you want the AI to see it. Default models are `gemini-3.5-flash-lite`, `gpt-4o-mini`, and `claude-haiku-4-5-20251001`; override them with `gemini_model`, `openai_model`, `claude_model` in the same file.

## CAFFEINE macros

CAFFEINE is a small macro language for scripting editor actions. Macros are `.caffeine` files, run with `:macro <file>` (looked up in the current directory, then `~/.caffee_setting/macros/`; the `.caffeine` extension can be omitted).

| Syntax | Meaning |
|--------|---------|
| `# comment` | Ignored |
| `:command` | Run an editor command |
| `MOVE <y> <x>` | Move the cursor (0-based, so `MOVE 0 0` is the top-left) |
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

Drop Python scripts in `~/.caffee_setting/plugins/` and toggle them from the plugin manager (start screen, `Ctrl+P`; `Esc` goes back, `Shift+↑` doesn't work there). Files starting with `_` aren't loaded as plugins — they're for shared modules, which plugins can `import` (e.g. `import _helper`). Toggling moves the file to or from `plugins/disabled/` and takes effect on the next start, not immediately. A plugin defines `init(editor)` and can bind keys, register `:` commands, add syntax highlighting rules and build commands, manipulate buffers, and post status messages. Load errors are shown in the status bar, not hidden behind the success notice. Details in [PLUGINS_ja.md](PLUGINS_ja.md) (Japanese).

More docs, also in Japanese: [TECHNICAL_ja.md](TECHNICAL_ja.md) for architecture and the macro engine, [Nuitka_Step.md](Nuitka_Step.md) for compiling a standalone binary, [Setup_PATH.md](Setup_PATH.md) for PATH setup.

## Troubleshooting

- **Colors or glyphs look wrong** — check that your terminal does 256 colors and UTF-8. On iSH, CAFFEE tries to set a compatible `TERM` by itself.
- **Save/backup errors** — check permissions on `~/.caffee_setting/`.
- **Integrated terminal doesn't work** — it needs `pty` support, standard on Linux and macOS.

## Development

The code is split by what it does, not by when it was added. There is no "new features" module — a feature stops being new, and a file named after that rots. Names should say what's inside, and that goes for test files too: name them after the thing they test, not after the date or the fix round that produced them. (Some older test files still carry work-date names; the policy is for new ones.)

Where things go:

- Code that's tightly tied to editor state — tabs, buffers, key handling, commands — lives in the main body, `caffee.py`.
- Stateless logic that can be tested without a screen goes in a module named after its job. Keep the modules coarse: a handful of purpose-sized files, not one file per feature, and not a catch-all either.

Current layout (19 modules):

| File | What's in it |
|------|--------------|
| `caffee.py` | Main body: the Editor, buffers, key handling, commands, panes |
| `caffee_search.py` | Search/replace matching, `:grep`, search history, blame parsing |
| `caffee_comments.py` | Comment removal (`:delcomm`) |
| `caffee_draw.py` | Drawing (a mixin) and display calculations |
| `caffee_snippets.py` | Snippet definitions and expansion |
| `caffee_text.py` | Display width, line splitting, word boundaries |
| `caffee_files.py` | File listing, `:openall` targets, path checks |
| `caffee_state.py` | Persistence (session, recent files, settings validation) and the update check |
| `caffee_command.py` | Command argument parsing and Tab completion |
| `caffee_tetris.py` | Board logic for the hidden mini-game |
| `caffee_project.py` | `.gitignore` and `.editorconfig` |
| `caffee_encoding.py` | Encoding detection and write-back |
| `caffee_transform.py` | Selection transforms and save cleanup |
| `caffee_external.py` | Formatter/linter integration |
| `caffee_navigation.py` | Bookmarks and jump history |
| `caffee_keybindings.py` | Key remapping from settings |
| `caffee_lsp.py` | LSP client (language registry + per-language/per-root clients; Python/Go diagnostics/definition/hover/completion/rename/references/code actions, with fallback) |
| `caffee_multicursor.py` | Multi-cursor and rectangular-selection logic (pure functions; keys/drawing stay in `caffee.py`/`caffee_draw.py`) |
| `caffee_constants.py` | Version and shared constants (also where the packaging reads the version from) |

Distribution is via pip; that's the main route. Copying by hand works too, but you need all the `caffee_*.py` files next to `caffee.py`, not just the one file.

Tests live in `tests/` (853 at the time of writing). Bug fixes come with a regression test. Run them with `python -m unittest discover -s tests`.

Branch flow: work PRs go to `develop`, and releases are a separate PR from `develop` to `main` (a tag on `main` triggers the PyPI publish). Large features grow on a long-lived beta branch first — small fixes keep landing on `develop` meanwhile and get taken into the beta periodically, and the beta merges back into `develop` once it stabilises.

## Contributing

PRs are welcome. Please don't push to `main` directly — tags on `main` trigger the PyPI release. Branch off `develop` and open your PR against `develop`.

## License

GPLv3. See [LICENSE](LICENSE).
