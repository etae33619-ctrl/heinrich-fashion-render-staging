import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.catalog.access import CatalogPrincipal, require_permission
from app.catalog.models import Product, ProductVariant
from app.catalog.models import new_id
from app.checkout.models import (
    Cart, CartLine, CartMutation, CheckoutSnapshot, DeliveryFeeOffer,
    DeliveryRate, PickupLocation, PromoRule,
)

CENT = Decimal("0.01")
CHECKOUT_LIFETIME = timedelta(minutes=30)


@dataclass(frozen=True)
class ShopperContext:
    owner_type: str
    owner_id: str
    guest_secret_hash: str | None = None


def guest_context(cart_id: str, bearer_secret: str) -> ShopperContext:
    return ShopperContext("guest", cart_id, _sha256(bearer_secret))


def customer_context(customer_subject: str) -> ShopperContext:
    if not customer_subject:
        raise HTTPException(status_code=503, detail="Customer identity provider is unavailable")
    return ShopperContext("customer", customer_subject)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_hash(value: dict) -> str:
    body = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return _sha256(body)


def _validate_idempotency(key: str) -> None:
    if not key or len(key) > 160 or not key.strip():
        raise HTTPException(status_code=422, detail="A non-empty Idempotency-Key of at most 160 characters is required")


def _owned_cart(session: Session, cart_id: str, shopper: ShopperContext, *, lock: bool = False) -> Cart:
    statement = select(Cart).where(
        Cart.id == cart_id,
        Cart.owner_type == shopper.owner_type,
        Cart.owner_id == shopper.owner_id,
        Cart.status == "active",
    )
    if shopper.owner_type == "guest":
        statement = statement.where(Cart.guest_secret_hash == shopper.guest_secret_hash)
    if lock:
        statement = statement.with_for_update()
    cart = session.scalar(statement)
    if cart is None:
        # Same response for missing, wrong-owner, and wrong-secret carts.
        raise HTTPException(status_code=404, detail="Cart not found")
    return cart


def _mutation_replay(session: Session, cart_id: str, key: str, request_hash: str) -> dict | None:
    existing = session.scalar(select(CartMutation).where(
        CartMutation.cart_id == cart_id,
        CartMutation.idempotency_key == key,
    ))
    if existing is None:
        return None
    if not hmac.compare_digest(existing.request_hash, request_hash):
        raise HTTPException(status_code=409, detail="Idempotency key was reused with a different request")
    return existing.result_snapshot


def _record_mutation(session: Session, cart_id: str, key: str, request_hash: str, result: dict) -> None:
    session.add(CartMutation(
        cart_id=cart_id,
        idempotency_key=key,
        request_hash=request_hash,
        result_snapshot=result,
    ))


def _cart_payload(session: Session, cart: Cart) -> dict:
    lines = session.scalars(select(CartLine).where(CartLine.cart_id == cart.id).order_by(CartLine.id)).all()
    subtotal = sum((line.unit_price * line.quantity for line in lines), Decimal("0.00")).quantize(CENT)
    currencies = {line.currency for line in lines}
    return {
        "id": cart.id,
        "owner_type": cart.owner_type,
        "version": cart.version,
        "items": [
            {
                "variant_id": line.variant_id,
                "sku": line.sku_snapshot,
                "name": line.name_snapshot,
                "options": line.options_snapshot,
                "quantity": line.quantity,
                "unit_price": str(line.unit_price),
                "currency": line.currency,
            }
            for line in lines
        ],
        "subtotal": str(subtotal),
        "currency": next(iter(currencies)) if len(currencies) == 1 else None,
    }


def create_guest_cart(session: Session, creation_key: str) -> dict:
    _validate_idempotency(creation_key)
    key_hash = _sha256(creation_key)
    payload_hash = _canonical_hash({"operation": "create_guest_cart"})
    secret = secrets.token_urlsafe(32)
    try:
        with session.begin():
            existing = session.scalar(select(Cart).where(Cart.creation_key_hash == key_hash))
            if existing is not None:
                detail = "Cart creation key was reused" if existing.creation_payload_hash != payload_hash else "Guest credential was already issued and cannot be replayed"
                raise HTTPException(status_code=409, detail=detail)
            cart_id = new_id()
            cart = Cart(
                id=cart_id,
                owner_type="guest",
                owner_id=cart_id,
                guest_secret_hash=_sha256(secret),
                creation_key_hash=key_hash,
                creation_payload_hash=payload_hash,
            )
            session.add(cart)
            session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Guest cart creation identity already exists") from None
    return {"cart_id": cart_id, "cart_secret": secret, "version": 1}


def get_or_create_customer_cart(session: Session, shopper: ShopperContext) -> dict:
    if shopper.owner_type != "customer":
        raise HTTPException(status_code=403, detail="Customer cart access required")
    try:
        with session.begin():
            cart = session.scalar(select(Cart).where(
                Cart.owner_type == "customer", Cart.owner_id == shopper.owner_id, Cart.status == "active"
            ).with_for_update())
            if cart is None:
                cart = Cart(owner_type="customer", owner_id=shopper.owner_id, status="active", version=1)
                session.add(cart)
                session.flush()
                cart_id = cart.id
            else:
                cart_id = cart.id
    except IntegrityError:
        session.rollback()
        cart = session.scalar(select(Cart).where(
            Cart.owner_type == "customer", Cart.owner_id == shopper.owner_id, Cart.status == "active"
        ))
        if cart is None:
            raise
        cart_id = cart.id
    cart = session.get(Cart, cart_id)
    return _cart_payload(session, cart)


def get_cart(session: Session, cart_id: str, shopper: ShopperContext) -> dict:
    cart = _owned_cart(session, cart_id, shopper)
    return _cart_payload(session, cart)


def _expire_checkouts(session: Session, cart_id: str) -> None:
    session.execute(update(CheckoutSnapshot).where(
        CheckoutSnapshot.cart_id == cart_id,
        CheckoutSnapshot.status != "expired",
    ).values(status="expired"))
    session.execute(update(DeliveryFeeOffer).where(
        DeliveryFeeOffer.checkout_id.in_(select(CheckoutSnapshot.id).where(CheckoutSnapshot.cart_id == cart_id)),
        DeliveryFeeOffer.status == "offered",
    ).values(status="expired"))


def upsert_cart_item(session: Session, cart_id: str, shopper: ShopperContext,
                     variant_id: str, quantity: int, idempotency_key: str) -> dict:
    _validate_idempotency(idempotency_key)
    if quantity < 1:
        raise HTTPException(status_code=422, detail="Quantity must be positive; use the remove-item action to delete")
    request_hash = _canonical_hash({"operation": "upsert_item", "variant_id": variant_id, "quantity": quantity})
    with session.begin():
        cart = _owned_cart(session, cart_id, shopper, lock=True)
        replay = _mutation_replay(session, cart.id, idempotency_key, request_hash)
        if replay is not None:
            return replay
        variant = session.scalar(select(ProductVariant).join(Product).where(
            ProductVariant.id == variant_id,
            ProductVariant.active.is_(True),
            Product.status == "published",
        ))
        if variant is None:
            raise HTTPException(status_code=404, detail="Product variant not available")
        line = session.scalar(select(CartLine).where(
            CartLine.cart_id == cart.id, CartLine.variant_id == variant.id
        ).with_for_update())
        if line is None:
            line = CartLine(cart_id=cart.id, variant_id=variant.id, quantity=quantity,
                            sku_snapshot=variant.sku, name_snapshot=variant.product.name,
                            options_snapshot=variant.option_values or {}, unit_price=variant.price,
                            currency=variant.currency)
            session.add(line)
        else:
            line.quantity = quantity
            line.sku_snapshot = variant.sku
            line.name_snapshot = variant.product.name
            line.options_snapshot = variant.option_values or {}
            line.unit_price = variant.price
            line.currency = variant.currency
            line.snapshot_at = datetime.now(timezone.utc)
        cart.version += 1
        _expire_checkouts(session, cart.id)
        session.flush()
        result = _cart_payload(session, cart)
        _record_mutation(session, cart.id, idempotency_key, request_hash, result)
        return result


def remove_cart_item(session: Session, cart_id: str, shopper: ShopperContext,
                     variant_id: str, idempotency_key: str) -> dict:
    _validate_idempotency(idempotency_key)
    request_hash = _canonical_hash({"operation": "remove_item", "variant_id": variant_id})
    with session.begin():
        cart = _owned_cart(session, cart_id, shopper, lock=True)
        replay = _mutation_replay(session, cart.id, idempotency_key, request_hash)
        if replay is not None:
            return replay
        line = session.scalar(select(CartLine).where(
            CartLine.cart_id == cart.id, CartLine.variant_id == variant_id
        ).with_for_update())
        if line is not None:
            session.delete(line)
            cart.version += 1
            _expire_checkouts(session, cart.id)
        session.flush()
        result = _cart_payload(session, cart)
        _record_mutation(session, cart.id, idempotency_key, request_hash, result)
        return result


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _apply_promo(session: Session, code: str | None, subtotal: Decimal, currency: str,
                 now: datetime) -> tuple[PromoRule | None, Decimal]:
    if not code:
        return None, Decimal("0.00")
    normalized = code.strip().upper()
    rule = session.scalar(select(PromoRule).where(PromoRule.code == normalized).with_for_update())
    if rule is None or not rule.active:
        raise HTTPException(status_code=422, detail="Promotion code is not applicable")
    if rule.starts_at and _aware(rule.starts_at) > now or rule.ends_at and _aware(rule.ends_at) <= now:
        raise HTTPException(status_code=422, detail="Promotion code is not currently active")
    if rule.currency != currency or subtotal < rule.minimum_subtotal:
        raise HTTPException(status_code=422, detail="Promotion code is not applicable to this cart")
    discount = subtotal * rule.discount_value / Decimal("100") if rule.discount_type == "percentage" else rule.discount_value
    if rule.maximum_discount is not None:
        discount = min(discount, rule.maximum_discount)
    return rule, min(_money(discount), subtotal)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _checkout_result(quote: CheckoutSnapshot) -> dict:
    return {
        "checkout_id": quote.id,
        "cart_id": quote.cart_id,
        "cart_version": quote.cart_version,
        "status": quote.status,
        "subtotal": str(quote.subtotal),
        "discount": str(quote.discount_amount),
        "delivery_fee": str(quote.delivery_fee) if quote.delivery_fee is not None else None,
        "payable_total": str(quote.payable_total) if quote.payable_total is not None else None,
        "currency": quote.currency,
        "expires_at": quote.expires_at.isoformat(),
    }


def create_checkout_snapshot(session: Session, cart_id: str, shopper: ShopperContext,
                             request: dict, idempotency_key: str) -> dict:
    _validate_idempotency(idempotency_key)
    request_hash = _canonical_hash({"operation": "checkout", **request})
    with session.begin():
        cart = _owned_cart(session, cart_id, shopper, lock=True)
        replay = _mutation_replay(session, cart.id, idempotency_key, request_hash)
        if replay is not None:
            return replay
        lines = session.scalars(select(CartLine).where(CartLine.cart_id == cart.id).order_by(CartLine.id).with_for_update()).all()
        if not lines:
            raise HTTPException(status_code=409, detail="Cannot check out an empty cart")
        currencies: set[str] = set()
        subtotal = Decimal("0.00")
        changed_price = False
        for line in lines:
            variant = session.scalar(select(ProductVariant).join(Product).where(
                ProductVariant.id == line.variant_id,
                ProductVariant.active.is_(True), Product.status == "published",
            ))
            if variant is None:
                raise HTTPException(status_code=409, detail="A cart item is no longer available")
            currencies.add(variant.currency)
            subtotal += variant.price * line.quantity
            changed_price = changed_price or (
                line.unit_price != variant.price or line.currency != variant.currency
                or line.name_snapshot != variant.product.name or line.options_snapshot != (variant.option_values or {})
            )
            line.unit_price = variant.price
            line.currency = variant.currency
            line.sku_snapshot = variant.sku
            line.name_snapshot = variant.product.name
            line.options_snapshot = variant.option_values or {}
            line.snapshot_at = datetime.now(timezone.utc)
        if len(currencies) != 1:
            raise HTTPException(status_code=409, detail="Cart items must use one currency")
        if changed_price:
            cart.version += 1
            _expire_checkouts(session, cart.id)
        subtotal = _money(subtotal)
        now = datetime.now(timezone.utc)
        promo_rule, discount = _apply_promo(session, request.get("promo_code"), subtotal, next(iter(currencies)), now)
        contact = request["contact"]
        fulfillment = request["fulfillment_method"]
        address_snapshot: dict
        pickup_id = None
        rate = None
        fee: Decimal | None
        if fulfillment == "delivery":
            address = request["address"]
            address_snapshot = {
                "city_code": address["city_code"].strip().upper(),
                "zone_code": address["zone_code"].strip().upper(),
                "street": address["street"].strip(),
                "landmark": (address.get("landmark") or "").strip(),
                "instructions": (address.get("instructions") or "").strip(),
            }
            rate = session.scalar(select(DeliveryRate).where(
                DeliveryRate.city_code == address_snapshot["city_code"],
                DeliveryRate.zone_code == address_snapshot["zone_code"],
                DeliveryRate.active.is_(True),
            ).with_for_update())
            if rate is not None and rate.currency != next(iter(currencies)):
                raise HTTPException(status_code=409, detail="Delivery and cart currencies differ")
            fee = rate.fee if rate is not None and not rate.quote_required else None
        else:
            pickup_id = request["pickup_location_id"]
            pickup = session.scalar(select(PickupLocation).where(
                PickupLocation.id == pickup_id, PickupLocation.active.is_(True)
            ).with_for_update())
            if pickup is None:
                raise HTTPException(status_code=422, detail="Pickup location is unavailable")
            address_snapshot = {"pickup_code": pickup.code, "name": pickup.name, "address": pickup.address}
            fee = Decimal("0.00")
        address_fingerprint = _canonical_hash(address_snapshot)
        # A cart may have multiple historical snapshots, but only the newest
        # set of shopper/contact/fulfilment assumptions remains actionable.
        _expire_checkouts(session, cart.id)
        status = "quote_required" if fee is None else "payable"
        total = None if fee is None else _money(subtotal - discount + fee)
        quote = CheckoutSnapshot(
            cart_id=cart.id,
            cart_version=cart.version,
            fulfillment_method=fulfillment,
            contact_snapshot=contact,
            address_snapshot=address_snapshot,
            address_fingerprint=address_fingerprint,
            pickup_location_id=pickup_id,
            delivery_rate_id=rate.id if rate else None,
            delivery_rate_updated_at=rate.updated_at if rate else None,
            promo_rule_id=promo_rule.id if promo_rule else None,
            promo_rule_updated_at=promo_rule.updated_at if promo_rule else None,
            promo_code=promo_rule.code if promo_rule else None,
            subtotal=subtotal,
            discount_amount=discount,
            delivery_fee=fee,
            payable_total=total,
            currency=next(iter(currencies)),
            status=status,
            expires_at=now + CHECKOUT_LIFETIME,
        )
        session.add(quote)
        session.flush()
        result = _checkout_result(quote)
        _record_mutation(session, cart.id, idempotency_key, request_hash, result)
        return result


def _quote_is_current(session: Session, quote: CheckoutSnapshot, cart: Cart, now: datetime) -> bool:
    if quote.status == "expired" or _aware(quote.expires_at) <= now or quote.cart_version != cart.version:
        return False
    if _canonical_hash(quote.address_snapshot) != quote.address_fingerprint:
        return False
    lines = session.scalars(select(CartLine).where(CartLine.cart_id == cart.id)).all()
    for line in lines:
        variant = session.scalar(select(ProductVariant).join(Product).where(
            ProductVariant.id == line.variant_id,
            ProductVariant.active.is_(True), Product.status == "published",
        ))
        if variant is None or variant.price != line.unit_price or variant.currency != line.currency:
            return False
    if quote.delivery_rate_id:
        rate = session.get(DeliveryRate, quote.delivery_rate_id)
        if (rate is None or not rate.active or rate.updated_at != quote.delivery_rate_updated_at
                or (not rate.quote_required and rate.fee != quote.delivery_fee)
                or rate.currency != quote.currency):
            return False
    if quote.pickup_location_id:
        pickup = session.get(PickupLocation, quote.pickup_location_id)
        expected_pickup = ({"pickup_code": pickup.code, "name": pickup.name, "address": pickup.address}
                           if pickup is not None and pickup.active else None)
        if expected_pickup != quote.address_snapshot:
            return False
    if quote.promo_rule_id:
        rule = session.get(PromoRule, quote.promo_rule_id)
        if rule is None or not rule.active or rule.updated_at != quote.promo_rule_updated_at:
            return False
    return True


def offer_delivery_fee(session: Session, principal: CatalogPrincipal, checkout_id: str,
                       fee: Decimal, currency: str, expires_at: datetime,
                       idempotency_key: str) -> dict:
    require_permission(principal, "checkout.quote.offer")
    _validate_idempotency(idempotency_key)
    if fee < 0 or expires_at.tzinfo is None or _aware(expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Offer fee and expiry are invalid")
    request_hash = _canonical_hash({"checkout_id": checkout_id, "fee": fee, "currency": currency, "expires_at": expires_at})
    with session.begin():
        replay = session.scalar(select(DeliveryFeeOffer).where(
            DeliveryFeeOffer.checkout_id == checkout_id,
            DeliveryFeeOffer.idempotency_key == idempotency_key,
        ))
        if replay is not None:
            if not hmac.compare_digest(replay.request_hash, request_hash):
                raise HTTPException(status_code=409, detail="Idempotency key was reused with a different delivery offer")
            return replay.result_snapshot
        quote = session.scalar(select(CheckoutSnapshot).where(CheckoutSnapshot.id == checkout_id).with_for_update())
        if quote is None or quote.fulfillment_method != "delivery" or quote.status != "quote_required":
            raise HTTPException(status_code=409, detail="Checkout is not awaiting a delivery quote")
        cart = session.scalar(select(Cart).where(Cart.id == quote.cart_id).with_for_update())
        now = datetime.now(timezone.utc)
        if cart is None or not _quote_is_current(session, quote, cart, now):
            quote.status = "expired"
            return {**_checkout_result(quote), "status": "expired"}
        if currency != quote.currency:
            raise HTTPException(status_code=409, detail="Offer currency differs from cart currency")
        offer = DeliveryFeeOffer(
            checkout_id=quote.id, fee=fee, currency=currency, offered_by=principal.subject,
            status="offered", expires_at=expires_at, idempotency_key=idempotency_key,
            request_hash=request_hash, result_snapshot={},
        )
        quote.delivery_fee = fee
        quote.payable_total = _money(quote.subtotal - quote.discount_amount + fee)
        quote.status = "offered"
        session.add(offer)
        session.flush()
        result = {**_checkout_result(quote), "offer_id": offer.id}
        offer.result_snapshot = result
        return result


def accept_delivery_fee_offer(session: Session, cart_id: str, shopper: ShopperContext,
                              checkout_id: str, offer_id: str, idempotency_key: str) -> dict:
    _validate_idempotency(idempotency_key)
    request_hash = _canonical_hash({"operation": "accept_delivery_fee", "checkout_id": checkout_id, "offer_id": offer_id})
    with session.begin():
        cart = _owned_cart(session, cart_id, shopper, lock=True)
        replay = _mutation_replay(session, cart.id, idempotency_key, request_hash)
        if replay is not None:
            return replay
        quote = session.scalar(select(CheckoutSnapshot).where(
            CheckoutSnapshot.id == checkout_id, CheckoutSnapshot.cart_id == cart.id
        ).with_for_update())
        offer = session.scalar(select(DeliveryFeeOffer).where(
            DeliveryFeeOffer.id == offer_id, DeliveryFeeOffer.checkout_id == checkout_id
        ).with_for_update())
        now = datetime.now(timezone.utc)
        if quote is None or offer is None or quote.status != "offered" or offer.status != "offered":
            raise HTTPException(status_code=409, detail="Delivery offer is unavailable")
        if _aware(quote.expires_at) <= now or _aware(offer.expires_at) <= now or not _quote_is_current(session, quote, cart, now):
            quote.status = "expired"
            offer.status = "expired"
            result = {**_checkout_result(quote), "status": "expired"}
        else:
            offer.status = "accepted"
            offer.accepted_at = now
            quote.delivery_fee = offer.fee
            quote.payable_total = _money(quote.subtotal - quote.discount_amount + offer.fee)
            quote.status = "payable"
            result = _checkout_result(quote)
        _record_mutation(session, cart.id, idempotency_key, request_hash, result)
        return result


def assert_checkout_payable(session: Session, cart_id: str, shopper: ShopperContext, checkout_id: str) -> dict:
    stale = False
    result = None
    with session.begin():
        cart = _owned_cart(session, cart_id, shopper, lock=True)
        quote = session.scalar(select(CheckoutSnapshot).where(
            CheckoutSnapshot.id == checkout_id, CheckoutSnapshot.cart_id == cart.id
        ).with_for_update())
        if quote is None or quote.status != "payable" or quote.payable_total is None:
            raise HTTPException(status_code=409, detail="Checkout total is unresolved or not accepted")
        stale = not _quote_is_current(session, quote, cart, datetime.now(timezone.utc))
        if stale:
            quote.status = "expired"
        else:
            result = _checkout_result(quote)
    if stale:
        raise HTTPException(status_code=409, detail="Checkout assumptions changed; create a new quote")
    return result
