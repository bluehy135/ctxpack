"""Collect repository files and render them as LLM-friendly context."""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

from . import __version__
from .gitignore import (
    KEPT_HIDDEN_DIRS,
    KEPT_HIDDEN_FILES,
    default_rules,
    is_ignored,
    parse_gitignore,
)

__all__ = [
    "PackError",
    "PackOptions",
    "PackFile",
    "SkippedFile",
    "PackResult",
    "pack",
    "estimate_tokens",
    "detect_language",
    "render_tree",
    "render_markdown",
    "render_xml",
    "render_plain",
    "human_size",
]

_LANGUAGE_BY_EXT = {
    "py": "python", "pyi": "python", "pyw": "python",
    "js": "javascript", "mjs": "javascript", "cjs": "javascript", "jsx": "jsx",
    "ts": "typescript", "mts": "typescript", "cts": "typescript", "tsx": "tsx",
    "json": "json", "jsonc": "json", "json5": "json",
    "md": "markdown", "markdown": "markdown", "mdx": "mdx",
    "yml": "yaml", "yaml": "yaml", "toml": "toml", "ini": "ini", "cfg": "ini", "conf": "ini",
    "env": "dotenv",
    "sh": "bash", "bash": "bash", "zsh": "zsh", "fish": "fish",
    "ps1": "powershell", "psm1": "powershell", "bat": "batch", "cmd": "batch",
    "html": "html", "htm": "html", "css": "css", "scss": "scss", "sass": "sass", "less": "less",
    "vue": "vue", "svelte": "svelte",
    "sql": "sql", "graphql": "graphql", "gql": "graphql", "proto": "protobuf",
    "c": "c", "h": "c", "cpp": "cpp", "cc": "cpp", "cxx": "cpp", "hpp": "cpp", "hh": "cpp",
    "go": "go", "rs": "rust", "java": "java", "kt": "kotlin", "kts": "kotlin",
    "scala": "scala", "rb": "ruby", "php": "php", "cs": "csharp", "swift": "swift",
    "dart": "dart", "lua": "lua", "r": "r", "pl": "perl", "m": "objectivec", "mm": "objectivec",
    "ex": "elixir", "exs": "elixir", "erl": "erlang", "hs": "haskell", "clj": "clojure",
    "xml": "xml", "svg": "xml", "xaml": "xml", "plist": "xml",
    "csv": "csv", "tsv": "tsv", "txt": "text", "log": "text", "tex": "latex",
    "dockerfile": "dockerfile", "gradle": "groovy", "groovy": "groovy", "cmake": "cmake",
}

_SPECIAL_NAMES = {
    "dockerfile": "dockerfile",
    "makefile": "makefile",
    "gnumakefile": "makefile",
    "cmakelists.txt": "cmake",
    "gemfile": "ruby",
    "rakefile": "ruby",
    "procfile": "text",
    "license": "text",
}


class PackError(Exception):
    """Raised for invalid input such as a missing directory."""


@dataclass(frozen=True)
class PackOptions:
    include: Tuple[str, ...] = ()
    exclude: Tuple[str, ...] = ()
    use_gitignore: bool = True
    default_ignore: bool = True
    include_hidden: bool = False
    max_file_size: int = 512 * 1024
    max_total_size: int = 0


@dataclass
class PackFile:
    rel_path: str
    language: str
    content: str
    size_bytes: int
    tokens: int


@dataclass
class SkippedFile:
    rel_path: str
    reason: str


@dataclass
class PackResult:
    root: str
    name: str
    files: List[PackFile] = field(default_factory=list)
    skipped: List[SkippedFile] = field(default_factory=list)
    total_bytes: int = 0
    total_tokens: int = 0


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def estimate_tokens(text: str) -> int:
    """Rough token estimate: ~1 token per CJK character, ~1 token per 4 other chars."""
    if not text:
        return 0
    cjk = 0
    for ch in text:
        code = ord(ch)
        if (
            0x4E00 <= code <= 0x9FFF
            or 0x3400 <= code <= 0x4DBF
            or 0xF900 <= code <= 0xFAFF
            or 0x3000 <= code <= 0x303F
            or 0x3040 <= code <= 0x30FF
            or 0xAC00 <= code <= 0xD7AF
            or 0xFF00 <= code <= 0xFFEF
        ):
            cjk += 1
    other = len(text) - cjk
    return cjk + (other + 3) // 4


def detect_language(rel_path: str) -> str:
    name = rel_path.rsplit("/", 1)[-1].lower()
    if name in _SPECIAL_NAMES:
        return _SPECIAL_NAMES[name]
    if name.startswith("dockerfile."):
        return "dockerfile"
    _, ext = os.path.splitext(name)
    return _LANGUAGE_BY_EXT.get(ext.lstrip("."), "text")


def _matches_any(patterns: Sequence[str], rel_path: str) -> bool:
    if not patterns:
        return False
    basename = rel_path.rsplit("/", 1)[-1]
    for pattern in patterns:
        pat = pattern.strip().replace("\\", "/")
        if not pat:
            continue
        if fnmatch.fnmatchcase(rel_path, pat) or fnmatch.fnmatchcase(basename, pat):
            return True
    return False


def _read_text(abs_path: str) -> Tuple[Optional[str], Optional[str]]:
    """Return (text, None) for text files, or (None, reason) for binary/unreadable ones."""
    try:
        with open(abs_path, "rb") as handle:
            data = handle.read()
    except OSError:
        return None, "unreadable"
    if b"\x00" in data[:8192]:
        return None, "binary"
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding), None
        except UnicodeDecodeError:
            continue
    return None, "binary"


def _is_hidden_blocked(name: str, is_dir: bool) -> bool:
    if not name.startswith("."):
        return False
    if is_dir:
        return name not in KEPT_HIDDEN_DIRS
    return name not in KEPT_HIDDEN_FILES


def _walk(root_abs, base_rel, rules, opts, included, skipped):
    directory = os.path.join(root_abs, base_rel.replace("/", os.sep)) if base_rel else root_abs
    try:
        entries = sorted(os.scandir(directory), key=lambda e: e.name.lower())
    except OSError as exc:
        skipped.append(SkippedFile(base_rel or ".", f"unreadable directory ({exc.strerror})"))
        return
    if opts.use_gitignore:
        gitignore_path = os.path.join(directory, ".gitignore")
        if os.path.isfile(gitignore_path):
            try:
                with open(gitignore_path, "r", encoding="utf-8", errors="replace") as handle:
                    nested = parse_gitignore(handle.read(), base_rel)
                if nested:
                    rules = list(rules) + nested
            except OSError:
                pass
    for entry in entries:
        name = entry.name
        rel = f"{base_rel}/{name}" if base_rel else name
        rel = rel.replace("\\", "/")
        is_dir = entry.is_dir(follow_symlinks=False)
        if is_dir and name in (".git", ".hg", ".svn"):
            continue
        if not opts.include_hidden and _is_hidden_blocked(name, is_dir):
            if not (opts.include and _matches_any(opts.include, rel)):
                continue
        if is_ignored(rules, rel, is_dir):
            continue
        if is_dir:
            _walk(root_abs, rel, rules, opts, included, skipped)
            continue
        if not entry.is_file(follow_symlinks=False):
            continue
        if opts.include and not _matches_any(opts.include, rel):
            continue
        if opts.exclude and _matches_any(opts.exclude, rel):
            continue
        included.append(rel)


def pack(root: str = ".", **kwargs) -> PackResult:
    """Collect and load files under ``root`` according to ``PackOptions`` keyword arguments."""
    options = PackOptions(**kwargs)
    if options.max_file_size <= 0:
        raise PackError("max_file_size must be positive")
    root_abs = os.path.abspath(root)
    if not os.path.isdir(root_abs):
        raise PackError(f"not a directory: {root}")
    base_rules = default_rules() if options.default_ignore else []
    included: List[str] = []
    skipped: List[SkippedFile] = []
    _walk(root_abs, "", base_rules, options, included, skipped)
    result = PackResult(root=root_abs, name=os.path.basename(root_abs))
    for rel in included:
        abs_path = os.path.join(root_abs, rel.replace("/", os.sep))
        try:
            size = os.path.getsize(abs_path)
        except OSError:
            result.skipped.append(SkippedFile(rel, "unreadable"))
            continue
        if size > options.max_file_size:
            result.skipped.append(
                SkippedFile(rel, f"larger than {human_size(options.max_file_size)}")
            )
            continue
        if options.max_total_size and result.total_bytes + size > options.max_total_size:
            result.skipped.append(
                SkippedFile(rel, f"total size budget {human_size(options.max_total_size)} reached")
            )
            continue
        text, reason = _read_text(abs_path)
        if text is None:
            result.skipped.append(SkippedFile(rel, reason or "binary"))
            continue
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        tokens = estimate_tokens(text)
        result.files.append(
            PackFile(
                rel_path=rel,
                language=detect_language(rel),
                content=text,
                size_bytes=size,
                tokens=tokens,
            )
        )
        result.total_bytes += size
        result.total_tokens += tokens
    return result


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def render_tree(paths: Sequence[str]) -> str:
    """Render an ASCII/Unicode directory tree for the given posix relative paths."""
    tree = {}
    for path in paths:
        node = tree
        parts = path.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = None
    lines = ["."]

    def walk(node, prefix):
        items = sorted(node.items(), key=lambda kv: (kv[1] is None, kv[0].lower()))
        for index, (name, child) in enumerate(items):
            last = index == len(items) - 1
            connector = "└── " if last else "├── "
            lines.append(prefix + connector + name + ("/" if child is not None else ""))
            if child is not None:
                walk(child, prefix + ("    " if last else "│   "))

    walk(tree, "")
    return "\n".join(lines)


def _fence_for(content: str) -> str:
    longest = 0
    run = 0
    for ch in content:
        if ch == "`":
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0
    return "`" * max(3, longest + 1)


def _header_line(result: PackResult) -> str:
    return (
        f"Packed by ctxpack {__version__} · {len(result.files)} files · "
        f"{human_size(result.total_bytes)} · ~{result.total_tokens:,} tokens (estimated)"
    )


def render_markdown(result: PackResult, show_tree: bool = True) -> str:
    lines = [f"# Repository context: {result.name}", "", f"> {_header_line(result)}"]
    if show_tree and result.files:
        lines += ["", "## Directory structure", "", "```text", render_tree([f.rel_path for f in result.files]), "```"]
    if result.files:
        lines += ["", "## Files"]
    for item in result.files:
        fence = _fence_for(item.content)
        body = item.content.rstrip("\n")
        lines += ["", f"### `{item.rel_path}`", "", f"{fence}{item.language}", body, fence]
    if result.skipped:
        lines += ["", "## Skipped files", ""]
        for skip in result.skipped:
            lines.append(f"- `{skip.rel_path}` ({skip.reason})")
    lines.append("")
    return "\n".join(lines)


def render_xml(result: PackResult, show_tree: bool = True) -> str:
    parts = [
        f"<repository name={quoteattr(result.name)} files=\"{len(result.files)}\" "
        f"tokens=\"{result.total_tokens}\" generated-by=\"ctxpack {__version__}\">"
    ]
    if show_tree and result.files:
        parts.append("  <directory-structure>")
        parts.append(escape(render_tree([f.rel_path for f in result.files])))
        parts.append("  </directory-structure>")
    parts.append("  <files>")
    for item in result.files:
        parts.append(
            f"    <file path={quoteattr(item.rel_path)} language={quoteattr(item.language)} "
            f"tokens=\"{item.tokens}\">"
        )
        parts.append(escape(item.content))
        parts.append("    </file>")
    parts.append("  </files>")
    if result.skipped:
        parts.append("  <skipped>")
        for skip in result.skipped:
            parts.append(
                f"    <file path={quoteattr(skip.rel_path)} reason={quoteattr(skip.reason)}/>"
            )
        parts.append("  </skipped>")
    parts.append("</repository>")
    return "\n".join(parts) + "\n"


def render_plain(result: PackResult) -> str:
    rule = "=" * 78
    parts = [f"{rule}\nREPOSITORY: {result.name} ({_header_line(result)})\n{rule}"]
    for item in result.files:
        parts.append(
            f"{rule}\nFILE: {item.rel_path} [{item.language}] ~{item.tokens} tokens\n{rule}\n"
            f"{item.content.rstrip(chr(10))}"
        )
    if result.skipped:
        parts.append(rule + "\nSKIPPED")
        for skip in result.skipped:
            parts.append(f"- {skip.rel_path} ({skip.reason})")
    return "\n".join(parts) + "\n"


def summary_line(result: PackResult, output_name: Optional[str] = None) -> str:
    target = f" -> {output_name}" if output_name else ""
    line = (
        f"ctxpack: packed {len(result.files)} files ({human_size(result.total_bytes)}, "
        f"~{result.total_tokens:,} tokens){target}"
    )
    if result.skipped:
        line += f", skipped {len(result.skipped)}"
    return line
