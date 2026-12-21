from decimal import Decimal

import pyotp
from argon2 import PasswordHasher
from sqlalchemy import select

from app.catalog.models import Product, ProductVariant, StockBalance, StockAdjustment
from app.db.session import SessionLocal
from app.staff.models import StaffAccount, StaffSession

ORIGIN = "http://127.0.0.1:5175"


def _account(email: str, role: str, permissions: list[str]):
    with SessionLocal.begin() as session:
        row = StaffAccount(email_normalized=email, password_hash=PasswordHasher().hash("Local-Test-Password-2026!"),
                           role=role, permissions=permissions, status="active")
        session.add(row)
        session.flush()
        return row.id


def _owner_login_and_totp(client):
    response = client.post("/api/v1/staff/auth/login", headers={"Origin": ORIGIN},
                           json={"email": "owner@test.local", "password": "Local-Test-Password-2026!"})
    assert response.status_code == 200 and response.json()["state"] == "setup_required"
    assert "httponly" in response.headers["set-cookie"].lower()
    csrf = response.json()["csrf_token"]
    challenge_cookie = client.cookies.get("hf_staff_session")
    assert challenge_cookie
    assert client.get("/api/v1/staff/catalog/products").status_code == 401
    enrolled = client.post("/api/v1/staff/auth/totp/enroll", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}, json={})
    assert enrolled.status_code == 200
    secret = enrolled.json()["secret"]
    with SessionLocal() as session:
        row = session.scalar(select(StaffAccount).where(StaffAccount.email_normalized == "owner@test.local"))
        assert row.totp_secret_ciphertext != secret
    verified = client.post("/api/v1/staff/auth/totp/verify", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
                           json={"code": pyotp.TOTP(secret).now()})
    assert verified.status_code == 200 and verified.json()["state"] == "active"
    assert client.cookies.get("hf_staff_session") != challenge_cookie
    return verified.json()["csrf_token"]


def test_owner_totp_product_publish_manager_stock_and_direct_permission_denial(client):
    _account("owner@test.local", "owner", [])
    _account("manager@test.local", "manager", ["catalogue.read", "inventory.read", "inventory.adjust", "orders.read"])
    owner_csrf = _owner_login_and_totp(client)
    created = client.post("/api/v1/staff/catalog/products", headers={"Origin": ORIGIN, "X-CSRF-Token": owner_csrf},
        json={"slug": "auth-test-coat", "name": "Auth Test Coat", "condition": "new",
              "variants": [{"sku": "AUTH-TEST-COAT-M", "options": {"size": "M"},
              "price": "25000", "currency": "XAF", "initial_stock": 3}]})
    assert created.status_code == 201
    product_id = created.json()["id"]
    variant_id = created.json()["variants"][0]["id"]
    published = client.post(f"/api/v1/staff/catalog/products/{product_id}/publish",
                            headers={"Origin": ORIGIN, "X-CSRF-Token": owner_csrf}, json={})
    assert published.status_code == 200 and published.json()["status"] == "published"
    client.post("/api/v1/staff/auth/logout", headers={"Origin": ORIGIN, "X-CSRF-Token": owner_csrf}, json={})

    manager = client.post("/api/v1/staff/auth/login", headers={"Origin": ORIGIN},
                          json={"email": "manager@test.local", "password": "Local-Test-Password-2026!"})
    assert manager.status_code == 200 and manager.json()["state"] == "active"
    manager_csrf = manager.json()["csrf_token"]
    assert client.get("/api/v1/staff/catalog/products").status_code == 200
    with SessionLocal.begin() as session:
        account = session.scalar(select(StaffAccount).where(StaffAccount.email_normalized == "manager@test.local"))
        account.permissions = ["catalogue.read", "inventory.read", "orders.read"]
    changed_grant = client.post(f"/api/v1/staff/inventory/variants/{variant_id}/adjustments",
                                headers={"Origin": ORIGIN, "X-CSRF-Token": manager_csrf},
                                json={"quantity_delta": 1, "reason": "Grant removed after sign-in"})
    assert changed_grant.status_code == 403
    with SessionLocal.begin() as session:
        account = session.scalar(select(StaffAccount).where(StaffAccount.email_normalized == "manager@test.local"))
        account.permissions = ["catalogue.read", "inventory.read", "inventory.adjust", "orders.read"]
    forbidden = client.post(f"/api/v1/staff/catalog/products/{product_id}/publish",
                            headers={"Origin": ORIGIN, "X-CSRF-Token": manager_csrf}, json={})
    assert forbidden.status_code == 403
    adjusted = client.post(f"/api/v1/staff/inventory/variants/{variant_id}/adjustments",
                           headers={"Origin": ORIGIN, "X-CSRF-Token": manager_csrf},
                           json={"quantity_delta": 2, "reason": "Local admin integration test"})
    assert adjusted.status_code == 201 and adjusted.json()["quantity_on_hand"] == 5
    with SessionLocal() as session:
        product = session.get(Product, product_id)
        balance = session.get(StockBalance, variant_id)
        adjustment = session.scalar(select(StockAdjustment).where(StockAdjustment.variant_id == variant_id))
        assert product.status == "published" and balance.quantity_on_hand == 5
        assert adjustment.reason == "Local admin integration test"


def test_staff_mutations_require_origin_and_csrf(client):
    account_id = _account("limited@test.local", "manager", ["inventory.adjust"])
    login = client.post("/api/v1/staff/auth/login", headers={"Origin": ORIGIN},
                        json={"email": "limited@test.local", "password": "Local-Test-Password-2026!"})
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]
    with SessionLocal.begin() as session:
        account = session.get(StaffAccount, account_id)
        product = Product(slug="csrf-test-coat", name="CSRF Test Coat", status="published")
        variant = ProductVariant(product=product, sku="CSRF-TEST-COAT-M", price=Decimal("5"), currency="XAF")
        session.add(product)
        session.flush()
        session.add(StockBalance(variant_id=variant.id, quantity_on_hand=1, quantity_reserved=0))
    response = client.post(f"/api/v1/staff/inventory/variants/{variant.id}/adjustments",
                           headers={"Origin": ORIGIN}, json={"quantity_delta": 1, "reason": "Missing CSRF token"})
    assert response.status_code == 403
    wrong_origin = client.post(f"/api/v1/staff/inventory/variants/{variant.id}/adjustments",
                               headers={"Origin": "https://attacker.invalid", "X-CSRF-Token": csrf},
                               json={"quantity_delta": 1, "reason": "Wrong origin"})
    assert wrong_origin.status_code == 403
