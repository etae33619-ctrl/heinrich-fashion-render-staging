"""Add shopper-scoped carts and checkout price snapshots.

Revision ID: 20261219_0003
Revises: 20261219_0002
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261219_0003"
down_revision: Union[str, None] = "20261219_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table("promo_rules",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("discount_type", sa.String(12), nullable=False), sa.Column("discount_value", sa.Numeric(10, 2), nullable=False),
        sa.Column("minimum_subtotal", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("maximum_discount", sa.Numeric(12, 2)), sa.Column("currency", sa.String(3), nullable=False, server_default="XAF"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("starts_at", sa.DateTime(timezone=True)), sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("discount_type IN ('percentage', 'fixed')", name="ck_promo_rules_discount_type"),
        sa.CheckConstraint("discount_value > 0", name="ck_promo_rules_discount_positive"),
        sa.CheckConstraint("minimum_subtotal >= 0", name="ck_promo_rules_minimum_nonnegative"))
    op.create_table("delivery_rates",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("city_code", sa.String(80), nullable=False),
        sa.Column("zone_code", sa.String(80), nullable=False), sa.Column("fee", sa.Numeric(12, 2)),
        sa.Column("currency", sa.String(3), nullable=False, server_default="XAF"),
        sa.Column("quote_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("city_code", "zone_code", name="uq_delivery_rate_city_zone"),
        sa.CheckConstraint("fee IS NULL OR fee >= 0", name="ck_delivery_rates_fee_nonnegative"),
        sa.CheckConstraint("quote_required OR fee IS NOT NULL", name="ck_delivery_rates_resolved_fee"))
    op.create_table("pickup_locations",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("code", sa.String(80), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False), sa.Column("address", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_table("carts",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("owner_type", sa.String(10), nullable=False),
        sa.Column("owner_id", sa.String(160), nullable=False), sa.Column("guest_secret_hash", sa.String(64)),
        sa.Column("creation_key_hash", sa.String(64), unique=True), sa.Column("creation_payload_hash", sa.String(64)),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("owner_type IN ('guest', 'customer')", name="ck_carts_owner_type"),
        sa.CheckConstraint("status IN ('active', 'completed', 'abandoned')", name="ck_carts_status"),
        sa.CheckConstraint("(owner_type = 'guest' AND guest_secret_hash IS NOT NULL) OR (owner_type = 'customer' AND guest_secret_hash IS NULL)", name="ck_carts_owner_secret"))
    op.create_index("uq_carts_one_active_per_shopper", "carts", ["owner_type", "owner_id"], unique=True,
                    postgresql_where=sa.text("status = 'active'"), sqlite_where=sa.text("status = 'active'"))
    op.create_table("cart_lines",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("cart_id", sa.String(36), sa.ForeignKey("carts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", sa.String(36), sa.ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("sku_snapshot", sa.String(80), nullable=False), sa.Column("name_snapshot", sa.String(240), nullable=False),
        sa.Column("options_snapshot", sa.JSON(), nullable=False), sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False), sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("cart_id", "variant_id", name="uq_cart_lines_cart_variant"),
        sa.CheckConstraint("quantity > 0", name="ck_cart_lines_quantity_positive"),
        sa.CheckConstraint("unit_price >= 0", name="ck_cart_lines_unit_price_nonnegative"))
    op.create_index("ix_cart_lines_cart_id", "cart_lines", ["cart_id"])
    op.create_index("ix_cart_lines_variant_id", "cart_lines", ["variant_id"])
    op.create_table("cart_mutations",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("cart_id", sa.String(36), sa.ForeignKey("carts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False), sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("result_snapshot", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("cart_id", "idempotency_key", name="uq_cart_mutations_key"))
    op.create_table("checkout_snapshots",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("cart_id", sa.String(36), sa.ForeignKey("carts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cart_version", sa.Integer(), nullable=False), sa.Column("fulfillment_method", sa.String(10), nullable=False),
        sa.Column("contact_snapshot", sa.JSON(), nullable=False), sa.Column("address_snapshot", sa.JSON(), nullable=False),
        sa.Column("address_fingerprint", sa.String(64), nullable=False),
        sa.Column("pickup_location_id", sa.String(36), sa.ForeignKey("pickup_locations.id", ondelete="RESTRICT")),
        sa.Column("delivery_rate_id", sa.String(36), sa.ForeignKey("delivery_rates.id", ondelete="RESTRICT")),
        sa.Column("delivery_rate_updated_at", sa.DateTime(timezone=True)),
        sa.Column("promo_rule_id", sa.String(36), sa.ForeignKey("promo_rules.id", ondelete="RESTRICT")),
        sa.Column("promo_rule_updated_at", sa.DateTime(timezone=True)), sa.Column("promo_code", sa.String(64)),
        sa.Column("subtotal", sa.Numeric(12, 2), nullable=False), sa.Column("discount_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("delivery_fee", sa.Numeric(12, 2)), sa.Column("payable_total", sa.Numeric(12, 2)),
        sa.Column("currency", sa.String(3), nullable=False), sa.Column("status", sa.String(16), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("fulfillment_method IN ('delivery', 'pickup')", name="ck_checkout_fulfillment_method"),
        sa.CheckConstraint("status IN ('quote_required', 'offered', 'payable', 'expired')", name="ck_checkout_status"),
        sa.CheckConstraint("subtotal >= 0 AND discount_amount >= 0", name="ck_checkout_amounts_nonnegative"),
        sa.CheckConstraint("(delivery_fee IS NULL AND payable_total IS NULL) OR (delivery_fee IS NOT NULL AND payable_total IS NOT NULL)", name="ck_checkout_unresolved_total_null"))
    op.create_index("ix_checkout_snapshots_cart_id", "checkout_snapshots", ["cart_id"])
    op.create_table("delivery_fee_offers",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("checkout_id", sa.String(36), sa.ForeignKey("checkout_snapshots.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False), sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("result_snapshot", sa.JSON(), nullable=False), sa.Column("fee", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False), sa.Column("offered_by", sa.String(160), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="offered"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False), sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("checkout_id", "idempotency_key", name="uq_delivery_fee_offers_idempotency"),
        sa.CheckConstraint("fee >= 0", name="ck_delivery_fee_offer_nonnegative"),
        sa.CheckConstraint("status IN ('offered', 'accepted', 'expired')", name="ck_delivery_fee_offer_status"))
    op.create_index("ix_delivery_fee_offers_checkout_id", "delivery_fee_offers", ["checkout_id"])


def downgrade() -> None:
    op.drop_index("ix_delivery_fee_offers_checkout_id", table_name="delivery_fee_offers")
    op.drop_table("delivery_fee_offers")
    op.drop_index("ix_checkout_snapshots_cart_id", table_name="checkout_snapshots")
    op.drop_table("checkout_snapshots")
    op.drop_table("cart_mutations")
    op.drop_index("ix_cart_lines_variant_id", table_name="cart_lines")
    op.drop_index("ix_cart_lines_cart_id", table_name="cart_lines")
    op.drop_table("cart_lines")
    op.drop_index("uq_carts_one_active_per_shopper", table_name="carts")
    op.drop_table("carts")
    op.drop_table("pickup_locations")
    op.drop_table("delivery_rates")
    op.drop_table("promo_rules")
