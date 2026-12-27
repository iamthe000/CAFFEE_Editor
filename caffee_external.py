"""外部フォーマッタ / lint コマンドとの連携。

コマンドは設定 (formatters / linters) で言語キーまたは拡張子ごとに
指定する。{filename} を含めばファイル名に置換し、含まなければ
標準入力へ本文を渡す形として扱う。シェルは経由しない。

設定が無い言語には、シンタックスハイライト対応言語向けの
デフォルト (DEFAULT_FORMATTERS / DEFAULT_LINTERS) を使う。
ツールが入っていない環境では「見つからない」と通知するだけで、
保存や編集は止めない。設定で空文字を指定するとその拡張子の
デフォルトを無効化できる。
"""
import os
import re
import shlex
import subprocess

FORMAT_TIMEOUT_SEC = 15
LINT_TIMEOUT_SEC = 30

# シンタックスハイライト対応言語のデフォルト。
# フォーマッタは原則 stdin -> stdout ({filename} 付きはファイル書き換え型)。
# prettier は {filename} を含むとファイル型と誤判定されるため
# --parser で言語を明示する。
DEFAULT_FORMATTERS = {
    ".py": "ruff format -",
    ".pyw": "ruff format -",
    ".pyi": "ruff format -",
    ".js": "prettier --parser babel",
    ".mjs": "prettier --parser babel",
    ".cjs": "prettier --parser babel",
    ".jsx": "prettier --parser babel",
    ".ts": "prettier --parser typescript",
    ".mts": "prettier --parser typescript",
    ".cts": "prettier --parser typescript",
    ".tsx": "prettier --parser babel-ts",
    ".json": "prettier --parser json",
    ".html": "prettier --parser html",
    ".htm": "prettier --parser html",
    ".vue": "prettier --parser vue",
    ".css": "prettier --parser css",
    ".scss": "prettier --parser scss",
    ".less": "prettier --parser less",
    ".md": "prettier --parser markdown",
    ".markdown": "prettier --parser markdown",
    ".c": "clang-format --assume-filename=main.c",
    ".h": "clang-format --assume-filename=main.h",
    ".cpp": "clang-format --assume-filename=main.cpp",
    ".cc": "clang-format --assume-filename=main.cpp",
    ".cxx": "clang-format --assume-filename=main.cpp",
    ".hpp": "clang-format --assume-filename=main.hpp",
    ".hh": "clang-format --assume-filename=main.hpp",
    ".hxx": "clang-format --assume-filename=main.hpp",
    ".go": "gofmt",
    ".rs": "rustfmt --edition 2021",
    ".java": "google-java-format -",
    ".rb": "rubocop -a --stdin main.rb --format quiet --stderr",
    ".php": "php-cs-fixer fix --using-cache=no --quiet {filename}",
    ".sh": "shfmt",
    ".bash": "shfmt",
    ".zsh": "shfmt",
    ".lua": "stylua -",
    ".pl": "perltidy -q",
    ".pm": "perltidy -q",
    ".kt": "ktlint --format {filename}",
    ".kts": "ktlint --format {filename}",
    ".swift": "swift-format -",
    ".dart": "dart format {filename}",
    ".ex": "mix format -",
    ".exs": "mix format -",
    ".mk": "mbake format {filename}",
    "makefile": "mbake format {filename}",
    "gnumakefile": "mbake format {filename}",
}

DEFAULT_LINTERS = {
    ".py": "ruff check --output-format=concise {filename}",
    ".pyw": "ruff check --output-format=concise {filename}",
    ".pyi": "ruff check --output-format=concise {filename}",
    ".js": "eslint --format unix {filename}",
    ".mjs": "eslint --format unix {filename}",
    ".cjs": "eslint --format unix {filename}",
    ".jsx": "eslint --format unix {filename}",
    ".ts": "eslint --format unix {filename}",
    ".mts": "eslint --format unix {filename}",
    ".cts": "eslint --format unix {filename}",
    ".tsx": "eslint --format unix {filename}",
    ".vue": "eslint --format unix {filename}",
    ".html": "htmlhint --format unix {filename}",
    ".htm": "htmlhint --format unix {filename}",
    ".css": "stylelint --formatter unix {filename}",
    ".scss": "stylelint --formatter unix {filename}",
    ".sass": "stylelint --formatter unix {filename}",
    ".less": "stylelint --formatter unix {filename}",
    ".md": "markdownlint {filename}",
    ".markdown": "markdownlint {filename}",
    ".c": "clang-tidy --quiet {filename}",
    ".h": "clang-tidy --quiet {filename}",
    ".cpp": "clang-tidy --quiet {filename}",
    ".cc": "clang-tidy --quiet {filename}",
    ".cxx": "clang-tidy --quiet {filename}",
    ".hpp": "clang-tidy --quiet {filename}",
    ".hh": "clang-tidy --quiet {filename}",
    ".hxx": "clang-tidy --quiet {filename}",
    ".go": "go vet {filename}",
    ".rs": "cargo clippy --quiet --message-format=short",
    ".rb": "rubocop --format emacs {filename}",
    ".php": "phpstan analyse --error-format=raw --no-progress {filename}",
    ".sh": "shellcheck --format=gcc {filename}",
    ".bash": "shellcheck --format=gcc {filename}",
    ".zsh": "shellcheck --format=gcc {filename}",
    ".lua": "luacheck --formatter plain --codes {filename}",
    ".pl": 'perlcritic --verbose "%f:%l:%c: %m\\n" {filename}',
    ".pm": 'perlcritic --verbose "%f:%l:%c: %m\\n" {filename}',
    ".kt": "ktlint {filename}",
    ".kts": "ktlint {filename}",
    ".swift": "swiftlint lint --quiet {filename}",
    ".dart": "dart analyze {filename}",
    ".ex": "mix credo --format=oneline {filename}",
    ".exs": "mix credo --format=oneline {filename}",
}


def _candidates(filename, syntax_name):
    ext = os.path.splitext(filename or "")[1].lower()
    candidates = []
    if ext:
        candidates += [ext, ext.lstrip(".")]
    base = os.path.basename(filename or "").lower()
    if base:
        candidates.append(base)
    if syntax_name:
        candidates.append(syntax_name)
    candidates.append("*")
    return candidates


def command_for(mapping, filename, syntax_name=None, defaults=None):
    """設定 dict から filename 用のコマンド文字列を選ぶ。

    キーは拡張子 (.py / py)、ファイル名 (makefile 等)、言語名、
    "*" の順に探す。ユーザー設定をデフォルトより優先し、
    ユーザー設定で空文字 / false / null のキーは
    「デフォルトも含めて無効」として扱う。
    """
    candidates = _candidates(filename, syntax_name)
    if isinstance(mapping, dict):
        for key in candidates:
            if key in mapping:
                value = mapping[key]
                if isinstance(value, str) and value.strip():
                    return value.strip()
                return None  # 明示的な無効化
    if isinstance(defaults, dict):
        for key in candidates:
            value = defaults.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _argv(command, filename):
    """コマンド文字列を argv にする。{filename} は置換する。"""
    uses_file = "{filename}" in command
    text = command.replace("{filename}", filename or "")
    try:
        argv = shlex.split(text)
    except ValueError:
        argv = text.split()
    return argv, uses_file


def run_formatter(command, text, filename=None, cwd=None):
    """フォーマッタを実行し (整形後テキスト, エラー) を返す。

    {filename} を含むコマンドはファイル自体を書き換える前提で、
    実行後にファイルを読み直す (呼び出し側は保存済みファイルで使う)。
    含まないコマンドは stdin → stdout。
    """
    argv, uses_file = _argv(command, filename)
    if not argv:
        return None, "Empty formatter command."
    try:
        proc = subprocess.run(
            argv,
            input=None if uses_file else text.encode("utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=FORMAT_TIMEOUT_SEC, cwd=cwd)
    except FileNotFoundError:
        return None, f"Formatter not found: {argv[0]}"
    except subprocess.TimeoutExpired:
        return None, f"Formatter timed out: {argv[0]}"
    except OSError as e:
        return None, f"Formatter error: {e}"
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        return None, f"Formatter failed ({proc.returncode}): {err[:200]}"
    if uses_file:
        try:
            with open(filename, "rb") as f:
                return f.read().decode("utf-8"), None
        except (OSError, UnicodeDecodeError) as e:
            return None, f"Formatter output unreadable: {e}"
    try:
        return proc.stdout.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "Formatter output is not UTF-8."


# file:line:col: message / file:line: message 形式。
# markdownlint の "file:line:col MD013 ..." (col の後が空白) も拾う。
_DIAG_RE = re.compile(
    r"^(?P<path>.+?):(?P<line>\d+)(?::(?P<col>\d+))?(?::|\s)\s*(?P<msg>.*)$")
# ruff/pyright の "path:line:col: CODE message" も上記で拾える。
# mypy の "path:line: error: message" も同様。
# dart analyze の "  error - path:line:col - message - code" 形式。
_DART_DIAG_RE = re.compile(
    r"^\s*(?:error|warning|info)\s+-\s+(?P<path>.+?):(?P<line>\d+)"
    r":(?P<col>\d+)\s+-\s+(?P<msg>.*?)(?:\s+-\s+\S+)?$")


def parse_diagnostics(output, base_dir="."):
    """lint 出力を [{path, line, col, message}] にする (line/col は0始まり)。"""
    results = []
    for raw in (output or "").splitlines():
        m = _DART_DIAG_RE.match(raw) or _DIAG_RE.match(raw.strip())
        if not m:
            continue
        path = m.group("path")
        # "Found 3 errors" のような集計行や URL を弾く
        if "://" in path or not m.group("msg"):
            continue
        if not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        results.append({
            "path": os.path.normpath(path),
            "line": max(0, int(m.group("line")) - 1),
            "col": max(0, int(m.group("col") or 1) - 1),
            "message": m.group("msg").strip(),
        })
    return results


def run_linter(command, filename=None, cwd=None):
    """lint を実行し (diagnostics, エラー) を返す。

    lint は問題があると非0終了するのが普通なので、終了コードでは
    失敗扱いにしない。コマンド自体が無い場合だけエラー。
    """
    argv, _uses = _argv(command, filename)
    if not argv:
        return [], "Empty linter command."
    try:
        proc = subprocess.run(
            argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=LINT_TIMEOUT_SEC, cwd=cwd)
    except FileNotFoundError:
        return [], f"Linter not found: {argv[0]}"
    except subprocess.TimeoutExpired:
        return [], f"Linter timed out: {argv[0]}"
    except OSError as e:
        return [], f"Linter error: {e}"
    output = proc.stdout.decode("utf-8", errors="replace")
    diagnostics = parse_diagnostics(output, cwd or ".")
    if not diagnostics and proc.returncode != 0 and output.strip():
        # 診断として読めない失敗 (設定ファイルが無い、プロジェクト外で
        # cargo clippy を実行した等) を「問題なし」と誤報しない。
        first = output.strip().splitlines()[0][:200]
        return [], f"Linter failed ({proc.returncode}): {first}"
    return diagnostics, None
