"""Passwords, the visitor's address and request limits."""
import asyncio
import time

import bcrypt
from fastapi import HTTPException, Request

from app.core.config import BCRYPT_ROUNDS

# Checked when an email has no account, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = bcrypt.hashpw(b"no-such-account", bcrypt.gensalt(BCRYPT_ROUNDS)).decode()


async def hash_password(password: str) -> str:
    """Runs outside the main loop: hashing takes about a quarter of a second on purpose."""
    def work():
        return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt(BCRYPT_ROUNDS)).decode()
    return await asyncio.to_thread(work)


async def verify_password(password: str, hashed) -> bool:
    def work():
        try:
            return bcrypt.checkpw(password.encode()[:72], (hashed or _DUMMY_HASH).encode()) and bool(hashed)
        except ValueError:
            return False
    return await asyncio.to_thread(work)


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    # right-most entry is the one appended by our trusted ingress; left-most values are client-controlled
    return fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else "unknown")


_rate: dict = {}


def rate_limit(request: Request, key: str, limit: int, window: int):
    """In-memory limiter (one backend process). Use a shared store such as Redis if you run several."""
    k = f"{key}:{client_ip(request)}"
    t = time.time()
    if len(_rate) > 20000:  # drop idle keys so memory stays bounded
        for old in [x for x, v in _rate.items() if not v or v[-1] < t - 3600]:
            _rate.pop(old, None)
    hits = [h for h in _rate.get(k, []) if h > t - window]
    if len(hits) >= limit:
        raise HTTPException(429, "Too many requests. Please try again later.")
    hits.append(t)
    _rate[k] = hits
