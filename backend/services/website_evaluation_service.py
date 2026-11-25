"""Orchestrates a multi-page website evaluation: scans the homepage, discovers same-domain
pages from its sitemap/internal links, scans+evaluates each (each discovered URL is
independently re-validated through the same SSRF gate as any user-submitted URL — these come
from page content, not from the request, so they get no special trust), then aggregates into
one website-level report. Recurring issues are grouped across pages (never double-counted as
unrelated findings); category scores are averaged across the pages that produced a score for
that category, so a page with no evidence for a category doesn't drag the site average down."""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from config import settings
from models.evaluation_models import Effort, EvaluationResult, EvaluationStatus, Evidence, Issue, Priority, Severity
from models.scan_models import ResponseInfo, RobotsSitemapInfo, ScanResults
from models.website_models import (
    PageEvaluationSummary,
    PageSpecificIssue,
    SitewideIssue,
    WebsiteEvaluationResult,
    WebsiteEvaluationStatus,
)
from persistence.repository import repository
from scanner.browser import ScanBrowserError
from scanner.robots import policy_for_path
from scanner.site_scope import crawl_url_key, same_origin
from security.url_validation import URLValidationError
from services import evaluation_service, scan_service, scoring_engine
from services.confidence_engine import verify_and_score
from services.severity_engine import derive_priority
from services.analyzers import geo_analyzer
from services.fix_snippets import checklist
from services.site_crawler import CrawlFrontier
from services.site_findings import count_unchecked_links, duplicate_metadata, redirect_findings

_PRIORITY_RANK: dict[Priority, int] = {Priority.P0: 0, Priority.P1: 1, Priority.P2: 2, Priority.P3: 3}
_PAGE_TIMEOUT_CODES = {"navigation_timeout", "scan_timeout"}

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_website_evaluation(website_evaluation_id: str) -> WebsiteEvaluationResult | None:
    return repository.get_website_report(website_evaluation_id)


@dataclass
class _PageAudit:
    summary: PageEvaluationSummary
    evaluation: EvaluationResult | None = None
    scan: ScanResults | None = None
    unauditable_response: ResponseInfo | None = None


async def _scan_and_evaluate(
    url: str, *, audit_id: str | None = None, allowed_origin: str | None = None,
    site_metadata: RobotsSitemapInfo | None = None,
) -> _PageAudit:
    scan_id = uuid.uuid4().hex[:16]

    async def failed(code: str, message: str, response: ResponseInfo | None = None) -> _PageAudit:
        await asyncio.to_thread(
            scan_service.register_failed_scan, scan_id, url, code, message,
            audit_id=audit_id, response_info=response,
        )
        if audit_id is not None:
            await asyncio.to_thread(repository.record_crawl_progress, audit_id)
        return _PageAudit(
            PageEvaluationSummary(url=url, scan_id=scan_id, status="failed", error=message, error_code=code),
            unauditable_response=response,
        )

    try:
        validated = await scan_service.validate_url_for_api(url)
    except URLValidationError as exc:
        return await failed(exc.code, exc.message)

    try:
        options = {}
        if allowed_origin is not None:
            options["allowed_origin"] = allowed_origin
        if site_metadata is not None:
            options["site_metadata"] = site_metadata
        scan_results = await scan_service.run_scan_for_url(scan_id, validated.url, **options)
    except ScanBrowserError as exc:
        return await failed(exc.code, exc.message, exc.response_info)
    except Exception as exc:  # noqa: BLE001 — one page's failure must not take down the whole crawl
        return await failed("unexpected_error", str(exc)[:300])

    await asyncio.to_thread(scan_service.register_completed_scan, scan_results, audit_id=audit_id)
    evaluation = await evaluation_service.start_evaluation(scan_id)
    if audit_id is not None:
        await asyncio.to_thread(repository.record_crawl_progress, audit_id)
    error = evaluation.error
    summary = PageEvaluationSummary(
        url=url,
        scan_id=scan_id,
        evaluation_id=evaluation.evaluation_id,
        status=evaluation.status.value,
        overall_score=evaluation.overall_score,
        grade=evaluation.grade,
        error=f"{error.code}: {error.message}"[:300] if error else None,
        error_code=error.code if error else None,
    )
    completed_evaluation = evaluation if evaluation.status == EvaluationStatus.COMPLETED else None
    return _PageAudit(summary, completed_evaluation, scan_results)


def _aggregate_category_scores(evaluations: list[EvaluationResult]) -> dict[str, float]:
    sums: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for evaluation in evaluations:
        for category_id, result in evaluation.categories.items():
            if result.score is not None:
                sums[category_id] += result.score
                counts[category_id] += 1
    return {cat: round(sums[cat] / counts[cat], 1) for cat in sums if counts[cat] > 0}


def _group_issues(
    evaluations: list[tuple[str, EvaluationResult]],
) -> tuple[list[SitewideIssue], list[PageSpecificIssue]]:
    """Groups issues by (category, check_id) — not by title text, since two pages can fail the
    same check with slightly different titles (e.g. "HTTP 500" vs "HTTP 404") yet represent the
    same underlying site-wide problem class."""
    groups: dict[tuple[str, str], list[tuple[str, Issue]]] = defaultdict(list)
    for page_url, evaluation in evaluations:
        for category_id, result in evaluation.categories.items():
            for issue in result.issues:
                check_id = issue.evidence.extra.get("check_id") if issue.evidence.extra else None
                key = (category_id, check_id or issue.title)
                groups[key].append((page_url, issue))

    sitewide: list[SitewideIssue] = []
    page_specific: list[PageSpecificIssue] = []
    for (category_id, check_key), occurrences in groups.items():
        pages = list(dict.fromkeys(page for page, _ in occurrences))
        if len(pages) >= 2:
            worst = max((i for _, i in occurrences), key=lambda i: _PRIORITY_RANK[i.priority] * -1)
            sitewide.append(
                SitewideIssue(
                    category=category_id,  # type: ignore[arg-type]
                    check_id=check_key,
                    title=occurrences[0][1].title,
                    severity=worst.severity,
                    priority=worst.priority,
                    affected_pages=pages,
                    occurrence_count=len(pages),
                    evidence=Evidence(
                        observed_value=[item.evidence.observed_value for _, item in occurrences],
                        extra={"check_id": check_key, "affected_pages": pages},
                    ),
                    fix=checklist(pages[0], worst.recommendation, *[f"Verify the change on {page}" for page in pages]),
                )
            )
        else:
            page_specific.extend(PageSpecificIssue(page_url=page_url, issue=issue) for page_url, issue in occurrences)

    return sitewide, page_specific


def _detect_broken_internal_links(
    pages_with_scans: list[tuple[str, ScanResults]],
    unauditable_responses: Sequence[tuple[str, ResponseInfo]] = (),
) -> list[PageSpecificIssue]:
    """A real check the single-page SEO analyzer explicitly marks unavailable (it has no way to
    know what another page returns) — now answerable because a multi-page crawl has actually
    visited some of those linked pages. Only claims a link is broken when the target was itself
    part of this crawl and returned an observed 404 or 410; a link to a page outside the crawl stays
    unverified (not flagged), since we have no evidence about it either way."""
    responses = [(url, scan.response) for url, scan in pages_with_scans] + list(unauditable_responses)
    status_by_url: dict[tuple, int] = {}
    for url, response in responses:
        if response.status_code is None:
            continue
        for observed_url in (url, response.final_url):
            key = crawl_url_key(observed_url) if observed_url else None
            if key is not None:
                status_by_url[key] = response.status_code

    issues: list[PageSpecificIssue] = []
    for page_url, scan in pages_with_scans:
        if scan.extracted is None:
            continue
        for link in scan.extracted.seo.internal_link_urls:
            target_status = status_by_url.get(crawl_url_key(link))
            if target_status not in (404, 410):
                continue
            severity = Severity.HIGH
            issue = Issue(
                issue_id=f"SEO-CROSSPAGE-{len(issues) + 1:03d}",
                category="seo",
                title=f"Internal link points to a page returning HTTP {target_status}",
                description=f"This page links to {link}, which this crawl observed returning HTTP {target_status}.",
                evidence=Evidence(
                    selector=f"a[href*='{link}']",
                    observed_value=target_status,
                    expected_value="2xx",
                    extra={"check_id": "broken_internal_link_crosspage", "target_url": link},
                ),
                affected_url=page_url,
                severity=severity,
                priority=derive_priority(severity),
                impact="Visitors following this link hit a broken or erroring page — a direct, confirmed broken link, not a guess.",
                recommendation=f"Update or remove the link to {link}, or fix why that page returns HTTP {target_status}.",
                estimated_effort=Effort.LOW,
                fix=checklist(page_url, f"Replace or remove the link to {link} (HTTP {target_status})."),
            )
            issues.append(PageSpecificIssue(page_url=page_url, issue=verify_and_score(issue)))
    return issues


def _observed_summary(page: _PageAudit) -> PageEvaluationSummary:
    response = page.scan.response if page.scan else page.unauditable_response
    if response is None:
        return page.summary
    return page.summary.model_copy(update={
        "final_url": response.final_url,
        "http_status": response.status_code,
        "redirect_chain": response.redirect_chain,
    })


async def _crawl_discovered_pages(
    homepage: _PageAudit,
    seed_url: str,
    max_pages: int,
    audit_id: str,
    deadline: float,
) -> tuple[list[_PageAudit], int, bool]:
    assert homepage.scan is not None
    frontier = CrawlFrontier(seed_url)
    frontier.mark_visited(homepage.summary.url)
    metadata = homepage.scan.audit_extras.robots_sitemap if homepage.scan.audit_extras else None

    def add_candidates(urls: list[str]) -> None:
        if metadata and metadata.robots_txt is not None:
            urls = [
                url for url in urls
                if same_origin(url, seed_url) and policy_for_path(metadata.robots_txt, "WebRateAudit", url)[0]
            ]
        frontier.add(urls)

    if metadata:
        add_candidates(metadata.sitemap_urls)
    if homepage.scan.extracted:
        add_candidates(homepage.scan.extracted.seo.internal_link_urls)

    pages = [homepage]
    timed_out = False
    loop = asyncio.get_running_loop()
    while len(pages) < max_pages:
        batch = frontier.take(min(max_pages - len(pages), settings.max_concurrent_scans))
        if not batch:
            break
        remaining = deadline - loop.time()
        if remaining <= 0:
            timed_out = True
            break
        tasks = [
            asyncio.create_task(
                _scan_and_evaluate(url, audit_id=audit_id, allowed_origin=seed_url, site_metadata=metadata)
            )
            for url in batch
        ]
        try:
            done, pending = await asyncio.wait(tasks, timeout=remaining)
            audits = [task.result() for task in tasks if task in done]
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        for page in audits:
            if page.scan and page.scan.response.final_url:
                frontier.mark_visited(page.scan.response.final_url)
        for page in audits:
            if page.scan and page.scan.extracted:
                add_candidates(page.scan.extracted.seo.internal_link_urls)
        pages.extend(audits)
        if pending:
            timed_out = True
            break
    return pages, frontier.discovered, timed_out


async def start_website_evaluation(root_url: str, max_pages: int, audit_id: str | None = None) -> WebsiteEvaluationResult:
    max_pages = min(max(max_pages, 1), 150)
    website_evaluation_id = uuid.uuid4().hex[:16]
    started_at = _now()
    legacy = audit_id is None
    if audit_id is None:
        audit_id = website_evaluation_id
        await asyncio.to_thread(
            repository.create_audit, scan_service.legacy_audit(audit_id, root_url, "crawl", max_pages, started_at),
        )

    deadline = asyncio.get_running_loop().time() + settings.crawl_timeout_s
    try:
        async with asyncio.timeout_at(deadline):
            homepage = await _scan_and_evaluate(root_url, audit_id=audit_id)
    except TimeoutError:
        scan_id = uuid.uuid4().hex[:16]
        message = f"The homepage did not finish within the {settings.crawl_timeout_s:g}-second crawl limit."
        await asyncio.to_thread(
            scan_service.register_failed_scan, scan_id, root_url, "crawl_timeout", message, audit_id=audit_id,
        )
        homepage = _PageAudit(PageEvaluationSummary(
            url=root_url, scan_id=scan_id, status="failed", error=message, error_code="crawl_timeout",
        ))
    homepage_summary, homepage_evaluation, homepage_scan = homepage.summary, homepage.evaluation, homepage.scan
    if homepage_evaluation is None or homepage_scan is None:
        timed_out = homepage_summary.error_code in (_PAGE_TIMEOUT_CODES | {"crawl_timeout"})
        error = homepage_summary.error or "Homepage scan failed."
        result = WebsiteEvaluationResult(
            website_evaluation_id=website_evaluation_id,
            root_url=root_url,
            status=WebsiteEvaluationStatus.FAILED,
            max_pages=max_pages,
            pages_discovered=1,
            pages_scanned=0,
            pages_attempted=1,
            pages_audited=0,
            pages_failed=1,
            crawl_timed_out=timed_out,
            pages=[_observed_summary(homepage)],
            started_at=started_at,
            completed_at=_now(),
            error=f"Site Crawl timed out on the homepage. {error}" if timed_out else error,
            error_code="crawl_timeout" if timed_out else homepage_summary.error_code,
        )
        await asyncio.to_thread(repository.save_website_report, result, audit_id=audit_id, finish_legacy=legacy)
        return result

    seed_url = homepage_scan.response.final_url or root_url
    page_audits, discovered_count, budget_expired = await _crawl_discovered_pages(
        homepage, seed_url, max_pages, audit_id, deadline,
    )
    all_summaries = [_observed_summary(page) for page in page_audits]
    distinct: dict[tuple, tuple[str, EvaluationResult]] = {}
    for page, summary in zip(page_audits, all_summaries, strict=True):
        if page.evaluation is None:
            continue
        canonical = summary.final_url or summary.url
        key = crawl_url_key(canonical)
        if key is not None:
            distinct.setdefault(key, (canonical, page.evaluation))
    all_evaluations_with_url = list(distinct.values())
    evaluations_only = [e for _, e in all_evaluations_with_url]
    all_scans_with_url = [(page.summary.url, page.scan) for page in page_audits if page.scan is not None]
    unauditable_responses = [
        (page.summary.url, page.unauditable_response) for page in page_audits if page.unauditable_response is not None
    ]

    # Website-level overall score is the average of each page's own overall score (each of
    # which is already a correctly-renormalized weighted average) — simplest, most explainable
    # aggregate, and avoids re-deriving a second, different weighting scheme at the site level.
    page_scores = [e.overall_score for e in evaluations_only if e.overall_score is not None]
    overall_score = round(sum(page_scores) / len(page_scores), 2) if page_scores else None
    grade = scoring_engine.grade_label(overall_score) if overall_score is not None else None

    category_scores = _aggregate_category_scores(evaluations_only)
    sitewide_issues, page_specific_issues = _group_issues(all_evaluations_with_url)
    sitewide_issues += duplicate_metadata(all_scans_with_url)
    page_specific_issues += _detect_broken_internal_links(all_scans_with_url, unauditable_responses)
    responses = [(url, scan.response) for url, scan in all_scans_with_url] + unauditable_responses
    page_specific_issues += redirect_findings(responses)

    all_issues_ranked = sorted(
        [si for si in sitewide_issues] + [psi.issue for psi in page_specific_issues],
        key=lambda i: _PRIORITY_RANK[i.priority],
    )
    highest_priority: list[Issue] = []
    for finding_number, item in enumerate(all_issues_ranked[:10], 1):
        if isinstance(item, SitewideIssue):
            highest_priority.append(
                verify_and_score(
                    Issue(
                        issue_id=f"SITEWIDE-{item.check_id}-{finding_number}",
                        category=item.category,
                        title=f"{item.title} (found on {item.occurrence_count} pages)",
                        description=f"This issue recurs across {item.occurrence_count} pages: {', '.join(item.affected_pages[:5])}.",
                        evidence=item.evidence or Evidence(extra={"check_id": item.check_id, "affected_pages": item.affected_pages}),
                        affected_url=item.affected_pages[0],
                        severity=item.severity,
                        priority=item.priority,
                        impact="A site-wide recurring issue — fixing it once (e.g. in a shared template) likely resolves it on every affected page.",
                        recommendation="See the per-page category analysis for this check's specific fix.",
                        estimated_effort=Effort.MEDIUM,
                        fix=item.fix,
                    )
                )
            )
        else:
            highest_priority.append(item)

    result = WebsiteEvaluationResult(
        website_evaluation_id=website_evaluation_id,
        root_url=root_url,
        status=WebsiteEvaluationStatus.COMPLETED,
        max_pages=max_pages,
        pages_discovered=discovered_count,
        pages_scanned=len(all_summaries),
        pages_attempted=len(all_summaries),
        pages_audited=sum(summary.status == "completed" for summary in all_summaries),
        pages_failed=sum(summary.status != "completed" for summary in all_summaries),
        crawl_timed_out=budget_expired or any(summary.error_code in _PAGE_TIMEOUT_CODES for summary in all_summaries),
        internal_links_unchecked=count_unchecked_links(seed_url, all_scans_with_url, responses),
        pages=all_summaries,
        overall_score=overall_score,
        grade=grade,
        category_scores=category_scores,
        scoring_config_version=scoring_engine.SCORING_CONFIG_VERSION,
        score_coverage_percent=round(sum(
            result.score_coverage_percent or 0 for result in evaluations_only
        ) / len(evaluations_only), 2) if evaluations_only else None,
        geo=geo_analyzer.aggregate([evaluation.geo for evaluation in evaluations_only if evaluation.geo is not None]),
        sitewide_issues=sitewide_issues,
        page_specific_issues=page_specific_issues,
        highest_priority_problems=highest_priority,
        started_at=started_at,
        completed_at=_now(),
    )
    await asyncio.to_thread(repository.save_website_report, result, audit_id=audit_id, finish_legacy=legacy)
    return result
