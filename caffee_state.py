"""永続化まわり。

セッション・最近開いたファイルの保存/復元と、設定値の検証
(sanitize_config)。JSON の読み書きもここに置く。
"""
import json
import os

from caffee_files import canonical_path, is_safe_child_name


def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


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
    return _save_json(path, data)


def load_session(path):
    """保存されたセッションを返す。なければ None。

    存在しないファイルのタブは除外する。active タブが除外された場合は
    最も近い残存タブ (直後、なければ最後) を active にする。相対パスで
    保存された旧セッションは現在のカレントディレクトリ基準で解決し、
    絶対パスに直して返す。ピン留め無名タブ (filename=None, lines付き)
    はそのまま残す。
    """
    data = _load_json(path, None)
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
    data = _load_json(path, [])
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
    return recent, _save_json(path, recent)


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
    "minimap_width": (2, 50),
}


CONFIG_ENUMS = {
    "explorer_icon_theme": ("emoji", "nerd_font"),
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


