# CAFFEE

<img src="preview.png" width="600px">

ターミナルで動くテキストエディタです。Python製で、PyPIで配布しています。読みは「キャフィー」か「キャッフィー」あたり。

[![PyPI Version](https://img.shields.io/pypi/v/caffee.svg)](https://pypi.org/project/caffee/)
[![Python Version](https://img.shields.io/pypi/pyversions/caffee.svg)](https://pypi.org/project/caffee/)
[![License](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/caffee?period=total&units=INTERNATIONAL_SYSTEM&left_color=GRAY&right_color=GREEN&left_text=TotalDownloads)](https://pepy.tech/projects/caffee)

PyPIのダウンロード数が3万を超えました。使ってくれている人、ありがとうございます。

[English](README.md) | [技術仕様書](TECHNICAL_ja.md) | [プラグイン開発](PLUGINS_ja.md) | [Nuitkaによる高速化](Nuitka_Step.md) | [PATHのセットアップ](Setup_PATH.md)

[公式の日本語UIプラグイン](https://github.com/iamthe000/CAFFEE_Editor_Japanese_UI_plugin_Official.git)と、軽量版の[CAFFEETERIA](https://github.com/iamthe000/CAFFEETERIA)もあります。

## インストール

Python 3.10以上があれば動きます。Linux、macOS、ChromeOSのLinuxシェルでは `curses` が標準ライブラリに入っているので、他に用意するものはありません。ネイティブWindowsでも動きます。Windows版Pythonには `curses` が入っていないので、pipが `windows-curses` を自動で一緒に入れます（統合ターミナルはUnixのptyが要るのでWindowsでは使えません。使いたい場合はWSLでどうぞ）。

推奨は pipx です。venvを開かなくてもどこからでも `caffee` と呼べます。既存の環境に入れたい場合は `pip install caffee` でも入ります。

```bash
pipx install caffee
caffee            # スタート画面から起動
caffee file.py    # ファイルを直接開く
```

更新は `pipx upgrade caffee`（pipで入れた場合は `pip install caffee --upgrade`、uvの場合は `uv tool upgrade caffee`）。あと、CAFFEE自体が起動時にバックグラウンドでPyPIを確認して、新しい正式版があればステータスバーに知らせます。そのときは `:upgrade` でpip経由の更新ができます。確認は起動時にだけ走ります。成功したら24時間は再確認せず、失敗したとき（オフライン等）はステータスバーに知らせて、1日待たず約1時間空けて起動し直したときに再確認します。何日も開きっぱなしにしても新しい確認は走らないので、再起動してください。PEP 668 でシステムPythonへの pip install が禁止されている環境や、pipx / uv で入れた環境では、`:upgrade` はpipを実行せず対処法を表示します。単体バイナリでは、新しいバイナリのダウンロードを案内します。不要なら `check_updates` を `false` にしてください。

pipx/pipを使わず手動で置く場合は、`caffee_*.py` を全部 `caffee.py` と同じディレクトリに置いてください。起動時に読み込むので、`caffee.py` だけでは動きません。ネイティブWindowsで手動で置く場合は、先に `pip install windows-curses` も要ります。

Python製なので起動は少し遅いです。気になる人はNuitkaでコンパイルするとだいぶ速くなります。[Nuitka_Step.md](Nuitka_Step.md)をどうぞ。

## できること

タブ、シンタックスハイライト（Python、JS/TS、C/C++、Go、Rust、Java、Ruby、Swiftなど）、Undo/Redo、システムクリップボードとの同期（Windows/macOS/Linux）、バッファ内容からの予測テキストあたりは一通り入っています。保存はアトミックでバックアップも取るので、保存中に落ちてもファイルが壊れることはまずありません。

知っておくと便利なもの:

- **ファイルエクスプローラーとターミナル** — `Ctrl+F` と `Ctrl+N` でサイドのエクスプローラーとターミナルを切り替えます。どちらからも `Esc` か `Shift+↑` でエディタに戻ります。フルスクリーンのエクスプローラーは別で、スタート画面（ファイル指定なしの起動時、または `Ctrl+S` で新規タブを開いたとき。`show_splash` / `start_screen_mode` が両方ONのときだけ出ます。デフォルトは両方ON）で `Ctrl+F` を押すと入ります。エディタ内の `Ctrl+F` はサイド表示の切り替えだけです。フルスクリーンからは `Esc` / `Shift+↑` でエディタへ、`Enter` で選択ファイルを開いてエディタへ、`Ctrl+F` でサイド表示へ移ります。エクスプローラーのキーは `s` ソート項目（名前/更新日時/サイズ）、`o` 昇順/降順（降順でもディレクトリが先）、`h` 隠しファイル、`/` glob形式のワイルドカード検索（`*.py`、ワイルドカードなしは部分一致）、`a` 作成（末尾に `/` を付けるとディレクトリ）、`d` 削除、`r` 名前変更、`i` 詳細表示、`A` 一括オープン（後述）、`PgUp`/`PgDn`/`Home`/`End`、親へ戻る `Backspace`/`←`/`-` です。ディレクトリが変わると自動で更新されます。壊れたsymlinkも表示され、`d` で削除できます。
- **検索** — `Ctrl+W` で検索UI。全マッチがハイライトされて `(現在/総件数)` が出ます。`Enter`/`Ctrl+N` と `Ctrl+P` でマッチ間を移動、`↑`/`↓` で検索履歴を、正規表現/大文字小文字/単語単位のトグルごと呼び戻せます（セッションをまたいで保持）。UI内のトグルは `Ctrl+R` 正規表現/リテラル、`Ctrl+S` 大文字小文字区別、`Ctrl+W` 単語単位。単語単位は日本語や `C++`、`-foo` のような記号終わりの語にも効きます。置換は `\1` 等の後方参照に対応し、正規表現モードでは置換文字列の `\n` が改行になります（リテラルモードでは2文字のまま）。一括置換は `Ctrl+A`。確認では件数・モード・`'old' -> 'new'` が表示されます。読み取り専用タブやVim normalモードでも検索は開けます（置換は読み取り専用では不可）。`(a+)+$` のような重いパターンは時間上限で打ち切るので、エディタごと固まることはありません。UIのマッチ件数は10,000件まで。
- **ファイル横断検索** — `:grep [-r] [-s] [-w] <語>` でカレントディレクトリ以下を検索して、選んだマッチへジャンプします。デフォルトはリテラル・大文字小文字を区別しません。ripgrepがあれば候補行の列挙に使いますが、最終的な判定と対象ファイルの絞り込みはどちらの経路でもPythonのパターンでパス順に行うので結果は一致します（方言差が出得る正規表現は最初からPython走査）。長い形式 `--regex` / `--case-sensitive` / `--whole-word` も使えて、短いフラグは `-rsw` のようにまとめられます。フラグのような語をそのまま探すときは `:grep '-r'` と引用してください。`.env*`、バイナリ、隠しファイル、シンボリックリンク、`node_modules`、1MB超のファイルは除外。`.gitignore` はデフォルトで尊重します（`respect_gitignore`）。結果は500マッチまで。
- **スニペット** — トリガー語を打ってTab（または `:snippet`）。`$1`/`$0` がタブストップで、同じ番号の出現は入力に合わせて同期します。`$$` と `\$` はリテラルの `$`、`${1|a,b|}` の選択肢は先頭が展開され、`${1:${2:x}}` のような入れ子のデフォルトは内側のデフォルトに平坦化されます。変数（`$TM_FILENAME`）と変換（`${1/regex/format/}`）は未対応で、そのままリテラルとして残ります。組み込みは合計186件で、15言語分と `common`（下に一覧）。configの `snippets` で自作もできます。Tabで展開したくない場合は `snippet_tab_expand` を `false` にしてください。`todo` のようなコメント系は言語のコメント記法に合わせて展開されます。
- **Git** — ブランチ名とファイル状態（`~` 変更あり、`+` 新規）が表示され、`Ctrl+D` で現在のファイルの差分、`:blame` で行ごとのblameを読み取り専用タブに開けます（タブバーでは `blame:<ファイル名>` と表示されるので、元のファイルと見分けがつきます。差分/CSV/AIのタブも同様に `diff:` / `csv:` / `ai:` が付きます）。
- **セッション復元** — スタート画面の `[^R] Restore Session` で、前回のタブ・カーソル位置・ピン状態を戻せます（エディタ内では `:restore`）。復元は今のタブへのマージなので、未保存のタブが消えることはありません。configの `session_restore` は `true`（デフォルト、スタート画面で選択）、`"auto"`（ファイル指定なしの起動時に自動復元）、`false`（保存も復元もしない）。
- **ディレクトリをまとめて開く** — `:openall` でカレントディレクトリのファイル全部をタブで開きます（`:openall <dir>` で別のディレクトリ、`-r` で再帰）。隠しファイル、`.env*`、バイナリ、シンボリックリンク、1MB超のファイルは除外。再帰時は `node_modules` 等も除きます。既に開いているファイルは重複させず、50件を超える時は確認します（上限500件・合計32MB、超えたら開きません）。`-r` の長い形式は `--recursive` です。ファイルエクスプローラー（サイドでもフルスクリーンでも）では `A` が再帰なし版で、ディレクトリを選択していればその中を、ファイルを選択していれば今表示しているファイル全部を開けます（検索で絞り込み中は表示中の分だけ）。`..` や `.git` 等の除外ディレクトリ、シンボリックリンクのディレクトリでは開けません。1件以上開けばエディタへ移り、開けるものがない時やキャンセルした時はエクスプローラーに留まります。
- **タブまわり** — `:pin` でピン留め（閉じるときに確認が入ります）、`:tabmove <位置>` / `:moveleft` / `:moveright` で並び替え。最近開いたファイルはスタート画面と `:recent` に出ます。`:ff` はファイル名のあいまい検索で開くやつです。タブは通常上部のバーに出ますが、`:tablayout vertical` で左側に縦並びにできます（切り替えは保存され、`:tablayout` だけでもトグルします）。列の幅は `vertical_tab_width`（デフォルト20、configの範囲は8〜40、画面幅の1/3で頭打ち）で、編集領域を20列残せない狭い端末では上部バーに戻ります。番号・ピン留め `[P]`・未保存 `*`・git状態 `~`/`+` は上部バーと同じ表示で、アクティブタブが見えるよう縦スクロールします。
- **編集の小物** — `Alt+↑/↓` で行移動、`Alt+Shift+↑/↓` で行複製。括弧とクォートは自動で閉じて、対応する括弧がハイライトされます。ステータスバーには文字数（総数と、選択中は選択範囲分）が出ます。マルチカーソル: `Ctrl+Alt+↑/↓` で上下にカーソル追加、`Alt+N` でカーソル位置の単語を選択してから押すたび次の同一単語を追加（`Ctrl+D` は従来通りGit差分）、`Alt+R` で矩形選択開始（矢印で矩形を拡張。入力は各行の矩形範囲を置換し、短い行は空白で埋めます）。文字入力・Backspace/Delete・Enter・矢印/Home/End・Shift+矢印・コピー/カット/ペーストは全カーソルに効き、undoは1操作としてまとまります。貼り付けテキストの行数がカーソル数と一致する場合は1行ずつ配分するので、矩形コピーはそのまま貼り戻せます。ステータスバーに `MC:<数>`（矩形中は `RECT:<行数>`）と出て、`Esc` で単一カーソルに戻ります。マウスは捕捉しないので、ターミナルのテキスト選択はそのまま使えます。自動保存もありますがデフォルトはOFF（`autosave`、`autosave_interval`）。
- **画面分割** — `:vsplit`（`:split` でも可）で編集領域を左右2ペインに分け、それぞれ別のタブを表示・編集できます。アクティブペインはタイトルバーの `●` とヘッダーの `[EDT L]` / `[EDT R]` で分かります。引数なしだと右ペインに次のタブ（タブが1つだけなら同じバッファ）、`:vsplit 2` で2番のタブ、`:vsplit file.py` でそのファイルを開いて反対ペインに出します（空白入りパス可。数字だけのファイル名は `./2` のように）。分割中に `:vsplit` だけ打つとペイン移動、`:vsplit <タブ|ファイル>` は反対ペインへ読み込みます。ペイン移動は `Ctrl+\` / `Alt+|` / `F6` / `:pane [left|right]`、`:splitclose` でアクティブペインを閉じ、`:only` でアクティブペインだけ残します（タブ自体は閉じません。タブを閉じるのは従来通り `Ctrl+X` / `:close`）。同じバッファを両ペインに出してもカーソルとスクロールは独立です。タブ切替・ファイルを開く・検索・保存はアクティブペインに対して効きます。エクスプローラーは両ペイン20列を保てるよう縮み、それでも足りない狭い端末では分割表示だけ隠れて（状態は保持）広くなると戻ります。分割状態はセッションに保存されません。
- **カーソル行と現在の関数** — カーソル行の背景が強調されます（`highlight_cursor_line`、デフォルトON。色は `cursor_line_text` / `cursor_line_bg` で、シンタックスの前景色・検索マッチ・選択範囲が優先されます）。ステータスバーには今いる関数/クラス名が `fn:<名前>` と出るので（`show_current_function`、デフォルトON）、ブレッドクラムを切っても見えます。判定はPython、JavaScript/TypeScript（メソッドやアロー関数含む）、Go、C/C++、Java、Rust、Ruby、PHP、Lua、shellなどに対応しています。
- **ミニマップ** — `:minimap` で右端に全体の縮小表示。デフォルトOFFで、切り替えは保存されます。`minimap_width` のデフォルトは12（configの範囲は2〜50）ですが、実際の幅は画面幅の1/4で頭打ちで、その上限が2列未満になる狭い端末では表示されません。
- **Vimモード** — モーダル編集が使えます（configの `vim_mode`、または `:set vim_mode true`）。相対行番号は `Ctrl+U`。
- **ビルド&実行** — `Ctrl+B` で、未保存なら保存してから、現在のファイルを統合ターミナルで実行します。拡張子ごとの実行コマンドが17言語・22拡張子分あります（C++の `.cpp`/`.cc`、TypeScriptの `.ts`/`.tsx`、シェルの `.sh`/`.bash`、Kotlinの `.kt`/`.kts`、Elixirの `.ex`/`.exs` はそれぞれ同じコマンドです）。プラグインで追加もできます。
- **マクロとプラグイン** — 小さなマクロ言語CAFFEINE（後述）と、`~/.caffee_setting/plugins/` のPythonプラグイン。
- **AIコマンド** — `:gemini`、`:openai`、`:claude` でAIに質問できます。コンテキストとして送られるのは選択範囲がある時だけで、選択がなければプロンプトだけが送られます。バッファ全体は送られません。APIキーが要ります。設定の項を参照。
- **LSP（PythonとGo）** — 言語サーバー（Python: `basedpyright-langserver`、`pyright-langserver`、`pylsp` の順で検出。Go: `gopls`）が入っていれば、言語ごと・プロジェクトルートごとに自動で使います（PythonとGoのタブを同時に開けば両サーバーが並行して動きます。Goのルートは一番近い `go.work` / `go.mod`、無ければファイルのあるディレクトリ）。Goの補完は候補確定時に自動importの編集も当てます。診断はいつものインライン表示、`F12`（`:definition`）で定義ジャンプ、`Alt+H`（`:hover`）で型・ドキュメントをステータスバーに表示、`F2`（`:rename`）でカーソル位置のシンボルをファイル横断リネーム、`Shift+F12`（`:references`）で参照一覧からジャンプ、`Alt+A`（`:codeaction`。`Alt+Enter`も別名として使えますが、ターミナルに全画面切替で取られる場合があります）でカーソル位置・選択範囲のコードアクション（クイックフィックス、リファクタ、import整理）一覧、補完候補もサーバーから来ます（予測変換が先に出て、サーバーの応答で差し替わります）。リネームとコードアクションの編集は、適用前に全体を検証し、重なりや範囲外があれば何も適用せず中止します。リネームはファイル数・箇所数を確認してから適用し、開いているバッファはその場で編集（undo可、未保存変更は保持）、開いていないファイルはディスクへ書き込みます。ファイルの作成・リネーム・削除を含む編集は未対応で、メッセージを出して中止します。有効な間はステータスバーに `LSP:<サーバー名>` と出ます。サーバーが見つからない言語では、初回だけ「インストールしますか？」と確認します（PythonはPyPIの `python-lsp-server` を専用venvへ、Goは `go install` で `gopls` を。Goの方はGo toolchainが別途必要です）。保存先は `~/.caffee_setting/lsp/<言語>/` で、PATHは汚しません。承諾したときだけダウンロードし、バックグラウンドで入れて、再起動なしで有効になります。断った言語は `lsp_install_declined` に記録され二度と聞かれませんが、`:lsp install [python|go]` で後から入れられます。`:lsp uninstall [python|go]` は管理フォルダのサーバーだけ消します（PATH上の既存サーバーは触りません）。検出順は `lsp_command` 上書き → 管理サーバー → PATH です。サーバーが無い、死んだ、応答しない場合は静かに従来方式（lint・予測変換・grepの定義候補）へ戻り、`LSP:off` と理由が一度だけ出ます（`:lsp` で現在の状態を確認できます）。LSP診断が有効な間は `:lint` / 自動lint は二重表示防止のため動きません。無効化は `"lsp_enabled": false`。サーバー指定の `lsp_command` は、文字列なら従来通りPython用（`"lsp_command": "pyright-langserver --stdio"`）、辞書なら言語別（`"lsp_command": {"python": "pylsp", "go": "gopls"}`。空文字の言語は無効化）です。

ブレッドクラムバーにはファイルパスと、今いる関数/クラスが出ます。同じ名前はステータスバーにも `fn:<名前>` と出るので（下の `show_current_function` 参照）、ブレッドクラムを切っても消えません。Nerd Fontがあればアイコンもまともに出ます。入っていない場合はインストールを手伝う表示が出ます。

### 組み込みスニペットのトリガー一覧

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

## キーバインディング

| キー | 動作 |
|------|------|
| `Ctrl+O` | 保存 |
| `Ctrl+X` | タブを閉じる |
| `Alt+X` | エディタを終了（未保存・ピン留めタブはまとめて確認） |
| `Ctrl+S` | 新規タブ / スタート画面 |
| `Ctrl+L` | 次のタブ |
| `Ctrl+Z` / `Ctrl+R` | Undo / Redo |
| `Ctrl+K` | カット（行または選択範囲） |
| `Ctrl+C` / `Ctrl+V` | コピー / ペースト（システムクリップボード） |
| `Ctrl+Y` | 行を削除 |
| `Ctrl+/` | コメント切り替え |
| `Alt+↑/↓` | 行を移動 |
| `Alt+Shift+↑/↓` | 行を複製 |
| `Ctrl+W` | 検索（UI内では `Ctrl+W` 単語単位、`Ctrl+R` 正規表現、`Ctrl+S` 大文字小文字、`Ctrl+N`/`Ctrl+P` 次/前のマッチ、`Ctrl+A` 一括置換） |
| `Ctrl+G` | 行番号へジャンプ |
| `Ctrl+Q` / `Ctrl+E` | 行頭 / 行末 |
| `Ctrl+A` | 全選択 / 選択解除 |
| `Ctrl+6` | マークを設定/解除 |
| `Ctrl+F` | ファイルエクスプローラー |
| `Ctrl+N` | 統合ターミナル |
| `Esc` | エクスプローラー/ターミナル/設定/プラグインマネージャーからエディタに戻る（キーバインド表示設定からは設定画面へ。設定値の編集中はまず編集をキャンセル） |
| `Shift+↑` | エクスプローラー/ターミナル/フルスクリーンエクスプローラーからだけエディタに戻る。設定画面やプラグイン画面では効かないので `Esc` を使う。エディタ内では選択範囲を広げる/縮める |
| `Ctrl+U` | 相対行番号 |
| `Ctrl+T` | テンプレート挿入 |
| `Ctrl+B` | ビルド/実行 |
| `Ctrl+D` | 現在のファイルのGit差分 |
| `Ctrl+P` | コマンドモード（スタート画面ではプラグインマネージャー） |
| `F12` / `Alt+H` | LSP定義ジャンプ / ホバー（Python/Go） |
| `F2` | LSPリネーム（Python/Go。`:rename`） |
| `Shift+F12` | LSP参照検索（Python/Go。`:references`） |
| `Alt+A` | LSPコードアクション（Python/Go。`:codeaction`。`Alt+Enter`は別名だがターミナルに全画面切替で取られる場合あり） |
| `Ctrl+Alt+↑/↓` | 上下にカーソル追加（マルチカーソル） |
| `Alt+N` | 単語選択→次の同一単語を追加（マルチカーソル） |
| `Alt+R` | 矩形選択の開始/終了（矢印で拡張） |
| `Esc`（マルチカーソル中） | 単一カーソルに戻る |

## コマンドモード

`Ctrl+P` を押してコマンドを入力し、Enter。Tabでコマンド名を補完できます。候補が複数ある時は共通部分まで補完して候補をステータスバーに並べ、Tabを押すたびに候補を巡回します（Shift+Tabで逆順）。引数も補完します。`open`/`saveas`/`macro`/`openall` のファイルパス、スニペット名、設定キー、テンプレート名などです。ファイル引数では、巡回でディレクトリを選んだ状態でTabを押すとその中へ降ります（Shift+Tabで逆順巡回）。`:openall` の補完は受け付けるディレクトリだけを候補に出します。

| コマンド | エイリアス | 説明 |
|----------|-----------|------|
| `open <file>` | `o` | ファイルを開く（既に開いていればそのタブへ切り替え） |
| `save` | `w` | 保存 |
| `saveas <file>` | | 名前を付けて保存 |
| `copy` / `paste` | | システムクリップボード |
| `close` | `q` | タブを閉じる |
| `quit` / `quitall` | `qa` / `qall` / `exit` | エディタを終了。未保存タブは最初にまとめて確認（全部保存 / 全部破棄 / キャンセル。キャンセルしてもタブは減りません） |
| `new` | | 空のタブを作る |
| `set <key> [val]` | | 設定変更。例: `set tab_width 2`、`set colors.header_bg RED`。`set <key>` で現在値を表示。リスト/dictの項目は丸ごと設定できません（色は `colors.<名前>` で1つずつ） |
| `reload` | | setting.json を再読み込み |
| `find [query]` | | 検索。バックスラッシュは保持（`find \d+`）、空白入りは引用符で囲む |
| `replace [old [new]]` | | 置換UIを開く。`<new>` 省略時は前回の置換文字列を引き継がず空になる。削除は `replace <old> ""` |
| `replaceall <old> <new>` | | 確認付き一括置換。`<new>` は必須（削除は `""`）。引数なしなら検索UIの状態を使う |
| `grep [-r] [-s] [-w] <query>` | | ディレクトリ以下を横断検索してマッチへジャンプ（長い形式 `--regex` / `--case-sensitive` / `--whole-word` も可） |
| `snippet [name]` | | スニペット展開（名前なしで一覧） |
| `pin` | | タブのピン留め/解除 |
| `tabmove <位置>` / `moveleft` / `moveright` | | タブの並び替え |
| `minimap` | | ミニマップ切り替え |
| `tablayout [horizontal\|vertical]` | | タブ配置（上部バー/左側の縦並び。引数なしでトグル、保存されます） |
| `vsplit [タブ番号\|ファイル]` | `split` | 左右2分割（引数なしで次のタブ、分割中ならペイン移動） |
| `splitclose` / `only` | | アクティブペインを閉じる / アクティブペインだけ残す（タブは閉じません） |
| `pane [left\|right]` | | 分割ペイン間のフォーカス移動（`Ctrl+\` / `Alt+\|` / `F6` でも可） |
| `restore` | | 前回セッションを復元 |
| `openall [-r\|--recursive] [directory]` | | ディレクトリ内のファイル全部をタブで開く |
| `recent` | | 最近開いたファイルから選ぶ |
| `ff [query]` | `fuzzy` | ファジーファイルオープン |
| `dup` / `moveup` / `movedown` | | 現在行の複製/移動 |
| `blame` | | Git blameを読み取り専用タブに表示（タブ名は `blame:<ファイル名>`） |
| `diff` | | Git差分を新しいタブに表示 |
| `upgrade` | | pipでCAFFEEを更新 |
| `undo` / `redo` | | |
| `goto [line]` | | 指定行へジャンプ（引数なしなら入力を求められる） |
| `next` / `prev` | `tabn` / `tabp` | タブ切り替え |
| `expw [width]` | `explorer_width` | エクスプローラーの幅（引数なしで現在値を表示） |
| `termh [height]` | `terminal_height` | ターミナルの高さ（引数なしで現在値を表示） |
| `delcomm` | `deletecomments` | バッファ内のコメントを全部消す（Markdown/JSONなどコメント記法のない言語では何もしない） |
| `template [lang]` | | 言語テンプレートを挿入（引数なしなら一覧から選択） |
| `macro <file>` | | CAFFEINEマクロを実行 |
| `csv` | | CSVを表形式でプレビュー |
| `sort [desc]` / `unique` / `join` / `trim` | | 選択行（なければ現在行）の変換：並び替え、重複行削除、1行に結合、行末空白除去 |
| `upper` / `lower` / `title` | | 選択範囲（なければ現在行）の大文字／小文字／タイトルケース変換 |
| `bookmark [next\|prev\|list]` / `bookmarks` | | 現在行のブックマーク切り替え（行番号欄に `*`）、ブックマーク間ジャンプ、一覧（一覧では `d` / Delete で選択中のブックマークを削除） |
| `jumpback` / `jumpforward` | | ジャンプ履歴を戻る／進む（grep・ブックマーク・問題一覧からのジャンプ） |
| `format` | | 言語ごとのデフォルトのフォーマッタで整形（ruff、prettier、gofmt等。`formatters` で上書き可） |
| `lint` / `problems` | | 言語ごとのデフォルトの lint を実行（`linters` で上書き可）、問題行に印（行番号欄に `!`、問題箇所に重大度色の下線、行末にメッセージ、カーソル行の診断はステータスバーにも表示。`show_diagnostics_inline` で切替）、一覧は出さず、`:lint` は件数と最初の問題行を赤いメッセージバーに数秒出すだけ、`:problems` で次の問題行へジャンプ（繰り返しで巡回、`:jumpback` で戻る） |
| `definition` / `def` | | カーソル位置の単語の定義へジャンプ（Python/GoはLSP、それ以外・失敗時はgrep候補。`F12`） |
| `hover` | | カーソル位置の単語の型・ドキュメント表示（LSP、Python/Go。`Alt+H`） |
| `rename` | | カーソル位置のシンボルをファイル横断リネーム（LSP、Python/Go。`F2`） |
| `references` | `refs` | カーソル位置のシンボルの参照一覧とジャンプ（LSP、Python/Go。`Shift+F12`） |
| `codeaction` | | カーソル位置・選択範囲のコードアクション一覧（LSP、Python/Go。`Alt+A`） |
| `multicursor [above\|below\|next\|rect\|clear]` | `mc` | マルチカーソル: 上下に追加、次の同一単語を追加、矩形選択、解除（`Ctrl+Alt+↑/↓`、`Alt+N`、`Alt+R`、`Esc` と同じ） |
| `lsp` | | LSPの状態表示（サーバー名、または使えない理由） |
| `lsp install [python|go]` / `lsp uninstall [python|go]` | | `~/.caffee_setting/lsp/` 配下の管理サーバーの導入/削除（言語省略時は現在のファイルの言語） |
| `record start\|stop\|play\|save [name]` | | 編集操作を記録して再生、または `.caffeine` マクロとして保存 |
| `gemini` / `openai` / `claude [prompt]` | | AIへ質問。選択範囲があればそれをコンテキストに送る（バッファ全体は送らない）。プロンプト省略時は入力を求められる |

## 設定

設定は `~/.caffee_setting/setting.json` にあります。直接編集してもいいし、設定マネージャーからでも変えられます。スタート画面で `Ctrl+S` を押して `2`（`[2] Choice setting`）です。エディタ内では `Ctrl+S` がまず新規タブ/スタート画面を開くので、そこで改めて `Ctrl+S` です。だいたいの項目は `:set` でもその場で変更できます。設定マネージャーではSpaceで真偽値を切り替え、Enterで数値/文字列を編集、`^O` で保存、`Esc` で戻ります（`Shift+↑` は効きません）。`colors` / `snippets` / `templates` は設定マネージャーに項目がなく、`displayed_keybindings` は `Keybindings...` 項目から編集します。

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

よく触る項目:

- `session_restore` — `true`（スタート画面で選択）、`"auto"`、`false`。設定画面ではSpaceで manual/auto/off を巡回
- `show_minimap` / `minimap_width` — ミニマップの表示と幅（デフォルト12、configの範囲は2〜50。ただし実際の幅は画面幅の1/4で頭打ちで、上限が2未満なら表示されません）
- `highlight_cursor_line` / `show_current_function` — カーソル行の強調とステータスバーの `fn:<名前>` 表示（どちらもデフォルト `true`。`:set highlight_cursor_line false` 等や設定画面で切替）
- `tab_layout` / `vertical_tab_width` — `"horizontal"`（デフォルト、上部バー）か `"vertical"`（左側に縦並び）。`:tablayout` で切り替えて保存されます。列の幅はデフォルト20（configの範囲は8〜40、画面幅の1/3で頭打ち。狭すぎる端末では上部バーに戻ります）
- `snippets` — `{"common": {トリガー: 本文}, "<言語>": {...}}`。言語固有の定義がcommonを上書きします
- `vim_mode` — モーダル編集。`:set vim_mode true` で即時反映
- `autosave` / `autosave_interval` — デフォルトOFF、間隔は秒
- `auto_close_brackets`、`enable_predictive_text`、`auto_indent` — 編集まわりの補助
- `check_updates` — 起動時のPyPI確認（成功したら24時間は再確認しない。失敗時は通知して、約1時間空けて起動し直したときに再確認）
- `keep_search_highlight` — 検索を閉じた後もハイライトを残す
- `explorer_show_details` — エクスプローラーでサイズと更新日時を表示
- `displayed_keybindings` — フッターに出すキー表示（設定画面の `Keybindings...` か、setting.jsonのリストで編集）
- `colors` — UIの色。`:set colors.header_bg RED` で個別変更できます（設定画面にcolors項目はありません）。保存は設定画面の `^O` か setting.json の直接編集で。上の例は一部だけで、`error_*`、`linenum_*`、`selection_*`、`zenkaku_bg`、`ui_border`、`explorer_dir` / `explorer_file`、`terminal_bg`、`tab_active_*` / `tab_inactive_*`、`breadcrumb_*`、`search_*` / `active_search_highlight_bg`、`cursor_line_text` / `cursor_line_bg` といったキーもあります。書いた分だけデフォルトに重ねて適用されるので、変えたいものだけ書けば大丈夫です。`templates` も同じ仕組みです（組み込みは19件で、例は2件だけ）
- その他の項目: `backup_subdir`（`"backup"`、`~/.caffee_setting/` の下）、`show_splash` / `start_screen_mode`（どちらも `true`。どちらかを切るとスタート画面自体が出なくなり、フルスクリーンエクスプローラーやプラグイン/設定への入口もなくなります）、`splash_duration`（500ミリ秒。ファイル指定時の非対話スプラッシュ用）、`show_startup_time`（`false`）、`explorer_width`（50）/ `terminal_height`（7）、`explorer_icon_theme`（`"nerd_font"` か `"emoji"`）、`show_explorer_default` / `show_terminal_default`（どちらも `true`）、`show_relative_linenum`（`false`）、`show_breadcrumb`（`true`）、`show_char_count`（`true`）、`snippet_tab_expand`（`true`）

- `respect_gitignore` — `:grep` / `:ff` / `:openall` で `.gitignore` 対象を除く（デフォルト `true`）
- `use_editorconfig` — `.editorconfig` からインデント幅／スタイル、改行、行末空白・末尾改行、（新規ファイルの）文字コードを読む（デフォルト `true`）
- `auto_reload_external` — ファイルが外部で変わったとき、未編集のタブは自動再読み込み、編集中のタブは通知のみ（デフォルト `true`）
- `trim_trailing_whitespace_on_save` / `ensure_final_newline_on_save` — 保存時の整形（どちらもデフォルト `false`。EditorConfig でファイルごとに有効化できる）
- `format_on_save` / `formatters` / `linters` — 拡張子・言語ごとの外部ツール。対応言語にはデフォルトがあるので、ツールが入っていれば設定なしで使えます: Python は ruff、JavaScript/TypeScript/JSON/HTML/CSS/Markdown は prettier + eslint/stylelint/htmlhint/markdownlint、C/C++ は clang-format + clang-tidy、Go は gofmt + go vet、Rust は rustfmt + cargo clippy、Java は google-java-format、Ruby は rubocop、PHP は php-cs-fixer + phpstan、シェルは shfmt + shellcheck、Lua は stylua + luacheck、Perl は perltidy + perlcritic、Kotlin は ktlint、Swift は swift-format + swiftlint、Dart は dart format/analyze、Elixir は mix format + credo、Makefile は mbake。ツールが入っていなければ通知するだけで、保存は止まりません。拡張子・言語ごとに上書き（例: `"formatters": {".py": "black -"}`、`"formatters": {"python": "black -"}`）や、`""` / `false` / `null` でデフォルトの無効化もできます。`{filename}` がなければ標準入力→標準出力、あればツールがファイルを書き換える形。`:format` で手動実行、`:lint` で診断、`:problems` で次の問題行へ
- `auto_lint_interval` — 自動lintの間隔（秒）。例: `"auto_lint_interval": 5`（または `:set auto_lint_interval 5`）。デフォルトは `0`（オフ）。設定すると、編集が止まって少し経ってから、その間隔に1回まで背景で現在のファイルをチェックします。未保存の変更も同じフォルダの一時コピーでチェックするので保存は不要で、入力が止まることもありません。赤いメッセージバーは結果が変わったときだけ出ます。`0` に戻すとオフになります
- `keybindings` — アクションのキーを別のキーへ移動。例: `"keybindings": {"save": "^S", "quit_editor": "M-q", "search": "F5"}`（`^X`/`Ctrl+X`、`M-x`/`Alt+x`、`F1`〜`F12`、`S-F12`/`Shift+F12`、単一文字）。追加ではなく置き換えで、例えば `save` を `^S` に移すと既定の `^O` では保存できなくなります。フッター表示も新しいキーに追随します
- `lsp_enabled` / `lsp_command` / `lsp_install_declined` — Python/Go用LSP（デフォルトON。サーバーが無ければ初回だけ `~/.caffee_setting/lsp/` への導入を確認します）。`lsp_command` でサーバーを明示指定できます。文字列はPython用（例: `"lsp_command": "pylsp"`）、辞書は言語別（例: `"lsp_command": {"go": "gopls"}`。空文字はその言語を無効化し、導入確認も出しません）。`lsp_install_declined` は導入確認を断った言語のリストで、その言語は二度と聞かれません（`:lsp install` は使えます）
- ファイルは文字コード自動判定（UTF-8、BOM、Shift_JIS、EUC-JP、UTF-16/32）で読み、保存も同じ符号化で書き戻す。UTF-8以外はステータスバーに表示される

数値項目は安全な範囲に丸められるので、打ち間違えても起動できなくなることはありません。

AIコマンドを使う場合は、`~/.caffee_setting/ai_api.json` にAPIキーを書いてください。

```json
{
  "gemini_api_key": "あなたのGoogle_GeminiのAPIキー",
  "openai_api_key": "あなたのOpenAIのAPIキー",
  "claude_api_key": "あなたのAnthropic_ClaudeのAPIキー"
}
```

`:openai このコードを説明して` のように直接渡しても、引数なしで実行してプロンプトを入力してもOKです。選択範囲があればそれがコンテキストとして送られます。選択がなければバッファからは一切送られないので、コードを見せたい時は先に選択してください。デフォルトのモデルは `gemini-3.5-flash-lite`、`gpt-4o-mini`、`claude-haiku-4-5-20251001` で、同じファイルに `gemini_model`、`openai_model`、`claude_model` を書けば変えられます。

## CAFFEINEマクロ

CAFFEINEは、エディタ操作をスクリプト化するための小さなマクロ言語です。`.caffeine` ファイルを `:macro <file>` で実行します（カレントディレクトリ、次に `~/.caffee_setting/macros/` を探します。`.caffeine` の拡張子は省略できます）。

| 構文 | 意味 |
|------|------|
| `# comment` | 無視される |
| `:command` | エディタコマンドを実行 |
| `MOVE <y> <x>` | カーソル移動（0始まり。`MOVE 0 0` が左上） |
| `INSERT "text"` | カーソル位置に挿入 |
| `TYPE "text"` | 1文字ずつ打つように挿入 |
| `WAIT <ms>` | 一時停止 |
| `COMMAND "cmd"` | `:command` と同じ |
| `SET <var> <expr>` | 変数に代入 |
| `IF <expr>` … `ELSE` … `ENDIF` | 条件分岐 |
| `LOOP <count>` … `ENDLOOP` | 繰り返し |

変数は `{name}` で展開されます。`:` コマンドの中でも使えます。

```caffeine
SET i 1
LOOP 5
  INSERT "Line {i}\n"
  SET i i + 1
ENDLOOP

SET x 10
IF x > 5
  INSERT "xは5より大きいです\n"
ELSE
  INSERT "xは5以下です\n"
ENDIF
```

## プラグイン

`~/.caffee_setting/plugins/` にPythonスクリプトを置くと読み込まれます。`_` で始まるファイルはプラグインとしては読み込まれず、共通モジュール置き場です（プラグインから `import _helper` のように import できます）。有効/無効はプラグインマネージャー（スタート画面で `Ctrl+P`。戻るのは `Esc` で、`Shift+↑` は効きません）から。切り替えはファイルを `plugins/disabled/` へ移す/戻すだけなので、反映は次回起動時で、その場では効きません。プラグインは `init(editor)` を定義して、キーバインドや `:` コマンドの登録、シンタックスハイライトのルール追加、ビルドコマンドの追加、バッファ操作、ステータスバーへの表示などができます。読み込みエラーは成功通知に隠れず、ステータスバーに出ます。詳しくは[PLUGINS_ja.md](PLUGINS_ja.md)。

他のドキュメント: [TECHNICAL_ja.md](TECHNICAL_ja.md)（アーキテクチャとマクロエンジン）、[Nuitka_Step.md](Nuitka_Step.md)（単体バイナリ化）、[Setup_PATH.md](Setup_PATH.md)（PATH設定）。

## トラブルシューティング

- **色や文字が崩れる** — ターミナルが256色とUTF-8に対応しているか確認してください。iSHではCAFFEEが互換性のある `TERM` を自分で設定しようとします。
- **保存やバックアップでエラー** — `~/.caffee_setting/` の権限を確認してください。
- **統合ターミナルが動かない** — `pty` が必要です。LinuxとmacOSでは標準で使えます。

## 開発

コードは「いつ追加したか」ではなく「何をするか」で分けています。「新機能置き場」のようなファイルは置きません。新機能はいずれ新しくなくなるので、そういう名前のファイルは時間で腐ります。名前は中身を表すものにしてください。テストファイルも同じで、作業した日付や修正ラウンドではなく、対象の機能で名前を付けます（古いテストには作業時期ベースの名前が残っていますが、新しく書くものはこの方針で）。

置き場所の目安:

- タブやバッファ、キー処理、コマンドなど、エディタの状態と密に絡むものは本体の `caffee.py` に。
- 画面なしでテストできる、状態を持たないロジックは用途を表す名前のモジュールへ。ただし細かく割りすぎず、大まかな単位で。何でも入る置き場も作りません。

現在の構成（19モジュール）:

| ファイル | 中身 |
|----------|------|
| `caffee.py` | 本体。Editor、バッファ、キー処理、コマンド、ペイン管理 |
| `caffee_search.py` | 検索・置換のマッチング、`:grep`、検索履歴、blameのパース |
| `caffee_comments.py` | コメント削除（`:delcomm`） |
| `caffee_draw.py` | 描画（ミックスイン）と表示まわりの計算 |
| `caffee_snippets.py` | スニペットの定義と展開 |
| `caffee_text.py` | 表示幅、改行の分割、単語境界 |
| `caffee_files.py` | ファイル列挙、`:openall` の対象判定、パス判定 |
| `caffee_state.py` | 永続化（セッション、最近開いたファイル、設定の検証）とアップデート確認 |
| `caffee_command.py` | コマンドの引数パースとTab補完 |
| `caffee_tetris.py` | 隠しミニゲームの盤面ロジック |
| `caffee_project.py` | `.gitignore` と `.editorconfig` |
| `caffee_encoding.py` | 文字コード判定と書き戻し |
| `caffee_transform.py` | 選択範囲変換と保存時整形 |
| `caffee_external.py` | フォーマッタ／lint 連携 |
| `caffee_navigation.py` | ブックマークとジャンプ履歴 |
| `caffee_keybindings.py` | 設定でのキー割り当て変更 |
| `caffee_lsp.py` | LSPクライアント（言語レジストリ＋言語・ルート別クライアント管理。Python/Goの診断・定義・ホバー・補完・リネーム・参照検索・コードアクション、フォールバック付き） |
| `caffee_multicursor.py` | マルチカーソルと矩形選択のロジック（純粋関数。キー処理・描画は `caffee.py` / `caffee_draw.py`） |
| `caffee_constants.py` | バージョンと共有定数（パッケージングのバージョン取得先でもあります） |

配布はpipが主です。手動でコピーする場合は `caffee.py` だけでなく `caffee_*.py` 全部を同じ場所に置いてください。

テストは `tests/` にあります（執筆時点で875件）。バグ修正には回帰テストを付けます。実行は `python -m unittest discover -s tests`。

ブランチ運用: 作業PRは `develop` 宛て、リリースは `develop` から `main` への別PRです（`main` にタグを打つとPyPIへ自動で出ます）。大きな機能は長期のbetaブランチで育てます。その間も細かい修正は `develop` に入れ、定期的にbetaへ取り込み、安定したらbetaを `develop` に合流させます。

## コントリビューション

PR歓迎です。`main` への直接pushはしないでください（タグを打つとPyPIへ自動で出ます）。`develop` からブランチを切って、`develop` 宛てにPRをお願いします。

## ライセンス

GPLv3です。[LICENSE](LICENSE)を参照してください。
