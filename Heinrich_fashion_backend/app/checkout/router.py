from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checkout.models import PickupLocation
from app.checkout.schemas import CartItemInput, CheckoutInput
from app.checkout.service import (
    ShopperContext, accept_delivery_fee_offer, create_checkout_snapshot,
    create_guest_cart, customer_context, get_cart, get_or_create_customer_cart,
    guest_context, remove_cart_item, upsert_cart_item,
)
from app.db.session import get_db_session

router = APIRouter(tags=["cart-checkout"])


def shopper_from_request(request: Request, cart_id: str, authorization: str | None) -> ShopperContext:
    if authorization:
        scheme, _, credential = authorization.partition(" ")
        if scheme.lower() == "cart":
            if not credential or len(credential) > 256:
                raise HTTPException(status_code=401, detail="Invalid cart credential")
            return guest_context(cart_id, credential)
    subject = getattr(request.state, "customer_subject", None)
    if subject:
        return customer_context(subject)
    raise HTTPException(status_code=503, detail="Customer identity integration is not configured")


@router.post("/guest-carts", status_code=201)
def create_guest_cart_route(
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=160),
    session: Session = Depends(get_db_session),
):
    return create_guest_cart(session, idempotency_key)


@router.post("/customer-cart")
def create_or_get_customer_cart_route(request: Request, session: Session = Depends(get_db_session)):
    subject = getattr(request.state, "customer_subject", None)
    if not subject:
        raise HTTPException(status_code=503, detail="Customer identity integration is not configured")
    return get_or_create_customer_cart(session, customer_context(subject))


@router.get("/carts/{cart_id}")
def read_cart_route(
    cart_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_db_session),
):
    return get_cart(session, cart_id, shopper_from_request(request, cart_id, authorization))


@router.post("/carts/{cart_id}/items")
def upsert_cart_item_route(
    cart_id: str,
    item: CartItemInput,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=160),
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_db_session),
):
    shopper = shopper_from_request(request, cart_id, authorization)
    return upsert_cart_item(session, cart_id, shopper, item.variant_id, item.quantity, idempotency_key)


@router.delete("/carts/{cart_id}/items/{variant_id}")
def remove_cart_item_route(
    cart_id: str,
    variant_id: str,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=160),
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_db_session),
):
    shopper = shopper_from_request(request, cart_id, authorization)
    return remove_cart_item(session, cart_id, shopper, variant_id, idempotency_key)


@router.post("/carts/{cart_id}/checkout")
def create_checkout_route(
    cart_id: str,
    checkout: CheckoutInput,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=160),
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_db_session),
):
    shopper = shopper_from_request(request, cart_id, authorization)
    return create_checkout_snapshot(
        session, cart_id, shopper, checkout.model_dump(mode="json"), idempotency_key
    )


@router.post("/carts/{cart_id}/checkouts/{checkout_id}/delivery-offers/{offer_id}/accept")
def accept_delivery_offer_route(
    cart_id: str,
    checkout_id: str,
    offer_id: str,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=160),
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_db_session),
):
    shopper = shopper_from_request(request, cart_id, authorization)
    return accept_delivery_fee_offer(
        session, cart_id, shopper, checkout_id, offer_id, idempotency_key
    )


@router.get("/checkout/pickup-locations")
def list_pickup_locations(session: Session = Depends(get_db_session)):
    locations = session.scalars(select(PickupLocation).where(
        PickupLocation.active.is_(True)
    ).order_by(PickupLocation.name, PickupLocation.id)).all()
    return {"items": [{"id": row.id, "code": row.code, "name": row.name, "address": row.address} for row in locations]}
