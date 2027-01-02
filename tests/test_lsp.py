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
    LANGUAGE_REGISTRY, LspClient, LspManager, ManagedInstallError,
    convert_completion, convert_completion_items,
    convert_definition, convert_diagnostics, convert_hover,
    encode_message, find_managed_server, find_project_root,
    find_server_command, install_managed_server, is_lsp_filename,
    language_for_filename, managed_server_path,
    normalize_lsp_command, path_to_uri, py_index_to_utf16,
    read_message, server_available, uninstall_managed_server,
    uri_to_path, utf16_length, utf16_to_py_index,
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
        log.write("languageId:" + doc.get("languageId", "") + "\n")
        log.flush()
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
        ed._lsp_reason_shown = {}
        ed._lsp_completion_edits = {}
        ed._lsp_completion_edits_context = None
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
        manager = mock.Mock()
        manager.enabled = True
        manager.active_for_file.return_value = True
        ed._lsp = manager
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


class TestLanguageRegistry(unittest.TestCase):
    def test_language_for_filename(self):
        self.assertEqual(language_for_filename("a.py").id, "python")
        self.assertEqual(language_for_filename("a.go").id, "go")
        self.assertIsNone(language_for_filename("go.mod"))
        self.assertIsNone(language_for_filename("go.work"))
        self.assertIsNone(language_for_filename("a.rs"))
        self.assertTrue(is_lsp_filename("dir/main.go"))
        self.assertFalse(is_lsp_filename("https://example.com/a.go"))

    def test_registry_shape(self):
        for spec in LANGUAGE_REGISTRY.values():
            self.assertTrue(spec.extensions)
            self.assertTrue(spec.servers)
            self.assertEqual(spec.language_id_for(
                "x" + spec.extensions[0]), spec.id)

    def test_go_root_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "a", "b"))
            with open(os.path.join(tmp, "go.mod"), "w") as f:
                f.write("module example.com/x\n")
            spec = LANGUAGE_REGISTRY["go"]
            self.assertEqual(
                find_project_root(
                    spec, os.path.join(tmp, "a", "b", "main.go")),
                tmp)
            # go.work がより近い祖先にあればそちら
            with open(os.path.join(tmp, "a", "go.work"), "w") as f:
                f.write("go 1.27\n")
            self.assertEqual(
                find_project_root(
                    spec, os.path.join(tmp, "a", "b", "main.go")),
                os.path.join(tmp, "a"))

    def test_go_root_fallback_is_file_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = LANGUAGE_REGISTRY["go"]
            self.assertEqual(
                find_project_root(
                    spec, os.path.join(tmp, "main.go"),
                    fallback_root="/somewhere/else"),
                tmp)

    def test_python_root_marker_and_cwd_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "pkg"))
            with open(os.path.join(tmp, "pyproject.toml"), "w") as f:
                f.write("[project]\n")
            spec = LANGUAGE_REGISTRY["python"]
            self.assertEqual(
                find_project_root(
                    spec, os.path.join(tmp, "pkg", "a.py"),
                    fallback_root="/cwd"),
                tmp)
            with tempfile.TemporaryDirectory() as other:
                self.assertEqual(
                    find_project_root(
                        spec, os.path.join(other, "a.py"),
                        fallback_root="/cwd"),
                    "/cwd")

    def test_normalize_lsp_command(self):
        self.assertEqual(normalize_lsp_command("pylsp"),
                         {"python": "pylsp"})
        self.assertEqual(normalize_lsp_command(""), {})
        self.assertEqual(
            normalize_lsp_command(
                {"go": "gopls", "python": "", "rust": "x",
                 "go2": 3}),
            {"go": "gopls", "python": ""})
        self.assertEqual(normalize_lsp_command(123), {})
        self.assertEqual(normalize_lsp_command(None), {})

    def test_sanitize_config_keeps_dict_lsp_command(self):
        import caffee_state
        config = caffee_state.sanitize_config(
            {"lsp_command": {"go": "gopls", "python": ""}},
            caffee.DEFAULT_CONFIG)
        self.assertEqual(config["lsp_command"],
                         {"go": "gopls", "python": ""})
        config = caffee_state.sanitize_config(
            {"lsp_command": "pylsp"}, caffee.DEFAULT_CONFIG)
        self.assertEqual(config["lsp_command"], "pylsp")

    def test_go_server_discovery(self):
        argv, name, error = find_server_command(
            which=lambda n: "/usr/bin/gopls" if n == "gopls" else None,
            language="go")
        self.assertEqual((argv, name, error),
                         (["/usr/bin/gopls"], "gopls", ""))
        argv, _name, error = find_server_command(
            which=lambda n: None, language="go")
        self.assertIsNone(argv)
        self.assertIn("no Go language server (gopls)", error)


class TestCompletionItems(unittest.TestCase):
    def test_additional_edits_kept(self):
        items = convert_completion_items({"items": [
            {"label": "Println", "additionalTextEdits": [
                {"range": {"start": {"line": 1, "character": 0},
                           "end": {"line": 1, "character": 0}},
                 "newText": "\nimport \"fmt\"\n"}]}]}, prefix="Pr")
        self.assertEqual(items[0]["text"], "Println")
        self.assertEqual(
            items[0]["additional_edits"][0]["new_text"],
            "\nimport \"fmt\"\n")

    def test_snippet_format_and_bad_edits_dropped(self):
        items = convert_completion_items({"items": [
            {"label": "Println", "insertText": "Println($1)",
             "insertTextFormat": 2},
            {"label": "Printf", "additionalTextEdits": [
                {"range": {"start": {"line": -1, "character": 0},
                           "end": {"line": 0, "character": 0}},
                 "newText": "x"}]},
            {"label": "Print"},
        ]}, prefix="Pr")
        self.assertEqual([i["text"] for i in items], ["Print"])


class TestManagerMultiLanguage(FakeServerTestCase):
    def make_manager(self, overrides):
        manager = LspManager(command_override=overrides,
                             root_path=self.tmp.name)
        self.addCleanup(manager.shutdown)
        return manager

    def fake_command(self, mode="normal"):
        return f"{sys.executable} {self.server_path} " \
               f"{self.log_path} {mode}"

    def test_python_and_go_run_side_by_side(self):
        go_path = os.path.join(self.tmp.name, "main.go")
        go_text = "package main\n\nfunc main() {}\n"
        with open(go_path, "w", encoding="utf-8") as f:
            f.write(go_text)
        manager = self.make_manager({
            "python": self.fake_command(),
            "go": self.fake_command(),
        })
        manager.ensure_started_for_file(self.file_path)
        manager.ensure_started_for_file(go_path)
        manager.set_document(self.file_path, self.text, ("s", 1))
        manager.set_document(go_path, go_text, ("s", 1))
        py_client = manager.client_for_file(
            self.file_path, create=False)
        go_client = manager.client_for_file(go_path, create=False)
        self.assertIsNot(py_client, go_client)
        self.assertEqual(py_client.language, "python")
        self.assertEqual(go_client.language, "go")
        events = []
        deadline = time.time() + 5
        while time.time() < deadline:
            events.extend(manager.poll())
            if py_client.ready and go_client.ready and {
                    e.get("language") for e in events
                    if e["type"] == "diagnostics"} == {"python", "go"}:
                break
            time.sleep(0.02)
        self.assertTrue(py_client.ready)
        self.assertTrue(go_client.ready)
        self.assertIn("languageId:python", self.read_log())
        self.assertIn("languageId:go", self.read_log())
        diag_languages = {e["language"] for e in events
                          if e["type"] == "diagnostics"}
        self.assertEqual(diag_languages, {"python", "go"})

    def test_go_failure_does_not_affect_python(self):
        go_path = os.path.join(self.tmp.name, "main.go")
        manager = self.make_manager({
            "python": self.fake_command(),
            "go": "no-such-gopls-xyz",
        })
        manager.ensure_started_for_file(go_path)
        manager.ensure_started_for_file(self.file_path)
        manager.set_document(self.file_path, self.text, ("s", 1))
        go_client = manager.client_for_file(go_path, create=False)
        py_client = manager.client_for_file(
            self.file_path, create=False)
        self.assertEqual(go_client.state, "unavailable")
        self.assertIn("not found", go_client.reason)
        deadline = time.time() + 5
        while time.time() < deadline and not py_client.ready:
            manager.poll()
            time.sleep(0.02)
        self.assertTrue(py_client.ready)
        self.assertEqual(manager.status_text_for(go_path), "LSP:off")
        self.assertTrue(
            manager.status_text_for(self.file_path).startswith("LSP:"))

    def test_string_override_is_python_only(self):
        manager = self.make_manager(self.fake_command())
        self.assertEqual(
            manager.command_overrides,
            {"python": self.fake_command()})
        go_client = manager.client_for_file(
            os.path.join(self.tmp.name, "main.go"))
        self.assertEqual(go_client.command_override, "")

    def test_empty_dict_value_disables_language(self):
        manager = self.make_manager({"go": ""})
        go_client = manager.client_for_file(
            os.path.join(self.tmp.name, "main.go"))
        self.assertFalse(go_client.enabled)
        self.assertFalse(manager.ensure_started_for_file(
            os.path.join(self.tmp.name, "main.go")))


class TestEditorGoIntegration(unittest.TestCase):
    make_editor = TestEditorIntegration.make_editor

    def test_auto_import_completion_applies_edits(self):
        ed = self.make_editor(
            ["package main", "", "func main() {", "\tfmt.Pr", "}"],
            filename="/tmp/main.go")
        ed.cursor_y = 3
        ed.cursor_x = 7
        ed.suggestions = ["Println"]
        ed.suggestion_active = True
        ed.selected_suggestion_idx = 0
        ed.suggestion_word_start = (3, 5)
        ed._lsp_completion_edits = {"Println": [{
            "start": (1, 0), "end": (1, 0),
            "new_text": "\nimport \"fmt\"\n"}]}
        ed._lsp_completion_edits_context = (
            id(ed.current_tab), 3, 5, "Pr")
        ed.save_history = lambda: None
        ed.move_cursor = lambda y, x, update_desired_x=False: (
            setattr(ed, "cursor_y", y), setattr(ed, "cursor_x", x))
        self.assertTrue(ed._apply_suggestion())
        self.assertEqual(ed.buffer.lines, [
            "package main", "", "import \"fmt\"", "",
            "func main() {", "\tfmt.Println", "}"])
        self.assertEqual((ed.cursor_y, ed.cursor_x), (5, 12))

    def test_unsafe_additional_edits_candidate_dropped(self):
        ed = self.make_editor(
            ["package main", "", "func main() {", "\tfmt.Pr", "}"],
            filename="/tmp/main.go")
        ed.cursor_y = 3
        ed.cursor_x = 7
        ed.suggestions = []
        applied = ed._lsp_apply_completion(
            {"result": ["Println"], "items": [{
                "text": "Println",
                "additional_edits": [{
                    "start": (3, 8), "end": (3, 8),
                    "new_text": "()"}]}]},
            {"tab_id": id(ed.current_tab), "y": 3, "start_x": 5,
             "prefix": "Pr"})
        self.assertFalse(applied)

    def test_go_definition_fallback_sorts_func_first(self):
        ed = self.make_editor(["greet()"], filename="/tmp/main.go")
        results = [
            ("b.go", 3, 0, "greet()"),
            ("a.go", 1, 5, "func greet() string {"),
        ]
        captured = {}
        ed._select_from_list = lambda title, items, \
            return_index=False: captured.update(items=items)
        with mock.patch.object(
                caffee, "grep_search",
                return_value=(results, False, None)):
            ed._definition_grep_fallback("greet")
        self.assertTrue(captured["items"][0].startswith("a.go:"))



def _make_executable(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\n")
    os.chmod(path, 0o755)


class _FakeCompleted:
    def __init__(self, returncode=0, stdout=""):
        self.returncode = returncode
        self.stdout = stdout


class TestManagedInstall(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.join(self.tmp.name, "lsp")

    def test_managed_paths_windows(self):
        self.assertTrue(managed_server_path(
            "python", self.base, platform="win32").endswith(
                os.path.join("python", "venv", "Scripts",
                             "pylsp.exe")))
        self.assertTrue(managed_server_path(
            "go", self.base, platform="win32").endswith(
                os.path.join("go", "bin", "gopls.exe")))
        self.assertIsNone(managed_server_path("rust", self.base))

    def test_detection_order_override_managed_path(self):
        managed = managed_server_path("python", self.base)
        _make_executable(managed)
        which = lambda name: "/usr/bin/" + name
        # 管理サーバーが PATH より先
        argv, name, _err = find_server_command(
            "", which=which, language="python",
            managed_dir=self.base)
        self.assertEqual(argv, [managed])
        self.assertEqual(name, "pylsp")
        # 上書きが最優先
        argv, name, _err = find_server_command(
            "pyright-langserver --stdio", which=which,
            language="python", managed_dir=self.base)
        self.assertEqual(argv[0], "/usr/bin/pyright-langserver")
        # 管理が無ければ PATH
        argv, name, _err = find_server_command(
            "", which=which, language="go", managed_dir=self.base)
        self.assertEqual(argv, ["/usr/bin/gopls"])
        self.assertTrue(server_available(
            "python", which=lambda name: None,
            managed_dir=self.base))
        self.assertFalse(server_available(
            "go", which=lambda name: None, managed_dir=self.base))

    def test_install_python_with_fake_runner(self):
        calls = []

        def runner(argv, env=None, timeout=None):
            calls.append(argv)
            if argv[1:3] == ["-m", "venv"]:
                _make_executable(os.path.join(
                    argv[3], "bin", "python"))
            elif argv[1:4] == ["-m", "pip", "install"]:
                self.assertIn("python-lsp-server", argv)
                venv_dir = os.path.dirname(
                    os.path.dirname(argv[0]))
                pylsp = os.path.join(venv_dir, "bin", "pylsp")
                _make_executable(pylsp)
                # 実物のコンソールスクリプト同様、作成時の
                # 絶対パスが shebang に埋まっている状態にする
                with open(pylsp, "w", encoding="utf-8") as f:
                    f.write(f"#!{argv[0]}\n")
                os.chmod(pylsp, 0o755)
            return _FakeCompleted()

        path = install_managed_server(
            "python", base_dir=self.base, runner=runner,
            python_executable="/usr/bin/python3")
        self.assertEqual(path, managed_server_path(
            "python", self.base))
        # shebang が保存先のパスへ書き換わっている
        with open(path, encoding="utf-8") as f:
            shebang = f.readline().strip()
        self.assertNotIn(".installing-", shebang)
        self.assertIn(os.path.join("python", "venv"), shebang)
        self.assertEqual(find_managed_server("python", self.base),
                         path)
        self.assertEqual(len(calls), 2)
        # staging が残っていない
        self.assertEqual(sorted(os.listdir(self.base)), ["python"])

    def test_install_failure_cleans_staging_and_keeps_old(self):
        old = managed_server_path("python", self.base)
        _make_executable(old)

        def runner(argv, env=None, timeout=None):
            if argv[1:3] == ["-m", "venv"]:
                _make_executable(os.path.join(
                    argv[3], "bin", "python"))
                return _FakeCompleted()
            return _FakeCompleted(1, "ERROR: no network")

        with self.assertRaises(ManagedInstallError) as ctx:
            install_managed_server(
                "python", base_dir=self.base, runner=runner)
        self.assertIn("no network", str(ctx.exception))
        # 既存の管理サーバーは壊れず、staging も残らない
        self.assertTrue(os.path.isfile(old))
        self.assertEqual(sorted(os.listdir(self.base)), ["python"])

    def test_install_go_uses_gobin(self):
        seen = {}

        def runner(argv, env=None, timeout=None):
            seen["argv"] = argv
            seen["gobin"] = env["GOBIN"]
            _make_executable(os.path.join(env["GOBIN"], "gopls"))
            return _FakeCompleted()

        path = install_managed_server(
            "go", base_dir=self.base, runner=runner,
            which=lambda name: "/usr/local/go/bin/go")
        self.assertEqual(seen["argv"][1:], [
            "install", "golang.org/x/tools/gopls@latest"])
        self.assertIn(".go.installing-", seen["gobin"])
        self.assertEqual(path, managed_server_path("go", self.base))
        self.assertTrue(os.path.isfile(path))

    def test_install_go_without_toolchain(self):
        with self.assertRaises(ManagedInstallError) as ctx:
            install_managed_server(
                "go", base_dir=self.base,
                runner=lambda *a, **k: _FakeCompleted(),
                which=lambda name: None)
        self.assertEqual(ctx.exception.code, "missing_toolchain")
        self.assertFalse(os.path.exists(
            os.path.join(self.base, "go")))

    def test_uninstall_only_managed(self):
        _make_executable(managed_server_path("go", self.base))
        self.assertTrue(uninstall_managed_server(
            "go", base_dir=self.base))
        self.assertFalse(os.path.exists(
            os.path.join(self.base, "go")))
        self.assertFalse(uninstall_managed_server(
            "go", base_dir=self.base))


class TestInstallPromptEditor(unittest.TestCase):
    def make_editor(self, filename="/tmp/sample.py"):
        ed = caffee.Editor.__new__(caffee.Editor)
        ed.config = copy.deepcopy(caffee.DEFAULT_CONFIG)
        ed.tabs = [caffee.EditorTab(
            caffee.Buffer(["x = 1"]), filename, None, None)]
        ed.active_tab_idx = 0
        ed.cursor_y = 0
        ed.cursor_x = 0
        ed.status_message = ""
        ed.status_expire_time = None
        ed.search_mode = False
        ed.active_pane = "editor"
        ed._lsp_synced = {}
        ed._lsp_reason_shown = {}
        ed._lsp_install_prompted = set()
        ed._lsp_install_candidate = None
        ed._lsp_installing = set()
        import queue as queue_module
        ed._lsp_install_events = queue_module.Queue()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ed._lsp_managed_dir = lambda: os.path.join(
            self.tmp.name, "lsp")
        ed._lsp = LspManager(
            enabled=True, command_override="",
            root_path=self.tmp.name,
            which=lambda name: None,
            managed_dir=ed._lsp_managed_dir())
        return ed

    def settle_candidate(self, ed):
        # 落ち着き待ちを済ませた状態にする
        ed._maybe_lsp_install_prompt()
        lang, since, snapshot = ed._lsp_install_candidate
        ed._lsp_install_candidate = (lang, since - 10, snapshot)

    def test_prompt_conditions(self):
        ed = self.make_editor()
        self.assertEqual(
            ed._lsp_install_prompt_language(ed.current_tab),
            "python")
        # 断った言語には出さない
        ed.config["lsp_install_declined"] = ["python"]
        self.assertIsNone(
            ed._lsp_install_prompt_language(ed.current_tab))
        ed.config["lsp_install_declined"] = []
        # 上書き・無効化されている言語には出さない
        ed._lsp = LspManager(
            enabled=True,
            command_override={"python": ""},
            which=lambda name: None,
            managed_dir=ed._lsp_managed_dir())
        self.assertIsNone(
            ed._lsp_install_prompt_language(ed.current_tab))
        # サーバーが既にあれば出さない
        ed._lsp = LspManager(
            enabled=True, command_override="",
            which=lambda name: "/usr/bin/" + name,
            managed_dir=ed._lsp_managed_dir())
        with mock.patch.object(
                caffee, "server_available", return_value=True):
            self.assertIsNone(
                ed._lsp_install_prompt_language(ed.current_tab))

    def test_decline_is_persisted_and_not_reasked(self):
        ed = self.make_editor()
        saved = {}
        ed._prompt_for_confirmation = lambda msg: False
        ed._update_and_save_user_config = \
            lambda updates: saved.update(updates) or True
        self.settle_candidate(ed)
        self.assertTrue(ed._maybe_lsp_install_prompt())
        self.assertEqual(saved, {"lsp_install_declined": ["python"]})
        self.assertEqual(ed.config["lsp_install_declined"],
                         ["python"])
        # 同じセッションでも次回でも聞かない
        ed._lsp_install_prompted = set()
        self.assertIsNone(
            ed._lsp_install_prompt_language(ed.current_tab))

    def test_esc_is_session_only(self):
        ed = self.make_editor()
        ed._prompt_for_confirmation = lambda msg: None
        self.settle_candidate(ed)
        self.assertTrue(ed._maybe_lsp_install_prompt())
        self.assertEqual(ed.config["lsp_install_declined"], [])
        # このセッションでは繰り返さない
        self.assertIsNone(
            ed._lsp_install_prompt_language(ed.current_tab))

    def test_accept_starts_install_and_activates(self):
        ed = self.make_editor()
        ed._prompt_for_confirmation = lambda msg: True
        started = []
        ed._start_lsp_install = \
            lambda lang: started.append(lang) or True
        self.settle_candidate(ed)
        self.assertTrue(ed._maybe_lsp_install_prompt())
        self.assertEqual(started, ["python"])
        # 完了イベントでクライアントが作り直され即有効化される
        client = ed._lsp.client_for_file("/tmp/sample.py")
        client.state = "unavailable"
        ed._lsp_installing = {"python"}
        ed._lsp_install_events.put(
            ("done", "python", "/managed/pylsp"))
        self.assertTrue(ed._poll_lsp_install_events())
        self.assertEqual(ed._lsp_installing, set())
        self.assertIsNone(ed._lsp.client_for_file(
            "/tmp/sample.py", create=False))
        self.assertIn("installed", ed.status_message)

    def test_lsp_install_uninstall_commands(self):
        ed = self.make_editor()
        started = []
        ed._start_lsp_install = \
            lambda lang: started.append(lang) or True
        ed._command_lsp("install")
        self.assertEqual(started, ["python"])
        ed._command_lsp("install", "go")
        self.assertEqual(started, ["python", "go"])
        ed._command_lsp("install", "rust")
        self.assertIn("Usage", ed.status_message)
        # uninstall は管理フォルダだけ消す
        managed = managed_server_path(
            "python", ed._lsp_managed_dir())
        _make_executable(managed)
        ed._command_lsp("uninstall", "python")
        self.assertFalse(os.path.exists(managed))
        self.assertIn("removed", ed.status_message)
        ed._command_lsp("uninstall", "python")
        self.assertIn("no managed", ed.status_message)

    def test_go_prompt_without_toolchain(self):
        ed = self.make_editor(filename="/tmp/main.go")
        with mock.patch.object(
                caffee.shutil, "which", return_value=None):
            self.assertTrue(ed._maybe_lsp_install_prompt())
        self.assertIn("Go toolchain", ed.status_message)
        # 断った扱いにはしない
        self.assertEqual(ed.config["lsp_install_declined"], [])


if __name__ == "__main__":
    unittest.main()
