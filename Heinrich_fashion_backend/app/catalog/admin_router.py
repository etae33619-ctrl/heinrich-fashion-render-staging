from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.catalog.access import require_permission
from app.catalog.models import Brand, Category, Collection, Product, ProductVariant, StockAdjustment, StockBalance
from app.catalog.service import adjust_stock, invalidate_catalog
from app.db.session import get_db_session
from app.operations.models import AuditRecord
from app.staff.auth import active_principal

router = APIRouter(prefix="/staff", tags=["staff-catalogue-inventory"])


class VariantInput(BaseModel):
    sku: str = Field(min_length=3, max_length=80)
    options: dict[str, str] = Field(default_factory=dict)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency: str = Field(default="XAF", min_length=3, max_length=3, pattern="^[A-Z]{3}$")
    initial_stock: int = Field(default=0, ge=0)


class ProductInput(BaseModel):
    slug: str = Field(min_length=2, max_length=180, pattern="^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=240)
    description: str | None = None
    condition: str | None = Field(default=None, pattern="^(new|second_hand)$")
    condition_notes: str | None = None
    category_slug: str | None = None
    brand_slug: str | None = None
    variants: list[VariantInput] = Field(min_length=1, max_length=100)


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=240)
    description: str | None = None
    condition: str | None = Field(default=None, pattern="^(new|second_hand)$")
    condition_notes: str | None = None


class StockAdjustmentInput(BaseModel):
    quantity_delta: int
    reason: str = Field(min_length=3, max_length=500)


class TaxonomyInput(BaseModel):
    slug: str = Field(min_length=2, max_length=120, pattern="^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=160)
    active: bool = True


class CollectionInput(TaxonomyInput):
    product_ids: list[str] = Field(default_factory=list, max_length=500)


def _serialize(product: Product) -> dict:
    return {
        "id": product.id, "slug": product.slug, "name": product.name,
        "description": product.description, "condition": product.condition,
        "condition_notes": product.condition_notes, "status": product.status,
        "category_slug": product.category.slug if product.category else None,
        "brand_slug": product.brand.slug if product.brand else None,
        "variants": [{"id": variant.id, "sku": variant.sku, "options": variant.option_values,
                      "price": str(variant.price), "currency": variant.currency,
                      "active": variant.active,
                      "quantity_on_hand": variant.stock_balance.quantity_on_hand if variant.stock_balance else None,
                      "quantity_reserved": variant.stock_balance.quantity_reserved if variant.stock_balance else None}
                     for variant in product.variants],
        "collections": [collection.slug for collection in product.collections],
    }


def _load_product(session: Session, product_id: str) -> Product:
    product = session.scalar(select(Product).where(Product.id == product_id).options(
        selectinload(Product.variants).selectinload(ProductVariant.stock_balance),
        selectinload(Product.category), selectinload(Product.brand), selectinload(Product.collections),
    ))
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@router.get("/catalog/products")
def staff_products(request: Request, status: str | None = Query(default=None, pattern="^(draft|published|archived)$"),
                   session: Session = Depends(get_db_session)):
    principal = active_principal(request)
    require_permission(principal, "catalogue.read")
    query = select(Product).options(selectinload(Product.variants).selectinload(ProductVariant.stock_balance),
                                    selectinload(Product.category), selectinload(Product.brand),
                                    selectinload(Product.collections)).order_by(Product.name)
    if status:
        query = query.where(Product.status == status)
    return {"items": [_serialize(row) for row in session.scalars(query).unique().all()]}


@router.get("/catalog/categories")
def staff_categories(request: Request, session: Session = Depends(get_db_session)):
    require_permission(active_principal(request), "catalogue.read")
    rows = session.scalars(select(Category).order_by(Category.name)).all()
    return {"items": [{"id": row.id, "slug": row.slug, "name": row.name, "active": row.active} for row in rows]}


@router.get("/catalog/brands")
def staff_brands(request: Request, session: Session = Depends(get_db_session)):
    require_permission(active_principal(request), "catalogue.read")
    rows = session.scalars(select(Brand).order_by(Brand.name)).all()
    return {"items": [{"id": row.id, "slug": row.slug, "name": row.name, "active": row.active} for row in rows]}


@router.get("/catalog/collections")
def staff_collections(request: Request, session: Session = Depends(get_db_session)):
    principal = active_principal(request)
    require_permission(principal, "catalogue.read")
    rows = session.scalars(select(Collection).options(selectinload(Collection.products)).order_by(Collection.name)).all()
    return {"items": [{"id": row.id, "slug": row.slug, "name": row.name, "active": row.active,
                       "product_ids": [product.id for product in row.products]} for row in rows]}


@router.post("/catalog/categories", status_code=201)
def staff_category_create(body: TaxonomyInput, request: Request, session: Session = Depends(get_db_session)):
    require_permission(active_principal(request), "catalogue.write")
    row = Category(**body.model_dump())
    session.add(row)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Category slug already exists") from exc
    return {"id": row.id, "slug": row.slug, "name": row.name, "active": row.active}


@router.put("/catalog/categories/{category_id}")
def staff_category_update(category_id: str, body: TaxonomyInput, request: Request,
                          session: Session = Depends(get_db_session)):
    require_permission(active_principal(request), "catalogue.write")
    row = session.get(Category, category_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Category not found")
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Category slug already exists") from exc
    return {"id": row.id, "slug": row.slug, "name": row.name, "active": row.active}


@router.post("/catalog/brands", status_code=201)
def staff_brand_create(body: TaxonomyInput, request: Request, session: Session = Depends(get_db_session)):
    require_permission(active_principal(request), "catalogue.write")
    row = Brand(**body.model_dump())
    session.add(row)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Brand slug already exists") from exc
    return {"id": row.id, "slug": row.slug, "name": row.name, "active": row.active}


@router.put("/catalog/brands/{brand_id}")
def staff_brand_update(brand_id: str, body: TaxonomyInput, request: Request,
                       session: Session = Depends(get_db_session)):
    require_permission(active_principal(request), "catalogue.write")
    row = session.get(Brand, brand_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Brand not found")
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Brand slug already exists") from exc
    return {"id": row.id, "slug": row.slug, "name": row.name, "active": row.active}


@router.post("/catalog/collections", status_code=201)
def staff_collection_create(body: CollectionInput, request: Request, session: Session = Depends(get_db_session)):
    require_permission(active_principal(request), "catalogue.write")
    products = session.scalars(select(Product).where(Product.id.in_(body.product_ids))).all() if body.product_ids else []
    if len(products) != len(set(body.product_ids)):
        raise HTTPException(status_code=422, detail="One or more products were not found")
    row = Collection(slug=body.slug, name=body.name, active=body.active, products=products)
    session.add(row)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Collection slug already exists") from exc
    return {"id": row.id, "slug": row.slug, "name": row.name, "active": row.active,
            "product_ids": [product.id for product in row.products]}


@router.put("/catalog/collections/{collection_id}")
def staff_collection_update(collection_id: str, body: CollectionInput, request: Request,
                            session: Session = Depends(get_db_session)):
    require_permission(active_principal(request), "catalogue.write")
    row = session.get(Collection, collection_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    products = session.scalars(select(Product).where(Product.id.in_(body.product_ids))).all() if body.product_ids else []
    if len(products) != len(set(body.product_ids)):
        raise HTTPException(status_code=422, detail="One or more products were not found")
    row.slug, row.name, row.active, row.products = body.slug, body.name, body.active, products
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Collection slug already exists") from exc
    return {"id": row.id, "slug": row.slug, "name": row.name, "active": row.active,
            "product_ids": [product.id for product in row.products]}


@router.post("/catalog/products", status_code=201)
def staff_product_create(body: ProductInput, request: Request, session: Session = Depends(get_db_session)):
    principal = active_principal(request)
    require_permission(principal, "catalogue.write")
    if session.scalar(select(Product.id).where(Product.slug == body.slug)):
        raise HTTPException(status_code=409, detail="Product slug already exists")
    category = session.scalar(select(Category).where(Category.slug == body.category_slug)) if body.category_slug else None
    brand = session.scalar(select(Brand).where(Brand.slug == body.brand_slug)) if body.brand_slug else None
    if body.category_slug and category is None:
        raise HTTPException(status_code=422, detail="Category not found")
    if body.brand_slug and brand is None:
        raise HTTPException(status_code=422, detail="Brand not found")
    if len({variant.sku.strip().upper() for variant in body.variants}) != len(body.variants):
        raise HTTPException(status_code=422, detail="Variant SKUs must be unique")
    product = Product(slug=body.slug, name=body.name.strip(), description=body.description,
                      condition=body.condition, condition_notes=body.condition_notes,
                      category=category, brand=brand, status="draft")
    try:
        session.add(product)
        session.flush()
        for input_variant in body.variants:
            variant = ProductVariant(product_id=product.id, sku=input_variant.sku.strip(),
                                     option_values=input_variant.options, price=input_variant.price,
                                     currency=input_variant.currency, active=True)
            session.add(variant)
            session.flush()
            session.add(StockBalance(variant_id=variant.id, quantity_on_hand=input_variant.initial_stock,
                                     quantity_reserved=0))
        session.add(AuditRecord(actor=principal.subject, action="product.created", entity_type="product",
                                entity_id=product.id, after_state={"slug": product.slug, "status": "draft"}))
        invalidate_catalog(session, "product", product.id, "product_created")
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Product slug or SKU conflicts with an existing record") from exc
    return _serialize(_load_product(session, product.id))


@router.patch("/catalog/products/{product_id}")
def staff_product_update(product_id: str, body: ProductUpdate, request: Request,
                         session: Session = Depends(get_db_session)):
    principal = active_principal(request)
    require_permission(principal, "catalogue.write")
    product = _load_product(session, product_id)
    before = {key: getattr(product, key) for key in body.model_fields_set}
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(product, key, value)
    session.add(AuditRecord(actor=principal.subject, action="product.updated", entity_type="product",
                            entity_id=product.id, before_state=before,
                            after_state=body.model_dump(exclude_unset=True)))
    invalidate_catalog(session, "product", product.id, "product_updated")
    session.commit()
    return _serialize(_load_product(session, product.id))


@router.post("/catalog/products/{product_id}/publish")
def staff_product_publish(product_id: str, request: Request, session: Session = Depends(get_db_session)):
    principal = active_principal(request)
    require_permission(principal, "catalogue.publish")
    product = _load_product(session, product_id)
    if not product.variants or not any(v.active for v in product.variants):
        raise HTTPException(status_code=409, detail="A product needs an active variant before publication")
    if product.status == "archived":
        raise HTTPException(status_code=409, detail="Archived products cannot be published")
    before = product.status
    product.status = "published"
    product.published_at = product.published_at or datetime.now(timezone.utc)
    session.add(AuditRecord(actor=principal.subject, action="product.published", entity_type="product",
                            entity_id=product.id, before_state={"status": before}, after_state={"status": "published"}))
    invalidate_catalog(session, "product", product.id, "product_published")
    session.commit()
    return _serialize(_load_product(session, product.id))


@router.get("/inventory/stock")
def staff_stock(request: Request, session: Session = Depends(get_db_session)):
    principal = active_principal(request)
    require_permission(principal, "inventory.read")
    rows = session.execute(select(Product, ProductVariant, StockBalance).join(ProductVariant, ProductVariant.product_id == Product.id)
                           .outerjoin(StockBalance, StockBalance.variant_id == ProductVariant.id)
                           .order_by(Product.name, ProductVariant.sku)).all()
    return {"items": [{"product_id": p.id, "product_name": p.name, "product_slug": p.slug,
                       "status": p.status, "variant_id": v.id, "sku": v.sku,
                       "options": v.option_values, "quantity_on_hand": b.quantity_on_hand if b else None,
                       "quantity_reserved": b.quantity_reserved if b else None,
                       "available": b.quantity_on_hand - b.quantity_reserved if b else None}
                      for p, v, b in rows]}


@router.get("/inventory/variants/{variant_id}/adjustments")
def stock_adjustment_history(variant_id: str, request: Request, session: Session = Depends(get_db_session)):
    require_permission(active_principal(request), "inventory.read")
    if session.get(ProductVariant, variant_id) is None:
        raise HTTPException(status_code=404, detail="Variant not found")
    rows = session.scalars(select(StockAdjustment).where(StockAdjustment.variant_id == variant_id)
                           .order_by(StockAdjustment.created_at.desc())).all()
    return {"items": [{"id": row.id, "quantity_delta": row.quantity_delta, "reason": row.reason,
                       "performed_by": row.performed_by,
                       "created_at": row.created_at.isoformat() if row.created_at else None} for row in rows]}


@router.post("/inventory/variants/{variant_id}/adjustments", status_code=201)
def stock_adjust(variant_id: str, body: StockAdjustmentInput, request: Request,
                 session: Session = Depends(get_db_session)):
    principal = active_principal(request)
    require_permission(principal, "inventory.adjust")
    if session.get(ProductVariant, variant_id) is None:
        raise HTTPException(status_code=404, detail="Variant not found")
    row = adjust_stock(session, principal, variant_id, body.quantity_delta, body.reason)
    session.commit()
    balance = session.get(StockBalance, variant_id)
    return {"id": row.id, "variant_id": variant_id, "quantity_delta": row.quantity_delta,
            "reason": row.reason, "quantity_on_hand": balance.quantity_on_hand,
            "quantity_reserved": balance.quantity_reserved}
