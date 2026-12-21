"""Add catalogue, SKU stock ledger, and reservation primitives.

Revision ID: 20261219_0002
Revises: 20261219_0001
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261219_0002"
down_revision: Union[str, None] = "20261219_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table("categories",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("slug", sa.String(120), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False), sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table("brands",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("slug", sa.String(120), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False), sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table("collections",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("slug", sa.String(120), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False), sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table("products",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("slug", sa.String(180), nullable=False, unique=True),
        sa.Column("name", sa.String(240), nullable=False), sa.Column("description", sa.Text()),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("category_id", sa.String(36), sa.ForeignKey("categories.id", ondelete="SET NULL")),
        sa.Column("brand_id", sa.String(36), sa.ForeignKey("brands.id", ondelete="SET NULL")),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('draft', 'published', 'archived')", name="ck_products_status"))
    op.create_index("ix_products_name", "products", ["name"])
    op.create_index("ix_products_category_id", "products", ["category_id"])
    op.create_index("ix_products_brand_id", "products", ["brand_id"])
    op.create_index("ix_products_published_name", "products", ["status", "name"])
    op.create_table("product_variants",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sku", sa.String(80), nullable=False, unique=True), sa.Column("option_values", sa.JSON(), nullable=False),
        sa.Column("price", sa.Numeric(12, 2), nullable=False), sa.Column("currency", sa.String(3), nullable=False, server_default="XAF"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint("price >= 0", name="ck_product_variants_price_nonnegative"),
        sa.CheckConstraint("length(currency) = 3", name="ck_product_variants_currency_length"))
    op.create_index("ix_product_variants_product_id", "product_variants", ["product_id"])
    op.create_table("product_collections",
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("collection_id", sa.String(36), sa.ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True))
    op.create_table("product_media",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", sa.String(36), sa.ForeignKey("product_variants.id", ondelete="CASCADE")),
        sa.Column("object_key", sa.String(512), nullable=False), sa.Column("access_scope", sa.String(10), nullable=False, server_default="private"),
        sa.Column("alt_text", sa.String(240)), sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("object_key", name="uq_product_media_object_key"),
        sa.CheckConstraint("access_scope IN ('public', 'private')", name="ck_product_media_access_scope"),
        sa.CheckConstraint("object_key LIKE access_scope || '/%'", name="ck_product_media_scope_prefix"))
    op.create_index("ix_product_media_product_id", "product_media", ["product_id"])
    op.create_table("stock_balances",
        sa.Column("variant_id", sa.String(36), sa.ForeignKey("product_variants.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("quantity_on_hand", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("quantity_reserved", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("quantity_on_hand >= 0", name="ck_stock_on_hand_nonnegative"),
        sa.CheckConstraint("quantity_reserved >= 0", name="ck_stock_reserved_nonnegative"),
        sa.CheckConstraint("quantity_reserved <= quantity_on_hand", name="ck_stock_reserved_lte_on_hand"))
    op.create_table("stock_adjustments",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("variant_id", sa.String(36), sa.ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False), sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("performed_by", sa.String(160), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("quantity_delta <> 0", name="ck_stock_adjustments_nonzero"))
    op.create_index("ix_stock_adjustments_variant_id", "stock_adjustments", ["variant_id"])
    op.create_table("stock_reservations",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("idempotency_key", sa.String(160), nullable=False, unique=True),
        sa.Column("variant_id", sa.String(36), sa.ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False), sa.Column("status", sa.String(12), nullable=False, server_default="reserved"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("quantity > 0", name="ck_stock_reservations_quantity_positive"),
        sa.CheckConstraint("status IN ('reserved', 'released', 'consumed')", name="ck_stock_reservations_status"))
    op.create_index("ix_stock_reservations_variant_id", "stock_reservations", ["variant_id"])
    op.create_table("catalog_cache_invalidation_events",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("aggregate_type", sa.String(40), nullable=False),
        sa.Column("aggregate_id", sa.String(36), nullable=False), sa.Column("reason", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))


def downgrade() -> None:
    op.drop_table("catalog_cache_invalidation_events")
    op.drop_index("ix_stock_reservations_variant_id", table_name="stock_reservations")
    op.drop_table("stock_reservations")
    op.drop_index("ix_stock_adjustments_variant_id", table_name="stock_adjustments")
    op.drop_table("stock_adjustments")
    op.drop_table("stock_balances")
    op.drop_index("ix_product_media_product_id", table_name="product_media")
    op.drop_table("product_media")
    op.drop_table("product_collections")
    op.drop_index("ix_product_variants_product_id", table_name="product_variants")
    op.drop_table("product_variants")
    op.drop_index("ix_products_published_name", table_name="products")
    op.drop_index("ix_products_brand_id", table_name="products")
    op.drop_index("ix_products_category_id", table_name="products")
    op.drop_index("ix_products_name", table_name="products")
    op.drop_table("products")
    op.drop_table("collections")
    op.drop_table("brands")
    op.drop_table("categories")
