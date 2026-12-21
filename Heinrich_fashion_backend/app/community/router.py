from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.access import CatalogPrincipal, require_permission
from app.catalog.models import Product
from app.checkout.models import PromoRule
from app.community.models import Banner, BusinessEvent, NewsletterConsent, Review
from app.community.service import (
    add_request_attachment, add_wishlist, create_product_request, customer_wishlist,
    list_staff_requests, mark_request_spam, moderate_review, public_banners, public_merchandising,
    public_reviews, read_product_request, remove_wishlist, resolve_request_attachment, save_banner, save_merchandising,
    save_promo, set_newsletter_consent, staff_reply, submit_review,
)
from app.core.config import get_settings
from app.operations.models import SettingVersion
from app.db.session import get_db_session
from app.staff.auth import active_principal

router = APIRouter(tags=["community-marketing"])


class ProductRequestInput(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    locale: str = "en"
    subject: str = Field(min_length=3, max_length=160)
    message: str = Field(min_length=10, max_length=5000)


class AttachmentInput(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=3, max_length=120)
    size_bytes: int = Field(gt=0, le=10_000_000)


class ReplyInput(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class ReviewInput(BaseModel):
    rating: int = Field(ge=1, le=5)
    title: str | None = Field(default=None, max_length=160)
    body: str = Field(min_length=5, max_length=3000)


class ReviewDecision(BaseModel):
    status: Literal["published", "rejected"]


class NewsletterInput(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    locale: str = "en"
    consent: bool


class BannerInput(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    body: str | None = Field(default=None, max_length=500)
    image_url: str | None = Field(default=None, max_length=1000)
    target_url: str | None = Field(default=None, max_length=1000)
    locale: str = "en"
    sort_order: int = 0
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    active: bool = False


class PromoInput(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    discount_type: Literal["percentage", "fixed"]
    discount_value: Decimal = Field(gt=0)
    minimum_subtotal: Decimal = Field(default=Decimal("0"), ge=0)
    maximum_discount: Decimal | None = Field(default=None, ge=0)
    currency: str = "XAF"
    active: bool = True
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class MerchandisingInput(BaseModel):
    product_id: str
    sort_order: int = 0
    active: bool = True


def customer_subject(request: Request) -> str:
    subject = getattr(request.state, "customer_subject", None)
    if not subject:
        raise HTTPException(status_code=503, detail="Customer identity integration is not configured")
    return subject


def staff_principal(request: Request) -> CatalogPrincipal:
    return active_principal(request)


@router.get("/wishlist")
def wishlist(request: Request, session: Session = Depends(get_db_session)):
    return customer_wishlist(session, customer_subject(request))


@router.post("/wishlist/{product_id}", status_code=201)
def wishlist_add(product_id: str, request: Request, session: Session = Depends(get_db_session)):
    return add_wishlist(session, customer_subject(request), product_id)


@router.delete("/wishlist/{product_id}")
def wishlist_remove(product_id: str, request: Request, session: Session = Depends(get_db_session)):
    return remove_wishlist(session, customer_subject(request), product_id)


@router.get("/products/{product_id}/reviews")
def reviews(product_id: str, response: Response, session: Session = Depends(get_db_session)):
    result = public_reviews(session, product_id)
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return result


@router.post("/products/{product_id}/reviews", status_code=201)
def review_submit(product_id: str, body: ReviewInput, request: Request, session: Session = Depends(get_db_session)):
    subject = customer_subject(request)
    eligibility = getattr(request.state, "review_eligibility", None)
    if not isinstance(eligibility, dict):
        raise HTTPException(status_code=503, detail="Order review eligibility integration is not configured")
    if eligibility.get("customer_id") != subject or eligibility.get("product_id") != product_id or not eligibility.get("order_item_ref"):
        raise HTTPException(status_code=403, detail="A verified purchase is required to review this product")
    return submit_review(session, subject, product_id, eligibility["order_item_ref"], body.rating, body.body, body.title)


@router.put("/staff/reviews/{review_id}")
def review_moderate(review_id: str, body: ReviewDecision, request: Request,
                    session: Session = Depends(get_db_session)):
    return moderate_review(session, staff_principal(request), review_id, body.status)


@router.get("/staff/reviews")
def staff_reviews(request: Request, status: Literal["pending", "published", "rejected"] | None = None,
                  session: Session = Depends(get_db_session)):
    require_permission(staff_principal(request), "review.moderate")
    query = select(Review).order_by(Review.created_at.desc(), Review.id)
    if status:
        query = query.where(Review.status == status)
    rows = session.scalars(query.limit(200)).all()
    return {"items": [{"id": row.id, "product_id": row.product_id, "customer_id": row.customer_id,
                       "rating": row.rating, "title": row.title, "body": row.body,
                       "status": row.status, "created_at": row.created_at.isoformat() if row.created_at else None}
                      for row in rows]}


@router.post("/product-requests", status_code=201)
def product_request_create(body: ProductRequestInput, session: Session = Depends(get_db_session)):
    return create_product_request(session, str(body.email), body.locale, body.subject, body.message)


@router.get("/product-requests/{request_id}")
def product_request_read(request_id: str, token: str = Header(alias="X-Request-Access"),
                         session: Session = Depends(get_db_session)):
    return read_product_request(session, request_id, token)


@router.post("/product-requests/{request_id}/attachments", status_code=201)
def product_request_attach(request_id: str, body: AttachmentInput, request: Request,
                           token: str = Header(alias="X-Request-Access"),
                           session: Session = Depends(get_db_session)):
    key = getattr(request.state, "private_upload_object_key", None)
    if not key:
        raise HTTPException(status_code=503, detail="Private upload provider is not configured")
    return add_request_attachment(session, request_id, token, body.filename, body.content_type,
                                  body.size_bytes, key)


@router.get("/product-requests/{request_id}/attachments/{attachment_id}")
def product_request_attachment_read(request_id: str, attachment_id: str, request: Request,
                                    token: str | None = Header(default=None, alias="X-Request-Access"),
                                    session: Session = Depends(get_db_session)):
    storage = getattr(request.app.state, "private_attachment_storage", None)
    if storage is None:
        raise HTTPException(status_code=503, detail="Private attachment provider is not configured")
    principal = getattr(request.state, "staff_principal", None)
    if not isinstance(principal, CatalogPrincipal):
        principal = None
    return {"url": resolve_request_attachment(session, request_id, attachment_id, token, principal, storage)}


@router.get("/staff/product-requests")
def staff_requests(request: Request, status: str | None = Query(default=None), session: Session = Depends(get_db_session)):
    return list_staff_requests(session, staff_principal(request), status)


@router.post("/staff/product-requests/{request_id}/replies", status_code=201)
def staff_request_reply(request_id: str, body: ReplyInput, request: Request, session: Session = Depends(get_db_session)):
    return staff_reply(session, staff_principal(request), request_id, body.body)


@router.post("/staff/product-requests/{request_id}/spam")
def staff_request_spam(request_id: str, request: Request, session: Session = Depends(get_db_session)):
    return mark_request_spam(session, staff_principal(request), request_id)


@router.get("/events/public")
def public_events(after: int = 0, session: Session = Depends(get_db_session)):
    rows = session.scalars(select(BusinessEvent).where(BusinessEvent.audience == "public", BusinessEvent.id > after)
                            .order_by(BusinessEvent.id).limit(100)).all()
    return {"items": [{"id": row.id, "type": row.event_type, "payload": row.payload,
                       "created_at": row.created_at.isoformat()} for row in rows]}


@router.get("/staff/events")
def staff_events(request: Request, after: int = 0, session: Session = Depends(get_db_session)):
    principal = staff_principal(request)
    require_permission(principal, "events.staff.read")
    rows = session.scalars(select(BusinessEvent).where(BusinessEvent.audience == "staff", BusinessEvent.id > after)
                            .order_by(BusinessEvent.id).limit(100)).all()
    return {"items": [{"id": row.id, "type": row.event_type, "payload": row.payload,
                       "created_at": row.created_at.isoformat()} for row in rows]}


@router.get("/marketing/banners")
def banners(response: Response, locale: str = "en", session: Session = Depends(get_db_session)):
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return public_banners(session, locale)


@router.get("/marketing/merchandising/{slot}")
def merchandising(slot: str, response: Response, session: Session = Depends(get_db_session)):
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return public_merchandising(session, slot)


@router.get("/marketing/whatsapp")
def whatsapp_contact(response: Response, session: Session = Depends(get_db_session)):
    setting = session.scalar(select(SettingVersion).where(SettingVersion.setting_key == "whatsapp_contact_url")
                             .order_by(SettingVersion.version.desc()).limit(1))
    url = setting.value["value"] if setting else get_settings().whatsapp_contact_url
    response.headers["Cache-Control"] = "public, max-age=300"
    return {"url": url}


@router.put("/staff/marketing/banners/{banner_id}")
def banner_update(banner_id: str, body: BannerInput, request: Request, session: Session = Depends(get_db_session)):
    return save_banner(session, staff_principal(request), body.model_dump(exclude_unset=True), banner_id)


@router.get("/staff/marketing/banners")
def staff_banners(request: Request, session: Session = Depends(get_db_session)):
    require_permission(staff_principal(request), "marketing.manage")
    rows = session.scalars(select(Banner).order_by(Banner.sort_order, Banner.id).limit(200)).all()
    return {"items": [{"id": row.id, "title": row.title, "body": row.body, "locale": row.locale,
                       "image_url": row.image_url, "target_url": row.target_url, "active": row.active,
                       "sort_order": row.sort_order,
                       "starts_at": row.starts_at.isoformat() if row.starts_at else None,
                       "ends_at": row.ends_at.isoformat() if row.ends_at else None} for row in rows]}


@router.post("/staff/marketing/banners", status_code=201)
def banner_create(body: BannerInput, request: Request, session: Session = Depends(get_db_session)):
    return save_banner(session, staff_principal(request), body.model_dump(exclude_unset=True))


@router.post("/staff/marketing/promotions", status_code=201)
def promo_create(body: PromoInput, request: Request, session: Session = Depends(get_db_session)):
    return save_promo(session, staff_principal(request), body.model_dump(exclude_unset=True))


@router.get("/staff/marketing/promotions")
def staff_promotions(request: Request, session: Session = Depends(get_db_session)):
    require_permission(staff_principal(request), "marketing.manage")
    rows = session.scalars(select(PromoRule).order_by(PromoRule.code).limit(200)).all()
    return {"items": [{"id": row.id, "code": row.code, "discount_type": row.discount_type,
                       "discount_value": str(row.discount_value), "minimum_subtotal": str(row.minimum_subtotal),
                       "maximum_discount": str(row.maximum_discount) if row.maximum_discount is not None else None,
                       "currency": row.currency, "active": row.active,
                       "starts_at": row.starts_at.isoformat() if row.starts_at else None,
                       "ends_at": row.ends_at.isoformat() if row.ends_at else None} for row in rows]}


@router.put("/staff/marketing/promotions/{promo_id}")
def promo_update(promo_id: str, body: PromoInput, request: Request, session: Session = Depends(get_db_session)):
    return save_promo(session, staff_principal(request), body.model_dump(exclude_unset=True), promo_id)


@router.put("/staff/marketing/merchandising/{slot}")
def merchandising_update(slot: str, body: MerchandisingInput, request: Request, session: Session = Depends(get_db_session)):
    return save_merchandising(session, staff_principal(request), slot, body.product_id, body.sort_order, body.active)


@router.post("/marketing/newsletter-consent")
def newsletter_consent(body: NewsletterInput, session: Session = Depends(get_db_session)):
    return set_newsletter_consent(session, str(body.email), body.locale, body.consent)


@router.get("/staff/newsletter-consents")
def newsletter_list(request: Request, session: Session = Depends(get_db_session)):
    principal = staff_principal(request)
    require_permission(principal, "marketing.consent.read")
    rows = session.scalars(select(NewsletterConsent).order_by(NewsletterConsent.email_normalized).limit(100)).all()
    return {"items": [{"email": row.email_normalized, "consent": row.consent,
                       "consented_at": row.consented_at.isoformat() if row.consented_at else None} for row in rows]}
