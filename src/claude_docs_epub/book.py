"""Quarto book generation and rendering."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .assets import AssetManager
from .catalog import LLMS_URL, OVERVIEW_URL, default_output_stem, parse_catalog
from .fetcher import CachedFetcher, FetchError
from .models import BuildResult, ChapterPage, ChapterSeparator, CatalogEntry, PageDocument, Section
from .normalize import MintlifyNormalizer, rewrite_doc_links
from .ordering import build_sections


CHANGELOG_URL = "https://code.claude.com/docs/en/changelog"
GITHUB_CHANGELOG_URL = "https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md"
RAW_COMPONENT_TAG_RE = re.compile(
    r"<(?P<tag>Callout|Tip|Note|Info|Warning|Danger|Update)\b"
)


@dataclass
class BookBuilder:
    """Build the full Claude Code docs corpus into a single EPUB."""

    project_root: Path
    title: str = "Claude Code Docs"
    author: str = "Anthropic Docs Export"
    output_path: Path | None = None
    refresh: bool = False
    keep_build_dir: bool = False

    def build(self) -> BuildResult:
        """Build the Quarto project and render the final EPUB."""

        cache_dir = self.project_root / ".cache"
        build_dir = self.project_root / ".build" / default_output_stem(self.title)
        fetcher = CachedFetcher(cache_dir=cache_dir, refresh=self.refresh)
        warnings: list[str] = []

        catalog_entries = parse_catalog(fetcher.get_text(LLMS_URL))
        source_markdowns = self._fetch_markdown_sources(catalog_entries, fetcher, warnings)
        available_entries = [
            entry for entry in catalog_entries if entry.canonical_url in source_markdowns
        ]
        sections = build_sections(available_entries, fetcher)
        chapter_files, link_map = self._assign_filenames(sections)
        build_dir = self._prepare_build_dir(build_dir)
        asset_manager = AssetManager(build_dir / "assets", fetcher)
        normalizer = MintlifyNormalizer()

        page_documents = self._build_page_documents(
            sections=sections,
            source_markdowns=source_markdowns,
            chapter_files=chapter_files,
            link_map=link_map,
            normalizer=normalizer,
            asset_manager=asset_manager,
            warnings=warnings,
        )

        self._write_quarto_project(
            build_dir=build_dir,
            sections=sections,
            page_documents=page_documents,
            chapter_files=chapter_files,
        )
        rendered_epub = self._render_quarto(build_dir)
        final_output = self._finalize_output(rendered_epub)
        if not self.keep_build_dir:
            shutil.rmtree(build_dir)

        return BuildResult(
            output_path=final_output,
            page_count=len(page_documents),
            section_count=len(sections),
            warnings=warnings,
        )

    def _fetch_markdown_sources(
        self,
        entries: list[CatalogEntry],
        fetcher: CachedFetcher,
        warnings: list[str],
    ) -> dict[str, str]:
        sources: dict[str, str] = {}
        for entry in entries:
            try:
                sources[entry.canonical_url] = fetcher.get_text(entry.markdown_url)
            except FetchError as exc:
                warnings.append(str(exc))
        return sources

    def _assign_filenames(
        self, sections: list[Section]
    ) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
        chapter_files: dict[str, str] = {}
        link_map: dict[str, tuple[str, str]] = {}
        for section in sections:
            chapter_filename = f"{len(chapter_files) + 1:03d}-{_slug_from_section_key(section.key)}.qmd"
            chapter_files[section.key] = chapter_filename
            for page in section.pages:
                link_map[page.entry.canonical_url] = (chapter_filename, page.anchor)
        return chapter_files, link_map

    def _prepare_build_dir(self, build_dir: Path) -> Path:
        if build_dir.exists():
            shutil.rmtree(build_dir)
        build_dir.mkdir(parents=True, exist_ok=True)
        return build_dir

    def _build_page_documents(
        self,
        sections: list[Section],
        source_markdowns: dict[str, str],
        chapter_files: dict[str, str],
        link_map: dict[str, tuple[str, str]],
        normalizer: MintlifyNormalizer,
        asset_manager: AssetManager,
        warnings: list[str],
    ) -> list[PageDocument]:
        documents: list[PageDocument] = []
        for section in sections:
            for page in section.pages:
                entry = page.entry
                override_content = _page_body_override(entry)
                if override_content is not None:
                    normalized = override_content
                    rewritten = normalized
                else:
                    normalized = normalizer.normalize(
                        source_markdowns[entry.canonical_url], entry.markdown_url
                    )
                    rewritten = rewrite_doc_links(
                        text=normalized,
                        source_url=entry.markdown_url,
                        current_doc_url=entry.canonical_url,
                        current_chapter_filename=chapter_files[section.key],
                        current_page_anchor=page.anchor,
                        chapter_map=link_map,
                    )
                localized, page_warnings = asset_manager.localize(rewritten, entry.markdown_url)
                _assert_no_raw_custom_tags(localized, entry)
                warnings.extend(page_warnings)
                documents.append(
                    PageDocument(
                        entry=entry,
                        display_title=page.display_title,
                        anchor=page.anchor,
                        chapter_filename=chapter_files[section.key],
                        section_key=section.key,
                        content=localized,
                    )
                )
        return documents

    def _write_quarto_project(
        self,
        build_dir: Path,
        sections: list[Section],
        page_documents: list[PageDocument],
        chapter_files: dict[str, str],
    ) -> None:
        ordered_chapters = ["index.qmd"]
        docs_by_url = {document.entry.canonical_url: document for document in page_documents}
        for section in sections:
            chapter_filename = chapter_files[section.key]
            ordered_chapters.append(chapter_filename)
            (build_dir / chapter_filename).write_text(
                _merged_chapter_content(section, docs_by_url),
                encoding="utf-8",
            )

        (build_dir / "index.qmd").write_text(
            _index_content(self.title, sections, len(page_documents)),
            encoding="utf-8",
        )
        (build_dir / "_quarto.yml").write_text(
            _quarto_config(
                title=self.title,
                author=self.author,
                chapters=ordered_chapters,
            ),
            encoding="utf-8",
        )
        (build_dir / "epub-overrides.html").write_text(
            _epub_header_include(),
            encoding="utf-8",
        )

    def _render_quarto(self, build_dir: Path) -> Path:
        completed = subprocess.run(
            ["quarto", "render"],
            cwd=build_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                "Quarto render failed.\n"
                f"stdout:\n{completed.stdout}\n"
                f"stderr:\n{completed.stderr}"
            )

        epub_files = sorted((build_dir / "_book").glob("*.epub"))
        if len(epub_files) != 1:
            raise RuntimeError(
                f"Expected exactly one EPUB in {(build_dir / '_book')}, found {len(epub_files)}."
            )
        return epub_files[0]

    def _finalize_output(self, rendered_epub: Path) -> Path:
        output_path = self.output_path or self.project_root / f"{default_output_stem(self.title)}.epub"
        output_path = output_path if output_path.is_absolute() else self.project_root / output_path
        output_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(rendered_epub, output_path)
        return output_path


def _index_content(title: str, sections: list[Section], page_count: int) -> str:
    lines = [
        f"# {title}",
        "",
        f"Generated on {date.today().isoformat()} from the canonical Claude Code docs catalog.",
        "",
        f"This EPUB includes {page_count} docs pages across {len(sections)} top-level chapters.",
        "",
        "## Chapters",
        "",
    ]
    for section in sections:
        lines.append(f"- **{section.title}**: {len(section.pages)} pages")
    lines.append("")
    lines.append(
        f"Source catalog: [{LLMS_URL}]({LLMS_URL})"
    )
    lines.append("")
    lines.append(
        f"Navigation source: [{OVERVIEW_URL}]({OVERVIEW_URL})"
    )
    lines.append("")
    return "\n".join(lines)


def _page_body_override(entry: CatalogEntry) -> str | None:
    if entry.canonical_url != CHANGELOG_URL:
        return None

    return "\n".join(
        [
            "The full changelog is maintained online and is better read on the web than in a Kindle-friendly EPUB.",
            "",
            "It is mainly useful for contributor and developer history across many Claude Code releases.",
            "",
            f"- [Read the full changelog in the docs]({CHANGELOG_URL})",
            f"- [Read `CHANGELOG.md` on GitHub]({GITHUB_CHANGELOG_URL})",
            "",
            "Run `claude --version` to check your installed version.",
            "",
        ]
    )


def _assert_no_raw_custom_tags(content: str, entry: CatalogEntry) -> None:
    if entry.canonical_url == CHANGELOG_URL:
        return

    stripped = _strip_fenced_code_blocks(content)
    leaked_tags = sorted({match.group("tag") for match in RAW_COMPONENT_TAG_RE.finditer(stripped)})
    if leaked_tags:
        raise ValueError(
            f"Raw custom component tags leaked into EPUB content for {entry.canonical_url}: "
            f"{', '.join(leaked_tags)}"
        )


def _strip_fenced_code_blocks(content: str) -> str:
    lines = content.splitlines()
    stripped: list[str] = []
    in_code_fence = False
    for line in lines:
        if _is_fence_line(line.strip()):
            in_code_fence = not in_code_fence
            continue
        if not in_code_fence:
            stripped.append(line)
    return "\n".join(stripped)


def _merged_chapter_content(
    section: Section,
    docs_by_url: dict[str, PageDocument],
) -> str:
    lines = [f"# {section.title}", ""]
    for item in section.items:
        if isinstance(item, ChapterSeparator):
            lines.append(f"**{item.label}**")
            lines.append("")
            continue

        document = docs_by_url[item.entry.canonical_url]
        lines.append(f"## {document.display_title} {{#{document.anchor}}}")
        lines.append("")
        body = _prepare_page_body_for_merge(document.content)
        if body:
            lines.append(body)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _prepare_page_body_for_merge(content: str) -> str:
    lines = content.splitlines()
    output: list[str] = []
    in_code_fence = False
    stripped_title = False
    skip_blank_after_title = False

    for line in lines:
        stripped = line.strip()
        if _is_fence_line(stripped):
            if not stripped_title and not output and not stripped:
                continue
            in_code_fence = not in_code_fence
            output.append(line)
            skip_blank_after_title = False
            continue

        if not in_code_fence and not stripped_title and not output and not stripped:
            continue

        if not in_code_fence and not stripped_title and re.match(r"^#\s+", line):
            stripped_title = True
            skip_blank_after_title = True
            continue

        if skip_blank_after_title and not in_code_fence and not stripped:
            continue
        skip_blank_after_title = False

        if not in_code_fence:
            line = _demote_heading_line(line)

        output.append(line)

    return "\n".join(output).strip()


def _demote_heading_line(line: str) -> str:
    match = re.match(r"^(#{1,5})(\s+.*)$", line)
    if match is None:
        return line
    level = min(6, len(match.group(1)) + 1)
    return f'{"#" * level}{match.group(2)}'


def _is_fence_line(line: str) -> bool:
    return bool(re.match(r"^(?:```|~~~)", line))


def _quarto_config(title: str, author: str, chapters: list[str]) -> str:
    chapter_lines = "\n".join(f"    - {chapter}" for chapter in chapters)
    return (
        "project:\n"
        "  type: book\n"
        "  output-dir: _book\n"
        "\n"
        "lang: en\n"
        "\n"
        "book:\n"
        f'  title: "{_escape_yaml(title)}"\n'
        f'  author: "{_escape_yaml(author)}"\n'
        "  chapters:\n"
        f"{chapter_lines}\n"
        "\n"
        "format:\n"
        "  epub:\n"
        "    code-overflow: wrap\n"
        "    include-in-header: epub-overrides.html\n"
        "    toc: true\n"
        "    toc-depth: 2\n"
        "    epub-chapter-level: 1\n"
        "    html-math-method: mathjax\n"
    )


def _epub_css() -> str:
    return (
        "table {\n"
        "  display: table;\n"
        "  width: 100%;\n"
        "  max-width: 100%;\n"
        "  margin: 1em 0;\n"
        "  border-collapse: collapse;\n"
        "  overflow-x: visible;\n"
        "  table-layout: auto;\n"
        "}\n"
        "\n"
        "table col {\n"
        "  width: auto !important;\n"
        "}\n"
        "\n"
        "th, td {\n"
        "  padding: 0.25em 0.5em 0.25em 0.5em;\n"
        "  vertical-align: top;\n"
        "  text-align: left;\n"
        "  border-bottom: 1px solid #d6d6d6;\n"
        "}\n"
        "\n"
        "thead th {\n"
        "  border-top: 1px solid #8f8f8f;\n"
        "  border-bottom: 1px solid #8f8f8f;\n"
        "}\n"
        "\n"
        "td code,\n"
        "th code {\n"
        "  white-space: pre-wrap;\n"
        "  overflow-wrap: anywhere;\n"
        "}\n"
    )


def _epub_header_include() -> str:
    return f"<style>{_epub_css()}</style>\n"


def _escape_yaml(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _slug_from_section_key(key: str) -> str:
    return key or "core-docs"
