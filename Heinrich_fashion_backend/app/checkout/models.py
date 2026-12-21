from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON,
    Numeric, String, Text, UniqueConstraint, func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.catalog.models import new_id
from app.db.base import Base


class Cart(Base):
    __tablename__ = "carts"
    __table_args__ = (
        CheckConstraint("owner_type IN ('guest', 'customer')", name="ck_carts_owner_type"),
        CheckConstraint("status IN ('active', 'completed', 'abandoned')", name="ck_carts_status"),
        CheckConstraint("(owner_type = 'guest' AND guest_secret_hash IS NOT NULL) OR (owner_type = 'customer' AND guest_secret_hash IS NULL)", name="ck_carts_owner_secret"),
        Index("uq_carts_one_active_per_shopper", "owner_type", "owner_id", unique=True,
              postgresql_where=text("status = 'active'"), sqlite_where=text("status = 'active'")),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_type: Mapped[str] = mapped_column(String(10), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(160), nullable=False)
    guest_secret_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    creation_key_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    creation_payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CartLine(Base):
    __tablename__ = "cart_lines"
    __table_args__ = (
        UniqueConstraint("cart_id", "variant_id", name="uq_cart_lines_cart_variant"),
        CheckConstraint("quantity > 0", name="ck_cart_lines_quantity_positive"),
        CheckConstraint("unit_price >= 0", name="ck_cart_lines_unit_price_nonnegative"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), nullable=False, index=True)
    variant_id: Mapped[str] = mapped_column(ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False, index=True)
    sku_snapshot: Mapped[str] = mapped_column(String(80), nullable=False)
    name_snapshot: Mapped[str] = mapped_column(String(240), nullable=False)
    options_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CartMutation(Base):
    __tablename__ = "cart_mutations"
    __table_args__ = (UniqueConstraint("cart_id", "idempotency_key", name="uq_cart_mutations_key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PromoRule(Base):
    __tablename__ = "promo_rules"
    __table_args__ = (
        CheckConstraint("discount_type IN ('percentage', 'fixed')", name="ck_promo_rules_discount_type"),
        CheckConstraint("discount_value > 0", name="ck_promo_rules_discount_positive"),
        CheckConstraint("minimum_subtotal >= 0", name="ck_promo_rules_minimum_nonnegative"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    discount_type: Mapped[str] = mapped_column(String(12), nullable=False)
    discount_value: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    minimum_subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0"))
    maximum_discount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="XAF")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DeliveryRate(Base):
    __tablename__ = "delivery_rates"
    __table_args__ = (
        UniqueConstraint("city_code", "zone_code", name="uq_delivery_rate_city_zone"),
        CheckConstraint("fee IS NULL OR fee >= 0", name="ck_delivery_rates_fee_nonnegative"),
        CheckConstraint("quote_required OR fee IS NOT NULL", name="ck_delivery_rates_resolved_fee"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    city_code: Mapped[str] = mapped_column(String(80), nullable=False)
    zone_code: Mapped[str] = mapped_column(String(80), nullable=False)
    fee: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="XAF")
    quote_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class PickupLocation(Base):
    __tablename__ = "pickup_locations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CheckoutSnapshot(Base):
    __tablename__ = "checkout_snapshots"
    __table_args__ = (
        CheckConstraint("fulfillment_method IN ('delivery', 'pickup')", name="ck_checkout_fulfillment_method"),
        CheckConstraint("status IN ('quote_required', 'offered', 'payable', 'expired')", name="ck_checkout_status"),
        CheckConstraint("subtotal >= 0 AND discount_amount >= 0", name="ck_checkout_amounts_nonnegative"),
        CheckConstraint("(delivery_fee IS NULL AND payable_total IS NULL) OR (delivery_fee IS NOT NULL AND payable_total IS NOT NULL)", name="ck_checkout_unresolved_total_null"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), nullable=False, index=True)
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    fulfillment_method: Mapped[str] = mapped_column(String(10), nullable=False)
    contact_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    address_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    address_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    pickup_location_id: Mapped[str | None] = mapped_column(ForeignKey("pickup_locations.id", ondelete="RESTRICT"), nullable=True)
    delivery_rate_id: Mapped[str | None] = mapped_column(ForeignKey("delivery_rates.id", ondelete="RESTRICT"), nullable=True)
    delivery_rate_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    promo_rule_id: Mapped[str | None] = mapped_column(ForeignKey("promo_rules.id", ondelete="RESTRICT"), nullable=True)
    promo_rule_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    promo_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    delivery_fee: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    payable_total: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DeliveryFeeOffer(Base):
    __tablename__ = "delivery_fee_offers"
    __table_args__ = (
        UniqueConstraint("checkout_id", "idempotency_key", name="uq_delivery_fee_offers_idempotency"),
        CheckConstraint("fee >= 0", name="ck_delivery_fee_offer_nonnegative"),
        CheckConstraint("status IN ('offered', 'accepted', 'expired')", name="ck_delivery_fee_offer_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    checkout_id: Mapped[str] = mapped_column(ForeignKey("checkout_snapshots.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    fee: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    offered_by: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="offered")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
