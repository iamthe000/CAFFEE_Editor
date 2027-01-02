"""ファイル列挙・パス判定まわり。

ファジーオープン、:openall の対象収集、ファイラーの絞り込み/並び替え、
バックアップ名など、Editor の状態を持たないファイル系の純粋処理。
"""
import fnmatch
import os
import stat
import tempfile

from caffee_command import parse_command_args_detailed
from caffee_encoding import decode_bytes
from caffee_project import Gitignore


def fuzzy_score(query, candidate):
    """query が candidate に部分列として一致すればスコア、しなければ None。

    連続一致と単語境界 (区切り文字の直後・大文字) での一致を優遇し、
    短い候補を少し優遇する。大文字小文字は区別しない。
    """
    if not query:
        return 0
    q = query.lower()
    score = 0
    pos = 0
    prev_matched = False
    for i, ch in enumerate(candidate):
        if pos < len(q) and ch.lower()[:1] == q[pos]:
            bonus = 10
            if prev_matched:
                bonus += 15
            if i == 0 or candidate[i - 1] in "/_-. " or candidate[i].isupper():
                bonus += 10
            score += bonus
            pos += 1
            prev_matched = True
        else:
            prev_matched = False
    if pos < len(q):
        return None
    return score - len(candidate) // 10


def fuzzy_filter(query, candidates, limit=50):
    """候補をファジースコア順に並べて返す。"""
    scored = []
    for cand in candidates:
        s = fuzzy_score(query, cand)
        if s is not None:
            scored.append((s, cand))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [cand for _, cand in scored[:limit]]


def list_files_for_fuzzy(root=".", limit=5000, respect_gitignore=True):
    """root 以下を走査してファイルの相対パス一覧を返す。

    .git などの隠しディレクトリと __pycache__ / node_modules は除く。
    """
    skip_dirs = {"__pycache__", "node_modules", ".venv", "venv"}
    gi = Gitignore(root) if respect_gitignore else None
    results = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if not d.startswith(".") and d not in skip_dirs
            and not (gi is not None and gi.is_ignored(
                os.path.relpath(os.path.join(dirpath, d), root),
                is_dir=True))
        ]
        for name in filenames:
            if name == ".env" or name.startswith(".env."):
                continue
            full = os.path.join(dirpath, name)
            if not os.path.isfile(full):
                continue
            if gi is not None and gi.is_ignored(
                    os.path.relpath(full, root)):
                continue
            path = full
            if root != ".":
                path = os.path.relpath(path, root)
            else:
                path = os.path.relpath(path, ".")
            results.append(path)
            if len(results) >= limit:
                return sorted(results)
    return sorted(results)


OPENALL_MAX_FILE_SIZE = 1024 * 1024


OPENALL_CONFIRM_THRESHOLD = 50


OPENALL_MAX_FILES = 500


OPENALL_MAX_TOTAL_SIZE = 32 * 1024 * 1024


_OPENALL_SKIP_DIRS = {"__pycache__", "node_modules", ".venv", "venv"}


def canonical_path(path):
    """同一ファイル判定用の正規化パス。

    abspath だけでは symlink 経由や macOS の /tmp -> /private/tmp
    のような別表記を同一と判定できないので realpath で解決する。
    存在しないパスでも、存在する親までの解決は行われる。
    """
    return os.path.normcase(os.path.realpath(os.path.expanduser(path)))


def is_openall_excluded_root(path):
    """path 自体が :openall の除外対象 (.git 等) か。

    "." / ".." / ルート "/" は除外しない (明示指定として扱う)。
    """
    name = os.path.basename(os.path.abspath(path))
    if not name or name in (".", ".."):
        return False
    return (name.startswith(".") or name in _OPENALL_SKIP_DIRS
            or is_secret_filename(name))


def parse_openall_command(rest):
    """`:openall` の引数を解釈する。

    戻り値: (options dict, error)。options は directory / recursive。
    -r/--recursive で再帰。ディレクトリ省略時はカレント。
    空白を含むパスは引用符で囲むか、そのまま続けて書ける
    (:openall -r my dir は "my dir" として扱う)。
    """
    options = {"directory": ".", "recursive": False}
    # 引用符付きの "-r" はフラグではなくディレクトリ名として扱う
    parts, error = parse_command_args_detailed(rest)
    if error:
        return options, error
    dir_parts = []
    i = 0
    while i < len(parts):
        part, quoted = parts[i]
        if part == "--" and not quoted and not dir_parts:
            dir_parts.extend(text for text, _q in parts[i + 1:])
            break
        if part in ("-r", "--recursive") and not quoted and not dir_parts:
            options["recursive"] = True
        elif (part.startswith("-") and part != "-" and not quoted
              and not dir_parts):
            return options, f"Unknown option: {part} (Usage: openall [-r] [directory])"
        else:
            dir_parts.append(part)
        i += 1
    if dir_parts:
        options["directory"] = " ".join(dir_parts)
    return options, None


def _openall_file_ok(path, max_size=OPENALL_MAX_FILE_SIZE):
    """path が :openall で開いてよい通常のテキストファイルか。"""
    name = os.path.basename(path)
    if name.startswith(".") or is_secret_filename(name):
        return False
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        if os.path.getsize(path) > max_size:
            return False
        with open(path, "rb") as fh:
            data = fh.read(max_size + 1)
    except OSError:
        return False
    if b"\0" in data[:8192]:
        return False
    try:
        decode_bytes(data)
    except UnicodeDecodeError:
        return False
    return True


def collect_openall_candidates(root=".", recursive=False,
                               max_size=OPENALL_MAX_FILE_SIZE,
                               max_files=OPENALL_MAX_FILES,
                               max_total_size=OPENALL_MAX_TOTAL_SIZE,
                               exclude_paths=None,
                               respect_gitignore=True):
    """実際に開ける候補を (パス, サイズ) の一覧で返す。

    戻り値: (candidates, skipped, limit_error)。
    隠し/.env系/symlink/1ファイル上限超/バイナリ/非UTF-8、
    exclude_paths (canonical_path の集合。既に開いているファイル等)
    は skipped に数え、件数・合計サイズの上限判定には含めない。
    上限を超えたら、その時点で収集を打ち切って limit_error に
    理由を入れる (candidates は上限以内)。上限判定と確認件数を
    実数に合わせるため、バイナリ判定で内容を読む。
    """
    exclude_paths = set(exclude_paths or ())
    gi = Gitignore(root) if respect_gitignore else None
    candidates = []
    skipped = 0
    total_size = 0
    if not os.path.isdir(root) or os.path.islink(root):
        return candidates, skipped, None

    def consider(path):
        """候補に加える。None=継続、文字列=上限エラーで打ち切り。"""
        nonlocal skipped, total_size
        name = os.path.basename(path)
        if name.startswith(".") or is_secret_filename(name):
            skipped += 1
            return None
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                skipped += 1
                return None
            size = os.path.getsize(path)
        except OSError:
            skipped += 1
            return None
        if size > max_size:
            skipped += 1
            return None
        if canonical_path(path) in exclude_paths:
            skipped += 1
            return None
        if gi is not None and gi.is_ignored(
                os.path.relpath(path, root)):
            skipped += 1
            return None
        if not _openall_file_ok(path, max_size):
            # バイナリ・非UTF-8 は開けないので上限に数えない
            skipped += 1
            return None
        if len(candidates) >= max_files:
            return (f"Too many files to open at once "
                    f"(limit {max_files}); narrow the directory.")
        if total_size + size > max_total_size:
            return (f"Total size too large to open at once "
                    f"(limit {max_total_size // (1024 * 1024)}MB); "
                    "narrow the directory.")
        candidates.append((path, size))
        total_size += size
        return None

    if not recursive:
        # scandir の遅延イテレータで、上限を超えたら列挙自体を止める
        try:
            with os.scandir(root) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        pass
                    error = consider(entry.path)
                    if error:
                        return sorted(candidates), skipped, error
        except OSError:
            return candidates, skipped, None
        return sorted(candidates), skipped, None
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith(".") and d not in _OPENALL_SKIP_DIRS
            and not os.path.islink(os.path.join(dirpath, d))
            and not (gi is not None and gi.is_ignored(
                os.path.relpath(os.path.join(dirpath, d), root),
                is_dir=True)))
        for name in sorted(filenames):
            error = consider(os.path.join(dirpath, name))
            if error:
                return sorted(candidates), skipped, error
    return sorted(candidates), skipped, None


openall_file_ok = _openall_file_ok


def collect_openall_files(root=".", recursive=False,
                          max_size=OPENALL_MAX_FILE_SIZE,
                          max_files=OPENALL_MAX_FILES,
                          max_total_size=OPENALL_MAX_TOTAL_SIZE,
                          respect_gitignore=True):
    """root 内の開く対象ファイル一覧とスキップ件数を返す。

    戻り値: (files, skipped)。files はソート済みパス一覧
    (root を前置した形)。skipped は除外条件に当たったファイル数
    (ディレクトリ自体は数えない)。root が存在しない/ディレクトリで
    ない場合は ([], 0) を返す (呼び出し側で存在確認すること)。
    件数・合計サイズの絶対上限を超えた場合は ([], skipped) を返す
    (部分的に開かない)。上限の理由が必要なら
    collect_openall_candidates を使うこと。
    """
    candidates, skipped, limit_error = collect_openall_candidates(
        root, recursive, max_size=max_size, max_files=max_files,
        max_total_size=max_total_size,
        respect_gitignore=respect_gitignore)
    if limit_error:
        return [], skipped
    files = []
    for path, _size in candidates:
        if _openall_file_ok(path, max_size):
            files.append(path)
        else:
            skipped += 1
    return files, skipped


def explorer_name_matches(name, query):
    """ファイラーの絞り込み判定。

    ワイルドカード (* ? [..]) を含めば glob として全体一致、
    含まなければ部分一致。どちらも大文字小文字を区別しない。
    '.' 等の正規表現メタ文字はリテラルとして扱う。
    """
    if not query:
        return True
    if any(c in query for c in "*?["):
        return fnmatch.fnmatchcase(name.lower(), query.lower())
    return query.lower() in name.lower()


def sort_explorer_items(items, sort_by="name", sort_order="asc"):
    """ディレクトリ優先を保ったままソートする (降順でも dirs が先)。"""
    reverse = sort_order == "desc"
    # 同点時は名前順で安定させる
    ordered = sorted(items, key=lambda f: f["name"].lower())
    if sort_by == "mtime":
        key = lambda f: f.get("mtime", 0)
    elif sort_by == "size":
        key = lambda f: f.get("size", 0) if not f.get("is_dir") else -1
    else:
        key = lambda f: f["name"].lower()
    ordered.sort(key=key, reverse=reverse)
    # 安定ソートでディレクトリを前へ (降順の反転を受けない)
    ordered.sort(key=lambda f: not f.get("is_dir"))
    return ordered


def is_secret_filename(name):
    return name == ".env" or name.startswith(".env.")


def is_safe_child_name(name):
    """エクスプローラーで作成/リネームする名前として安全か。

    パス区切りや .. を含む名前は、現在のディレクトリの外へ
    出てしまうため拒否する。末尾の / はディレクトリ作成用に許可。
    """
    if not name or not name.strip():
        return False
    stripped = name.rstrip("/")
    if not stripped or stripped in (".", ".."):
        return False
    if "/" in stripped or "\\" in stripped:
        return False
    if os.path.isabs(name):
        return False
    return True


def shorten_home_path(path, home=None):
    """ホーム配下のパスだけを ~/... に短縮する (前方一致の誤爆防止)。"""
    if not path:
        return path
    home = home or os.path.expanduser("~")
    if not home or home == os.sep:
        return path
    path_abs = os.path.abspath(path)
    home_abs = os.path.abspath(home)
    if path_abs == home_abs:
        return "~"
    if path_abs.startswith(home_abs + os.sep):
        return os.path.join("~", os.path.relpath(path_abs, home_abs))
    return path


def backup_stem(filename):
    """バックアップ名の stem (safe名.ハッシュ)。

    "file.txt" / "./file.txt" / 絶対パス / symlink 経由など、
    同じファイルの別表記では同じ stem になるよう realpath 基準で
    作る (世代管理のグルーピングが表記で割れないため)。
    """
    import hashlib
    real_path = os.path.realpath(os.path.expanduser(filename))
    digest = hashlib.sha1(real_path.encode("utf-8")).hexdigest()[:8]
    safe = real_path.replace(os.path.sep, "_").replace(":", "_")
    stem = f"{safe}.{digest}"
    # 深いパスではファイル名上限 (多くは255バイト) を超えて
    # バックアップ自体が作れない。タイムスタンプ+".bak" 分を
    # 残して末尾 (ファイル名側) を優先しつつ切り詰める。
    # ハッシュは残るので別ファイルとの衝突・世代管理は保たれる。
    max_stem_bytes = 200
    if len(stem.encode("utf-8")) > max_stem_bytes:
        budget = max_stem_bytes - len(digest) - 1
        tail = safe.encode("utf-8")[-budget:]
        # UTF-8 の途中から始まる分は落とす
        safe = tail.decode("utf-8", errors="ignore")
        stem = f"{safe}.{digest}"
    return stem


def unique_backup_name(filename, timestamp, existing=()):
    """衝突しないバックアップ名を作る。

    パス区切りを _ に潰すだけだと /a/b_c と /a_b/c が衝突するので
    実パスのハッシュを付け、既存名と重なれば連番を足す。
    """
    base = f"{backup_stem(filename)}.{timestamp}"
    name = base + ".bak"
    taken = set(existing)
    counter = 1
    while name in taken:
        counter += 1
        name = f"{base}.{counter}.bak"
    return name




def write_file_bytes(path, content):
    """content (bytes) を path へ書く。警告文字列 or None を返す。

    通常保存と LSP 編集 (未オープンファイル) で共通に使う:
    - symlink はリンク先へ書き、リンク自体を残す
    - hardlink は同じ inode へ直接書いてリンクを維持する
    - 既存ファイルの権限 (実行ビット含む) を維持する
    - 一時ファイルは mkstemp で一意に作る (既存 tmp を上書きしない)
    - 親ディレクトリが書けない場合は、ファイル自体が書ければ
      直接上書きし、その旨を警告として返す
    失敗時は OSError を送出する。
    """
    write_path = os.path.realpath(path) if os.path.islink(path) \
        else path
    orig_mode = None
    hard_linked = False
    if os.path.exists(write_path):
        try:
            orig_stat = os.stat(write_path)
            orig_mode = stat.S_IMODE(orig_stat.st_mode)
            hard_linked = orig_stat.st_nlink > 1
        except OSError:
            orig_mode = None
    if hard_linked:
        with open(write_path, "wb") as f:
            f.write(content)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        return None
    directory = os.path.dirname(os.path.abspath(write_path))
    try:
        fd, tmp_name = tempfile.mkstemp(
            dir=directory, prefix=".caffee-", suffix=".tmp")
    except OSError as mk_err:
        if orig_mode is None or not os.access(write_path, os.W_OK):
            raise OSError(
                f"cannot create a temporary file in {directory} "
                f"(directory is not writable?): {mk_err}"
            ) from mk_err
        with open(write_path, "wb") as f:
            f.write(content)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        return (f"saved in place because the directory is "
                f"not writable ({mk_err})")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        if orig_mode is not None:
            try:
                os.chmod(tmp_name, orig_mode)
            except OSError:
                pass
        else:
            # mkstemp は 0600。新規ファイルは通常の open と
            # 同じく umask 相当 (0666 & ~umask) にする
            try:
                current_umask = os.umask(0)
                os.umask(current_umask)
                os.chmod(tmp_name, 0o666 & ~current_umask)
            except OSError:
                pass
        os.replace(tmp_name, write_path)
    except BaseException:
        try:
            os.remove(tmp_name)
        except OSError:
            pass
        raise
    return None
