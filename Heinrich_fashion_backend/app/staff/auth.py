from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import secrets
from urllib.parse import urlsplit

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.access import CatalogPrincipal
from app.core.config import get_settings
from app.staff.models import StaffAccount, StaffSession

COOKIE = "hf_staff_session"
CSRF_COOKIE = "hf_staff_csrf"
SESSION_SCOPE = "/api/v1/staff"
PASSWORDS = PasswordHasher()
_DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(24))
MANAGER_PERMISSIONS = ["catalogue.read", "inventory.read", "inventory.adjust", "orders.read"]


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _fernet() -> Fernet:
    key = get_settings().staff_totp_encryption_key
    if not key:
        raise HTTPException(status_code=503, detail="Staff TOTP encryption is not configured")
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=503, detail="Staff TOTP encryption is not configured") from exc


def _origin_ok(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        return False
    configured = urlsplit(get_settings().staff_public_app_origin)
    supplied = urlsplit(origin)
    if (supplied.scheme, supplied.netloc) != (configured.scheme, configured.netloc):
        return False
    if supplied.scheme == "http":
        try:
            origin_loopback = ipaddress.ip_address(supplied.hostname or "").is_loopback
            client_loopback = bool(request.client and ipaddress.ip_address(request.client.host).is_loopback)
        except ValueError:
            return False
        if get_settings().app_env.lower() not in {"development", "test"} or not origin_loopback or not client_loopback:
            return False
    elif supplied.scheme != "https":
        return False
    return True


def require_staff_origin(request: Request) -> None:
    if not _origin_ok(request):
        raise HTTPException(status_code=403, detail="Request origin is not allowed")


def require_staff_csrf(request: Request) -> StaffSession:
    require_staff_origin(request)
    staff_session = getattr(request.state, "staff_session", None)
    csrf = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get("X-CSRF-Token")
    if (not isinstance(staff_session, StaffSession) or not csrf or not header
            or not hmac.compare_digest(csrf, header)
            or not hmac.compare_digest(staff_session.csrf_hash, digest(csrf))):
        raise HTTPException(status_code=403, detail="Staff CSRF validation failed")
    return staff_session


def _locked_session(session: Session, request: Request) -> StaffSession:
    checked = require_staff_csrf(request)
    token = request.cookies.get(COOKIE)
    row = session.scalar(select(StaffSession).where(StaffSession.token_hash == digest(token or "")).with_for_update())
    if row is None or row.revoked_at is not None or utc(row.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Staff session has expired")
    if row.account_id != checked.account_id or row.state != checked.state:
        raise HTTPException(status_code=401, detail="Staff session has changed")
    return row


def _use_secure_cookies(request: Request) -> bool:
    return (
        get_settings().app_env.lower() not in {"development", "test"}
        or request.url.scheme == "https"
    )


def staff_cookie(response: Response, request: Request, token: str, csrf: str, expires: datetime) -> None:
    settings = get_settings()
    response.set_cookie(COOKIE, token, httponly=True, secure=_use_secure_cookies(request),
                        samesite="strict", path=SESSION_SCOPE,
                        max_age=max(0, int((expires - datetime.now(timezone.utc)).total_seconds())))
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, secure=_use_secure_cookies(request),
                        samesite="strict", path=SESSION_SCOPE,
                        max_age=max(0, int((expires - datetime.now(timezone.utc)).total_seconds())))


def clear_staff_cookies(response: Response, request: Request) -> None:
    secure = _use_secure_cookies(request)
    response.delete_cookie(COOKIE, path=SESSION_SCOPE, secure=secure, httponly=True, samesite="strict")
    response.delete_cookie(CSRF_COOKIE, path=SESSION_SCOPE, secure=secure, httponly=False, samesite="strict")


def _new_session(session: Session, account: StaffAccount, state: str, minutes: int) -> tuple[str, str, StaffSession]:
    token = secrets.token_urlsafe(48)
    csrf = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    row = StaffSession(token_hash=digest(token), account_id=account.id, csrf_hash=digest(csrf),
                       state=state, expires_at=expires)
    session.add(row)
    session.flush()
    return token, csrf, row


def _account_payload(account: StaffAccount, state: str, csrf: str) -> dict:
    permissions = ["*"] if account.role == "owner" else list(account.permissions or [])
    return {"state": state, "staff": {"id": account.id, "email": account.email_normalized,
            "role": account.role, "permissions": permissions, "totp_enabled": account.totp_enabled}, "csrf_token": csrf}


def password_login(session: Session, email: str, password: str, request: Request, response: Response) -> dict:
    require_staff_origin(request)
    old_token = request.cookies.get(COOKIE)
    if old_token:
        old_session = session.scalar(select(StaffSession).where(StaffSession.token_hash == digest(old_token)).with_for_update())
        if old_session and old_session.revoked_at is None:
            old_session.revoked_at = datetime.now(timezone.utc)
    normalized = email.strip().casefold()
    account = session.scalar(select(StaffAccount).where(StaffAccount.email_normalized == normalized).with_for_update())
    now = datetime.now(timezone.utc)
    encoded = account.password_hash if account else _DUMMY_HASH
    valid = False
    try:
        valid = PASSWORDS.verify(encoded, password)
    except (VerificationError, VerifyMismatchError):
        valid = False
    if account is None or not valid or account.status != "active" or (account.locked_until and account.locked_until > now):
        if account and account.status == "active":
            account.failed_attempts += 1
            if account.failed_attempts >= 5:
                account.locked_until = now + timedelta(minutes=15)
                account.failed_attempts = 0
        session.commit()
        raise HTTPException(status_code=401, detail="Invalid staff email or password")
    account.failed_attempts = 0
    account.locked_until = None
    needs_factor = account.role == "owner" or any(p in {"finance.read", "finance.manage", "Finance"} for p in (account.permissions or []))
    if needs_factor:
        token, csrf, auth_session = _new_session(session, account, "pending_factor", 5)
        state = "factor_required" if account.totp_enabled else "setup_required"
    else:
        token, csrf, auth_session = _new_session(session, account, "active", get_settings().staff_session_minutes)
        state = "active"
    session.commit()
    staff_cookie(response, request, token, csrf, auth_session.expires_at)
    return _account_payload(account, state, csrf)


def request_session(session: Session, request: Request) -> dict:
    token = request.cookies.get(COOKIE)
    if not token:
        return {"state": "signed_out"}
    row = session.scalar(select(StaffSession).where(StaffSession.token_hash == digest(token)))
    if row is None or row.revoked_at is not None or utc(row.expires_at) <= datetime.now(timezone.utc):
        return {"state": "signed_out"}
    account = session.get(StaffAccount, row.account_id)
    if account is None or account.status != "active":
        row.revoked_at = datetime.now(timezone.utc)
        session.commit()
        return {"state": "signed_out"}
    csrf = request.cookies.get(CSRF_COOKIE, "")
    if not csrf or not hmac.compare_digest(row.csrf_hash, digest(csrf)):
        return {"state": "signed_out"}
    state = "active" if row.state == "active" else ("factor_required" if account.totp_enabled else "setup_required")
    return _account_payload(account, state, csrf)


def start_totp_enrollment(session: Session, request: Request) -> dict:
    row = _locked_session(session, request)
    if row.state != "pending_factor":
        raise HTTPException(status_code=403, detail="A pending staff factor challenge is required")
    account = session.get(StaffAccount, row.account_id)
    if account is None or account.status != "active" or account.totp_enabled:
        raise HTTPException(status_code=409, detail="Staff TOTP setup is not available")
    secret = pyotp.random_base32()
    account.totp_secret_ciphertext = _fernet().encrypt(secret.encode()).decode()
    session.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=account.email_normalized, issuer_name="Heinrich Fashion")
    return {"provisioning_uri": uri, "secret": secret, "algorithm": "SHA1", "digits": 6, "period_seconds": 30}


def verify_totp(session: Session, request: Request, code: str, response: Response) -> dict:
    pending = _locked_session(session, request)
    if pending.state != "pending_factor":
        raise HTTPException(status_code=403, detail="A pending staff factor challenge is required")
    account = session.scalar(select(StaffAccount).where(StaffAccount.id == pending.account_id).with_for_update())
    if account is None or account.status != "active" or not account.totp_secret_ciphertext:
        raise HTTPException(status_code=409, detail="Complete TOTP enrollment first")
    try:
        secret = _fernet().decrypt(account.totp_secret_ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise HTTPException(status_code=503, detail="Staff TOTP secret cannot be read") from exc
    totp = pyotp.TOTP(secret)
    if not totp.verify(code, valid_window=1):
        account.failed_attempts += 1
        if account.failed_attempts >= 5:
            account.locked_until = datetime.now(timezone.utc) + timedelta(minutes=15)
            account.failed_attempts = 0
        session.commit()
        raise HTTPException(status_code=401, detail="Invalid authenticator code")
    counter = totp.timecode(datetime.now(timezone.utc))
    if counter <= account.totp_last_counter:
        raise HTTPException(status_code=401, detail="Authenticator code was already used")
    account.failed_attempts = 0
    account.locked_until = None
    account.totp_enabled = True
    account.totp_last_counter = counter
    pending.revoked_at = datetime.now(timezone.utc)
    token, csrf, active = _new_session(session, account, "active", get_settings().staff_session_minutes)
    active.factor_verified_at = datetime.now(timezone.utc)
    session.commit()
    staff_cookie(response, request, token, csrf, active.expires_at)
    return _account_payload(account, "active", csrf)


def logout(session: Session, request: Request, response: Response) -> dict:
    row = _locked_session(session, request)
    row.revoked_at = datetime.now(timezone.utc)
    session.commit()
    clear_staff_cookies(response, request)
    return {"state": "signed_out"}


def active_principal(request: Request) -> CatalogPrincipal:
    principal = getattr(request.state, "staff_principal", None)
    if not isinstance(principal, CatalogPrincipal):
        raise HTTPException(status_code=401, detail="Staff sign-in is required")
    return principal
