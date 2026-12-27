"""外部フォーマッタ / lint コマンドとの連携。

コマンドは設定 (formatters / linters) で言語キーまたは拡張子ごとに
指定する。{filename} を含めばファイル名に置換し、含まなければ
標準入力へ本文を渡す形として扱う。シェルは経由しない。
"""
import os
import re
import shlex
import subprocess

FORMAT_TIMEOUT_SEC = 15
LINT_TIMEOUT_SEC = 30


def command_for(mapping, filename, syntax_name=None):
    """設定 dict から filename 用のコマンド文字列を選ぶ。

    キーは拡張子 (.py / py)、言語名、"*" の順に探す。
    """
    if not isinstance(mapping, dict) or not mapping:
        return None
    ext = os.path.splitext(filename or "")[1].lower()
    candidates = []
    if ext:
        candidates += [ext, ext.lstrip(".")]
    if syntax_name:
        candidates.append(syntax_name)
    candidates.append("*")
    for key in candidates:
        value = mapping.get(key)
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


# file:line:col: message / file:line: message 形式
_DIAG_RE = re.compile(
    r"^(?P<path>.+?):(?P<line>\d+)(?::(?P<col>\d+))?:\s*(?P<msg>.*)$")
# ruff/pyright の "path:line:col: CODE message" も上記で拾える。
# mypy の "path:line: error: message" も同様。


def parse_diagnostics(output, base_dir="."):
    """lint 出力を [{path, line, col, message}] にする (line/col は0始まり)。"""
    results = []
    for raw in (output or "").splitlines():
        m = _DIAG_RE.match(raw.strip())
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
    return parse_diagnostics(output, cwd or "."), None
