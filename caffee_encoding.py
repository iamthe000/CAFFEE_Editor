"""ファイルの文字コード判定と、元の符号化での書き戻し。

UTF-8 を基本に、BOM 付き UTF-8/16/32、Shift_JIS (cp932)、
EUC-JP を自動判定する。判定した符号化と BOM の有無を保持して
保存時に同じ形で書くので、古い日本語ファイルを開いて保存しても
文字コードが勝手に変わらない。
"""

# (BOM, encoding名, 表示名)
_BOMS = (
    (b"\xef\xbb\xbf", "utf-8", "UTF-8 BOM"),
    (b"\xff\xfe\x00\x00", "utf-32-le", "UTF-32 LE"),
    (b"\x00\x00\xfe\xff", "utf-32-be", "UTF-32 BE"),
    (b"\xff\xfe", "utf-16-le", "UTF-16 LE"),
    (b"\xfe\xff", "utf-16-be", "UTF-16 BE"),
)

# EditorConfig の charset 値 → Python codec
_CHARSET_CODECS = {
    "utf-8": "utf-8",
    "utf-8-bom": "utf-8",
    "utf-16le": "utf-16-le",
    "utf-16be": "utf-16-be",
    "latin1": "latin-1",
}


def _japanese_score(text):
    """日本語らしく読めている度合い。誤判定側は半角カナや制御文字が増える。"""
    score = 0
    for ch in text:
        code = ord(ch)
        if 0x3040 <= code <= 0x30FF or 0x4E00 <= code <= 0x9FFF:
            score += 3
        elif 0xFF61 <= code <= 0xFF9F:  # 半角カタカナ (誤判定で増える)
            score -= 2
        elif code < 0x20 and ch not in "\n\r\t":
            score -= 5
        elif code == 0xFFFD:
            score -= 10
    return score


def _reject_binary(text, raw):
    """制御文字だらけの「テキスト」はバイナリとして弾く。"""
    if not text:
        return
    controls = sum(1 for ch in text
                   if ord(ch) < 0x20 and ch not in "\n\r\t\x0c")
    if controls and controls / len(text) > 0.05:
        raise UnicodeDecodeError(
            "utf-8", raw, 0, 1, "binary data (control characters)")


def decode_bytes(raw):
    """bytes を (text, encoding, bom, label) にする。

    encoding は保存時に使う codec 名、bom は BOM を付けて書くか、
    label はステータスバー表示用。判定できない場合は
    UnicodeDecodeError を送出する (呼び出し側でエラー表示)。
    """
    # NUL を含むものはバイナリとして弾く (UTF-16/32 BOM 付きを除く)
    if b"\x00" in raw[:8192] and not any(
            raw.startswith(bom) for bom, enc, _l in _BOMS
            if enc.startswith(("utf-16", "utf-32"))):
        raise UnicodeDecodeError(
            "utf-8", raw, 0, 1, "binary data (NUL byte)")
    for bom, encoding, label in _BOMS:
        if raw.startswith(bom):
            # BOM 分を除いてから -le/-be codec で読む。
            # encoding 名にエンディアンを保持するので、保存時に
            # BE が LE に化けない。
            text = raw[len(bom):].decode(encoding)
            if encoding == "utf-8" and text.startswith("\ufeff"):
                text = text[1:]
            _reject_binary(text, raw)
            return text, encoding, True, label
    try:
        return raw.decode("utf-8"), "utf-8", False, "UTF-8"
    except UnicodeDecodeError:
        pass
    candidates = []
    for encoding, label in (("cp932", "Shift_JIS"), ("euc_jp", "EUC-JP")):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        candidates.append((_japanese_score(text), text, encoding, label))
    if not candidates:
        # どちらでも読めない: 元の UTF-8 エラーを投げ直す
        raw.decode("utf-8")
        raise AssertionError("unreachable")
    candidates.sort(key=lambda item: item[0], reverse=True)
    _score, text, encoding, label = candidates[0]
    _reject_binary(text, raw)
    return text, encoding, False, label


def encode_text(text, encoding="utf-8", bom=False):
    """text を元の符号化の bytes に戻す。

    その符号化で表せない文字がある場合は UnicodeEncodeError。
    """
    if encoding in ("utf-16", "utf-32"):
        # 旧形式の encoding 名 (エンディアン不明) は LE として書く
        if bom:
            return text.encode(encoding)
        return text.encode(encoding + "-le")
    if encoding in ("utf-16-le", "utf-16-be",
                    "utf-32-le", "utf-32-be"):
        raw = text.encode(encoding)
        if bom:
            bom_bytes = {
                "utf-16-le": b"\xff\xfe",
                "utf-16-be": b"\xfe\xff",
                "utf-32-le": b"\xff\xfe\x00\x00",
                "utf-32-be": b"\x00\x00\xfe\xff",
            }[encoding]
            raw = bom_bytes + raw
        return raw
    raw = text.encode(encoding or "utf-8")
    if bom and encoding == "utf-8":
        raw = b"\xef\xbb\xbf" + raw
    return raw


def charset_to_encoding(charset):
    """EditorConfig charset を (encoding, bom) にする。未知は None。"""
    if not charset:
        return None
    key = charset.strip().lower()
    codec = _CHARSET_CODECS.get(key)
    if codec is None:
        return None
    return codec, key == "utf-8-bom"


def encoding_label(encoding, bom=False):
    """ステータスバー用の短い表示名。"""
    labels = {
        "utf-8": "UTF-8 BOM" if bom else "UTF-8",
        "utf-16": "UTF-16",
        "utf-16-le": "UTF-16 LE",
        "utf-16-be": "UTF-16 BE",
        "utf-32": "UTF-32",
        "utf-32-le": "UTF-32 LE",
        "utf-32-be": "UTF-32 BE",
        "cp932": "Shift_JIS",
        "euc_jp": "EUC-JP",
        "latin-1": "Latin-1",
    }
    return labels.get(encoding or "utf-8", (encoding or "utf-8").upper())
