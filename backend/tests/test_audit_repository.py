import pytest
from sqlalchemy.exc import IntegrityError

from models.scan_models import ScanStatus
from persistence.repository import AuditRepository
from services import evaluation_service, scan_service
from tests.conftest import make_scan_results


def _audit(audit_id, workspace_hash="owner-one", status="running"):
    url = "https://example.test/"
    created_at = "2026-11-23T12:00:00+00:00"
    return {
        **scan_service.legacy_audit(audit_id, url, "single", 1, created_at),
        "workspace_hash": workspace_hash,
        "status": status,
    }


async def test_restart_keeps_reports_and_marks_unfinished_jobs_interrupted(audit_repository):
    audit_repository.initialize()
    audit_repository.create_audits([_audit("saved"), _audit("interrupted")])
    raw = make_scan_results().model_copy(update={"scan_id": "saved-scan"})
    scan_service.store_scan(scan_service.ScanRecord(
        scan_id=raw.scan_id, submitted_url=raw.submitted_url, audit_id="saved",
        status=ScanStatus.COMPLETED, progress=100, current_stage="Completed", results=raw,
    ))
    evaluation = await evaluation_service.start_evaluation(raw.scan_id)
    audit_repository.update_audit(
        "saved", status="completed", overall_score=evaluation.overall_score,
        scoring_config_version=evaluation.scoring_config_version, result={"evaluation_id": evaluation.evaluation_id},
    )
    audit_repository.engine.dispose()

    reopened = AuditRepository(audit_repository.database_path)
    try:
        reopened.initialize()
        assert reopened.get_audit("saved", "owner-one")["result"] == {"evaluation_id": evaluation.evaluation_id}
        assert reopened.get_audit("saved", "owner-two") is None
        assert reopened.get_evaluation(evaluation.evaluation_id) == evaluation
        assert reopened.list_scan_pages("saved") == [raw]
        assert reopened.get_audit("interrupted", "owner-one")["error"]["code"] == "audit_interrupted"
        assert reopened.audit_trends("owner-one", "example.test")[0]["overall_score"] == evaluation.overall_score
    finally:
        reopened.engine.dispose()


def test_comparison_creation_is_atomic_and_history_is_owner_scoped(audit_repository):
    comparison = {
        "comparison_id": "pair", "workspace_hash": "owner-one",
        "primary_audit_id": "a", "competitor_audit_id": "b",
        "created_at": "2026-11-23T12:00:00+00:00",
    }
    with pytest.raises(IntegrityError):
        audit_repository.create_audits([_audit("a")], comparison)
    assert audit_repository.get_audit("a") is None

    audit_repository.create_audits([_audit("a"), _audit("b"), _audit("private", "owner-two")], comparison)
    assert audit_repository.get_comparison("pair", "owner-two") is None
    first, cursor = audit_repository.list_audits("owner-one", limit=1)
    second, next_cursor = audit_repository.list_audits("owner-one", limit=1, cursor=cursor)
    assert [row["audit_id"] for row in first + second] == ["b", "a"]
    assert all(row["comparison_id"] == "pair" for row in first + second)
    assert next_cursor is None
    with pytest.raises(ValueError, match="Invalid history cursor"):
        audit_repository.list_audits("owner-one", cursor="bad-cursor")
