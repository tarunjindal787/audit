"""Collect bounded robots.txt and sitemap evidence from the scanned page's origin."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

import httpx

from config import settings
from models.scan_models import RobotsSitemapInfo
from security.url_validation import URLValidationError, validate_public_url

_SITEMAP_RE = re.compile(r"(?im)^[ \t]*sitemap:[ \t]*(\S+)")
_DISALLOW_ALL_RE = re.compile(r"(?im)^[ \t]*disallow:[ \t]*/[ \t]*\r?$")
_LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.IGNORECASE)
_MAX_REDIRECTS = 5
_MAX_ROBOTS_BYTES = 20_000
_MAX_SITEMAP_BYTES = 500_000
_MAX_SITEMAP_URLS = 50


@dataclass(frozen=True)
class _ProbeResponse:
    url: httpx.URL
    status: int
    text: str = ""


def _same_origin(url: httpx.URL, origin: httpx.URL) -> bool:
    return not url.userinfo and (url.scheme, url.raw_host, url.port) == (
        origin.scheme, origin.raw_host, origin.port
    )


async def _read_prefix(response: httpx.Response, max_bytes: int) -> str:
    # Avoid unbounded decompression when a server ignores Accept-Encoding: identity.
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        return ""

    body = bytearray()
    async for chunk in response.aiter_raw():
        remaining = max_bytes - len(body)
        body.extend(chunk[:remaining])
        if len(body) == max_bytes:
            break
    return body.decode("utf-8-sig", errors="replace")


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

                    text = await _read_prefix(response, max_bytes) if response.status_code == 200 else ""
                    return _ProbeResponse(url, response.status_code, text)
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


async def probe_robots_and_sitemap(
    final_url: str, *, allow_loopback_for_benchmark: bool = False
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
        robots = await _fetch(client, origin.join("/robots.txt"), origin, addresses, _MAX_ROBOTS_BYTES)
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

    sitemap_urls: list[str] = []
    if sitemap:
        for match in _LOC_RE.finditer(sitemap.text):
            loc = match.group(1)
            try:
                if _same_origin(httpx.URL(loc), origin) and loc not in sitemap_urls:
                    sitemap_urls.append(loc)
            except httpx.InvalidURL:
                continue
            if len(sitemap_urls) >= _MAX_SITEMAP_URLS:
                break

    return RobotsSitemapInfo(
        available=robots is not None or sitemap is not None,
        reason="robots_and_sitemap_probes_failed" if robots is None and sitemap is None else None,
        robots_txt_present=bool(robots and robots.status == 200),
        robots_txt_status=robots.status if robots else None,
        robots_txt_disallow_all=bool(_DISALLOW_ALL_RE.search(robots_text)),
        sitemap_declared_in_robots=sitemap_match is not None,
        sitemap_xml_present=bool(sitemap and sitemap.status == 200),
        sitemap_xml_status=sitemap.status if sitemap else None,
        sitemap_urls=sitemap_urls,
    )
