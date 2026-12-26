"""Builds the web application: every part of the API, security headers, compression and the background jobs."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware

from app import APP_VERSION
from app.api import ROUTERS
from app.core.config import SITE_URL, logger
from app.core.db import client, db
from app.core.errors import AlreadyThere, in_words
from app.core.once import OncePerForm
from app.core.updates import LEFT
from app.jobs import scheduler
from app.services import vault
from app.setup.core import seed

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("CORS_ORIGINS", SITE_URL).split(",") if o.strip()]
HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN",
           "Referrer-Policy": "strict-origin-when-cross-origin",
           "Permissions-Policy": "camera=(), microphone=(), geolocation=(self)"}


class Security:
    """Refuses changes sent from other websites, adds security headers, and turns crashes into a plain message."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        path = scope["path"]
        if scope["method"] in ("POST", "PUT", "PATCH", "DELETE"):
            origin = headers.get("origin")
            host = (headers.get("x-forwarded-host") or headers.get("host") or "").split(",")[0].strip()
            if origin and urlparse(origin).netloc != host and "*" not in ALLOWED_ORIGINS and origin not in ALLOWED_ORIGINS:
                return await JSONResponse({"detail": "Origin not allowed"}, status_code=403)(scope, receive, send)
        https = headers.get("x-forwarded-proto") == "https" or scope.get("scheme") == "https"
        started = False

        async def send_with_headers(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                out = MutableHeaders(scope=message)
                for k, v in HEADERS.items():
                    out[k] = v
                if https:
                    out["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                if path.startswith("/api/") and not path.startswith("/api/public"):
                    out.setdefault("Cache-Control", "no-store")
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            logger.exception("Unhandled error on %s %s", scope["method"], path)
            if started:
                raise
            await JSONResponse({"detail": "Something went wrong. Please try again."}, status_code=500)(
                scope, receive, send_with_headers)


@asynccontextmanager
async def lifespan(_app):
    await seed()
    if not vault.configured():
        logger.warning("VAULT_KEY is not set: the password vault is switched off. See DEPLOYMENT.md, 'Password vault'.")
    jobs = [] if os.environ.get("DISABLE_AUTOMATIONS") == "true" else scheduler.start()
    yield
    for j in jobs:
        j.cancel()
    await asyncio.gather(*jobs, return_exceptions=True)
    client.close()


DOCS = os.environ.get("API_DOCS") == "true"  # the list of every API call is for developers, not for the public
app = FastAPI(title="Sellandiamman Estates API", version=APP_VERSION, docs_url="/api/docs" if DOCS else None,
              redoc_url=None, openapi_url="/api/openapi.json" if DOCS else None, lifespan=lifespan)


@app.exception_handler(AlreadyThere)
async def already_there(_request, e):
    return JSONResponse({"detail": e.detail, "existing": e.existing}, status_code=e.status_code)


@app.exception_handler(RequestValidationError)
async def not_right(_request, e):
    return JSONResponse({"detail": in_words(e.errors())}, status_code=422)


for r in ROUTERS:
    app.include_router(r, prefix="/api")
app.add_middleware(OncePerForm)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(CORSMiddleware, allow_credentials=True, allow_origins=ALLOWED_ORIGINS, allow_methods=["*"],
                   allow_headers=["*"])
app.add_middleware(Security)


@app.get("/api/health")
async def health():
    try:
        await db.command("ping")
        return {"ok": True, "db": "ok", "version": APP_VERSION, **({"left_in_old_form": dict(LEFT)} if LEFT else {})}
    except Exception:
        return JSONResponse({"ok": False, "db": "unreachable", "version": APP_VERSION}, status_code=503)
