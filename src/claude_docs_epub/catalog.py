"""Catalog parsing and URL helpers for Claude docs."""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .models import CatalogEntry


CLAUDE_DOCS_HOST = "https://code.claude.com"
CLAUDE_DOCS_BASE = f"{CLAUDE_DOCS_HOST}/docs"
LLMS_URL = f"{CLAUDE_DOCS_BASE}/llms.txt"
OVERVIEW_URL = f"{CLAUDE_DOCS_BASE}/en/overview"
CATALOG_LINK_RE = re.compile(
    r"\[(?P<title>[^\]]+)\]\((?P<url>https://code\.claude\.com/docs/en/[^)\s]+?\.md)\)"
)


def parse_catalog(text: str) -> list[CatalogEntry]:
    """Parse the canonical docs catalog from ``llms.txt``."""

    entries: list[CatalogEntry] = []
    seen: set[str] = set()
    for match in CATALOG_LINK_RE.finditer(text):
        markdown_url = match.group("url")
        canonical_url = canonicalize_doc_url(markdown_url)
        if canonical_url in seen:
            continue
        seen.add(canonical_url)
        relative_path = relative_doc_path(canonical_url)
        entries.append(
            CatalogEntry(
                title=unescape(match.group("title")).strip(),
                canonical_url=canonical_url,
                markdown_url=markdown_url,
                relative_path=relative_path,
                slug=slugify_path(relative_path),
            )
        )
    return entries


def canonicalize_doc_url(url: str) -> str:
    """Normalize a Claude docs URL to its canonical non-``.md`` page URL."""

    split = urlsplit(url)
    path = split.path
    if path.startswith("/en/"):
        relative = path[len("/en/") :]
    elif path.startswith("/docs/en/"):
        relative = path[len("/docs/en/") :]
    else:
        return url

    if relative.endswith(".md"):
        relative = relative[:-3]
    relative = relative.rstrip("/")
    return f"{CLAUDE_DOCS_BASE}/en/{relative}"


def relative_doc_path(canonical_url: str) -> str:
    """Return the path under ``/en/`` without a file extension."""

    split = urlsplit(canonical_url)
    path = split.path
    if path.startswith("/docs/en/"):
        return path[len("/docs/en/") :].rstrip("/")
    if path.startswith("/en/"):
        return path[len("/en/") :].rstrip("/")
    return path.strip("/")


def slugify_path(relative_path: str) -> str:
    """Convert a docs path into a filesystem-safe slug."""

    parts = [sanitize_token(part) for part in relative_path.split("/") if part]
    return "-".join(parts) or "index"


def sanitize_token(value: str) -> str:
    """Return an ASCII-ish slug token from a path fragment."""

    lowered = value.lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    return cleaned or "item"


def absolutize_reference_url(reference: str, source_url: str) -> str:
    """Resolve docs-relative references into absolute URLs."""

    if not reference:
        return reference
    if reference.startswith(("mailto:", "tel:", "data:", "javascript:")):
        return reference
    if reference.startswith("http://") or reference.startswith("https://"):
        return reference
    if reference.startswith("//"):
        return f"https:{reference}"
    if reference.startswith("/docs/"):
        return f"{CLAUDE_DOCS_HOST}{reference}"
    if reference.startswith("/en/"):
        return f"{CLAUDE_DOCS_BASE}{reference}"
    return urljoin(source_url, reference)


def split_doc_target(reference: str, source_url: str) -> tuple[str, str] | None:
    """Return the canonical docs target and fragment for a docs link."""

    absolute = absolutize_reference_url(reference, source_url)
    split = urlsplit(absolute)
    if split.netloc and split.netloc != "code.claude.com":
        return None
    if not (split.path.startswith("/docs/en/") or split.path.startswith("/en/")):
        return None
    target = canonicalize_doc_url(absolute)
    return target, split.fragment


def humanize_path_segment(segment: str) -> str:
    """Return a readable title for a path prefix."""

    mapping = {
        "sdk": "SDK",
        "api": "API",
        "cli": "CLI",
        "mcp": "MCP",
    }
    words = []
    for part in segment.split("-"):
        words.append(mapping.get(part, part.title()))
    return " ".join(words)


def default_output_stem(title: str) -> str:
    """Return a filesystem-safe file stem from a book title."""

    return sanitize_token(title).strip("-") or "claude-code-docs"


def filename_from_url(url: str) -> str:
    """Return the filename portion of a URL path."""

    path = urlsplit(url).path
    return Path(path).name
