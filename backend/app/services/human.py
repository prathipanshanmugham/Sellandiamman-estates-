"""Optional Cloudflare Turnstile check on website forms (set TURNSTILE_SECRET and TURNSTILE_SITE_KEY). The hidden field
that only robots fill in, and the limits per visitor, always apply."""
import os
from typing import Optional

import httpx
from fastapi import HTTPException, Request

from app.core.config import logger
from app.core.security import client_ip

TURNSTILE_SECRET = os.environ.get("TURNSTILE_SECRET", "")


async def verify_human(request: Request, token: Optional[str]):
    if not TURNSTILE_SECRET:
        return
    if not token:
        raise HTTPException(422, "Please complete the 'I am human' check")
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.post("https://challenges.cloudflare.com/turnstile/v0/siteverify",
                             data={"secret": TURNSTILE_SECRET, "response": token, "remoteip": client_ip(request)})
            ok = r.json().get("success")
    except Exception:
        logger.exception("Turnstile verification failed; allowing request")
        return
    if not ok:
        raise HTTPException(422, "The 'I am human' check failed. Please try again.")
