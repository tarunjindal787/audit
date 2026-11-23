from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Integer, and_, cast, create_engine, event, func, or_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Connection

from config import settings
from models.evaluation_models import EvaluationResult
from models.scan_models import ScanResults
from models.website_models import WebsiteEvaluationResult
from persistence.schema import audit_runs, comparisons, page_evaluations, scan_pages, site_reports


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _decode_cursor(cursor: str) -> tuple[str, str]:
    try:
        if len(cursor) > 160:
            raise ValueError
        decoded = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
        if not isinstance(decoded, list) or len(decoded) != 2 or not all(isinstance(value, str) for value in decoded):
            raise ValueError
        created_at, audit_id = decoded
        datetime.fromisoformat(created_at)
        if not audit_id or len(audit_id) > 32:
            raise ValueError
        return created_at, audit_id
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise ValueError("Invalid history cursor.") from exc


class AuditRepository:
    def __init__(self, database_path: Path):
        self.database_path = database_path
        self.engine = create_engine(URL.create("sqlite+pysqlite", database=str(database_path)))
        self._schema_ready = False
        self._recovered = False
        self._startup_lock = RLock()

        @event.listens_for(self.engine, "connect")
        def configure_sqlite(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")
            dbapi_connection.execute("PRAGMA busy_timeout=5000")

    def _ensure_schema(self) -> None:
        if self._schema_ready:
            return
        with self._startup_lock:
            if self._schema_ready:
                return
            self.database_path.parent.mkdir(parents=True, exist_ok=True)
            with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                connection.exec_driver_sql("PRAGMA journal_mode=WAL")
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            with self.engine.begin() as connection:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
            self._schema_ready = True

    def initialize(self) -> None:
        self._ensure_schema()
        with self._startup_lock:
            if self._recovered:
                return
            interrupted = {"code": "audit_interrupted", "message": "The scanner restarted. Start a new audit to retry."}
            updates = {
                "status": "failed", "current_stage": "Interrupted", "completed_at": _now(), "error": interrupted,
            }
            with self.engine.begin() as connection:
                for table in (audit_runs, scan_pages):
                    connection.execute(table.update().where(table.c.status.in_(("queued", "running"))).values(**updates))
            self._recovered = True

    def _read(self) -> Connection:
        self._ensure_schema()
        return self.engine.connect()

    def create_audits(self, records: Sequence[dict[str, Any]], comparison: dict[str, Any] | None = None) -> None:
        self._ensure_schema()
        with self.engine.begin() as connection:
            if records:
                # Independent inserts keep optional keys on each input instead of sharing one row's field set.
                for record in records:
                    connection.execute(audit_runs.insert().values(**record))
            if comparison is not None:
                connection.execute(comparisons.insert().values(**comparison))

    def create_audit(self, record: dict[str, Any]) -> None:
        self.create_audits([record])

    def create_comparison(self, record: dict[str, Any]) -> None:
        self.create_audits([], comparison=record)

    def update_audit(self, audit_id: str, **changes: Any) -> None:
        self._ensure_schema()
        with self.engine.begin() as connection:
            connection.execute(audit_runs.update().where(audit_runs.c.audit_id == audit_id).values(**changes))

    def get_audit(self, audit_id: str, workspace_hash: str | None = None) -> dict[str, Any] | None:
        query = select(audit_runs).where(audit_runs.c.audit_id == audit_id)
        if workspace_hash is not None:
            query = query.where(audit_runs.c.workspace_hash == workspace_hash)
        with self._read() as connection:
            row = connection.execute(query).mappings().one_or_none()
        return dict(row) if row is not None else None

    def list_audits(
        self, workspace_hash: str, domain: str | None = None, mode: str | None = None,
        limit: int = 20, cursor: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        columns = audit_runs.c
        comparison_columns = comparisons.c
        newest_comparison = select(comparison_columns.comparison_id).where(
            comparison_columns.workspace_hash == columns.workspace_hash,
            or_(comparison_columns.primary_audit_id == columns.audit_id, comparison_columns.competitor_audit_id == columns.audit_id),
        ).order_by(comparison_columns.created_at.desc(), comparison_columns.comparison_id.desc()).limit(1)
        summary_columns = [column for column in columns if column.name not in {"workspace_hash", "result"}]
        query = select(*summary_columns, newest_comparison.scalar_subquery().label("comparison_id"))
        query = query.where(columns.workspace_hash == workspace_hash)
        if domain:
            query = query.where(columns.domain == domain.casefold().rstrip("."))
        if mode:
            query = query.where(columns.mode == mode)
        if cursor:
            created_at, audit_id = _decode_cursor(cursor)
            query = query.where(or_(
                columns.created_at < created_at,
                and_(columns.created_at == created_at, columns.audit_id < audit_id),
            ))
        limit = max(1, min(limit, 100))
        query = query.order_by(columns.created_at.desc(), columns.audit_id.desc()).limit(limit + 1)
        with self._read() as connection:
            rows = [dict(row) for row in connection.execute(query).mappings()]
        next_cursor = None
        if len(rows) > limit:
            rows.pop()
            last = rows[-1]
            next_cursor = base64.urlsafe_b64encode(json.dumps([last["created_at"], last["audit_id"]]).encode()).decode()
        return rows, next_cursor

    def audit_trends(
        self, workspace_hash: str, domain: str, mode: str | None = None, limit: int = 50,
    ) -> list[dict[str, Any]]:
        c = audit_runs.c
        query = select(
            c.audit_id, c.domain, c.mode, c.created_at, c.completed_at, c.overall_score,
            c.geo_score, c.score_coverage_percent, c.scoring_config_version, c.geo_rubric_version,
        ).where(c.workspace_hash == workspace_hash, c.domain == domain.casefold().rstrip("."), c.status == "completed")
        if mode:
            query = query.where(c.mode == mode)
        query = query.order_by(c.created_at.desc(), c.audit_id.desc()).limit(max(1, min(limit, 100)))
        with self._read() as connection:
            results = [dict(row) for row in connection.execute(query).mappings()]
        return results[::-1]

    def get_comparison(self, comparison_id: str, workspace_hash: str) -> dict[str, Any] | None:
        query = select(comparisons).where(
            comparisons.c.comparison_id == comparison_id, comparisons.c.workspace_hash == workspace_hash,
        )
        with self._read() as connection:
            row = connection.execute(query).mappings().one_or_none()
        return dict(row) if row is not None else None

    def save_scan(self, record: dict[str, Any], *, new_audit: dict[str, Any] | None = None) -> None:
        self._ensure_schema()
        statement = insert(scan_pages).values(**record)
        fields = {key: statement.excluded[key] for key in record if key not in {"scan_id", "audit_id"}}
        fields["audit_id"] = func.coalesce(statement.excluded.audit_id, scan_pages.c.audit_id)
        statement = statement.on_conflict_do_update(index_elements=[scan_pages.c.scan_id], set_=fields)
        with self.engine.begin() as connection:
            if new_audit is not None:
                connection.execute(audit_runs.insert().values(**new_audit))
            connection.execute(statement)

    def get_scan(self, scan_id: str) -> dict[str, Any] | None:
        with self._read() as connection:
            row = connection.execute(select(scan_pages).where(scan_pages.c.scan_id == scan_id)).mappings().one_or_none()
        return dict(row) if row is not None else None

    def scan_count(self, audit_id: str | None = None) -> int:
        query = select(func.count()).select_from(scan_pages)
        if audit_id is not None:
            query = query.where(scan_pages.c.audit_id == audit_id)
        with self._read() as connection:
            return connection.execute(query).scalar_one()

    def record_crawl_progress(self, audit_id: str) -> None:
        self._ensure_schema()
        completed_attempts = select(func.count()).select_from(scan_pages).where(
            scan_pages.c.audit_id == audit_id,
        ).scalar_subquery()
        scaled = cast(5 + 90 * completed_attempts / audit_runs.c.max_pages, Integer)
        query = audit_runs.update().where(
            audit_runs.c.audit_id == audit_id, audit_runs.c.status.in_(("queued", "running")),
        ).values(
            status="running", current_stage="Auditing site pages",
            progress=func.max(audit_runs.c.progress, func.min(95, scaled)),
        )
        with self.engine.begin() as connection:
            connection.execute(query)

    def list_scan_pages(self, audit_id: str) -> list[ScanResults]:
        query = select(scan_pages.c.result).where(
            scan_pages.c.audit_id == audit_id, scan_pages.c.status == "completed", scan_pages.c.result.is_not(None),
        ).order_by(scan_pages.c.started_at, scan_pages.c.scan_id)
        with self._read() as connection:
            results = connection.execute(query).scalars().all()
        return [ScanResults.model_validate(result) for result in results]

    def save_evaluation(self, result: EvaluationResult) -> None:
        self._ensure_schema()
        with self.engine.begin() as connection:
            connection.execute(page_evaluations.insert().values(
                evaluation_id=result.evaluation_id, scan_id=result.scan_id, status=result.status.value,
                result=result.model_dump(mode="json"),
            ))

    def get_evaluation(self, evaluation_id: str) -> EvaluationResult | None:
        query = select(page_evaluations.c.result).where(page_evaluations.c.evaluation_id == evaluation_id)
        with self._read() as connection:
            result = connection.execute(query).scalar_one_or_none()
        return EvaluationResult.model_validate(result) if result is not None else None

    def save_website_report(self, result: WebsiteEvaluationResult, *, audit_id: str, finish_legacy: bool = False) -> None:
        self._ensure_schema()
        snapshot = result.model_dump(mode="json")
        with self.engine.begin() as connection:
            connection.execute(site_reports.insert().values(
                website_evaluation_id=result.website_evaluation_id, audit_id=audit_id, status=result.status.value,
                result=snapshot,
            ))
            if finish_legacy:
                connection.execute(audit_runs.update().where(audit_runs.c.audit_id == audit_id).values(
                    status=result.status.value, progress=100, current_stage="Site audit finished",
                    overall_score=result.overall_score, completed_at=result.completed_at, result=snapshot,
                    error={"code": result.error_code or "site_audit_failed", "message": result.error} if result.error else None,
                ))

    def get_website_report(self, website_evaluation_id: str) -> WebsiteEvaluationResult | None:
        query = select(site_reports.c.result).where(site_reports.c.website_evaluation_id == website_evaluation_id)
        with self._read() as connection:
            result = connection.execute(query).scalar_one_or_none()
        return WebsiteEvaluationResult.model_validate(result) if result is not None else None


repository = AuditRepository(settings.audit_database_path)
