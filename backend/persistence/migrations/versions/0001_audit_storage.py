"""Create persisted audit runs, page evidence, reports, and comparisons."""

from alembic import op
import sqlalchemy as sa


revision = "0001_audit_storage"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_runs",
        sa.Column("audit_id", sa.String(32), primary_key=True),
        sa.Column("workspace_hash", sa.String(64)),
        sa.Column("target_url", sa.Text(), nullable=False),
        sa.Column("domain", sa.String(253), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("max_pages", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("current_stage", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("completed_at", sa.String(40)),
        sa.Column("overall_score", sa.Float()),
        sa.Column("geo_score", sa.Float()),
        sa.Column("score_coverage_percent", sa.Float()),
        sa.Column("scoring_config_version", sa.String(32)),
        sa.Column("geo_rubric_version", sa.String(32)),
        sa.Column("error", sa.JSON()),
        sa.Column("result", sa.JSON()),
    )
    op.create_index("ix_audit_runs_workspace_created", "audit_runs", ["workspace_hash", "created_at", "audit_id"])
    op.create_index("ix_audit_runs_workspace_domain_mode", "audit_runs", ["workspace_hash", "domain", "mode", "created_at"])
    op.create_table(
        "scan_pages",
        sa.Column("scan_id", sa.String(32), primary_key=True),
        sa.Column("audit_id", sa.String(32), sa.ForeignKey("audit_runs.audit_id", ondelete="CASCADE")),
        sa.Column("submitted_url", sa.Text(), nullable=False),
        sa.Column("final_url", sa.Text()),
        sa.Column("http_status", sa.Integer()),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("current_stage", sa.Text(), nullable=False),
        sa.Column("started_at", sa.String(40), nullable=False),
        sa.Column("completed_at", sa.String(40)),
        sa.Column("error", sa.JSON()),
        sa.Column("response_info", sa.JSON()),
        sa.Column("result", sa.JSON()),
    )
    op.create_index("ix_scan_pages_audit_id", "scan_pages", ["audit_id"])
    op.create_table(
        "page_evaluations",
        sa.Column("evaluation_id", sa.String(32), primary_key=True),
        sa.Column("scan_id", sa.String(32), sa.ForeignKey("scan_pages.scan_id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
    )
    op.create_index("ix_page_evaluations_scan_id", "page_evaluations", ["scan_id"])
    op.create_table(
        "site_reports",
        sa.Column("website_evaluation_id", sa.String(32), primary_key=True),
        sa.Column("audit_id", sa.String(32), sa.ForeignKey("audit_runs.audit_id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
    )
    op.create_index("ix_site_reports_audit_id", "site_reports", ["audit_id"])
    op.create_table(
        "comparisons",
        sa.Column("comparison_id", sa.String(32), primary_key=True),
        sa.Column("workspace_hash", sa.String(64), nullable=False),
        sa.Column("primary_audit_id", sa.String(32), sa.ForeignKey("audit_runs.audit_id", ondelete="CASCADE"), nullable=False),
        sa.Column("competitor_audit_id", sa.String(32), sa.ForeignKey("audit_runs.audit_id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_comparisons_primary_audit_id", "comparisons", ["primary_audit_id"])
    op.create_index("ix_comparisons_competitor_audit_id", "comparisons", ["competitor_audit_id"])


def downgrade() -> None:
    op.drop_table("comparisons")
    op.drop_table("site_reports")
    op.drop_table("page_evaluations")
    op.drop_table("scan_pages")
    op.drop_table("audit_runs")
