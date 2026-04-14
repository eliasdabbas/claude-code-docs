"""Navigation-driven ordering for the merged Claude docs book."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape

from .catalog import OVERVIEW_URL, canonicalize_doc_url, relative_doc_path, sanitize_token, split_doc_target
from .fetcher import CachedFetcher, FetchError
from .models import CatalogEntry, ChapterPage, ChapterSeparator, Section


TOP_LEVEL_TABS = [
    "Getting started",
    "Build with Claude Code",
    "Deployment",
    "Administration",
    "Configuration",
    "Reference",
    "Agent SDK",
    "What's New",
    "Resources",
]

TOP_LEVEL_FALLBACK_URLS = {
    "Getting started": canonicalize_doc_url("/docs/en/overview"),
    "Build with Claude Code": canonicalize_doc_url("/docs/en/sub-agents"),
    "Deployment": canonicalize_doc_url("/docs/en/third-party-integrations"),
    "Administration": canonicalize_doc_url("/docs/en/setup"),
    "Configuration": canonicalize_doc_url("/docs/en/settings"),
    "Reference": canonicalize_doc_url("/docs/en/cli-reference"),
    "Agent SDK": canonicalize_doc_url("/docs/en/agent-sdk/overview"),
    "What's New": canonicalize_doc_url("/docs/en/whats-new"),
    "Resources": canonicalize_doc_url("/docs/en/legal-and-compliance"),
}

ROOT_FALLBACK_KEYWORDS = {
    "Getting started": (
        "desktop",
        "web",
        "github",
        "gitlab",
        "code-review",
        "ultraplan",
    ),
    "What's New": ("whats-new",),
}

NAV_TAB_RE = re.compile(
    r'<a[^>]*nav-tabs-item[^>]*href="(?P<href>[^"]+)"[^>]*>(?P<label>[^<]+)',
    re.S,
)
SIDEBAR_GROUP_RE = re.compile(
    r'<div class="sidebar-group-header.*?<h5[^>]*>(?P<label>.*?)</h5>\s*</div>\s*'
    r'<ul id="sidebar-group" class="sidebar-group[^"]*"[^>]*>(?P<body>.*?)</ul>',
    re.S,
)
SIDEBAR_ITEM_RE = re.compile(
    r'<li[^>]*data-title="(?P<title>[^"]+)"[^>]*>.*?'
    r'<a[^>]*href="(?P<href>[^"]+)"',
    re.S,
)
TAG_RE = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class SidebarPage:
    """A page discovered from a left-sidebar navigation list."""

    canonical_url: str
    title: str


@dataclass(frozen=True)
class SidebarGroup:
    """A sidebar group label together with its ordered linked pages."""

    label: str
    pages: list[SidebarPage]


def build_sections(entries: list[CatalogEntry], fetcher: CachedFetcher) -> list[Section]:
    """Build the 9 merged top-level chapters from docs navigation."""

    catalog_by_url = {entry.canonical_url: entry for entry in entries}
    top_nav_urls = _extract_top_nav_urls(_safe_fetch_text(fetcher, OVERVIEW_URL), OVERVIEW_URL)
    sections: list[Section] = []
    seen_urls: set[str] = set()

    for title in TOP_LEVEL_TABS:
        landing_url = top_nav_urls.get(title, TOP_LEVEL_FALLBACK_URLS[title])
        sidebar_groups = _extract_sidebar_groups(
            html_text=_safe_fetch_text(fetcher, landing_url),
            source_url=landing_url,
            catalog_by_url=catalog_by_url,
        )
        section = Section(
            key=sanitize_token(title),
            title=title,
            landing_url=landing_url,
        )
        local_seen: set[str] = set()

        for group in sidebar_groups:
            group_pages: list[ChapterPage] = []
            for page in group.pages:
                entry = catalog_by_url.get(page.canonical_url)
                if entry is None:
                    continue
                if entry.canonical_url in seen_urls or entry.canonical_url in local_seen:
                    continue
                group_pages.append(
                    ChapterPage(
                        entry=entry,
                        display_title=page.title,
                        anchor=entry.slug,
                        in_navigation=True,
                    )
                )
                local_seen.add(entry.canonical_url)
                seen_urls.add(entry.canonical_url)

            if not group_pages:
                continue
            if _should_keep_separator(group.label, title):
                section.items.append(ChapterSeparator(group.label))
            section.items.extend(group_pages)

        landing_entry = catalog_by_url.get(landing_url)
        if (
            landing_entry is not None
            and landing_entry.canonical_url not in seen_urls
            and landing_entry.canonical_url not in local_seen
        ):
            section.items.insert(
                0,
                ChapterPage(
                    entry=landing_entry,
                    display_title=landing_entry.title,
                    anchor=landing_entry.slug,
                    in_navigation=True,
                ),
            )
            local_seen.add(landing_entry.canonical_url)
            seen_urls.add(landing_entry.canonical_url)

        sections.append(section)

    _append_missing_catalog_pages(sections, entries, seen_urls)
    return sections


def _append_missing_catalog_pages(
    sections: list[Section],
    entries: list[CatalogEntry],
    seen_urls: set[str],
) -> None:
    section_by_title = {section.title: section for section in sections}

    for entry in entries:
        if entry.canonical_url in seen_urls:
            continue
        section = _choose_fallback_section(entry, sections, section_by_title)
        section.items.append(
            ChapterPage(
                entry=entry,
                display_title=entry.title,
                anchor=entry.slug,
                in_navigation=False,
            )
        )
        seen_urls.add(entry.canonical_url)


def _choose_fallback_section(
    entry: CatalogEntry,
    sections: list[Section],
    section_by_title: dict[str, Section],
) -> Section:
    same_family = _match_same_path_family(entry, sections)
    if same_family is not None:
        return same_family

    closest_prefix = _match_closest_reviewed_prefix(entry, sections)
    if closest_prefix is not None:
        return closest_prefix

    keyword_match = _match_root_keywords(entry, section_by_title)
    if keyword_match is not None:
        return keyword_match

    return section_by_title["Resources"]


def _match_same_path_family(entry: CatalogEntry, sections: list[Section]) -> Section | None:
    if not entry.group_key:
        return None

    for section in sections:
        landing_family = _top_level_path_family(relative_doc_path(section.landing_url))
        if landing_family == entry.group_key:
            return section
        for page in section.pages:
            if page.entry.group_key == entry.group_key:
                return section
    return None


def _match_closest_reviewed_prefix(entry: CatalogEntry, sections: list[Section]) -> Section | None:
    best_section: Section | None = None
    best_score = 0

    for section in sections:
        candidate_paths = [relative_doc_path(section.landing_url)]
        candidate_paths.extend(
            page.entry.relative_path for page in section.pages if page.in_navigation
        )
        for candidate in candidate_paths:
            score = _common_path_prefix_score(entry.relative_path, candidate)
            if score > best_score:
                best_score = score
                best_section = section

    return best_section if best_score > 0 else None


def _match_root_keywords(
    entry: CatalogEntry,
    section_by_title: dict[str, Section],
) -> Section | None:
    relative = entry.relative_path.lower()
    for section_title, keywords in ROOT_FALLBACK_KEYWORDS.items():
        if any(keyword in relative for keyword in keywords):
            return section_by_title[section_title]
    return None


def _common_path_prefix_score(left: str, right: str) -> int:
    left_parts = [part for part in left.split("/") if part]
    right_parts = [part for part in right.split("/") if part]
    score = 0
    for left_part, right_part in zip(left_parts, right_parts):
        if left_part != right_part:
            break
        score += 1
    return score


def _top_level_path_family(relative_path: str) -> str:
    return relative_path.split("/", 1)[0] if "/" in relative_path else ""


def _should_keep_separator(label: str, section_title: str) -> bool:
    return _normalize_label(label).lower() != _normalize_label(section_title).lower()


def _safe_fetch_text(fetcher: CachedFetcher, url: str) -> str:
    try:
        return fetcher.get_text(url)
    except FetchError:
        return ""


def _extract_top_nav_urls(html_text: str, source_url: str) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for match in NAV_TAB_RE.finditer(html_text):
        label = _normalize_label(match.group("label"))
        if label not in TOP_LEVEL_TABS or label in resolved:
            continue
        target = split_doc_target(match.group("href"), source_url)
        if target is None:
            continue
        canonical_url, _fragment = target
        resolved[label] = canonical_url
    return resolved


def _extract_sidebar_groups(
    html_text: str,
    source_url: str,
    catalog_by_url: dict[str, CatalogEntry],
) -> list[SidebarGroup]:
    groups: list[SidebarGroup] = []

    for group_match in SIDEBAR_GROUP_RE.finditer(html_text):
        label = _normalize_label(group_match.group("label"))
        pages: list[SidebarPage] = []
        seen_in_group: set[str] = set()
        for item_match in SIDEBAR_ITEM_RE.finditer(group_match.group("body")):
            target = split_doc_target(item_match.group("href"), source_url)
            if target is None:
                continue
            canonical_url, _fragment = target
            if canonical_url not in catalog_by_url or canonical_url in seen_in_group:
                continue
            seen_in_group.add(canonical_url)
            pages.append(
                SidebarPage(
                    canonical_url=canonical_url,
                    title=_normalize_label(item_match.group("title")),
                )
            )
        groups.append(SidebarGroup(label=label, pages=pages))

    return groups


def _normalize_label(value: str) -> str:
    unescaped = unescape(value)
    stripped = TAG_RE.sub("", unescaped)
    return " ".join(stripped.split())
