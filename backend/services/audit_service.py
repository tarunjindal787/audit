from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from models.scan_models import ScanStatus
from persistence.repository import repository
from security.url_validation import ValidatedTarget
from services import evaluation_service, scan_service, website_evaluation_service
from services.scoring_engine import SCORING_CONFIG_VERSION

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_audit(target: ValidatedTarget, workspace_hash: str, mode: str, max_pages: int) -> dict:
    return {
        "audit_id": uuid.uuid4().hex,
        "workspace_hash": workspace_hash,
        "target_url": target.url,
        "domain": target.hostname,
        "mode": mode,
        "max_pages": max_pages if mode == "crawl" else 1,
        "status": "queued",
        "progress": 0,
        "current_stage": "Queued",
        "created_at": _now(),
        "scoring_config_version": SCORING_CONFIG_VERSION,
    }


def public_audit(record: dict, *, include_result: bool = False) -> dict:
    result = record.get("result")
    public = {key: value for key, value in record.items() if key not in {"workspace_hash", "result"}}
    pages = (result.get("pages") or []) if result else []
    public["scan_id"] = (result.get("scan_id") or (pages[0].get("scan_id") if pages else None)) if result else None
    if include_result:
        public["result"] = result
    return public


async def _finish_failure(audit_id: str, error: dict, result: dict | None = None) -> None:
    await asyncio.to_thread(
        repository.update_audit,
        audit_id,
        status="failed",
        current_stage="Audit failed",
        completed_at=_now(),
        error=error,
        result=result,
    )


async def _run_audit(record: dict, target: ValidatedTarget) -> None:
    audit_id = record["audit_id"]
    try:
        await asyncio.to_thread(
            repository.update_audit, audit_id, status="running", progress=5, current_stage="Starting audit"
        )
        if record["mode"] == "crawl":
            result = await website_evaluation_service.start_website_evaluation(
                target.url, record["max_pages"], audit_id=audit_id
            )
        else:
            scan = await scan_service.run_single_audit(target, audit_id)
            if scan.status != ScanStatus.COMPLETED:
                error = scan.error.model_dump(mode="json") if scan.error else {
                    "code": "scan_failed",
                    "message": "The page could not be scanned.",
                }
                await _finish_failure(audit_id, error, {"scan_id": scan.scan_id})
                return
            await asyncio.to_thread(
                repository.update_audit, audit_id, progress=95, current_stage="Evaluating scan evidence"
            )
            result = await evaluation_service.start_evaluation(scan.scan_id)

        payload = result.model_dump(mode="json")
        if payload["status"] != "completed":
            error = payload.get("error")
            await _finish_failure(
                audit_id,
                error if isinstance(error, dict) else {
                    "code": payload.get("error_code") or "evaluation_failed",
                    "message": error or "The audit could not be completed.",
                },
                payload,
            )
            return

        geo = payload.get("geo") or {}
        await asyncio.to_thread(
            repository.update_audit,
            audit_id,
            status="completed",
            progress=100,
            current_stage="Completed with partial crawl coverage" if payload.get("crawl_timed_out") else "Completed",
            completed_at=payload.get("completed_at") or _now(),
            overall_score=payload.get("overall_score"),
            score_coverage_percent=payload.get("score_coverage_percent"),
            scoring_config_version=payload.get("scoring_config_version", SCORING_CONFIG_VERSION),
            geo_score=geo.get("score"),
            geo_rubric_version=geo.get("rubric_version"),
            result=payload,
        )
    except Exception:
        logger.exception("Audit %s failed", audit_id)
        await _finish_failure(audit_id, {"code": "audit_failed", "message": "The audit could not be completed. Try again."})


async def _submit(records: list[dict], targets: list[ValidatedTarget], comparison: dict | None = None) -> None:
    saved = asyncio.Event()
    tasks = []

    async def run_when_saved(record: dict, target: ValidatedTarget) -> None:
        await saved.wait()
        await _run_audit(record, target)

    try:
        for record, target in zip(records, targets, strict=True):
            tasks.append(scan_service.start_scan_job(lambda row=record, url=target: run_when_saved(row, url)))
        await asyncio.to_thread(repository.create_audits, records, comparison)
    except BaseException:
        for task in tasks:
            task.cancel()
        raise
    saved.set()


async def submit_audit(target: ValidatedTarget, workspace_hash: str, mode: str, max_pages: int) -> dict:
    record = _new_audit(target, workspace_hash, mode, max_pages)
    await _submit([record], [target])
    return public_audit(record)


async def submit_comparison(
    primary: ValidatedTarget, competitor: ValidatedTarget, workspace_hash: str, mode: str, max_pages: int
) -> dict:
    records = [_new_audit(target, workspace_hash, mode, max_pages) for target in (primary, competitor)]
    comparison = {
        "comparison_id": uuid.uuid4().hex,
        "workspace_hash": workspace_hash,
        "primary_audit_id": records[0]["audit_id"],
        "competitor_audit_id": records[1]["audit_id"],
        "created_at": _now(),
    }
    await _submit(records, [primary, competitor], comparison)
    return public_comparison(comparison)


def public_comparison(comparison: dict) -> dict:
    return {key: value for key, value in comparison.items() if key != "workspace_hash"}
