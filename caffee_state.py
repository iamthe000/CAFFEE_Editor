"""永続化と起動時確認まわり。

セッション・最近開いたファイルの保存/復元、設定値の検証
(sanitize_config)、アップデート確認（バージョン比較・PyPI の
最新安定版取得・pip 実行結果のパース）。JSON の読み書きもここに置く。
"""
import json
import os
import re
import sys
import tempfile

from caffee_files import canonical_path, is_safe_child_name


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data, indent=None):
    """JSON を一時ファイル経由で原子的に書く。成功したら True。

    一時ファイル名は呼び出しごとに一意にする。PID 固定の名前にすると、
    同じプロセスの複数スレッド (アップデート確認と設定保存など) が
    同じ一時ファイルを奪い合って、片方の os.replace が失敗したり
    書きかけの内容が置き換わったりする。
    """
    directory = os.path.dirname(os.path.abspath(path))
    tmp = None
    try:
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            dir=directory,
            prefix="." + os.path.basename(path) + ".",
            suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent)
        os.replace(tmp, path)
        tmp = None
        return True
    except (OSError, TypeError, ValueError):
        return False
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def session_restore_mode(value):
    """session_restore 設定値を "auto" / "manual" / "off" に正規化する。

    True (デフォルト): セッションを保存し、スタート画面で選んだ時だけ復元。
    "auto": 起動時に自動復元 (従来動作)。
    False / "off": セッションを保存も復元もしない。
    不明な値は "manual" に寄せる。
    """
    if value is True:
        return "manual"
    if value is False:
        return "off"
    if isinstance(value, str):
        v = value.strip().lower()
        if v == "auto":
            return "auto"
        if v in ("off", "false", "no", "0", "none"):
            return "off"
        return "manual"
    return "manual"


def normalize_session_restore_value(value):
    """session_restore を保存用の正規形 (True / "auto" / False) にする。

    sanitize_config・:set・設定画面で同じ正規化を使うための共通処理。
    解釈できない値は None を返す (呼び出し側でデフォルト/エラーにする)。
    """
    if value is True:
        return True
    if value is False:
        return False
    if isinstance(value, str):
        v = value.strip().lower()
        if v == "auto":
            return "auto"
        if v in ("manual", "true", "on", "yes", "1"):
            return True
        if v in ("off", "false", "no", "0", "none"):
            return False
    return None


def _nearest_kept_index(kept_orig_indices, orig_active):
    """除外された active の代わりに、最も近い残存タブの位置を返す。

    kept_orig_indices は残ったタブの元インデックスのリスト。
    active 自身が残っていればそれ、なければ直後の残存タブ、
    それもなければ最後の残存タブを選ぶ。
    """
    if not kept_orig_indices:
        return 0
    if not isinstance(orig_active, int) or isinstance(orig_active, bool):
        orig_active = 0
    for pos, orig in enumerate(kept_orig_indices):
        if orig >= orig_active:
            return pos
    return len(kept_orig_indices) - 1


def save_session(path, tabs, active_idx):
    """開いているタブ (ファイル名とカーソル位置) を保存する。

    tabs は {"filename", "cursor_y", "cursor_x", "scroll_offset"} の
    dict のリスト。ファイル名のないタブは原則保存しないが、
    ピン留めされた無名タブだけは本文 ("lines") ごと保存して
    次回起動時に復元できるようにする (ピン留めしたのに消える
    事故防止)。ファイル名は絶対パスで保存する (次回起動時の
    カレントディレクトリに依存しない)。
    同じファイルの重複タブは先のものを残す。active タブが保存対象外
    (無名・疑似ファイル・重複) の場合は最も近い残存タブを active にする。
    """
    kept = []
    kept_orig = []
    seen = {}
    forced_active = None
    for i, t in enumerate(tabs):
        if not isinstance(t, dict):
            continue
        fn = t.get("filename")
        pinned_unnamed = (
            (not isinstance(fn, str) or not fn)
            and bool(t.get("pinned", False)))
        if not pinned_unnamed and (
                not isinstance(fn, str) or not fn or "://" in fn):
            continue
        if pinned_unnamed:
            entry = {"filename": None, "pinned": True}
            lines = t.get("lines")
            entry["lines"] = [str(line) for line in lines] \
                if isinstance(lines, list) and lines else [""]
        else:
            abs_fn = os.path.abspath(fn)
            canon = canonical_path(fn)
            if canon in seen:
                if i == active_idx:
                    forced_active = seen[canon]
                continue
            seen[canon] = len(kept)
            entry = dict(t)
            entry.pop("lines", None)
            entry["filename"] = abs_fn
            entry["pinned"] = bool(entry.get("pinned", False))
        for key in ("cursor_y", "cursor_x", "scroll_offset", "col_offset"):
            v = t.get(key, 0)
            entry[key] = max(0, v) if isinstance(v, int) \
                and not isinstance(v, bool) else 0
        kept.append(entry)
        kept_orig.append(i)
    data = {"tabs": kept,
            "active_idx": forced_active if forced_active is not None
            else _nearest_kept_index(kept_orig, active_idx)}
    return save_json(path, data)


def load_session(path):
    """保存されたセッションを返す。なければ None。

    存在しないファイルのタブは除外する。active タブが除外された場合は
    最も近い残存タブ (直後、なければ最後) を active にする。相対パスで
    保存された旧セッションは現在のカレントディレクトリ基準で解決し、
    絶対パスに直して返す。ピン留め無名タブ (filename=None, lines付き)
    はそのまま残す。
    """
    data = load_json(path, None)
    if not isinstance(data, dict):
        return None
    raw = data.get("tabs", [])
    if not isinstance(raw, list):
        return None
    tabs = []
    kept_orig = []
    seen = {}
    forced_active = None
    orig_active = data.get("active_idx", 0)
    for i, t in enumerate(raw):
        if not isinstance(t, dict):
            continue
        fn = t.get("filename")
        pinned_unnamed = (
            (fn is None or fn == "")
            and bool(t.get("pinned", False))
            and isinstance(t.get("lines"), list))
        if pinned_unnamed:
            entry = {"filename": None, "pinned": True,
                     "lines": [str(line) for line in t["lines"]] or [""]}
        else:
            if not isinstance(fn, str) or not fn or "://" in fn:
                continue
            if not os.path.isfile(fn):
                continue
            abs_fn = os.path.abspath(fn)
            canon = canonical_path(fn)
            if canon in seen:
                if i == orig_active:
                    forced_active = seen[canon]
                continue
            seen[canon] = len(tabs)
            entry = {"filename": abs_fn,
                     "pinned": bool(t.get("pinned", False))}
        # カーソル位置などが型違いでも落ちないよう正規化する
        for key in ("cursor_y", "cursor_x", "scroll_offset", "col_offset"):
            v = t.get(key, 0)
            entry[key] = max(0, v) if isinstance(v, int) \
                and not isinstance(v, bool) else 0
        tabs.append(entry)
        kept_orig.append(i)
    if not tabs:
        return None
    active = forced_active if forced_active is not None \
        else _nearest_kept_index(kept_orig, orig_active)
    return {"tabs": tabs, "active_idx": active}


def load_recent_files(path):
    """最近開いたファイルの一覧 (新しい順) を返す。存在しないものは除外。"""
    data = load_json(path, [])
    if not isinstance(data, list):
        return []
    return [p for p in data if isinstance(p, str) and os.path.exists(p)]


def add_recent_files(path, filenames, limit=20):
    """複数ファイルを最近開いたファイルへ一括追加して1回だけ保存する。

    戻り値: (recent, saved_ok)。filenames の先頭が最も新しい扱い。
    同一ファイル判定は realpath 基準 (symlink 別表記も重複にしない)。
    """
    names = [f for f in filenames if f]
    if not names:
        return load_recent_files(path), True
    seen = set()
    front = []
    for filename in names:
        canon = canonical_path(filename)
        if canon in seen:
            continue
        seen.add(canon)
        front.append(os.path.abspath(filename))
    recent = [p for p in load_recent_files(path)
              if canonical_path(p) not in seen]
    recent = (front + recent)[:limit]
    return recent, save_json(path, recent)


def add_recent_file(path, filename, limit=20):
    """filename を最近開いたファイルの先頭に追加して保存する。"""
    if not filename:
        return load_recent_files(path)
    recent, _ok = add_recent_files(path, [filename], limit=limit)
    return recent


CONFIG_RANGES = {
    "tab_width": (1, 16),
    "history_limit": (1, 10000),
    "backup_count": (0, 100),
    "splash_duration": (0, 10000),
    "explorer_width": (10, 200),
    "terminal_height": (1, 100),
    "autosave_interval": (1, 3600),
    "auto_lint_interval": (0, 3600),
    "minimap_width": (2, 50),
    "vertical_tab_width": (8, 40),
}


CONFIG_ENUMS = {
    "explorer_icon_theme": ("emoji", "nerd_font"),
    "tab_layout": ("horizontal", "vertical"),
}


def clamp_config_value(key, value):
    """数値設定を CONFIG_RANGES の範囲にクランプして返す。"""
    bounds = CONFIG_RANGES.get(key)
    if bounds and isinstance(value, (int, float)) \
            and not isinstance(value, bool):
        low, high = bounds
        return max(low, min(value, high))
    return value


def sanitize_config(user_config, defaults):
    """ユーザー設定をデフォルトの型に合わせて検証し、安全な dict を返す。

    型が合わない値はデフォルトに戻す。数値文字列 ("4") は数値へ変換する。
    数値は CONFIG_RANGES にクランプする。snippets は
    {言語: {トリガー: 本文}} の2段 dict として検証する (1段 dict として
    扱うとユーザー定義スニペットが全て消えてしまう)。
    defaults にないキーはそのまま残す (プラグイン設定など)。
    """
    import copy as _copy
    result = _copy.deepcopy(defaults)
    if not isinstance(user_config, dict):
        return result
    for key, value in user_config.items():
        if key not in defaults:
            result[key] = value
            continue
        default = defaults[key]
        if key == "session_restore":
            # bool に加えて "auto" 等の文字列も受け、正規形に揃える
            normalized = normalize_session_restore_value(value)
            if normalized is not None:
                result[key] = normalized
        elif key == "lsp_command":
            # 文字列 (従来通り Python 用) か {言語id: コマンド} の辞書
            if isinstance(value, str):
                result[key] = value
            elif isinstance(value, dict):
                result[key] = {
                    language: command
                    for language, command in value.items()
                    if isinstance(language, str) and language
                    and isinstance(command, str)
                }
        elif key in ("formatters", "linters"):
            # 言語/拡張子 -> コマンド。false / null / "" は
            # 「デフォルトも含めて無効」なので落とさず保持する
            if isinstance(value, dict):
                result[key] = {
                    k: v for k, v in value.items()
                    if isinstance(k, str) and k
                    and (isinstance(v, str) or v is False
                         or v is None)
                }
        elif key == "snippets":
            if isinstance(value, dict):
                cleaned = {}
                for language, entries in value.items():
                    if not (isinstance(language, str) and language
                            and isinstance(entries, dict)):
                        continue
                    cleaned[language] = {
                        trigger: body
                        for trigger, body in entries.items()
                        if isinstance(trigger, str) and trigger
                        and isinstance(body, str)
                    }
                result[key] = cleaned
        elif isinstance(default, bool):
            if isinstance(value, bool):
                result[key] = value
            elif isinstance(value, str) and value.strip().lower() in (
                    "true", "false", "1", "0", "yes", "no", "on", "off"):
                result[key] = value.strip().lower() in (
                    "true", "1", "yes", "on")
        elif isinstance(default, int):
            parsed = None
            if isinstance(value, bool):
                parsed = None
            elif isinstance(value, int):
                parsed = value
            elif isinstance(value, str):
                try:
                    parsed = int(value.strip())
                except ValueError:
                    parsed = None
            if parsed is not None:
                result[key] = clamp_config_value(key, parsed)
        elif isinstance(default, float):
            parsed = None
            if isinstance(value, (int, float)) \
                    and not isinstance(value, bool):
                parsed = float(value)
            elif isinstance(value, str):
                try:
                    parsed = float(value.strip())
                except ValueError:
                    parsed = None
            if parsed is not None:
                result[key] = clamp_config_value(key, parsed)
        elif isinstance(default, str):
            if isinstance(value, str):
                if key in CONFIG_ENUMS \
                        and value not in CONFIG_ENUMS[key]:
                    pass  # デフォルトのまま
                elif key == "backup_subdir" \
                        and not is_safe_child_name(value):
                    # 設定ディレクトリの外へバックアップを書かない
                    pass
                else:
                    result[key] = value
        elif isinstance(default, list):
            if isinstance(value, list):
                result[key] = [v for v in value if isinstance(v, str)]
        elif isinstance(default, dict):
            if isinstance(value, dict):
                merged = _copy.deepcopy(default)
                for k, v in value.items():
                    if isinstance(k, str) and isinstance(v, str):
                        merged[k] = v
                result[key] = merged
        else:
            result[key] = value
    return result




# --- アップデート確認と :upgrade の補助 ---

PYPI_JSON_URL = "https://pypi.org/pypi/caffee/json"


# 確認は起動時にだけ走る。成功したら次に起動しても24時間は確認せず、
# 失敗したら1時間空けて起動し直したときに再確認する (常駐タイマーはない)。
UPDATE_CHECK_INTERVAL = 24 * 60 * 60
UPDATE_RETRY_INTERVAL = 60 * 60


_PRE_LABELS = {
    "a": 0, "alpha": 0,
    "b": 1, "beta": 1,
    "c": 2, "rc": 2, "pre": 2, "preview": 2,
}


_VERSION_RE = re.compile(
    r"^\s*(?:(\d+)!)?"                       # epoch
    r"(\d+(?:\.\d+)*)"                       # release segment
    r"(?:[-_.]?(alpha|beta|preview|pre|rc|a|b|c)[-_.]?(\d*))?"  # pre-release
    r"(?:(?:-(\d+))|(?:[-_.]?post[-_.]?(\d*)))?"                # post-release
    r"(?:[-_.]?dev[-_.]?(\d*))?"             # dev-release
    r"(?:\+([0-9a-z]+(?:[-_.][0-9a-z]+)*))?"  # local version
    r"\s*$",
    re.IGNORECASE,
)


def parse_version(version):
    """PEP 440 のバージョン文字列を比較可能なキーに変換する。

    解析できない文字列には None を返す。packaging に依存しない
    自前実装で、epoch / pre / post / dev / local を扱う。
    例: 2.12.0b1 < 2.12.0 < 2.12.0.post1、2.11.0 < 2.12.0b1
    """
    if not isinstance(version, str):
        return None
    m = _VERSION_RE.match(version)
    if not m:
        return None
    epoch_s, release_s, pre_label, pre_num, post_dash, post_num, dev_num, local = m.groups()
    epoch = int(epoch_s) if epoch_s else 0
    release = tuple(int(p) for p in release_s.split("."))
    while release and release[-1] == 0:
        release = release[:-1]
    post = None
    if post_dash is not None:
        post = int(post_dash)
    elif post_num is not None:
        post = int(post_num) if post_num else 0
    dev = None
    if dev_num is not None:
        dev = int(dev_num) if dev_num else 0
    if pre_label is None and post is None and dev is not None:
        # 1.0.dev1 は 1.0a1 より前
        pre_key = (-1, 0)
    elif pre_label is None:
        # 正式版・post は pre より後
        pre_key = (3, 0)
    else:
        pre_key = (_PRE_LABELS[pre_label.lower()], int(pre_num) if pre_num else 0)
    post_key = -1 if post is None else post
    dev_key = float("inf") if dev is None else dev
    if local is None:
        local_key = (-1,)
    else:
        parts = []
        for part in re.split(r"[-_.]", local.lower()):
            if part.isdigit():
                parts.append((1, int(part), ""))
            else:
                parts.append((0, 0, part))
        local_key = (0, tuple(parts))
    return (epoch, release, pre_key, post_key, dev_key, local_key)


def is_prerelease(version):
    """pre / dev リリースなら True。解析不能な文字列も True 扱い
    (正式版として採用しない)。"""
    if not isinstance(version, str):
        return True
    m = _VERSION_RE.match(version)
    if not m:
        return True
    return m.group(3) is not None or m.group(7) is not None


def latest_stable_from_pypi(data):
    """PyPI JSON API のレスポンスから最新「正式版」バージョンを返す。

    releases のキーからプレリリースを除外し、ファイルが1つもない
    (または全て yanked の) バージョンも除外する。releases が使えない
    場合は info.version にフォールバックする。なければ None。
    """
    if not isinstance(data, dict):
        return None
    releases = data.get("releases")
    candidates = []
    if isinstance(releases, dict):
        for version, files in releases.items():
            if is_prerelease(version):
                continue
            if isinstance(files, list):
                if not files:
                    continue
                if all(isinstance(f, dict) and f.get("yanked") for f in files):
                    continue
            candidates.append(version)
    if not candidates:
        info = data.get("info")
        if isinstance(info, dict):
            version = info.get("version")
            if isinstance(version, str) and not is_prerelease(version):
                candidates.append(version)
    best = None
    best_key = None
    for version in candidates:
        key = parse_version(version)
        if key is not None and (best_key is None or key > best_key):
            best, best_key = version, key
    return best


def update_available(current_version, latest_version):
    """latest が current より新しい正式版なら True。"""
    if not latest_version or is_prerelease(latest_version):
        return False
    cur_key = parse_version(current_version)
    lat_key = parse_version(latest_version)
    if cur_key is None or lat_key is None:
        return False
    return lat_key > cur_key


def should_check_update(last_checked, now, interval=UPDATE_CHECK_INTERVAL,
                        last_failed=None,
                        retry_interval=UPDATE_RETRY_INTERVAL):
    """前回確認から interval 秒以上経っていれば True。

    前回が失敗 (last_failed が last_checked 以降) なら、成功時より
    短い retry_interval で再確認する。オフラインで起動した日は
    翌日まで確認できない、という状態を避けるため。
    """
    def _valid(value):
        return (isinstance(value, (int, float))
                and not isinstance(value, bool)
                and value == value and value <= now)
    if _valid(last_failed) and (not _valid(last_checked)
                                or last_failed >= last_checked):
        return now - last_failed >= retry_interval
    if not _valid(last_checked):
        return True
    return now - last_checked >= interval


def load_update_state(path):
    """前回確認時刻と最新正式版のキャッシュを読む。壊れていれば空 dict。"""
    data = load_json(path, {})
    return data if isinstance(data, dict) else {}


def save_update_state(path, last_checked, latest_version, last_failed=None):
    state = {
        "last_checked": last_checked,
        "latest_version": latest_version,
    }
    if last_failed is not None:
        state["last_failed"] = last_failed
    return save_json(path, state)


def update_check_failed_message():
    """アップデート確認に失敗したときの通知文。

    確認は起動時にだけ走る (常駐タイマーはない) ので、再確認は
    「約1時間後に起動し直したとき」になる。その前提を文面に出す。
    """
    return ("Update check failed (offline?). "
            "Will retry on a later startup, after about an hour.")


def fetch_latest_stable_version(url=PYPI_JSON_URL, timeout=3, opener=None):
    """PyPI から最新正式版を取得する。失敗時は黙って None。

    opener はテスト用の差し替え口: opener(url, timeout) が
    bytes か read() を持つオブジェクトを返す想定。
    """
    try:
        if opener is not None:
            raw = opener(url, timeout)
        else:
            import urllib.request
            request = urllib.request.Request(
                url, headers={"User-Agent": "caffee-update-check"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        if hasattr(raw, "read"):
            raw = raw.read()
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return latest_stable_from_pypi(json.loads(raw))
    except Exception:
        return None


def detect_install_method(executable=None, environ=None):
    """pipx / uv tool 経由のインストールなら "pipx" / "uv"、他は None。

    どちらも専用 venv の中から実行される。そこへ pip install すると
    pipx/uv の管理情報と食い違う (uv の venv には pip 自体がない) ので、
    :upgrade は実行せず、それぞれの更新コマンドを案内するために使う。
    判定は実行ファイルのパス (…/pipx/venvs/caffee/…、
    …/uv/tools/caffee/…) と PIPX_HOME / UV_TOOL_DIR で行う。
    """
    exe = executable or sys.executable or ""
    env = os.environ if environ is None else environ
    normalized = exe.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p]
    for var, method in (("PIPX_HOME", "pipx"), ("UV_TOOL_DIR", "uv")):
        home = (env.get(var) or "").replace("\\", "/").rstrip("/")
        if home and (normalized == home
                     or normalized.startswith(home + "/")):
            return method
    if "pipx" in parts:
        return "pipx"
    for i in range(len(parts) - 1):
        if parts[i] == "uv" and parts[i + 1] == "tools":
            return "uv"
    return None


def upgrade_guidance_message(install_method):
    """pipx / uv インストール向けの更新案内。対象外なら None。"""
    if install_method == "pipx":
        return "Installed via pipx: run 'pipx upgrade caffee' to update."
    if install_method == "uv":
        return "Installed via uv: run 'uv tool upgrade caffee' to update."
    return None


def update_notice_message(version, frozen=False, install_method=None):
    """アップデート通知のステータス文 (UIに合わせて英語)。

    frozen (単体バイナリ) や pipx / uv 経由では :upgrade が使えないので、
    実行できない案内を出さず、実際に使える更新方法を出す。
    """
    if frozen:
        return (f"caffee {version} is available. "
                "Download the new standalone binary to update.")
    guidance = upgrade_guidance_message(install_method)
    if guidance:
        return f"caffee {version} is available. {guidance}"
    return (f"caffee {version} is available. "
            "Run :upgrade (Ctrl+P) to update.")


def build_upgrade_command(executable=None):
    """pip で caffee を最新正式版へ更新するコマンドを組み立てる。

    プレリリースは含めない (beta 利用者が正式版へ移る想定)。
    """
    return [executable or sys.executable, "-m", "pip", "install",
            "--no-input", "--disable-pip-version-check",
            "--upgrade", "caffee"]


def is_frozen_executable():
    return bool(getattr(sys, "frozen", False)
                or "__compiled__" in globals()
                or os.environ.get("NUITKA_ONEFILE_PARENT"))


def parse_pip_upgrade_result(returncode, stdout, stderr):
    """pip install の結果を (成功か, ステータス文) に変換する。"""
    if returncode == 0:
        match = re.search(r"Successfully installed caffee-(\S+)", stdout or "")
        if match:
            return True, (f"Updated to caffee {match.group(1)}. "
                          "Please restart CAFFEE.")
        if "already satisfied" in (stdout or ""):
            return True, "caffee is already up to date."
        return True, "Upgrade finished. Please restart CAFFEE."
    combined = f"{stdout or ''}\n{stderr or ''}"
    if "externally-managed-environment" in combined:
        # PEP 668: システム Python への pip install が禁止されている
        # ステータス行で切れて対処コマンドが見えなくならない長さに
        return False, (
            "PEP 668: 'pipx upgrade caffee' / "
            "'uv tool upgrade' / venv.")
    if "No module named pip" in combined:
        # pipx / uv の venv 等、pip のない環境で :upgrade した場合。
        # 生のエラーだけでは対処が分からないので更新方法を案内する。
        return False, (
            "No pip: 'pipx upgrade caffee' / "
            "'uv tool upgrade caffee'.")
    lines = [line.strip() for line in (stderr or "").splitlines()
             if line.strip()]
    errors = [l for l in lines if "ERROR" in l or "error:" in l]
    detail = (errors[0] if errors else
              lines[-1] if lines else f"pip exited with code {returncode}")
    if len(detail) > 120:
        detail = detail[:117] + "..."
    return False, f"Upgrade failed: {detail}"


