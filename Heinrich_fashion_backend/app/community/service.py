import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Protocol

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.catalog.access import CatalogPrincipal, require_permission
from app.catalog.models import CacheInvalidationEvent, Product
from app.catalog.storage import new_upload_object
from app.checkout.models import PromoRule
from app.community.models import (
    Banner, BusinessEvent, EmailOutbox, MerchandisingSlot, NewsletterConsent,
    ProductRequest, ProductRequestReply, RequestAttachment, Review, WishlistItem,
)
from app.catalog.models import new_id


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _event(session: Session, name: str, audience: str, payload: dict) -> None:
    session.add(BusinessEvent(event_type=name, audience=audience, payload=payload))


def _invalidate(session: Session, aggregate: str, identity: str, reason: str) -> None:
    session.add(CacheInvalidationEvent(aggregate_type=aggregate, aggregate_id=identity, reason=reason))


def customer_wishlist(session: Session, customer_id: str) -> dict:
    rows = session.execute(select(WishlistItem, Product).join(Product).where(
        WishlistItem.customer_id == customer_id, Product.status == "published"
    ).order_by(WishlistItem.created_at.desc())).all()
    return {"items": [{"product_id": item.product_id, "slug": product.slug, "name": product.name}
                       for item, product in rows]}


def add_wishlist(session: Session, customer_id: str, product_id: str) -> dict:
    with session.begin():
        product = session.scalar(select(Product).where(Product.id == product_id, Product.status == "published"))
        if product is None:
            raise HTTPException(status_code=404, detail="Product not found")
        existing = session.scalar(select(WishlistItem).where(
            WishlistItem.customer_id == customer_id, WishlistItem.product_id == product_id
        ))
        if existing is None:
            session.add(WishlistItem(customer_id=customer_id, product_id=product_id))
    return {"product_id": product_id, "saved": True}


def remove_wishlist(session: Session, customer_id: str, product_id: str) -> dict:
    with session.begin():
        row = session.scalar(select(WishlistItem).where(
            WishlistItem.customer_id == customer_id, WishlistItem.product_id == product_id
        ))
        if row is not None:
            session.delete(row)
    return {"product_id": product_id, "saved": False}


def submit_review(session: Session, customer_id: str, product_id: str, order_item_ref: str,
                  rating: int, body: str, title: str | None) -> dict:
    with session.begin():
        product = session.scalar(select(Product).where(Product.id == product_id, Product.status == "published"))
        if product is None:
            raise HTTPException(status_code=404, detail="Product not found")
        if session.scalar(select(Review.id).where(Review.order_item_ref == order_item_ref)):
            raise HTTPException(status_code=409, detail="This purchase has already been reviewed")
        review = Review(product_id=product_id, customer_id=customer_id, order_item_ref=order_item_ref,
                        rating=rating, title=title, body=body, status="pending")
        session.add(review)
        session.flush()
        _event(session, "review.submitted", "staff", {"review_id": review.id, "product_id": product_id})
        return {"review_id": review.id, "status": review.status}


def public_reviews(session: Session, product_id: str) -> dict:
    rows = session.scalars(select(Review).join(Product).where(
        Review.product_id == product_id, Review.status == "published", Product.status == "published"
    ).order_by(Review.created_at.desc())).all()
    return {"items": [{"id": row.id, "rating": row.rating, "title": row.title, "body": row.body,
                       "created_at": row.created_at.isoformat()} for row in rows]}


def moderate_review(session: Session, principal: CatalogPrincipal, review_id: str, status: str) -> dict:
    require_permission(principal, "review.moderate")
    if status not in {"published", "rejected"}:
        raise HTTPException(status_code=422, detail="Invalid review decision")
    with session.begin():
        row = session.scalar(select(Review).where(Review.id == review_id).with_for_update())
        if row is None:
            raise HTTPException(status_code=404, detail="Review not found")
        row.status = status
        _invalidate(session, "product_reviews", row.product_id, status)
        _event(session, "review.moderated", "staff", {"review_id": row.id, "status": status})
        return {"review_id": row.id, "status": row.status}


def create_product_request(session: Session, email: str, locale: str, subject: str,
                           message: str) -> dict:
    token = secrets.token_urlsafe(32)
    request_id = new_id()
    with session.begin():
        row = ProductRequest(id=request_id, owner_type="guest", owner_id=request_id,
                             guest_secret_hash=_hash(token), email=email.strip().lower(),
                             locale=locale if locale in {"en", "fr"} else "en",
                             subject=subject, message=message)
        session.add(row)
        session.flush()
        _event(session, "product_request.created", "staff", {"request_id": request_id})
        session.add(EmailOutbox(event_type="product_request.received", idempotency_key=f"request:{request_id}:received",
                                recipient=row.email, locale=row.locale,
                                payload={"request_id": request_id, "subject": subject}))
    return {"request_id": request_id, "access_token": token, "status": "pending"}


def _owned_request(session: Session, request_id: str, token: str) -> ProductRequest:
    row = session.scalar(select(ProductRequest).where(ProductRequest.id == request_id,
                                                       ProductRequest.guest_secret_hash == _hash(token)))
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    return row


def read_product_request(session: Session, request_id: str, token: str) -> dict:
    row = _owned_request(session, request_id, token)
    replies = session.scalars(select(ProductRequestReply).where(ProductRequestReply.request_id == row.id)
                              .order_by(ProductRequestReply.created_at)).all()
    attachments = session.scalars(select(RequestAttachment).where(RequestAttachment.request_id == row.id)).all()
    return {"id": row.id, "subject": row.subject, "message": row.message, "status": row.status,
            "replies": [{"body": reply.body, "created_at": reply.created_at.isoformat()} for reply in replies],
            "attachments": [{"id": a.id, "filename": a.filename} for a in attachments]}


def add_request_attachment(session: Session, request_id: str, token: str, filename: str,
                           content_type: str, size_bytes: int, trusted_private_key: str) -> dict:
    if not trusted_private_key.startswith("private/") or size_bytes < 1 or size_bytes > 10_000_000:
        raise HTTPException(status_code=422, detail="Invalid private attachment metadata")
    with session.begin():
        row = _owned_request(session, request_id, token)
        if row.status in {"spam", "closed"}:
            raise HTTPException(status_code=409, detail="Request does not accept attachments")
        attachment = RequestAttachment(request_id=row.id, object_key=trusted_private_key, filename=filename,
                                       content_type=content_type, size_bytes=size_bytes, uploaded_by=row.owner_id)
        session.add(attachment)
        session.flush()
        return {"attachment_id": attachment.id, "status": "recorded"}


def resolve_request_attachment(session: Session, request_id: str, attachment_id: str,
                               token: str | None, principal: CatalogPrincipal | None,
                               storage) -> str:
    attachment = session.scalar(select(RequestAttachment).where(
        RequestAttachment.id == attachment_id, RequestAttachment.request_id == request_id
    ))
    request_row = session.get(ProductRequest, request_id)
    if attachment is None or request_row is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    if token:
        _owned_request(session, request_id, token)
    elif principal:
        require_permission(principal, "product_request.attachment.read")
    else:
        raise HTTPException(status_code=401, detail="Authentication required")
    return storage.private_url(attachment.object_key, principal_subject=principal.subject if principal else request_row.owner_id)


def list_staff_requests(session: Session, principal: CatalogPrincipal, status: str | None = None) -> dict:
    require_permission(principal, "product_request.read")
    statement = select(ProductRequest).order_by(ProductRequest.created_at)
    if status:
        statement = statement.where(ProductRequest.status == status)
    rows = session.scalars(statement.limit(100)).all()
    return {"items": [{"id": row.id, "email": row.email, "subject": row.subject,
                       "message": row.message, "status": row.status} for row in rows]}


def staff_reply(session: Session, principal: CatalogPrincipal, request_id: str, body: str) -> dict:
    require_permission(principal, "product_request.reply")
    with session.begin():
        row = session.scalar(select(ProductRequest).where(ProductRequest.id == request_id).with_for_update())
        if row is None or row.status in {"spam", "closed"}:
            raise HTTPException(status_code=404, detail="Request not found")
        reply = ProductRequestReply(request_id=row.id, staff_subject=principal.subject, body=body)
        session.add(reply)
        row.status = "replied"
        session.flush()
        key = f"request:{row.id}:reply:{reply.id}"
        session.add(EmailOutbox(event_type="product_request.replied", idempotency_key=key,
                                recipient=row.email, locale=row.locale,
                                payload={"request_id": row.id, "reply": body}))
        _event(session, "product_request.replied", "staff", {"request_id": row.id, "reply_id": reply.id})
        return {"reply_id": reply.id, "status": row.status}


def mark_request_spam(session: Session, principal: CatalogPrincipal, request_id: str) -> dict:
    require_permission(principal, "product_request.spam")
    with session.begin():
        row = session.scalar(select(ProductRequest).where(ProductRequest.id == request_id).with_for_update())
        if row is None:
            raise HTTPException(status_code=404, detail="Request not found")
        row.status = "spam"
        session.execute(update(EmailOutbox).where(
            EmailOutbox.idempotency_key.like(f"request:{row.id}:%"),
            EmailOutbox.status == "pending",
        ).values(status="failed", last_error="Suppressed after spam moderation"))
        _event(session, "product_request.spam_marked", "staff", {"request_id": row.id, "staff": principal.subject})
        return {"request_id": row.id, "status": row.status}


def public_banners(session: Session, locale: str) -> dict:
    now = datetime.now(timezone.utc)
    rows = session.scalars(select(Banner).where(Banner.active.is_(True), Banner.locale == locale,
        (Banner.starts_at.is_(None) | (Banner.starts_at <= now)),
        (Banner.ends_at.is_(None) | (Banner.ends_at > now))).order_by(Banner.sort_order, Banner.id)).all()
    return {"items": [{"title": row.title, "body": row.body, "image_url": row.image_url,
                       "target_url": row.target_url, "locale": row.locale} for row in rows]}


def save_banner(session: Session, principal: CatalogPrincipal, data: dict, banner_id: str | None = None) -> dict:
    require_permission(principal, "marketing.manage")
    with session.begin():
        row = session.get(Banner, banner_id) if banner_id else Banner()
        if row is None:
            raise HTTPException(status_code=404, detail="Banner not found")
        for field in ("title", "body", "image_url", "target_url", "locale", "sort_order", "starts_at", "ends_at", "active"):
            if field in data:
                setattr(row, field, data[field])
        session.add(row)
        session.flush()
        _invalidate(session, "marketing_banner", row.id, "updated")
        _event(session, "marketing.banner.changed", "public", {"banner_id": row.id})
        return {"id": row.id, "active": row.active}


def save_promo(session: Session, principal: CatalogPrincipal, data: dict, promo_id: str | None = None) -> dict:
    require_permission(principal, "marketing.manage")
    with session.begin():
        row = session.get(PromoRule, promo_id) if promo_id else PromoRule(code=data["code"].upper(),
            discount_type=data["discount_type"], discount_value=data["discount_value"])
        if row is None:
            raise HTTPException(status_code=404, detail="Promotion not found")
        for field in ("code", "discount_type", "discount_value", "minimum_subtotal", "maximum_discount",
                      "currency", "active", "starts_at", "ends_at"):
            if field in data:
                setattr(row, field, data[field])
        row.code = row.code.upper()
        session.add(row)
        session.flush()
        _invalidate(session, "promotion", row.id, "updated")
        _event(session, "marketing.promotion.changed", "public", {"promo_id": row.id})
        return {"id": row.id, "code": row.code, "active": row.active}


def save_merchandising(session: Session, principal: CatalogPrincipal, slot: str, product_id: str,
                       sort_order: int, active: bool) -> dict:
    require_permission(principal, "marketing.manage")
    with session.begin():
        product = session.scalar(select(Product).where(Product.id == product_id, Product.status == "published"))
        if product is None:
            raise HTTPException(status_code=404, detail="Published product not found")
        row = session.scalar(select(MerchandisingSlot).where(MerchandisingSlot.slot_code == slot,
                                                              MerchandisingSlot.product_id == product_id))
        if row is None:
            row = MerchandisingSlot(slot_code=slot, product_id=product_id)
        row.sort_order, row.active = sort_order, active
        session.add(row)
        session.flush()
        _invalidate(session, "merchandising", row.id, "updated")
        _event(session, "marketing.merchandising.changed", "public", {"slot": slot})
        return {"id": row.id, "slot": slot}


def public_merchandising(session: Session, slot: str) -> dict:
    rows = session.execute(select(MerchandisingSlot, Product).join(Product).where(
        MerchandisingSlot.slot_code == slot, MerchandisingSlot.active.is_(True), Product.status == "published"
    ).order_by(MerchandisingSlot.sort_order, MerchandisingSlot.id)).all()
    return {"items": [{"product_id": slot_row.product_id, "slug": product.slug, "name": product.name}
                       for slot_row, product in rows]}


def set_newsletter_consent(session: Session, email: str, locale: str, consent: bool) -> dict:
    normalized = email.strip().lower()
    with session.begin():
        row = session.scalar(select(NewsletterConsent).where(NewsletterConsent.email_normalized == normalized).with_for_update())
        newly_consented = bool(consent and (row is None or not row.consent))
        if row is None:
            row = NewsletterConsent(email_normalized=normalized, locale=locale if locale in {"en", "fr"} else "en", consent=consent)
        row.consent = consent
        row.locale = locale if locale in {"en", "fr"} else "en"
        row.consented_at = datetime.now(timezone.utc) if consent else None
        session.add(row)
        session.flush()
        if newly_consented:
            session.add(EmailOutbox(event_type="newsletter.confirmation", idempotency_key=f"newsletter:{row.id}:{row.consented_at.isoformat()}",
                                    recipient=normalized, locale=row.locale, payload={"email": normalized}))
        _event(session, "newsletter.consent.changed", "staff", {"consent_id": row.id, "consent": consent})
        return {"status": "recorded", "consent": consent}


class EmailProvider(Protocol):
    def send(self, *, idempotency_key: str, recipient: str, subject: str, body: str) -> None: ...


EMAIL_TEMPLATES = {
    "en": {
        "newsletter.confirmation": ("Newsletter subscription", "Your request to receive Heinrich Fashion updates was recorded."),
        "product_request.received": ("We received your product request", "We received: {subject}"),
        "product_request.replied": ("A reply to your product request", "{reply}"),
    },
    "fr": {
        "newsletter.confirmation": ("Inscription à la newsletter", "Votre demande de recevoir les actualités Heinrich Fashion a été enregistrée."),
        "product_request.received": ("Demande produit reçue", "Nous avons reçu : {subject}"),
        "product_request.replied": ("Réponse à votre demande produit", "{reply}"),
    },
}


def drain_email_outbox(session_factory, provider: EmailProvider, limit: int = 20) -> int:
    """Bounded sequential worker; provider must deduplicate by idempotency key."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    sent = 0
    for _ in range(limit):
        now = datetime.now(timezone.utc)
        with session_factory() as session, session.begin():
            item = session.scalar(select(EmailOutbox).where(
                (EmailOutbox.status == "pending") | ((EmailOutbox.status == "processing") &
                                                       (EmailOutbox.claimed_until < now)),
                EmailOutbox.available_at <= now,
            ).order_by(EmailOutbox.created_at, EmailOutbox.id).with_for_update(skip_locked=True).limit(1))
            if item is None:
                break
            item.status = "processing"
            item.claimed_until = now + timedelta(minutes=2)
            item.attempts += 1
            snapshot = (item.id, item.event_type, item.idempotency_key, item.recipient, item.locale, dict(item.payload), item.attempts)
        item_id, event_type, key, recipient, locale, payload, attempts = snapshot
        subject, body_template = EMAIL_TEMPLATES[locale if locale in EMAIL_TEMPLATES else "en"][event_type]
        try:
            provider.send(idempotency_key=key, recipient=recipient, subject=subject,
                          body=body_template.format(**payload))
        except Exception as exc:
            with session_factory() as session, session.begin():
                item = session.get(EmailOutbox, item_id)
                if item and item.status == "processing":
                    item.status = "pending"
                    item.available_at = datetime.now(timezone.utc) + timedelta(seconds=min(3600, 2 ** min(attempts, 11)))
                    item.last_error = str(exc)[:500]
                    item.claimed_until = None
            continue
        with session_factory() as session, session.begin():
            item = session.get(EmailOutbox, item_id)
            if item and item.status == "processing":
                item.status = "sent"
                item.sent_at = datetime.now(timezone.utc)
                item.claimed_until = None
                sent += 1
    return sent
