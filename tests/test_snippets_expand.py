import unittest

from caffee_snippets import (
    DEFAULT_SNIPPETS,
    SNIPPET_LANGUAGE_BY_EXT,
    expand_snippet,
    get_snippets,
)


class TestDefaultSnippets(unittest.TestCase):
    def test_all_snippets_expand(self):
        for language, snippets in DEFAULT_SNIPPETS.items():
            self.assertGreaterEqual(len(snippets), 5, language)
            for trigger, body in snippets.items():
                with self.subTest(language=language, trigger=trigger):
                    self.assertTrue(trigger.islower() or trigger.isalnum())
                    lines, stops = expand_snippet(body, indent="    ")
                    self.assertTrue(lines)
                    for dy, dx, length in stops:
                        self.assertGreaterEqual(dy, 0)
                        self.assertLess(dy, len(lines))
                        self.assertGreaterEqual(dx, 0)
                        self.assertLessEqual(dx + length, len(lines[dy]))

    def test_existing_snippets_unchanged(self):
        self.assertEqual(DEFAULT_SNIPPETS["common"]["todo"], "# TODO: $0")
        self.assertEqual(
            DEFAULT_SNIPPETS["python"]["def"],
            "def ${1:name}(${2:args}):\n    $0",
        )
        self.assertEqual(DEFAULT_SNIPPETS["javascript"]["clog"], "console.log($0);")
        self.assertEqual(
            DEFAULT_SNIPPETS["go"]["iferr"],
            "if err != nil {\n    return $0\n}",
        )

    def test_languages_available_via_get_snippets(self):
        for language in DEFAULT_SNIPPETS:
            if language == "common":
                continue
            merged = get_snippets(None, language)
            for trigger in DEFAULT_SNIPPETS[language]:
                self.assertIn(trigger, merged)

    def test_extension_mapping_covers_languages(self):
        for ext in (".py", ".js", ".ts", ".tsx", ".go", ".html", ".css",
                    ".php", ".lua", ".sh", ".bash", ".c", ".cpp", ".java",
                    ".rs", ".rb"):
            self.assertIn(SNIPPET_LANGUAGE_BY_EXT[ext], DEFAULT_SNIPPETS)


if __name__ == "__main__":
    unittest.main()
