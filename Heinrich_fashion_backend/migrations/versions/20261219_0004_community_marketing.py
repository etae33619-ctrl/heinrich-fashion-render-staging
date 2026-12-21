"""Add community, marketing, visibility events, and email outbox.

Revision ID: 20261219_0004
Revises: 20261219_0003
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261219_0004"
down_revision: Union[str, None] = "20261219_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table("wishlist_items",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("customer_id", sa.String(160), nullable=False),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("customer_id", "product_id", name="uq_wishlist_customer_product"))
    op.create_index("ix_wishlist_items_customer_id", "wishlist_items", ["customer_id"])
    op.create_table("reviews",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", sa.String(160), nullable=False), sa.Column("order_item_ref", sa.String(160), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False), sa.Column("title", sa.String(160)), sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_reviews_rating"),
        sa.CheckConstraint("status IN ('pending', 'published', 'rejected')", name="ck_reviews_status"),
        sa.UniqueConstraint("order_item_ref", name="uq_reviews_order_item_ref"))
    op.create_index("ix_reviews_product_id", "reviews", ["product_id"])
    op.create_index("ix_reviews_customer_id", "reviews", ["customer_id"])
    op.create_table("product_requests",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("owner_type", sa.String(10), nullable=False),
        sa.Column("owner_id", sa.String(160), nullable=False), sa.Column("guest_secret_hash", sa.String(64)),
        sa.Column("email", sa.String(254), nullable=False), sa.Column("locale", sa.String(5), nullable=False, server_default="en"),
        sa.Column("subject", sa.String(160), nullable=False), sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('pending', 'replied', 'spam', 'closed')", name="ck_product_requests_status"))
    op.create_index("ix_product_requests_queue", "product_requests", ["status", "created_at"])
    op.create_table("request_attachments",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("request_id", sa.String(36), sa.ForeignKey("product_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("object_key", sa.String(512), nullable=False, unique=True), sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False), sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("uploaded_by", sa.String(160), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_index("ix_request_attachments_request_id", "request_attachments", ["request_id"])
    op.create_table("product_request_replies",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("request_id", sa.String(36), sa.ForeignKey("product_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("staff_subject", sa.String(160), nullable=False), sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_index("ix_product_request_replies_request_id", "product_request_replies", ["request_id"])
    op.create_table("business_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True), sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("audience", sa.String(8), nullable=False), sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("audience IN ('public', 'staff')", name="ck_business_events_audience"))
    op.create_index("ix_business_events_visibility", "business_events", ["audience", "id"])
    op.create_table("marketing_banners",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("title", sa.String(180), nullable=False),
        sa.Column("body", sa.String(500)), sa.Column("image_url", sa.String(1000)), sa.Column("target_url", sa.String(1000)),
        sa.Column("locale", sa.String(5), nullable=False, server_default="en"), sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("starts_at", sa.DateTime(timezone=True)), sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_table("merchandising_slots",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("slot_code", sa.String(80), nullable=False),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"), sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("slot_code", "product_id", name="uq_merch_slot_product"))
    op.create_index("ix_merchandising_slots_slot_code", "merchandising_slots", ["slot_code"])
    op.create_table("newsletter_consents",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("email_normalized", sa.String(254), nullable=False),
        sa.Column("locale", sa.String(5), nullable=False, server_default="en"), sa.Column("consent", sa.Boolean(), nullable=False),
        sa.Column("consented_at", sa.DateTime(timezone=True)), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("email_normalized", name="uq_newsletter_email"))
    op.create_table("email_outbox",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("idempotency_key", sa.String(180), nullable=False), sa.Column("recipient", sa.String(254), nullable=False),
        sa.Column("locale", sa.String(5), nullable=False), sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"), sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()), sa.Column("claimed_until", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)), sa.Column("last_error", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("idempotency_key", name="uq_email_outbox_idempotency"),
        sa.CheckConstraint("event_type IN ('newsletter.confirmation', 'product_request.received', 'product_request.replied')", name="ck_email_outbox_allowed_event"),
        sa.CheckConstraint("status IN ('pending', 'processing', 'sent', 'failed')", name="ck_email_outbox_status"))
    op.create_index("ix_email_outbox_ready", "email_outbox", ["status", "available_at"])


def downgrade() -> None:
    op.drop_index("ix_email_outbox_ready", table_name="email_outbox")
    op.drop_table("email_outbox")
    op.drop_table("newsletter_consents")
    op.drop_index("ix_merchandising_slots_slot_code", table_name="merchandising_slots")
    op.drop_table("merchandising_slots")
    op.drop_table("marketing_banners")
    op.drop_index("ix_business_events_visibility", table_name="business_events")
    op.drop_table("business_events")
    op.drop_index("ix_product_request_replies_request_id", table_name="product_request_replies")
    op.drop_table("product_request_replies")
    op.drop_index("ix_request_attachments_request_id", table_name="request_attachments")
    op.drop_table("request_attachments")
    op.drop_index("ix_product_requests_queue", table_name="product_requests")
    op.drop_table("product_requests")
    op.drop_index("ix_reviews_customer_id", table_name="reviews")
    op.drop_index("ix_reviews_product_id", table_name="reviews")
    op.drop_table("reviews")
    op.drop_index("ix_wishlist_items_customer_id", table_name="wishlist_items")
    op.drop_table("wishlist_items")
