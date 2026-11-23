import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from models.scan_models import ResponseInfo, ScanStatus
from scanner import browser
from scanner.browser import NavigationResult, ScanBrowserError, _load_document, _read_navigation_timing
from models.scan_models import LoadTiming
from security.url_validation import URLValidationError
from services import evaluation_service, scan_service


def _page(status=200, headers=None, html="<html><body>A public page</body></html>"):
    url = "https://example.test/page"
    return SimpleNamespace(
        url=url,
        goto=AsyncMock(return_value=SimpleNamespace(
            status=status,
            headers=headers if headers is not None else {"content-type": "text/html; charset=utf-8"},
            request=SimpleNamespace(url=url, redirected_from=None),
            body=AsyncMock(return_value=html.encode()),
        )),
        content=AsyncMock(return_value=html),
        wait_for_load_state=AsyncMock(),
    )


@pytest.mark.parametrize(
    ("status", "code"), [(403, "target_blocked"), (429, "target_rate_limited"), (503, "target_http_error")]
)
async def test_http_error_is_retained_without_extracting_page(status, code):
    page = _page(status=status)

    with pytest.raises(ScanBrowserError) as error:
        await _load_document(page, page.url)

    assert error.value.code == code
    assert error.value.response_info.status_code == status
    assert error.value.response_info.final_url == page.url
    page.content.assert_not_awaited()


@pytest.mark.parametrize(
    ("headers", "html", "code"),
    [
        ({"content-type": "application/json"}, '<html><body><pre>{"ok": true}</pre></body></html>', "target_not_html"),
        ({"cf-mitigated": "challenge"}, "<html><body>Just a moment</body></html>", "target_blocked"),
        ({}, "<html><head><title>Access Denied</title></head><body>Request blocked</body></html>", "target_blocked"),
        ({}, "<html><body><h1>JavaScript is disabled</h1>We need to verify that you're not a robot.</body></html>", "target_blocked"),
        ({}, "<html><body><template><script></script><img></template><div></div></body></html>", "target_empty"),
    ],
)
async def test_unauditable_success_responses_fail(headers, html, code):
    page = _page(headers=headers, html=html)

    with pytest.raises(ScanBrowserError) as error:
        await _load_document(page, page.url)

    assert error.value.code == code
    assert error.value.response_info.status_code == 200


async def test_preserves_simple_html_pages_with_media():
    page = _page(html='<html><body><img src="map.png" alt="Route map"></body></html>')
    _, response, _ = await _load_document(page, page.url)
    assert response.status_code == 200
    assert page.goto.await_args.kwargs["wait_until"] == "commit"
    page.wait_for_load_state.assert_awaited_once_with("domcontentloaded", timeout=0)


async def test_timeout_before_response_has_no_http_evidence():
    page = _page()
    page.goto.side_effect = PlaywrightTimeoutError("timeout")
    with pytest.raises(ScanBrowserError, match="did not return an HTML response") as error:
        await _load_document(page, page.url)
    assert error.value.code == "navigation_timeout"
    assert error.value.response_info is None


async def test_dom_timeout_retains_response_details(monkeypatch):
    page = _page()
    monkeypatch.setattr(scan_service.settings, "navigation_timeout_ms", 20)

    async def stalled_dom(*args, **kwargs):
        await asyncio.Event().wait()

    page.wait_for_load_state.side_effect = stalled_dom
    with pytest.raises(ScanBrowserError, match="responded but its HTML did not become ready") as error:
        await _load_document(page, page.url)
    assert error.value.code == "navigation_timeout"
    assert error.value.response_info.status_code == 200


async def test_capture_timeout_preserves_already_validated_html(monkeypatch):
    expected = NavigationResult(
        html="<html><body>Measured content</body></html>",
        response_info=ResponseInfo(status_code=200, final_url="https://example.test"),
        load_timing=LoadTiming(response_time_ms=45),
    )
    fake_chromium = SimpleNamespace(launch=AsyncMock(return_value=SimpleNamespace(close=AsyncMock())))

    @asynccontextmanager
    async def fake_playwright():
        yield SimpleNamespace(chromium=fake_chromium)

    async def stalled_diagnostic(*args, on_document, **kwargs):
        on_document(expected)
        await asyncio.Event().wait()

    monkeypatch.setattr(browser, "async_playwright", fake_playwright)
    monkeypatch.setattr(browser, "_scan_desktop", stalled_diagnostic)
    monkeypatch.setattr(browser.settings, "scan_timeout_s", 0.02)
    actual, screenshots, extras = await browser.run_browser_scan("scan", expected.response_info.final_url)
    assert actual is expected
    assert actual.load_timing.response_time_ms == 45
    assert not screenshots["desktop"].available
    assert extras.robots_sitemap.reason == "browser_capture_timeout"


async def test_navigation_timing_maps_first_byte_and_load_separately():
    page = SimpleNamespace(evaluate=AsyncMock(return_value={
        "response_time_ms": 56.4, "dom_content_loaded_ms": 427.3, "load_event_ms": 876.9,
    }))

    timing = await _read_navigation_timing(page)

    assert timing.response_time_ms == 56.4
    assert timing.load_event_ms == 876.9
    browser_script = page.evaluate.call_args.args[0]
    assert "response_time_ms: elapsed(nav.responseStart)" in browser_script
    assert "load_event_ms: elapsed(nav.loadEventEnd)" in browser_script


async def test_failed_main_document_cannot_be_evaluated(monkeypatch, audit_repository):
    url = "https://example.test/blocked"
    record = scan_service.ScanRecord(scan_id="blocked-scan", submitted_url=url)
    rejected = ScanBrowserError("Access denied (HTTP 403).", "target_blocked", ResponseInfo(status_code=403))
    scan_service.store_scan(record)
    monkeypatch.setattr(scan_service, "run_browser_scan", AsyncMock(side_effect=rejected))

    await scan_service._run_pipeline(record, url)

    assert record.status == ScanStatus.FAILED
    assert record.results is None
    assert record.error.code == "target_blocked"
    assert audit_repository.get_scan(record.scan_id)["http_status"] == 403
    with pytest.raises(evaluation_service.ScanNotCompletedError):
        await evaluation_service.start_evaluation(record.scan_id)


async def test_dns_validation_timeout_is_actionable(monkeypatch):
    async def stalled_lookup(*args):
        await asyncio.Event().wait()

    monkeypatch.setattr(scan_service.asyncio, "to_thread", stalled_lookup)
    monkeypatch.setattr(scan_service.settings, "dns_resolution_timeout_s", 0.001)

    with pytest.raises(URLValidationError) as error:
        await scan_service.validate_url_for_api("https://example.test")

    assert error.value.code == "dns_resolution_timeout"
