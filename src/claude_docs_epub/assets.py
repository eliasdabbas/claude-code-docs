"""Image localization for Quarto EPUB packaging."""

from __future__ import annotations

import re
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from .catalog import absolutize_reference_url, filename_from_url
from .fetcher import CachedFetcher, FetchError
from .models import LocalAsset


MARKDOWN_IMAGE_RE = re.compile(
    r"!\[(?P<alt>[^\]]*)\]\((?P<target>[^)\s]+)(?P<trailing>[^)]*)\)"
)
HTML_IMAGE_RE = re.compile(r"^<img\b(?P<attrs>[^>]*)/?>\s*$", re.MULTILINE)


class AssetManager:
    """Download and localize image assets for Quarto packaging."""

    def __init__(self, assets_dir: Path, fetcher: CachedFetcher) -> None:
        self.assets_dir = assets_dir
        self.fetcher = fetcher
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self._registry: dict[str, Path] = {}

    def localize(self, text: str, source_url: str) -> tuple[str, list[str]]:
        """Rewrite image references to downloaded local assets."""

        warnings: list[str] = []

        def replace_markdown(match: re.Match[str]) -> str:
            target = match.group("target")
            resolved = absolutize_reference_url(target, source_url)
            if not resolved.startswith(("http://", "https://")):
                return match.group(0)
            try:
                relative_path = self._ensure_asset(resolved).relative_path.as_posix()
            except FetchError as exc:
                alt = match.group("alt") or resolved
                warnings.append(str(exc))
                return f"*Image unavailable: {alt}*"
            return f"![{match.group('alt')}]({relative_path}{match.group('trailing')})"

        text = MARKDOWN_IMAGE_RE.sub(replace_markdown, text)

        def replace_html(match: re.Match[str]) -> str:
            attrs = match.group("attrs")
            src = _extract_html_attribute(attrs, "src")
            alt = _extract_html_attribute(attrs, "alt") or ""
            if not src:
                return match.group(0)
            resolved = absolutize_reference_url(src, source_url)
            if not resolved.startswith(("http://", "https://")):
                return match.group(0)
            try:
                relative_path = self._ensure_asset(resolved).relative_path.as_posix()
            except FetchError as exc:
                warnings.append(str(exc))
                return f"*Image unavailable: {alt or resolved}*"
            return f"![{alt}]({relative_path})"

        return HTML_IMAGE_RE.sub(replace_html, text), warnings

    def _ensure_asset(self, url: str) -> LocalAsset:
        if url in self._registry:
            return LocalAsset(source_url=url, relative_path=self._registry[url])

        raw_name = filename_from_url(url) or "asset"
        suffix = Path(raw_name).suffix or ".bin"
        stem = _sanitize_filename(Path(raw_name).stem) or "asset"
        hashed_name = f"{sha256(url.encode('utf-8')).hexdigest()[:12]}-{stem}{suffix}"
        target_path = self.assets_dir / hashed_name
        if not target_path.exists():
            target_path.write_bytes(self.fetcher.get_bytes(url))
        relative_path = Path("assets") / hashed_name
        self._registry[url] = relative_path
        return LocalAsset(source_url=url, relative_path=relative_path)


def _sanitize_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-")


def _extract_html_attribute(attrs: str, attribute: str) -> str | None:
    double_match = re.search(rf'{attribute}="([^"]*)"', attrs)
    if double_match:
        return double_match.group(1)
    single_match = re.search(rf"{attribute}='([^']*)'", attrs)
    if single_match:
        return single_match.group(1)
    return None
