"""Core Playwright-driven scan: launches Chromium, navigates to the validated target at both
desktop and mobile viewports, and collects everything observable from that navigation —
screenshots, console output, failed requests, response/redirect info, load timing, and (Phase 3)
accessibility/typography/image/touch-target/TLS evidence captured from the same pages. Never
submits a form, clicks a link, or executes anything beyond what loading the page itself does."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TypeVar
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, Response, TimeoutError as PlaywrightTimeoutError, async_playwright

from config import settings
from models.scan_models import (
    AccessibilityAudit,
    AuditExtras,
    FailedRequest,
    ImageDiagnostics,
    LayoutSignal,
    LoadTiming,
    MixedContentInfo,
    ResponseInfo,
    RobotsSitemapInfo,
    ScreenshotResult,
    TlsCertificateInfo,
    TouchTargetSignal,
    TypographySignal,
)
from scanner.accessibility_audit import run_accessibility_audit
from scanner.network_inspector import NetworkInspector
from scanner.page_diagnostics import (
    detect_mixed_content,
    run_image_diagnostics,
    run_layout_signal,
    run_touch_target_signal,
    run_typography_signal,
)
from scanner.screenshot import public_screenshot_url, save_screenshot
from scanner.site_probe import probe_robots_and_sitemap
from scanner.site_scope import same_origin
from security.url_validation import URLValidationError, validate_browser_request

_Capture = TypeVar("_Capture")


class ScanBrowserError(Exception):
    def __init__(self, message: str, code: str, response_info: ResponseInfo | None = None):
        self.message = message
        self.code = code
        self.response_info = response_info
        super().__init__(message)


@dataclass
class NavigationResult:
    html: str
    response_info: ResponseInfo
    load_timing: LoadTiming
    console_messages: list = field(default_factory=list)
    failed_requests: list[FailedRequest] = field(default_factory=list)
    horizontal_overflow: bool | None = None
    accessibility: AccessibilityAudit = field(
        default_factory=lambda: AccessibilityAudit(available=False, reason="not_run")
    )
    tls: TlsCertificateInfo = field(default_factory=lambda: TlsCertificateInfo(available=False, reason="not_run"))
    typography: TypographySignal = field(
        default_factory=lambda: TypographySignal(available=False, reason="not_run")
    )
    images: ImageDiagnostics = field(default_factory=lambda: ImageDiagnostics(available=False, reason="not_run"))
    mixed_content: MixedContentInfo = field(default_factory=lambda: MixedContentInfo(available=False))
    layout: LayoutSignal = field(default_factory=lambda: LayoutSignal(available=False, reason="not_run"))


@dataclass
class NavigationGuard:
    failure: ScanBrowserError | None = None


async def _capture_optional(probe: Awaitable[_Capture], fallback: _Capture) -> _Capture:
    try:
        return await asyncio.wait_for(probe, timeout=settings.browser_diagnostic_timeout_s)
    except (TimeoutError, PlaywrightError):
        return fallback


async def _install_navigation_guard(
    context,
    page: Page,
    *,
    allowed_origin: str | None,
    allow_loopback_for_benchmark: bool,
) -> NavigationGuard:
    # Fetch checks each intercepted document hop, including redirects. Subresources and
    # Chromium's independent DNS still require network-level egress restrictions.
    session = await context.new_cdp_session(page)
    frame_tree = await session.send("Page.getFrameTree")
    main_frame = frame_tree["frameTree"]["frame"]["id"]
    guard = NavigationGuard()

    async def enforce_scope(event: dict) -> None:
        request_id = event["requestId"]
        request_url = event["request"]["url"]
        failure = None
        try:
            if allowed_origin is not None and not same_origin(request_url, allowed_origin):
                raise URLValidationError(
                    "The page redirected outside the audited site's origin.", "crawl_scope_blocked"
                )
            # Only the isolated benchmark can opt in to a loopback fixture.
            if not (allow_loopback_for_benchmark and urlparse(request_url).hostname in {"127.0.0.1", "localhost", "::1"}):
                await asyncio.wait_for(
                    asyncio.to_thread(validate_browser_request, request_url), timeout=settings.dns_resolution_timeout_s
                )
        except URLValidationError as exc:
            failure = ScanBrowserError(exc.message, exc.code)
        except asyncio.TimeoutError:
            failure = ScanBrowserError("DNS took too long to resolve a page hostname.", "dns_resolution_timeout")
        except Exception:
            failure = ScanBrowserError("Could not validate a page hostname.", "dns_resolution_failed")

        if failure and event.get("frameId") == main_frame:
            guard.failure = failure

        try:
            if failure is None:
                await session.send("Fetch.continueRequest", {"requestId": request_id})
            else:
                await session.send(
                    "Fetch.failRequest", {"requestId": request_id, "errorReason": "BlockedByClient"}
                )
        except PlaywrightError:
            # A timed-out navigation can close the target before the paused request settles.
            return

    session.on("Fetch.requestPaused", enforce_scope)
    await session.send("Fetch.enable", {"patterns": [{"resourceType": "Document", "requestStage": "Request"}]})
    return guard


def _validate_crawl_scope(response: ResponseInfo, allowed_origin: str | None) -> None:
    if allowed_origin and response.final_url and not same_origin(response.final_url, allowed_origin):
        raise ScanBrowserError(
            "The page redirected outside the audited site's origin.", "crawl_scope_blocked", response
        )


def _redirect_chain(response) -> list[str]:
    chain: list[str] = []
    req = response.request
    seen = set()
    while req is not None and req.url not in seen:
        seen.add(req.url)
        chain.append(req.url)
        req = req.redirected_from
    chain.reverse()
    return chain


def _validate_document_response(response: ResponseInfo) -> None:
    status = response.status_code
    if status == 429:
        raise ScanBrowserError(
            "The website rate-limited this scan (HTTP 429). Try again later.", "target_rate_limited", response
        )
    if status in (401, 403, 407, 451) or response.headers.get("cf-mitigated", "").lower() == "challenge":
        raise ScanBrowserError(
            f"The website blocked access to this page (HTTP {status}).", "target_blocked", response
        )
    if status is None or not 200 <= status < 300:
        raise ScanBrowserError(
            f"The website returned HTTP {status}. Check the URL or try again later.", "target_http_error", response
        )
    media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type and media_type not in ("text/html", "application/xhtml+xml"):
        raise ScanBrowserError(
            f"This URL returned {media_type}, so there is no HTML page to audit.", "target_not_html", response
        )


def _validate_document_content(html: str, response: ResponseInfo) -> None:
    document = BeautifulSoup(html, "html.parser")
    body = document.body
    if body is not None:
        challenge_form = body.select_one('form[action^="/cdn-cgi/challenge-platform/"], #cf-challenge-running')
        for tag in body.find_all(["script", "style", "template", "noscript"]):
            tag.extract()
        text = body.get_text(" ", strip=True)
        title = document.title.get_text(strip=True).casefold() if document.title else ""
        access_screen = (
            title in {"access denied", "request blocked", "verify you are human"}
            and len(text) <= 800
            and not body.find(["article", "nav"])
        )
        robot_screen = (
            ("verify that you're not a robot" in text.casefold() or body.select_one('form[action*="/errors/validateCaptcha"]'))
            and len(text) <= 800
            and not body.find(["article", "nav"])
        )
        if challenge_form or access_screen or robot_screen:
            raise ScanBrowserError(
                "The website returned an access or bot-verification screen instead of the page.",
                "target_blocked",
                response,
            )
        content_elements = [
            "img", "picture", "video", "audio", "canvas", "svg", "iframe", "object", "embed", "input", "button"
        ]
        if text or body.find(content_elements):
            return

    raise ScanBrowserError("The website returned an empty HTML page.", "target_empty", response)


async def _load_document(
    page: Page, url: str, *, allowed_origin: str | None = None, guard: NavigationGuard | None = None,
) -> tuple[Response, ResponseInfo, str]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.navigation_timeout_ms / 1000
    budget = f"{settings.navigation_timeout_ms / 1000:g} seconds"
    try:
        response = await page.goto(url, wait_until="commit", timeout=settings.navigation_timeout_ms)
    except PlaywrightTimeoutError as exc:
        if guard and guard.failure:
            raise guard.failure from exc
        raise ScanBrowserError(
            f"The website did not return an HTML response within {budget}.",
            "navigation_timeout",
        ) from exc
    except PlaywrightError as exc:
        message = str(exc)
        if guard and guard.failure:
            raise guard.failure from exc
        if "net::ERR_BLOCKED_BY_CLIENT" in message or "blockedbyclient" in message.lower():
            raise ScanBrowserError("Chromium blocked access to the page.", "navigation_blocked") from exc
        if "ERR_NAME_NOT_RESOLVED" in message:
            raise ScanBrowserError("Could not resolve the website's hostname.", "dns_resolution_failed") from exc
        if "ERR_CERT_" in message:
            raise ScanBrowserError("Could not verify the website's TLS certificate.", "certificate_error") from exc
        if "ERR_TIMED_OUT" in message or "ERR_CONNECTION_TIMED_OUT" in message:
            raise ScanBrowserError("The connection to the website timed out.", "navigation_timeout") from exc
        if "ERR_CONNECTION" in message or "ERR_ADDRESS_UNREACHABLE" in message:
            raise ScanBrowserError("Could not connect to the website.", "connection_failed") from exc
        raise ScanBrowserError(f"The website could not be loaded: {exc}", "navigation_failed") from exc

    if response is None:
        raise ScanBrowserError("The website did not return a response.", "no_response")

    final_url = page.url
    response_info = ResponseInfo(
        status_code=response.status,
        final_url=final_url,
        redirect_chain=_redirect_chain(response)[:-1],
        headers=dict(response.headers),
        https=final_url.startswith("https://"),
    )
    _validate_crawl_scope(response_info, allowed_origin)
    _validate_document_response(response_info)

    content_length = response_info.headers.get("content-length", "")
    if content_length.isdecimal() and len(content_length) < 20 and int(content_length) > settings.max_response_body_bytes:
        raise ScanBrowserError("The website's response was too large to process.", "response_too_large", response_info)
    try:
        async with asyncio.timeout_at(deadline):
            await page.wait_for_load_state("domcontentloaded", timeout=0)
            try:
                body = await response.body()
            except PlaywrightError:
                body = None
            if body is not None and len(body) > settings.max_response_body_bytes:
                raise ScanBrowserError("The website's response was too large to process.", "response_too_large", response_info)
            html = await page.content()
    except (TimeoutError, PlaywrightTimeoutError) as exc:
        if guard and guard.failure:
            raise guard.failure from exc
        raise ScanBrowserError(
            f"The website responded but its HTML did not become ready within {budget}.",
            "navigation_timeout", response_info,
        ) from exc
    except PlaywrightError as exc:
        if guard and guard.failure:
            raise guard.failure from exc
        raise ScanBrowserError("Could not read the website's HTML page.", "target_unreadable", response_info) from exc
    _validate_crawl_scope(response_info.model_copy(update={"final_url": page.url}), allowed_origin)
    _validate_document_content(html, response_info)
    return response, response_info, html


async def _read_navigation_timing(page: Page) -> LoadTiming:
    try:
        values = await page.evaluate("""() => {
            const nav = performance.getEntriesByType('navigation')[0];
            if (!nav) return {};
            const elapsed = (end) => end > nav.startTime ? end - nav.startTime : null;
            return {
                response_time_ms: elapsed(nav.responseStart),
                dom_content_loaded_ms: elapsed(nav.domContentLoadedEventEnd),
                load_event_ms: elapsed(nav.loadEventEnd),
            };
        }""")
    except PlaywrightError:
        return LoadTiming()
    return LoadTiming(**values)


async def run_browser_scan(
    scan_id: str,
    url: str,
    *,
    allow_loopback_for_benchmark: bool = False,
    allowed_origin: str | None = None,
    site_metadata: RobotsSitemapInfo | None = None,
    on_stage: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[NavigationResult, dict[str, ScreenshotResult], AuditExtras]:
    screenshots: dict[str, ScreenshotResult] = {}
    navigation_result: NavigationResult | None = None
    mobile_result = MobileScanResult(
        touch_targets=TouchTargetSignal(available=False, reason="not_run"),
        touch_targets_tablet=TouchTargetSignal(available=False, reason="not_run"),
    )

    def record_document(result: NavigationResult) -> None:
        nonlocal navigation_result
        navigation_result = result

    capture_timed_out = False
    try:
        async with asyncio.timeout(settings.scan_timeout_s), async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            try:
                if on_stage:
                    await on_stage("loading")
                await _scan_desktop(
                    browser, scan_id, url, screenshots,
                    allow_loopback_for_benchmark=allow_loopback_for_benchmark, allowed_origin=allowed_origin,
                    on_stage=on_stage, on_document=record_document,
                )
                try:
                    async with asyncio.timeout(settings.mobile_capture_timeout_s):
                        mobile_result = await _scan_mobile(
                            browser, scan_id, url, screenshots,
                            allow_loopback_for_benchmark=allow_loopback_for_benchmark, allowed_origin=allowed_origin,
                        )
                except TimeoutError:
                    touch_unavailable = TouchTargetSignal(available=False, reason="mobile_capture_timeout")
                    mobile_result = MobileScanResult(touch_unavailable, touch_unavailable)
                    screenshots.setdefault("mobile", ScreenshotResult(available=False, reason="Mobile capture timed out."))
            finally:
                await _capture_optional(browser.close(), None)
    except TimeoutError as exc:
        if navigation_result is None:
            raise ScanBrowserError(
                f"Page evidence collection exceeded the {settings.scan_timeout_s:g}-second scan limit.", "scan_timeout"
            ) from exc
        capture_timed_out = True
        for viewport in ("desktop", "mobile"):
            screenshots.setdefault(viewport, ScreenshotResult(available=False, reason="Browser capture timed out."))
    except PlaywrightError as exc:
        raise ScanBrowserError(f"Could not launch or control the browser: {exc}", "browser_launch_failed") from exc

    if navigation_result is None:
        raise ScanBrowserError("Scan produced no result.", "unknown_browser_error")

    if on_stage:
        await on_stage("network")
    if site_metadata is not None:
        robots_sitemap = site_metadata
    elif capture_timed_out:
        robots_sitemap = RobotsSitemapInfo(available=False, reason="browser_capture_timeout")
    elif settings.site_probe_enabled:
        robots_sitemap = await probe_robots_and_sitemap(
            navigation_result.response_info.final_url or url,
            allow_loopback_for_benchmark=allow_loopback_for_benchmark,
            include_llms=True,
        )
    else:
        robots_sitemap = RobotsSitemapInfo(available=False, reason="site_probe_disabled")

    audit_extras = AuditExtras(
        accessibility=navigation_result.accessibility,
        tls=navigation_result.tls,
        typography=navigation_result.typography,
        images=navigation_result.images,
        touch_targets=mobile_result.touch_targets,
        touch_targets_tablet=mobile_result.touch_targets_tablet,
        robots_sitemap=robots_sitemap,
        mixed_content=navigation_result.mixed_content,
        layout=navigation_result.layout,
    )

    return navigation_result, screenshots, audit_extras


async def _scan_desktop(
    browser, scan_id: str, url: str, screenshots: dict[str, ScreenshotResult], *,
    allow_loopback_for_benchmark: bool = False, allowed_origin: str | None = None,
    on_stage: Callable[[str], Awaitable[None]] | None = None,
    on_document: Callable[[NavigationResult], None],
) -> NavigationResult:
    width, height = settings.desktop_viewport
    context = await browser.new_context(
        viewport={"width": width, "height": height},
        service_workers="block",
    )
    inspector = NetworkInspector()
    page = await context.new_page()
    inspector.attach(page)

    guard = await _install_navigation_guard(
        context, page, allowed_origin=allowed_origin, allow_loopback_for_benchmark=allow_loopback_for_benchmark,
    )

    response, response_info, html = await _load_document(page, url, allowed_origin=allowed_origin, guard=guard)
    result = NavigationResult(
        html=html,
        response_info=response_info,
        load_timing=LoadTiming(),
        console_messages=inspector.console_messages,
        failed_requests=inspector.failed_requests,
        mixed_content=detect_mixed_content(html, response_info.final_url or url),
    )
    on_document(result)

    if on_stage:
        await on_stage("capturing")
    result.load_timing = await _capture_optional(_read_navigation_timing(page), result.load_timing)
    result.horizontal_overflow = await _capture_optional(page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth + 1"
    ), None)

    try:
        screenshot_bytes = await page.screenshot(type="png", timeout=settings.screenshot_timeout_ms)
        save_screenshot(scan_id, "desktop", screenshot_bytes)
        screenshots["desktop"] = ScreenshotResult(
            available=True, path=f"{scan_id}-desktop.png", url=public_screenshot_url(scan_id, "desktop"),
            width=width, height=height,
        )
    except (PlaywrightError, OSError) as exc:
        screenshots["desktop"] = ScreenshotResult(available=False, reason=str(exc))

    try:
        details = await _capture_optional(response.security_details(), None)
        if details:
            result.tls = TlsCertificateInfo(
                available=True,
                protocol=details.get("protocol"),
                issuer=details.get("issuer"),
                valid_from=details.get("validFrom"),
                valid_to=details.get("validTo"),
                subject_name=details.get("subjectName"),
            )
    except Exception:  # noqa: BLE001 — TLS detail capture is best-effort, never fatal to the scan
        pass

    result.accessibility = await _capture_optional(
        run_accessibility_audit(page), AccessibilityAudit(available=False, reason="capture_unavailable")
    )
    result.typography = await _capture_optional(
        run_typography_signal(page), TypographySignal(available=False, reason="capture_unavailable")
    )
    result.images = await _capture_optional(
        run_image_diagnostics(page), ImageDiagnostics(available=False, reason="capture_unavailable")
    )
    result.layout = await _capture_optional(
        run_layout_signal(page), LayoutSignal(available=False, reason="capture_unavailable")
    )
    result.load_timing = await _capture_optional(_read_navigation_timing(page), result.load_timing)

    await _capture_optional(context.close(), None)
    return result


@dataclass
class MobileScanResult:
    touch_targets: TouchTargetSignal
    touch_targets_tablet: TouchTargetSignal


async def _scan_mobile(
    browser, scan_id: str, url: str, screenshots: dict[str, ScreenshotResult], *,
    allow_loopback_for_benchmark: bool = False, allowed_origin: str | None = None,
) -> MobileScanResult:
    width, height = settings.mobile_viewport
    context = await browser.new_context(
        viewport={"width": width, "height": height},
        is_mobile=True,
        has_touch=True,
        service_workers="block",
        user_agent=(
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
        ),
    )
    page = await context.new_page()

    guard = await _install_navigation_guard(
        context, page, allowed_origin=allowed_origin, allow_loopback_for_benchmark=allow_loopback_for_benchmark,
    )

    touch_targets = TouchTargetSignal(available=False, reason="navigation_failed")
    touch_targets_tablet = TouchTargetSignal(available=False, reason="navigation_failed")
    try:
        await _load_document(page, url, allowed_origin=allowed_origin, guard=guard)
        screenshot_bytes = await page.screenshot(type="png", timeout=settings.screenshot_timeout_ms)
        save_screenshot(scan_id, "mobile", screenshot_bytes)
        screenshots["mobile"] = ScreenshotResult(
            available=True, path=f"{scan_id}-mobile.png", url=public_screenshot_url(scan_id, "mobile"),
            width=width, height=height,
        )
        touch_targets = await run_touch_target_signal(page)

        # Tablet re-measurement reuses this same loaded page via a viewport resize — a relayout,
        # not a second navigation — so "multiple viewport sizes" coverage costs no extra request.
        tablet_width, tablet_height = settings.tablet_viewport
        try:
            await page.set_viewport_size({"width": tablet_width, "height": tablet_height})
            touch_targets_tablet = await run_touch_target_signal(page)
        except PlaywrightError as exc:
            touch_targets_tablet = TouchTargetSignal(available=False, reason=f"viewport_resize_failed: {exc}"[:300])
    except (PlaywrightError, ScanBrowserError, URLValidationError, OSError) as exc:
        screenshots["mobile"] = ScreenshotResult(available=False, reason=str(exc)[:300])
    finally:
        await _capture_optional(context.close(), None)

    return MobileScanResult(touch_targets=touch_targets, touch_targets_tablet=touch_targets_tablet)
