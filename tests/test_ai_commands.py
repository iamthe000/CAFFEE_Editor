import io
import json
import os
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

import caffee


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def make_editor(config=None, prompt="hello", context="selected text"):
    editor = caffee.Editor.__new__(caffee.Editor)
    editor.ai_api_config = config if config is not None else {
        "gemini_api_key": "gemini-test-key",
        "openai_api_key": "openai-test-key",
        "claude_api_key": "claude-test-key",
    }
    editor.tabs = [
        caffee.EditorTab(caffee.Buffer(["original"]), "test.txt", None, None)
    ]
    editor.active_tab_idx = 0
    editor.syntax_rules = {".txt": {"extensions": [".txt"]}}
    editor.statuses = []
    editor.prompts = []
    editor.set_status = lambda msg, timeout=3: editor.statuses.append((msg, timeout))

    def fake_prompt(message):
        editor.prompts.append(message)
        return prompt

    editor._prompt_for_input = fake_prompt
    editor._get_context_for_ai = lambda: context
    editor.redraw_screen = lambda: None
    return editor


class LoadAiApiConfigTest(unittest.TestCase):
    def load_with_contents(self, contents):
        with tempfile.TemporaryDirectory() as home:
            if contents is not None:
                setting_dir = os.path.join(home, ".caffee_setting")
                os.makedirs(setting_dir)
                with open(os.path.join(setting_dir, "ai_api.json"), "w") as f:
                    f.write(contents)
            with patch.dict(os.environ, {"HOME": home}):
                return caffee.load_ai_api_config()

    def test_missing_file(self):
        self.assertEqual(self.load_with_contents(None), ({}, None))

    def test_valid_object(self):
        config, error = self.load_with_contents('{"openai_api_key": "x"}')
        self.assertEqual(config, {"openai_api_key": "x"})
        self.assertIsNone(error)

    def test_invalid_json(self):
        config, error = self.load_with_contents("{bad")
        self.assertEqual(config, {})
        self.assertIn("AI API Config load error", error)

    def test_non_object_json_is_rejected(self):
        config, error = self.load_with_contents('["not", "an", "object"]')
        self.assertEqual(config, {})
        self.assertIn("must contain a JSON object", error)


class AiCommandTest(unittest.TestCase):
    def run_command(self, method, payload, editor=None, args=()):
        editor = editor or make_editor()
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["url"] = request.full_url
            captured["headers"] = dict(request.header_items())
            captured["body"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return FakeResponse(payload)

        with patch.object(caffee.urllib.request, "urlopen", fake_urlopen):
            getattr(editor, method)(*args)
        return editor, captured

    def test_gemini_success_uses_current_default_model_and_header_key(self):
        editor, captured = self.run_command(
            "_command_gemini",
            {"candidates": [{"content": {"parts": [{"text": "Gemini answer"}]}}]},
        )
        self.assertIn("/models/gemini-3.5-flash-lite:generateContent", captured["url"])
        self.assertNotIn("gemini-test-key", captured["url"])
        self.assertEqual(captured["headers"]["X-goog-api-key"], "gemini-test-key")
        self.assertIn("hello", json.dumps(captured["body"]))
        self.assertIn("selected text", json.dumps(captured["body"]))
        self.assertEqual(editor.tabs[-1].filename, "ai://Gemini")
        self.assertEqual(editor.tabs[-1].buffer.lines, ["Gemini answer"])
        self.assertTrue(editor.tabs[-1].read_only)

    def test_openai_success(self):
        editor, captured = self.run_command(
            "_command_openai",
            {"choices": [{"message": {"content": "OpenAI answer"}}]},
        )
        self.assertEqual(captured["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(captured["body"]["model"], "gpt-4o-mini")
        self.assertEqual(
            captured["headers"]["Authorization"], "Bearer openai-test-key"
        )
        self.assertEqual(editor.tabs[-1].buffer.lines, ["OpenAI answer"])

    def test_claude_success_uses_replacement_model_and_text_blocks(self):
        editor, captured = self.run_command(
            "_command_claude",
            {
                "content": [
                    {"type": "thinking", "thinking": "ignored"},
                    {"type": "text", "text": "Claude "},
                    {"type": "text", "text": "answer"},
                ]
            },
        )
        self.assertEqual(captured["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(captured["body"]["model"], "claude-haiku-4-5-20251001")
        self.assertEqual(captured["headers"]["X-api-key"], "claude-test-key")
        self.assertEqual(editor.tabs[-1].buffer.lines, ["Claude answer"])

    def test_model_can_be_overridden_in_config(self):
        editor = make_editor(
            config={
                "gemini_api_key": "key",
                "gemini_model": "custom-gemini-model",
                "openai_api_key": "key",
                "openai_model": "custom-openai-model",
                "claude_api_key": "key",
                "claude_model": "custom-claude-model",
            }
        )
        _, captured = self.run_command(
            "_command_gemini",
            {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]},
            editor=editor,
        )
        self.assertIn("/models/custom-gemini-model:", captured["url"])

        _, captured = self.run_command(
            "_command_openai",
            {"choices": [{"message": {"content": "ok"}}]},
            editor=editor,
        )
        self.assertEqual(captured["body"]["model"], "custom-openai-model")

        _, captured = self.run_command(
            "_command_claude",
            {"content": [{"type": "text", "text": "ok"}]},
            editor=editor,
        )
        self.assertEqual(captured["body"]["model"], "custom-claude-model")

    def test_command_arguments_are_used_as_prompt(self):
        editor, captured = self.run_command(
            "_command_openai",
            {"choices": [{"message": {"content": "ok"}}]},
            args=("explain", "this"),
        )
        self.assertEqual(editor.prompts, [])
        self.assertIn("explain this", json.dumps(captured["body"]))

    def test_missing_key_does_not_call_http(self):
        for method in ("_command_gemini", "_command_openai", "_command_claude"):
            with self.subTest(method=method):
                editor = make_editor(config={})
                with patch.object(
                    caffee.urllib.request,
                    "urlopen",
                    side_effect=AssertionError("HTTP called"),
                ):
                    getattr(editor, method)()
                self.assertIn("not found", editor.statuses[-1][0])
                self.assertEqual(len(editor.tabs), 1)

    def test_non_dict_config_does_not_crash(self):
        editor = make_editor(config=["not-a-dict"])
        editor._command_openai()
        self.assertIn("openai_api_key not found", editor.statuses[-1][0])

    def test_empty_prompt_cancels_without_http(self):
        for method in ("_command_gemini", "_command_openai", "_command_claude"):
            with self.subTest(method=method):
                editor = make_editor(prompt="")
                with patch.object(
                    caffee.urllib.request,
                    "urlopen",
                    side_effect=AssertionError("HTTP called"),
                ):
                    getattr(editor, method)()
                self.assertEqual(len(editor.tabs), 1)
                self.assertEqual(editor.statuses, [])

    def test_http_error_message_is_shown(self):
        cases = [
            ("_command_gemini", "Gemini"),
            ("_command_openai", "OpenAI"),
            ("_command_claude", "Claude"),
        ]
        for method, label in cases:
            with self.subTest(method=method):
                editor = make_editor()
                error = urllib.error.HTTPError(
                    "https://example.invalid",
                    401,
                    "Unauthorized",
                    {},
                    io.BytesIO(b'{"error": {"message": "bad key"}}'),
                )
                with patch.object(
                    caffee.urllib.request, "urlopen", side_effect=error
                ):
                    getattr(editor, method)()
                self.assertEqual(
                    editor.statuses[-1][0], f"{label} API Error: bad key"
                )
                self.assertEqual(len(editor.tabs), 1)

    def test_empty_result_lists_show_no_response(self):
        cases = [
            ("_command_gemini", {"candidates": []}),
            ("_command_openai", {"choices": []}),
            ("_command_claude", {"content": []}),
        ]
        for method, payload in cases:
            with self.subTest(method=method):
                editor, _ = self.run_command(method, payload)
                self.assertEqual(editor.tabs[-1].buffer.lines, ["No response."])

    def test_gemini_429_retries_then_succeeds(self):
        editor = make_editor()
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            if len(calls) < 3:
                raise urllib.error.HTTPError(
                    request.full_url,
                    429,
                    "Too Many Requests",
                    {},
                    io.BytesIO(b"{}"),
                )
            return FakeResponse(
                {"candidates": [{"content": {"parts": [{"text": "after retry"}]}}]}
            )

        with patch.object(caffee.urllib.request, "urlopen", fake_urlopen), patch.object(
            caffee.time, "sleep", lambda seconds: None
        ):
            editor._command_gemini()

        self.assertEqual(len(calls), 3)
        self.assertEqual(editor.tabs[-1].buffer.lines, ["after retry"])

    def test_selection_context(self):
        editor = make_editor()
        editor.tabs[0].buffer = caffee.Buffer(["abcdef", "ghijkl", "mnopqr"])
        editor.get_selection_range = lambda: ((0, 4), (2, 2))
        self.assertEqual(
            caffee.Editor._get_context_for_ai(editor), "ef\nghijkl\nmn"
        )
        editor.get_selection_range = lambda: None
        self.assertEqual(caffee.Editor._get_context_for_ai(editor), "")


if __name__ == "__main__":
    unittest.main()
