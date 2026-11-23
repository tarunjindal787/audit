"""Compare observed metadata and navigation outcomes within one crawl."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from models.evaluation_models import Effort, Evidence, Issue, Priority, Severity
from models.scan_models import ResponseInfo, ScanResults
from models.website_models import PageSpecificIssue, SitewideIssue
from scanner.site_scope import crawl_url_key, same_origin
from services.fix_snippets import checklist


def duplicate_metadata(pages: Sequence[tuple[str, ScanResults]]) -> list[SitewideIssue]:
    problems: list[SitewideIssue] = []
    for attribute, label in (("title", "title"), ("meta_description", "meta description")):
        groups: dict[str, dict[tuple, tuple[str, str]]] = defaultdict(dict)
        for requested, scan in pages:
            value = getattr(scan.extracted.basic, attribute) if scan.extracted else None
            url = scan.response.final_url or requested
            key = crawl_url_key(url)
            if key is not None and value and value.strip():
                groups[" ".join(value.split()).casefold()][key] = (url, value)
        for group in groups.values():
            if len(group) < 2:
                continue
            matching = dict(group.values())
            check_id = f"duplicate_{attribute}"
            urls = list(matching)
            problems.append(SitewideIssue(
                category="seo",
                check_id=check_id,
                title=f"Duplicate {label}",
                severity=Severity.MEDIUM,
                priority=Priority.P2,
                affected_pages=urls,
                occurrence_count=len(urls),
                evidence=Evidence(
                    observed_value=matching,
                    expected_value=f"A distinct {label} for each distinct page",
                    extra={"check_id": check_id, "affected_pages": urls},
                ),
                fix=checklist(
                    urls[0],
                    f"Write a distinct {label} based on the actual content of each affected page.",
                    *[f"Review {url}" for url in urls],
                ),
            ))
    return problems


def redirect_findings(responses: Sequence[tuple[str, ResponseInfo]]) -> list[PageSpecificIssue]:
    issues: list[PageSpecificIssue] = []
    for url, response in responses:
        if len(response.redirect_chain) < 2:
            continue
        steps = response.redirect_chain + ([response.final_url] if response.final_url else [])
        fix = "Update links to use the verified final URL directly, or collapse the redirect chain."
        issues.append(PageSpecificIssue(
            page_url=url,
            issue=Issue(
                issue_id=f"SEO-REDIRECT-{len(issues) + 1:03d}",
                category="seo",
                title="Multi-hop redirect chain",
                description=f"{len(response.redirect_chain)} redirect hops were observed.",
                evidence=Evidence(
                    observed_value=steps,
                    expected_value="A direct request or a single canonical redirect",
                    extra={"check_id": "multi_hop_redirect", "http_status": response.status_code},
                ),
                affected_url=url,
                severity=Severity.LOW,
                priority=Priority.P3,
                impact="Multiple redirect hops delay the final page request.",
                recommendation=fix,
                estimated_effort=Effort.LOW,
                evidence_source="http_response",
                fix=checklist(url, fix, f"Observed URL sequence: {' → '.join(steps)}"),
            ),
        ))
    return issues


def count_unchecked_links(
    root_url: str,
    pages: Sequence[tuple[str, ScanResults]],
    responses: Sequence[tuple[str, ResponseInfo]],
) -> int:
    checked = {
        crawl_url_key(url)
        for source, response in responses
        if response.status_code is not None
        for url in (source, response.final_url)
        if url
    }
    unchecked = {
        crawl_url_key(link)
        for _, scan in pages
        if scan.extracted
        for link in scan.extracted.seo.internal_link_urls
        if same_origin(link, root_url)
    }
    return len(unchecked - checked)
