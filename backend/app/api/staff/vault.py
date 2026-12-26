"""Password vault."""
import time
from datetime import timedelta
from typing import List, Optional

import jwt
import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core.access import can, require
from app.core.audit import audit
from app.core.clock import now, now_iso
from app.core.config import COOKIE_SECURE, JWT_ALG, JWT_SECRET
from app.core.db import db
from app.core.ids import new_id
from app.core.roles import ROLES
from app.core.security import rate_limit, verify_password
from app.core.text import search
from app.domain.vault import PRESET, PRESETS, STAFF_ROLE_KEYS, VAULT_CATEGORIES
from app.services.people import there
from app.services.vault import (
    HISTORY_KEEP,
    UNLOCK_MINUTES,
    can_edit,
    clean_totp,
    configured,
    decrypt,
    encrypt,
    get_item_or_404,
    item_view,
    need_key,
    need_unlock,
    split_fields,
    unlocked_until,
    valid_share,
    visible_filter,
)

router = APIRouter(prefix="/vault")


class UnlockIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    code: Optional[str] = Field(None, max_length=12)


def _nostore(data):
    return JSONResponse(data, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


@router.get("/status")
async def status(request: Request, user=Depends(require("vault", "r"))):
    until = unlocked_until(request, user)
    return {"configured": configured(), "unlocked": bool(until), "until": until, "mfa": bool(user.get("mfa_enabled")),
            "can_add": can(user, "vault", "w"), "can_manage": can(user, "vault", "a")}


@router.post("/unlock")
async def unlock(body: UnlockIn, request: Request, response: Response, user=Depends(require("vault", "r"))):
    rate_limit(request, f"vault-unlock:{user['id']}", 5, 900)
    need_key()
    full = await db.users.find_one({"id": user["id"]}, {"_id": 0, "password_hash": 1, "mfa_enabled": 1, "mfa_secret": 1})
    if not full or not await verify_password(body.password, full.get("password_hash") or ""):
        await audit(user, "vault_unlock_failed", "vault", None)
        raise HTTPException(422, "That password is not right")  # not 401: the person is still signed in to the app
    if full.get("mfa_enabled"):
        code = (body.code or "").strip().replace(" ", "")
        if not (code.isdigit() and pyotp.TOTP(full["mfa_secret"]).verify(code, valid_window=1)):
            await audit(user, "vault_unlock_failed", "vault", None, {"reason": "2-step code"})
            raise HTTPException(422, "Enter the current 6-digit code from your authenticator app")
    exp = now() + timedelta(minutes=UNLOCK_MINUTES)
    tok = jwt.encode({"sub": user["id"], "sid": user.get("sid"), "typ": "vault", "exp": exp}, JWT_SECRET, algorithm=JWT_ALG)
    response.set_cookie("vault_token", tok, httponly=True, secure=COOKIE_SECURE, samesite="strict",
                        max_age=UNLOCK_MINUTES * 60, path="/api/vault")
    await audit(user, "vault_unlocked", "vault", None)
    return {"ok": True, "until": int(exp.timestamp())}


@router.post("/lock")
async def lock(response: Response, user=Depends(require("vault", "r"))):
    response.delete_cookie("vault_token", path="/api/vault")
    return {"ok": True}


class FieldIn(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    value: str = Field("", max_length=500)
    secret: bool = False


class ItemIn(BaseModel):
    title: str = Field(min_length=2, max_length=80)
    preset: str = "other"
    category: Optional[str] = None
    url: Optional[str] = Field(None, max_length=300)
    username: Optional[str] = Field(None, max_length=160)
    password: Optional[str] = Field(None, max_length=500)
    totp_secret: Optional[str] = Field(None, max_length=200)
    notes: Optional[str] = Field(None, max_length=3000)
    fields: List[FieldIn] = []
    property_ids: List[str] = []
    share_roles: List[str] = []
    share_users: List[str] = []
    rotate_days: int = Field(0, ge=0, le=730)
    tags: List[str] = []


class ItemPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=2, max_length=80)
    category: Optional[str] = None
    url: Optional[str] = Field(None, max_length=300)
    username: Optional[str] = Field(None, max_length=160)
    password: Optional[str] = Field(None, max_length=500)
    totp_secret: Optional[str] = Field(None, max_length=200)
    notes: Optional[str] = Field(None, max_length=3000)
    fields: Optional[List[FieldIn]] = None
    property_ids: Optional[List[str]] = None
    share_roles: Optional[List[str]] = None
    share_users: Optional[List[str]] = None
    rotate_days: Optional[int] = Field(None, ge=0, le=730)
    tags: Optional[List[str]] = None


@router.get("/meta")
async def meta(user=Depends(require("vault", "r"))):
    return {"presets": PRESETS, "categories": [{"key": k, "label": v} for k, v in VAULT_CATEGORIES.items()],
            "roles": [{"key": k, "label": ROLES[k]} for k in STAFF_ROLE_KEYS], "configured": configured()}


@router.get("/items")
async def list_items(category: Optional[str] = None, q: Optional[str] = None, property_id: Optional[str] = None,
                     due: bool = False, user=Depends(require("vault", "r"))):
    f = visible_filter(user)
    if category:
        f["category"] = category
    if property_id:
        f["property_ids"] = property_id
    f = search(f, q, "title", "username", "url", "tags")
    rows = [item_view(user, it) for it in await db.vault_items.find(f, {"_id": 0, "secret": 0}).sort("title", 1).to_list(2000)]
    if due:
        rows = [r for r in rows if r["rotate_due"]]
    return rows


@router.post("/items")
async def create_item(body: ItemIn, request: Request, user=Depends(require("vault", "w"))):
    need_unlock(request, user)
    preset = PRESET.get(body.preset) or PRESET["other"]
    pub, sec = split_fields(body.fields)
    roles, users = await valid_share(body.share_roles, body.share_users)
    iid = new_id()
    totp = clean_totp(body.totp_secret)
    secret = {"password": body.password or "", "totp": totp, "notes": body.notes or "", "fields": sec}
    it = {"id": iid, "title": body.title.strip(), "preset": preset["key"], "category": body.category if body.category in VAULT_CATEGORIES else preset["category"],
          "url": (body.url or preset.get("url") or "").strip() or None, "username": (body.username or "").strip() or None,
          "fields_public": pub, "secret_labels": [x["label"] for x in sec], "secret": encrypt(iid, secret),
          "has_password": bool(body.password), "has_totp": bool(totp), "has_notes": bool(body.notes),
          "property_ids": await there("properties", body.property_ids[:50]), "share_roles": roles, "share_users": users,
          "rotate_days": body.rotate_days, "tags": sorted({t.strip().lower()[:24] for t in body.tags if t.strip()})[:10],
          "password_changed_at": now_iso() if body.password else None, "created_by": user["id"], "created_by_name": user["name"],
          "created_at": now_iso(), "updated_at": now_iso(), "deleted": False}
    await db.vault_items.insert_one(dict(it))
    await audit(user, "vault_item_created", "vault", iid, {"title": it["title"], "shared_roles": roles, "shared_users": len(users)})
    return item_view(user, it)


@router.get("/items/{iid}")
async def get_item(iid: str, user=Depends(require("vault", "r"))):
    it = await get_item_or_404(user, iid)
    v = item_view(user, it)
    v["history_count"] = await db.vault_history.count_documents({"item_id": iid})
    if v["share_users"]:
        v["share_user_names"] = {u["id"]: u["name"] for u in await db.users.find({"id": {"$in": v["share_users"]}}, {"_id": 0, "id": 1, "name": 1}).to_list(200)}
    return v


@router.patch("/items/{iid}")
async def update_item(iid: str, body: ItemPatch, request: Request, user=Depends(require("vault", "r"))):
    need_unlock(request, user)
    it = await get_item_or_404(user, iid)
    if not can_edit(user, it):
        raise HTTPException(403, "Only the person who added this login or an administrator can change it")
    data = body.model_dump(exclude_unset=True)
    if body.fields is not None:
        data["fields"] = [f.model_dump() for f in body.fields]
    upd, changes = {"updated_at": now_iso()}, []
    for k in ("title", "url", "username"):
        if k in data:
            upd[k] = (data[k] or "").strip() or None
            changes.append(k)
    if data.get("category") in VAULT_CATEGORIES:
        upd["category"] = data["category"]
    if "rotate_days" in data:
        upd["rotate_days"] = data["rotate_days"]
    if "tags" in data:
        upd["tags"] = sorted({t.strip().lower()[:24] for t in data["tags"] or [] if t.strip()})[:10]
    if "property_ids" in data:
        upd["property_ids"] = await there("properties", (data["property_ids"] or [])[:50])
    if "share_roles" in data or "share_users" in data:
        roles, users = await valid_share(data.get("share_roles", it.get("share_roles", [])), data.get("share_users", it.get("share_users", [])))
        upd.update({"share_roles": roles, "share_users": users})
        changes.append("sharing")
    if any(k in data for k in ("password", "totp_secret", "notes", "fields")):
        sec = decrypt(iid, it["secret"])
        if "password" in data and (data["password"] or "") != sec.get("password", ""):
            if sec.get("password"):
                await db.vault_history.insert_one({"id": new_id(), "item_id": iid, "secret": it["secret"], "at": now_iso(),
                                                   "by": user["name"], "user_id": user["id"]})
                old = await db.vault_history.find({"item_id": iid}, {"_id": 0, "id": 1}).sort("at", -1).skip(HISTORY_KEEP).to_list(100)
                if old:
                    await db.vault_history.delete_many({"id": {"$in": [o["id"] for o in old]}})
            sec["password"] = data["password"] or ""
            upd["password_changed_at"] = now_iso()
            upd["has_password"] = bool(sec["password"])
            changes.append("password")
        if "totp_secret" in data:
            sec["totp"] = clean_totp(data["totp_secret"])
            upd["has_totp"] = bool(sec["totp"])
            changes.append("2-step key")
        if "notes" in data:
            sec["notes"] = data["notes"] or ""
            upd["has_notes"] = bool(sec["notes"])
            changes.append("notes")
        if "fields" in data:
            pub, secf = split_fields([FieldIn(**f) for f in data["fields"] or []])
            sec["fields"] = secf
            upd.update({"fields_public": pub, "secret_labels": [x["label"] for x in secf]})
            changes.append("fields")
        upd["secret"] = encrypt(iid, sec)
    await db.vault_items.update_one({"id": iid}, {"$set": upd})
    await audit(user, "vault_item_updated", "vault", iid, {"title": it["title"], "changed": changes})
    return item_view(user, {**it, **upd})


@router.delete("/items/{iid}")
async def delete_item(iid: str, user=Depends(require("vault", "r"))):
    it = await get_item_or_404(user, iid)
    if not can_edit(user, it):
        raise HTTPException(403, "Only the person who added this login or an administrator can delete it")
    await db.vault_items.update_one({"id": iid}, {"$set": {"deleted": True, "deleted_at": now_iso(), "deleted_by": user["name"]}})
    await audit(user, "vault_item_deleted", "vault", iid, {"title": it["title"]})
    return {"ok": True}


class RevealIn(BaseModel):
    field: str = Field(min_length=1, max_length=60)
    purpose: str = Field("view", pattern=r"^(view|copy)$")


@router.post("/items/{iid}/reveal")
async def reveal(iid: str, body: RevealIn, request: Request, user=Depends(require("vault", "r"))):
    need_unlock(request, user)
    it = await get_item_or_404(user, iid)
    sec = decrypt(iid, it["secret"])
    if body.field == "password":
        value = sec.get("password") or ""
    elif body.field == "notes":
        value = sec.get("notes") or ""
    elif body.field == "totp_secret":
        if not can_edit(user, it):
            raise HTTPException(403, "Only the person who added this login or an administrator can see the 2-step key")
        value = sec.get("totp") or ""
    elif body.field.startswith("field:"):
        label = body.field[6:]
        value = next((f["value"] for f in sec.get("fields", []) if f["label"] == label), None)
        if value is None:
            raise HTTPException(404, "No such field")
    else:
        raise HTTPException(422, "Unknown field")
    await db.vault_items.update_one({"id": iid}, {"$set": {"last_used_at": now_iso(), "last_used_by": user["name"]}})
    await audit(user, f"vault_{body.purpose}", "vault", iid, {"title": it["title"], "field": body.field})
    return _nostore({"value": value})


@router.post("/items/{iid}/code")
async def totp_code(iid: str, request: Request, user=Depends(require("vault", "r"))):
    """The current 2-step code for a shared login, so the team can sign in without the key leaving the vault."""
    need_unlock(request, user)
    it = await get_item_or_404(user, iid)
    sec = decrypt(iid, it["secret"])
    if not sec.get("totp"):
        raise HTTPException(404, "This login has no 2-step key saved")
    t = pyotp.TOTP(sec["totp"])
    remaining = 30 - int(time.time()) % 30
    await audit(user, "vault_code", "vault", iid, {"title": it["title"]})
    return _nostore({"code": t.now(), "seconds_left": remaining})


@router.get("/items/{iid}/history")
async def history(iid: str, request: Request, user=Depends(require("vault", "r"))):
    it = await get_item_or_404(user, iid)
    if not can_edit(user, it):
        raise HTTPException(403, "Only the person who added this login or an administrator can see old passwords")
    return await db.vault_history.find({"item_id": iid}, {"_id": 0, "secret": 0}).sort("at", -1).to_list(HISTORY_KEEP)


@router.post("/items/{iid}/history/{hid}/reveal")
async def history_reveal(iid: str, hid: str, request: Request, user=Depends(require("vault", "r"))):
    need_unlock(request, user)
    it = await get_item_or_404(user, iid)
    if not can_edit(user, it):
        raise HTTPException(403, "Only the person who added this login or an administrator can see old passwords")
    h = await db.vault_history.find_one({"id": hid, "item_id": iid}, {"_id": 0})
    if not h:
        raise HTTPException(404, "Not found")
    await audit(user, "vault_view_old_password", "vault", iid, {"title": it["title"], "from": h["at"]})
    return _nostore({"value": decrypt(iid, h["secret"]).get("password", ""), "at": h["at"]})


@router.get("/activity")
async def activity(item_id: Optional[str] = None, user=Depends(require("vault", "r"))):
    """Who opened, copied or changed vault logins. Administrators see everything; others see their own logins."""
    f = {"entity": "vault"}
    if item_id:
        await get_item_or_404(user, item_id)
        f["entity_id"] = item_id
    elif not can(user, "vault", "a"):
        mine = [x["id"] for x in await db.vault_items.find({"created_by": user["id"]}, {"_id": 0, "id": 1}).to_list(2000)]
        f["$or"] = [{"entity_id": {"$in": mine}}, {"user_id": user["id"]}]
    return await db.audit_logs.find(f, {"_id": 0, "ip": 0}).sort("at", -1).to_list(300)
