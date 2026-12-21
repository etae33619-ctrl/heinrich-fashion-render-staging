from datetime import datetime, timezone
import hmac
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import select

from app.api.router import api_router
from app.core.config import get_settings
from app.db.session import engine
from app.db.session import SessionLocal
from app.catalog.access import CatalogPrincipal
from app.staff.auth import COOKIE, digest, require_staff_origin, utc
from app.staff.models import StaffAccount, StaffSession

settings = get_settings()
app = FastAPI(title="Heinrich Fashion API", version="0.1.0")


@app.middleware("http")
async def staff_session_context(request: Request, call_next):
    # Resolve grants from PostgreSQL on each request; never accept client permission headers.
    if request.url.path.startswith("/api/v1/staff/"):
        token = request.cookies.get(COOKIE)
        if token:
            with SessionLocal() as session:
                row = session.scalar(select(StaffSession).where(StaffSession.token_hash == digest(token)))
                if row and row.revoked_at is None and utc(row.expires_at) > datetime.now(timezone.utc):
                    account = session.get(StaffAccount, row.account_id)
                    if account and account.status == "active" and row.state == "active":
                        permissions = frozenset(["*"] if account.role == "owner" else (account.permissions or []))
                        request.state.staff_principal = CatalogPrincipal(account.id, permissions, row.factor_verified_at is not None)
                        request.state.staff_account = account
                request.state.staff_session = row
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            try:
                require_staff_origin(request)
            except StarletteHTTPException as exc:
                return error_response(request, exc.status_code, "STAFF_ORIGIN_REJECTED", str(exc.detail))
            if request.url.path != "/api/v1/staff/auth/login":
                row = getattr(request.state, "staff_session", None)
                csrf = request.cookies.get("hf_staff_csrf")
                header = request.headers.get("X-CSRF-Token")
                if (row is None or not csrf or not header or not hmac.compare_digest(csrf, header)
                        or not hmac.compare_digest(row.csrf_hash, digest(csrf))):
                    return error_response(request, 403, "STAFF_CSRF_REJECTED", "Staff CSRF validation failed")
    return await call_next(request)


@app.middleware("http")
async def request_correlation(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", "").strip() or str(uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


def error_response(request: Request, status_code: int, code: str, message: str, details=None):
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": details},
                 "request_id": getattr(request.state, "request_id", None)},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    issues = [
        {"type": error.get("type"), "location": error.get("loc"), "message": error.get("msg")}
        for error in exc.errors()
    ]
    return error_response(request, 422, "VALIDATION_ERROR", "Request validation failed", issues)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
    message = "Resource not found" if exc.status_code == 404 else str(exc.detail)
    return error_response(request, exc.status_code, code, message)


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(request: Request, exc: SQLAlchemyError):
    return error_response(request, 503, "DATABASE_ERROR", "A database operation failed")


@app.get("/health/live", tags=["health"])
def liveness():
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def readiness():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse(status_code=503, content={"status": "unavailable", "dependency": "database"})
    return {"status": "ok", "dependency": "database"}


app.include_router(api_router, prefix="/api/v1")

