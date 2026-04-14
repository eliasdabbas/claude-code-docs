"""HTTP fetch helpers with a simple on-disk cache."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_TIMEOUT = 30
USER_AGENT = "claude-docs-epub/0.1"


class FetchError(RuntimeError):
    """Raised when a remote resource cannot be fetched."""


@dataclass
class CachedFetcher:
    """Fetch text and bytes with a small local cache."""

    cache_dir: Path
    refresh: bool = False
    timeout: int = DEFAULT_TIMEOUT

    def __post_init__(self) -> None:
        self.text_dir = self.cache_dir / "text"
        self.binary_dir = self.cache_dir / "binary"
        self.text_dir.mkdir(parents=True, exist_ok=True)
        self.binary_dir.mkdir(parents=True, exist_ok=True)

    def get_text(self, url: str) -> str:
        """Return decoded text for ``url`` using the cache when possible."""

        cache_path = self.text_dir / f"{self._digest(url)}.txt"
        if cache_path.exists() and not self.refresh:
            return cache_path.read_text(encoding="utf-8")

        data = self._download(url)
        text = data.decode("utf-8", errors="replace")
        cache_path.write_text(text, encoding="utf-8")
        return text

    def get_bytes(self, url: str) -> bytes:
        """Return raw bytes for ``url`` using the cache when possible."""

        cache_path = self.binary_dir / f"{self._digest(url)}.bin"
        if cache_path.exists() and not self.refresh:
            return cache_path.read_bytes()

        data = self._download(url)
        cache_path.write_bytes(data)
        return data

    def _download(self, url: str) -> bytes:
        request = Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except HTTPError as exc:
            raise FetchError(f"HTTP {exc.code} while fetching {url}") from exc
        except URLError as exc:
            raise FetchError(f"Network error while fetching {url}: {exc.reason}") from exc

    @staticmethod
    def _digest(url: str) -> str:
        return sha256(url.encode("utf-8")).hexdigest()
