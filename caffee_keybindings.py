"""設定ファイルでのキーバインド変更。

setting.json の "keybindings": {"save": "^S", "quit_editor": "M-q"}
のように、アクション名 → キー表記で割り当てを移動する。
指定したアクションの既定キーは無効になる (追加ではなく置き換え)。
キー表記: ^X / Ctrl+X、M-x / Alt+x、F1〜F12、S-F12 / Shift+F12、
単一文字。
"""
import re

# アクション名 → 既定キー表記 (caffee_constants.DEFAULT_KEYBINDINGS
# の "key" と同じ表記。フッター表示と判定の両方で使う)
DEFAULT_ACTION_SPECS = {
    "close_tab": "^X",
    "quit_editor": "M-X",
    "new_start": "^S",
    "next_tab": "^L",
    "save": "^O",
    "cut": "^K",
    "paste": "^V",
    "search": "^W",
    "undo": "^Z",
    "redo": "^R",
    "copy": "^C",
    "build": "^B",
    "mark": "^6",
    "select_all": "^A",
    "goto": "^G",
    "delete_line": "^Y",
    "comment": "^/",
    "explorer": "^F",
    "terminal": "^N",
    "line_home": "^Q",
    "line_end": "^E",
    "command": "^P",
    "diff": "^D",
    "template": "^T",
    "relative_linenum": "^U",
    "split_pane": "^\\",
    "lsp_definition": "F12",
    "lsp_hover": "M-h",
    "lsp_rename": "F2",
    "lsp_references": "S-F12",
    "lsp_code_action": "M-a",
    "multicursor_next": "M-n",
    "multicursor_rect": "M-r",
}

# 旧名 (アクション名の一覧として使われていた)
DEFAULT_ACTION_KEYS = DEFAULT_ACTION_SPECS

_CTRL_SPECIALS = {"[": 27, "\\": 28, "]": 29, "^": 30, "_": 31,
                  "/": 31, "6": 30, " ": 0, "@": 0}


def parse_key_spec(spec):
    """キー表記を (kind, value) にする。解釈できなければ None。

    kind: "ctrl" (value=キーコード) / "alt" (value=1文字) /
          "fkey" (value=1..12) / "sfkey" (Shift+Fキー) /
          "char" (value=1文字)
    """
    if not isinstance(spec, str) or not spec.strip():
        return None
    text = spec.strip()
    m = re.fullmatch(r"(?:S-|Shift\+)[Ff](\d{1,2})", text,
                     re.IGNORECASE)
    if m and 1 <= int(m.group(1)) <= 12:
        return "sfkey", int(m.group(1))
    m = re.fullmatch(r"[Ff](\d{1,2})", text)
    if m and 1 <= int(m.group(1)) <= 12:
        return "fkey", int(m.group(1))
    m = re.fullmatch(r"(?:\^|Ctrl\+|C-)(.+)", text, re.IGNORECASE)
    if m:
        key = m.group(1)
        if len(key) == 1:
            if key.upper() in _CTRL_SPECIALS or key in _CTRL_SPECIALS:
                return "ctrl", _CTRL_SPECIALS.get(
                    key, _CTRL_SPECIALS.get(key.upper()))
            if key.isalpha():
                return "ctrl", ord(key.upper()) - 64
            if key.isdigit():
                return "ctrl", int(key)
        return None
    m = re.fullmatch(r"(?:M-|Alt\+|A-)(.)", text, re.IGNORECASE)
    if m:
        return "alt", m.group(1)
    if len(text) == 1:
        return "char", text
    return None


def resolve_keybindings(user_map):
    """ユーザー指定を {アクション: (kind, value)} に解決する。

    未知のアクション・解釈できない表記は無視する。
    """
    out = {}
    if not isinstance(user_map, dict):
        return out
    for action, spec in user_map.items():
        if action not in DEFAULT_ACTION_SPECS:
            continue
        parsed = parse_key_spec(spec)
        if parsed is not None:
            out[action] = parsed
    return out


def key_event_matches(parsed, key_code=None, char_input=None,
                      alt_char=None, fkey=None, shift_fkey=None):
    """キーイベントが parsed に一致するか。"""
    if parsed is None:
        return False
    kind, value = parsed
    if kind == "ctrl":
        return key_code == value
    if kind == "alt":
        if alt_char is None:
            return False
        if len(value) == 1 and value.isalpha() \
                and len(alt_char) == 1 and alt_char.isalpha():
            return alt_char.lower() == value.lower()
        return alt_char == value
    if kind == "fkey":
        return fkey == value
    if kind == "sfkey":
        return shift_fkey == value
    if kind == "char":
        return char_input == value
    return False


def default_parsed(action):
    """アクションの既定キーを parse 済み形式で返す。"""
    spec = DEFAULT_ACTION_SPECS.get(action)
    return parse_key_spec(spec) if spec else None


def is_remapped(bindings, action):
    """action が既定と違うキーへ移動されているか。"""
    if not bindings or action not in bindings:
        return False
    return bindings[action] != default_parsed(action)


def default_key_suppressed(bindings, key_code=None,
                           char_input=None, alt_char=None,
                           fkey=None, shift_fkey=None):
    """イベントが「移動済みアクションの既定キー」かどうか。

    True なら既定動作を実行してはいけない。カスタムキー自体に
    一致するイベントは抑制しない (そちらが実行される)。
    Alt+Enter は lsp_code_action の別名なので、移動時は一緒に
    無効化する。
    """
    if not bindings:
        return False
    for parsed in bindings.values():
        if key_event_matches(parsed, key_code=key_code,
                             char_input=char_input,
                             alt_char=alt_char, fkey=fkey,
                             shift_fkey=shift_fkey):
            return False
    for action in bindings:
        if not is_remapped(bindings, action):
            continue
        if key_event_matches(default_parsed(action),
                             key_code=key_code,
                             char_input=char_input,
                             alt_char=alt_char, fkey=fkey,
                             shift_fkey=shift_fkey):
            return True
        if action == "lsp_code_action" \
                and alt_char in ("\r", "\n"):
            return True
    return False
