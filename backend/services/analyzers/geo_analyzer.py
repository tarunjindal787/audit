"""Measure observable generative-search readiness from bounded site and DOM evidence."""

from __future__ import annotations

import re
from collections import defaultdict
from urllib.parse import urlsplit

from models.evaluation_models import (
    CheckResult,
    CheckStatus,
    Effort,
    Evidence,
    GeoCrawlerPolicy,
    GeoResult,
    Issue,
    Priority,
    Recommendation,
    Severity,
)
from models.scan_models import RobotsSitemapInfo, ScanResults
from scanner.robots import policy_for_path
from services.analyzers.base import CategoryBuilder
from services.fix_snippets import add_category_fixes
from services.validation_engine import validate_category_result

RUBRIC_VERSION = "1.0.0"
_CRAWLERS = (
    ("GPTBot", "training"),
    ("ClaudeBot", "training"),
    ("Claude-SearchBot", "search"),
    ("PerplexityBot", "search"),
    ("Google-Extended", "training_and_grounding"),
    ("OAI-SearchBot", "search"),
)
_SCHEMA_TYPES = {"Organization", "FAQPage", "Article", "BlogPosting", "NewsArticle", "Product"}
_TITLE_LINE = re.compile(r"^#\s+\S")
_MARKDOWN_LINK = re.compile(r"\[[^\]\n]+\]\((<[^>\n]+>|[^)\s]+)(?:\s+[^)\n]*)?\)")
_STARTS_HTML = re.compile(r"^\s*(?:<!DOCTYPE\s+html|<html[\s>])", re.IGNORECASE)


def _failed(
    builder: CategoryBuilder,
    check_id: str,
    label: str,
    detail: str,
    *,
    observed: object,
    expected: object,
    fix: str,
    selector: str | None = None,
) -> None:
    builder.failed(
        check_id,
        label,
        title=label,
        description=detail,
        severity=Severity.LOW,
        priority=Priority.P3,
        impact="This affects how easily an agent can discover or interpret the page.",
        recommendation=fix,
        how_to_fix=[fix],
        expected_benefit="Make the site's public content easier to discover or interpret.",
        estimated_effort=Effort.LOW,
        evidence=Evidence(selector=selector, observed_value=observed, expected_value=expected),
    )


def _check_llms_txt(builder: CategoryBuilder, metadata: RobotsSitemapInfo | None) -> None:
    label = "Optional llms.txt has a valid Markdown index"
    check_id = "geo_llms_txt"
    if metadata is None or metadata.llms_txt_status not in (200, 404, 410):
        status = metadata.llms_txt_status if metadata else None
        builder.unavailable(check_id, label, f"/llms.txt could not be verified (HTTP {status})." if status else "/llms.txt probe unavailable.")
        return
    if metadata.llms_txt_status != 200:
        _failed(
            builder, check_id, label, "The site returned an explicit not-found status for the optional file.",
            observed=metadata.llms_txt_status, expected="A Markdown site index", selector="/llms.txt",
            fix="Publish /llms.txt with the site name and links to relevant public pages if this index would help readers.",
        )
        return
    if metadata.llms_txt is None:
        builder.unavailable(check_id, label, "HTTP 200, but the text was truncated or unavailable.")
        return
    text = metadata.llms_txt
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    links = []
    for match in _MARKDOWN_LINK.finditer(text):
        destination = match[1].strip("<>")
        try:
            parsed = urlsplit(destination)
        except ValueError:
            continue
        if (parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None) or (
            destination.startswith("/") and not destination.startswith("//")
        ):
            links.append(destination)
    validity = {"markdown_h1": bool(_TITLE_LINE.match(first_line)), "public_links": len(links)}
    if not _STARTS_HTML.match(text) and validity["markdown_h1"]:
        builder.passed(check_id, label, f"Markdown H1 and {len(links)} public link reference(s) observed.")
        return
    _failed(
        builder, check_id, label, "The returned file does not start with a site-name Markdown H1.",
        observed=validity, expected="A Markdown H1 on the first non-empty line", selector="/llms.txt",
        fix="Serve a Markdown file that starts with # Site Name and contains useful page links.",
    )


def _robots_checks(
    builder: CategoryBuilder,
    metadata: RobotsSitemapInfo | None,
    url: str,
) -> list[GeoCrawlerPolicy]:
    policies: list[GeoCrawlerPolicy] = []
    parsed = urlsplit(url)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    for agent, purpose in _CRAWLERS:
        allowed = None
        rule = None
        if metadata and metadata.robots_txt_status == 200 and metadata.robots_txt is not None:
            allowed, rule = policy_for_path(metadata.robots_txt, agent, url)
        elif metadata and metadata.robots_txt_status in (404, 410):
            allowed = True
        policy = GeoCrawlerPolicy(
            agent=agent,
            purpose=purpose,
            path=path,
            status="inconclusive" if allowed is None else "allowed" if allowed else "blocked",
            matched_rule=rule,
        )
        policies.append(policy)
        if purpose != "search":
            continue
        check_id = f"geo_search_access:{agent}"
        label = f"{agent} can crawl this page under the observed robots policy"
        if allowed is None:
            builder.unavailable(check_id, label, "The robots.txt policy could not be determined.")
        elif allowed:
            builder.passed(check_id, label, rule or "No applicable disallow rule observed.")
        else:
            _failed(
                builder, check_id, label, "A robots.txt rule disallows this search crawler on the audited path.",
                observed={"path": path, "matched_rule": rule}, expected="Allow if the page should be discoverable",
                selector="/robots.txt",
                fix=f"Review the {agent} group and permit this public path if the site owner wants it discoverable.",
            )
    return policies


def _page_checks(builder: CategoryBuilder, scan: ScanResults) -> None:
    extracted = scan.extracted
    if extracted is None or extracted.seo.geo_signals is None:
        for check_id, label in (
            ("geo_json_ld", "JSON-LD is syntactically valid"),
            ("geo_schema_types", "Relevant JSON-LD types are present"),
            ("geo_entity_clarity", "Page identity is visible in the title and headings"),
            ("geo_citation_structure", "The content includes scannable answers or lists"),
            ("geo_semantic_html", "Semantic landmarks identify the main content"),
        ):
            builder.unavailable(check_id, label, "Rendered page evidence unavailable.")
        return

    seo = extracted.seo
    signals = seo.geo_signals
    structured = seo.structured_data
    if structured.valid_blocks is None or structured.invalid_blocks is None:
        builder.unavailable("geo_json_ld", "JSON-LD is syntactically valid", "JSON-LD parsing evidence unavailable.")
        builder.unavailable("geo_schema_types", "Relevant JSON-LD types are present", "JSON-LD parsing evidence unavailable.")
    else:
        observations = {"valid_blocks": structured.valid_blocks, "invalid_blocks": structured.invalid_blocks}
        if structured.valid_blocks and not structured.invalid_blocks:
            builder.passed("geo_json_ld", "JSON-LD is syntactically valid", f"{structured.valid_blocks} JSON-LD block(s) parsed.")
        else:
            _failed(
                builder, "geo_json_ld", "JSON-LD is syntactically valid",
                "The page has no parseable JSON-LD or contains malformed blocks.",
                observed=observations, expected={"valid_blocks": "at least one", "invalid_blocks": 0},
                selector='script[type="application/ld+json"]',
                fix="Validate the JSON-LD syntax and add or repair the graph with facts verified on this page.",
            )
        relevant = {
            value.rstrip("/").rsplit("/", 1)[-1].removeprefix("schema:")
            for value in structured.json_ld_types
        } & _SCHEMA_TYPES
        if relevant:
            builder.passed("geo_schema_types", "Relevant JSON-LD types are present", ", ".join(sorted(relevant)))
        else:
            _failed(
                builder, "geo_schema_types", "Relevant JSON-LD types are present",
                "The captured JSON-LD did not describe a supported entity type.",
                observed=structured.json_ld_types, expected=sorted(_SCHEMA_TYPES),
                selector='script[type="application/ld+json"]',
                fix="Choose the schema type that matches the visible content, then add only facts you can verify.",
            )

    title = (extracted.basic.title or "").strip()
    h1 = next((heading.text for heading in seo.headings if heading.level == 1 and heading.text), "")
    tokens = set(re.findall(r"\w{3,}", title.casefold())) & set(re.findall(r"\w{3,}", h1.casefold()))
    if title and h1 and (tokens or title.casefold() == h1.casefold()):
        builder.passed("geo_entity_clarity", "Page identity is visible in the title and headings", f"Title: {title[:200]} · H1: {h1[:200]}")
    else:
        _failed(
            builder, "geo_entity_clarity", "Page identity is visible in the title and headings",
            "The title and main heading did not provide a matching page-identity signal.",
            observed={"title": title[:200], "h1": h1[:200], "structured_names": structured.entity_names},
            expected="A descriptive, consistent title and main heading", selector="title, h1",
            fix="Name the page's primary subject consistently in a descriptive title and main heading.",
        )
    structure = {
        "question_headings": signals.question_count,
        "labeled_answers": signals.labeled_answer_count,
        "list_items": signals.list_item_count,
    }
    if signals.labeled_answer_count or signals.question_count or signals.list_item_count >= 2:
        builder.passed("geo_citation_structure", "The content includes scannable answers or lists", str(structure))
    else:
        _failed(
            builder, "geo_citation_structure", "The content includes scannable answers or lists",
            "No question headings, labeled answers, or multi-item lists were captured in the rendered content.",
            observed=structure, expected="Use labeled answers or lists where useful", selector="main, article",
            fix="Where useful, organize concise answers or steps with descriptive headings and semantic lists.",
        )
    if set(signals.landmark_types) & {"main", "article"}:
        builder.passed("geo_semantic_html", "Semantic landmarks identify the main content", ", ".join(signals.landmark_types))
    else:
        _failed(
            builder, "geo_semantic_html", "Semantic landmarks identify the main content",
            "No semantic main or article landmark was observed in the rendered DOM.",
            observed=signals.landmark_types, expected=["main", "article"], selector="main, [role=main], article",
            fix="Mark the page's primary content with a main landmark or a semantic article.",
        )


def analyze(scan: ScanResults) -> GeoResult:
    url = scan.response.final_url or scan.submitted_url
    metadata = scan.audit_extras.robots_sitemap if scan.audit_extras else None
    builder = CategoryBuilder("geo", url)
    _check_llms_txt(builder, metadata)
    policies = _robots_checks(builder, metadata, url)
    _page_checks(builder, scan)
    category = add_category_fixes(validate_category_result(builder.build("Observable GEO readiness signals.")), scan)
    checked = category.passed_count + category.failed_count
    return GeoResult(
        score=category.score,
        coverage_percent=round(checked / len(category.checks) * 100, 1),
        rubric_version=RUBRIC_VERSION,
        checks=category.checks,
        issues=category.issues,
        recommendations=category.recommendations,
        crawler_policies=policies,
        pages_measured=int(checked > 0),
    )


def aggregate(pages: list[GeoResult]) -> GeoResult | None:
    if not pages:
        return None
    checks_by_id: dict[str, list[CheckResult]] = defaultdict(list)
    issues: list[Issue] = []
    recommendations: list[Recommendation] = []
    for index, page in enumerate(pages, 1):
        for check in page.checks:
            if check.check_id == "geo_llms_txt" and index != 1:
                continue
            checks_by_id[check.check_id].append(check)
        included = {
            issue.issue_id for issue in page.issues
            if index == 1 or issue.evidence.extra.get("check_id") != "geo_llms_txt"
        }
        issues.extend(
            issue.model_copy(update={"issue_id": f"{index}-{issue.issue_id}"})
            for issue in page.issues if issue.issue_id in included
        )
        recommendations.extend(
            recommendation.model_copy(update={"issue_id": f"{index}-{recommendation.issue_id}"})
            for recommendation in page.recommendations if recommendation.issue_id in included
        )
    scores = defaultdict(int)
    summarized: list[CheckResult] = []
    for group in checks_by_id.values():
        counts = defaultdict(int)
        for check in group:
            counts[check.status] += 1
            scores[check.status] += 1
        passed, failed, unavailable = (counts[status] for status in (CheckStatus.PASSED, CheckStatus.FAILED, CheckStatus.UNAVAILABLE))
        status = CheckStatus.FAILED if failed else CheckStatus.PASSED if passed else CheckStatus.UNAVAILABLE
        summarized.append(
            group[0].model_copy(update={
                "status": status, "detail": f"{passed} passed, {failed} failed, {unavailable} unavailable"
            })
        )
    measured = scores[CheckStatus.PASSED] + scores[CheckStatus.FAILED]
    total = sum(scores.values())
    return GeoResult(
        score=round(scores[CheckStatus.PASSED] / measured * 100, 1) if measured else None,
        coverage_percent=round(measured / total * 100, 1) if total else 0,
        rubric_version=RUBRIC_VERSION,
        checks=summarized,
        issues=issues,
        recommendations=recommendations,
        crawler_policies=[policy for page in pages for policy in page.crawler_policies],
        pages_measured=sum(page.pages_measured for page in pages),
    )
