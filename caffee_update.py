"""アップデート確認と :upgrade の補助。

バージョン比較、PyPI の最新安定版取得、pip 実行結果のパース。
"""
import json
import os
import re
import sys

from caffee_state import _load_json, _save_json


PYPI_JSON_URL = "https://pypi.org/pypi/caffee/json"


UPDATE_CHECK_INTERVAL = 24 * 60 * 60  # 成功時の確認は1日1回まで


UPDATE_RETRY_INTERVAL = 60 * 60  # 失敗時は1時間後に再確認する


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
    data = _load_json(path, {})
    return data if isinstance(data, dict) else {}


def save_update_state(path, last_checked, latest_version, last_failed=None):
    state = {
        "last_checked": last_checked,
        "latest_version": latest_version,
    }
    if last_failed is not None:
        state["last_failed"] = last_failed
    return _save_json(path, state)


def update_check_failed_message():
    """アップデート確認に失敗したときの通知文。"""
    return ("Update check failed (offline?). "
            "Will retry in about an hour.")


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


def update_notice_message(version):
    """アップデート通知のステータス文 (UIに合わせて英語)。"""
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
            "PEP 668: use 'pipx upgrade caffee' "
            "or install into a venv.")
    lines = [line.strip() for line in (stderr or "").splitlines()
             if line.strip()]
    errors = [l for l in lines if "ERROR" in l or "error:" in l]
    detail = (errors[0] if errors else
              lines[-1] if lines else f"pip exited with code {returncode}")
    if len(detail) > 120:
        detail = detail[:117] + "..."
    return False, f"Upgrade failed: {detail}"


