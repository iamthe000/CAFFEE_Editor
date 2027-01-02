"""LSP リネーム / 参照検索 / コードアクションのテスト。

偽サーバーを子プロセスで起動し、prepareRename・rename・
references・codeAction・resolve・executeCommand 経由の
workspace/applyEdit を確認する。WorkspaceEdit の検証・一括適用
(部分適用しないこと) は純粋関数とエディタ統合でも確認する。
"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
from caffee_lsp import (
    LspClient, apply_text_edits_to_lines, convert_code_actions,
    convert_prepare_rename, parse_workspace_edit,
    plan_workspace_edit, path_to_uri)
try:
    from test_multicursor import EditorTestCase, make_editor
except ImportError:
    from tests.test_multicursor import EditorTestCase, make_editor

FAKE_SERVER = r'''
import json
import sys

log_path = sys.argv[1]
log = open(log_path, "a", encoding="utf-8")
documents = {}
next_id = [1000]


def send(message):
    body = json.dumps(message).encode("utf-8")
    sys.stdout.buffer.write(
        b"Content-Length: %d\r\n\r\n" % len(body) + body)
    sys.stdout.buffer.flush()


def read_message():
    headers = {}
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        name, value = line.split(b":", 1)
        headers[name.strip().lower()] = value.strip()
    length = int(headers[b"content-length"])
    body = b""
    while len(body) < length:
        chunk = sys.stdin.buffer.read(length - len(body))
        if not chunk:
            return None
        body += chunk
    return json.loads(body.decode("utf-8"))


def edit(uri, line, start, end, text):
    return {"range": {"start": {"line": line, "character": start},
                      "end": {"line": line, "character": end}},
            "newText": text}


while True:
    message = read_message()
    if message is None:
        break
    method = message.get("method", "")
    params = message.get("params") or {}
    log.write(method + "\n")
    log.flush()
    if method == "initialize":
        caps = params.get("capabilities") or {}
        td = caps.get("textDocument") or {}
        ws = caps.get("workspace") or {}
        log.write("caps:rename=%s refs=%s action=%s apply=%s\n" % (
            bool((td.get("rename") or {}).get("prepareSupport")),
            "references" in td,
            bool((td.get("codeAction") or {}).get(
                "codeActionLiteralSupport")),
            bool(ws.get("applyEdit"))))
        log.flush()
        send({"jsonrpc": "2.0", "id": message["id"], "result": {
            "capabilities": {
                "renameProvider": {"prepareProvider": True},
                "referencesProvider": True,
                "codeActionProvider": {"resolveProvider": True},
            }}})
    elif method == "textDocument/didOpen":
        doc = params["textDocument"]
        documents[doc["uri"]] = doc["text"]
    elif method == "textDocument/didChange":
        uri = params["textDocument"]["uri"]
        documents[uri] = params["contentChanges"][0]["text"]
    elif method == "textDocument/prepareRename":
        uri = params["textDocument"]["uri"]
        pos = params["position"]
        if pos["line"] == 99:
            send({"jsonrpc": "2.0", "id": message["id"],
                  "result": None})
        else:
            send({"jsonrpc": "2.0", "id": message["id"],
                  "result": {
                      "range": {
                          "start": {"line": 0, "character": 4},
                          "end": {"line": 0, "character": 7}},
                      "placeholder": "foo"}})
    elif method == "textDocument/rename":
        uri = params["textDocument"]["uri"]
        new_name = params["newName"]
        other = uri.replace("a.py", "b.py")
        send({"jsonrpc": "2.0", "id": message["id"], "result": {
            "documentChanges": [
                {"textDocument": {"uri": uri, "version": 3},
                 "edits": [edit(uri, 0, 4, 7, new_name),
                           edit(uri, 1, 6, 9, new_name)]},
                {"textDocument": {"uri": other, "version": None},
                 "edits": [edit(other, 0, 0, 3, new_name)]},
            ]}})
    elif method == "textDocument/references":
        uri = params["textDocument"]["uri"]
        log.write("includeDeclaration:%s\n" % (
            (params.get("context") or {}).get(
                "includeDeclaration")))
        log.flush()
        send({"jsonrpc": "2.0", "id": message["id"], "result": [
            {"uri": uri, "range": {
                "start": {"line": 0, "character": 4},
                "end": {"line": 0, "character": 7}}},
            {"uri": uri.replace("a.py", "b.py"), "range": {
                "start": {"line": 0, "character": 0},
                "end": {"line": 0, "character": 3}}},
        ]})
    elif method == "textDocument/codeAction":
        uri = params["textDocument"]["uri"]
        diags = (params.get("context") or {}).get(
            "diagnostics") or []
        log.write("codeActionDiags:%d\n" % len(diags))
        log.flush()
        send({"jsonrpc": "2.0", "id": message["id"], "result": [
            {"title": "Organize imports",
             "kind": "source.organizeImports",
             "edit": {"changes": {uri: [
                 edit(uri, 0, 0, 0, "import os\n")]}}},
            {"title": "Fix via command", "kind": "quickfix",
             "command": {"title": "Fix via command",
                         "command": "fake.fix",
                         "arguments": [uri]}},
            {"title": "Needs resolve", "kind": "refactor",
             "data": {"uri": uri}},
        ]})
    elif method == "codeAction/resolve":
        uri = (params.get("data") or {}).get("uri")
        result = dict(params)
        result["edit"] = {"changes": {uri: [
            edit(uri, 1, 0, 0, "# resolved\n")]}}
        send({"jsonrpc": "2.0", "id": message["id"],
              "result": result})
    elif method == "workspace/executeCommand":
        uri = params["arguments"][0]
        next_id[0] += 1
        send({"jsonrpc": "2.0", "id": next_id[0],
              "method": "workspace/applyEdit",
              "params": {"label": "fake fix", "edit": {
                  "changes": {uri: [
                      edit(uri, 0, 0, 0, "# applied\n")]}}}})
        # applyEdit への応答を読んでから executeCommand へ返す
        response = read_message()
        log.write("applyEditResult:%s\n" % (
            (response.get("result") or {}).get("applied")))
        log.flush()
        send({"jsonrpc": "2.0", "id": message["id"],
              "result": None})
    elif "id" in message and method:
        send({"jsonrpc": "2.0", "id": message["id"],
              "result": None})
'''


def wait_events(client, predicate, timeout=5.0):
    events = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        events.extend(client.poll())
        if predicate(events):
            return events
        time.sleep(0.02)
    return events


class TestWorkspaceEditPure(unittest.TestCase):
    def test_parse_changes_and_document_changes(self):
        edit = {
            "changes": {"file:///tmp/a.py": [
                {"range": {"start": {"line": 0, "character": 0},
                           "end": {"line": 0, "character": 3}},
                 "newText": "bar"}]},
            "documentChanges": [
                {"textDocument": {"uri": "file:///tmp/b.py",
                                  "version": 2},
                 "edits": [
                     {"range": {
                         "start": {"line": 1, "character": 0},
                         "end": {"line": 1, "character": 3}},
                      "newText": "baz"}]}],
        }
        by_path, error = parse_workspace_edit(edit)
        self.assertIsNone(error)
        self.assertEqual(sorted(by_path),
                         ["/tmp/a.py", "/tmp/b.py"])

    def test_parse_rejects_file_operations(self):
        edit = {"documentChanges": [
            {"kind": "rename", "oldUri": "file:///tmp/a.py",
             "newUri": "file:///tmp/c.py"}]}
        by_path, error = parse_workspace_edit(edit)
        self.assertIsNone(by_path)
        self.assertIn("not supported", error)

    def test_apply_utf16_columns(self):
        # "𐮷" は UTF-16 で2単位。列3は 'x' の位置
        lines = ["𐮷 x foo"]
        edits = [{"start": (0, 5), "end": (0, 8),
                  "new_text": "bar"}]
        new_lines, error = apply_text_edits_to_lines(lines, edits)
        self.assertIsNone(error)
        self.assertEqual(new_lines, ["𐮷 x bar"])

    def test_apply_rejects_overlap_and_out_of_range(self):
        lines = ["abcdef"]
        overlap = [
            {"start": (0, 0), "end": (0, 3), "new_text": "x"},
            {"start": (0, 2), "end": (0, 4), "new_text": "y"}]
        new_lines, error = apply_text_edits_to_lines(
            lines, overlap)
        self.assertIsNone(new_lines)
        self.assertIn("overlap", error)
        out = [{"start": (5, 0), "end": (5, 1), "new_text": "x"}]
        new_lines, error = apply_text_edits_to_lines(lines, out)
        self.assertIsNone(new_lines)
        self.assertIn("out of range", error)
        col_out = [{"start": (0, 99), "end": (0, 99),
                    "new_text": "x"}]
        new_lines, error = apply_text_edits_to_lines(
            lines, col_out)
        self.assertIsNone(new_lines)

    def test_plan_aborts_whole_edit_on_bad_file(self):
        edit = {"changes": {
            "file:///tmp/a.py": [
                {"range": {"start": {"line": 0, "character": 0},
                           "end": {"line": 0, "character": 1}},
                 "newText": "x"}],
            "file:///tmp/b.py": [
                {"range": {"start": {"line": 9, "character": 0},
                           "end": {"line": 9, "character": 1}},
                 "newText": "y"}],
        }}
        plan, error = plan_workspace_edit(
            edit, lambda path: ["abc"])
        self.assertIsNone(plan)
        self.assertIn("/tmp/b.py", error)

    def test_whole_file_edit_to_eof_line(self):
        # pylsp (rope) はファイル全体を (0,0)-(行数,0) で返す。
        # 末尾改行がある場合その位置は正当で、無い場合は範囲外。
        lines = ["def foo(x):", "    return foo(x)"]
        edits = [{"start": (0, 0), "end": (2, 0),
                  "new_text": "def bar(x):\n"
                              "    return bar(x)\n"}]
        new_lines, error = apply_text_edits_to_lines(
            lines, edits, final_newline=True)
        self.assertIsNone(error)
        self.assertEqual(
            new_lines, ["def bar(x):", "    return bar(x)"])
        new_lines, error = apply_text_edits_to_lines(
            lines, edits, final_newline=False)
        self.assertIsNone(new_lines)
        self.assertIn("out of range", error)

    def test_plan_tracks_final_newline_change(self):
        edit = {"changes": {"file:///tmp/a.py": [
            {"range": {"start": {"line": 0, "character": 0},
                       "end": {"line": 1, "character": 0}},
             "newText": "x"}]}}
        plan, error = plan_workspace_edit(
            edit, lambda path: (["x"], True))
        self.assertIsNone(error)
        self.assertEqual(plan["/tmp/a.py"]["new_lines"], ["x"])
        self.assertFalse(plan["/tmp/a.py"]["final_newline"])

    def test_convert_prepare_rename_forms(self):
        self.assertIsNone(convert_prepare_rename(None, "foo"))
        self.assertEqual(
            convert_prepare_rename(
                {"defaultBehavior": True}, "foo"), "default")
        result = convert_prepare_rename(
            {"range": {"start": {"line": 0, "character": 4},
                       "end": {"line": 0, "character": 7}},
             "placeholder": "foo"}, "def foo():")
        self.assertEqual(result, (4, 7, "foo"))

    def test_convert_code_actions_command_form(self):
        actions = convert_code_actions([
            {"title": "Cmd", "command": "x.y", "arguments": [1]},
            {"title": "Preferred", "kind": "quickfix",
             "isPreferred": True,
             "edit": {"changes": {}}}])
        self.assertEqual(actions[0]["title"], "Preferred")
        self.assertEqual(actions[1]["command"]["command"], "x.y")


class TestFakeServerEditFeatures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.server_path = os.path.join(self.tmp, "fake.py")
        with open(self.server_path, "w", encoding="utf-8") as f:
            f.write(FAKE_SERVER)
        self.log_path = os.path.join(self.tmp, "log.txt")
        self.file_path = os.path.join(self.tmp, "a.py")
        with open(self.file_path, "w", encoding="utf-8") as f:
            f.write("def foo():\n    return foo\n")
        with open(os.path.join(self.tmp, "b.py"), "w",
                  encoding="utf-8") as f:
            f.write("foo()\n")
        command = "%s %s %s" % (
            sys.executable, self.server_path, self.log_path)
        self.client = LspClient(
            command_override=command, root_path=self.tmp,
            language="python")
        self.addCleanup(self.client.shutdown)
        self.client.set_document(
            self.file_path, "def foo():\n    return foo\n",
            snapshot=1)
        self.client.ensure_started()
        events = wait_events(
            self.client, lambda evs: self.client.ready)
        self.assertTrue(self.client.ready, events)

    def read_log(self):
        with open(self.log_path, encoding="utf-8") as f:
            return f.read()

    def test_capabilities_declared(self):
        self.assertIn(
            "caps:rename=True refs=True action=True apply=True",
            self.read_log())
        self.assertTrue(self.client.supports_prepare_rename)
        self.assertTrue(self.client.supports_code_action_resolve)

    def test_prepare_rename_and_rename(self):
        line = "def foo():"
        self.client.request_prepare_rename(
            self.file_path, 0, 5, line, {"word": "foo"})
        events = wait_events(self.client, lambda evs: any(
            e["type"] == "prepare_rename" for e in evs))
        event = [e for e in events
                 if e["type"] == "prepare_rename"][0]
        self.assertEqual(event["result"], (4, 7, "foo"))
        self.client.request_rename(
            self.file_path, 0, 5, line, "bar", {})
        events = wait_events(self.client, lambda evs: any(
            e["type"] == "rename" for e in evs))
        event = [e for e in events if e["type"] == "rename"][0]
        plan, error = plan_workspace_edit(
            event["result"],
            lambda path: open(path, encoding="utf-8")
            .read().split("\n"))
        self.assertIsNone(error)
        self.assertEqual(len(plan), 2)

    def test_prepare_rename_not_possible(self):
        self.client.request_prepare_rename(
            self.file_path, 99, 0, "", {})
        events = wait_events(self.client, lambda evs: any(
            e["type"] == "prepare_rename" for e in evs))
        event = [e for e in events
                 if e["type"] == "prepare_rename"][0]
        self.assertIsNone(event["result"])

    def test_references(self):
        self.client.request_references(
            self.file_path, 0, 5, "def foo():", {})
        events = wait_events(self.client, lambda evs: any(
            e["type"] == "references" for e in evs))
        event = [e for e in events
                 if e["type"] == "references"][0]
        self.assertEqual(len(event["result"]), 2)
        self.assertIn("includeDeclaration:True", self.read_log())

    def test_code_action_resolve_and_execute_apply_edit(self):
        applied = []
        self.client.apply_edit_handler = \
            lambda edit, label: applied.append(edit) or {
                "applied": True}
        lines = ["def foo():", "    return foo"]
        self.client.request_code_action(
            self.file_path, (0, 0), (0, 0), lines,
            [{"range": {"start": {"line": 0, "character": 0},
                        "end": {"line": 0, "character": 1}},
              "message": "x"}], {})
        events = wait_events(self.client, lambda evs: any(
            e["type"] == "code_action" for e in evs))
        actions = [e for e in events
                   if e["type"] == "code_action"][0]["result"]
        self.assertEqual(len(actions), 3)
        self.assertIn("codeActionDiags:1", self.read_log())
        # resolve
        needs = [a for a in actions
                 if a["title"] == "Needs resolve"][0]
        self.client.request_code_action_resolve(
            needs["raw"], {})
        events = wait_events(self.client, lambda evs: any(
            e["type"] == "code_action_resolve" for e in evs))
        resolved = [e for e in events
                    if e["type"] == "code_action_resolve"][0]
        self.assertIsNotNone(resolved["result"]["edit"])
        # executeCommand -> server asks applyEdit
        command = [a for a in actions
                   if a["title"] == "Fix via command"][0]
        self.client.request_execute_command(
            command["command"], {})
        events = wait_events(self.client, lambda evs: any(
            e["type"] == "execute_command" for e in evs))
        self.assertEqual(len(applied), 1)
        self.assertIn("applyEditResult:True", self.read_log())


class TestEditorWorkspaceEdit(EditorTestCase):
    def test_apply_to_open_buffer_and_disk_file(self):
        tmp = tempfile.mkdtemp()
        a_path = os.path.join(tmp, "a.py")
        b_path = os.path.join(tmp, "b.py")
        with open(a_path, "w", encoding="utf-8") as f:
            f.write("def foo():\n    return foo\n")
        with open(b_path, "w", encoding="utf-8") as f:
            f.write("foo()\n")
        ed = make_editor(
            ["def foo():", "    return foo"], filename=a_path)
        # 未保存変更がある状態でもバッファへ当てる
        ed.buffer.lines[1] = "    return foo + 1"
        ed.current_tab.modified = True
        edit = {"changes": {
            path_to_uri(a_path): [
                {"range": {"start": {"line": 0, "character": 4},
                           "end": {"line": 0, "character": 7}},
                 "newText": "bar"},
                {"range": {"start": {"line": 1, "character": 11},
                           "end": {"line": 1, "character": 14}},
                 "newText": "bar"}],
            path_to_uri(b_path): [
                {"range": {"start": {"line": 0, "character": 0},
                           "end": {"line": 0, "character": 3}},
                 "newText": "bar"}],
        }}
        applied, reason, counts = ed._apply_workspace_edit(
            edit, confirm=False, label="Rename")
        self.assertTrue(applied, reason)
        self.assertEqual(counts, (2, 3))
        self.assertEqual(list(ed.buffer.lines),
                         ["def bar():", "    return bar + 1"])
        with open(b_path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "bar()\n")
        # 開いているバッファ分は undo で戻せる
        ed.undo()
        self.assertEqual(list(ed.buffer.lines),
                         ["def foo():", "    return foo + 1"])

    def test_whole_file_rename_edit_open_and_disk(self):
        # pylsp 形式の全体置換 (EOF 行まで) が開いている
        # バッファと未オープンファイルの両方に当たること
        tmp = tempfile.mkdtemp()
        a_path = os.path.join(tmp, "a.py")
        b_path = os.path.join(tmp, "b.py")
        with open(a_path, "w", encoding="utf-8") as f:
            f.write("def foo(x):\n    return foo(x)\n")
        with open(b_path, "w", encoding="utf-8") as f:
            f.write("from a import foo\nprint(foo(1))\n")
        ed = make_editor(
            ["def foo(x):", "    return foo(x)"],
            filename=a_path)
        ed.current_tab.final_newline = True
        def whole(uri, text):
            return {uri: [
                {"range": {
                    "start": {"line": 0, "character": 0},
                    "end": {"line": 2, "character": 0}},
                 "newText": text}]}
        edit = {"documentChanges": [
            {"textDocument": {"uri": path_to_uri(a_path),
                              "version": 1},
             "edits": whole(path_to_uri(a_path),
                            "def bar(x):\n"
                            "    return bar(x)\n")
             [path_to_uri(a_path)]},
            {"textDocument": {"uri": path_to_uri(b_path),
                              "version": None},
             "edits": whole(path_to_uri(b_path),
                            "from a import bar\n"
                            "print(bar(1))\n")
             [path_to_uri(b_path)]},
        ]}
        applied, reason, counts = ed._apply_workspace_edit(
            edit, confirm=False, label="Rename")
        self.assertTrue(applied, reason)
        self.assertEqual(list(ed.buffer.lines),
                         ["def bar(x):", "    return bar(x)"])
        self.assertTrue(ed.current_tab.final_newline)
        with open(b_path, encoding="utf-8") as f:
            self.assertEqual(
                f.read(), "from a import bar\nprint(bar(1))\n")

    def test_invalid_edit_applies_nothing(self):
        tmp = tempfile.mkdtemp()
        b_path = os.path.join(tmp, "b.py")
        with open(b_path, "w", encoding="utf-8") as f:
            f.write("foo()\n")
        ed = make_editor(["def foo():"], filename=None)
        edit = {"changes": {
            path_to_uri(b_path): [
                {"range": {"start": {"line": 0, "character": 0},
                           "end": {"line": 0, "character": 3}},
                 "newText": "bar"},
                {"range": {"start": {"line": 99, "character": 0},
                           "end": {"line": 99, "character": 1}},
                 "newText": "x"}],
        }}
        applied, reason, _counts = ed._apply_workspace_edit(
            edit, confirm=False, label="Rename")
        self.assertFalse(applied)
        with open(b_path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "foo()\n")

    def test_rename_without_server_shows_status(self):
        ed = make_editor(["def foo():"], filename="/tmp/x.py")
        ed._lsp = None
        ed.move_cursor(0, 5, update_desired_x=True)
        ed._command_rename()
        self.assertIn("LSP off", ed.status_message)
        ed._command_references()
        self.assertIn("LSP off", ed.status_message)
        ed._command_code_action()
        self.assertIn("LSP off", ed.status_message)


class WordAtCursorAndKeyTest(EditorTestCase):
    """実機報告対応: Alt+A 主キーと、単語が取れない位置でも
    参照検索/リネームをサーバーに問い合わせること。"""

    def test_word_boundaries(self):
        ed = make_editor(["value = foo_bar + 1"])
        for x, expected in [(8, "foo_bar"), (10, "foo_bar"),
                            (14, "foo_bar"), (15, "foo_bar"),
                            (7, ""), (0, "value")]:  # 7は単語直前の空白
            ed.cursor_y, ed.cursor_x = 0, x
            ed.mark_pos = None
            self.assertEqual(ed._word_at_cursor(), expected, x)

    def test_word_on_symbols_and_fullwidth(self):
        ed = make_editor(["foo(bar)", "x = 1", "名前 = 値"])
        ed.mark_pos = None
        ed.cursor_y, ed.cursor_x = 0, 3   # '(' の上
        self.assertEqual(ed._word_at_cursor(), "foo")
        ed.cursor_y, ed.cursor_x = 0, 8   # 行末
        self.assertEqual(ed._word_at_cursor(), "")
        ed.cursor_y, ed.cursor_x = 1, 2   # '=' の上 (両側空白)
        self.assertEqual(ed._word_at_cursor(), "")
        ed.cursor_y, ed.cursor_x = 2, 1   # 全角識別子の中
        self.assertEqual(ed._word_at_cursor(), "名前")

    def test_word_from_selection(self):
        ed = make_editor(["foo_bar + 1"])
        ed.mark_pos = (0, 0)
        ed.cursor_y, ed.cursor_x = 0, 7
        self.assertEqual(ed._word_at_cursor(), "foo_bar")
        # 選択が記号を含む場合は通常判定に戻る
        ed.mark_pos = (0, 0)
        ed.cursor_x = 9
        self.assertEqual(ed._word_at_cursor(), "")

    def _stub_lsp(self, ed, prepare=True):
        calls = []

        class Client:
            supports_rename = True
            supports_references = True
            supports_code_action = True
            supports_prepare_rename = prepare
            server_name = "fake"

        class Manager:
            def request_references(self, *a):
                calls.append(("references", a))
                return True

            def request_prepare_rename(self, *a):
                calls.append(("prepare_rename", a))
                return True

            def request_definition(self, *a):
                calls.append(("definition", a))
                return True

        ed._lsp = Manager()
        ed._lsp_active_for = lambda tab: True
        ed._lsp_client_for = lambda tab: Client()
        return calls

    def test_references_without_word_asks_server(self):
        ed = make_editor(["x = 1"], filename="/tmp/x.py")
        calls = self._stub_lsp(ed)
        ed.mark_pos = None
        ed.cursor_y, ed.cursor_x = 0, 2  # '=' の上、単語なし
        ed._command_references()
        self.assertEqual([c[0] for c in calls], ["references"])
        self.assertNotIn("No word", ed.status_message)

    def test_rename_without_word_asks_prepare(self):
        ed = make_editor(["x = 1"], filename="/tmp/x.py")
        calls = self._stub_lsp(ed, prepare=True)
        ed.mark_pos = None
        ed.cursor_y, ed.cursor_x = 0, 2
        ed._command_rename()
        self.assertEqual([c[0] for c in calls], ["prepare_rename"])
        self.assertNotIn("No word", ed.status_message)

    def test_rename_without_word_or_prepare_stops(self):
        ed = make_editor(["x = 1"], filename="/tmp/x.py")
        calls = self._stub_lsp(ed, prepare=False)
        ed.mark_pos = None
        ed.cursor_y, ed.cursor_x = 0, 2
        ed._command_rename()
        self.assertEqual(calls, [])
        self.assertIn("No word", ed.status_message)

    def test_alt_a_is_code_action_key(self):
        from caffee_constants import DEFAULT_KEYBINDINGS, VERSION
        self.assertEqual(
            DEFAULT_KEYBINDINGS["lsp_code_action"]["key"], "M-a")
        self.assertEqual(VERSION, "2.17.0b2")
        ed = make_editor(["x = 1"], filename="/tmp/x.py")
        seen = []
        ed._command_code_action = lambda: seen.append(True)
        ed.active_pane = "editor"
        ed.search_mode = False
        ed._custom_keybindings = {}
        self.assertTrue(ed._dispatch_alt_key("a"))
        self.assertTrue(ed._dispatch_alt_key("\r"))  # 別名
        self.assertEqual(len(seen), 2)


if __name__ == "__main__":
    unittest.main()
