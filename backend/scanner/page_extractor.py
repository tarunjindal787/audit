"""Static content/SEO extraction from the page's rendered HTML (post-JavaScript DOM, taken
from Playwright's `page.content()` — not a second raw fetch) via BeautifulSoup. Purely passive
parsing: no requests, no form submission, no execution of anything on the page."""

from __future__ import annotations

import json
import re
from collections import deque
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from models.scan_models import (
    BasicInfo,
    ContentInfo,
    GeoPageSignals,
    HeadingInfo,
    PageSignalsInfo,
    SeoInfo,
    StructuredDataInfo,
    UxInfo,
)

_WORD_RE = re.compile(r"[A-Za-z0-9']+")
_LANDMARK_TAGS = {"main", "article", "header", "footer", "nav", "aside", "section"}
_LANDMARK_ROLES = {"main", "article", "banner", "contentinfo", "navigation", "complementary", "region"}

_SOCIAL_HOSTS = {
    "facebook.com": "facebook",
    "twitter.com": "twitter",
    "x.com": "twitter",
    "instagram.com": "instagram",
    "linkedin.com": "linkedin",
    "youtube.com": "youtube",
    "tiktok.com": "tiktok",
}

_LINK_PATTERNS: dict[str, re.Pattern] = {
    "contact": re.compile(r"contact", re.I),
    "about": re.compile(r"/about|^about$", re.I),
    "privacy": re.compile(r"privacy", re.I),
    "terms": re.compile(r"terms", re.I),
    "pricing": re.compile(r"pricing|/plans", re.I),
}


def extract_basic_info(html: str, submitted_url: str, final_url: str) -> BasicInfo:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title and soup.title.string else None
    description_tag = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    canonical_tag = soup.find("link", rel=re.compile("^canonical$", re.I))
    html_tag = soup.find("html")

    return BasicInfo(
        url=submitted_url,
        final_url=final_url,
        title=title,
        meta_description=(description_tag.get("content") or "").strip() if description_tag else None,
        canonical_url=(canonical_tag.get("href") or "").strip() if canonical_tag else None,
        language=html_tag.get("lang") if html_tag else None,
        html_size_bytes=len(html.encode("utf-8")),
    )


def extract_seo_info(html: str, final_url: str) -> SeoInfo:
    soup = BeautifulSoup(html, "html.parser")
    parsed_final = urlparse(final_url)

    headings: list[HeadingInfo] = []
    heading_counts = {f"h{i}": 0 for i in range(1, 7)}
    for tag in soup.find_all(list(heading_counts)):
        headings.append(HeadingInfo(level=int(tag.name[1]), text=tag.get_text(strip=True)))
        heading_counts[tag.name] += 1

    images = soup.find_all("img")
    images_missing_alt = sum(1 for img in images if not (img.get("alt") or "").strip())

    robots_tag = soup.find("meta", attrs={"name": re.compile("^robots$", re.I)})

    og_tags: dict[str, str] = {}
    for tag in soup.find_all("meta", property=re.compile("^og:", re.I)):
        prop = tag.get("property")
        content = tag.get("content")
        if prop and content:
            og_tags[prop] = content

    internal_links = 0
    external_links = 0
    internal_link_urls: list[str] = []
    seen_internal: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith("#"):
            continue
        try:
            absolute = urljoin(final_url, href).split("#", 1)[0]
            link = urlparse(absolute)
        except ValueError:
            continue
        if link.scheme not in ("http", "https") or not link.hostname or link.username is not None:
            continue
        if link.hostname == parsed_final.hostname:
            internal_links += 1
            if absolute not in seen_internal and len(internal_link_urls) < 25:
                seen_internal.add(absolute)
                internal_link_urls.append(absolute)
        else:
            external_links += 1

    return SeoInfo(
        headings=headings,
        heading_counts=heading_counts,
        images_total=len(images),
        images_missing_alt=images_missing_alt,
        meta_robots=(robots_tag.get("content") or "").strip() if robots_tag else None,
        open_graph=og_tags,
        internal_links=internal_links,
        external_links=external_links,
        internal_link_urls=internal_link_urls,
        structured_data=_extract_structured_data(soup),
        geo_signals=_extract_geo_signals(soup, headings),
    )


def _extract_structured_data(soup: BeautifulSoup) -> StructuredDataInfo:
    scripts = soup.find_all("script", attrs={"type": re.compile("^application/ld\\+json$", re.I)})
    types: list[str] = []
    names: list[str] = []
    valid_blocks = 0
    invalid_blocks = 0
    for script in scripts:
        try:
            payload = json.loads(script.string or "", parse_constant=_reject_json_constant)
        except (ValueError, TypeError, RecursionError):
            invalid_blocks += 1
            continue
        if not isinstance(payload, (dict, list)) or not payload:
            invalid_blocks += 1
            continue
        valid_blocks += 1
        pending = deque(payload if isinstance(payload, list) else [payload])
        for _ in range(1000):
            if not pending:
                break
            entry = pending.popleft()
            if not isinstance(entry, dict):
                continue
            type_value = entry.get("@type")
            for label in type_value if isinstance(type_value, list) else [type_value]:
                if isinstance(label, str) and label.strip() and len(types) < 50:
                    label = label.strip()[:256]
                    if label not in types:
                        types.append(label)
            name = entry.get("name")
            if isinstance(name, str) and name.strip() and type_value and len(names) < 30:
                name = name.strip()[:200]
                if name not in names:
                    names.append(name)
            for field in ("@graph", "mainEntity", "author", "publisher", "brand"):
                nested = entry.get(field)
                if isinstance(nested, list):
                    pending.extend(nested[:1000])
                elif isinstance(nested, dict):
                    pending.append(nested)
    return StructuredDataInfo(
        has_json_ld=bool(scripts),
        json_ld_types=types,
        count=len(scripts),
        valid_blocks=valid_blocks,
        invalid_blocks=invalid_blocks,
        entity_names=names,
    )


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Non-JSON number: {value}")


def _extract_geo_signals(soup: BeautifulSoup, headings: list[HeadingInfo]) -> GeoPageSignals:
    content = soup.select_one("main, [role='main'], article") or soup.body
    landmarks = {tag.name for tag in soup.find_all(sorted(_LANDMARK_TAGS))}
    landmarks.update(
        role
        for tag in soup.find_all(attrs={"role": True})
        for role in str(tag["role"]).lower().split()
        if role in _LANDMARK_ROLES
    )
    return GeoPageSignals(
        question_count=sum(heading.text.rstrip().endswith("?") for heading in headings),
        labeled_answer_count=len(content.select("details > summary, dl > dt + dd")) if content else 0,
        list_item_count=len(content.find_all("li")) if content else 0,
        landmark_types=sorted(landmarks),
    )


def extract_content_info(html: str, seo: SeoInfo) -> ContentInfo:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    visible_text = soup.get_text(separator=" ")
    word_count = len(_WORD_RE.findall(visible_text))
    content_excerpt = re.sub(r"\s+", " ", visible_text).strip()[:1500]

    main_sections = len(soup.find_all(["main", "article", "section"])) or len(
        BeautifulSoup(html, "html.parser").find_all(["section", "article"])
    )

    empty_headings = sum(1 for h in seo.headings if not h.text)
    seen: dict[str, int] = {}
    for h in seo.headings:
        key = h.text.strip().lower()
        if key:
            seen[key] = seen.get(key, 0) + 1
    duplicate_headings = [text for text, count in seen.items() if count > 1]

    return ContentInfo(
        word_count=word_count,
        main_sections=main_sections,
        empty_headings=empty_headings,
        duplicate_headings=duplicate_headings[:20],
        content_excerpt=content_excerpt,
    )


def extract_page_signals(html: str) -> PageSignalsInfo:
    """Single pass over the same <a href> elements `extract_seo_info` already iterates —
    detects presence of key page links by href/anchor-text pattern. This is a presence signal
    only: it does not verify the linked destination page's content."""
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, bool] = {key: False for key in _LINK_PATTERNS}
    social_platforms: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = a.get_text(strip=True)
        haystack = f"{href} {text}".lower()
        if not href:
            continue

        for key, pattern in _LINK_PATTERNS.items():
            if not found[key] and pattern.search(haystack):
                found[key] = True

        host = urlparse(href).hostname or ""
        for social_host, platform in _SOCIAL_HOSTS.items():
            if host == social_host or host.endswith(f".{social_host}"):
                social_platforms.add(platform)

    manifest_tag = soup.find("link", rel=re.compile("^manifest$", re.I))
    theme_color_tag = soup.find("meta", attrs={"name": re.compile("^theme-color$", re.I)})

    return PageSignalsInfo(
        has_contact_link=found["contact"],
        has_about_link=found["about"],
        has_privacy_link=found["privacy"],
        has_terms_link=found["terms"],
        has_pricing_link=found["pricing"],
        social_platforms=sorted(social_platforms),
        has_manifest_link=manifest_tag is not None,
        has_theme_color_meta=theme_color_tag is not None,
    )


def extract_ux_info(html: str, viewport_overflow: bool | None) -> UxInfo:
    soup = BeautifulSoup(html, "html.parser")
    viewport_tag = soup.find("meta", attrs={"name": re.compile("^viewport$", re.I)})

    return UxInfo(
        nav_elements=len(soup.find_all("nav")),
        buttons=len(soup.find_all("button")) + len(soup.find_all("input", attrs={"type": "submit"})),
        links=len(soup.find_all("a", href=True)),
        forms=len(soup.find_all("form")),
        input_fields=len(soup.find_all("input")) + len(soup.find_all("textarea")) + len(soup.find_all("select")),
        has_viewport_meta=viewport_tag is not None,
        viewport_content=(viewport_tag.get("content") or "").strip() if viewport_tag else None,
        horizontal_overflow=viewport_overflow,
    )
