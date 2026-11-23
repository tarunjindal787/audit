"""Collect bounded robots.txt and sitemap evidence from the scanned page's origin."""

from __future__ import annotations

import asyncio
import re
from collections import deque
from dataclasses import dataclass
from xml.etree import ElementTree

import httpx

from config import settings
from models.scan_models import RobotsSitemapInfo
from scanner.robots import blocks_default_crawling
from security.url_validation import URLValidationError, validate_public_url

_SITEMAP_RE = re.compile(r"(?im)^[ \t]*sitemap:[ \t]*(\S+)")
_MAX_REDIRECTS = 5
_MAX_ROBOTS_BYTES = 20_000
_MAX_LLMS_BYTES = 100_000
_MAX_SITEMAP_BYTES = 500_000
_MAX_SITEMAP_URLS = 50
_MAX_SITEMAP_FILES = 5
_MAX_SITEMAP_DEPTH = 2


@dataclass(frozen=True)
class _ProbeResponse:
    url: httpx.URL
    status: int
    text: str = ""
    complete: bool = False


def _same_origin(url: httpx.URL, origin: httpx.URL) -> bool:
    return not url.userinfo and (url.scheme, url.raw_host, url.port) == (
        origin.scheme, origin.raw_host, origin.port
    )


async def _read_prefix(response: httpx.Response, max_bytes: int) -> tuple[str, bool]:
    # Avoid unbounded decompression when a server ignores Accept-Encoding: identity.
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        return "", False

    body = bytearray()
    async for chunk in response.aiter_raw():
        remaining = max_bytes - len(body)
        body.extend(chunk[:remaining])
        if len(body) == max_bytes:
            return body.decode("utf-8-sig", errors="replace"), False
    return body.decode("utf-8-sig", errors="replace"), True


async def _fetch_at_origin(
    client: httpx.AsyncClient,
    url: httpx.URL,
    origin: httpx.URL,
    addresses: tuple[str, ...],
    max_bytes: int,
) -> _ProbeResponse | None:
    for _ in range(_MAX_REDIRECTS + 1):
        if not _same_origin(url, origin):
            return None

        for address in addresses:
            pinned_url = url.copy_with(host=address, fragment=None)
            try:
                # Use a validated IP with the original HTTP authority and TLS certificate
                # hostname. Same-origin redirects reuse the validated addresses.
                async with client.stream(
                    "GET",
                    pinned_url,
                    headers={"Host": origin.netloc.decode("ascii")},
                    extensions={"sni_hostname": origin.raw_host.decode("ascii")},
                ) as response:
                    if response.has_redirect_location:
                        url = url.join(response.headers["location"])
                        break

                    text, complete = await _read_prefix(response, max_bytes) if response.status_code == 200 else ("", False)
                    return _ProbeResponse(url, response.status_code, text, complete)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                continue
        else:
            return None
    return None


async def _fetch(
    client: httpx.AsyncClient,
    url: httpx.URL,
    origin: httpx.URL,
    addresses: tuple[str, ...],
    max_bytes: int,
) -> _ProbeResponse | None:
    try:
        return await asyncio.wait_for(
            _fetch_at_origin(client, url, origin, addresses, max_bytes),
            timeout=settings.site_probe_timeout_s,
        )
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, asyncio.TimeoutError):
        return None


def _sitemap_entries(response: _ProbeResponse) -> tuple[list[str], list[str]]:
    if response.status != 200 or re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", response.text, re.IGNORECASE):
        return [], []
    parser = ElementTree.XMLPullParser(events=("start", "end"))
    path: list[str] = []
    pages: list[str] = []
    indexes: list[str] = []
    try:
        parser.feed(response.text)
        for event, element in parser.read_events():
            if event == "start":
                path.append(element.tag.rsplit("}", 1)[-1])
                continue
            loc = (element.text or "").strip()
            if loc and len(loc) <= 2048:
                if path == ["urlset", "url", "loc"]:
                    pages.append(loc)
                elif path == ["sitemapindex", "sitemap", "loc"]:
                    indexes.append(loc)
            element.clear()
            path.pop()
            if len(pages) >= _MAX_SITEMAP_URLS and not indexes:
                break
    except (ElementTree.ParseError, ValueError):
        pass
    return pages, indexes


async def _sitemap_urls(
    client: httpx.AsyncClient,
    root: _ProbeResponse | None,
    origin: httpx.URL,
    addresses: tuple[str, ...],
) -> list[str]:
    if root is None:
        return []
    urls: list[str] = []
    fetched = {root.url}
    frontier: deque[tuple[_ProbeResponse, int]] = deque([(root, 0)])
    deadline = asyncio.get_running_loop().time() + settings.site_probe_timeout_s
    while frontier and len(urls) < _MAX_SITEMAP_URLS:
        response, depth = frontier.popleft()
        pages, indexes = _sitemap_entries(response)
        for loc in pages:
            try:
                if _same_origin(httpx.URL(loc), origin) and loc not in urls:
                    urls.append(loc)
            except (httpx.InvalidURL, ValueError):
                continue
            if len(urls) >= _MAX_SITEMAP_URLS:
                return urls
        if depth >= _MAX_SITEMAP_DEPTH:
            continue
        for loc in indexes:
            remaining = deadline - asyncio.get_running_loop().time()
            if len(fetched) >= _MAX_SITEMAP_FILES or remaining <= 0:
                break
            try:
                child = response.url.join(loc).copy_with(fragment=None)
                if child in fetched or not _same_origin(child, origin):
                    continue
                fetched.add(child)
                nested = await asyncio.wait_for(
                    _fetch(client, child, origin, addresses, _MAX_SITEMAP_BYTES), timeout=remaining
                )
            except (httpx.InvalidURL, ValueError, asyncio.TimeoutError):
                continue
            if nested is not None:
                frontier.append((nested, depth + 1))
    return urls


async def probe_robots_and_sitemap(
    final_url: str, *, allow_loopback_for_benchmark: bool = False, include_llms: bool = False
) -> RobotsSitemapInfo:
    try:
        url = httpx.URL(final_url)
    except httpx.InvalidURL:
        return RobotsSitemapInfo(available=False, reason="invalid_final_url")
    if url.scheme not in ("http", "https") or not url.host or url.userinfo:
        return RobotsSitemapInfo(available=False, reason="invalid_final_url")
    origin = url.copy_with(path="/", query=None, fragment=None)

    if allow_loopback_for_benchmark and origin.host == "127.0.0.1":
        addresses = (origin.host,)
    else:
        try:
            target = await asyncio.wait_for(
                asyncio.to_thread(validate_public_url, str(origin)),
                timeout=settings.site_probe_timeout_s,
            )
        except (URLValidationError, asyncio.TimeoutError):
            return RobotsSitemapInfo(available=False, reason="probe_origin_unavailable")
        addresses = target.resolved_ips

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(settings.site_probe_timeout_s, connect=min(2.0, settings.site_probe_timeout_s)),
        follow_redirects=False,
        trust_env=False,
        headers={"Accept-Encoding": "identity"},
    ) as client:
        if include_llms:
            robots, llms = await asyncio.gather(
                _fetch(client, origin.join("/robots.txt"), origin, addresses, _MAX_ROBOTS_BYTES),
                _fetch(client, origin.join("/llms.txt"), origin, addresses, _MAX_LLMS_BYTES),
            )
        else:
            robots = await _fetch(client, origin.join("/robots.txt"), origin, addresses, _MAX_ROBOTS_BYTES)
            llms = None
        robots_text = robots.text if robots else ""
        sitemap_match = _SITEMAP_RE.search(robots_text)
        sitemap_url = origin.join("/sitemap.xml")
        if robots and sitemap_match:
            try:
                declared_url = robots.url.join(sitemap_match.group(1))
                if _same_origin(declared_url, origin):
                    sitemap_url = declared_url
            except (httpx.InvalidURL, ValueError):
                pass
        sitemap = await _fetch(client, sitemap_url, origin, addresses, _MAX_SITEMAP_BYTES)
        sitemap_urls = await _sitemap_urls(client, sitemap, origin, addresses)

    return RobotsSitemapInfo(
        available=robots is not None or sitemap is not None,
        reason="robots_and_sitemap_probes_failed" if robots is None and sitemap is None else None,
        robots_txt_present=bool(robots and robots.status == 200),
        robots_txt_status=robots.status if robots else None,
        robots_txt_disallow_all=bool(robots and robots.complete and blocks_default_crawling(robots_text)),
        sitemap_declared_in_robots=sitemap_match is not None,
        sitemap_xml_present=bool(sitemap and sitemap.status == 200),
        sitemap_xml_status=sitemap.status if sitemap else None,
        sitemap_url=str(sitemap.url) if sitemap else None,
        sitemap_urls=sitemap_urls,
        robots_txt=robots.text if robots and robots.complete else None,
        llms_txt=llms.text if llms and llms.complete else None,
        llms_txt_status=llms.status if llms else None,
    )
