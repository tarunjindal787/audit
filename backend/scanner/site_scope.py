"""Use the same origin rules for crawl discovery and document navigation."""

from __future__ import annotations

from urllib.parse import urlsplit


def public_web_origin(url: str) -> tuple[str, str, int] | None:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme not in {"http", "https"} or not host or parsed.username is not None:
            return None
        return parsed.scheme, host.lower(), parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return None


def same_origin(url: str, reference: str) -> bool:
    origin = public_web_origin(url)
    return origin is not None and origin == public_web_origin(reference)


def crawl_url_key(url: str) -> tuple[tuple[str, str, int], str, str] | None:
    origin = public_web_origin(url)
    if origin is None:
        return None
    parsed = urlsplit(url)
    return origin, parsed.path or "/", parsed.query
