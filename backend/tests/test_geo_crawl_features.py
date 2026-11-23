from __future__ import annotations

import asyncio

from models.evaluation_models import CheckStatus
from models.scan_models import RobotsSitemapInfo
from models.website_models import PageEvaluationSummary
from scanner.page_extractor import extract_basic_info, extract_seo_info
from scanner.robots import blocks_default_crawling, policy_for_path
from services import website_evaluation_service
from services.analyzers import geo_analyzer
from services.site_crawler import CrawlFrontier
from services.site_findings import duplicate_metadata, redirect_findings
from tests.conftest import make_scan_results


def test_rules_combine_groups_and_match_the_encoded_path():
    text = (
        "User-agent: *\nAllow: /\n"
        "User-agent: OAI-SearchBot\nDisallow: /search/*\nAllow: /search/links\n"
        "User-agent: OAI-SearchBot\nDisallow: /search/links\nDisallow: /caf%C3%A9$\n"
    )
    assert not policy_for_path(text, "OAI-SearchBot", "https://example.test/search/office")[0]
    assert policy_for_path(text, "OAI-SearchBot", "https://example.test/search/links")[0]
    assert not policy_for_path(text, "OAI-SearchBot", "https://example.test/café")[0]
    assert policy_for_path(text, "PerplexityBot", "https://example.test/search/office")[0]


def test_geo_reports_evidence_separately_from_training_choices():
    url = "https://example.test/public"
    scan = make_scan_results(url=url)
    html = """
      <html><head><title>Public information</title>
        <script type="application/ld+json">{
          "@graph": [{"@type": ["Organization", "FAQPage"], "name": "Sample Organization"}]
        }</script>
        <script type="application/ld+json">{</script>
      </head><body><main><h1>Public information</h1>
        <h2>What is available?</h2><ol><li>About</li><li>Contact</li></ol>
      </main></body></html>
    """
    scan.extracted.basic = extract_basic_info(html, url, url)
    scan.extracted.seo = extract_seo_info(html, url)
    scan.audit_extras.robots_sitemap = RobotsSitemapInfo(
        available=True,
        robots_txt_status=200,
        robots_txt="User-agent: GPTBot\nDisallow: /\nUser-agent: OAI-SearchBot\nDisallow: /public\n",
        llms_txt_status=200,
        llms_txt="# Sample Organization\n\n## Pages\n- [Public information](https://example.test/public)",
    )
    geo = geo_analyzer.analyze(scan)
    checks = {check.check_id: check.status for check in geo.checks}
    assert checks["geo_llms_txt"] == CheckStatus.PASSED
    assert checks["geo_json_ld"] == CheckStatus.FAILED
    assert checks["geo_schema_types"] == CheckStatus.PASSED
    assert checks["geo_search_access:OAI-SearchBot"] == CheckStatus.FAILED
    assert all("GPTBot" not in check_id for check_id in checks)
    assert any(item.agent == "GPTBot" and item.status == "blocked" for item in geo.crawler_policies)
    assert not blocks_default_crawling(scan.audit_extras.robots_sitemap.robots_txt)
    assert scan.extracted.seo.structured_data.invalid_blocks == 1
    assert geo.coverage_percent == 100
    assert geo.recommendations
    for rec in geo.recommendations:
        assert rec.check_id and rec.affected_urls and rec.evidence and rec.fix
        issue = next(item for item in geo.issues if item.issue_id == rec.issue_id)
        assert issue.fix == rec.fix


def test_unavailable_geo_evidence_stays_unscored():
    scan = make_scan_results()
    scan.extracted = scan.audit_extras = None
    result = geo_analyzer.analyze(scan)
    assert result.score is None
    assert result.coverage_percent == 0
    assert not result.issues


def test_discovery_and_sitewide_issues_preserve_distinct_pages():
    root = "https://example.test/"
    first_url, second_url = root + "item?sku=1", root + "item?sku=2"
    frontier = CrawlFrontier(root)
    frontier.add([first_url, second_url, first_url + "#details", "https://sibling.example.test/item"])
    assert frontier.take(15) == [first_url, second_url]

    first, second = make_scan_results(url=first_url), make_scan_results(url=second_url)
    first.extracted.basic.title = "Shared page title"
    second.extracted.basic.title = "shared  page Title"
    alias = root + "old"
    first.response.redirect_chain = [alias, root + "middle"]
    findings = duplicate_metadata([(first_url, first), (alias, first), (second_url, second)])
    title = next(item for item in findings if item.check_id == "duplicate_title")
    assert title.affected_pages == [first_url, second_url]
    assert title.evidence.observed_value[first_url] == "Shared page title"
    assert title.fix is not None
    redirect = redirect_findings([(alias, first.response)])[0]
    assert redirect.issue.evidence.observed_value == [*first.response.redirect_chain, first_url]
    assert redirect.issue.fix is not None


async def test_breadth_first_crawl_applies_page_and_concurrency_limits(monkeypatch):
    root = "https://example.test/"
    first = root + "catalog"
    paths = [root + f"item/{index}" for index in range(30)]
    metadata = RobotsSitemapInfo(
        available=True, robots_txt_status=200,
        robots_txt="User-agent: *\nDisallow: /item/0$\n",
    )
    homepage_scan = make_scan_results(url=root)
    homepage_scan.audit_extras.robots_sitemap = metadata
    homepage_scan.extracted.seo.internal_link_urls = [first]
    homepage = website_evaluation_service._PageAudit(
        PageEvaluationSummary(url=root, scan_id="homepage", status="completed"),
        scan=homepage_scan,
    )
    active = 0
    high_watermark = 0
    scanned = []

    async def scan_page(url, *, audit_id, allowed_origin, site_metadata):
        nonlocal active, high_watermark
        assert audit_id == "test-site" and allowed_origin == root and site_metadata is metadata
        active += 1
        high_watermark = max(high_watermark, active)
        await asyncio.sleep(0)
        scanned.append(url)
        scan = make_scan_results(url=url)
        if url == first:
            scan.extracted.seo.internal_link_urls = paths
        active -= 1
        return website_evaluation_service._PageAudit(
            PageEvaluationSummary(url=url, scan_id=str(len(scanned)), status="completed"),
            scan=scan,
        )

    monkeypatch.setattr(website_evaluation_service, "_scan_and_evaluate", scan_page)
    monkeypatch.setattr(website_evaluation_service.settings, "max_concurrent_scans", 2)
    deadline = asyncio.get_running_loop().time() + 10
    pages, _, timed_out = await website_evaluation_service._crawl_discovered_pages(homepage, root, 15, "test-site", deadline)
    assert len(pages) == 15
    assert not timed_out
    assert scanned == [first, *paths[1:14]]
    assert high_watermark == 2


async def test_crawl_deadline_keeps_completed_pages_and_cancels_pending_work(monkeypatch):
    root = "https://example.test/"
    fast, slow = root + "fast", root + "slow"
    homepage_scan = make_scan_results(url=root)
    homepage_scan.extracted.seo.internal_link_urls = [fast, slow]
    homepage = website_evaluation_service._PageAudit(
        PageEvaluationSummary(url=root, scan_id="homepage", status="completed"), scan=homepage_scan,
    )
    cancelled = asyncio.Event()

    async def scan_page(url, **_):
        if url == slow:
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        return website_evaluation_service._PageAudit(PageEvaluationSummary(url=url, scan_id="fast", status="completed"))

    monkeypatch.setattr(website_evaluation_service, "_scan_and_evaluate", scan_page)
    monkeypatch.setattr(website_evaluation_service.settings, "max_concurrent_scans", 2)
    deadline = asyncio.get_running_loop().time() + 0.2
    pages, discovered, timed_out = await website_evaluation_service._crawl_discovered_pages(
        homepage, root, 15, "test-site", deadline,
    )
    assert timed_out and cancelled.is_set()
    assert discovered == 3
    assert [page.summary.url for page in pages] == [root, fast]
