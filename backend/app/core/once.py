"""Money is recorded once, even when a button is pressed twice or the phone sends the same form again."""
from contextlib import asynccontextmanager

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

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
