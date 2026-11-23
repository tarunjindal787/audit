from __future__ import annotations

import re
from collections import Counter, defaultdict

from models.scan_models import ScanResults
from persistence.repository import repository

COMPARISON_CATEGORIES = ("seo", "performance", "accessibility", "geo")
_WORD = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
_COMMON_WORDS = frozenset(
    "about after also and are been before but can could does for from had has have how into its more "
    "new not one only our out see some that the their them then there these they this those through "
    "two use was were what when where which who will with would you your".split()
)
_DIFFERENCE_LIMIT = 30


def _score(audit: dict, category: str) -> float | None:
    if audit["status"] != "completed":
        return None
    result = audit.get("result") or {}
    if category == "geo":
        return audit.get("geo_score")
    if audit["mode"] == "crawl":
        return result.get("category_scores", {}).get(category)
    return result.get("categories", {}).get(category, {}).get("score")


def comparison_scores(primary: dict, competitor: dict) -> list[dict]:
    metrics = []
    for category in COMPARISON_CATEGORIES:
        version_key = "geo_rubric_version" if category == "geo" else "scoring_config_version"
        version = primary.get(version_key)
        comparable = bool(version) and version == competitor.get(version_key) and primary["mode"] == competitor["mode"]
        left = _score(primary, category)
        right = _score(competitor, category)
        metrics.append({
            "category": category,
            "primary": left,
            "competitor": right,
            "delta": round(left - right, 2) if comparable and left is not None and right is not None else None,
        })
    return metrics


def _observations(scans: list[ScanResults]) -> tuple[dict, dict, dict, Counter]:
    headings: dict[str, dict] = {}
    terms: defaultdict[str, set[str]] = defaultdict(set)
    schema_types: dict[str, dict] = {}
    term_counts: Counter[str] = Counter()
    for scan in scans:
        extracted = scan.extracted
        if extracted is None:
            continue
        url = scan.response.final_url or scan.submitted_url
        heading_texts = []
        for heading in extracted.seo.headings:
            value = " ".join(heading.text.split())
            if not value:
                continue
            heading_texts.append(value)
            entry = headings.setdefault(value.casefold(), {"value": value, "urls": set()})
            entry["urls"].add(url)
        structured = extracted.seo.structured_data
        for schema_type in structured.json_ld_types:
            entry = schema_types.setdefault(schema_type.casefold(), {"value": schema_type, "urls": set()})
            entry["urls"].add(url)
        if structured.invalid_blocks:
            invalid = f"{structured.invalid_blocks} invalid JSON-LD block(s)"
            entry = schema_types.setdefault(f"invalid:{structured.invalid_blocks}", {"value": invalid, "urls": set()})
            entry["urls"].add(url)
        text = " ".join([extracted.basic.title or "", *heading_texts, extracted.content.content_excerpt or ""])
        observed = Counter(word for word in _WORD.findall(text.casefold()) if word not in _COMMON_WORDS)
        term_counts.update(observed)
        for word in observed:
            terms[word].add(url)
    return headings, {term: {"value": term, "urls": urls} for term, urls in terms.items()}, schema_types, term_counts


def _exclusive(left: dict, right: dict, counts: Counter | None = None) -> list[dict]:
    keys = left.keys() - right.keys()
    ordered = sorted(keys, key=lambda key: (-(counts[key] if counts else 0), key))
    return [{"value": left[key]["value"], "urls": sorted(left[key]["urls"])} for key in ordered[:_DIFFERENCE_LIMIT]]


def content_differences(primary: dict, competitor: dict) -> dict:
    empty = {name: {"primary_only": [], "competitor_only": []} for name in ("headings", "terms", "structured_data")}
    if any(item["status"] != "completed" for item in (primary, competitor)):
        return empty
    left_pages = repository.list_scan_pages(primary["audit_id"])
    right_pages = repository.list_scan_pages(competitor["audit_id"])
    if not left_pages or not right_pages:
        return empty
    left_headings, left_terms, left_types, left_counts = _observations(left_pages)
    right_headings, right_terms, right_types, right_counts = _observations(right_pages)
    return {
        "headings": {
            "primary_only": _exclusive(left_headings, right_headings),
            "competitor_only": _exclusive(right_headings, left_headings),
        },
        "terms": {
            "primary_only": _exclusive(left_terms, right_terms, left_counts),
            "competitor_only": _exclusive(right_terms, left_terms, right_counts),
        },
        "structured_data": {
            "primary_only": _exclusive(left_types, right_types),
            "competitor_only": _exclusive(right_types, left_types),
        },
    }
