from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.access import CatalogPrincipal, require_permission
from app.catalog.models import CacheInvalidationEvent, Product, StockAdjustment, StockBalance, StockReservation


def invalidate_catalog(session: Session, aggregate_type: str, aggregate_id: str, reason: str) -> None:
    session.add(CacheInvalidationEvent(
        aggregate_type=aggregate_type, aggregate_id=aggregate_id, reason=reason
    ))


def adjust_stock(session: Session, principal: CatalogPrincipal, variant_id: str,
                 quantity_delta: int, reason: str) -> StockAdjustment:
    require_permission(principal, "inventory.adjust")
    if quantity_delta == 0 or not reason.strip():
        raise HTTPException(status_code=422, detail="A nonzero change and reason are required")
    balance = session.scalar(select(StockBalance).where(
        StockBalance.variant_id == variant_id
    ).with_for_update())
    if balance is None:
        balance = StockBalance(variant_id=variant_id, quantity_on_hand=0, quantity_reserved=0)
        session.add(balance)
        session.flush()
    if balance.quantity_on_hand + quantity_delta < balance.quantity_reserved:
        raise HTTPException(status_code=409, detail="Adjustment would reduce stock below reservations")
    balance.quantity_on_hand += quantity_delta
    adjustment = StockAdjustment(
        variant_id=variant_id,
        quantity_delta=quantity_delta,
        reason=reason.strip(),
        performed_by=principal.subject,
    )
    session.add(adjustment)
    invalidate_catalog(session, "variant", variant_id, "stock_adjusted")
    return adjustment


def reserve_stock(session: Session, principal: CatalogPrincipal, variant_id: str,
                  quantity: int, idempotency_key: str, expires_at: datetime) -> StockReservation:
    """Reserve a SKU's available units within the caller's transaction."""
    require_permission(principal, "inventory.reserve")
    if quantity <= 0 or not idempotency_key.strip():
        raise HTTPException(status_code=422, detail="Positive quantity and idempotency key are required")
    if expires_at.tzinfo is None or expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Reservation expiry must be a future timezone-aware timestamp")
    existing = session.scalar(select(StockReservation).where(
        StockReservation.idempotency_key == idempotency_key
    ))
    if existing is not None:
        if existing.variant_id != variant_id or existing.quantity != quantity:
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another reservation")
        return existing
    balance = session.scalar(select(StockBalance).where(
        StockBalance.variant_id == variant_id
    ).with_for_update())
    if balance is None:
        raise HTTPException(status_code=409, detail="SKU has no stock balance")
    # Recheck after taking the SKU lock so concurrent identical keys return the first result.
    existing = session.scalar(select(StockReservation).where(
        StockReservation.idempotency_key == idempotency_key
    ))
    if existing is not None:
        if existing.variant_id != variant_id or existing.quantity != quantity:
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another reservation")
        return existing
    available = balance.quantity_on_hand - balance.quantity_reserved
    if quantity > available:
        raise HTTPException(status_code=409, detail="Insufficient available stock")
    balance.quantity_reserved += quantity
    reservation = StockReservation(
        idempotency_key=idempotency_key,
        variant_id=variant_id,
        quantity=quantity,
        status="reserved",
        expires_at=expires_at,
    )
    session.add(reservation)
    return reservation


def release_reservation(session: Session, principal: CatalogPrincipal, reservation_id: str) -> None:
    require_permission(principal, "inventory.reserve")
    candidate = session.scalar(select(StockReservation).where(
        StockReservation.id == reservation_id
    ))
    if candidate is None or candidate.status != "reserved":
        raise HTTPException(status_code=409, detail="Reservation is unavailable")
    balance = session.scalar(select(StockBalance).where(
        StockBalance.variant_id == candidate.variant_id
    ).with_for_update())
    if balance is None:
        raise HTTPException(status_code=409, detail="Stock balance is unavailable")
    reservation = session.scalar(select(StockReservation).where(
        StockReservation.id == reservation_id
    ).with_for_update().execution_options(populate_existing=True))
    if reservation is None or reservation.status != "reserved":
        raise HTTPException(status_code=409, detail="Reservation is unavailable")
    balance.quantity_reserved -= reservation.quantity
    reservation.status = "released"


def release_expired_reservations(session: Session, principal: CatalogPrincipal, now: datetime) -> int:
    require_permission(principal, "inventory.reserve")
    released = 0
    variant_ids = session.scalars(select(StockReservation.variant_id).where(
        StockReservation.status == "reserved", StockReservation.expires_at <= now
    ).distinct().order_by(StockReservation.variant_id)).all()
    # All reservation transitions lock the SKU balance before reservation rows.
    for variant_id in variant_ids:
        balance = session.scalar(select(StockBalance).where(
            StockBalance.variant_id == variant_id
        ).with_for_update())
        if balance is None:
            raise HTTPException(status_code=409, detail="Stock balance is unavailable")
        rows = session.scalars(select(StockReservation).where(
            StockReservation.variant_id == variant_id,
            StockReservation.status == "reserved",
            StockReservation.expires_at <= now,
        ).order_by(StockReservation.id).with_for_update()).all()
        for reservation in rows:
            balance.quantity_reserved -= reservation.quantity
            reservation.status = "released"
            released += 1
    return released

