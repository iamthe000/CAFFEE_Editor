<div align="center">

# ☕ CAFFEE ターミナルテキストエディタ

<img src="preview.png" width="600px">

**ターミナルで動作する、軽量でモダン、そして拡張可能なテキストエディタ。**

</div>

<div align="center">
【祝】PyPI 全期間でのダウンロードが2万を超えました🎉<br>
【祝】PyPI 全期間でのダウンロードが1万を超えました🎉<br>
【祝】PyPI 全期間でのダウンロードが5千を超えました🎉

[![PyPI Version](https://img.shields.io/pypi/v/caffee.svg)](https://pypi.org/project/caffee/)
[![Python Version](https://img.shields.io/pypi/pyversions/caffee.svg)](https://pypi.org/project/caffee/)
[![License](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[]([![Downloads](https://img.shields.io/pypi/dm/caffee.svg)](https://pypi.org/project/caffee/))
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/caffee?period=total&units=INTERNATIONAL_SYSTEM&left_color=GRAY&right_color=GREEN&left_text=TotalDownloads)](https://pepy.tech/projects/caffee)


</div>

<div align="center">

<a href="README.md">🇬🇧 English</a> | <a href="TECHNICAL_ja.md">技術仕様書</a> | <a href="PLUGINS_ja.md">プラグイン開発</a> | <a href="Nuitka_Step.md">Nuitkaによる高速化手順</a> | <a href="Setup_PATH.md">PATHのセットアップ方法</a>

</div>

<div align="center">

<a href="https://github.com/iamthe000/CAFFEE_Editor_Japanese_UI_plugin_Official.git">公式UI日本語化プラグイン</a> | <a href="https://github.com/iamthe000/CAFFEETERIA">軽量版(CAFFEETERIA)</a>

</div>

---

**CAFFEE**は、Pythonで書かれたターミナルテキストエディタです。シンプルで拡張性があり、効率的な編集体験を、最新のIDE風の機能と共に提供することを目指しています。
読み方やカタカナ表記は、キャフィーもしくはキャッフィーです☕️

## 目次
- [💡 主な機能](#-主な機能)
- [💻 インストール](#-インストール)
- [⌨️ キーバインディング](#️-キーバインディング)
- [🚀 コマンドモード](#-コマンドモード)
- [⚙️ 設定](#️-設定)
- [🧩 プラグインシステム](#-プラグインシステム)
- [📜 技術ドキュメント](#-技術ドキュメント)
- [🛠️ トラブルシューティング](#️-トラブルシューティング)
- [🤝 コントリビューション](#-コントリビューション)
- [📄 ライセンス](#-ライセンス)


---

## 💡 主な機能

### 🎨 **モダンなUIとナビゲーション**
- **マルチタブ編集** - タブバーシステムによる複数ファイルの同時編集 (`Ctrl+S`, `Ctrl+L`, `Ctrl+X`)。
- **ブレッドクラムバー** - ファイルパスとコードシンボル（関数/クラス）をリアルタイム表示し、コンテキストを把握しやすく。
- **Vim モード** - オプションのモーダル編集をサポート。高速なナビゲーションとテキスト操作を実現。
- **相対行番号** (`Ctrl+U`) - 相対行番号表示を切り替え、行移動をより効率的に。
- **Nerd Font 統合** - 高品質なアイコン表示に対応。Hack Nerd Font の自動インストールヘルパーも搭載。
- **スマート横スクロール** - nanoスタイルの滑らかなスクロール。

### 🚀 **生産性と編集機能**
- **対話的な検索と置換** (`Ctrl+W`) - VSCode風のインターフェースでテキストを検索・置換。「すべて置換」(`Ctrl+A`) にも対応。
- **システムクリップボード同期** - Windows, macOS, Linux 間でシームレスなコピー＆ペースト同期。
- **予測テキスト** - バッファ内容に基づいたインテリジェントな自動補完。
- **Git 連携** - ブランチ名、ファイル状態マーカー (`~`: 変更あり, `+`: 新規)、および Git Diff 表示 (`Ctrl+D`)。
- **強化されたファイルエクスプローラー** (`Ctrl+F`) - ソート、ワイルドカード検索、フルスクリーンモードを備えた本格的なファイル管理。
- **統合ターミナル** (`Ctrl+N`) - エディタを離れることなくシェルコマンドを実行。
- **CAFFEINE マクロ言語** - 専用のシンプルなマクロ言語で、エディタの操作を自動化。
- **コマンドモード** (`Ctrl+P`) - `:open`, `:saveas`, `:set`, `:delcomm` などの強力なコマンド。

### ⚙️ **拡張性と高度なサポート**
- **ビルド&実行** (`Ctrl+B`) - 20以上の言語に対応した最適化されたテンプレートとビルドコマンド。
- **高度なシンタックスハイライト** - Python, JS/TS, C/C++, Go, Rust, Java, Ruby, Swift などの多数の言語に対応。
- **プラグインシステム** - カスタムPythonスクリプトによる機能拡張。
- **アトミックなファイル保存** - 自動バックアップ作成を伴う安全なファイル保存。
- **Undo/Redo** - 設定可能な制限付きの包括的な履歴管理。
- **セッション復元** - スタート画面の `[^R] Restore Session` で前回のタブ・カーソル位置・ピン状態を復元（エディタ内では `:restore`）。復元は現在のタブへマージされるため、未保存タブは残り、開いているファイルは重複しない。復元するか、ファイルを開く/編集するまではセッション保存を止めて前回セッションを上書きしない。`session_restore`: `true` (デフォルト) は保存してスタート画面で選択復元、`"auto"` はファイル指定なしの起動時に自動復元（ファイル指定時は `:restore`）、`false` は保存も復元もしない（`:set session_restore auto` でも変更可）。
- **最近開いたファイル** - スタート画面に履歴を表示し、数字キーで開ける。`:recent` コマンドでも選択可能。
- **行の複製・移動** - `Alt+↑/↓` で行を移動、`Alt+Shift+↑/↓` で複製 (`:dup` / `:moveup` / `:movedown` も可)。
- **文字数カウント** - ステータスバーに総文字数と選択範囲の文字数を表示。
- **自動保存** - 一定間隔で変更のあるタブを保存 (`autosave` / `autosave_interval`、デフォルトOFF)。
- **括弧サポート** - 括弧・クォートの自動クローズと、対応する括弧のハイライト。
- **ファジーファイルオープン** - `:ff` でファイル名のあいまい検索から開く。
- **スニペット** - トリガー語＋Tabで展開（`:snippet` でも可）。`$1`/`$0` タブストップ対応で、同じ番号の出現はミラー同期する（`for` のループ変数を編集すると全出現が変わる）。`$$` はリテラルの `$`、ハイフン入りトリガー（`my-snip` 等）も可。Tabでは予測テキストよりスニペット展開を優先し、単語の途中では展開しない。commonのコメント系スニペット（`todo` 等）は言語のコメント記法（`//`、`/* */`、`<!-- -->`、`--`、`#`）に合わせて展開される。configの `snippets`（`{"common": {"my-snip": "hello $0"}, "python": {...}}`）でカスタム定義可能。言語別の組み込みトリガー:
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
- **ミニマップ** - 右端に全体の縮小表示（`show_minimap`、`:minimap` で切替。切替は `setting.json` に保存される）。
- **タブのピン留め・並び替え** - `:pin` でピン留め（閉じる際に確認）、`:tabmove <位置>` / `:moveleft` / `:moveright` で並び替え。
- **正規表現検索** - 検索UIで `Ctrl+R` により正規表現/リテラルを切替。置換では `\1` 等の後方参照に対応。正規表現モードでは置換文字列の `\n` は改行（行を分割）、`\t` はタブとして展開され、リテラルモードでは `\n` は2文字のまま挿入される。単語単位検索（検索UIで `Ctrl+W`）は日本語（例: 「私は猫が好き」の `猫`）や記号で終わる語（例: `C++`、`-foo`）にも対応。`(a+)+$` のような破滅的パターンは時間上限で打ち切られ、フリーズせず部分結果として報告される。検索UIのマッチ件数は10,000件まで。
- **検索ハイライトと件数** - 全マッチをハイライト（現在のマッチは別色）し、検索UIに `(現在/総件数)` を表示。検索UIを開いている間は `Enter`/`Ctrl+N` で次のマッチ、`Ctrl+P` で前のマッチへジャンプし（回り込み）、`Ctrl+F`/`Ctrl+L` 等のグローバルショートカットは漏れない。ライブ検索は検索を開いた時点のカーソル位置を起点とし、再オープン時は現在のバッファで再検索する。バッファを編集すると古いハイライトは無効化される。`↑`/`↓` で検索履歴を呼び出し（セッションをまたいで保持。前後の空白は保持され、不正な正規表現は記録されない）。検索を閉じるとハイライトは解除される（`keep_search_highlight` 設定で保持可能）。読み取り専用タブや Vim normal モードでも検索を開ける（読み取り専用では置換のみ不可）。
- **検索トグル** - 検索UIで `Ctrl+R` 正規表現/リテラル、`Ctrl+S` 大文字小文字区別、`Ctrl+W` 単語単位。1件ずつの置換は置換フィールドで `Enter`、置換結果の後ろのマッチへ進む（`foo`→`foofoo` でも同じ場所でループしない）。一括置換は件数確認付きの `Ctrl+A`（`:replaceall <旧> <新>` でも可）。置換の直前に再検索してスパンを検証するので、古い検索結果でバッファを壊すことはなく、不正な後方参照では無変更のまま modified 化もしない。
- **ファイル横断検索** - `:grep [-r] [-s] [-w] <語>` でカレントディレクトリ以下を検索し、選んだマッチへジャンプ。デフォルトはリテラル・大文字小文字を区別しない。`-r` 正規表現、`-s` 大文字小文字区別、`-w` 単語単位。ripgrep があれば候補行の列挙に使い、なければ Python 走査するが、どちらの経路でも対象方針と Python パターンによる判定は同じで、結果（マッチ単位の件数、列は文字単位）は一致する。先読み・後方参照など Python 固有の正規表現は自動で Python 走査になる。`.env*`・バイナリ・隠しファイル/ディレクトリ・シンボリックリンク・`node_modules` 等・1MB超ファイルは除外し、`.gitignore` はどちらの経路でも尊重しない。結果は500マッチまで。現在のタブの検索状態は変更しない。
- **Git blame** - `:blame` で行ごとの最終変更（ハッシュ・作者・日付）を読み取り専用タブに表示。
- **アップデート確認** - 起動時にバックグラウンドでPyPIを確認し（1日1回まで）、新しい正式版があればステータスバーに通知し、`:upgrade`（Ctrl+P）でpip経由の更新が可能。オフライン時は無言。configの `check_updates` で無効化可能。

---

## 💻 インストール

### 必要要件
- **Python 3.8以上**
- Unix系ターミナル（Linux、macOS、ChromeOS Linuxシェル）
- `curses`ライブラリ（通常Pythonに含まれています）

### クイックスタート
```bash
# PyPIからインストール
pip install caffee

# エディタを実行
caffee

# または特定のファイルを開く
caffee /path/to/file.py
```

### アップグレード
```bash
pip install caffee --upgrade
```

### オプション: Nuitkaによる高速化
起動を大幅に高速化するには、Nuitkaでコンパイルします。詳細は[Nuitkaによる高速化手順](Nuitka_Step.md)を参照してください。

---

## ⌨️ キーバインディング

### ファイル操作
| キー | 動作 |
|-----|------|
| `Ctrl+O` | 現在のファイルを保存 |
| `Ctrl+X` | 現在のタブを閉じる / 終了 |
| `Ctrl+S` | 新規タブ / スタート画面 |
| `Ctrl+L` | 次のタブに切り替え |

### 編集
| キー | 動作 |
|-----|------|
| `Ctrl+Z` | 元に戻す |
| `Ctrl+R` | やり直し |
| `Ctrl+K` | カット（行または選択範囲） |
| `Ctrl+V` | ペースト（システムクリップボード同期） |
| `Ctrl+C` | 選択範囲をコピー |
| `Ctrl+U` | 相対行番号表示の切り替え |
| `Ctrl+Y` | 現在の行を削除 |
| `Ctrl+/` | コメント切り替え |

### ナビゲーション & 検索
| キー | 動作 |
|-----|------|
| `Ctrl+W` | 検索（正規表現サポート。読み取り専用タブ / Vim normal でも可。検索UI内では単語単位切替、`Ctrl+N`/`Ctrl+P` で次/前のマッチ） |
| `Ctrl+G` | 行番号へジャンプ |
| `Ctrl+Q` | 行頭へ移動 |
| `Ctrl+E` | 行末へ移動 |
| `Ctrl+A` | 全選択 / 選択解除 |
| `Ctrl+6` | マークを設定/解除 |

### パネル & ツール
| キー | 動作 |
|-----|------|
| `Ctrl+F` | ファイルエクスプローラー切り替え |
| `Ctrl+N` | 統合ターミナル切り替え |
| `Ctrl+U` | 相対行番号表示の切り替え |
| `Ctrl+T` | テンプレートを挿入 |
| `Ctrl+B` | 現在のファイルをビルド/実行 |
| `Ctrl+D` | 現在のファイルのGit差分を表示 |
| `Ctrl+P` | コマンドモードに入る（スタート画面ではプラグインマネージャーを開く） |
| `Esc` / `Shift+↑` | パネル（ファイルエクスプローラー／ターミナル）からエディタに戻る |

---

## 🚀 コマンドモード
`Ctrl+P`を押してコマンドモードに入り、コマンドを入力してEnterキーを押します。

| コマンド | エイリアス | 説明 |
|---------|-------|-------------|
| `open <file>`| `o <file>` | 新しいタブでファイルを開く。 |
| `save` | `w` | 現在のファイルを保存する。 |
| `saveas <file>` | | 新しい名前でファイルを保存する。 |
| `copy` | | 選択した範囲をシステムクリップボードにコピーする。 |
| `paste` | | システムクリップボードから内容を貼り付ける。 |
| `close` | `q` | 現在のタブを閉じる。 |
| `quit` | `qa` | エディタを終了する（未保存のファイルは確認）。 |
| `new` | | 新しい空のタブを作成する。 |
| `set <key> <val>` | | 設定を変更する (例: `set tab_width 2`、`set vim_mode true`、`set session_restore auto`)。`set <key>` で現在値を表示。 |
| `snippet [name]` | | スニペットを展開する（名前なしで一覧）。 |
| `minimap` | | ミニマップを切り替える（`setting.json` に保存）。 |
| `restore` | | 前回セッションを現在のタブへマージ復元する。 |
| `undo` | | 最後の操作を取り消す。 |
| `redo` | | 取り消した操作をやり直す。 |
| `goto <line>` | | 指定した行番号にジャンプする。 |
| `next` | `tabn` | 次のタブに切り替える。 |
| `prev` | `tabp` | 前のタブに切り替える。 |
| `find [query]` | | 指定したクエリを検索する。バックスラッシュは保持（`find \d+`）、空白入りは引用符で囲む（`find "foo bar"`）。引数過剰はエラー。 |
| `replace [old [new]]` | | `<old>` / `<new>` で置換UIを開く。`<new>` 省略時は前回の置換文字列を引き継がず空になる。削除は `replace <old> ""`。 |
| `grep [-r] [-s] [-w] <query>` | | ディレクトリ以下を横断検索してマッチへジャンプ（デフォルトはリテラル・大文字小文字区別なし。バックスラッシュ保持、例: `grep -r \d+`）。 |
| `replaceall <old> <new>` | | 確認付きで全マッチを一括置換する。`<new>` は必須（削除は `replaceall <old> ""`）。引数なしでは現在の検索UIの状態を使う。 |
| `expw <width>` | `explorer_width` | ファイルエクスプローラーの幅を設定する。 |
| `termh <height>` | `terminal_height` | 統合ターミナルの高さを設定する。 |
| `diff` | | 現在のファイルのGit差分を新しいタブで表示。 |
| `delcomm` | | 現在のバッファからすべてのコメントを削除。 |
| `template <lang>` | | 指定した言語のテンプレートを挿入する。 |
| `macro <file>` | | CAFFEINE マクロファイルを実行する。 |
| `csv` | | 現在のCSVバッファを整形されたテーブル形式でプレビュー表示する。 |
| `gemini <prompt>` | | 現在のバッファをコンテキストにしてGoogleのGemini AIに質問する。 |
| `openai <prompt>` | | 現在のバッファをコンテキストにしてOpenAIのChatGPTに質問する。 |
| `claude <prompt>` | | 現在のバッファをコンテキストにしてAnthropicのClaude AIに質問する。 |

---

## ⚙️ 設定

ユーザー設定は `~/.caffee_setting/setting.json` に保存されます。このファイルを直接編集するか、スタート画面の対話的な設定マネージャー (`Ctrl+S` -> `[2] Choice setting`) を使用できます。

### 設定ファイルの例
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

### 主な設定オプション
- **`auto_indent`**: 自動インデントの有効/無効。
- **`enable_predictive_text`**: 自動補完候補の有効/無効。
- **`session_restore`**: `true`（スタート画面で選択復元）、`"auto"`（起動時に自動復元）、`false`（保存も復元もしない）。
- **`show_minimap` / `minimap_width`**: ミニマップの表示（`:minimap` で切替・保存）と幅（最小2）。
- **`snippets`**: `{"common": {トリガー: 本文}, "<言語>": {...}}` 形式のカスタムスニペット。言語固有が common を上書きする。
- **`vim_mode`**: モーダル編集。`:set vim_mode true` で即時反映される。数値設定は安全な範囲にクランプされる。
- **`explorer_show_details`**: エクスプローラーでファイルサイズと更新日時を表示。
- **`displayed_keybindings`**: フッターバーに表示するキーバインドをカスタマイズ。
- **`colors`**: すべてのUI要素の包括的な色カスタマイズ。

### AI 設定
AIコマンド（`:gemini`, `:openai`, `:claude`）を使用するには、APIキーの設定が必要です。以下のフォーマットで `~/.caffee_setting/ai_api.json` というファイルを作成してください。

```json
{
  "gemini_api_key": "あなたのGoogle_GeminiのAPIキー",
  "openai_api_key": "あなたのOpenAIのAPIキー",
  "claude_api_key": "あなたのAnthropic_ClaudeのAPIキー"
}
```

`:openai このコードを説明して` のようにプロンプトを直接渡すことも、引数なしで実行して入力プロンプトから入力することもできます。テキストを選択している場合は、その選択範囲がコンテキストとして送信されます。

デフォルトのモデルは `gemini-3.5-flash-lite`、`gpt-4o-mini`、`claude-haiku-4-5-20251001` です。同じJSONファイルに `gemini_model`、`openai_model`、`claude_model` を追加すると上書きできます。

---

## ☕ CAFFEINE マクロ言語
CAFFEINEは、CAFFEE専用に設計されたシンプルなマクロ言語です。一連のエディタ操作を定義することで、繰り返しの作業を自動化できます。

### マクロの構文
マクロは `.caffeine` ファイルに保存されます。各行にはコマンド、カーソル移動、またはテキスト挿入を記述できます。

| コマンド | 説明 |
|---------|-------------|
| `# comment` | `#` で始まる行は無視されます。 |
| `:command` | 任意の CAFFEE エディタコマンドを実行します。 |
| `MOVE <y> <x>` | カーソルを指定した行と列に移動します。 |
| `INSERT "text"` | カーソル位置に指定したテキストを挿入します。 |
| `TYPE "text"` | テキストを1文字ずつタイピングするように挿入します。 |
| `WAIT <ms>` | 指定したミリ秒数だけ実行を一時停止します。 |
| `COMMAND "cmd"` | エディタコマンドを実行するための別名です。 |
| `SET <var> <expr>` | 変数に式の結果を代入します。 |
| `IF <expr>` | 条件分岐を開始します。 `ENDIF` で閉じます。 |
| `ELSE` | `IF` 文内での別の条件ブロック（オプション）。 |
| `LOOP <count>` | 指定した回数だけブロックを繰り返します。 |
| `ENDLOOP` | `LOOP` ブロックの終了。 |

### 変数展開
マクロコマンド内では `{var_name}` という構文を使用して変数の値を参照できます。例えば、 `INSERT "Iteration {i}"` は変数 `i` の現在の値を挿入します。変数展開は、 `:` で始まるエディタコマンドでも有効です。

### 高度なマクロの例
```caffeine
# 変数と四則演算を使用したループ
SET i 1
LOOP 5
  INSERT "Line {i}\n"
  SET i i + 1
ENDLOOP

# 条件分岐
SET x 10
IF x > 5
  INSERT "xは5より大きいです\n"
ELSE
  INSERT "xは5以下です\n"
ENDIF
```

### 使い方
マクロを実行するには、コマンドモード (`Ctrl+P`) で `:macro <filename>` コマンドを使用します。CAFFEE はカレントディレクトリ、または `~/.caffee_setting/macros/` 内のファイルを探します。

---

## 📜 技術ドキュメント

より詳細な技術情報や拡張方法については、以下のドキュメントを参照してください。

- [**技術仕様書 (TECHNICAL_ja.md)**](TECHNICAL_ja.md) - アーキテクチャ、レンダリングパイプライン、マクロエンジンの詳細。
- [**プラグイン開発ガイド (PLUGINS_ja.md)**](PLUGINS_ja.md) - プラグインの作成方法とAPIリファレンス。
- [**Nuitkaによる高速化手順**](Nuitka_Step.md) - スタンドアロンバイナリ化と起動高速化の手順。

---

## 🧩 プラグインシステム
`~/.caffee_setting/plugins/` にカスタムPythonスクリプトを配置してCAFFEEの機能を拡張します。対話的なプラグインマネージャー（スタート画面 -> `Ctrl+P`）でプラグインの有効/無効を切り替えられます。

### プラグインAPI
プラグインは `init(editor)` エントリポイントを通じてエディタの状態と機能にアクセスでき、以下のことが可能です:
- カスタムキーバインドの登録。
- 新しいシンタックスハイライトルールの登録。
- 新しいビルドコマンドの追加。
- バッファとカーソルの操作。
- ステータスバーへのカスタムメッセージ表示。

---

## 🛠️ トラブルシューティング

- **表示の問題**: 色や特殊文字が正しく表示されない場合、ターミナルが256色とUTF-8をサポートしていることを確認してください。iSHのような環境では、CAFFEEが互換性のある`TERM`変数を自動的に設定しようとします。
- **ファイルアクセス**: ファイルの保存やバックアップ作成でエラーが発生する場合、`~/.caffee_setting/`の権限を確認してください。
- **ターミナルが動作しない**: 統合ターミナルは`pty`サポートが必要です（LinuxとmacOSでは標準）。

---

## 🤝 コントリビューション / ブランチ戦略
本プロジェクトへの貢献を歓迎します！エディタの安定性を保ち、PyPIへの誤った自動デプロイを防ぐため、ブランチを分けて開発を行っています。

**`main` ブランチへの直接のプッシュは行わないでください。**

* **`main`**: 常にリリース可能な安定版のブランチです（ここでタグを打つとPyPIへ自動デプロイされます）。
* **`develop`**: 開発とテストのための統合ブランチです。新機能やバグ修正は、まずここにマージされます。

**開発・参加の手順:**
1. このリポジトリをフォークします。
2. **`develop`** ブランチをベースにして、作業用の新しいブランチを作成します（例: `feature/add-new-theme` や `fix/typo`）。
3. コードに変更を加え、コミットします。
4. 自分のフォークしたリポジトリにブランチをプッシュします。
5. 本リポジトリの **`develop`** ブランチをターゲットにして、プルリクエスト（PR）を作成してください。

---

## 📄 ライセンス
このプロジェクトはGNU General Public License v3の下で公開されています。詳細は[LICENSE](LICENSE)ファイルを参照してください。
