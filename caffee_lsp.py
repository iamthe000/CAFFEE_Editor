"""LSP (Language Server Protocol) クライアント。

対象は Python と Go。診断・定義ジャンプ・ホバー・補完に加え、
リネーム・参照検索・コードアクションを扱う。編集を伴う
WorkspaceEdit は全件を検証してから一括適用し、1件でも不正なら
何も適用しない (部分適用で壊さない)。

言語ごとの差 (拡張子、languageId、サーバー候補と起動引数、
ルートマーカー、初期化オプション) は LANGUAGE_REGISTRY に集め、
クライアントは (言語, ルート) ごとに LspManager が管理する。
Python と Go のタブを同時に開けば両サーバーが並行して動く。

設計の要点 (壊れ方を「LSPだけ効かなくなる」に閉じ込める):
- サーバーが見つからなければ従来方式のまま。ダウンロードや
  インストールは、初回確認プロンプトでユーザーが承諾したときか
  :lsp install を明示的に実行したときだけ行い、CAFFEE専用
  フォルダ (~/.caffee_setting/lsp/<言語>/) に隔離する。
- 受信は専用スレッド、結果の反映はメインループの poll() だけ。
  UI スレッドはサーバー応答を待たない (全リクエストに期限付き)。
- サーバーが死ぬ・固まる・繰り返し失敗したら、その言語・ルートでは
  諦めて従来方式 (lint / 予測変換 / grep) へフォールバックする。
  他言語のサーバーには影響しない。
- ドキュメント同期は全文送信。didOpen/didChange/didSave/didClose
  の対応をこのモジュール内で完結させる。
- 位置は LSP の UTF-16 単位と Python 文字列の添字をここで変換する。
  表示幅 (全角2セル) は描画側の仕事で、ここでは扱わない。
"""
import dataclasses
import json
import os
import pathlib
import queue
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

PYTHON_EXTENSIONS = (".py", ".pyw", ".pyi")
GO_EXTENSIONS = (".go",)


@dataclasses.dataclass(frozen=True)
class LanguageSpec:
    """1言語分の LSP 設定。言語を足すときはここへ1件追加する。

    extensions: 対象拡張子 (小文字、ドット付き)
    language_ids: 拡張子 -> didOpen の languageId
                  (無ければ id をそのまま使う)
    servers: (コマンド名, 起動引数) の検出順
    root_markers: プロジェクトルート判定に使うファイル名。
                  ファイルのディレクトリから遡って探す
    root_fallback: マーカーが無いときのルート。
                   "cwd" = 起動ディレクトリ (従来の Python 挙動)、
                   "file_dir" = ファイルのあるディレクトリ
    initialization_options: initialize の initializationOptions
    configuration: workspace/configuration への応答
                   (セクション名 -> 値)。無いセクションは None
    """

    id: str
    display_name: str
    extensions: tuple
    servers: tuple
    root_markers: tuple = ()
    root_fallback: str = "file_dir"
    language_ids: tuple = ()
    initialization_options: dict = None
    configuration: dict = None

    def language_id_for(self, filename):
        ext = os.path.splitext(filename or "")[1].lower()
        return dict(self.language_ids).get(ext, self.id)


LANGUAGE_REGISTRY = {
    "python": LanguageSpec(
        id="python",
        display_name="Python",
        extensions=PYTHON_EXTENSIONS,
        # 検出順。--stdio が要るサーバーと要らないサーバーが混ざる。
        servers=(
            ("basedpyright-langserver", ("--stdio",)),
            ("pyright-langserver", ("--stdio",)),
            ("pylsp", ()),
        ),
        root_markers=("pyproject.toml", "setup.py", "setup.cfg"),
        root_fallback="cwd",
    ),
    "go": LanguageSpec(
        id="go",
        display_name="Go",
        extensions=GO_EXTENSIONS,
        servers=(("gopls", ()),),
        root_markers=("go.work", "go.mod"),
        root_fallback="file_dir",
        # プレースホルダ付きスニペット補完を出させない
        # (補完UIは識別子しか挿入できないため)。
        initialization_options={"usePlaceholders": False},
        configuration={"gopls": {"usePlaceholders": False}},
    ),
}

# 後方互換: 旧名は Python のサーバー候補を指す。
DEFAULT_SERVERS = LANGUAGE_REGISTRY["python"].servers


@dataclasses.dataclass(frozen=True)
class ManagedInstallSpec:
    """CAFFEE が管理フォルダへ入れられるサーバー1件分。

    server_name: 実行ファイル名 (拡張子なし)
    source_label: 確認プロンプトに出す入手元
    method_label: 確認プロンプトに出すインストール方法の要約
    """

    language_id: str
    server_name: str
    source_label: str
    method_label: str


# バージョンは固定しない。pylsp / gopls とも、固定すると古い版の
# 不具合や脆弱性を抱え続けるため、公式レジストリの最新版を入れる。
# 壊れた版を引いた場合は :lsp uninstall で管理版を消せば、
# PATH 上のサーバーや従来方式へ戻れる。
MANAGED_INSTALLERS = {
    "python": ManagedInstallSpec(
        language_id="python",
        server_name="pylsp",
        source_label="python-lsp-server from PyPI",
        method_label="pip in a dedicated venv",
    ),
    "go": ManagedInstallSpec(
        language_id="go",
        server_name="gopls",
        source_label="golang.org/x/tools/gopls (Go module)",
        method_label="'go install'",
    ),
}

INSTALL_TIMEOUT_SEC = 600.0  # インストール全体の上限


def default_managed_dir():
    """管理サーバーの保存先 (~/.caffee_setting/lsp)。"""
    return os.path.join(os.path.expanduser("~"),
                        ".caffee_setting", "lsp")


def managed_language_dir(language_id, base_dir=None):
    base = base_dir or default_managed_dir()
    return os.path.join(base, language_id)


def _exe_name(name, platform=None):
    platform = sys.platform if platform is None else platform
    return name + ".exe" if platform.startswith("win") else name


def managed_server_path(language_id, base_dir=None, platform=None):
    """管理フォルダ内のサーバー実行ファイルの想定パス。

    存在確認はしない。対象外言語なら None。
    Python は venv 内 (bin/ か Windows の Scripts/)、
    Go は GOBIN 直下 (bin/)。
    """
    spec = MANAGED_INSTALLERS.get(language_id)
    if spec is None:
        return None
    platform = sys.platform if platform is None else platform
    lang_dir = managed_language_dir(language_id, base_dir)
    if language_id == "python":
        sub = "Scripts" if platform.startswith("win") else "bin"
        return os.path.join(lang_dir, "venv", sub,
                            _exe_name(spec.server_name, platform))
    return os.path.join(lang_dir, "bin",
                        _exe_name(spec.server_name, platform))


def _is_executable_file(path):
    if not path or not os.path.isfile(path):
        return False
    if sys.platform.startswith("win"):
        return True
    return os.access(path, os.X_OK)


def find_managed_server(language_id, base_dir=None):
    """管理フォルダに使えるサーバーがあればそのパス、無ければ None。"""
    path = managed_server_path(language_id, base_dir)
    return path if _is_executable_file(path) else None


class ManagedInstallError(Exception):
    """管理サーバーのインストール失敗。code で理由を区別できる。"""

    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


def _default_install_runner(argv, env=None, timeout=None):
    # シェルは経由しない。公式レジストリ (PyPI / Goモジュール)
    # からの取得だけを行うコマンドを引数配列で実行する。
    return subprocess.run(
        argv, env=env, timeout=timeout,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace")


def _run_install_step(runner, argv, env, deadline, clock):
    remaining = deadline - clock()
    if remaining <= 0:
        raise ManagedInstallError(
            "install timed out", code="timeout")
    try:
        result = runner(argv, env=env, timeout=remaining)
    except subprocess.TimeoutExpired:
        raise ManagedInstallError(
            "install timed out", code="timeout") from None
    except OSError as e:
        raise ManagedInstallError(
            f"cannot run {argv[0]}: {e}") from e
    if result.returncode != 0:
        output = (result.stdout or "").strip().splitlines()
        detail = output[-1].strip() if output else ""
        message = f"{os.path.basename(argv[0])} failed"
        if detail:
            message += f": {detail[:160]}"
        raise ManagedInstallError(message)


def _rewrite_venv_paths(staging_dir, target_dir):
    """venv 内の絶対パスを staging から target へ書き換える。

    venv は本来移動できない。コンソールスクリプトの shebang や
    activate スクリプトが作成時のパスを埋め込んでいるため、
    差し替え前に target のパスへ直す (POSIX)。
    """
    bin_dir = os.path.join(staging_dir, "venv", "bin")
    if not os.path.isdir(bin_dir):
        return
    old = staging_dir.encode()
    new = target_dir.encode()
    for name in os.listdir(bin_dir):
        path = os.path.join(bin_dir, name)
        if not os.path.isfile(path) or os.path.islink(path):
            continue
        try:
            if os.path.getsize(path) > 1024 * 1024:
                continue
            with open(path, "rb") as f:
                content = f.read()
        except OSError:
            continue
        if old in content and b"\x00" not in content:
            with open(path, "wb") as f:
                f.write(content.replace(old, new))


def install_managed_server(language_id, base_dir=None, runner=None,
                           which=None, python_executable=None,
                           timeout=INSTALL_TIMEOUT_SEC, clock=None,
                           progress=None):
    """管理フォルダへサーバーを入れる。ブロッキングなので別スレッドで。

    一時フォルダに組み立ててから差し替えるので、失敗しても既存の
    管理サーバーは壊れず、中途半端なフォルダも残らない
    (Windows の Python だけは exe ランチャに絶対パスが埋まるため
    保存先へ直接組み立てる。失敗時は新規作成分だけ掃除する)。
    成功したら実行ファイルのパスを返す。失敗は ManagedInstallError。
    progress があれば段階の説明文字列を渡す。
    """
    spec = MANAGED_INSTALLERS.get(language_id)
    if spec is None:
        raise ManagedInstallError(
            f"no managed installer for {language_id}",
            code="unsupported")
    runner = runner or _default_install_runner
    which = which or shutil.which
    clock = clock or time.monotonic
    deadline = clock() + timeout
    base = base_dir or default_managed_dir()
    target_dir = managed_language_dir(language_id, base)
    in_place = language_id == "python" \
        and sys.platform.startswith("win")
    staging_dir = target_dir if in_place else os.path.join(
        base, f".{language_id}.installing-{os.getpid()}")
    had_target = os.path.isdir(target_dir)
    if not in_place:
        shutil.rmtree(staging_dir, ignore_errors=True)
    try:
        os.makedirs(staging_dir, exist_ok=in_place)
        if language_id == "python":
            python = python_executable or sys.executable
            venv_dir = os.path.join(staging_dir, "venv")
            if progress:
                progress("creating venv")
            _run_install_step(
                runner, [python, "-m", "venv", venv_dir],
                None, deadline, clock)
            sub = "Scripts" if sys.platform.startswith("win") \
                else "bin"
            venv_python = os.path.join(
                venv_dir, sub, _exe_name("python"))
            if progress:
                progress("pip install python-lsp-server (PyPI)")
            _run_install_step(
                runner,
                [venv_python, "-m", "pip", "install",
                 "--disable-pip-version-check", "--no-input",
                 "python-lsp-server"],
                None, deadline, clock)
        else:  # go
            go = which("go")
            if not go:
                raise ManagedInstallError(
                    "Go toolchain ('go' command) is required "
                    "to install gopls",
                    code="missing_toolchain")
            gobin = os.path.join(staging_dir, "bin")
            os.makedirs(gobin)
            env = dict(os.environ)
            env["GOBIN"] = gobin
            if progress:
                progress("go install golang.org/x/tools/gopls")
            _run_install_step(
                runner,
                [go, "install",
                 "golang.org/x/tools/gopls@latest"],
                env, deadline, clock)
        # staging 内の実行ファイルを確認する (target へ移す前)。
        staged_exe = os.path.join(
            staging_dir,
            os.path.relpath(
                managed_server_path(language_id, base), target_dir))
        if not _is_executable_file(staged_exe):
            raise ManagedInstallError(
                f"{spec.server_name} was not created")
        if language_id == "python" \
                and not sys.platform.startswith("win"):
            _rewrite_venv_paths(staging_dir, target_dir)
        if not in_place:
            # 差し替え。既存があれば退避してから入れ、失敗時は戻す。
            backup_dir = target_dir + f".old-{os.getpid()}"
            shutil.rmtree(backup_dir, ignore_errors=True)
            if had_target:
                os.rename(target_dir, backup_dir)
            try:
                os.rename(staging_dir, target_dir)
            except OSError:
                if had_target and not os.path.isdir(target_dir):
                    os.rename(backup_dir, target_dir)
                raise
            shutil.rmtree(backup_dir, ignore_errors=True)
    except ManagedInstallError:
        if not in_place or not had_target:
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    except OSError as e:
        if not in_place or not had_target:
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise ManagedInstallError(str(e)) from e
    return managed_server_path(language_id, base)


def uninstall_managed_server(language_id, base_dir=None):
    """管理フォルダのサーバーだけ消す。消したら True。

    PATH 上の既存サーバーには触らない。
    """
    if language_id not in MANAGED_INSTALLERS:
        return False
    base = os.path.abspath(base_dir or default_managed_dir())
    target_dir = os.path.abspath(
        managed_language_dir(language_id, base))
    # 管理フォルダの外は絶対に消さない
    if os.path.dirname(target_dir) != base:
        return False
    if not os.path.isdir(target_dir):
        return False
    shutil.rmtree(target_dir)
    return True

INITIALIZE_TIMEOUT_SEC = 15.0
REQUEST_TIMEOUT_SEC = 3.0
EDIT_REQUEST_TIMEOUT_SEC = 15.0  # リネーム等は大きいプロジェクトで遅い
COMPLETION_TIMEOUT_SEC = 2.0
CHANGE_DEBOUNCE_SEC = 0.3
MAX_FAILURES = 3  # これだけ失敗したらセッション中は諦める
MAX_DIAGNOSTICS = 500
MAX_COMPLETION_ITEMS = 50

_SEVERITY_NAMES = {1: "ERROR", 2: "WARN", 3: "INFO", 4: "INFO"}
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class LspProtocolError(Exception):
    """フレーミングや JSON が壊れているときに送出する。"""


def language_for_filename(filename):
    """ファイル名から LanguageSpec を返す。対象外なら None。"""
    if not filename or "://" in filename:
        return None
    ext = os.path.splitext(filename)[1].lower()
    for spec in LANGUAGE_REGISTRY.values():
        if ext in spec.extensions:
            return spec
    return None


def is_lsp_filename(filename):
    return language_for_filename(filename) is not None


def is_python_filename(filename):
    spec = language_for_filename(filename)
    return spec is not None and spec.id == "python"


def find_project_root(spec, filename, fallback_root=None):
    """spec のルートマーカーを遡って探し、無ければフォールバック。

    マーカーのある最も近い祖先ディレクトリがルート。
    """
    file_dir = os.path.dirname(os.path.abspath(filename))
    if spec.root_markers:
        current = file_dir
        while True:
            for marker in spec.root_markers:
                if os.path.isfile(os.path.join(current, marker)):
                    return current
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
    if spec.root_fallback == "cwd" and fallback_root:
        return os.path.abspath(fallback_root)
    return file_dir


def normalize_lsp_command(value):
    """lsp_command 設定を {言語id: コマンド文字列} へ正規化する。

    - 文字列: 従来通り Python 用の上書き (空文字は自動検出)
    - 辞書: 言語id -> コマンド。空文字はその言語の LSP を無効化
    - それ以外・未知の言語・文字列でない値は無視する
    """
    if isinstance(value, str):
        return {"python": value} if value.strip() else {}
    if isinstance(value, dict):
        result = {}
        for language_id, command in value.items():
            if language_id in LANGUAGE_REGISTRY \
                    and isinstance(command, str):
                result[language_id] = command
        return result
    return {}


# --- 位置変換 (UTF-16 単位 <-> Python 文字列の添字) ---

def utf16_length(text):
    """文字列の UTF-16 コードユニット数。"""
    return len(text.encode("utf-16-le")) // 2


def py_index_to_utf16(line, index):
    """行内の Python 添字を UTF-16 単位の列へ変換する。"""
    index = max(0, min(index, len(line)))
    return utf16_length(line[:index])


def utf16_to_py_index(line, column):
    """UTF-16 単位の列を行内の Python 添字へ変換する。

    サロゲートペアの途中を指していたら、その文字の直後へ寄せる
    (文字の真ん中にカーソルは置けないため)。
    """
    if column <= 0:
        return 0
    units = 0
    for i, ch in enumerate(line):
        width = 2 if ord(ch) > 0xFFFF else 1
        if units + width > column:
            return i + 1 if width == 2 and units < column else i
        units += width
    return len(line)


# --- URI 変換 ---

def path_to_uri(path):
    return pathlib.Path(os.path.abspath(path)).as_uri()


def uri_to_path(uri):
    if not isinstance(uri, str) or not uri.startswith("file:"):
        return None
    parsed = urllib.parse.urlparse(uri)
    path = urllib.request.url2pathname(parsed.path)
    if parsed.netloc and parsed.netloc not in ("", "localhost"):
        path = "//" + parsed.netloc + path
    return path or None


# --- フレーミング ---

def encode_message(message):
    body = json.dumps(message, ensure_ascii=False).encode("utf-8")
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


def read_message(stream):
    """1メッセージ読む。EOF なら None、壊れていたら例外。"""
    headers = {}
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        if b":" not in line:
            raise LspProtocolError(f"bad header line: {line!r}")
        name, value = line.split(b":", 1)
        headers[name.strip().lower()] = value.strip()
    try:
        length = int(headers[b"content-length"])
    except (KeyError, ValueError) as e:
        raise LspProtocolError("missing Content-Length") from e
    if length < 0 or length > 64 * 1024 * 1024:
        raise LspProtocolError(f"implausible Content-Length: {length}")
    body = b""
    while len(body) < length:
        chunk = stream.read(length - len(body))
        if not chunk:
            return None
        body += chunk
    try:
        message = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise LspProtocolError(f"bad JSON body: {e}") from e
    if not isinstance(message, dict):
        raise LspProtocolError("message is not an object")
    return message


# --- サーバー検出 ---

def find_server_command(override="", which=None, language="python",
                        managed_dir=None):
    """使うサーバーのコマンドを決める。

    戻り値: (argv or None, 表示名, 使えない理由 or "")
    検出順: lsp_command 上書き → CAFFEE管理サーバー → PATH。
    上書きが指定されていればそれだけを試す (無ければフォールバック)。
    管理サーバーを PATH より先にするのは、承諾して入れた版を
    確実に使うため。PATH の版を使いたい場合は lsp_command で指す。
    """
    spec = LANGUAGE_REGISTRY.get(language) \
        if isinstance(language, str) else language
    if spec is None:
        return None, "", f"unsupported LSP language: {language}"
    which = which or shutil.which
    if override and override.strip():
        try:
            argv = shlex.split(override)
        except ValueError:
            return None, "", "lsp_command is not a valid command"
        if not argv:
            return None, "", "lsp_command is empty"
        found = which(argv[0])
        if not found:
            return None, argv[0], f"{argv[0]} not found"
        return [found] + argv[1:], os.path.basename(argv[0]), ""
    managed = find_managed_server(spec.id, managed_dir)
    if managed:
        return [managed], MANAGED_INSTALLERS[spec.id].server_name, ""
    for name, args in spec.servers:
        found = which(name)
        if found:
            return [found] + list(args), name, ""
    names = "/".join(name for name, _ in spec.servers)
    return None, "", f"no {spec.display_name} language server ({names})"


def server_available(language_id, which=None, managed_dir=None):
    """管理フォルダか PATH にその言語のサーバーがあるか。

    lsp_command 上書きは見ない (上書き有無は呼び出し側で判定する)。
    初回インストール確認を出すかどうかの判定用。
    """
    spec = LANGUAGE_REGISTRY.get(language_id)
    if spec is None:
        return False
    if find_managed_server(language_id, managed_dir):
        return True
    which = which or shutil.which
    return any(which(name) for name, _args in spec.servers)


# --- 結果の変換 (純粋関数。テストしやすいよう分離) ---

def convert_diagnostics(path, raw_diagnostics, lines):
    """publishDiagnostics を既存の診断形式へ変換する。

    既存形式: {path, line, col, severity, code, message}
    (line/col は 0 始まり、col は Python 文字列の添字)。
    """
    out = []
    for diag in (raw_diagnostics or [])[:MAX_DIAGNOSTICS]:
        if not isinstance(diag, dict):
            continue
        rng = diag.get("range") or {}
        start = rng.get("start") or {}
        line_no = start.get("line")
        if not isinstance(line_no, int) or line_no < 0:
            continue
        line_text = lines[line_no] if line_no < len(lines) else ""
        col = utf16_to_py_index(line_text, start.get("character") or 0)
        code = diag.get("code")
        source = diag.get("source")
        end = rng.get("end") or {}
        end_line = end.get("line")
        if not isinstance(end_line, int) or end_line < line_no:
            end_line = line_no
        end_text = lines[end_line] if end_line < len(lines) else ""
        end_col = utf16_to_py_index(
            end_text, end.get("character") or 0)
        out.append({
            "path": path,
            "line": line_no,
            "col": col,
            "end_line": end_line,
            "end_col": max(end_col, col) if end_line == line_no
            else end_col,
            "severity": _SEVERITY_NAMES.get(diag.get("severity"), "INFO"),
            "code": str(code) if code not in (None, "") else "",
            "message": " ".join(
                str(diag.get("message") or "").split()),
            "source": str(source) if source else "lsp",
            # コードアクションの context へそのまま返せるよう、
            # サーバーから来た診断を保持する (再構成すると
            # data 等が落ちて quickfix が出なくなるサーバーがある)。
            "lsp_diagnostic": diag,
        })
    return out


def _location_target(item, lines_for_path):
    """Location / LocationLink 1件を (path, line, col) にする。"""
    if not isinstance(item, dict):
        return None
    uri = item.get("uri") or item.get("targetUri")
    rng = item.get("range") or item.get("targetSelectionRange") \
        or item.get("targetRange") or {}
    path = uri_to_path(uri)
    if not path:
        return None
    start = rng.get("start") or {}
    line_no = start.get("line")
    if not isinstance(line_no, int) or line_no < 0:
        return None
    lines = lines_for_path(path) or []
    line_text = lines[line_no] if line_no < len(lines) else ""
    col = utf16_to_py_index(line_text, start.get("character") or 0)
    return (path, line_no, col)


def convert_definition(result, lines_for_path):
    """定義ジャンプ結果を [(path, line, col), ...] にする。"""
    if result is None:
        return []
    items = result if isinstance(result, list) else [result]
    targets = []
    for item in items:
        target = _location_target(item, lines_for_path)
        if target and target not in targets:
            targets.append(target)
    return targets


def convert_hover(result):
    """ホバー結果を1〜数行のプレーンテキストにする。無ければ ""。"""
    if not isinstance(result, dict):
        return ""
    contents = result.get("contents")
    texts = []

    def collect(value):
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, dict):
            if isinstance(value.get("value"), str):
                texts.append(value["value"])
        elif isinstance(value, list):
            for entry in value:
                collect(entry)

    collect(contents)
    cleaned = []
    for text in texts:
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("```"):
                continue
            if line:
                cleaned.append(line)
    return " ".join(cleaned[:6])[:300]


def _convert_additional_edits(raw_edits):
    """additionalTextEdits を検証済みリストにする。不正なら None。

    Go の自動 import はここで来る。1件でも形が壊れていたら候補ごと
    捨てる (import なしで候補だけ入る壊れ方を避ける)。
    戻り値: [{"start": (line, utf16col), "end": (...), "new_text": str}]
    """
    if raw_edits is None:
        return []
    if not isinstance(raw_edits, list) or len(raw_edits) > 8:
        return None
    edits = []
    for raw in raw_edits:
        if not isinstance(raw, dict) \
                or not isinstance(raw.get("newText"), str):
            return None
        rng = raw.get("range") or {}
        points = []
        for key in ("start", "end"):
            point = rng.get(key) or {}
            line = point.get("line")
            character = point.get("character")
            if not isinstance(line, int) or line < 0 \
                    or not isinstance(character, int) \
                    or character < 0:
                return None
            points.append((line, character))
        if points[1] < points[0]:
            return None
        edits.append({"start": points[0], "end": points[1],
                      "new_text": raw["newText"]})
    return edits


def convert_completion_items(result, prefix=""):
    """補完結果を候補リストにする。

    既存の予測変換UIは単語単位の候補しか扱えないので、識別子として
    そのまま挿入できるものだけ残す (スニペット展開はしない)。
    additionalTextEdits (Go の自動 import 等) は検証して候補に
    添える。適用はエディタ側が位置の安全を確認してから行う。
    戻り値: [{"text": str, "additional_edits": [...]}, ...]
    """
    if isinstance(result, dict):
        items = result.get("items") or []
    elif isinstance(result, list):
        items = result
    else:
        items = []
    ranked = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        # スニペット形式 (insertTextFormat=2) は展開できないので除外。
        # snippetSupport=False を申告しているが、守らないサーバー対策。
        if item.get("insertTextFormat") == 2:
            continue
        text = None
        edit = item.get("textEdit")
        if isinstance(edit, dict) and isinstance(
                edit.get("newText"), str):
            text = edit["newText"]
        elif isinstance(item.get("insertText"), str):
            text = item["insertText"]
        elif isinstance(item.get("label"), str):
            text = item["label"]
        if not text or not _IDENT_RE.match(text):
            continue
        if prefix and not text.startswith(prefix):
            continue
        if text == prefix or text in seen:
            continue
        additional = _convert_additional_edits(
            item.get("additionalTextEdits"))
        if additional is None:
            continue
        seen.add(text)
        ranked.append((str(item.get("sortText") or text),
                       {"text": text,
                        "additional_edits": additional}))
    ranked.sort(key=lambda entry: entry[0])
    return [item for _sort, item in ranked[:MAX_COMPLETION_ITEMS]]


def convert_completion(result, prefix=""):
    """補完結果を候補文字列リストにする (後方互換)。"""
    return [item["text"]
            for item in convert_completion_items(result, prefix)]


# --- WorkspaceEdit (リネーム / コードアクション / applyEdit) ---

MAX_WORKSPACE_EDIT_FILES = 200
MAX_WORKSPACE_EDITS = 10000


def _convert_text_edits(raw_edits, limit=MAX_WORKSPACE_EDITS):
    """TextEdit のリストを検証済み形式にする。不正なら None。

    戻り値: [{"start": (line, utf16col), "end": (...),
              "new_text": str}]
    """
    if not isinstance(raw_edits, list) or len(raw_edits) > limit:
        return None
    edits = []
    for raw in raw_edits:
        if not isinstance(raw, dict) \
                or not isinstance(raw.get("newText"), str):
            return None
        rng = raw.get("range") or {}
        points = []
        for key in ("start", "end"):
            point = rng.get(key) or {}
            line = point.get("line")
            character = point.get("character")
            if not isinstance(line, int) or isinstance(line, bool) \
                    or line < 0 \
                    or not isinstance(character, int) \
                    or isinstance(character, bool) or character < 0:
                return None
            points.append((line, character))
        if points[1] < points[0]:
            return None
        edits.append({"start": points[0], "end": points[1],
                      "new_text": raw["newText"]})
    return edits


def parse_workspace_edit(edit):
    """WorkspaceEdit を {path: [編集...]} にする。

    戻り値: (edits_by_path, error)。error があれば edits は None。
    changes / documentChanges (versioned 含む) 両対応。
    create/rename/delete のファイル操作は未対応として error にする
    (黙って無視すると、サーバーの意図と違う結果になるため)。
    """
    if edit is None:
        return {}, None
    if not isinstance(edit, dict):
        return None, "invalid WorkspaceEdit"
    edits_by_path = {}
    total = 0

    def add(uri, raw_edits):
        nonlocal total
        path = uri_to_path(uri)
        if not path:
            return f"unsupported URI in edit: {uri}"
        edits = _convert_text_edits(raw_edits)
        if edits is None:
            return f"invalid text edits for {path}"
        total += len(edits)
        if total > MAX_WORKSPACE_EDITS:
            return "too many edits in WorkspaceEdit"
        if edits:
            edits_by_path.setdefault(path, []).extend(edits)
        return None

    changes = edit.get("changes")
    if changes is not None:
        if not isinstance(changes, dict):
            return None, "invalid WorkspaceEdit.changes"
        for uri, raw_edits in changes.items():
            error = add(uri, raw_edits)
            if error:
                return None, error
    document_changes = edit.get("documentChanges")
    if document_changes is not None:
        if not isinstance(document_changes, list):
            return None, "invalid WorkspaceEdit.documentChanges"
        for change in document_changes:
            if not isinstance(change, dict):
                return None, "invalid document change"
            kind = change.get("kind")
            if kind in ("create", "rename", "delete"):
                return None, (
                    f"file {kind} operations in WorkspaceEdit "
                    "are not supported")
            text_document = change.get("textDocument") or {}
            error = add(text_document.get("uri"),
                        change.get("edits"))
            if error:
                return None, error
    if len(edits_by_path) > MAX_WORKSPACE_EDIT_FILES:
        return None, "too many files in WorkspaceEdit"
    return edits_by_path, None


def _utf16_col_to_py_strict(line, column):
    """UTF-16 列を Python 添字へ。範囲外・文字の途中なら None。"""
    units = 0
    for i, ch in enumerate(line):
        if units == column:
            return i
        width = 2 if ord(ch) > 0xFFFF else 1
        if units < column < units + width:
            return None  # サロゲートペアの途中
        units += width
    return len(line) if units == column else None


def _apply_text_edits(lines, edits, final_newline=False):
    """(new_lines, new_final_newline, error) を返す内部実装。

    バッファの lines は末尾改行を別フラグで持つため、末尾改行が
    あるファイルでは「最終行の次の行・列0」(EOF) が正当な編集
    位置になる。pylsp の rope リネームはファイル全体を
    (0,0)-(行数,0) の置換で返してくるので、これを受け付ける。
    内部では仮想の空行を足して当て、結果から末尾改行の有無を
    復元する (編集で末尾改行が増減しても追随する)。
    """
    work = list(lines) + ([""] if final_newline else [])
    converted = []
    for edit in edits:
        points = []
        for line_no, column in (edit["start"], edit["end"]):
            if not (0 <= line_no < len(work)):
                return None, final_newline, (
                    f"edit line {line_no + 1} is out of range")
            py_col = _utf16_col_to_py_strict(
                work[line_no], column)
            if py_col is None:
                return None, final_newline, (
                    f"edit column on line {line_no + 1} "
                    "is out of range")
            points.append((line_no, py_col))
        if points[1] < points[0]:
            return None, final_newline, "edit range is reversed"
        converted.append((points[0], points[1], edit["new_text"]))
    ordered = sorted(converted, key=lambda e: (e[0], e[1]))
    for prev, cur in zip(ordered, ordered[1:]):
        if cur[0] < prev[1]:
            return None, final_newline, "edits overlap"
    new_work = list(work)
    for (start, end, new_text) in reversed(ordered):
        start_line, start_col = start
        end_line, end_col = end
        parts = new_text.replace(
            "\r\n", "\n").replace("\r", "\n").split("\n")
        if len(parts) == 1:
            merged = [new_work[start_line][:start_col]
                      + parts[0]
                      + new_work[end_line][end_col:]]
        else:
            merged = ([new_work[start_line][:start_col]
                       + parts[0]]
                      + parts[1:-1]
                      + [parts[-1]
                         + new_work[end_line][end_col:]])
        new_work[start_line:end_line + 1] = merged
    if len(new_work) > 1 and new_work[-1] == "":
        return new_work[:-1], True, None
    return new_work, False, None


def apply_text_edits_to_lines(lines, edits, final_newline=False):
    """検証済み編集を lines へ当てた新しい lines を返す。

    戻り値: (new_lines, error)。範囲外・重なりが1件でもあれば
    error を返し、何も適用しない (呼び出し側は元のまま)。
    編集は後ろから当てるので、前の編集で後の座標がずれない。
    final_newline=True なら EOF (行数, 0) の位置も受け付ける。
    """
    new_lines, _final, error = _apply_text_edits(
        lines, edits, final_newline)
    return new_lines, error


def plan_workspace_edit(edit, lines_for_path):
    """WorkspaceEdit を全ファイル分検証し、適用計画にする。

    lines_for_path(path) は現在の行リスト、(行リスト, 末尾改行
    有無) のタプル、または None (読めない) を返す。
    戻り値: (plan, error)。plan は
    {path: {"edits": [...], "new_lines": [...],
            "final_newline": bool}}。
    1ファイルでも検証に失敗したら全体を中止する。
    """
    edits_by_path, error = parse_workspace_edit(edit)
    if error:
        return None, error
    plan = {}
    for path, edits in edits_by_path.items():
        current = lines_for_path(path)
        if current is None:
            return None, f"cannot read {path}"
        if isinstance(current, tuple):
            lines, final_newline = current
        else:
            lines, final_newline = current, False
        new_lines, new_final, error = _apply_text_edits(
            lines, edits, final_newline)
        if error:
            return None, f"{path}: {error}"
        plan[path] = {"edits": edits, "new_lines": new_lines,
                      "final_newline": new_final}
    return plan, None


def convert_prepare_rename(result, line_text):
    """prepareRename 結果を (start_py, end_py, placeholder) にする。

    リネーム不可 (null) なら None。{defaultBehavior: true} の
    場合は "default" を返す (カーソル位置の単語が対象)。
    """
    if result is None:
        return None
    if isinstance(result, dict) and result.get("defaultBehavior"):
        return "default"
    rng = result.get("range") if isinstance(result, dict) \
        else None
    if rng is None and isinstance(result, dict) \
            and "start" in result:
        rng = result
    if not isinstance(rng, dict):
        return None
    start = rng.get("start") or {}
    end = rng.get("end") or {}
    start_col = start.get("character")
    end_col = end.get("character")
    if not isinstance(start_col, int) \
            or not isinstance(end_col, int):
        return None
    start_py = utf16_to_py_index(line_text, start_col)
    end_py = utf16_to_py_index(line_text, end_col)
    placeholder = result.get("placeholder") \
        if isinstance(result, dict) else None
    if not isinstance(placeholder, str) or not placeholder:
        placeholder = line_text[start_py:end_py]
    return (start_py, end_py, placeholder)


def convert_code_actions(result):
    """codeAction 結果を候補リストにする。

    CodeAction と Command の両方を受け付ける。戻り値の各要素:
    {title, kind, edit, command, raw, is_preferred}
    edit / command が無いものは codeAction/resolve 対象 (raw 保持)。
    """
    actions = []
    for item in (result or []):
        if not isinstance(item, dict):
            continue
        title = item.get("title")
        if not isinstance(title, str) or not title:
            continue
        command = item.get("command")
        if isinstance(command, str):
            # Command 形式 {title, command, arguments}
            command = {"title": title, "command": command,
                       "arguments": item.get("arguments") or []}
        elif not isinstance(command, dict) \
                or not isinstance(command.get("command"), str):
            command = None
        actions.append({
            "title": title,
            "kind": item.get("kind") or "",
            "edit": item.get("edit"),
            "command": command,
            "raw": item,
            "is_preferred": bool(item.get("isPreferred")),
        })
    # preferred を先頭へ (サーバーの並びは他は保つ)
    actions.sort(key=lambda a: 0 if a["is_preferred"] else 1)
    return actions


# --- クライアント本体 ---

class LspClient:
    """1言語・1ルート分の LSP クライアント。メインスレッドからだけ触る。

    受信スレッドは生メッセージをキューへ入れるだけで、状態変更は
    poll() の中 (メインループ) で行う。
    """

    def __init__(self, enabled=True, command_override="",
                 root_path=None, which=None, popen=None,
                 clock=None, language="python", managed_dir=None):
        spec = LANGUAGE_REGISTRY.get(language) \
            if isinstance(language, str) else language
        if spec is None:
            raise ValueError(f"unsupported LSP language: {language}")
        self.spec = spec
        self.language = spec.id
        self.enabled = bool(enabled)
        self.command_override = command_override or ""
        self.root_path = root_path or os.getcwd()
        self.managed_dir = managed_dir
        self._which = which
        self._popen = popen or subprocess.Popen
        self._clock = clock or time.monotonic
        # idle / starting / ready / unavailable / failed / disabled
        self.state = "idle" if self.enabled else "disabled"
        self.server_name = ""
        self.reason = "" if self.enabled else "disabled in settings"
        self.failure_count = 0
        self._proc = None
        self._reader = None
        self._events = queue.Queue()
        self._next_id = 1
        self._pending = {}  # id -> {kind, context, deadline}
        self._desired = {}  # uri -> {path, text, snapshot}
        self._open = {}     # uri -> {version, snapshot, text}
        self._change_due = {}  # uri -> 送信予定時刻
        self._diagnostics = {}  # uri -> [診断...]
        self._shutdown = False
        self.server_capabilities = {}
        # workspace/applyEdit をエディタ側で適用するコールバック。
        # edit -> {"applied": bool, "failureReason": str} を返す。
        # poll() (メインスレッド) の中から呼ばれる。
        self.apply_edit_handler = None

    # -- 状態表示 --

    @property
    def ready(self):
        return self.state == "ready"

    @property
    def status_text(self):
        if self.state == "ready":
            return f"LSP:{self.server_name}"
        if self.state == "starting":
            return "LSP:..."
        return "LSP:off"

    def _set_unavailable(self, reason):
        self.state = "unavailable"
        self.reason = reason

    def _note_failure(self, reason):
        self.failure_count += 1
        self.reason = reason
        if self.failure_count >= MAX_FAILURES:
            self.state = "failed"
            self._kill_proc()

    # -- 起動 --

    def ensure_started(self):
        """必要ならサーバー起動を始める。待たない。開始したら True。"""
        if not self.enabled or self._shutdown:
            return False
        if self.state in ("starting", "ready", "unavailable",
                          "failed", "disabled"):
            return False
        argv, name, error = find_server_command(
            self.command_override, which=self._which,
            language=self.spec, managed_dir=self.managed_dir)
        if not argv:
            self.server_name = name
            self._set_unavailable(error)
            return False
        self.server_name = name
        try:
            self._proc = self._popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=self.root_path if os.path.isdir(self.root_path)
                else None,
            )
        except OSError as e:
            self._note_failure(f"cannot start {name}: {e}")
            if self.state != "failed":
                # 起動自体ができないなら再試行しても同じ。諦める。
                self._set_unavailable(self.reason)
            return False
        self.state = "starting"
        self._reader = threading.Thread(
            target=self._read_loop, args=(self._proc,),
            daemon=True, name="caffee-lsp-reader")
        self._reader.start()
        root_uri = path_to_uri(self.root_path)
        initialize_params = {
            "processId": os.getpid(),
            "rootUri": root_uri,
            "workspaceFolders": [
                {"uri": root_uri, "name": os.path.basename(
                    self.root_path) or "root"}],
            "capabilities": {
                "textDocument": {
                    "synchronization": {
                        "didSave": True,
                        "dynamicRegistration": False,
                    },
                    "publishDiagnostics": {
                        "relatedInformation": False,
                    },
                    "definition": {"linkSupport": True},
                    "references": {"dynamicRegistration": False},
                    "hover": {"contentFormat": ["plaintext",
                                                "markdown"]},
                    "completion": {
                        "completionItem": {"snippetSupport": False},
                    },
                    "rename": {
                        "dynamicRegistration": False,
                        "prepareSupport": True,
                        "prepareSupportDefaultBehavior": 1,
                        "honorsChangeAnnotations": False,
                    },
                    "codeAction": {
                        "dynamicRegistration": False,
                        "codeActionLiteralSupport": {
                            "codeActionKind": {"valueSet": [
                                "", "quickfix", "refactor",
                                "refactor.extract",
                                "refactor.inline",
                                "refactor.rewrite", "source",
                                "source.organizeImports",
                                "source.fixAll"]}},
                        "isPreferredSupport": True,
                        "resolveSupport": {
                            "properties": ["edit", "command"]},
                        "dataSupport": True,
                    },
                },
                "workspace": {
                    "configuration": True,
                    "applyEdit": True,
                    "workspaceEdit": {
                        "documentChanges": True,
                        "resourceOperations": [],
                        "failureHandling": "abort",
                        "normalizesLineEndings": True,
                        "changeAnnotationSupport": {
                            "groupsOnLabel": False},
                    },
                    "executeCommand": {
                        "dynamicRegistration": False},
                },
            },
            "general": {"positionEncodings": ["utf-16"]},
        }
        if self.spec.initialization_options:
            initialize_params["initializationOptions"] = \
                self.spec.initialization_options
        self._send_request("initialize", initialize_params,
                           kind="initialize", context={},
                           timeout=INITIALIZE_TIMEOUT_SEC)
        return True

    def _read_loop(self, proc):
        try:
            while True:
                message = read_message(proc.stdout)
                if message is None:
                    break
                self._events.put(message)
        except Exception as e:  # 壊れた出力でエディタを巻き込まない
            self._events.put({"_lsp_error": str(e)})
        finally:
            self._events.put({"_lsp_closed": True})

    # -- 送信 --

    def _send(self, message):
        proc = self._proc
        if proc is None or proc.stdin is None:
            return False
        try:
            proc.stdin.write(encode_message(message))
            proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def _send_request(self, method, params, kind, context,
                      timeout=REQUEST_TIMEOUT_SEC):
        request_id = self._next_id
        self._next_id += 1
        if not self._send({"jsonrpc": "2.0", "id": request_id,
                           "method": method, "params": params}):
            return None
        self._pending[request_id] = {
            "kind": kind, "context": context,
            "deadline": self._clock() + timeout,
        }
        return request_id

    def _send_notification(self, method, params):
        return self._send({"jsonrpc": "2.0", "method": method,
                           "params": params})

    # -- ドキュメント同期 --

    def set_document(self, path, text, snapshot):
        """開いている対象ファイルの現在内容を伝える (毎回呼んでよい)。"""
        if not self.enabled:
            return
        uri = path_to_uri(path)
        current = self._desired.get(uri)
        if current and current["snapshot"] == snapshot:
            return
        self._desired[uri] = {"path": path, "text": text,
                              "snapshot": snapshot}
        if self.ready:
            self._change_due[uri] = self._clock() + CHANGE_DEBOUNCE_SEC

    def remove_document(self, path):
        uri = path_to_uri(path)
        self._desired.pop(uri, None)
        self._change_due.pop(uri, None)
        self._diagnostics.pop(uri, None)
        if uri in self._open:
            del self._open[uri]
            if self.ready:
                self._send_notification(
                    "textDocument/didClose",
                    {"textDocument": {"uri": uri}})

    def mark_saved(self, path, text, snapshot):
        self.set_document(path, text, snapshot)
        if not self.ready:
            return
        uri = path_to_uri(path)
        self._flush_document(uri)
        if uri in self._open:
            self._send_notification(
                "textDocument/didSave",
                {"textDocument": {"uri": uri}, "text": text})

    def _flush_document(self, uri):
        desired = self._desired.get(uri)
        if not desired or not self.ready:
            return
        opened = self._open.get(uri)
        if opened is None:
            self._open[uri] = {"version": 1,
                               "snapshot": desired["snapshot"],
                               "text": desired["text"]}
            self._send_notification("textDocument/didOpen", {
                "textDocument": {
                    "uri": uri,
                    "languageId": self.spec.language_id_for(
                        desired["path"]),
                    "version": 1,
                    "text": desired["text"],
                }})
        elif opened["snapshot"] != desired["snapshot"]:
            opened["version"] += 1
            opened["snapshot"] = desired["snapshot"]
            opened["text"] = desired["text"]
            self._send_notification("textDocument/didChange", {
                "textDocument": {"uri": uri,
                                 "version": opened["version"]},
                "contentChanges": [{"text": desired["text"]}],
            })
        self._change_due.pop(uri, None)

    def _flush_due_documents(self):
        now = self._clock()
        for uri, due in list(self._change_due.items()):
            if now >= due:
                self._flush_document(uri)

    def document_lines(self, path):
        uri = path_to_uri(path)
        desired = self._desired.get(uri)
        if desired:
            return desired["text"].split("\n")
        return None

    def diagnostics_for(self, path):
        return list(self._diagnostics.get(path_to_uri(path), []))

    # -- リクエスト (非同期。結果は poll() のイベントで返る) --

    def _position_params(self, path, line, col, line_text):
        return {
            "textDocument": {"uri": path_to_uri(path)},
            "position": {
                "line": line,
                "character": py_index_to_utf16(line_text, col),
            },
        }

    def request_definition(self, path, line, col, line_text, context):
        if not self.ready:
            return False
        self._flush_document(path_to_uri(path))
        return self._send_request(
            "textDocument/definition",
            self._position_params(path, line, col, line_text),
            kind="definition", context=context) is not None

    def request_hover(self, path, line, col, line_text, context):
        if not self.ready:
            return False
        self._flush_document(path_to_uri(path))
        return self._send_request(
            "textDocument/hover",
            self._position_params(path, line, col, line_text),
            kind="hover", context=context) is not None

    def request_completion(self, path, line, col, line_text, context):
        if not self.ready:
            return False
        self._flush_document(path_to_uri(path))
        return self._send_request(
            "textDocument/completion",
            self._position_params(path, line, col, line_text),
            kind="completion", context=context,
            timeout=COMPLETION_TIMEOUT_SEC) is not None

    # -- リネーム / 参照 / コードアクション --

    def _capability(self, name):
        """サーバー能力の有無。能力が全く返っていない場合は None
        (不明なので試してみる)。宣言済みで無ければ False。"""
        if not self.server_capabilities:
            return None
        return bool(self.server_capabilities.get(name))

    @property
    def supports_rename(self):
        return self._capability("renameProvider") is not False

    @property
    def supports_prepare_rename(self):
        provider = self.server_capabilities.get("renameProvider")
        return isinstance(provider, dict) \
            and bool(provider.get("prepareProvider"))

    @property
    def supports_references(self):
        return self._capability("referencesProvider") is not False

    @property
    def supports_code_action(self):
        return self._capability("codeActionProvider") is not False

    @property
    def supports_code_action_resolve(self):
        provider = self.server_capabilities.get(
            "codeActionProvider")
        return isinstance(provider, dict) \
            and bool(provider.get("resolveProvider"))

    def request_prepare_rename(self, path, line, col, line_text,
                               context):
        if not self.ready:
            return False
        self._flush_document(path_to_uri(path))
        context = dict(context or {})
        context.setdefault("line_text", line_text)
        return self._send_request(
            "textDocument/prepareRename",
            self._position_params(path, line, col, line_text),
            kind="prepare_rename", context=context,
            timeout=EDIT_REQUEST_TIMEOUT_SEC) is not None

    def request_rename(self, path, line, col, line_text, new_name,
                       context):
        if not self.ready:
            return False
        self._flush_document(path_to_uri(path))
        params = self._position_params(path, line, col, line_text)
        params["newName"] = new_name
        return self._send_request(
            "textDocument/rename", params,
            kind="rename", context=context,
            timeout=EDIT_REQUEST_TIMEOUT_SEC) is not None

    def request_references(self, path, line, col, line_text,
                           context):
        if not self.ready:
            return False
        self._flush_document(path_to_uri(path))
        params = self._position_params(path, line, col, line_text)
        params["context"] = {"includeDeclaration": True}
        return self._send_request(
            "textDocument/references", params,
            kind="references", context=context,
            timeout=EDIT_REQUEST_TIMEOUT_SEC) is not None

    def request_code_action(self, path, start, end, lines,
                            diagnostics, context):
        """start/end は (line, py_col)。diagnostics は生の診断。"""
        if not self.ready:
            return False
        self._flush_document(path_to_uri(path))

        def position(point):
            line_no, col = point
            line_text = lines[line_no] \
                if 0 <= line_no < len(lines) else ""
            return {"line": line_no,
                    "character": py_index_to_utf16(line_text, col)}

        return self._send_request(
            "textDocument/codeAction",
            {"textDocument": {"uri": path_to_uri(path)},
             "range": {"start": position(start),
                       "end": position(end)},
             "context": {"diagnostics": diagnostics or []}},
            kind="code_action", context=context,
            timeout=EDIT_REQUEST_TIMEOUT_SEC) is not None

    def request_code_action_resolve(self, action, context):
        if not self.ready:
            return False
        return self._send_request(
            "codeAction/resolve", action,
            kind="code_action_resolve", context=context,
            timeout=EDIT_REQUEST_TIMEOUT_SEC) is not None

    def request_execute_command(self, command, context):
        if not self.ready:
            return False
        return self._send_request(
            "workspace/executeCommand",
            {"command": command.get("command"),
             "arguments": command.get("arguments") or []},
            kind="execute_command", context=context,
            timeout=EDIT_REQUEST_TIMEOUT_SEC) is not None

    # -- 受信処理 (メインループから) --

    def poll(self):
        """溜まったイベントを処理し、エディタ向けイベント列を返す。

        イベント: {type: diagnostics|definition|hover|completion|
                        status, ...}
        definition/hover/completion は context をそのまま返す。
        失敗・タイムアウト時は result が None / 空で返るので、
        呼び出し側は従来方式へフォールバックする。
        """
        events = []
        if not self.enabled:
            return events
        self._flush_due_documents()
        while True:
            try:
                message = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                self._handle_message(message, events)
            except Exception:
                # 1件の壊れたメッセージで全体を止めない
                continue
        self._check_deadlines(events)
        if self._proc is not None and self.state in (
                "starting", "ready") and self._proc.poll() is not None:
            self._handle_server_gone("language server exited", events)
        return events

    def _handle_message(self, message, events):
        if message.get("_lsp_closed"):
            if self.state in ("starting", "ready"):
                self._handle_server_gone(
                    "language server closed the connection", events)
            return
        if message.get("_lsp_error"):
            if self.state in ("starting", "ready"):
                self._handle_server_gone(
                    f"language server protocol error: "
                    f"{message['_lsp_error']}", events)
            return
        method = message.get("method")
        if method and "id" in message:
            # サーバーからのリクエスト。最低限の応答だけ返す。
            self._answer_server_request(message)
            return
        if method == "textDocument/publishDiagnostics":
            params = message.get("params") or {}
            uri = params.get("uri")
            desired = self._desired.get(uri)
            if uri and desired:
                lines = desired["text"].split("\n")
                diagnostics = convert_diagnostics(
                    desired["path"], params.get("diagnostics"), lines)
                self._diagnostics[uri] = diagnostics
                events.append({"type": "diagnostics",
                               "path": desired["path"],
                               "diagnostics": diagnostics})
            return
        if method:
            return  # その他の通知は無視
        request_id = message.get("id")
        pending = self._pending.pop(request_id, None)
        if pending is None:
            return
        kind = pending["kind"]
        context = pending["context"]
        if "error" in message:
            error = message.get("error") or {}
            detail = error.get("message") or "request failed"
            if kind == "initialize":
                self._handle_server_gone(
                    f"initialize failed: {detail}", events)
            else:
                events.append({"type": kind, "context": context,
                               "result": None, "error": str(detail)})
            return
        result = message.get("result")
        if kind == "initialize":
            if isinstance(result, dict) and isinstance(
                    result.get("capabilities"), dict):
                self.server_capabilities = result["capabilities"]
            self.state = "ready"
            self.failure_count = 0
            self.reason = ""
            self._send_notification("initialized", {})
            for uri in list(self._desired):
                self._flush_document(uri)
            events.append({"type": "status",
                           "status": self.status_text})
        elif kind == "definition":
            events.append({
                "type": "definition", "context": context,
                "result": convert_definition(
                    result, self._lines_for_path)})
        elif kind == "hover":
            events.append({"type": "hover", "context": context,
                           "result": convert_hover(result)})
        elif kind == "completion":
            items = convert_completion_items(
                result, context.get("prefix", ""))
            events.append({
                "type": "completion", "context": context,
                "result": [item["text"] for item in items],
                "items": items})
        elif kind == "prepare_rename":
            line_text = context.get("line_text", "")
            events.append({
                "type": "prepare_rename", "context": context,
                "result": convert_prepare_rename(result, line_text)})
        elif kind == "rename":
            events.append({"type": "rename", "context": context,
                           "result": result})
        elif kind == "references":
            events.append({
                "type": "references", "context": context,
                "result": convert_definition(
                    result, self._lines_for_path)})
        elif kind == "code_action":
            events.append({
                "type": "code_action", "context": context,
                "result": convert_code_actions(result)})
        elif kind == "code_action_resolve":
            actions = convert_code_actions(
                [result] if isinstance(result, dict) else [])
            events.append({
                "type": "code_action_resolve", "context": context,
                "result": actions[0] if actions else None})
        elif kind == "execute_command":
            events.append({
                "type": "execute_command", "context": context,
                "result": result})

    def _lines_for_path(self, path):
        lines = self.document_lines(path)
        if lines is not None:
            return lines
        try:
            with open(path, "r", encoding="utf-8",
                      errors="replace") as f:
                return f.read(2 * 1024 * 1024).split("\n")
        except OSError:
            return []

    def _answer_server_request(self, message):
        method = message.get("method")
        params = message.get("params") or {}
        if method == "workspace/applyEdit":
            handler = self.apply_edit_handler
            if handler is None:
                result = {"applied": False,
                          "failureReason":
                          "applyEdit is not available"}
            else:
                try:
                    outcome = handler(params.get("edit"),
                                      params.get("label"))
                except Exception as e:
                    outcome = {"applied": False,
                               "failureReason": str(e)}
                if isinstance(outcome, dict):
                    result = outcome
                else:
                    result = {"applied": bool(outcome)}
        elif method == "workspace/configuration":
            items = params.get("items") or []
            configuration = self.spec.configuration or {}
            result = [
                configuration.get(item.get("section"))
                if isinstance(item, dict) else None
                for item in items]
        else:
            result = None
        self._send({"jsonrpc": "2.0", "id": message.get("id"),
                    "result": result})

    def _check_deadlines(self, events):
        now = self._clock()
        for request_id, pending in list(self._pending.items()):
            if now < pending["deadline"]:
                continue
            del self._pending[request_id]
            kind = pending["kind"]
            if kind == "initialize":
                self._handle_server_gone(
                    "language server did not respond", events)
            else:
                self._note_failure(f"{kind} timed out")
                events.append({"type": kind,
                               "context": pending["context"],
                               "result": None, "error": "timed out"})

    def _handle_server_gone(self, reason, events):
        was_active = self.state in ("starting", "ready")
        self._kill_proc()
        self._open.clear()
        self._diagnostics.clear()
        pending = list(self._pending.values())
        self._pending.clear()
        if not was_active:
            return
        self._note_failure(reason)
        if self.state != "failed":
            # 一度死んだら自動再起動はしない (再起動ループ防止)。
            # 次回起動時にまた試す。
            self.state = "unavailable"
        for item in pending:
            if item["kind"] != "initialize":
                events.append({"type": item["kind"],
                               "context": item["context"],
                               "result": None, "error": reason})
        events.append({"type": "status", "status": self.status_text,
                       "reason": self.reason})

    def _kill_proc(self):
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
        except OSError:
            pass
        for stream in (proc.stdin, proc.stdout):
            try:
                if stream is not None:
                    stream.close()
            except (OSError, ValueError):
                pass

    def shutdown(self):
        """終了時に子プロセスを残さない。長く待たない。"""
        self._shutdown = True
        proc = self._proc
        if proc is None:
            return
        if self.state == "ready":
            self._send({"jsonrpc": "2.0", "id": self._next_id,
                        "method": "shutdown", "params": None})
            self._send_notification("exit", None)
        self._proc = None
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except OSError:
            pass
        for stream in (proc.stdin, proc.stdout):
            try:
                if stream is not None:
                    stream.close()
            except (OSError, ValueError):
                pass


class LspManager:
    """(言語, ルート) ごとのクライアントを束ねる。

    Python と Go のタブを同時に開けば両サーバーが並行して動き、
    片方が死んでももう片方と他言語のフォールバックには影響しない。
    サーバー起動はファイルが開かれるまで遅延する。
    """

    def __init__(self, enabled=True, command_override="",
                 root_path=None, which=None, popen=None, clock=None,
                 managed_dir=None):
        self.enabled = bool(enabled)
        # lsp_command 設定の正規化結果 {言語id: コマンド}
        self.command_overrides = normalize_lsp_command(
            command_override)
        self.root_path = root_path or os.getcwd()
        self.managed_dir = managed_dir
        self._which = which
        self._popen = popen
        self._clock = clock
        self._clients = {}  # (language_id, root) -> LspClient
        self._document_clients = {}  # path -> (language_id, root)
        self._apply_edit_handler = None

    # -- クライアント取得 --

    def root_for_file(self, filename):
        spec = language_for_filename(filename)
        if spec is None:
            return None
        return find_project_root(spec, filename, self.root_path)

    def client_for_file(self, filename, create=True):
        """ファイルに対応するクライアント。対象外言語なら None。"""
        spec = language_for_filename(filename)
        if spec is None:
            return None
        root = find_project_root(spec, filename, self.root_path)
        key = (spec.id, root)
        client = self._clients.get(key)
        if client is None and create:
            override = self.command_overrides.get(spec.id)
            # 辞書形式で空文字が指定された言語は個別に無効化する。
            language_enabled = self.enabled and override != ""
            client = LspClient(
                enabled=language_enabled,
                command_override=override or "",
                root_path=root, which=self._which,
                popen=self._popen, clock=self._clock,
                language=spec, managed_dir=self.managed_dir)
            client.apply_edit_handler = self._apply_edit_handler
            self._clients[key] = client
        return client

    def set_apply_edit_handler(self, handler):
        """workspace/applyEdit の適用先を全クライアントへ伝える。"""
        self._apply_edit_handler = handler
        for client in self._clients.values():
            client.apply_edit_handler = handler

    @property
    def clients(self):
        return list(self._clients.values())

    def active_for_file(self, filename):
        client = self.client_for_file(filename, create=False)
        return bool(client and client.ready)

    def status_text_for(self, filename):
        client = self.client_for_file(filename, create=False)
        if client is None:
            return "LSP:off" if is_lsp_filename(filename) else ""
        return client.status_text

    # -- ドキュメント同期・リクエストの振り分け --

    def ensure_started_for_file(self, filename):
        client = self.client_for_file(filename)
        return client.ensure_started() if client else False

    def set_document(self, path, text, snapshot):
        client = self.client_for_file(path)
        if client is None:
            return
        self._document_clients[os.path.abspath(path)] = (
            client.language, client.root_path)
        client.set_document(path, text, snapshot)

    def remove_document(self, path):
        key = self._document_clients.pop(os.path.abspath(path), None)
        client = self._clients.get(key) if key else \
            self.client_for_file(path, create=False)
        if client is not None:
            client.remove_document(path)

    def mark_saved(self, path, text, snapshot):
        client = self.client_for_file(path)
        if client is not None:
            self._document_clients[os.path.abspath(path)] = (
                client.language, client.root_path)
            client.mark_saved(path, text, snapshot)

    def request_definition(self, path, line, col, line_text, context):
        client = self.client_for_file(path, create=False)
        return bool(client and client.request_definition(
            path, line, col, line_text, context))

    def request_hover(self, path, line, col, line_text, context):
        client = self.client_for_file(path, create=False)
        return bool(client and client.request_hover(
            path, line, col, line_text, context))

    def request_completion(self, path, line, col, line_text, context):
        client = self.client_for_file(path, create=False)
        return bool(client and client.request_completion(
            path, line, col, line_text, context))

    def request_prepare_rename(self, path, line, col, line_text,
                               context):
        client = self.client_for_file(path, create=False)
        return bool(client and client.request_prepare_rename(
            path, line, col, line_text, context))

    def request_rename(self, path, line, col, line_text, new_name,
                       context):
        client = self.client_for_file(path, create=False)
        return bool(client and client.request_rename(
            path, line, col, line_text, new_name, context))

    def request_references(self, path, line, col, line_text,
                           context):
        client = self.client_for_file(path, create=False)
        return bool(client and client.request_references(
            path, line, col, line_text, context))

    def request_code_action(self, path, start, end, lines,
                            diagnostics, context):
        client = self.client_for_file(path, create=False)
        return bool(client and client.request_code_action(
            path, start, end, lines, diagnostics, context))

    def request_code_action_resolve(self, path, action, context):
        client = self.client_for_file(path, create=False)
        return bool(client and client.request_code_action_resolve(
            action, context))

    def request_execute_command(self, path, command, context):
        client = self.client_for_file(path, create=False)
        return bool(client and client.request_execute_command(
            command, context))

    # -- イベント集約 --

    def poll(self):
        """全クライアントのイベントを集める。

        各イベントに language / root を付けるので、呼び出し側は
        言語単位で診断の差し替えやフォールバックを分離できる。
        """
        events = []
        for client in list(self._clients.values()):
            for event in client.poll():
                event.setdefault("language", client.language)
                event.setdefault("root", client.root_path)
                events.append(event)
        return events

    def language_override(self, language_id):
        """その言語の lsp_command 上書き (無ければ None)。

        空文字は「その言語を無効化」の明示指定。
        """
        return self.command_overrides.get(language_id)

    def reset_language(self, language_id):
        """その言語のクライアントを止めて捨てる。

        管理サーバーのインストール/アンインストール後に呼ぶと、
        次の同期で新しい検出結果で起動し直す (再起動不要)。
        他言語のクライアントには触らない。
        """
        for key, client in list(self._clients.items()):
            if key[0] != language_id:
                continue
            try:
                client.shutdown()
            except Exception:
                pass
            del self._clients[key]
        for path, key in list(self._document_clients.items()):
            if key[0] == language_id:
                del self._document_clients[path]

    def shutdown(self):
        for client in list(self._clients.values()):
            try:
                client.shutdown()
            except Exception:
                pass
        self._clients.clear()
        self._document_clients.clear()
