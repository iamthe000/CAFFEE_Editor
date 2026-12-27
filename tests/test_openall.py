import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from caffee_files import (
    collect_openall_files,
    parse_openall_command,
)


def write(path, data, binary=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if binary else "w"
    with open(path, mode) as f:
        f.write(data)


class ParseOpenallTest(unittest.TestCase):
    def test_default(self):
        options, error = parse_openall_command("")
        self.assertIsNone(error)
        self.assertEqual(options, {"directory": ".", "recursive": False})

    def test_directory(self):
        options, error = parse_openall_command("src")
        self.assertIsNone(error)
        self.assertEqual(options["directory"], "src")
        self.assertFalse(options["recursive"])

    def test_recursive(self):
        for rest in ("-r", "--recursive", "-r src", "--recursive src"):
            options, error = parse_openall_command(rest)
            self.assertIsNone(error, rest)
            self.assertTrue(options["recursive"], rest)

    def test_directory_with_spaces(self):
        options, error = parse_openall_command("-r my dir")
        self.assertIsNone(error)
        self.assertEqual(options["directory"], "my dir")
        options, error = parse_openall_command('"my dir"')
        self.assertIsNone(error)
        self.assertEqual(options["directory"], "my dir")

    def test_dashdash(self):
        options, error = parse_openall_command("-- -r")
        self.assertIsNone(error)
        self.assertEqual(options["directory"], "-r")
        self.assertFalse(options["recursive"])

    def test_unknown_option(self):
        _options, error = parse_openall_command("-x")
        self.assertIsNotNone(error)


class CollectOpenallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        write(os.path.join(self.root, "a.txt"), "hello\n")
        write(os.path.join(self.root, "b.py"), "print(1)\n")
        write(os.path.join(self.root, ".hidden"), "secret\n")
        write(os.path.join(self.root, ".env"), "KEY=1\n")
        write(os.path.join(self.root, ".env.local"), "KEY=2\n")
        write(os.path.join(self.root, "bin.dat"), b"\x00\x01\x02", binary=True)
        write(os.path.join(self.root, "sjis.txt"),
              "こんにちは".encode("shift_jis"), binary=True)
        write(os.path.join(self.root, "sub", "c.txt"), "nested\n")
        write(os.path.join(self.root, "sub", ".hidden2"), "x\n")
        write(os.path.join(self.root, "node_modules", "pkg", "index.js"),
              "x\n")
        write(os.path.join(self.root, "__pycache__", "a.pyc"), "x\n")
        write(os.path.join(self.root, ".git", "config"), "x\n")

    def tearDown(self):
        self.tmp.cleanup()

    def names(self, files):
        return [os.path.relpath(p, self.root) for p in files]

    def test_non_recursive(self):
        files, skipped = collect_openall_files(self.root)
        # sjis.txt は文字コード自動判定で開けるようになった
        self.assertEqual(self.names(files),
                         ["a.txt", "b.py", "sjis.txt"])
        # .hidden / .env / .env.local / bin.dat
        self.assertEqual(skipped, 4)

    def test_recursive(self):
        files, skipped = collect_openall_files(self.root, recursive=True)
        self.assertEqual(
            self.names(files),
            ["a.txt", "b.py", "sjis.txt",
             os.path.join("sub", "c.txt")])
        self.assertEqual(skipped, 5)  # 上記4件 + sub/.hidden2

    def test_max_size(self):
        write(os.path.join(self.root, "big.txt"), "x" * 100)
        files, skipped = collect_openall_files(self.root, max_size=50)
        self.assertNotIn("big.txt", self.names(files))
        self.assertEqual(skipped, 5)

    def test_symlink_skipped(self):
        try:
            os.symlink(os.path.join(self.root, "a.txt"),
                       os.path.join(self.root, "link.txt"))
        except (OSError, NotImplementedError):
            self.skipTest("symlink not available")
        files, skipped = collect_openall_files(self.root)
        self.assertNotIn("link.txt", self.names(files))
        self.assertEqual(skipped, 5)

    def test_missing_directory(self):
        files, skipped = collect_openall_files(
            os.path.join(self.root, "nope"))
        self.assertEqual((files, skipped), ([], 0))

    def test_file_as_root(self):
        files, skipped = collect_openall_files(
            os.path.join(self.root, "a.txt"))
        self.assertEqual((files, skipped), ([], 0))


if __name__ == "__main__":
    unittest.main()
