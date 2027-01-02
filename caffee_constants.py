# caffee.py と caffee_draw.py で共有する定数

EDITOR_NAME = "CAFFEE"
VERSION = "2.17.0b1"

# --- デフォルトのキーバインディング定義 ---
DEFAULT_KEYBINDINGS = {
    "close_tab": {"key": "^X", "label": "CloseTab"},
    "quit_editor": {"key": "M-X", "label": "Quit"},
    "new_start": {"key": "^S", "label": "New/Start"},
    "next_tab": {"key": "^L", "label": "NextTab"},
    "save": {"key": "^O", "label": "Save"},
    "cut": {"key": "^K", "label": "Cut"},
    "paste": {"key": "^V", "label": "Paste"},
    "search": {"key": "^W", "label": "Search"},
    "undo": {"key": "^Z", "label": "Undo"},
    "redo": {"key": "^R", "label": "Redo"},
    "copy": {"key": "^C", "label": "Copy"},
    "build": {"key": "^B", "label": "Build"},
    "mark": {"key": "^6", "label": "Mark"},
    "select_all": {"key": "^A", "label": "All"},
    "goto": {"key": "^G", "label": "Goto"},
    "delete_line": {"key": "^Y", "label": "DelLine"},
    "comment": {"key": "^/", "label": "Comment"},
    "explorer": {"key": "^F", "label": "Explorer"},
    "terminal": {"key": "^N", "label": "Terminal"},
    "line_home": {"key": "^Q", "label": "LineHome"},
    "line_end": {"key": "^E", "label": "LineEnd"},
    "command": {"key": "^P", "label": "Command"},
    "diff": {"key": "^D", "label": "Diff"},
    "template": {"key": "^T", "label": "Template"},
    "relative_linenum": {"key": "^U", "label": "RelNum"},
    "split_pane": {"key": "^\\", "label": "Pane"},
    "lsp_definition": {"key": "F12", "label": "Def"},
    "lsp_hover": {"key": "M-h", "label": "Hover"},
    "lsp_rename": {"key": "F2", "label": "Rename"},
    "lsp_references": {"key": "S-F12", "label": "Refs"},
    "lsp_code_action": {"key": "M-Enter", "label": "Action"},
    "multicursor_next": {"key": "M-n", "label": "MCNext"},
    "multicursor_rect": {"key": "M-r", "label": "Rect"},
}
