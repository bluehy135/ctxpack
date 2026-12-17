import contextlib
import io
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from ctxpack.cli import main
from ctxpack.pack import (
    PackError,
    detect_language,
    estimate_tokens,
    pack,
    render_markdown,
    render_plain,
    render_tree,
    render_xml,
)


def write(base: Path, rel: str, content):
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


class FixtureMixin:
    def make_repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        root.mkdir()
        write(root, "README.md", "# Demo\n\nhello world\n")
        write(root, "src/main.py", "print('hi')\n")
        write(root, "src/util.py", "def add(a, b):\n    return a + b\n")
        write(root, "src/notes.txt", "notes\n")
        write(root, ".gitignore", "*.log\nsecret/\n!important.log\n")
        write(root, "debug.log", "ignored\n")
        write(root, "important.log", "kept\n")
        write(root, "secret/key.txt", "top secret\n")
        write(root, "node_modules/pkg/index.js", "module.exports = 1;\n")
        write(root, ".env", "TOKEN=abc\n")
        write(root, ".github/workflows/ci.yml", "name: CI\n")
        write(root, "nested/.gitignore", "*.tmp\n")
        write(root, "nested/a.tmp", "temp\n")
        write(root, "nested/keep.py", "x = 1\n")
        write(root, "img.bin", b"\x00\x01\x02\x03binary")
        write(root, "big.txt", "x" * 4096)
        write(root, "data.csv", "a,b\n1,2\n")
        return root


class PackTests(FixtureMixin, unittest.TestCase):
    def test_collects_expected_files(self):
        root = self.make_repo()
        result = pack(str(root), max_file_size=1024)
        paths = {f.rel_path for f in result.files}
        expected = {
            "README.md",
            "src/main.py",
            "src/util.py",
            "src/notes.txt",
            "important.log",
            ".github/workflows/ci.yml",
            "nested/keep.py",
            "data.csv",
            ".gitignore",
            "nested/.gitignore",
        }
        self.assertEqual(paths, expected)
        skipped = {s.rel_path: s.reason for s in result.skipped}
        self.assertEqual(skipped.get("debug.log"), None)
        self.assertEqual(skipped.get("secret/key.txt"), None)
        self.assertEqual(skipped.get("node_modules/pkg/index.js"), None)
        self.assertEqual(skipped.get(".env"), None)
        self.assertEqual(skipped.get("nested/a.tmp"), None)
        self.assertEqual(skipped.get("img.bin"), "binary")
        self.assertIn("larger than", skipped.get("big.txt", ""))

    def test_no_gitignore_keeps_logs(self):
        root = self.make_repo()
        result = pack(str(root), use_gitignore=False, max_file_size=1024)
        paths = {f.rel_path for f in result.files}
        self.assertIn("debug.log", paths)
        self.assertIn("nested/a.tmp", paths)
        self.assertNotIn("node_modules/pkg/index.js", paths)  # default ignore still active

    def test_no_default_ignore(self):
        root = self.make_repo()
        result = pack(str(root), default_ignore=False, max_file_size=1024)
        paths = {f.rel_path for f in result.files}
        self.assertIn("node_modules/pkg/index.js", paths)

    def test_include_and_exclude(self):
        root = self.make_repo()
        result = pack(str(root), include=("*.py",), max_file_size=1024)
        self.assertEqual(
            {f.rel_path for f in result.files},
            {"src/main.py", "src/util.py", "nested/keep.py"},
        )
        result = pack(str(root), exclude=("*.csv", "src/*"), max_file_size=1024)
        paths = {f.rel_path for f in result.files}
        self.assertNotIn("data.csv", paths)
        self.assertNotIn("src/main.py", paths)
        self.assertIn("README.md", paths)

    def test_hidden_flag(self):
        root = self.make_repo()
        result = pack(str(root), include_hidden=True, max_file_size=1024)
        self.assertIn(".env", {f.rel_path for f in result.files})

    def test_total_size_budget(self):
        root = self.make_repo()
        result = pack(str(root), max_file_size=1024, max_total_size=50)
        self.assertLessEqual(result.total_bytes, 50)
        self.assertTrue(any("budget" in s.reason or "larger" in s.reason for s in result.skipped))

    def test_content_and_tokens(self):
        root = self.make_repo()
        result = pack(str(root), max_file_size=1024)
        by_path = {f.rel_path: f for f in result.files}
        self.assertEqual(by_path["src/main.py"].language, "python")
        self.assertEqual(by_path["src/main.py"].content, "print('hi')\n")
        self.assertEqual(result.total_tokens, sum(f.tokens for f in result.files))

    def test_missing_directory(self):
        with self.assertRaises(PackError):
            pack("definitely/not/a/real/dir/xyz")

    def test_gb18030_file_is_decoded(self):
        root = self.make_repo()
        (root / "gbk.txt").write_bytes("中文内容\n".encode("gb18030"))
        result = pack(str(root), max_file_size=1024)
        by_path = {f.rel_path: f for f in result.files}
        self.assertEqual(by_path["gbk.txt"].content, "中文内容\n")


class HelperTests(unittest.TestCase):
    def test_estimate_tokens(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertEqual(estimate_tokens("hello world"), 3)
        self.assertEqual(estimate_tokens("你好世界"), 4)
        self.assertGreater(estimate_tokens("中文 mixed content"), estimate_tokens("mixed content"))

    def test_detect_language(self):
        self.assertEqual(detect_language("a/b.py"), "python")
        self.assertEqual(detect_language("Dockerfile"), "dockerfile")
        self.assertEqual(detect_language("docker/Dockerfile.dev"), "dockerfile")
        self.assertEqual(detect_language("Makefile"), "makefile")
        self.assertEqual(detect_language("x.unknown"), "text")
        self.assertEqual(detect_language("README.md"), "markdown")

    def test_render_tree(self):
        tree = render_tree(["README.md", "src/main.py", "src/util.py", "docs/a/b.md"])
        self.assertEqual(
            tree,
            "\n".join(
                [
                    ".",
                    "├── docs/",
                    "│   └── a/",
                    "│       └── b.md",
                    "├── src/",
                    "│   ├── main.py",
                    "│   └── util.py",
                    "└── README.md",
                ]
            ),
        )


class RenderTests(FixtureMixin, unittest.TestCase):
    def test_render_markdown(self):
        root = self.make_repo()
        result = pack(str(root), max_file_size=1024)
        md = render_markdown(result)
        self.assertIn("# Repository context: repo", md)
        self.assertIn("## Directory structure", md)
        self.assertIn("### `src/main.py`", md)
        self.assertIn("```python", md)
        self.assertIn("print('hi')", md)
        self.assertIn("img.bin", md)
        self.assertIn("skipped", md.lower())
        self.assertLess(md.index("### `README.md`"), md.index("### `src/main.py`"))

    def test_markdown_fence_is_escaped(self):
        root = self.make_repo()
        write(root, "snippet.md", "example:\n```python\nprint(1)\n```\n")
        md = render_markdown(pack(str(root), max_file_size=1024), show_tree=False)
        self.assertIn("````markdown", md)

    def test_render_xml_is_valid(self):
        root = self.make_repo()
        result = pack(str(root), max_file_size=1024)
        xml_text = render_xml(result)
        parsed = ET.fromstring(xml_text)
        self.assertEqual(parsed.tag, "repository")
        self.assertEqual(int(parsed.attrib["files"]), len(result.files))
        files = parsed.find("files").findall("file")
        self.assertEqual(len(files), len(result.files))
        paths = {f.attrib["path"] for f in files}
        self.assertIn("src/main.py", paths)

    def test_render_plain(self):
        root = self.make_repo()
        result = pack(str(root), max_file_size=1024)
        text = render_plain(result)
        self.assertIn("FILE: src/main.py [python]", text)
        self.assertIn("SKIPPED", text)


class CliTests(FixtureMixin, unittest.TestCase):
    def test_cli_writes_output_file(self):
        root = self.make_repo()
        out = Path(root) / "out" / "context.md"
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = main([str(root), "-o", str(out), "--max-file-size", "1"])
        self.assertEqual(code, 0)
        self.assertTrue(out.is_file())
        content = out.read_text(encoding="utf-8")
        self.assertIn("# Repository context: repo", content)
        self.assertIn("ctxpack: packed", stdout.getvalue())

    def test_cli_stdout_mode(self):
        root = self.make_repo()
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main([str(root), "-f", "plain", "--max-file-size", "1", "-q"])
        self.assertEqual(code, 0)
        self.assertIn("FILE: src/main.py", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")

    def test_cli_bad_directory(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = main(["no/such/dir/xyz"])
        self.assertEqual(code, 2)
        self.assertIn("error", stderr.getvalue())

    def test_cli_include_flag_comma_separated(self):
        root = self.make_repo()
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
            code = main([str(root), "--include", "*.py,*.md", "--max-file-size", "1"])
        self.assertEqual(code, 0)
        text = stdout.getvalue()
        self.assertIn("src/main.py", text)
        self.assertNotIn("src/notes.txt", text)


if __name__ == "__main__":
    unittest.main()
