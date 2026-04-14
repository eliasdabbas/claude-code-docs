"""Data models for the EPUB export pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class CatalogEntry:
    """A Claude docs page discovered in the canonical catalog."""

    title: str
    canonical_url: str
    markdown_url: str
    relative_path: str
    slug: str

    @property
    def group_key(self) -> str:
        """Return the first path segment, or an empty string for root pages."""

        if "/" not in self.relative_path:
            return ""
        return self.relative_path.split("/", 1)[0]


@dataclass
class Section:
    """A generated top-level book chapter with ordered items."""

    key: str
    title: str
    landing_url: str
    items: list["ChapterSeparator | ChapterPage"] = field(default_factory=list)

    @property
    def pages(self) -> list["ChapterPage"]:
        """Return the ordered page entries for this merged chapter."""

        return [item for item in self.items if isinstance(item, ChapterPage)]


@dataclass(frozen=True)
class ChapterSeparator:
    """A visible unnumbered separator derived from a sidebar group label."""

    label: str


@dataclass(frozen=True)
class ChapterPage:
    """A docs page included inside a merged top-level chapter."""

    entry: CatalogEntry
    display_title: str
    anchor: str
    in_navigation: bool = True


@dataclass
class PageDocument:
    """A normalized page ready to write into the Quarto book project."""

    entry: CatalogEntry
    display_title: str
    anchor: str
    chapter_filename: str
    section_key: str
    content: str


@dataclass(frozen=True)
class LocalAsset:
    """A downloaded asset stored in the local Quarto build directory."""

    source_url: str
    relative_path: Path


@dataclass
class BuildResult:
    """Result of a successful book build."""

    output_path: Path
    page_count: int
    section_count: int
    warnings: list[str] = field(default_factory=list)
