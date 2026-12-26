"""Money is recorded once, even when a button is pressed twice or the phone sends the same form again."""
import asyncio
from contextlib import asynccontextmanager

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pymongo.errors import DuplicateKeyError
from starlette.datastructures import Headers

from app.core.clock import now
from app.core.db import db


@asynccontextmanager
async def only_once(key, message="This was already recorded"):
    """Runs the block for this key one time. If the block fails the key is freed, so the person can try again."""
    try:
        await db.request_keys.insert_one({"_id": key, "at": now()})
    except DuplicateKeyError:
        raise HTTPException(409, message)
    try:
        yield
    except BaseException:
        await db.request_keys.delete_one({"_id": key})
        raise


_locks = {}


@asynccontextmanager
async def one_at_a_time(key):
    """Runs the block for this key alone; others wait their turn (there is one backend process)."""
    entry = _locks.setdefault(key, [asyncio.Lock(), 0])
    entry[1] += 1
    try:
        async with entry[0]:
            yield
    finally:
        entry[1] -= 1
        if not entry[1]:
            _locks.pop(key, None)


class OncePerForm:
    """Every form of the app sends its own key (X-Once) with a POST. If the phone lost the connection after the server had
    saved the form, sending it again does not save it twice. A form that was refused can be corrected and sent again."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        key = Headers(scope=scope).get("x-once") if scope["type"] == "http" and scope["method"] == "POST" else None
        if not key:
            return await self.app(scope, receive, send)
        key, saved = key[:80], False
        try:
            await db.form_keys.insert_one({"_id": key, "at": now()})
        except DuplicateKeyError:
            return await JSONResponse({"detail": "This was already saved. Refresh the page to see it."}, 409)(scope, receive, send)

        async def watch(message):
            nonlocal saved
            if message["type"] == "http.response.start":
                saved = message["status"] < 400
                if not saved:  # freed before the answer goes out, so the next try is never too early
                    await db.form_keys.delete_one({"_id": key})
            await send(message)
        try:
            await self.app(scope, receive, watch)
        except BaseException:
            if not saved:
                await db.form_keys.delete_one({"_id": key})
            raise
