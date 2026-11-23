"""Page discovery for the bounded crawl and the original one-hop helper."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from urllib.parse import urlparse

from scanner.site_scope import crawl_url_key, same_origin

_MAX_DISCOVERED = 150


def normalize_url(url: str) -> str:
    """Collapses trivial duplicates (trailing slash, differing only in that) to the same key."""
    parsed = urlparse(url)
    path = parsed.path.rstrip("/") or "/"
    return f"{parsed.scheme}://{parsed.netloc}{path}"


def discover_pages(
    homepage_url: str,
    internal_link_urls: list[str],
    sitemap_urls: list[str],
    max_pages: int,
) -> list[str]:
    """Returns up to `max_pages` URLs, homepage first, same-domain only, deduplicated."""
    homepage_host = urlparse(homepage_url).hostname
    discovered: list[str] = [homepage_url]
    seen = {normalize_url(homepage_url)}

    for candidates in (sitemap_urls, internal_link_urls):
        if len(discovered) >= max_pages:
            break
        for url in candidates:
            if len(discovered) >= max_pages:
                break
            if urlparse(url).hostname != homepage_host:
                continue
            normalized = normalize_url(url)
            if normalized in seen:
                continue
            seen.add(normalized)
            discovered.append(url)

    return discovered[:max_pages]


class CrawlFrontier:
    """Track a bounded breadth-first queue without merging distinct path or query variants."""

    def __init__(self, seed_url: str):
        self.seed_url = seed_url
        self._pending: deque[str] = deque()
        self._seen = {crawl_url_key(seed_url)}
        self._visited = {crawl_url_key(seed_url)}

    @property
    def discovered(self) -> int:
        return len(self._seen)

    def add(self, urls: Iterable[str]) -> None:
        for url in urls:
            if len(self._seen) >= _MAX_DISCOVERED:
                break
            if len(url) > 2048 or not same_origin(url, self.seed_url):
                continue
            url = url.split("#", 1)[0]
            key = crawl_url_key(url)
            if key in self._seen:
                continue
            self._seen.add(key)
            self._pending.append(url)

    def mark_visited(self, url: str) -> None:
        key = crawl_url_key(url)
        if key is not None:
            self._visited.add(key)

    def take(self, limit: int) -> list[str]:
        items: list[str] = []
        while self._pending and len(items) < limit:
            url = self._pending.popleft()
            if crawl_url_key(url) not in self._visited:
                self.mark_visited(url)
                items.append(url)
        return items
