from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.catalog.access import CatalogPrincipal
from app.catalog.models import (
    Brand, Category, Collection, Product, ProductMedia, ProductVariant,
    StockAdjustment, StockBalance, StockReservation,
)
from app.catalog.service import adjust_stock, release_reservation, reserve_stock
from app.catalog.storage import MediaStorage, new_upload_object, resolve_media_url
from app.db.session import SessionLocal


@pytest.fixture()
def catalogue_records():
    with SessionLocal.begin() as session:
        category = Category(slug="apparel", name="Apparel")
        brand = Brand(slug="heinrich", name="Heinrich")
        collection = Collection(slug="summer", name="Summer")
        published = Product(slug="linen-shirt", name="Linen Shirt", status="published", condition="second_hand", condition_notes="Pre-owned",
                            category=category, brand=brand, collections=[collection])
        hidden = Product(slug="draft-shirt", name="Draft Shirt", status="draft")
        variant = ProductVariant(product=published, sku="HF-LINEN-M", price=Decimal("35.00"),
                                 currency="XAF", option_values={"size": "M", "color": "Navy"})
        session.add_all([published, hidden])
        session.flush()
        session.add_all([
            ProductMedia(product_id=published.id, object_key="public/catalog/item/hero", access_scope="public", alt_text="Navy shirt"),
            ProductMedia(product_id=published.id, object_key="private/catalog/item/contract", access_scope="private"),
            StockBalance(variant_id=variant.id, quantity_on_hand=5, quantity_reserved=0),
        ])
        return {"product_id": published.id, "variant_id": variant.id, "category_id": category.id}


def test_public_catalog_only_returns_published_and_public_media(client, catalogue_records):
    response = client.get("/api/v1/catalog/products")
    assert response.status_code == 200
    assert response.headers["Cache-Control"].startswith("public,")
    assert [row["slug"] for row in response.json()["items"]] == ["linen-shirt"]
    item = response.json()["items"][0]
    assert item["condition"] == "second_hand"
    assert item["condition_notes"] == "Pre-owned"
    assert item["variants"] == [{"id": catalogue_records["variant_id"], "options": {"size": "M", "color": "Navy"}, "price": "35.00", "currency": "XAF", "available": True}]
    assert len(item["media"]) == 1
    assert "object_key" not in item["media"][0]
    assert "sku" not in item["variants"][0]
    detail = client.get("/api/v1/catalog/products/linen-shirt")
    assert detail.status_code == 200
    assert detail.json()["condition"] == "second_hand"
    assert detail.json()["variants"][0]["available"] is True
    assert detail.headers["Cache-Control"].startswith("public,")


def test_search_filter_and_detail_do_not_disclose_drafts(client, catalogue_records):
    response = client.get("/api/v1/catalog/products", params={"q": "linen", "category": "apparel", "brand": "heinrich", "collection": "summer", "min_price": "30", "max_price": "40"})
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    assert client.get("/api/v1/catalog/products/draft-shirt").status_code == 404
    assert client.get("/api/v1/catalog/products", params={"min_price": "40", "max_price": "30"}).status_code == 422


def test_stock_adjustment_requires_permission_and_keeps_reason_history(catalogue_records):
    denied = CatalogPrincipal("staff-denied", frozenset())
    with SessionLocal.begin() as session, pytest.raises(HTTPException) as caught:
        adjust_stock(session, denied, catalogue_records["variant_id"], 3, "cycle count")
    assert caught.value.status_code == 403

    principal = CatalogPrincipal("staff-stock", frozenset({"inventory.adjust"}))
    with SessionLocal.begin() as session:
        adjustment = adjust_stock(session, principal, catalogue_records["variant_id"], 3, "Cycle count correction")
        session.flush()
        assert adjustment.quantity_delta == 3
        assert adjustment.reason == "Cycle count correction"
        assert adjustment.performed_by == "staff-stock"
        balance = session.get(StockBalance, catalogue_records["variant_id"])
        assert balance.quantity_on_hand == 8
        assert session.query(StockAdjustment).filter_by(variant_id=catalogue_records["variant_id"]).count() == 1


def test_reservation_is_sku_scoped_idempotent_and_releasable(catalogue_records):
    principal = CatalogPrincipal("trusted-caller", frozenset({"inventory.reserve"}))
    expiry = datetime.now(timezone.utc) + timedelta(minutes=10)
    with SessionLocal.begin() as session:
        first = reserve_stock(session, principal, catalogue_records["variant_id"], 3, "reserve-key-1", expiry)
        session.flush()
        duplicate = reserve_stock(session, principal, catalogue_records["variant_id"], 3, "reserve-key-1", expiry)
        assert duplicate.id == first.id
        with pytest.raises(HTTPException) as caught:
            reserve_stock(session, principal, catalogue_records["variant_id"], 3, "reserve-key-2", expiry)
        assert caught.value.status_code == 409
        balance = session.get(StockBalance, catalogue_records["variant_id"])
        assert balance.quantity_reserved == 3
        release_reservation(session, principal, first.id)
        assert balance.quantity_reserved == 0
        assert session.get(StockReservation, first.id).status == "released"


def test_upload_namespaces_and_private_media_require_permission():
    class FakeStorage(MediaStorage):
        def public_url(self, key):
            return f"test-public://{key}"

        def private_url(self, key, *, principal_subject):
            return f"test-private://{principal_subject}/{key}"

    public_key = new_upload_object("public", "product", "prod-1")
    private_key = new_upload_object("private", "product", "prod-1")
    assert public_key.key != private_key.key
    assert public_key.key.startswith("public/")
    assert private_key.key.startswith("private/")

    private_media = ProductMedia(id="media-1", product_id="product-1", object_key=private_key.key, access_scope="private")
    with pytest.raises(HTTPException) as unauthenticated:
        resolve_media_url(private_media, None, FakeStorage())
    assert unauthenticated.value.status_code == 401
    with pytest.raises(HTTPException) as denied:
        resolve_media_url(private_media, CatalogPrincipal("reader", frozenset()), FakeStorage())
    assert denied.value.status_code == 403
    authorized = CatalogPrincipal("asset-reviewer", frozenset({"catalog.media.private.read"}))
    assert resolve_media_url(private_media, authorized, FakeStorage()).startswith("test-private://asset-reviewer/")
