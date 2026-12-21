"""Start the isolated Render staging service."""

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.fernet import Fernet


def configure_environment() -> None:
    if os.environ.get("APP_ENV") != "staging":
        raise SystemExit("This launcher requires APP_ENV=staging.")

    url = os.environ.get("DATABASE_URL", "")
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    database = urlsplit(url)
    if database.scheme != "postgresql+psycopg" or database.path != "/heinrich_fashion_staging":
        raise SystemExit("Use the PostgreSQL database named heinrich_fashion_staging.")
    os.environ["DATABASE_URL"] = url

    origin = os.environ.get("STAFF_PUBLIC_APP_ORIGIN") or os.environ.get("RENDER_EXTERNAL_URL", "")
    origin = origin.rstrip("/")
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname or parsed.path or parsed.query or parsed.fragment:
        raise SystemExit("Set a valid HTTPS staging origin.")
    os.environ["STAFF_PUBLIC_APP_ORIGIN"] = origin

    try:
        Fernet(os.environ["STAFF_TOTP_ENCRYPTION_KEY"].encode("ascii"))
    except (KeyError, ValueError, UnicodeError):
        raise SystemExit("Set STAFF_TOTP_ENCRYPTION_KEY to a valid Fernet key.") from None

    access_password = os.environ.get("STAGING_ACCESS_PASSWORD", "")
    if len(access_password) < 20 or not access_password.isascii() or ":" in access_password:
        raise SystemExit("Set STAGING_ACCESS_PASSWORD to 20 or more ASCII characters, excluding colon.")

    if not (Path(os.environ.get("HF_FRONTEND_DIST", "/srv/frontend")) / "index.html").is_file():
        raise SystemExit("The compiled React storefront is missing.")


def bootstrap_owner() -> None:
    email = os.environ.pop("STAGING_OWNER_EMAIL", "").strip().lower()
    password = os.environ.pop("STAGING_OWNER_PASSWORD", "")
    if not email and not password:
        return
    if not email or "@" not in email or len(email) > 254 or len(password) < 16:
        raise SystemExit("Set both staging Owner credentials and use a password of at least 16 characters.")
    if password == os.environ["STAGING_ACCESS_PASSWORD"]:
        raise SystemExit("Use different passwords for staging access and staff sign-in.")

    from argon2 import PasswordHasher
    from sqlalchemy import select, text

    from app.db.session import SessionLocal
    from app.staff.models import StaffAccount

    with SessionLocal.begin() as db:
        db.execute(text("LOCK TABLE staff_accounts IN SHARE ROW EXCLUSIVE MODE"))
        account = db.scalar(select(StaffAccount).where(StaffAccount.email_normalized == email))
        if account is not None:
            if account.role != "owner" or account.status != "active":
                raise SystemExit("The staging bootstrap email belongs to an ineligible staff account.")
            return
        existing_owner = db.scalar(select(StaffAccount.id).where(StaffAccount.role == "owner").limit(1))
        if existing_owner is not None:
            raise SystemExit("Staging already has an Owner. Remove the bootstrap variables.")
        db.add(StaffAccount(
            email_normalized=email,
            password_hash=PasswordHasher().hash(password),
            role="owner",
            status="active",
            permissions=[],
        ))
    print("Created the initial staging Owner.")


def main() -> None:
    configure_environment()
    from sqlalchemy import text

    from app.db.session import engine

    # Serialize startup migrations across overlapping staging deploys.
    with engine.connect() as lock:
        lock.execute(text("SELECT pg_advisory_lock(625451723)"))
        try:
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(625451723)"))
    bootstrap_owner()
    command = [
        sys.executable, "-m", "uvicorn", "deploy.staging_app:app",
        "--host", "0.0.0.0", "--port", os.environ.get("PORT", "10000"),
        "--no-proxy-headers",
    ]
    os.execv(sys.executable, command)


if __name__ == "__main__":
    main()
