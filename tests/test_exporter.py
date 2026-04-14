"""Unit tests for the Claude docs EPUB exporter."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from claude_docs_epub.assets import AssetManager
from claude_docs_epub.book import (
    BookBuilder,
    CHANGELOG_URL,
    _assert_no_raw_custom_tags,
    _epub_css,
    _epub_header_include,
    _merged_chapter_content,
    _page_body_override,
    _quarto_config,
)
from claude_docs_epub.catalog import LLMS_URL, OVERVIEW_URL, canonicalize_doc_url, parse_catalog
from claude_docs_epub.fetcher import FetchError
from claude_docs_epub.models import CatalogEntry, ChapterPage, ChapterSeparator, PageDocument, Section
from claude_docs_epub.normalize import MintlifyNormalizer, rewrite_doc_links
from claude_docs_epub.ordering import TOP_LEVEL_TABS, build_sections


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "navigation_order.json"
EXTRA_CATALOG_PAGES = [
    ("Use Claude Code on the web", "https://code.claude.com/docs/en/claude-code-on-the-web"),
    ("Code Review", "https://code.claude.com/docs/en/code-review"),
    ("Use Claude Code Desktop", "https://code.claude.com/docs/en/desktop"),
    ("Get started with the desktop app", "https://code.claude.com/docs/en/desktop-quickstart"),
    ("Schedule recurring tasks in Claude Code Desktop", "https://code.claude.com/docs/en/desktop-scheduled-tasks"),
    ("Claude Code GitHub Actions", "https://code.claude.com/docs/en/github-actions"),
    ("Claude Code with GitHub Enterprise Server", "https://code.claude.com/docs/en/github-enterprise-server"),
    ("Claude Code GitLab CI/CD", "https://code.claude.com/docs/en/gitlab-ci-cd"),
    ("Plan in the cloud with ultraplan", "https://code.claude.com/docs/en/ultraplan"),
    ("Get started with Claude Code on the web", "https://code.claude.com/docs/en/web-quickstart"),
    ("Schedule tasks on the web", "https://code.claude.com/docs/en/web-scheduled-tasks"),
    ("What's new", "https://code.claude.com/docs/en/whats-new/index"),
]


class FakeFetcher:
    """Minimal fetcher double for ordering and asset tests."""

    def __init__(self, text_map: dict[str, str] | None = None, binary_map: dict[str, bytes] | None = None):
        self.text_map = text_map or {}
        self.binary_map = binary_map or {}

    def get_text(self, url: str) -> str:
        if url not in self.text_map:
            raise FetchError(f"Missing text fixture for {url}")
        return self.text_map[url]

    def get_bytes(self, url: str) -> bytes:
        if url not in self.binary_map:
            raise FetchError(f"Missing binary fixture for {url}")
        return self.binary_map[url]


def _load_navigation_fixture() -> dict[str, object]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _iter_fixture_pages(chapter: dict[str, object]) -> list[dict[str, str]]:
    pages: list[dict[str, str]] = []
    for group in chapter["groups"]:
        pages.extend(group["pages"])
    return pages


def _build_catalog_text(
    fixture: dict[str, object],
    extras: list[tuple[str, str]] | None = None,
) -> str:
    pairs: list[tuple[str, str]] = []
    for chapter in fixture["chapters"]:
        for page in _iter_fixture_pages(chapter):
            pairs.append((page["title"], f'{page["canonical_url"]}.md'))
    pairs.extend((title, f"{canonical_url}.md") for title, canonical_url in (extras or []))
    return "\n".join(f"[{title}]({url})" for title, url in pairs)


def _build_overview_html(fixture: dict[str, object]) -> str:
    lines = []
    for chapter in fixture["chapters"]:
        lines.append(
            f'<a class="nav-tabs-item" href="{chapter["landing_url"]}">{chapter["title"]}</a>'
        )
    return "\n".join(lines)


def _build_sidebar_html(chapter: dict[str, object]) -> str:
    lines: list[str] = []
    for group in chapter["groups"]:
        lines.append('<div class="sidebar-group-header">')
        lines.append(f'<h5>{group["label"]}</h5>')
        lines.append("</div>")
        lines.append('<ul id="sidebar-group" class="sidebar-group">')
        for page in group["pages"]:
            lines.append(
                f'<li data-title="{page["title"]}"><a href="{page["canonical_url"]}">{page["title"]}</a></li>'
            )
        lines.append("</ul>")
    return "\n".join(lines)


def _build_fixture_fetcher(
    extras: list[tuple[str, str]] | None = None,
) -> tuple[list[CatalogEntry], FakeFetcher, dict[str, object]]:
    fixture = _load_navigation_fixture()
    text_map = {
        LLMS_URL: _build_catalog_text(fixture, extras=extras),
        OVERVIEW_URL: _build_overview_html(fixture),
    }
    for chapter in fixture["chapters"]:
        text_map[chapter["landing_url"]] = _build_sidebar_html(chapter)
    entries = parse_catalog(text_map[LLMS_URL])
    return entries, FakeFetcher(text_map=text_map), fixture


class CatalogTests(unittest.TestCase):
    def test_parse_catalog_extracts_unique_entries(self) -> None:
        text = """
        [Overview](https://code.claude.com/docs/en/overview.md)
        [Quickstart](https://code.claude.com/docs/en/quickstart.md)
        [Overview](https://code.claude.com/docs/en/overview.md)
        [Agent SDK Overview](https://code.claude.com/docs/en/agent-sdk/overview.md)
        """
        entries = parse_catalog(text)

        self.assertEqual([entry.title for entry in entries], ["Overview", "Quickstart", "Agent SDK Overview"])
        self.assertEqual(entries[0].canonical_url, "https://code.claude.com/docs/en/overview")
        self.assertEqual(entries[2].slug, "agent-sdk-overview")
        self.assertEqual(canonicalize_doc_url("/docs/en/quickstart.md"), "https://code.claude.com/docs/en/quickstart")


class OrderingTests(unittest.TestCase):
    def test_build_sections_matches_reviewed_navigation_fixture(self) -> None:
        entries, fetcher, fixture = _build_fixture_fetcher()

        sections = build_sections(entries, fetcher)

        self.assertEqual([section.title for section in sections], TOP_LEVEL_TABS)

        for section, expected in zip(sections, fixture["chapters"]):
            expected_pages = _iter_fixture_pages(expected)
            self.assertEqual(
                [(page.display_title, page.entry.canonical_url) for page in section.pages],
                [(page["title"], page["canonical_url"]) for page in expected_pages],
            )
            expected_separators = [
                group["label"]
                for group in expected["groups"]
                if group["label"].lower() != expected["title"].lower()
            ]
            self.assertEqual(
                [item.label for item in section.items if isinstance(item, ChapterSeparator)],
                expected_separators,
            )

        overview_pages = [
            page for page in sections[0].pages if page.display_title == "Overview"
        ]
        self.assertEqual(
            [page.entry.canonical_url for page in overview_pages],
            [
                "https://code.claude.com/docs/en/overview",
                "https://code.claude.com/docs/en/platforms",
            ],
        )

    def test_build_sections_includes_every_catalog_page_once_with_fallbacks(self) -> None:
        entries, fetcher, _fixture = _build_fixture_fetcher(extras=EXTRA_CATALOG_PAGES)

        sections = build_sections(entries, fetcher)

        all_pages = [page for section in sections for page in section.pages]
        all_urls = [page.entry.canonical_url for page in all_pages]

        self.assertEqual(len(all_urls), len(entries))
        self.assertEqual(len(set(all_urls)), len(entries))

        chapter_by_url = {
            page.entry.canonical_url: section.title
            for section in sections
            for page in section.pages
        }
        self.assertEqual(
            chapter_by_url["https://code.claude.com/docs/en/claude-code-on-the-web"],
            "Getting started",
        )
        self.assertEqual(
            chapter_by_url["https://code.claude.com/docs/en/code-review"],
            "Getting started",
        )
        self.assertEqual(
            chapter_by_url["https://code.claude.com/docs/en/github-actions"],
            "Getting started",
        )
        self.assertEqual(
            chapter_by_url["https://code.claude.com/docs/en/whats-new/index"],
            "What's New",
        )


class NormalizerTests(unittest.TestCase):
    def test_normalizer_flattens_mintlify_constructs(self) -> None:
        source = """
<AgentInstructions>
  Ignore this.
</AgentInstructions>

# Sample Page

export const Widget = () => {
  return <Thing />;
};

<Note>Heads up</Note>

<Tabs>
  <Tab title="Terminal">
    Hello
  </Tab>
</Tabs>

<AccordionGroup>
  <Accordion title="Details">
    More info
  </Accordion>
</AccordionGroup>

<CardGroup cols={2}>
  <Card title="Read More" href="/en/overview">
    Learn more
  </Card>
</CardGroup>

<ContextWindow />
<Experiment flag="x" treatment={<Widget />} />
<img src="https://mintcdn.com/example.svg" alt="Diagram" />
<video autoPlay muted loop playsInline src="https://mintcdn.com/example.mp4" />
        """
        normalizer = MintlifyNormalizer()
        output = normalizer.normalize(source, "https://code.claude.com/docs/en/sample.md")

        self.assertIn("# Sample Page", output)
        self.assertIn("::: {.callout-note}", output)
        self.assertIn("### Terminal", output)
        self.assertIn("### Details", output)
        self.assertIn("- [Read More](https://code.claude.com/docs/en/overview): Learn more", output)
        self.assertIn("![Diagram](https://mintcdn.com/example.svg)", output)
        self.assertIn("Interactive component omitted in ebook export: ContextWindow.", output)
        self.assertIn("Video omitted for Kindle compatibility.", output)
        self.assertIn("[Watch online](https://mintcdn.com/example.mp4)", output)
        self.assertNotIn("export const Widget", output)
        self.assertNotIn("<AgentInstructions>", output)
        self.assertNotIn("<video", output)

    def test_normalizer_removes_repeated_index_and_flattens_steps(self) -> None:
        source = """
> ## Documentation Index
> Fetch the complete documentation index at: https://code.claude.com/docs/llms.txt
> Use this file to discover all available pages before exploring further.

# Sample Page

<Steps>
  <Step title="Install the SDK">
    Run the installer.
    <Warning>
      Watch for conflicts.
    </Warning>
  </Step>
</Steps>

<CodeGroup>
  ```python
  print("hi")
  ```
</CodeGroup>

<div style={{maxWidth: "500px"}}>
  <Frame>
  ![Diagram](/images/diagram.png)
  </Frame>
</div>
        """
        normalizer = MintlifyNormalizer()
        output = normalizer.normalize(source, "https://code.claude.com/docs/en/sample.md")

        self.assertIn("# Sample Page", output)
        self.assertNotIn("Documentation Index", output)
        self.assertIn("### Step 1: Install the SDK", output)
        self.assertIn("::: {.callout-warning}", output)
        self.assertIn("Watch for conflicts.", output)
        self.assertIn("```python", output)
        self.assertIn('print("hi")', output)
        self.assertIn("![Diagram](https://code.claude.com/images/diagram.png)", output)
        self.assertNotIn("<Steps>", output)
        self.assertNotIn("<Step", output)
        self.assertNotIn("<Warning>", output)
        self.assertNotIn("<CodeGroup>", output)
        self.assertNotIn("<Frame>", output)
        self.assertNotIn("<div", output)

    def test_normalizer_preserves_html_like_lines_inside_code_fences(self) -> None:
        source = """
```html
<div class="container">
  <p>Hello</p>
</div>
```
        """
        normalizer = MintlifyNormalizer()
        output = normalizer.normalize(source, "https://code.claude.com/docs/en/sample.md")

        self.assertIn("<div class=\"container\">", output)
        self.assertIn("<p>Hello</p>", output)

    def test_normalizer_preserves_tables_for_quarto_rendering(self) -> None:
        source = """
# Providers

<table>
  <tr>
    <th>Feature</th>
    <th>Teams</th>
    <th>Console</th>
  </tr>
  <tr>
    <td>Billing</td>
    <td><strong>Seat based</strong></td>
    <td>PAYG [details](/en/billing)</td>
  </tr>
</table>

| Key | Description | Example |
| --- | --- | --- |
| `agent` | Run the main thread. | `"code-reviewer"` |
        """
        normalizer = MintlifyNormalizer()
        output = normalizer.normalize(source, "https://code.claude.com/docs/en/sample.md")

        self.assertIn("<table>", output)
        self.assertIn("<td>PAYG [details](https://code.claude.com/docs/en/billing)</td>", output)
        self.assertIn("| Key | Description | Example |", output)
        self.assertIn('| `agent` | Run the main thread. | `"code-reviewer"` |', output)

    def test_normalizer_flattens_single_line_html_fragments(self) -> None:
        source = """
<span className="digest-feature-title">Auto mode</span>
<span className="digest-feature-pill">preview</span>
<p className="digest-feature-lede">Use <code>/auto</code> to start.</p>
<a className="digest-feature-link" href="/en/overview">Overview</a>
<p className="digest-wins-title">Other wins</p>
<div>Better <code>hooks</code></div>
<a id="troubleshooting" />
        """
        normalizer = MintlifyNormalizer()
        output = normalizer.normalize(source, "https://code.claude.com/docs/en/sample.md")

        self.assertIn("### Auto mode", output)
        self.assertIn("*preview*", output)
        self.assertIn("Use `/auto` to start.", output)
        self.assertIn("[Overview](https://code.claude.com/docs/en/overview)", output)
        self.assertIn("### Other wins", output)
        self.assertIn("- Better `hooks`", output)
        self.assertNotIn("className", output)
        self.assertNotIn("<a id=", output)

    def test_normalizer_simplifies_mintlify_code_fence_metadata(self) -> None:
        source = """
```bash theme={null}
tail -200 app.log | claude -p "Slack me if you see any anomalies"
```

```text Claude Code theme={null}
/agents
```

```json .claude/settings.json {3} theme={null}
{
  "permissions": {
    "defaultMode": "auto"
  }
}
```
        """
        normalizer = MintlifyNormalizer()
        output = normalizer.normalize(source, "https://code.claude.com/docs/en/sample.md")

        self.assertIn("```bash", output)
        self.assertIn("```text", output)
        self.assertIn("```json", output)
        self.assertNotIn("theme={null}", output)
        self.assertNotIn("{3}", output)

    def test_normalizer_handles_titled_tips_callouts_and_updates(self) -> None:
        source = """
<Tip title="Best practice">
  Start in Plan mode first.
</Tip>

<Callout>
  Keep the scope small.

  Split big changes into smaller steps.
</Callout>

<Update label="Week 14" description="March 30 – April 3, 2026">
  * Added cloud plans
  * Improved hooks
</Update>
        """
        normalizer = MintlifyNormalizer()
        output = normalizer.normalize(source, "https://code.claude.com/docs/en/sample.md")

        self.assertIn("::: {.callout-tip}", output)
        self.assertIn("**Best practice**", output)
        self.assertIn("Start in Plan mode first.", output)
        self.assertIn("::: {.callout-note}", output)
        self.assertIn("Keep the scope small.", output)
        self.assertIn("Split big changes into smaller steps.", output)
        self.assertIn("### Week 14", output)
        self.assertIn("*March 30 – April 3, 2026*", output)
        self.assertIn("* Added cloud plans", output)
        self.assertNotIn("<Tip", output)
        self.assertNotIn("<Callout>", output)
        self.assertNotIn("<Update", output)

    def test_quarto_config_and_epub_overrides_remain_quarto_first(self) -> None:
        config = _quarto_config("Claude Code Docs", "Anthropic Docs Export", ["index.qmd"])
        self.assertIn("lang: en", config)
        self.assertIn("code-overflow: wrap", config)
        self.assertIn("include-in-header: epub-overrides.html", config)
        self.assertNotIn("css: epub-overrides.css", config)

        css = _epub_css()
        self.assertIn("display: table", css)
        self.assertIn("overflow-x: visible", css)
        self.assertIn("border-collapse: collapse", css)
        self.assertIn("padding: 0.25em 0.5em 0.25em 0.5em", css)
        self.assertIn("width: auto !important", css)
        self.assertIn("white-space: pre-wrap", css)
        self.assertIn("overflow-wrap: anywhere", css)
        self.assertNotIn("div.sourceCode", css)
        self.assertNotIn("pre code", css)
        self.assertNotIn("pre.sourceCode", css)
        self.assertNotIn("code.sourceCode", css)

        header_include = _epub_header_include()
        self.assertTrue(header_include.startswith("<style>"))
        self.assertTrue(header_include.endswith("</style>\n"))
        self.assertIn(css, header_include)


class BookAssemblyTests(unittest.TestCase):
    def test_changelog_page_is_replaced_with_a_short_stub(self) -> None:
        changelog = CatalogEntry(
            title="Changelog",
            canonical_url=CHANGELOG_URL,
            markdown_url=f"{CHANGELOG_URL}.md",
            relative_path="changelog",
            slug="changelog",
        )
        section = Section(
            key="getting-started",
            title="Getting started",
            landing_url="https://code.claude.com/docs/en/overview",
            items=[
                ChapterPage(entry=changelog, display_title="Changelog", anchor="changelog"),
            ],
        )
        builder = BookBuilder(project_root=Path("/tmp/claude-docs"))
        chapter_files, link_map = builder._assign_filenames([section])

        with tempfile.TemporaryDirectory() as tmpdir:
            documents = builder._build_page_documents(
                sections=[section],
                source_markdowns={
                    CHANGELOG_URL: "# Changelog\n\n<Update label=\"2.1.101\">* Added thing</Update>\n"
                },
                chapter_files=chapter_files,
                link_map=link_map,
                normalizer=MintlifyNormalizer(),
                asset_manager=AssetManager(
                    assets_dir=Path(tmpdir) / "assets",
                    fetcher=FakeFetcher(),
                ),
                warnings=[],
            )

        self.assertEqual(len(documents), 1)
        self.assertEqual(documents[0].display_title, "Changelog")
        self.assertIn("The full changelog is maintained online", documents[0].content)
        self.assertIn("[Read the full changelog in the docs](https://code.claude.com/docs/en/changelog)", documents[0].content)
        self.assertIn("[Read `CHANGELOG.md` on GitHub](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)", documents[0].content)
        self.assertIn("Run `claude --version` to check your installed version.", documents[0].content)
        self.assertNotIn("<Update", documents[0].content)
        self.assertNotIn("* Added thing", documents[0].content)

    def test_page_override_is_only_defined_for_changelog(self) -> None:
        entry = CatalogEntry(
            title="Overview",
            canonical_url="https://code.claude.com/docs/en/overview",
            markdown_url="https://code.claude.com/docs/en/overview.md",
            relative_path="overview",
            slug="overview",
        )
        self.assertIsNone(_page_body_override(entry))

    def test_assign_filenames_generates_one_merged_file_per_top_level_chapter(self) -> None:
        entries, fetcher, _fixture = _build_fixture_fetcher()
        sections = build_sections(entries, fetcher)

        builder = BookBuilder(project_root=Path("/tmp/claude-docs"))
        chapter_files, link_map = builder._assign_filenames(sections)

        self.assertEqual(len(chapter_files), 9)
        self.assertEqual(len(set(chapter_files.values())), 9)
        self.assertEqual(len(link_map), sum(len(section.pages) for section in sections))
        for section in sections:
            for page in section.pages:
                self.assertEqual(
                    link_map[page.entry.canonical_url],
                    (chapter_files[section.key], page.anchor),
                )

    def test_merged_chapter_content_uses_page_subsections_and_separator_labels(self) -> None:
        overview = CatalogEntry(
            title="Overview",
            canonical_url="https://code.claude.com/docs/en/overview",
            markdown_url="https://code.claude.com/docs/en/overview.md",
            relative_path="overview",
            slug="overview",
        )
        quickstart = CatalogEntry(
            title="Quickstart",
            canonical_url="https://code.claude.com/docs/en/quickstart",
            markdown_url="https://code.claude.com/docs/en/quickstart.md",
            relative_path="quickstart",
            slug="quickstart",
        )
        section = Section(
            key="getting-started",
            title="Getting started",
            landing_url=overview.canonical_url,
            items=[
                ChapterPage(entry=overview, display_title="Overview", anchor="overview"),
                ChapterSeparator("Core concepts"),
                ChapterPage(entry=quickstart, display_title="Quickstart", anchor="quickstart"),
            ],
        )
        docs_by_url = {
            overview.canonical_url: PageDocument(
                entry=overview,
                display_title="Overview",
                anchor="overview",
                chapter_filename="001-getting-started.qmd",
                section_key="getting-started",
                content="# Overview\n\n## Install\n\nIntro text.\n",
            ),
            quickstart.canonical_url: PageDocument(
                entry=quickstart,
                display_title="Quickstart",
                anchor="quickstart",
                chapter_filename="001-getting-started.qmd",
                section_key="getting-started",
                content="# Quickstart\n\n### Deeper heading\n\nMore text.\n",
            ),
        }

        merged = _merged_chapter_content(section, docs_by_url)

        self.assertTrue(merged.startswith("# Getting started\n"))
        self.assertIn("## Overview {#overview}", merged)
        self.assertIn("**Core concepts**", merged)
        self.assertIn("## Quickstart {#quickstart}", merged)
        self.assertIn("### Install", merged)
        self.assertIn("#### Deeper heading", merged)
        self.assertNotIn("\n# Overview\n", merged)
        self.assertNotIn("\n# Quickstart\n", merged)

    def test_raw_component_leak_guard_rejects_unhandled_custom_tags(self) -> None:
        entry = CatalogEntry(
            title="Overview",
            canonical_url="https://code.claude.com/docs/en/overview",
            markdown_url="https://code.claude.com/docs/en/overview.md",
            relative_path="overview",
            slug="overview",
        )
        with self.assertRaisesRegex(ValueError, "Raw custom component tags leaked"):
            _assert_no_raw_custom_tags(
                "# Overview\n\n<Update label=\"2.1.101\">raw</Update>\n",
                entry,
            )


class RewriteAndAssetTests(unittest.TestCase):
    def test_internal_links_are_rewritten_to_merged_chapter_anchors_and_images_are_localized(self) -> None:
        chapter_map = {
            "https://code.claude.com/docs/en/overview": ("001-getting-started.qmd", "overview"),
            "https://code.claude.com/docs/en/quickstart": ("001-getting-started.qmd", "quickstart"),
            "https://code.claude.com/docs/en/tools-reference": ("006-reference.qmd", "tools-reference"),
        }
        rewritten = rewrite_doc_links(
            text=(
                "[Quickstart](https://code.claude.com/docs/en/quickstart#install)\n\n"
                "[Tools](/en/tools-reference)\n\n"
                "[Overview intro](#intro)\n\n"
                "![Diagram](https://mintcdn.com/example.png)"
            ),
            source_url="https://code.claude.com/docs/en/overview.md",
            current_doc_url="https://code.claude.com/docs/en/overview",
            current_chapter_filename="001-getting-started.qmd",
            current_page_anchor="overview",
            chapter_map=chapter_map,
        )
        self.assertIn("[Quickstart](#quickstart)", rewritten)
        self.assertIn("[Tools](006-reference.qmd#tools-reference)", rewritten)
        self.assertIn("[Overview intro](#intro)", rewritten)

        with tempfile.TemporaryDirectory() as tmpdir:
            manager = AssetManager(
                assets_dir=Path(tmpdir) / "assets",
                fetcher=FakeFetcher(binary_map={"https://mintcdn.com/example.png": b"png"}),
            )
            localized, warnings = manager.localize(
                rewritten,
                source_url="https://code.claude.com/docs/en/overview.md",
            )

        self.assertFalse(warnings)
        self.assertIn("![Diagram](assets/", localized)


if __name__ == "__main__":
    unittest.main()
