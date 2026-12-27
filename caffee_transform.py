"""選択範囲・行単位の変換と、保存時の整形。

すべて行リストを受け取って新しい行リストを返す純粋処理。
"""


def transform_lines(lines, kind):
    """行リストへ変換を適用して新しいリストを返す。

    kind: sort / sort-desc / unique / upper / lower / title /
          join / trim
    """
    lines = list(lines)
    if kind == "sort":
        return sorted(lines)
    if kind == "sort-desc":
        return sorted(lines, reverse=True)
    if kind == "unique":
        seen = set()
        out = []
        for line in lines:
            if line not in seen:
                seen.add(line)
                out.append(line)
        return out
    if kind == "upper":
        return [line.upper() for line in lines]
    if kind == "lower":
        return [line.lower() for line in lines]
    if kind == "title":
        return [line.title() for line in lines]
    if kind == "join":
        # 前後の空白を落として空白1つで繋ぐ (空行は飛ばす)
        parts = [line.strip() for line in lines if line.strip()]
        return [" ".join(parts)] if parts else [""]
    if kind == "trim":
        return [line.rstrip() for line in lines]
    raise ValueError(f"unknown transform: {kind}")


TRANSFORM_COMMANDS = ("sort", "unique", "upper", "lower", "title",
                      "join", "trim")


def cleanup_on_save(lines, trim_trailing=False, ensure_final_newline=False,
                    final_newline=False):
    """保存時整形。(新しい行リスト, final_newline) を返す。

    どちらも opt-in。ensure_final_newline は末尾改行を付けるだけで、
    既にある末尾の空行は消さない。
    """
    out = list(lines) if lines else [""]
    if trim_trailing:
        out = [line.rstrip(" \t") for line in out]
    if ensure_final_newline:
        final_newline = True
    return out, final_newline
