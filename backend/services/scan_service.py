from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, TypeVar
from urllib.parse import urlsplit

from config import settings
from models.scan_models import (
    ExtractedData,
    LighthouseRun,
    ResponseInfo,
    RobotsSitemapInfo,
    ScanError,
    ScanResults,
    ScanStatus,
    TechnicalInfo,
)
from persistence.repository import repository
from scanner import page_extractor
from scanner.browser import NavigationResult, ScanBrowserError, run_browser_scan
from scanner.lighthouse import run_lighthouse
from security.url_validation import URLValidationError, ValidatedTarget, validate_public_url

_PIPELINE_STAGES = {
    "validating": ("Validating URL", 5),
    "launching": ("Launching browser", 15),
    "loading": ("Loading page", 30),
    "capturing": ("Capturing screenshots", 45),
    "network": ("Checking site metadata", 55),
    "extracting": ("Extracting page content", 68),
    "lighthouse_desktop": ("Running Lighthouse audit (desktop)", 82),
    "lighthouse_mobile": ("Running Lighthouse audit (mobile)", 94),
    "finalizing": ("Finalizing results", 100),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ScanRecord:
    scan_id: str
    submitted_url: str
    status: ScanStatus = ScanStatus.QUEUED
    progress: int = 0
    current_stage: str = "Queued"
    error: ScanError | None = None
    results: ScanResults | None = None
    started_at: str = field(default_factory=_now)
    completed_at: str | None = None
    audit_id: str | None = None
    response_info: ResponseInfo | None = None


_semaphore = asyncio.Semaphore(settings.max_concurrent_scans)
_scan_jobs: set[asyncio.Task[Any]] = set()
_JobResult = TypeVar("_JobResult")


class ScanCapacityError(Exception):
    pass


def start_scan_job(run: Callable[[], Coroutine[Any, Any, _JobResult]]) -> asyncio.Task[_JobResult]:
    """Admit a single-page or whole-site job, holding its slot until it finishes."""
    if len(_scan_jobs) >= settings.max_pending_scan_jobs:
        raise ScanCapacityError("The scanner is busy. Please try again shortly.")

    task = asyncio.create_task(run())
    _scan_jobs.add(task)
    task.add_done_callback(_scan_jobs.discard)
    return task


def get_scan(scan_id: str) -> ScanRecord | None:
    stored = repository.get_scan(scan_id)
    if stored is None:
        return None
    return ScanRecord(
        scan_id=stored["scan_id"], submitted_url=stored["submitted_url"], status=ScanStatus(stored["status"]),
        progress=stored["progress"], current_stage=stored["current_stage"], started_at=stored["started_at"],
        completed_at=stored["completed_at"], audit_id=stored["audit_id"],
        error=ScanError.model_validate(stored["error"]) if stored["error"] else None,
        results=ScanResults.model_validate(stored["result"]) if stored["result"] else None,
        response_info=ResponseInfo.model_validate(stored["response_info"]) if stored["response_info"] else None,
    )


def store_scan(record: ScanRecord, *, new_audit: dict[str, Any] | None = None) -> None:
    response = record.results.response if record.results else record.response_info
    repository.save_scan({
        "scan_id": record.scan_id, "audit_id": record.audit_id, "submitted_url": record.submitted_url,
        "final_url": response.final_url if response else None, "http_status": response.status_code if response else None,
        "status": record.status.value, "progress": record.progress, "current_stage": record.current_stage,
        "started_at": record.started_at, "completed_at": record.completed_at,
        "error": record.error.model_dump(mode="json") if record.error else None,
        "response_info": response.model_dump(mode="json") if response else None,
        "result": record.results.model_dump(mode="json") if record.results else None,
    }, new_audit=new_audit)


def legacy_audit(
    audit_id: str, url: str, mode: str, max_pages: int, created_at: str, current_stage: str = "Queued",
) -> dict[str, Any]:
    return {
        "audit_id": audit_id, "target_url": url, "domain": (urlsplit(url).hostname or "").rstrip("."),
        "mode": mode, "max_pages": max_pages, "status": "queued", "progress": 0,
        "current_stage": current_stage, "created_at": created_at,
    }


def register_completed_scan(results: ScanResults, *, audit_id: str | None = None) -> None:
    """Expose a crawl's completed page scan through the standard scan routes."""
    store_scan(ScanRecord(
        scan_id=results.scan_id,
        submitted_url=results.submitted_url,
        status=ScanStatus.COMPLETED,
        progress=100,
        current_stage="Completed",
        results=results,
        started_at=results.started_at,
        completed_at=results.completed_at,
        audit_id=audit_id,
    ))


def register_failed_scan(
    scan_id: str, url: str, code: str, message: str, *,
    audit_id: str | None = None, response_info: ResponseInfo | None = None,
) -> None:
    record = ScanRecord(scan_id=scan_id, submitted_url=url, audit_id=audit_id, response_info=response_info)
    _fail(record, code, message)
    store_scan(record)


async def validate_url_for_api(raw_url: str) -> ValidatedTarget:
    """Runs the (blocking, DNS-resolving) validator off the event loop. Raises URLValidationError."""
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(validate_public_url, raw_url), timeout=settings.dns_resolution_timeout_s
        )
    except asyncio.TimeoutError as exc:
        raise URLValidationError("The website's hostname took too long to resolve.", "dns_resolution_timeout") from exc


def start_scan(validated: ValidatedTarget, audit_id: str | None = None) -> ScanRecord:
    scan_id = uuid.uuid4().hex[:16]
    record = ScanRecord(scan_id=scan_id, submitted_url=validated.url, audit_id=audit_id or scan_id)
    task = start_scan_job(lambda: _run_pipeline(record, validated.url))
    new_audit = None if audit_id is not None else legacy_audit(scan_id, validated.url, "single", 1, record.started_at)
    try:
        store_scan(record, new_audit=new_audit)
    except Exception:
        task.cancel()
        raise
    return record


async def run_single_audit(validated: ValidatedTarget, audit_id: str) -> ScanRecord:
    """Run an already-admitted audit through the same page pipeline as the legacy scan API."""
    record = ScanRecord(scan_id=uuid.uuid4().hex[:16], submitted_url=validated.url, audit_id=audit_id)
    await asyncio.to_thread(store_scan, record)
    await _run_pipeline(record, validated.url)
    return record


async def _set_stage(record: ScanRecord, key: str) -> None:
    stage, progress = _PIPELINE_STAGES[key]
    record.status = ScanStatus.RUNNING
    record.current_stage = stage
    record.progress = progress
    await asyncio.to_thread(store_scan, record)
    if record.audit_id is not None:
        await asyncio.to_thread(
            repository.update_audit, record.audit_id, status="running", progress=min(progress, 95), current_stage=stage,
        )


def _fail(record: ScanRecord, code: str, message: str) -> None:
    record.status = ScanStatus.FAILED
    record.current_stage = "Scan failed"
    record.error = ScanError(code=code, message=message)
    record.completed_at = _now()


async def _execute_scan(
    scan_id: str, url: str, started_at: str, on_stage: Callable[[str], Awaitable[None]] | None = None,
    *, allowed_origin: str | None = None, site_metadata: RobotsSitemapInfo | None = None,
) -> ScanResults:
    """The actual scan: browser capture, extraction, optional Lighthouse. Shared by the
    single-page pipeline below (which reports granular progress via `on_stage`, polled by the
    scanning UI) and the multi-page website crawler (`website_evaluation_service.py`, which
    tracks progress at the page level instead and passes `on_stage=None`). Raises
    `URLValidationError`/`ScanBrowserError` on failure — callers decide how to record that."""

    async def stage(key: str) -> None:
        if on_stage:
            await on_stage(key)

    await stage("launching")
    browser_options = {}
    if allowed_origin is not None:
        browser_options["allowed_origin"] = allowed_origin
    if site_metadata is not None:
        browser_options["site_metadata"] = site_metadata
    if on_stage is not None:
        browser_options["on_stage"] = on_stage
    nav_result, screenshots, audit_extras = await run_browser_scan(scan_id, url, **browser_options)

    await stage("extracting")
    extracted = _build_extracted_data(nav_result, url)

    lighthouse: dict[str, LighthouseRun] = {}
    if settings.lighthouse_enabled:
        await stage("lighthouse_desktop")
        lighthouse["desktop"] = await run_lighthouse(nav_result.response_info.final_url or url, "desktop")
        if settings.lighthouse_mobile_enabled:
            await stage("lighthouse_mobile")
            lighthouse["mobile"] = await run_lighthouse(nav_result.response_info.final_url or url, "mobile")

    await stage("finalizing")
    return ScanResults(
        scan_id=scan_id,
        submitted_url=url,
        extracted=extracted,
        screenshots=screenshots,
        lighthouse=lighthouse,
        console_messages=nav_result.console_messages,
        response=nav_result.response_info,
        load_timing=nav_result.load_timing,
        audit_extras=audit_extras,
        started_at=started_at,
        completed_at=_now(),
    )


async def run_scan_for_url(
    scan_id: str, url: str, *, allowed_origin: str | None = None, site_metadata: RobotsSitemapInfo | None = None,
) -> ScanResults:
    """Public entrypoint for callers that just want a completed scan with no progress UI and no
    `ScanRecord` bookkeeping — currently only the website crawler. Bounded by the same
    concurrency semaphore as the single-page pipeline, so a multi-page crawl can't bypass the
    `max_concurrent_scans` limit by going around `start_scan`."""
    async with _semaphore:
        options = {}
        if allowed_origin is not None:
            options["allowed_origin"] = allowed_origin
        if site_metadata is not None:
            options["site_metadata"] = site_metadata
        return await _execute_scan(scan_id, url, _now(), **options)


async def _run_pipeline(record: ScanRecord, url: str) -> None:
    async with _semaphore:
        try:
            record.results = await _execute_scan(
                record.scan_id, url, record.started_at, on_stage=lambda key: _set_stage(record, key)
            )
            record.status = ScanStatus.COMPLETED
            record.progress = 100
            record.current_stage = "Completed"
            record.completed_at = _now()

        except URLValidationError as exc:
            _fail(record, exc.code, exc.message)
        except ScanBrowserError as exc:
            record.response_info = exc.response_info
            message = exc.message
            if exc.code in {"navigation_timeout", "scan_timeout"}:
                message = f"Single Page audit timed out. {message}"
            _fail(record, exc.code, message)
        except Exception as exc:  # noqa: BLE001 — last-resort guard so a scan always resolves to failed, never hangs
            _fail(record, "unexpected_error", f"The scan failed unexpectedly: {exc}")
        await asyncio.to_thread(store_scan, record)
        if record.audit_id == record.scan_id:
            await asyncio.to_thread(
                repository.update_audit, record.audit_id, status=record.status.value, progress=record.progress,
                current_stage=record.current_stage, completed_at=record.completed_at,
                error=record.error.model_dump(mode="json") if record.error else None,
            )


def _build_extracted_data(nav: NavigationResult, submitted_url: str) -> ExtractedData:
    basic = page_extractor.extract_basic_info(nav.html, submitted_url, nav.response_info.final_url or submitted_url)
    seo = page_extractor.extract_seo_info(nav.html, nav.response_info.final_url or submitted_url)
    content = page_extractor.extract_content_info(nav.html, seo)
    ux = page_extractor.extract_ux_info(nav.html, nav.horizontal_overflow)
    page_signals = page_extractor.extract_page_signals(nav.html)

    from bs4 import BeautifulSoup  # local import avoids cross-module coupling for a tiny count

    soup = BeautifulSoup(nav.html, "html.parser")
    technical = TechnicalInfo(
        https=nav.response_info.https,
        status_code=nav.response_info.status_code,
        was_redirected=len(nav.response_info.redirect_chain) > 0,
        redirect_count=len(nav.response_info.redirect_chain),
        response_headers=nav.response_info.headers,
        image_count=len(soup.find_all("img")),
        script_count=len(soup.find_all("script")),
        stylesheet_count=len(soup.find_all("link", rel="stylesheet")),
        failed_requests=nav.failed_requests,
    )

    return ExtractedData(
        basic=basic, seo=seo, content=content, technical=technical, ux=ux, page_signals=page_signals
    )
