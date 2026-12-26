"""Password vault: encryption, unlocking and who may see what."""
import base64
import binascii
import json
import logging
import os
from datetime import timedelta

import jwt
import pyotp
from fastapi import HTTPException, Request

from app.core.access import can
from app.core.clock import today_ist
from app.core.config import JWT_ALG, JWT_SECRET
from app.core.db import db
from app.core.notify import notify
from app.domain.vault import STAFF_ROLE_KEYS, VAULT_CATEGORIES

log = logging.getLogger("sellandiamman")
UNLOCK_MINUTES = 15
HISTORY_KEEP = 10


def _key():
    raw = (os.environ.get("VAULT_KEY") or "").strip()
    if not raw:
        return None
    for dec in (base64.urlsafe_b64decode, base64.b64decode, bytes.fromhex):
        try:
            k = dec(raw + "=" * (-len(raw) % 4)) if dec is not bytes.fromhex else dec(raw)
            if len(k) == 32:
                return k
        except (binascii.Error, ValueError):
            continue
    log.warning("VAULT_KEY is set but is not 32 bytes (base64 or hex); the password vault stays switched off")
    return None


def configured():
    return _key() is not None


def need_key():
    k = _key()
    if not k:
        raise HTTPException(503, "vault_not_configured")
    return k


def encrypt(item_id: str, payload: dict) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    ct = AESGCM(need_key()).encrypt(nonce, json.dumps(payload).encode(), f"vault:{item_id}".encode())
    return "v1:" + base64.b64encode(nonce + ct).decode()


def decrypt(item_id: str, blob: str) -> dict:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not blob:
        return {}
    if not blob.startswith("v1:"):
        raise HTTPException(500, "Unknown vault format")
    data = base64.b64decode(blob[3:])
    try:
        return json.loads(AESGCM(need_key()).decrypt(data[:12], data[12:], f"vault:{item_id}".encode()))
    except InvalidTag:
        raise HTTPException(500, "This login cannot be read with the current VAULT_KEY")


def _token(request: Request):
    return request.cookies.get("vault_token")


def unlocked_until(request: Request, user):
    tok = _token(request)
    if not tok:
        return None
    try:
        p = jwt.decode(tok, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.InvalidTokenError:
        return None
    if p.get("typ") != "vault" or p.get("sub") != user["id"] or p.get("sid") != user.get("sid"):
        return None
    return p["exp"]


def need_unlock(request: Request, user):
    if not unlocked_until(request, user):
        raise HTTPException(423, "vault_locked")


def visible_filter(user):
    f = {"deleted": {"$ne": True}}
    if not can(user, "vault", "a"):
        f["$or"] = [{"created_by": user["id"]}, {"share_roles": user["role"]}, {"share_users": user["id"]}]
    return f


def can_edit(user, item):
    return can(user, "vault", "a") or (item.get("created_by") == user["id"] and can(user, "vault", "w"))


def clean_totp(s):
    if not s:
        return None
    s = s.strip()
    if s.startswith("otpauth://"):
        from urllib.parse import parse_qs, urlparse
        s = (parse_qs(urlparse(s).query).get("secret") or [""])[0]
    s = s.replace(" ", "").upper()
    try:
        pyotp.TOTP(s).now()
    except (binascii.Error, ValueError, TypeError):
        raise HTTPException(422, "That 2-step key is not valid. Paste the setup key (letters and digits) or the otpauth:// link.")
    return s


def item_view(user, it):
    out = {k: v for k, v in it.items() if k not in ("_id", "secret")}
    days = it.get("rotate_days") or 0
    changed = (it.get("password_changed_at") or it["created_at"])[:10]
    out["rotate_due"] = bool(days) and it.get("has_password") and changed <= (today_ist() - timedelta(days=days)).isoformat()
    out["can_edit"] = can_edit(user, it)
    out["category_label"] = VAULT_CATEGORIES.get(it.get("category"), "Other")
    return out


async def valid_share(roles, users):
    roles, users = [r for r in roles or [] if r in STAFF_ROLE_KEYS], users or []
    ok = {u["id"] for u in await db.users.find({"id": {"$in": users}, "active": True, "role": {"$in": STAFF_ROLE_KEYS}},
                                               {"_id": 0, "id": 1}).to_list(200)} if users else set()
    return roles, [u for u in users if u in ok]


async def get_item_or_404(user, iid):
    it = await db.vault_items.find_one({"id": iid, **visible_filter(user)}, {"_id": 0})
    if not it:
        raise HTTPException(404, "Login not found")
    return it


def split_fields(fields):
    pub = [{"label": f.label.strip(), "value": f.value.strip()} for f in fields if not f.secret and f.label.strip()]
    sec = [{"label": f.label.strip(), "value": f.value} for f in fields if f.secret and f.label.strip()]
    return pub, sec


async def rotation_reminders():
    """Weekly nudge to the person who added a login whose password is older than its change interval."""
    if not configured():
        return 0
    n = 0
    week = today_ist().strftime("%G-W%V")
    for it in await db.vault_items.find({"deleted": {"$ne": True}, "rotate_days": {"$gt": 0}, "has_password": True}, {"_id": 0, "secret": 0}).to_list(5000):
        changed = (it.get("password_changed_at") or it["created_at"])[:10]
        if changed <= (today_ist() - timedelta(days=it["rotate_days"])).isoformat():
            await notify([it["created_by"]], f"Time to change the {it['title']} password", f"Last changed {changed}", "/erp/vault?due=1",
                         dedupe=f"vault-rotate:{it['id']}:{week}")
            n += 1
    return n
