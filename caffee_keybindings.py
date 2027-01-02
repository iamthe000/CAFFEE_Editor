"""設定ファイルでのキーバインド変更。

setting.json の "keybindings": {"save": "^S", "quit_editor": "M-q"}
のように、アクション名 → キー表記で上書きする。
キー表記: ^X / Ctrl+X、M-x / Alt+x、F1〜F12、単一文字。
"""
import re

# アクション名 → 既定キーコード (caffee.py の CTRL_* と同じ値)
DEFAULT_ACTION_KEYS = {
    "close_tab": 24,       # ^X
    "quit_editor": None,   # M-X (Alt)
    "new_start": 19,       # ^S
    "next_tab": 12,        # ^L
    "save": 15,            # ^O
    "cut": 11,             # ^K
    "paste": 22,           # ^V
    "search": 23,          # ^W
    "undo": 26,            # ^Z
    "redo": 18,            # ^R
    "copy": 3,             # ^C
    "build": 2,            # ^B
    "mark": 30,            # ^6
    "select_all": 1,       # ^A
    "goto": 7,             # ^G
    "delete_line": 25,     # ^Y
    "comment": 31,         # ^/
    "explorer": 6,         # ^F
    "terminal": 14,        # ^N
    "line_home": 17,       # ^Q
    "line_end": 5,         # ^E
    "command": 16,         # ^P
    "diff": 4,             # ^D
    "template": 20,        # ^T
    "relative_linenum": 21,  # ^U
    "split_pane": 28,      # ^\
    "lsp_definition": None,  # F12
    "lsp_hover": None,       # M-h (Alt)
    "lsp_rename": None,      # F2
    "lsp_references": None,  # Shift+F12
    "lsp_code_action": None, # M-a (Alt; Alt+Enter alias)
    "multicursor_next": None,  # M-n (Alt)
    "multicursor_rect": None,  # M-r (Alt)
}

_CTRL_SPECIALS = {"[": 27, "\\": 28, "]": 29, "^": 30, "_": 31,
                  "/": 31, "6": 30, " ": 0, "@": 0}


def parse_key_spec(spec):
    """キー表記を (kind, value) にする。解釈できなければ None。

    kind: "ctrl" (value=キーコード) / "alt" (value=1文字) /
          "fkey" (value=1..12) / "char" (value=1文字)
    """
    if not isinstance(spec, str) or not spec.strip():
        return None
    text = spec.strip()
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
        if action not in DEFAULT_ACTION_KEYS:
            continue
        parsed = parse_key_spec(spec)
        if parsed is not None:
            out[action] = parsed
    return out


def key_event_matches(parsed, key_code=None, char_input=None,
                      alt_char=None, fkey=None):
    """キーイベントが parsed に一致するか。"""
    if parsed is None:
        return False
    kind, value = parsed
    if kind == "ctrl":
        return key_code == value
    if kind == "alt":
        return alt_char is not None and alt_char == value
    if kind == "fkey":
        return fkey == value
    if kind == "char":
        return char_input == value
    return False
