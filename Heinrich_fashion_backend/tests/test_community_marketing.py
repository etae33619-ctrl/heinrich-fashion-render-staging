from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.catalog.access import CatalogPrincipal
from app.catalog.models import Product
from app.checkout.models import PromoRule
from app.community.models import BusinessEvent, EmailOutbox, RequestAttachment, Review, WishlistItem
from app.community.service import (
    add_request_attachment, add_wishlist, create_product_request, drain_email_outbox,
    list_staff_requests, mark_request_spam, moderate_review, public_banners,
    public_merchandising, public_reviews, read_product_request, remove_wishlist,
    resolve_request_attachment, save_banner, save_merchandising, save_promo,
    set_newsletter_consent, staff_reply, submit_review,
)
from app.db.session import SessionLocal


@pytest.fixture()
def published_product():
    with SessionLocal.begin() as session:
        product = Product(slug="community-dress", name="Community Dress", status="published")
        session.add(product)
        session.flush()
        return product.id


def test_wishlist_ownership_and_published_product_checks(published_product):
    with SessionLocal() as session:
        add_wishlist(session, "customer-a", published_product)
        add_wishlist(session, "customer-b", published_product)
    with SessionLocal() as session:
        assert len(__import__("app.community.service", fromlist=["customer_wishlist"]).customer_wishlist(session, "customer-a")["items"]) == 1
    with SessionLocal() as session:
        remove_wishlist(session, "customer-a", published_product)
    with SessionLocal() as session:
        assert len(__import__("app.community.service", fromlist=["customer_wishlist"]).customer_wishlist(session, "customer-a")["items"]) == 0
        assert len(__import__("app.community.service", fromlist=["customer_wishlist"]).customer_wishlist(session, "customer-b")["items"]) == 1


def test_review_purchase_reference_and_publication_boundary(published_product):
    with SessionLocal() as session:
        created = submit_review(session, "customer-a", published_product, "order-item-1", 5, "Lovely quality", "Great")
    with SessionLocal() as session:
        assert public_reviews(session, published_product)["items"] == []
    denied = CatalogPrincipal("staff-no-review", frozenset())
    with SessionLocal() as session, pytest.raises(HTTPException) as caught:
        moderate_review(session, denied, created["review_id"], "published")
    assert caught.value.status_code == 403
    allowed = CatalogPrincipal("review-moderator", frozenset({"review.moderate"}))
    with SessionLocal() as session:
        moderate_review(session, allowed, created["review_id"], "published")
    with SessionLocal() as session:
        assert public_reviews(session, published_product)["items"][0]["rating"] == 5
    with SessionLocal() as session, pytest.raises(HTTPException) as duplicate:
        submit_review(session, "customer-b", published_product, "order-item-1", 4, "Duplicate", None)
    assert duplicate.value.status_code == 409


def test_product_request_token_attachment_scope_reply_and_spam():
    with SessionLocal() as session:
        created = create_product_request(session, "buyer@example.test", "fr", "Dress request", "Please make this in blue")
    with SessionLocal() as session:
        assert read_product_request(session, created["request_id"], created["access_token"])["status"] == "pending"
        assert session.query(BusinessEvent).filter_by(audience="staff").count() == 1
        assert session.query(BusinessEvent).filter_by(audience="public").count() == 0
    with SessionLocal() as session, pytest.raises(HTTPException) as denied:
        read_product_request(session, created["request_id"], "wrong-token")
    assert denied.value.status_code == 404
    with SessionLocal() as session:
        added = add_request_attachment(session, created["request_id"], created["access_token"],
                                       "reference.png", "image/png", 256, "private/requests/ref-1")

    class FakePrivateStorage:
        def private_url(self, key, *, principal_subject):
            return f"signed-test://{principal_subject}/{key}"

    with SessionLocal() as session:
        url = resolve_request_attachment(session, created["request_id"], added["attachment_id"],
                                         created["access_token"], None, FakePrivateStorage())
    assert url.startswith("signed-test://") and "private/" in url
    with SessionLocal() as session, pytest.raises(HTTPException) as denied_staff:
        resolve_request_attachment(session, created["request_id"], added["attachment_id"], None,
                                   CatalogPrincipal("staff", frozenset()), FakePrivateStorage())
    assert denied_staff.value.status_code == 403

    no_read = CatalogPrincipal("no-read", frozenset())
    with SessionLocal() as session, pytest.raises(HTTPException) as list_denied:
        list_staff_requests(session, no_read)
    assert list_denied.value.status_code == 403
    responder = CatalogPrincipal("support", frozenset({"product_request.read", "product_request.reply"}))
    with SessionLocal() as session:
        assert len(list_staff_requests(session, responder)["items"]) == 1
    with SessionLocal() as session:
        staff_reply(session, responder, created["request_id"], "We will review the suggestion.")
    with SessionLocal() as session:
        assert len(read_product_request(session, created["request_id"], created["access_token"])["replies"]) == 1
    spammer = CatalogPrincipal("moderator", frozenset({"product_request.spam"}))
    with SessionLocal() as session:
        assert mark_request_spam(session, spammer, created["request_id"])["status"] == "spam"
    with SessionLocal() as session:
        queued = session.query(EmailOutbox).all()
        assert queued and all(item.status == "failed" for item in queued)


def test_marketing_permissions_public_events_and_cache_invalidation(published_product):
    with SessionLocal() as session:
        promo = PromoRule(code="SPRING", discount_type="fixed", discount_value=Decimal("2.00"), currency="XAF")
        session.add(promo)
    denied = CatalogPrincipal("no-marketing", frozenset())
    with SessionLocal() as session, pytest.raises(HTTPException) as caught:
        save_banner(session, denied, {"title": "Sale", "active": True})
    assert caught.value.status_code == 403
    manager = CatalogPrincipal("marketing", frozenset({"marketing.manage"}))
    with SessionLocal() as session:
        banner = save_banner(session, manager, {"title": "Sale", "locale": "en", "active": True})
    with SessionLocal() as session:
        assert public_banners(session, "en")["items"][0]["title"] == "Sale"
    with SessionLocal() as session:
        promo_result = save_promo(session, manager, {"code": "SPRING", "discount_type": "fixed",
            "discount_value": Decimal("3"), "minimum_subtotal": Decimal("0"), "currency": "XAF", "active": True})
    with SessionLocal() as session:
        merchandising = save_merchandising(session, manager, "home", published_product, 1, True)
    with SessionLocal() as session:
        assert public_merchandising(session, "home")["items"][0]["product_id"] == published_product
        public_events = session.query(BusinessEvent).filter_by(audience="public").all()
        staff_events = session.query(BusinessEvent).filter_by(audience="staff").all()
        cache_events = session.query(__import__("app.catalog.models", fromlist=["CacheInvalidationEvent"]).CacheInvalidationEvent).all()
        assert any(event.payload.get("banner_id") == banner["id"] for event in public_events)
        assert any(event.event_type == "marketing.promotion.changed" for event in public_events)
        assert staff_events == []
        assert len(cache_events) >= 3
    assert promo_result["code"] == "SPRING" and merchandising["slot"] == "home"


def test_newsletter_explicit_consent_and_localized_idempotent_outbox():
    with SessionLocal() as session:
        set_newsletter_consent(session, "Reader@Example.test", "fr", True)
    with SessionLocal() as session:
        set_newsletter_consent(session, "Reader@Example.test", "fr", True)
    with SessionLocal() as session:
        record = session.query(EmailOutbox).one()
        assert record.locale == "fr" and record.event_type == "newsletter.confirmation"

    class FakeEmailProvider:
        def __init__(self):
            self.keys = []

        def send(self, *, idempotency_key, recipient, subject, body):
            self.keys.append(idempotency_key)
            assert subject and "demande" in body.lower() or "newsletter" in subject.lower()

    provider = FakeEmailProvider()
    assert drain_email_outbox(SessionLocal, provider, limit=3) == 1
    assert len(provider.keys) == 1
    assert drain_email_outbox(SessionLocal, provider, limit=3) == 0
    assert len(provider.keys) == 1


def test_auth_and_live_upload_integrations_fail_closed(client):
    assert client.get("/api/v1/wishlist").status_code == 503
    assert client.post("/api/v1/products/unknown/reviews", json={"rating": 5, "body": "Looks good"}).status_code == 503
    # The endpoint now exists and correctly rejects anonymous staff access.
    assert client.get("/api/v1/staff/events").status_code == 401
    assert client.post("/api/v1/product-requests/unknown/attachments",
        headers={"X-Request-Access": "x"}, json={"filename": "x.png", "content_type": "image/png", "size_bytes": 4}).status_code == 503
