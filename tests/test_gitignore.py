import unittest

from ctxpack.gitignore import default_rules, is_ignored, parse_gitignore


def ignored(text, path, is_dir=False, base=""):
    return is_ignored(parse_gitignore(text, base=base), path, is_dir)


class GitignoreTests(unittest.TestCase):
    def test_simple_wildcard(self):
        self.assertTrue(ignored("*.log", "a.log"))
        self.assertTrue(ignored("*.log", "dir/sub/b.log"))
        self.assertFalse(ignored("*.log", "a.log.txt"))

    def test_directory_only(self):
        self.assertTrue(ignored("build/", "build", is_dir=True))
        self.assertTrue(ignored("build/", "sub/build", is_dir=True))
        self.assertFalse(ignored("build/", "build", is_dir=False))
        self.assertFalse(ignored("build/", "builder", is_dir=True))

    def test_anchored_patterns(self):
        self.assertTrue(ignored("/root.txt", "root.txt"))
        self.assertFalse(ignored("/root.txt", "sub/root.txt"))
        self.assertTrue(ignored("doc/*.txt", "doc/a.txt"))
        self.assertFalse(ignored("doc/*.txt", "x/doc/a.txt"))
        self.assertFalse(ignored("doc/*.txt", "doc/sub/a.txt"))

    def test_double_star(self):
        for path in ("temp", "a/temp", "a/b/temp"):
            self.assertTrue(ignored("**/temp", path), path)
        for path in ("a/b", "a/x/b", "a/x/y/b"):
            self.assertTrue(ignored("a/**/b", path), path)
        self.assertTrue(ignored("foo/**", "foo/x", is_dir=False))
        self.assertTrue(ignored("foo/**", "foo/x/y", is_dir=False))
        self.assertFalse(ignored("foo/**", "foo", is_dir=True))

    def test_negation_overrides_earlier_rule(self):
        rules = "*.log\n!important.log"
        self.assertTrue(ignored(rules, "debug.log"))
        self.assertFalse(ignored(rules, "important.log"))
        self.assertFalse(ignored(rules, "sub/important.log"))

    def test_comments_blank_and_escapes(self):
        self.assertFalse(ignored("# *.log\n\n", "a.log"))
        self.assertFalse(ignored("\\#hash.txt", "a.txt"))
        self.assertTrue(ignored("\\#hash.txt", "#hash.txt"))

    def test_question_mark_and_char_class(self):
        self.assertTrue(ignored("file?.txt", "file1.txt"))
        self.assertFalse(ignored("file?.txt", "file10.txt"))
        self.assertTrue(ignored("file[0-9].txt", "file3.txt"))
        self.assertFalse(ignored("file[0-9].txt", "filex.txt"))

    def test_nested_base_directory(self):
        self.assertTrue(ignored("secret.txt", "sub/secret.txt", base="sub"))
        self.assertTrue(ignored("secret.txt", "sub/deep/secret.txt", base="sub"))
        self.assertFalse(ignored("secret.txt", "secret.txt", base="sub"))
        self.assertFalse(ignored("secret.txt", "other/secret.txt", base="sub"))

    def test_default_rules(self):
        rules = default_rules()
        self.assertTrue(is_ignored(rules, "node_modules/pkg/index.js", False))
        self.assertTrue(is_ignored(rules, "__pycache__/a.pyc", False))
        self.assertTrue(is_ignored(rules, "package-lock.json", False))
        self.assertFalse(is_ignored(rules, "src/main.py", False))


if __name__ == "__main__":
    unittest.main()
