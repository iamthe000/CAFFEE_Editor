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
        # 言語名の別名でも引けるようにする
        aliases = {
            "c_cpp": ("cpp", "c", "c++"),
            "javascript": ("js",),
            "typescript": ("ts",),
            "shell": ("sh", "bash"),
            "makefile": ("make",),
        }
        candidates.extend(aliases.get(syntax_name, ()))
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
    """コマンド文字列を argv にする。{filename} は置換する。

    先にトークンへ割ってから置換する。置換してから割ると、
    空白を含むパスが複数の引数に分かれてしまう。
    """
    uses_file = "{filename}" in command
    try:
        argv = shlex.split(command)
    except ValueError:
        argv = command.split()
    argv = [arg.replace("{filename}", filename or "") for arg in argv]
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
    r"^\s*(?P<sev>error|warning|info)\s+-\s+(?P<path>.+?):(?P<line>\d+)"
    r":(?P<col>\d+)\s+-\s+(?P<msg>.*?)(?:\s+-\s+(?P<code>\S+))?$")

# 重大度の表記ゆれを一覧表示用の語に寄せる。
_SEVERITY_WORDS = {
    "error": "ERROR", "fatal": "ERROR", "e": "ERROR", "f": "ERROR",
    "warning": "WARN", "warn": "WARN", "w": "WARN", "c": "WARN",
    "info": "INFO", "information": "INFO", "note": "INFO",
    "hint": "INFO", "i": "INFO", "r": "INFO",
}

_SEVERITY_PREFIX_RE = re.compile(
    r"^(error|warning|warn|info|information|note|hint|fatal)"
    r"(?:\[([^\]]+)\])?\s*[:\-]\s*(.*)$", re.IGNORECASE)
_LETTER_PREFIX_RE = re.compile(r"^([EWCIFR]):\s+(.*)$")
_CODE_PREFIX_RE = re.compile(
    r"^\[?([A-Za-z]{1,5}\d{2,5}(?:/[\w.-]+)?)\]?\s*[:\-]?\s+(.*)$")
_TRAILING_CODE_RE = re.compile(
    r"^(.*?)\s+\[((?:error|warning|info)/[^\]]+|SC\d+|-W[\w-]+"
    r"|[A-Za-z]{1,5}\d{2,5}|[a-z][\w-]*)\]$", re.IGNORECASE)
_TRAILING_PAREN_CODE_RE = re.compile(
    r"^(.*?)\s+\(([\w.-]+/[\w/.-]+|report\w+)\)$")


def split_diagnostic_message(message):
    """診断メッセージを (重大度, ルールコード, 本文) に分ける。

    ruff の "E501 line too long"、mypy の "error: ..."、
    eslint unix の "... [Error/no-unused-vars]"、
    shellcheck の "... [SC2086]"、rubocop の "C: ... (Style/X)"
    のような形から、重大度とコードだけを取り出す。
    取り出せない部分は空文字で、本文は元のまま返す。
    """
    text = " ".join((message or "").split())
    severity = ""
    code = ""
    m = _SEVERITY_PREFIX_RE.match(text)
    if m:
        severity = _SEVERITY_WORDS.get(m.group(1).lower(), "")
        code = m.group(2) or ""
        text = m.group(3).strip()
    else:
        m = _LETTER_PREFIX_RE.match(text)
        if m:
            severity = _SEVERITY_WORDS.get(m.group(1).lower(), "")
            text = m.group(2).strip()
    if not code:
        m = _CODE_PREFIX_RE.match(text)
        if m:
            code = m.group(1)
            text = m.group(2).strip()
            if not severity and code[:1].upper() in "EWFI":
                severity = _SEVERITY_WORDS.get(code[0].lower(), "")
    if not code:
        m = _TRAILING_CODE_RE.match(text)
        if m:
            text = m.group(1).strip()
            raw_code = m.group(2)
            if "/" in raw_code:
                word, _, code = raw_code.partition("/")
                if not severity:
                    severity = _SEVERITY_WORDS.get(word.lower(), "")
            else:
                code = raw_code
    if not code:
        m = _TRAILING_PAREN_CODE_RE.match(text)
        if m:
            text = m.group(1).strip()
            code = m.group(2)
    return severity, code, text


def _resolve_diagnostic_path(path, base_dir, target_path=None):
    """診断のパスを実ファイルのパスに解決する。

    lint ツールによっては、対象ファイルのディレクトリからの
    相対パスやファイル名だけを出すものがある。そのまま cwd 基準で
    解決すると、同名の空ファイルを開いてしまう。実在する候補を
    優先し、ファイル名だけの場合は lint 対象そのものとみなす。
    """
    if os.path.isabs(path):
        return os.path.normpath(path)
    if target_path and os.path.basename(path) == \
            os.path.basename(target_path) and \
            os.path.dirname(path) in ("", "."):
        return os.path.normpath(target_path)
    candidates = [os.path.join(base_dir, path)]
    if target_path:
        candidates.append(os.path.join(
            os.path.dirname(os.path.abspath(target_path)), path))
    for candidate in candidates:
        if os.path.isfile(candidate):
            return os.path.normpath(candidate)
    if target_path and os.path.basename(path) == \
            os.path.basename(target_path):
        return os.path.normpath(target_path)
    return os.path.normpath(candidates[0])


def parse_diagnostics(output, base_dir=".", target_path=None):
    """lint 出力を診断のリストにする (line/col は0始まり)。

    各診断は {path, line, col, severity, code, message}。
    message は重大度・コードを取り除いた本文。
    target_path は lint 対象ファイルで、相対パスの解決に使う。
    """
    results = []
    for raw in (output or "").splitlines():
        m = _DART_DIAG_RE.match(raw) or _DIAG_RE.match(raw.strip())
        if not m:
            continue
        path = m.group("path")
        # "Found 3 errors" のような集計行や URL を弾く
        if "://" in path or not m.group("msg"):
            continue
        path = _resolve_diagnostic_path(path, base_dir, target_path)
        severity, code, message = split_diagnostic_message(
            m.group("msg"))
        # dart analyze は重大度とコードがメッセージの外にある。
        groups = m.groupdict()
        if groups.get("sev") and not severity:
            severity = _SEVERITY_WORDS.get(groups["sev"].lower(), "")
        if groups.get("code") and not code:
            code = groups["code"]
        results.append({
            "path": os.path.normpath(path),
            "line": max(0, int(m.group("line")) - 1),
            "col": max(0, int(m.group("col") or 1) - 1),
            "severity": severity,
            "code": code,
            "message": message,
        })
    return results


def format_problem_list(diagnostics):
    """診断一覧の (見出し行, 行リスト, 詳細リスト) を作る。

    行は「行:列  重大度  コード  本文」の列揃え。
    ファイルが複数にまたがるときだけファイル名の列を足す
    (1ファイルだけなら呼び出し側がタイトルに出す)。
    詳細は選択中の診断を全文表示するための文字列。
    """
    diagnostics = list(diagnostics or [])
    # severity/code を持たない古い形式の診断はここで分ける。
    normalized = []
    for diag in diagnostics:
        if "severity" not in diag and "code" not in diag:
            severity, code, message = split_diagnostic_message(
                diag.get("message"))
            diag = {**diag, "severity": severity, "code": code,
                    "message": message}
        normalized.append(diag)
    diagnostics = normalized
    names = [os.path.basename(d.get("path") or "") for d in diagnostics]
    show_file = len(set(names)) > 1
    locs = [f"{d['line'] + 1}:{d['col'] + 1}" for d in diagnostics]
    loc_width = max([len("Line:Col")] + [len(loc) for loc in locs])
    codes = [d.get("code") or "-" for d in diagnostics]
    code_width = min(24, max([len("Code")] + [len(c) for c in codes]))
    file_width = min(20, max([len("File")] + [len(n) for n in names]))

    def row(loc, level, code, name, message):
        parts = [loc.rjust(loc_width), level.ljust(5),
                 code[:code_width].ljust(code_width)]
        if show_file:
            parts.append(name[:file_width].ljust(file_width))
        parts.append(message)
        return "  ".join(parts)

    header = row("Line:Col", "Level", "Code", "File", "Message")
    rows = []
    details = []
    for diag, name, loc, code in zip(diagnostics, names, locs, codes):
        level = diag.get("severity") or "-"
        message = " ".join((diag.get("message") or "").split())
        rows.append(row(loc, level, code, name, message))
        detail_head = f"{name}:{loc}"
        if level != "-":
            detail_head += f"  {level}"
        if code != "-":
            detail_head += f"  {code}"
        details.append(f"{detail_head}\n{message}")
    return header, rows, details


# 重大度の強さ (小さいほど強い)。行に複数あるときの代表選びに使う。
_SEVERITY_RANK = {"ERROR": 0, "WARN": 1, "INFO": 2}


def diagnostics_by_line(diagnostics):
    """診断を行番号 -> リストにまとめ、各行は重大度順に並べる。"""
    by_line = {}
    for diag in diagnostics or []:
        line = diag.get("line")
        if not isinstance(line, int) or line < 0:
            continue
        by_line.setdefault(line, []).append(diag)
    for diags in by_line.values():
        diags.sort(key=lambda d: (
            _SEVERITY_RANK.get(d.get("severity") or "", 3),
            d.get("col") or 0))
    return by_line


def diagnostic_span(line, col):
    """下線を引く範囲 (開始, 終了) を返す (終了は含まない)。

    lint は開始位置しかくれないので、col の位置にある単語
    (英数字と _) を範囲にする。単語でなければその1文字、
    行末・行外なら行末の1文字分 (空行なら 0..0)。
    """
    if not line:
        return (0, 0)
    col = max(0, min(int(col or 0), len(line) - 1))
    if line[col].isalnum() or line[col] == "_":
        start = col
        while start > 0 and (line[start - 1].isalnum()
                             or line[start - 1] == "_"):
            start -= 1
        end = col
        while end < len(line) and (line[end].isalnum()
                                   or line[end] == "_"):
            end += 1
        return (start, end)
    return (col, col + 1)


def diagnostic_inline_text(diag):
    """行末・ステータスバーに出す1行表示 (例: ERROR E501 line too long)。"""
    if not diag:
        return ""
    severity = diag.get("severity") or ""
    code = diag.get("code") or ""
    message = " ".join((diag.get("message") or "").split())
    if not severity and not code:
        severity, code, message = split_diagnostic_message(message)
    parts = [p for p in (severity, code, message) if p]
    return " ".join(parts)


def normalize_auto_lint_interval(value):
    """auto_lint_interval 設定を秒数にする (0 = オフ)。

    デフォルトはオフ。数値 (数値文字列も可) で 1 以上ならその秒数
    ごとに自動チェックし、0 以下・真偽値・読めない値はオフ。
    極端に小さい間隔で外部ツールを叩き続けないよう下限は1秒、
    上限は1時間。
    """
    if isinstance(value, bool):
        return 0
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return 0
    if not isinstance(value, (int, float)):
        return 0
    if value != value or value in (float("inf"), float("-inf")):
        return 0
    if value < 1:
        return 0
    return min(float(value), 3600.0)


def diagnostics_signature(diagnostics):
    """診断集合の比較用署名 (順序に依らない)。

    自動lintで「前回と変わったときだけ」通知するための判定に使う。
    """
    items = []
    for diag in diagnostics or []:
        items.append((
            diag.get("path") or "",
            diag.get("line") if isinstance(diag.get("line"), int) else -1,
            diag.get("col") if isinstance(diag.get("col"), int) else -1,
            diag.get("severity") or "",
            diag.get("code") or "",
            " ".join((diag.get("message") or "").split()),
        ))
    return tuple(sorted(items))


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
            argv, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=LINT_TIMEOUT_SEC, cwd=cwd)
    except FileNotFoundError:
        return [], f"Linter not found: {argv[0]}"
    except subprocess.TimeoutExpired:
        return [], f"Linter timed out: {argv[0]}"
    except OSError as e:
        return [], f"Linter error: {e}"
    output = proc.stdout.decode("utf-8", errors="replace")
    diagnostics = parse_diagnostics(output, cwd or ".", filename)
    if not diagnostics and proc.returncode != 0 and output.strip():
        # 診断として読めない失敗 (設定ファイルが無い、プロジェクト外で
        # cargo clippy を実行した等) を「問題なし」と誤報しない。
        first = output.strip().splitlines()[0][:200]
        return [], f"Linter failed ({proc.returncode}): {first}"
    return diagnostics, None
