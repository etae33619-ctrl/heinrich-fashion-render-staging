"""Add finance registers, scoped exports, settings, content and backup status.

Revision ID: 20261219_0005
Revises: 20261219_0004
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261219_0005"
down_revision: Union[str, None] = "20261219_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table("purchase_costs",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("supplier", sa.String(180)),
        sa.Column("reference", sa.String(160)), sa.Column("variant_id", sa.String(36), sa.ForeignKey("product_variants.id", ondelete="SET NULL")),
        sa.Column("description", sa.String(500), nullable=False), sa.Column("quantity", sa.Integer()),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False), sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("purchased_at", sa.DateTime(timezone=True), nullable=False), sa.Column("recorded_by", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount >= 0", name="ck_purchase_cost_amount"),
        sa.CheckConstraint("quantity IS NULL OR quantity > 0", name="ck_purchase_cost_quantity"))
    op.create_table("expenses",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("category", sa.String(100), nullable=False),
        sa.Column("description", sa.String(500), nullable=False), sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False), sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount > 0", name="ck_expenses_amount_positive"))
    op.create_table("financial_activities",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("activity_type", sa.String(24), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=False), sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False), sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("activity_type IN ('purchase_cost', 'expense')", name="ck_financial_activity_type"),
        sa.CheckConstraint("amount >= 0", name="ck_financial_activity_amount"),
        sa.UniqueConstraint("activity_type", "source_id", name="uq_financial_activity_source"))
    op.create_table("audit_records",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("actor", sa.String(160), nullable=False),
        sa.Column("action", sa.String(100), nullable=False), sa.Column("entity_type", sa.String(80), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False), sa.Column("before_state", sa.JSON()), sa.Column("after_state", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_table("setting_versions",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("setting_key", sa.String(80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False), sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("setting_key", "version", name="uq_setting_versions_key_version"))
    op.create_index("ix_setting_versions_setting_key", "setting_versions", ["setting_key"])
    op.create_table("published_content",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("slug", sa.String(160), nullable=False),
        sa.Column("locale", sa.String(5), nullable=False), sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(240), nullable=False), sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"), sa.Column("updated_by", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('draft', 'published', 'archived')", name="ck_published_content_status"),
        sa.UniqueConstraint("slug", "locale", "version", name="uq_published_content_version"))
    op.create_table("backup_statuses",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("provider", sa.String(80), nullable=False),
        sa.Column("status", sa.String(20), nullable=False), sa.Column("backup_ref", sa.String(240)),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_table("export_jobs",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("requested_by", sa.String(160), nullable=False),
        sa.Column("report_category", sa.String(40), nullable=False), sa.Column("file_format", sa.String(4), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=False), sa.Column("permission_snapshot", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"), sa.Column("claimed_until", sa.DateTime(timezone=True)),
        sa.Column("file_key", sa.String(240)),
        sa.Column("row_count", sa.Integer()), sa.Column("error", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("report_category IN ('financial_activity', 'purchase_costs', 'expenses', 'inventory', 'stock_adjustments', 'products', 'reviews', 'marketing', 'newsletter_consents')", name="ck_export_category"),
        sa.CheckConstraint("file_format IN ('csv', 'pdf')", name="ck_export_format"),
        sa.CheckConstraint("status IN ('pending', 'processing', 'ready', 'failed', 'expired')", name="ck_export_status"))
    op.create_index("ix_export_jobs_ready", "export_jobs", ["status", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_export_jobs_ready", table_name="export_jobs")
    op.drop_table("export_jobs")
    op.drop_table("backup_statuses")
    op.drop_table("published_content")
    op.drop_index("ix_setting_versions_setting_key", table_name="setting_versions")
    op.drop_table("setting_versions")
    op.drop_table("audit_records")
    op.drop_table("financial_activities")
    op.drop_table("expenses")
    op.drop_table("purchase_costs")
