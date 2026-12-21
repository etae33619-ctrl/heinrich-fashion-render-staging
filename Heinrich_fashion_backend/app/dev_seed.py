"""Add predictable sample catalogue data to a local development database.

This command is intentionally additive: it never deletes rows or overwrites
existing products, stock balances, reviews, banners, or settings.
"""

from datetime import datetime, timezone
from decimal import Decimal
import argparse
from getpass import getpass
from urllib.parse import urlparse

from sqlalchemy import select

from app.catalog.models import Brand, Category, Collection, Product, ProductVariant, StockBalance
from app.core.config import get_settings
from app.db.session import SessionLocal, engine
from app.community.models import Banner, Review
from app.operations.models import SettingVersion
from app.staff.auth import MANAGER_PERMISSIONS
from app.staff.models import StaffAccount


def _assert_safe_target() -> None:
    settings = get_settings()
    url = urlparse(settings.database_url)
    if settings.app_env.lower() != "development":
        raise SystemExit("Refusing to seed: APP_ENV must be development.")
    if url.scheme not in {"postgresql", "postgresql+psycopg"}:
        raise SystemExit("Refusing to seed: DATABASE_URL must use PostgreSQL.")
    if url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Refusing to seed: database host must be local.")
    if url.path.lstrip("/") != "heinrich_fashion":
        raise SystemExit("Refusing to seed: database name must be heinrich_fashion.")


def _get_or_add(session, model, lookup: dict, values: dict):
    row = session.scalar(select(model).filter_by(**lookup))
    if row is not None:
        return row, False
    row = model(**lookup, **values)
    session.add(row)
    session.flush()
    return row, True


def seed() -> dict[str, int]:
    _assert_safe_target()
    created = {"categories": 0, "brands": 0, "collections": 0, "products": 0,
               "variants": 0, "stock_balances": 0, "reviews": 0, "banners": 0, "settings": 0}
    with SessionLocal.begin() as session:
        category, added = _get_or_add(session, Category, {"slug": "clothing"}, {"name": "Clothing", "active": True})
        created["categories"] += added
        brand, added = _get_or_add(session, Brand, {"slug": "heinrich-demo"}, {"name": "Heinrich Demo", "active": True})
        created["brands"] += added
        collection, added = _get_or_add(session, Collection, {"slug": "local-demo-edit"}, {"name": "Local Demo Edit", "active": True})
        created["collections"] += added

        samples = [
            ("local-demo-linen-shirt", "Local Demo Linen Shirt", "A development sample shirt.", "new", "White", "M", Decimal("35000.00"), 8),
            ("local-demo-weekend-bag", "Local Demo Weekend Bag", "A development sample bag.", "second_hand", "Brown", "One Size", Decimal("42000.00"), 3),
            ("local-demo-low-stock-dress", "Local Demo Low Stock Dress", "A development low-stock sample.", "new", "Burgundy", "S", Decimal("55000.00"), 1),
        ]
        product_ids = {}
        variants = {}
        for slug, name, description, condition, colour, size, price, quantity in samples:
            product = session.scalar(select(Product).where(Product.slug == slug))
            if product is None:
                product = Product(slug=slug, name=name, description=description, condition=condition,
                                  condition_notes="Development sample; not real merchandise." if condition == "second_hand" else None,
                                  status="published", category=category, brand=brand,
                                  published_at=datetime.now(timezone.utc))
                product.collections.append(collection)
                session.add(product)
                session.flush()
                created["products"] += 1
            product_ids[slug] = product.id
            sku = f"HF-LOCAL-{slug.removeprefix('local-demo-').upper()}-{size.upper().replace(' ', '-')}"
            variant = session.scalar(select(ProductVariant).where(ProductVariant.sku == sku))
            if variant is None:
                variant = ProductVariant(product_id=product.id, sku=sku, option_values={"colour": colour, "size": size},
                                         price=price, currency="XAF", active=True)
                session.add(variant)
                session.flush()
                created["variants"] += 1
            variants[slug] = variant
            balance = session.get(StockBalance, variant.id)
            if balance is None:
                session.add(StockBalance(variant_id=variant.id, quantity_on_hand=quantity, quantity_reserved=0))
                created["stock_balances"] += 1

        review_ref = "LOCAL-DEMO-ORDER-LINEN-1"
        if session.scalar(select(Review.id).where(Review.order_item_ref == review_ref)) is None:
            session.add(Review(product_id=product_ids["local-demo-linen-shirt"], customer_id="local-demo-customer",
                               order_item_ref=review_ref, rating=5, title="Development sample review",
                               body="A sample published review for local storefront testing.", status="published"))
            created["reviews"] += 1

        for locale, title, body in [
            ("en", "Local development preview", "Sample published banner for local testing."),
            ("fr", "Aperçu de développement local", "Bannière publiée de démonstration pour les tests locaux."),
        ]:
            if session.scalar(select(Banner.id).where(Banner.title == title, Banner.locale == locale)) is None:
                session.add(Banner(title=title, body=body, target_url="/shop", locale=locale, sort_order=90, active=True))
                created["banners"] += 1

        if session.scalar(select(SettingVersion.id).where(SettingVersion.setting_key == "whatsapp_contact_url")) is None:
            session.add(SettingVersion(setting_key="whatsapp_contact_url", version=1,
                                       value={"value": "https://wa.me/237600000000"}, updated_by="local-development-seed"))
            created["settings"] += 1
    return created


def seed_staff(email: str, password: str, role: str) -> bool:
    _assert_safe_target()
    from argon2 import PasswordHasher

    normalized = email.strip().casefold()
    if role not in {"owner", "manager"} or len(password) < 12:
        raise SystemExit("Staff seed requires a supported role and a password of at least 12 characters.")
    with SessionLocal.begin() as session:
        existing = session.scalar(select(StaffAccount).where(StaffAccount.email_normalized == normalized))
        if existing is not None:
            return False
        session.add(StaffAccount(email_normalized=normalized, password_hash=PasswordHasher().hash(password),
                                 role=role, permissions=MANAGER_PERMISSIONS if role == "manager" else [],
                                 status="active", totp_enabled=False))
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Add local development sample data without overwriting existing rows.")
    parser.add_argument("--staff", action="store_true", help="Interactively add Owner and limited Manager test accounts")
    args = parser.parse_args()
    try:
        created = seed()
        staff_created: list[str] = []
        if args.staff:
            for email, role in [("staff-owner@heinrich.local", "owner"), ("staff-manager@heinrich.local", "manager")]:
                probe = input(f"Create {role} test account {email}? [Y/n] ").strip().casefold()
                if probe not in {"", "y", "yes"}:
                    continue
                with SessionLocal() as session:
                    exists = session.scalar(select(StaffAccount.id).where(StaffAccount.email_normalized == email))
                if exists:
                    print(f"  {email}: already exists; left unchanged")
                    continue
                first = getpass(f"Password for {email} (12+ characters): ")
                second = getpass("Confirm password: ")
                if first != second:
                    raise SystemExit("Passwords did not match; no account was added for this prompt.")
                if seed_staff(email, first, role):
                    staff_created.append(email)
    finally:
        engine.dispose()
    print("Local development seed complete (existing rows were left unchanged).")
    for table, count in created.items():
        print(f"  {table}: {count} added")
    for email in staff_created:
        print(f"  staff account added: {email}")


if __name__ == "__main__":
    main()
