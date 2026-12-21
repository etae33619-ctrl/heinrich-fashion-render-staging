from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.catalog.access import CatalogPrincipal
from app.catalog.models import Product, ProductVariant
from app.checkout.models import DeliveryRate, PickupLocation, PromoRule
from app.checkout.service import (
    accept_delivery_fee_offer, assert_checkout_payable, create_checkout_snapshot,
    create_guest_cart, customer_context, get_cart, offer_delivery_fee,
    upsert_cart_item,
)
from app.db.session import SessionLocal


@pytest.fixture()
def checkout_records():
    with SessionLocal.begin() as session:
        product = Product(slug="checkout-shirt", name="Checkout Shirt", status="published")
        variant = ProductVariant(product=product, sku="HF-CHECKOUT-M", price=Decimal("100.00"),
                                 currency="XAF", option_values={"size": "M"})
        session.add(product)
        session.flush()
        rate = DeliveryRate(city_code="DOUALA", zone_code="AKWA", fee=Decimal("5.00"), currency="XAF")
        unknown = DeliveryRate(city_code="YAOUNDE", zone_code="CENTRE", fee=None,
                               quote_required=True, currency="XAF")
        promo = PromoRule(code="SAVE10", discount_type="percentage", discount_value=Decimal("10.00"),
                          currency="XAF")
        pickup = PickupLocation(code="STORE-1", name="Main Store", address="1 Market Road")
        session.add_all([rate, unknown, promo, pickup])
        session.flush()
        return {"variant_id": variant.id, "rate_id": rate.id, "promo_id": promo.id,
                "pickup_id": pickup.id, "unknown_rate_id": unknown.id}


def _guest_with_line(records):
    with SessionLocal() as session:
        created = create_guest_cart(session, "create-guest-cart")
    shopper = __import__("app.checkout.service", fromlist=["guest_context"]).guest_context(
        created["cart_id"], created["cart_secret"]
    )
    with SessionLocal() as session:
        cart = upsert_cart_item(session, created["cart_id"], shopper, records["variant_id"], 2, "add-line")
    return created, shopper, cart


def test_guest_cart_price_is_server_owned_and_scoped(checkout_records):
    created, shopper, cart = _guest_with_line(checkout_records)
    assert cart["subtotal"] == "200.00"
    assert cart["items"][0]["unit_price"] == "100.00"
    assert created["cart_secret"]
    with SessionLocal() as session:
        with pytest.raises(HTTPException) as denied:
            get_cart(session, created["cart_id"], customer_context("different-shopper"))
        assert denied.value.status_code == 404
        assert get_cart(session, created["cart_id"], shopper)["id"] == created["cart_id"]


def test_cart_mutation_idempotency_replays_and_rejects_changed_payload(checkout_records):
    created, shopper, _ = _guest_with_line(checkout_records)
    with SessionLocal() as session:
        replay = upsert_cart_item(session, created["cart_id"], shopper,
                                  checkout_records["variant_id"], 2, "add-line")
    assert replay["items"][0]["quantity"] == 2
    with SessionLocal() as session, pytest.raises(HTTPException) as conflict:
        upsert_cart_item(session, created["cart_id"], shopper,
                         checkout_records["variant_id"], 3, "add-line")
    assert conflict.value.status_code == 409


def test_unresolved_delivery_fee_blocks_payable_and_offer_can_be_accepted(checkout_records):
    created, shopper, _ = _guest_with_line(checkout_records)
    request = {"contact": {"full_name": "Buyer", "phone": "+237600000000", "email": None},
               "fulfillment_method": "delivery",
               "address": {"city_code": "YAOUNDE", "zone_code": "CENTRE", "street": "2 Avenue"},
               "pickup_location_id": None, "promo_code": "SAVE10"}
    with SessionLocal() as session:
        quote = create_checkout_snapshot(session, created["cart_id"], shopper, request, "quote-1")
    assert quote["status"] == "quote_required"
    assert quote["delivery_fee"] is None and quote["payable_total"] is None
    with SessionLocal() as session, pytest.raises(HTTPException) as blocked:
        assert_checkout_payable(session, created["cart_id"], shopper, quote["checkout_id"])
    assert blocked.value.status_code == 409

    principal = CatalogPrincipal("staff-quote", frozenset({"checkout.quote.offer"}))
    expiry = datetime.now(timezone.utc) + timedelta(minutes=15)
    with SessionLocal() as session:
        offered = offer_delivery_fee(session, principal, quote["checkout_id"], Decimal("12.00"),
                                    "XAF", expiry, "offer-1")
    assert offered["status"] == "offered"
    with SessionLocal() as session:
        accepted = accept_delivery_fee_offer(session, created["cart_id"], shopper,
                                               quote["checkout_id"], offered["offer_id"], "accept-1")
    assert accepted["status"] == "payable"
    assert accepted["payable_total"] == "192.00"
    with SessionLocal() as session:
        assert assert_checkout_payable(session, created["cart_id"], shopper,
                                       quote["checkout_id"])["payable_total"] == "192.00"


def test_rate_promo_and_address_changes_expire_previous_checkout(checkout_records):
    created, shopper, _ = _guest_with_line(checkout_records)
    request = {"contact": {"full_name": "Buyer", "phone": "+237600000000", "email": None},
               "fulfillment_method": "delivery",
               "address": {"city_code": "DOUALA", "zone_code": "AKWA", "street": "3 Rue"},
               "pickup_location_id": None, "promo_code": "SAVE10"}
    with SessionLocal() as session:
        first = create_checkout_snapshot(session, created["cart_id"], shopper, request, "checkout-1")
    assert first["status"] == "payable" and first["payable_total"] == "185.00"
    request["address"]["street"] = "4 Rue"
    with SessionLocal() as session:
        second = create_checkout_snapshot(session, created["cart_id"], shopper, request, "checkout-2")
    with SessionLocal() as session, pytest.raises(HTTPException) as stale:
        assert_checkout_payable(session, created["cart_id"], shopper, first["checkout_id"])
    assert stale.value.status_code == 409
    with SessionLocal() as session:
        assert assert_checkout_payable(session, created["cart_id"], shopper,
                                       second["checkout_id"])["payable_total"] == "185.00"


def test_pickup_uses_active_location_and_zero_fee_assumption(checkout_records):
    created, shopper, _ = _guest_with_line(checkout_records)
    request = {"contact": {"full_name": "Buyer", "phone": "+237600000000", "email": None},
               "fulfillment_method": "pickup", "address": None,
               "pickup_location_id": checkout_records["pickup_id"], "promo_code": None}
    with SessionLocal() as session:
        result = create_checkout_snapshot(session, created["cart_id"], shopper, request, "pickup-1")
    assert result["status"] == "payable" and result["delivery_fee"] == "0.00"
    assert result["payable_total"] == "200.00"


def test_customer_identity_is_fail_closed_when_adapter_is_missing(client):
    response = client.post("/api/v1/customer-cart")
    assert response.status_code == 503
