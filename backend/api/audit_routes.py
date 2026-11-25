from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from persistence.repository import repository
from security.url_validation import URLValidationError, ValidatedTarget
from services import audit_service, competitor_comparison, report_export, scan_service

router = APIRouter(prefix="/api", tags=["audits"])
logger = logging.getLogger(__name__)
AuditMode = Literal["single", "crawl"]
AuditUrl = Annotated[str, Field(min_length=1, max_length=2048)]


class AuditOptions(BaseModel):
    mode: AuditMode = "single"
    max_pages: int = Field(default=150, ge=1, le=150)


class AuditRequest(AuditOptions):
    url: AuditUrl


class ComparisonRequest(AuditOptions):
    primary_url: AuditUrl
    competitor_url: AuditUrl


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _workspace(response: Response, key: Annotated[str | None, Header(alias="X-Audit-Workspace")] = None) -> str:
    if key is None or re.fullmatch(r"[A-Za-z0-9_-]{24,128}", key) is None:
        raise _error(401, "audit_workspace_required", "Open this audit from the browser workspace that started it.")
    response.headers["Cache-Control"] = "private, no-store"
    return hashlib.sha256(key.encode("ascii")).hexdigest()


Workspace = Annotated[str, Depends(_workspace)]


async def _validate(raw_url: str) -> ValidatedTarget:
    try:
        address = urlsplit(raw_url.strip())
        if address.username is not None or address.password is not None:
            raise _error(400, "url_credentials", "Enter a public website URL without credentials.")
        _ = address.port
        return await scan_service.validate_url_for_api(raw_url)
    except URLValidationError as exc:
        raise _error(400, exc.code, exc.message) from exc
    except ValueError as exc:
        raise _error(400, "invalid_url", "Enter a valid public HTTP or HTTPS website URL.") from exc


async def _load_audit(audit_id: str, workspace: str) -> dict:
    record = await asyncio.to_thread(repository.get_audit, audit_id, workspace)
    if record is None:
        raise _error(404, "audit_not_found", "This audit was not found in your workspace.")
    return record


def _domain(value: str | None) -> str | None:
    if value is None:
        return None
    candidate = value.strip()
    try:
        hostname = urlsplit(candidate if "://" in candidate else f"//{candidate}").hostname
    except ValueError as exc:
        raise _error(400, "invalid_domain", "Enter a valid domain for history.") from exc
    if not hostname:
        raise _error(400, "invalid_domain", "Enter a valid domain for history.")
    return hostname.rstrip(".").lower()


@router.post("/audits", status_code=202)
async def start_audit(payload: AuditRequest, workspace: Workspace) -> dict:
    target = await _validate(payload.url)
    try:
        return await audit_service.submit_audit(target, workspace, payload.mode, payload.max_pages)
    except scan_service.ScanCapacityError as exc:
        raise _error(503, "scan_capacity_reached", str(exc)) from exc


@router.get("/audits/{audit_id}/status")
async def audit_status(audit_id: str, workspace: Workspace) -> dict:
    return audit_service.public_audit(await _load_audit(audit_id, workspace))


@router.get("/audits/{audit_id}")
async def audit_detail(audit_id: str, workspace: Workspace) -> dict:
    return audit_service.public_audit(await _load_audit(audit_id, workspace), include_result=True)


@router.post("/comparisons", status_code=202)
async def start_comparison(payload: ComparisonRequest, workspace: Workspace) -> dict:
    primary, competitor = await asyncio.gather(_validate(payload.primary_url), _validate(payload.competitor_url))
    try:
        return await audit_service.submit_comparison(primary, competitor, workspace, payload.mode, payload.max_pages)
    except scan_service.ScanCapacityError as exc:
        raise _error(503, "scan_capacity_reached", str(exc)) from exc


@router.get("/comparisons/{comparison_id}")
async def comparison_detail(comparison_id: str, workspace: Workspace) -> dict:
    comparison = await asyncio.to_thread(repository.get_comparison, comparison_id, workspace)
    if comparison is None:
        raise _error(404, "comparison_not_found", "This comparison was not found in your workspace.")
    primary, competitor = await asyncio.gather(
        _load_audit(comparison["primary_audit_id"], workspace),
        _load_audit(comparison["competitor_audit_id"], workspace),
    )
    return {
        **audit_service.public_comparison(comparison),
        "primary": audit_service.public_audit(primary, include_result=True),
        "competitor": audit_service.public_audit(competitor, include_result=True),
        "metrics": competitor_comparison.comparison_scores(primary, competitor),
        "differences": await asyncio.to_thread(competitor_comparison.content_differences, primary, competitor),
    }


@router.get("/history")
async def list_history(
    workspace: Workspace,
    domain: Annotated[str | None, Query(max_length=253)] = None,
    mode: AuditMode | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=256)] = None,
) -> dict:
    try:
        records, next_cursor = await asyncio.to_thread(repository.list_audits, workspace, _domain(domain), mode, limit, cursor)
    except ValueError as exc:
        raise _error(400, "invalid_history_cursor", "The audit history cursor is invalid.") from exc
    return {"audits": [audit_service.public_audit(record) for record in records], "next_cursor": next_cursor}


@router.get("/history/trends")
async def history_trends(
    workspace: Workspace,
    domain: Annotated[str, Query(min_length=1, max_length=253)],
    mode: AuditMode | None = None,
) -> dict:
    records = await asyncio.to_thread(repository.audit_trends, workspace, _domain(domain), mode)
    return {"points": [audit_service.public_audit(record) for record in records]}


@router.get("/audits/{audit_id}/export", response_class=Response)
async def export_audit(audit_id: str, workspace: Workspace, format: Literal["json", "csv", "pdf"]) -> Response:
    record = await _load_audit(audit_id, workspace)
    if record["status"] not in {"completed", "failed"} or not record.get("result"):
        raise _error(409, "audit_export_unavailable", "A saved audit report is required for export.")
    audit = audit_service.public_audit(record, include_result=True)
    headers = {"Content-Disposition": f'attachment; filename="audit-{audit_id}.{format}"', "Cache-Control": "no-store"}
    if format == "json":
        return JSONResponse(audit, headers=headers)
    if format == "csv":
        return Response(await asyncio.to_thread(report_export.csv_report, audit), media_type="text/csv", headers=headers)
    try:
        pdf = await asyncio.wait_for(report_export.pdf_report(audit), timeout=45)
    except Exception as exc:
        logger.exception("PDF export failed for audit %s", audit_id)
        raise _error(503, "pdf_export_unavailable", "PDF rendering failed. Try again or export JSON or CSV.") from exc
    return Response(pdf, media_type="application/pdf", headers=headers)
