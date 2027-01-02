"""LSP クライアント (caffee_lsp) とエディタ統合のテスト。

偽サーバーを実際に子プロセスとして起動し、フレーミング・初期化・
診断・定義・ホバー・補完・ドキュメント同期・死亡・タイムアウト・
フォールバックを確認する。実サーバーには依存しない。
"""
import copy
import io
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import caffee
import caffee_lsp
from caffee_lsp import (
    LspClient, convert_completion, convert_definition,
    convert_diagnostics, convert_hover, encode_message,
    find_server_command, path_to_uri, py_index_to_utf16,
    read_message, uri_to_path, utf16_length, utf16_to_py_index,
)

FAKE_SERVER = r'''
import json
import sys

log_path = sys.argv[1]
mode = sys.argv[2] if len(sys.argv) > 2 else "normal"
log = open(log_path, "a", encoding="utf-8")
documents = {}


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


while True:
    message = read_message()
    if message is None:
        break
    method = message.get("method", "")
    log.write(method + "\n")
    log.flush()
    if mode == "hang":
        continue
    params = message.get("params") or {}
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": message["id"],
              "result": {"capabilities": {}}})
        if mode == "die":
            break
    elif method == "textDocument/didOpen":
        doc = params["textDocument"]
        documents[doc["uri"]] = doc["text"]
        send({"jsonrpc": "2.0",
              "method": "textDocument/publishDiagnostics",
              "params": {"uri": doc["uri"], "diagnostics": [
                  {"range": {"start": {"line": 1, "character": 8},
                             "end": {"line": 1, "character": 11}},
                   "severity": 1, "code": "E999",
                   "source": "fake",
                   "message": "undefined name"}]}})
    elif method == "textDocument/didChange":
        uri = params["textDocument"]["uri"]
        documents[uri] = params["contentChanges"][0]["text"]
        log.write("change:" + documents[uri].splitlines()[0] + "\n")
        log.flush()
    elif method == "textDocument/definition":
        uri = params["textDocument"]["uri"]
        send({"jsonrpc": "2.0", "id": message["id"], "result": [
            {"uri": uri,
             "range": {"start": {"line": 0, "character": 4},
                       "end": {"line": 0, "character": 7}}}]})
    elif method == "textDocument/hover":
        send({"jsonrpc": "2.0", "id": message["id"], "result": {
            "contents": {"kind": "markdown",
                         "value": "```python\ndef foo() -> int\n```\n"
                                  "説明文"}}})
    elif method == "textDocument/completion":
        send({"jsonrpc": "2.0", "id": message["id"], "result": {
            "isIncomplete": False, "items": [
                {"label": "foobar", "kind": 3},
                {"label": "foo_bar", "kind": 3},
                {"label": "other", "kind": 3},
                {"label": "foo()", "insertText": "foo($1)",
                 "kind": 3}]}})
    elif method == "shutdown":
        send({"jsonrpc": "2.0", "id": message["id"], "result": None})
    elif method == "exit":
        break
'''


def wait_for(client, predicate, timeout=5.0):
    deadline = time.time() + timeout
    events = []
    while time.time() < deadline:
        events.extend(client.poll())
        if predicate(events):
            return events
        time.sleep(0.02)
    return events


class TestPositions(unittest.TestCase):
    def test_utf16_japanese_and_emoji(self):
        line = "あいう😀x"
        self.assertEqual(utf16_length(line), 6)
        self.assertEqual(py_index_to_utf16(line, 3), 3)
        self.assertEqual(py_index_to_utf16(line, 4), 5)
        self.assertEqual(utf16_to_py_index(line, 3), 3)
        # サロゲートペアの途中は文字の直後へ
        self.assertEqual(utf16_to_py_index(line, 4), 4)
        self.assertEqual(utf16_to_py_index(line, 5), 4)
        self.assertEqual(utf16_to_py_index(line, 99), len(line))
        self.assertEqual(utf16_to_py_index(line, -1), 0)

    def test_uri_round_trip_japanese_path(self):
        path = "/tmp/日本語 フォルダ/ファイル.py"
        self.assertEqual(uri_to_path(path_to_uri(path)), path)
        self.assertIsNone(uri_to_path("untitled:Untitled-1"))


class TestFraming(unittest.TestCase):
    def test_round_trip(self):
        message = {"jsonrpc": "2.0", "id": 1,
                   "params": {"text": "日本語😀"}}
        stream = io.BytesIO(encode_message(message)
                            + encode_message({"id": 2}))
        self.assertEqual(read_message(stream), message)
        self.assertEqual(read_message(stream), {"id": 2})
        self.assertIsNone(read_message(stream))

    def test_bad_header(self):
        with self.assertRaises(caffee_lsp.LspProtocolError):
            read_message(io.BytesIO(b"nonsense\r\n\r\n{}"))


class TestServerDiscovery(unittest.TestCase):
    def test_detection_order(self):
        found = {"pylsp": "/usr/bin/pylsp",
                 "pyright-langserver": "/usr/bin/pyright-langserver"}
        argv, name, error = find_server_command(
            which=lambda n: found.get(n))
        self.assertEqual(name, "pyright-langserver")
        self.assertEqual(argv[-1], "--stdio")
        self.assertEqual(error, "")

    def test_no_server(self):
        argv, _name, error = find_server_command(
            which=lambda n: None)
        self.assertIsNone(argv)
        self.assertIn("no Python language server", error)

    def test_override_missing(self):
        argv, _name, error = find_server_command(
            "no-such-server --stdio", which=lambda n: None)
        self.assertIsNone(argv)
        self.assertIn("not found", error)


class TestConversions(unittest.TestCase):
    def test_diagnostics_utf16_column(self):
        lines = ["x = 1", "あいう😀 bad"]
        diags = convert_diagnostics("/tmp/a.py", [{
            "range": {"start": {"line": 1, "character": 6},
                      "end": {"line": 1, "character": 9}},
            "severity": 2, "code": 123, "message": "  warn   here "}],
            lines)
        self.assertEqual(diags[0]["col"], 5)
        self.assertEqual(diags[0]["severity"], "WARN")
        self.assertEqual(diags[0]["code"], "123")
        self.assertEqual(diags[0]["message"], "warn here")

    def test_definition_link_and_location(self):
        lines = {"a.py": ["def foo():", "    pass"]}
        result = convert_definition([
            {"targetUri": path_to_uri("/tmp/a.py"),
             "targetRange": {"start": {"line": 0, "character": 4},
                             "end": {"line": 0, "character": 7}},
             "targetSelectionRange": {
                 "start": {"line": 0, "character": 4},
                 "end": {"line": 0, "character": 7}}}],
            lambda p: lines["a.py"])
        self.assertEqual(result, [("/tmp/a.py", 0, 4)])
        self.assertEqual(
            convert_definition(None, lambda p: []), [])

    def test_hover_strips_code_fence(self):
        text = convert_hover({"contents": {
            "kind": "markdown",
            "value": "```python\ndef foo() -> int\n```\n説明"}})
        self.assertEqual(text, "def foo() -> int 説明")
        self.assertEqual(convert_hover(None), "")

    def test_completion_filters_non_identifiers(self):
        result = convert_completion({"items": [
            {"label": "foobar"}, {"label": "foo_bar"},
            {"label": "other"},
            {"label": "foo()", "insertText": "foo($1)"},
            {"label": "foo"}]}, prefix="foo")
        self.assertEqual(result, ["foo_bar", "foobar"])


class FakeServerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.server_path = os.path.join(self.tmp.name, "fake_lsp.py")
        self.log_path = os.path.join(self.tmp.name, "server.log")
        with open(self.server_path, "w", encoding="utf-8") as f:
            f.write(FAKE_SERVER)
        self.file_path = os.path.join(self.tmp.name, "sample.py")
        self.text = "def foo():\n    return undefined_name\n"
        with open(self.file_path, "w", encoding="utf-8") as f:
            f.write(self.text)
        self.clients = []
        self.addCleanup(self._shutdown_clients)

    def _shutdown_clients(self):
        for client in self.clients:
            client.shutdown()

    def make_client(self, mode="normal", **kwargs):
        command = f"{sys.executable} {self.server_path} " \
                  f"{self.log_path} {mode}"
        client = LspClient(command_override=command,
                           root_path=self.tmp.name, **kwargs)
        self.clients.append(client)
        return client

    def start_ready(self, client):
        client.set_document(self.file_path, self.text, ("snap", 1))
        self.assertTrue(client.ensure_started())
        events = wait_for(client, lambda evs: client.ready)
        self.assertTrue(client.ready, f"not ready: {events}")
        return events

    def read_log(self):
        try:
            with open(self.log_path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""


class TestClientWithFakeServer(FakeServerTestCase):
    def test_initialize_diagnostics_and_requests(self):
        client = self.make_client()
        self.start_ready(client)
        events = wait_for(
            client,
            lambda evs: any(e["type"] == "diagnostics" for e in evs))
        diag_events = [e for e in events
                       if e["type"] == "diagnostics"]
        self.assertTrue(diag_events)
        diags = diag_events[-1]["diagnostics"]
        self.assertEqual(diags[0]["line"], 1)
        self.assertEqual(diags[0]["severity"], "ERROR")
        self.assertEqual(client.diagnostics_for(self.file_path), diags)
        self.assertTrue(client.status_text.startswith("LSP:"))

        line = self.text.splitlines()[1]
        self.assertTrue(client.request_definition(
            self.file_path, 1, 12, line, {"word": "undefined_name"}))
        self.assertTrue(client.request_hover(
            self.file_path, 1, 12, line, {}))
        self.assertTrue(client.request_completion(
            self.file_path, 1, 3, "    foo", {"prefix": "foo"}))
        events = wait_for(client, lambda evs: {
            e["type"] for e in evs} >=
            {"definition", "hover", "completion"})
        by_type = {e["type"]: e for e in events}
        self.assertEqual(by_type["definition"]["result"],
                         [(self.file_path, 0, 4)])
        self.assertIn("def foo() -> int",
                      by_type["hover"]["result"])
        self.assertEqual(by_type["completion"]["result"],
                         ["foo_bar", "foobar"])

    def test_document_sync_open_change_save_close(self):
        client = self.make_client()
        self.start_ready(client)
        wait_for(client, lambda evs: "didOpen" in self.read_log())
        new_text = "def bar():\n    return 1\n"
        client.set_document(self.file_path, new_text, ("snap", 2))
        # デバウンス後に didChange が飛ぶ
        deadline = time.time() + 5
        while time.time() < deadline:
            client.poll()
            if "change:def bar():" in self.read_log():
                break
            time.sleep(0.02)
        self.assertIn("change:def bar():", self.read_log())
        client.mark_saved(self.file_path, new_text, ("snap", 2))
        client.remove_document(self.file_path)
        deadline = time.time() + 5
        while time.time() < deadline:
            log = self.read_log()
            if "didSave" in log and "didClose" in log:
                break
            time.sleep(0.02)
        log = self.read_log()
        self.assertIn("textDocument/didOpen", log)
        self.assertIn("textDocument/didChange", log)
        self.assertIn("textDocument/didSave", log)
        self.assertIn("textDocument/didClose", log)

    def test_server_death_falls_back(self):
        client = self.make_client(mode="die")
        client.set_document(self.file_path, self.text, ("snap", 1))
        client.ensure_started()
        events = wait_for(
            client,
            lambda evs: client.state in ("unavailable", "failed"))
        self.assertIn(client.state, ("unavailable", "failed"))
        self.assertEqual(client.status_text, "LSP:off")
        self.assertTrue(client.reason)
        # 死んだ後はリクエストが即座に False (フォールバック可能)
        self.assertFalse(client.request_hover(
            self.file_path, 0, 4, "def foo():", {}))
        self.assertTrue(any(e["type"] == "status" for e in events))

    def test_initialize_timeout(self):
        client = self.make_client(mode="hang")
        client.set_document(self.file_path, self.text, ("snap", 1))
        client.ensure_started()
        self.assertEqual(client.state, "starting")
        for pending in client._pending.values():
            pending["deadline"] = 0
        events = client.poll()
        self.assertIn(client.state, ("unavailable", "failed"))
        self.assertTrue(any(e["type"] == "status" for e in events))

    def test_no_server_is_quiet_fallback(self):
        client = LspClient(root_path=self.tmp.name,
                           which=lambda name: None)
        self.clients.append(client)
        client.set_document(self.file_path, self.text, ("snap", 1))
        self.assertFalse(client.ensure_started())
        self.assertEqual(client.state, "unavailable")
        self.assertEqual(client.status_text, "LSP:off")
        self.assertEqual(client.poll(), [])

    def test_circuit_breaker(self):
        client = LspClient(root_path=self.tmp.name,
                           which=lambda name: None)
        self.clients.append(client)
        for _ in range(caffee_lsp.MAX_FAILURES):
            client._note_failure("boom")
        self.assertEqual(client.state, "failed")

    def test_shutdown_leaves_no_process(self):
        client = self.make_client()
        self.start_ready(client)
        proc = client._proc
        client.shutdown()
        self.assertIsNotNone(proc.poll())


class TestEditorIntegration(unittest.TestCase):
    def make_editor(self, lines, filename="/tmp/sample.py"):
        ed = caffee.Editor.__new__(caffee.Editor)
        ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        ed.tabs = [caffee.EditorTab(
            caffee.Buffer(list(lines)), filename, None, None)]
        ed.active_tab_idx = 0
        ed.cursor_y = 0
        ed.cursor_x = 0
        ed.status_message = ""
        ed.status_expire_time = None
        ed._lsp = None
        ed._lsp_synced = {}
        ed._lsp_completion_key = None
        ed._lsp_reason_shown = None
        return ed

    def test_word_at_cursor(self):
        ed = self.make_editor(["value = foo_bar + 1"])
        ed.cursor_x = 10
        self.assertEqual(ed._word_at_cursor(), "foo_bar")
        ed.cursor_x = 15
        self.assertEqual(ed._word_at_cursor(), "foo_bar")

    def test_completion_event_replaces_predictive(self):
        ed = self.make_editor(["foobar = 1", "foo"])
        ed.cursor_y = 1
        ed.cursor_x = 3
        ed.suggestions = ["foobar"]
        ed.suggestion_active = True
        ed.suggestion_word_start = (1, 0)
        applied = ed._lsp_apply_completion(
            {"result": ["foo_bar", "foobar"]},
            {"tab_id": id(ed.current_tab), "y": 1, "start_x": 0,
             "prefix": "foo"})
        self.assertTrue(applied)
        self.assertEqual(ed.suggestions, ["foo_bar", "foobar"])

    def test_stale_completion_is_discarded(self):
        ed = self.make_editor(["foobar = 1", "foox"])
        ed.cursor_y = 1
        ed.cursor_x = 4
        ed.suggestions = ["foobar"]
        applied = ed._lsp_apply_completion(
            {"result": ["foo_bar"]},
            {"tab_id": id(ed.current_tab), "y": 1, "start_x": 0,
             "prefix": "foo"})
        self.assertFalse(applied)
        self.assertEqual(ed.suggestions, ["foobar"])

    def test_lint_does_not_double_report_with_lsp(self):
        ed = self.make_editor(["x = undefined"])
        ed.current_tab.diagnostics = [{
            "path": "/tmp/sample.py", "line": 0, "col": 4,
            "severity": "ERROR", "code": "", "message": "undefined"}]
        ready_client = mock.Mock()
        ready_client.ready = True
        ready_client.enabled = True
        ed._lsp = ready_client
        with mock.patch.object(caffee, "run_linter") as run_linter:
            ed._command_lint()
        run_linter.assert_not_called()
        self.assertIn("LSP diagnostics active", ed.status_message)

    def test_f12_csi_sequence(self):
        self.assertEqual(caffee.Editor._csi_fkey("[24~"), 12)
        self.assertEqual(caffee.Editor._csi_fkey("OP"), 1)
        self.assertIsNone(caffee.Editor._csi_fkey("[A"))

    def test_definition_fallback_sorts_definition_first(self):
        ed = self.make_editor(["foo()"])
        results = [
            ("b.py", 3, 0, "foo()"),
            ("a.py", 1, 4, "def foo():"),
        ]
        captured = {}

        def fake_select(title, items, return_index=False):
            captured["items"] = items
            return None

        ed._select_from_list = fake_select
        with mock.patch.object(
                caffee, "grep_search",
                return_value=(results, False, None)):
            ed._definition_grep_fallback("foo")
        self.assertTrue(captured["items"][0].startswith("a.py:"))


if __name__ == "__main__":
    unittest.main()
