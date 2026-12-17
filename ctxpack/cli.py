"""Command line interface for ctxpack."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .pack import (
    PackError,
    pack,
    render_markdown,
    render_plain,
    render_xml,
    summary_line,
)


def _split_patterns(values):
    patterns = []
    for value in values or []:
        for part in value.split(","):
            part = part.strip()
            if part:
                patterns.append(part)
    return tuple(patterns)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="ctxpack",
        description=(
            "Pack a repository into a single LLM-friendly context file "
            "(Markdown / XML / plain text) with token estimates."
        ),
        epilog=(
            "examples:\n"
            "  ctxpack . -o context.md\n"
            "  ctxpack . --include '*.py,*.md' --exclude 'tests/*'\n"
            "  ctxpack . -f xml -o context.xml\n"
            "  ctxpack . --max-file-size 256 | head\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("path", nargs="?", default=".", help="directory to pack (default: .)")
    parser.add_argument("-o", "--output", help="output file (default: stdout; '-' also means stdout)")
    parser.add_argument(
        "-f", "--format", choices=("md", "xml", "plain"), default="md",
        help="output format (default: md)",
    )
    parser.add_argument(
        "--include", action="append", default=[], metavar="GLOB",
        help="only include files matching GLOB (repeatable / comma-separated)",
    )
    parser.add_argument(
        "--exclude", action="append", default=[], metavar="GLOB",
        help="exclude files matching GLOB (repeatable / comma-separated)",
    )
    parser.add_argument(
        "--max-file-size", type=float, default=512, metavar="KB",
        help="skip files larger than KB kilobytes (default: 512)",
    )
    parser.add_argument(
        "--max-total-size", type=float, default=0, metavar="KB",
        help="stop adding files once KB kilobytes are packed (0 = unlimited)",
    )
    parser.add_argument(
        "--hidden", action="store_true",
        help="include hidden files/directories (like .env) that are skipped by default",
    )
    parser.add_argument(
        "--no-gitignore", action="store_true",
        help="do not read .gitignore files",
    )
    parser.add_argument(
        "--no-default-ignore", action="store_true",
        help="do not apply built-in ignore patterns (node_modules, dist, lockfiles, ...)",
    )
    parser.add_argument("--no-tree", action="store_true", help="omit the directory tree section")
    parser.add_argument("-q", "--quiet", action="store_true", help="suppress the summary line")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        result = pack(
            args.path,
            include=_split_patterns(args.include),
            exclude=_split_patterns(args.exclude),
            use_gitignore=not args.no_gitignore,
            default_ignore=not args.no_default_ignore,
            include_hidden=args.hidden,
            max_file_size=int(args.max_file_size * 1024),
            max_total_size=int(args.max_total_size * 1024),
        )
    except PackError as exc:
        print(f"ctxpack: error: {exc}", file=sys.stderr)
        return 2
    show_tree = not args.no_tree
    if args.format == "xml":
        text = render_xml(result, show_tree=show_tree)
    elif args.format == "plain":
        text = render_plain(result)
    else:
        text = render_markdown(result, show_tree=show_tree)
    if not text.endswith("\n"):
        text += "\n"
    to_stdout = args.output is None or args.output == "-"
    if to_stdout:
        try:
            sys.stdout.write(text)
        except UnicodeEncodeError:
            sys.stdout.write(text.encode(sys.stdout.encoding or "utf-8", "replace").decode(
                sys.stdout.encoding or "utf-8", "replace"
            ))
        summary_target = sys.stderr
        output_name = None
    else:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        summary_target = sys.stdout
        output_name = args.output
    if not args.quiet:
        print(summary_line(result, output_name), file=summary_target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
