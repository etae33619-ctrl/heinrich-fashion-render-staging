from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.catalog.models import (
    Brand, Category, Collection, Product, ProductMedia, ProductVariant, StockBalance, product_collections,
)
from app.db.session import get_db_session

router = APIRouter(prefix="/catalog", tags=["catalog"])
PUBLIC_CACHE_CONTROL = "public, max-age=60, stale-while-revalidate=300"


def _published_query():
    return select(Product).where(Product.status == "published").options(
        selectinload(Product.variants).selectinload(ProductVariant.stock_balance), selectinload(Product.media),
        selectinload(Product.category), selectinload(Product.brand), selectinload(Product.collections),
    )


def _serialize(product: Product) -> dict:
    return {
        "id": product.id,
        "slug": product.slug,
        "name": product.name,
        "description": product.description,
        "condition": product.condition,
        "condition_notes": product.condition_notes,
        "category": product.category.slug if product.category and product.category.active else None,
        "brand": product.brand.slug if product.brand and product.brand.active else None,
        "collections": sorted(c.slug for c in product.collections if c.active),
        "variants": [
            {"id": variant.id, "options": variant.option_values, "price": str(variant.price), "currency": variant.currency,
             "available": None if variant.stock_balance is None else variant.stock_balance.quantity_on_hand > variant.stock_balance.quantity_reserved}
            for variant in product.variants if variant.active
        ],
        # Only public media can be discovered through the public catalogue.
        # Opaque object keys are never included in API responses.
        "media": [
            {"id": media.id, "alt_text": media.alt_text, "sort_order": media.sort_order}
            for media in sorted(product.media, key=lambda item: item.sort_order)
            if media.access_scope == "public"
        ],
    }


@router.get("/products")
def search_products(
    response: Response,
    q: str | None = Query(default=None, min_length=1, max_length=120),
    category: str | None = None,
    brand: str | None = None,
    collection: str | None = None,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    limit: int = Query(default=24, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
):
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(status_code=422, detail="min_price cannot exceed max_price")
    statement = _published_query()
    if q:
        pattern = f"%{q.strip()}%"
        statement = statement.where(Product.name.ilike(pattern))
    if category:
        statement = statement.join(Category, Product.category_id == Category.id).where(
            Category.slug == category, Category.active.is_(True)
        )
    if brand:
        statement = statement.join(Brand, Product.brand_id == Brand.id).where(
            Brand.slug == brand, Brand.active.is_(True)
        )
    if collection:
        statement = statement.join(product_collections).join(Collection).where(
            Collection.slug == collection, Collection.active.is_(True)
        )
    if min_price is not None or max_price is not None:
        price_query = select(ProductVariant.product_id).where(ProductVariant.active.is_(True))
        if min_price is not None:
            price_query = price_query.where(ProductVariant.price >= min_price)
        if max_price is not None:
            price_query = price_query.where(ProductVariant.price <= max_price)
        statement = statement.where(Product.id.in_(price_query))
    statement = statement.order_by(Product.name, Product.id).offset(offset).limit(limit)
    products = session.scalars(statement).unique().all()
    response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
    return {"items": [_serialize(product) for product in products], "limit": limit, "offset": offset}


@router.get("/products/{slug}")
def get_product(slug: str, response: Response, session: Session = Depends(get_db_session)):
    product = session.scalar(_published_query().where(Product.slug == slug))
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
    return _serialize(product)
