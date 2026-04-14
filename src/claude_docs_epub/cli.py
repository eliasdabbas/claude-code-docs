"""Command-line interface for the full Claude docs EPUB exporter."""

from __future__ import annotations

import argparse
from pathlib import Path

from .book import BookBuilder


def build_parser() -> argparse.ArgumentParser:
    """Create the top-level CLI parser."""

    parser = argparse.ArgumentParser(
        prog="claude-docs-epub",
        description="Build a Quarto EPUB from the full Claude Code docs catalog.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    build_parser = subparsers.add_parser("build", help="Build the full EPUB book.")
    build_parser.add_argument(
        "--title",
        default="Claude Code Docs",
        help="Book title to use in the generated EPUB.",
    )
    build_parser.add_argument(
        "--author",
        default="Anthropic Docs Export",
        help="Author metadata to use in the generated EPUB.",
    )
    build_parser.add_argument(
        "--output",
        type=Path,
        help="Output EPUB path. Relative paths are resolved from the project root.",
    )
    build_parser.add_argument(
        "--refresh",
        action="store_true",
        help="Ignore the local HTTP cache and re-fetch all remote resources.",
    )
    build_parser.add_argument(
        "--keep-build-dir",
        action="store_true",
        help="Keep the generated Quarto build directory after a successful render.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    """Run the CLI."""

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "build":
        builder = BookBuilder(
            project_root=Path.cwd(),
            title=args.title,
            author=args.author,
            output_path=args.output,
            refresh=args.refresh,
            keep_build_dir=args.keep_build_dir,
        )
        result = builder.build()
        print(f"Wrote EPUB to {result.output_path}")
        print(f"Included {result.page_count} docs pages across {result.section_count} top-level chapters.")
        if result.warnings:
            print(f"Completed with {len(result.warnings)} warning(s):")
            for warning in result.warnings[:20]:
                print(f"- {warning}")
            if len(result.warnings) > 20:
                print(f"- ... and {len(result.warnings) - 20} more")
