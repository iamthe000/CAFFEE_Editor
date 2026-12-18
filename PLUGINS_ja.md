# CAFFEE プラグイン開発ガイド (PLUGINS_ja.md)

CAFFEEは、Pythonスクリプトを使用してエディタの機能を拡張できるプラグインシステムを備えています。

---

## 1. プラグインの構成

プラグインは `~/.caffee_setting/plugins/` ディレクトリに配置された `.py` ファイルです。
CAFFEEの起動時に、このディレクトリ内の各ファイルがファイル名順にロードされ、定義されている `init(editor)` 関数が呼び出されます。`init` がないファイルは読み込まれず、その旨がステータスバーに出ます。

`_` で始まるファイル名のものはプラグインとしてロードされません。共通モジュールや下書きを置くのに使えます。プラグインのディレクトリは `sys.path` の末尾に足されるので、共通モジュールは普通に import できます。

```python
# ~/.caffee_setting/plugins/_helper.py
VALUE = 42
```

```python
# ~/.caffee_setting/plugins/my_plugin.py
import _helper

def init(editor):
    editor.set_status(f"helper value: {_helper.VALUE}")
```

プラグイン同士も、ファイル名で import できます（`import other_plugin`）。ただし標準ライブラリと同名のファイル（`json.py` など）は、本体の import を壊さないよう、その名前では import できません。名前を変えてください。

読み込みに失敗したプラグイン（import エラーや `init` 内の例外）は、途中まで登録したキーバインドや設定も含めて巻き戻され、エラーがステータスバーに出ます。他のプラグインの読み込みは続きます。

### init の時点で使えるもの

`init(editor)` が呼ばれる時点で、`editor.config` は `setting.json` の値を反映済みで、`editor.commands`（組み込みコマンド表）も構築済みです。一方、タブやバッファはまだ作られていません。バッファを触る処理は、`bind_key` や `register_command` のコールバック側に書いてください。

### 基本構造
```python
def init(editor):
    # ここに拡張処理を記述します
    editor.bind_key(ord('a'), lambda ed: ed.set_status("a!"))
```

---

## 2. API リファレンス

`init` 関数に渡される `editor` オブジェクトを通じて、以下のメソッドを利用できます。どれも、登録できたら `True`、できなかったら `False` を返し、理由がステータスバーに出ます。

### 2.1 キーバインドの登録
- **`bind_key(key_code, func)`**
    - 指定したキーに、エディタインスタンスを受け取る関数 `func(editor)` を割り当てます。
    - キーは `curses` の定数、`ord('a')` などの文字コード、1文字の文字列（`'a'`）、制御コード（Ctrl+Sなら `19` = `ord('s') - 96`）で指定します。
    - エディタ画面では、組み込みのキー処理や文字入力よりプラグインのバインドが優先されます。`ord('a')` に割り当てれば `a` は入力されず、Ctrl+S（`19`）に割り当てれば新規タブの代わりにプラグインが呼ばれます。Vim normal モードでも同じです。うっかり本文入力に必要なキーを奪わないよう注意してください。
    - 検索UIやエクスプローラー、設定画面など、エディタ画面以外のペインでは呼ばれません。Alt+文字や一部の特殊キー（Shift+矢印など）は、本体の振り分けが先に走るため割り当てても呼ばれない場合があります。無難なのは `curses.KEY_F5` のような空いているキーです。

### 2.2 コマンドの登録
- **`register_command(name, func)`**
    - コマンドモード（Ctrl+P）の `:name` コマンドを登録します。`func` は `func(editor, *args)` の形で呼ばれます（引数は空白区切りで渡ります）。
    - Tab 補完の候補にも出ます。
    - 組み込みコマンドや他のプラグインと同名の場合は登録されません（黙って上書きはしません）。

### 2.3 シンタックスルールの登録
- **`register_syntax_rule(lang_name, rule_dict)`**
    - 新しい言語のシンタックスハイライトを定義します。
    - `rule_dict` には `extensions`（`.` 付き拡張子のリスト。必須で、これがないと登録されません）、`keywords`（正規表現）、`comments`、`strings`、`numbers`、`symbol_pattern` を含めます。コメント切り替え（Ctrl+/）にも効かせたい場合は `line_comment`（例: `"//"`）も入れてください。

### 2.4 ビルドコマンドの登録
- **`register_build_command(extension, command)`**
    - 特定の拡張子のファイルに対するビルド/実行コマンド（`Ctrl+B`で使用）を登録します。拡張子は `.py` のように `.` 付きで渡してください（`.` がないと登録されません）。
    - `command` 内で使えるプレースホルダは `{filename}`（ファイルパス）と `{base}`（拡張子を除いたパス）の2つです。それ以外の `{...}` を書くと実行時にエラーになります。

### 2.5 テンプレートの登録
- **`register_template(language, template_string)`**
    - `Ctrl+T` で挿入できる新規ファイル用のテンプレートを登録します。
    - `setting.json` の `templates` に同じ言語があれば、そちらが優先されます（プラグイン登録でユーザー設定を上書きしません）。

### 2.6 設定項目の登録
- **`register_config(key, default_value)`**
    - プラグイン独自の設定項目を登録します。`setting.json` に同じキーがあればそちらの値が優先され、なければここで渡したデフォルトが使われます。設定画面にも項目として出ます（真偽値・数値・文字列の場合）。
    - 組み込み設定（`tab_width` など）と同名のキーは登録できません。
    - `setting.json` からキーを消して `:reload` すると、値は登録デフォルトに戻ります。

---

## 3. 実践例: 保存ショートカットを追加するプラグイン

以下は、F5キーで現在のファイルを保存するシンプルなプラグインの例です（時間で自動保存するものではありません。自動保存自体は設定の `autosave` / `autosave_interval` にあります）。

```python
import curses

def init(editor):
    def save_now(editor):
        if editor.modified and editor.filename:
            editor.save_file()
            editor.set_status("Saved.", timeout=2)

    editor.bind_key(curses.KEY_F5, save_now)
```

---

## 4. 旧 caffee_features からの import について

以前は、スニペットやバージョン比較などの補助関数が `caffee_features` という1つのモジュールにありました。今は用途別のモジュールに分かれています。

| 旧 import | 移行先 |
|---|---|
| `DEFAULT_SNIPPETS`、`expand_snippet` などスニペット関係 | `caffee_snippets` |
| `parse_version`、`sanitize_config` など永続化・更新確認 | `caffee_state` |
| 検索・`:grep` 関係 | `caffee_search` |
| コメント削除 | `caffee_comments` |
| コマンド引数パース・補完 | `caffee_command` |
| ファイル列挙・`:openall` 対象収集 | `caffee_files` |
| 表示幅・行分割 | `caffee_text` |
| 描画まわりの計算 | `caffee_draw` |
| 括弧対応・行操作・`UndoHistory` | `caffee`（本体） |

旧い `from caffee_features import DEFAULT_SNIPPETS` のような書き方は、互換用の再エクスポートで今も動きます。ただしこれは移行期間用で、3.0 で削除する予定です。新しく書くプラグインは移行先から直接 import してください。

---

## 5. プラグインの管理

- **有効化/無効化**: スタート画面で `Ctrl+P` を押して `Plugin Manager` を開くことで、各プラグインの有効/無効を切り替えられます（スタート画面はファイル指定なしの起動時、またはエディタで `Ctrl+S` を押して新規タブを開いたときに出ます）。無効化されたプラグインは `plugins/disabled/` サブディレクトリに移動され、有効化すると戻されます。切り替えが反映されるのは次回起動時で、実行中のエディタではその場では効きません。戻るのは `Esc` です（`Shift+↑` はこの画面では効きません）。
- `_` で始まるファイルは共通モジュール扱いなので、Plugin Manager の一覧にも出ません。
- 同じ名前のファイルが `plugins/` と `plugins/disabled/` の両方にある場合、切り替えはできません（上書きで片方を消さないためです）。どちらかをリネームするか削除してください。
- **デバッグ**: プラグインでエラーが発生した場合、エディタのステータスバーにエラーメッセージが表示されます。読み込みエラーは「Loaded N plugins」の成功通知に隠れず、そちらより優先して出ます。詳細なトレースバックは標準エラー出力には出ないので（例外は捕まえてステータス表示に変えています）、プラグイン側で `traceback` をファイルに書くなどしてください。
