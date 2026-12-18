"""コマンド入力まわり（引数パースと Tab 補完）。

parse_command_args_detailed は :grep / :openall 等のコマンド解釈でも使う。
"""
import os
import unicodedata


def parse_command_args_detailed(rest):
    """検索系コマンドの引数を解釈する。(args, error) を返す。

    shlex と違いバックスラッシュを保持するので :find \\d+ が
    そのまま正規表現として渡る。空白を含む引数は '...' か "..."
    で囲む。二重引用符の中では \\" と \\\\ だけをエスケープとして
    扱い、\\d や \\n はそのまま残す。空の引数は "" で表せる。
    戻り値の各要素は (文字列, 引用符で囲まれていたか)。
    引用符付きの '-r' 等をフラグと区別するために使う。
    """
    args = []
    current = []
    started = False
    quoted = False
    in_single = False
    in_double = False
    text = rest or ""
    i = 0
    while i < len(text):
        char = text[i]
        if in_single:
            if char == "'":
                in_single = False
            else:
                current.append(char)
        elif in_double:
            if char == '"':
                in_double = False
            elif char == "\\" and i + 1 < len(text) and text[i + 1] in '"\\':
                current.append(text[i + 1])
                i += 1
            else:
                current.append(char)
        elif char in " \t":
            if started:
                args.append(("".join(current), quoted))
                current = []
                started = False
                quoted = False
        elif char == "'" and not started:
            # 引用符はトークン先頭でのみ開始する。"it's" のような
            # アポストロフィ入り名前をそのまま書けるようにするため。
            in_single = True
            started = True
            quoted = True
        elif char == '"' and not started:
            in_double = True
            started = True
            quoted = True
        else:
            current.append(char)
            started = True
        i += 1
    if in_single or in_double:
        return [], "Unterminated quote in command arguments."
    if started:
        args.append(("".join(current), quoted))
    return args, None


def parse_command_args(rest):
    """parse_command_args_detailed の文字列だけ版。"""
    detailed, error = parse_command_args_detailed(rest)
    return [text for text, _quoted in detailed], error


def common_prefix(words):
    """文字列リストの共通プレフィックスを返す。"""
    words = list(words)
    if not words:
        return ""
    prefix = words[0]
    for word in words[1:]:
        while not word.startswith(prefix):
            prefix = prefix[:-1]
            if not prefix:
                return ""
    return prefix


def completion_candidates(word, candidates):
    """word で始まる候補を重複なし・ソート済みで返す。"""
    return sorted({c for c in candidates if c.startswith(word)})


def complete_word(word, candidates, state=None, reverse=False):
    """1語分の補完を進める。

    state は前回の戻り値の state をそのまま渡す (Tab連打の巡回用)。
    戻り値: (新しい語, 候補リスト, 選択中インデックス or None, 新しい state)

    - 候補1つ: その候補に補完する
    - 候補複数で共通プレフィックスが伸びる: そこまで補完して候補を返す
    - それ以外 (Tab連打): 候補を順に巡回する
    """
    if state is not None and word == state.get("last_word"):
        cands = state["candidates"]
        if not cands:
            return word, [], None, state
        if len(cands) == 1:
            return word, cands, 0, state
        index = state.get("index")
        if index is None:
            index = len(cands) - 1 if reverse else 0
        else:
            index = (index - 1) % len(cands) if reverse \
                else (index + 1) % len(cands)
        new_word = cands[index]
        return new_word, cands, index, {
            "candidates": cands, "index": index, "last_word": new_word}

    cands = completion_candidates(word, candidates)
    if not cands:
        return word, [], None, {
            "candidates": [], "index": None, "last_word": word}
    if len(cands) == 1:
        return cands[0], cands, 0, {
            "candidates": cands, "index": 0, "last_word": cands[0]}
    prefix = common_prefix(cands)
    new_word = prefix if len(prefix) > len(word) else word
    return new_word, cands, None, {
        "candidates": cands, "index": None, "last_word": new_word}


def _display_width(text):
    """全角=2 の表示幅 (caffee_text.get_string_display_width と同じ規則)。"""
    width = 0
    for char in text:
        if unicodedata.combining(char) or unicodedata.category(char) in (
                "Mn", "Me", "Cf", "Cc"):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("F", "W") else 1
    return width


def format_completion_hint(candidates, index=None, max_width=80):
    """候補一覧をステータスバー表示用に整形する。

    選択中の候補は [候補] と括る。max_width (表示幅。全角=2) に
    収まらない場合は選択中を中心に前後を切り取り、省略記号を付ける。
    """
    if not candidates:
        return ""
    parts = [
        f"[{c}]" if i == index else c for i, c in enumerate(candidates)]
    text = " ".join(parts)
    if _display_width(text) <= max_width:
        return text
    center = index if index is not None else 0
    # 選択中を含む範囲を、幅に収まるまで広げる
    lo = hi = center
    width = _display_width(parts[center])
    while True:
        grew = False
        if hi + 1 < len(parts) and width + 1 + _display_width(parts[hi + 1]) <= max_width - 4:
            hi += 1
            width += 1 + _display_width(parts[hi])
            grew = True
        if lo - 1 >= 0 and width + 1 + _display_width(parts[lo - 1]) <= max_width - 4:
            lo -= 1
            width += 1 + _display_width(parts[lo])
            grew = True
        if not grew:
            break
    text = " ".join(parts[lo:hi + 1])
    if lo > 0:
        text = "... " + text
    if hi < len(parts) - 1:
        text = text + " ..."
    return text


def path_completion_candidates(partial, base_dir=None):
    """パス断片に対する補完候補 (partial と同じ接頭辞を持つ完全なパス)。

    ディレクトリには末尾に / を付ける。隠しファイルは断片が
    ドットで始まる時だけ含める。"/" から始まる絶対パスと
    "~" / "~/..." / "~user/..." も補完でき、候補は入力した
    接頭辞 ("/" や "~/") を保った形で返す。
    """
    base_dir = base_dir or os.getcwd()
    # 巡回で選んだディレクトリの後ろに / を打った場合 (src//) でも
    # 候補が src//inner のようにならないよう重複スラッシュを潰す
    if partial.startswith("//"):
        partial = "//" + partial[2:].replace("//", "/")
        while "///" in partial:
            partial = partial.replace("///", "//")
    else:
        while "//" in partial:
            partial = partial.replace("//", "/")
    if partial == "~":
        return ["~/"] if os.path.isdir(os.path.expanduser("~")) else []
    if partial.startswith("~") and "/" not in partial:
        # ~user の途中: ユーザー名を補完する
        try:
            import pwd
            names = [entry.pw_name for entry in pwd.getpwall()]
        except Exception:
            names = []
        return sorted("~" + name + "/" for name in names
                      if ("~" + name).startswith(partial))
    # 表示用の接頭辞と、実際に列挙するディレクトリを分ける
    if partial.startswith("~/") or (
            partial.startswith("~") and "/" in partial):
        head, _, rest = partial.partition("/")
        home = os.path.expanduser(head)
        if home == head:  # 展開できない ~user
            return []
        dir_part, _, name_part = rest.rpartition("/")
        if dir_part:
            list_dir = os.path.join(home, dir_part)
            prefix = head + "/" + dir_part + "/"
        else:
            list_dir = home
            prefix = head + "/"
    elif partial.startswith("/"):
        dir_part, _, name_part = partial.rpartition("/")
        list_dir = dir_part or "/"
        prefix = (dir_part + "/") if dir_part else "/"
    else:
        dir_part, _, name_part = partial.rpartition("/")
        if dir_part:
            list_dir = os.path.join(base_dir, dir_part)
            prefix = dir_part + "/"
        else:
            list_dir = base_dir
            prefix = ""
    if name_part in (".", ".."):
        # "." は隠しファイル巡回ではなく "./" へ進める
        # (隠しファイルは ".h" のように続きを打った時だけ)
        target = os.path.join(list_dir, name_part)
        return [prefix + name_part + "/"] if os.path.isdir(target) else []
    try:
        entries = os.listdir(list_dir)
    except OSError:
        return []
    results = []
    for entry in entries:
        if entry.startswith(".") and not name_part.startswith("."):
            continue
        if not entry.startswith(name_part):
            continue
        candidate = prefix + entry
        if os.path.isdir(os.path.join(list_dir, entry)):
            candidate += "/"
        results.append(candidate)
    return sorted(results)


