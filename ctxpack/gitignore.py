"""A small, dependency-free .gitignore matcher used by ctxpack."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Pattern

DEFAULT_IGNORE_PATTERNS = (
    # version control & tooling
    ".git/",
    ".hg/",
    ".svn/",
    ".idea/",
    ".vscode/",
    # python
    "__pycache__/",
    "*.py[cod]",
    "*.egg-info/",
    ".venv/",
    "venv/",
    ".mypy_cache/",
    ".pytest_cache/",
    ".ruff_cache/",
    ".tox/",
    ".nox/",
    "htmlcov/",
    ".coverage",
    # javascript / web
    "node_modules/",
    "dist/",
    "build/",
    "coverage/",
    ".next/",
    ".nuxt/",
    "out/",
    "*.min.js",
    "*.min.css",
    "*.map",
    # lockfiles (large, low information density)
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "Pipfile.lock",
    "uv.lock",
    "Cargo.lock",
    "composer.lock",
    "Gemfile.lock",
    # build artifacts & binaries
    "*.o",
    "*.obj",
    "*.so",
    "*.dylib",
    "*.dll",
    "*.exe",
    "*.class",
    "*.pyc",
    "target/",
    # misc
    ".DS_Store",
    "Thumbs.db",
)

# Hidden entries that are still useful context and kept even without --hidden.
KEPT_HIDDEN_FILES = frozenset(
    {".gitignore", ".gitattributes", ".editorconfig", ".dockerignore"}
)
KEPT_HIDDEN_DIRS = frozenset({".github"})


@dataclass(frozen=True)
class IgnoreRule:
    """One compiled gitignore line, anchored to the directory ``base``"""

    base: str
    regex: Pattern
    negated: bool
    dir_only: bool


def _glob_to_regex(pattern: str) -> str:
    """Translate a gitignore glob (without leading/trailing slash) to a regex body."""
    out = []
    i, n = 0, len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                if i + 2 < n and pattern[i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 3
                    continue
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
            i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        elif ch == "[":
            j = i + 1
            if j < n and pattern[j] in "!^":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:
                out.append(re.escape(ch))
                i += 1
            else:
                body = pattern[i + 1 : j]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body + "]")
                i = j + 1
        else:
            out.append(re.escape(ch))
            i += 1
    return "".join(out)


def parse_gitignore(text: str, base: str = "") -> List[IgnoreRule]:
    """Compile the contents of a .gitignore file into rules rooted at ``base``."""
    rules = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r\n").rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line.startswith("\\#") or line.startswith("\\!"):
            line = line[1:]
        negated = line.startswith("!")
        if negated:
            line = line[1:]
        if not line:
            continue
        dir_only = line.endswith("/")
        if dir_only:
            line = line[:-1]
        anchored = line.startswith("/") or "/" in line
        if line.startswith("/"):
            line = line[1:]
        if not line:
            continue
        body = _glob_to_regex(line)
        if anchored:
            regex = re.compile("^" + body + "$")
        else:
            regex = re.compile("(?:^|/)" + body + "$")
        rules.append(IgnoreRule(base=base, regex=regex, negated=negated, dir_only=dir_only))
    return rules


def default_rules() -> List[IgnoreRule]:
    """Built-in ignore rules (node_modules, dist, lockfiles, binaries, ...)."""
    return parse_gitignore("\n".join(DEFAULT_IGNORE_PATTERNS), base="")


def is_ignored(rules, rel_path: str, is_dir: bool) -> bool:
    """Return True if ``rel_path`` (posix, relative to the pack root) is ignored."""
    rel_path = rel_path.replace("\\", "/")
    ignored = False
    for rule in rules:
        if rule.base:
            if not rel_path.startswith(rule.base + "/"):
                continue
            rel = rel_path[len(rule.base) + 1 :]
        else:
            rel = rel_path
        if rule.dir_only:
            if is_dir:
                candidates = [rel]
            else:
                parts = rel.split("/")[:-1]
                candidates = ["/".join(parts[: i + 1]) for i in range(len(parts))]
            if any(rule.regex.search(candidate) for candidate in candidates):
                ignored = not rule.negated
        elif rule.regex.search(rel):
            ignored = not rule.negated
    return ignored
