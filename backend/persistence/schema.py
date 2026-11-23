from sqlalchemy import JSON, Column, Float, ForeignKey, Index, Integer, MetaData, String, Table, Text


metadata = MetaData()

audit_runs = Table(
    "audit_runs", metadata,
    Column("audit_id", String(32), primary_key=True),
    Column("workspace_hash", String(64)),
    Column("target_url", Text, nullable=False),
    Column("domain", String(253), nullable=False),
    Column("mode", String(10), nullable=False),
    Column("max_pages", Integer, nullable=False),
    Column("status", String(12), nullable=False),
    Column("progress", Integer, nullable=False),
    Column("current_stage", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("completed_at", String(40)),
    Column("overall_score", Float),
    Column("geo_score", Float),
    Column("score_coverage_percent", Float),
    Column("scoring_config_version", String(32)),
    Column("geo_rubric_version", String(32)),
    Column("error", JSON(none_as_null=True)),
    Column("result", JSON(none_as_null=True)),
    Index("ix_audit_runs_workspace_created", "workspace_hash", "created_at", "audit_id"),
    Index("ix_audit_runs_workspace_domain_mode", "workspace_hash", "domain", "mode", "created_at"),
)

scan_pages = Table(
    "scan_pages", metadata,
    Column("scan_id", String(32), primary_key=True),
    Column("audit_id", ForeignKey("audit_runs.audit_id", ondelete="CASCADE"), index=True),
    Column("submitted_url", Text, nullable=False),
    Column("final_url", Text),
    Column("http_status", Integer),
    Column("status", String(12), nullable=False),
    Column("progress", Integer, nullable=False),
    Column("current_stage", Text, nullable=False),
    Column("started_at", String(40), nullable=False),
    Column("completed_at", String(40)),
    Column("error", JSON(none_as_null=True)),
    Column("response_info", JSON(none_as_null=True)),
    Column("result", JSON(none_as_null=True)),
)

page_evaluations = Table(
    "page_evaluations", metadata,
    Column("evaluation_id", String(32), primary_key=True),
    Column("scan_id", ForeignKey("scan_pages.scan_id", ondelete="CASCADE"), nullable=False, index=True),
    Column("status", String(12), nullable=False),
    Column("result", JSON, nullable=False),
)

site_reports = Table(
    "site_reports", metadata,
    Column("website_evaluation_id", String(32), primary_key=True),
    Column("audit_id", ForeignKey("audit_runs.audit_id", ondelete="CASCADE"), nullable=False, index=True),
    Column("status", String(12), nullable=False),
    Column("result", JSON, nullable=False),
)

comparisons = Table(
    "comparisons", metadata,
    Column("comparison_id", String(32), primary_key=True),
    Column("workspace_hash", String(64), nullable=False),
    Column("primary_audit_id", ForeignKey("audit_runs.audit_id", ondelete="CASCADE"), nullable=False, index=True),
    Column("competitor_audit_id", ForeignKey("audit_runs.audit_id", ondelete="CASCADE"), nullable=False, index=True),
    Column("created_at", String(40), nullable=False),
)
