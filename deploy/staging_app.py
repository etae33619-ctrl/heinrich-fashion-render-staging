"""Serve the built storefront and API on one password-protected staging origin."""

import base64
import binascii
import hmac
import os
from pathlib import Path

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, PlainTextResponse
from starlette.staticfiles import StaticFiles

from app.main import app as api_app

HEALTH_PATHS = frozenset({"/health/live", "/health/ready"})
ROOTS = frozenset({"api", "health", "docs", "redoc", "openapi.json"})
DIST = Path(os.environ.get("HF_FRONTEND_DIST", "/srv/frontend"))
PASSWORD = os.environ.get("STAGING_ACCESS_PASSWORD", "")
if len(PASSWORD) < 20 or not PASSWORD.isascii() or ":" in PASSWORD:
    raise RuntimeError("Configure a valid staging access password.")
EXPECTED = ("reviewer:" + PASSWORD).encode("ascii")


class StorefrontFiles(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            if (error.status_code != 404 or scope["method"] not in {"GET", "HEAD"}
                    or path.split("/", 1)[0] in ROOTS
                    or "." in Path(path).name
                    or "text/html" not in Headers(scope=scope).get("accept", "")):
                raise
            return FileResponse(DIST / "index.html")


def has_access(scope) -> bool:
    scheme, _, token = Headers(scope=scope).get("authorization", "").partition(" ")
    if scheme.lower() != "basic" or len(token) > 4096:
        return False
    try:
        provided = base64.b64decode(token, validate=True)
    except (ValueError, binascii.Error):
        return False
    return hmac.compare_digest(provided, EXPECTED)


api_app.mount("/", StorefrontFiles(directory=DIST, html=True), name="storefront")


async def app(scope, receive, send):
    if scope["type"] != "http":
        await api_app(scope, receive, send)
        return

    async def send_staging_response(message):
        if message["type"] == "http.response.start":
            headers = MutableHeaders(scope=message)
            headers["Cache-Control"] = "no-store"
            headers["X-Robots-Tag"] = "noindex, nofollow"
        await send(message)

    health = scope["path"] in HEALTH_PATHS and scope["method"] in {"GET", "HEAD"}
    if not health and not has_access(scope):
        response = PlainTextResponse(
            "Staging sign-in required.",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="Heinrich Fashion Staging", charset="UTF-8"'},
        )
        await response(scope, receive, send_staging_response)
        return

    # Keep the staging-gate credential outside the application.
    scope = {**scope, "headers": [(key, value) for key, value in scope["headers"] if key != b"authorization"]}
    await api_app(scope, receive, send_staging_response)
