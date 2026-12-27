""".gitignore と .editorconfig の読み取り。

プロジェクト側の規約 (無視するファイル、インデント、改行等) を
Editor の状態を持たずに解決する純粋処理。
"""
import fnmatch
import os
import re


# --- .gitignore ---

class Gitignore:
    """ルート以下の .gitignore 群をまとめて判定する。

    対応する記法: コメント (#)、否定 (!)、ディレクトリ指定 (末尾 /)、
    ルート相対 (/先頭・途中の /)、* ? ** [..] の glob。
    ネストした .gitignore はそのディレクトリ以下にだけ効き、
    深い階層のルールが浅い階層より優先される (git と同じ)。
    """

    def __init__(self, root="."):
        self.root = os.path.abspath(root)
        # (base_rel_dir, pattern, negated, dir_only, anchored)
        self.rules = []
        self._load(self.root, "")

    def _load(self, dirpath, rel_dir):
        path = os.path.join(dirpath, ".gitignore")
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return
        for raw in lines:
            rule = self._parse_line(raw)
            if rule is not None:
                self.rules.append((rel_dir,) + rule)

    @staticmethod
    def _parse_line(raw):
        line = raw.rstrip()
        if not line or line.startswith("#"):
            return None
        negated = False
        if line.startswith("!"):
            negated = True
            line = line[1:]
        elif line.startswith("\\!") or line.startswith("\\#"):
            line = line[1:]
        if not line:
            return None
        dir_only = line.endswith("/")
        if dir_only:
            line = line[:-1]
        anchored = line.startswith("/") or "/" in line.strip("/")
        line = line.lstrip("/")
        if not line:
            return None
        return line, negated, dir_only, anchored

    def _load_nested(self, rel_dir):
        """rel_dir 配下の .gitignore を遅延読み込みする。"""
        if rel_dir in getattr(self, "_loaded_dirs", set()):
            return
        if not hasattr(self, "_loaded_dirs"):
            self._loaded_dirs = {""}
        parts = rel_dir.split("/") if rel_dir else []
        for i in range(1, len(parts) + 1):
            sub = "/".join(parts[:i])
            if sub not in self._loaded_dirs:
                self._loaded_dirs.add(sub)
                self._load(os.path.join(self.root, *sub.split("/")), sub)

    @staticmethod
    def _match(pattern, rel, anchored):
        """pattern が rel (ルール基準の相対パス) に一致するか。"""
        if anchored:
            return _glob_match(pattern, rel)
        # スラッシュなしはどの階層の名前にも一致する
        return any(fnmatch.fnmatchcase(part, pattern)
                   for part in rel.split("/"))

    def is_ignored(self, path, is_dir=False):
        """path (root 相対でも絶対でも可) が無視対象か。"""
        apath = os.path.abspath(os.path.join(self.root, path)) \
            if not os.path.isabs(path) else os.path.abspath(path)
        try:
            rel = os.path.relpath(apath, self.root)
        except ValueError:
            return False
        if rel.startswith(".."):
            return False
        rel = rel.replace(os.sep, "/")
        if rel == ".":
            return False
        parent = "/".join(rel.split("/")[:-1])
        self._load_nested(parent)
        ignored = False
        # 浅い階層から順に評価し、後の (深い・後行の) ルールで上書き
        for base, pattern, negated, dir_only, anchored in self.rules:
            if base:
                if rel != base and not rel.startswith(base + "/"):
                    continue
                sub = rel[len(base) + 1:] if rel != base else ""
                if not sub:
                    continue
            else:
                sub = rel
            if dir_only and not is_dir:
                # ディレクトリ指定は、その配下のファイルにも効く
                parts = sub.split("/")
                matched = any(
                    self._match(pattern, "/".join(parts[:i]), anchored)
                    for i in range(1, len(parts)))
                if not matched:
                    continue
            elif not self._match(pattern, sub, anchored):
                # 祖先ディレクトリが一致すれば配下も無視される
                parts = sub.split("/")
                if not any(self._match(pattern, "/".join(parts[:i]),
                                       anchored)
                           for i in range(1, len(parts))):
                    continue
            ignored = not negated
        return ignored


def _glob_match(pattern, path):
    """** を含む gitignore 風 glob を path 全体に照合する。"""
    regex = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if pattern.startswith("**/", i):
            regex.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("/**", i) and i + 3 == len(pattern):
            regex.append("(?:/.*)?")
            i += 3
        elif pattern.startswith("**", i):
            regex.append(".*")
            i += 2
        elif ch == "*":
            regex.append("[^/]*")
            i += 1
        elif ch == "?":
            regex.append("[^/]")
            i += 1
        elif ch == "[":
            end = pattern.find("]", i + 1)
            if end == -1:
                regex.append(re.escape(ch))
                i += 1
            else:
                stuff = pattern[i + 1:end].replace("\\", "\\\\")
                if stuff.startswith("!"):
                    stuff = "^" + stuff[1:]
                regex.append(f"[{stuff}]")
                i = end + 1
        else:
            regex.append(re.escape(ch))
            i += 1
    return re.fullmatch("".join(regex), path) is not None


def filter_gitignored(root, rel_paths):
    """rel_paths から .gitignore 対象を除いたリストを返す。"""
    gi = Gitignore(root)
    if not gi.rules:
        return list(rel_paths)
    return [p for p in rel_paths if not gi.is_ignored(p)]


# --- .editorconfig ---

def _editorconfig_glob_to_regex(pattern):
    """EditorConfig の glob を正規表現へ。{a,b} と {n..m} 対応。"""
    out = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif ch == "*":
            out.append("[^/]*")
            i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        elif ch == "{":
            end = pattern.find("}", i + 1)
            if end == -1:
                out.append(re.escape(ch))
                i += 1
                continue
            body = pattern[i + 1:end]
            m = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", body)
            if m:
                lo, hi = int(m.group(1)), int(m.group(2))
                step = 1 if hi >= lo else -1
                alts = [str(n) for n in range(lo, hi + step, step)]
                out.append("(?:" + "|".join(map(re.escape, alts)) + ")")
            else:
                alts = [_editorconfig_glob_to_regex(part)
                        for part in body.split(",")]
                out.append("(?:" + "|".join(alts) + ")")
            i = end + 1
        elif ch == "[":
            end = pattern.find("]", i + 1)
            if end == -1:
                out.append(re.escape(ch))
                i += 1
            else:
                stuff = pattern[i + 1:end].replace("\\", "\\\\")
                if stuff.startswith("!"):
                    stuff = "^" + stuff[1:]
                out.append(f"[{stuff}]")
                i = end + 1
        else:
            out.append(re.escape(ch))
            i += 1
    return "".join(out)


def _parse_editorconfig(path):
    """(root_bool, [(glob, {key: value}), ...]) を返す。読めなければ None。"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    root = False
    sections = []
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and "]" in line:
            glob = line[1:line.rindex("]")].strip()
            current = {}
            sections.append((glob, current))
            continue
        # インラインコメントは値に # ; を含み得るので剥がさない
        m = re.match(r"([^=:]+)[=:](.*)$", line)
        if not m:
            continue
        key = m.group(1).strip().lower()
        value = m.group(2).strip()
        if current is None:
            if key == "root" and value.lower() == "true":
                root = True
        else:
            current[key] = value
    return root, sections


def load_editorconfig(filename):
    """filename に効く EditorConfig 設定 dict を返す。

    ファイルのあるディレクトリから上へ辿り、root=true で止まる。
    近いディレクトリ・後のセクションが優先。値は文字列のまま
    (解釈は editorconfig_settings 側)。
    """
    if not filename:
        return {}
    apath = os.path.abspath(filename)
    directory = os.path.dirname(apath)
    chain = []  # 近い順
    while True:
        parsed = _parse_editorconfig(
            os.path.join(directory, ".editorconfig"))
        if parsed is not None:
            root, sections = parsed
            chain.append((directory, sections))
            if root:
                break
        parent = os.path.dirname(directory)
        if parent == directory:
            break
        directory = parent
    result = {}
    for directory, sections in reversed(chain):
        rel = os.path.relpath(apath, directory).replace(os.sep, "/")
        for glob, values in sections:
            pattern = glob.lstrip("/")
            if "/" in pattern:
                target = rel
            else:
                target = os.path.basename(apath)
            if re.fullmatch(_editorconfig_glob_to_regex(pattern), target):
                for key, value in values.items():
                    if value.lower() == "unset":
                        result.pop(key, None)
                    else:
                        result[key] = value
    return result


def editorconfig_settings(filename):
    """解釈済み設定を返す。キーは効くものだけ含む。

    tab_width / use_soft_tabs / newline / trim_trailing_whitespace /
    insert_final_newline / charset / max_line_length
    """
    raw = load_editorconfig(filename)
    out = {}
    style = raw.get("indent_style", "").lower()
    if style == "tab":
        out["use_soft_tabs"] = False
    elif style == "space":
        out["use_soft_tabs"] = True
    for key in ("indent_size", "tab_width"):
        value = raw.get(key, "")
        if value.lower() == "tab":
            continue
        try:
            size = int(value)
        except ValueError:
            continue
        if 1 <= size <= 16:
            out["tab_width"] = size
            break
    eol = raw.get("end_of_line", "").lower()
    if eol in ("lf", "crlf", "cr"):
        out["newline"] = {"lf": "\n", "crlf": "\r\n", "cr": "\r"}[eol]
    for src, dst in (("trim_trailing_whitespace",
                      "trim_trailing_whitespace"),
                     ("insert_final_newline", "insert_final_newline")):
        value = raw.get(src, "").lower()
        if value in ("true", "false"):
            out[dst] = value == "true"
    charset = raw.get("charset", "").lower()
    if charset:
        out["charset"] = charset
    try:
        max_len = int(raw.get("max_line_length", ""))
        if max_len > 0:
            out["max_line_length"] = max_len
    except ValueError:
        pass
    return out
