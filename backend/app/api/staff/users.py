"""Staff and customer accounts, managed by administrators."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import SECRET_FIELDS, forget_account, public_user, require, staff_user
from app.core.audit import audit
from app.core.db import db
from app.core.paging import Page, find_page, paging
from app.core.roles import PERMS, PORTAL_ROLES, ROLES
from app.core.text import DATE, contains
from app.services.logins import (
    UserIn,
    cancel_invitation,
    check_branches,
    check_grant,
    check_manager,
    create_account,
    end_sessions,
    issue_link,
    set_active,
)

router = APIRouter()


class UserPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    role: Optional[str] = None
    phone: Optional[str] = Field(None, max_length=20)
    branch_ids: Optional[List[str]] = None
    active: Optional[bool] = None
    designation: Optional[str] = Field(None, max_length=80)
    department: Optional[str] = Field(None, max_length=60)
    reports_to: Optional[str] = None
    whatsapp: Optional[str] = Field(None, max_length=20)
    show_in_directory: Optional[bool] = None
    joined_on: Optional[str] = Field(None, pattern=DATE)


@router.get("/roles")
async def roles(user=Depends(staff_user)):
    return [{"key": k, "label": v} for k, v in ROLES.items()]


@router.get("/users/lite")
async def users_lite(user=Depends(staff_user)):
    """Active staff and the areas each may work in, for choosing who does what."""
    rows = await db.users.find({"active": True, "role": {"$nin": PORTAL_ROLES}},
                               {"_id": 0, "id": 1, "name": 1, "role": 1, "branch_ids": 1, "designation": 1}).sort("name", 1).to_list(1000)
    return [{**u, "role_label": ROLES.get(u["role"]), "works_on": [m for m, rights in PERMS[u["role"]].items() if "w" in rights]} for u in rows]


@router.get("/users")
async def list_users(kind: Optional[str] = None, q: Optional[str] = None, page: Page = Depends(paging), user=Depends(require("users", "r"))):
    """kind=staff or kind=customers narrows the list."""
    f = {"staff": {"role": {"$nin": PORTAL_ROLES}}, "customers": {"role": {"$in": PORTAL_ROLES}}}.get(kind, {})
    if q:
        f = {**f, "$or": [{"name": contains(q)}, {"email": contains(q)}, {"phone": contains(q)}]}
    return await find_page("users", f, page, {k: v for k, v in SECRET_FIELDS.items() if k != "_id"}, (("active", -1), ("name", 1)))


@router.post("/users")
async def create_user(body: UserIn, user=Depends(require("users", "w"))):
    return await create_account(body, user)


async def _target(uid, user):
    t = await db.users.find_one({"id": uid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Login not found")
    if t["role"] == "super_admin" and user["role"] != "super_admin":
        raise HTTPException(403, "Only a super administrator can change this login")
    return t


@router.patch("/users/{uid}")
async def update_user(uid: str, body: UserPatch, user=Depends(require("users", "w"))):
    target = await _target(uid, user)
    can_clear = ("reports_to", "designation", "department", "whatsapp", "phone", "joined_on")
    upd = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k in can_clear}
    if "role" in upd and upd["role"] != target["role"]:
        check_grant(user, upd["role"])
        if upd["role"] in PORTAL_ROLES or target["role"] in PORTAL_ROLES:
            raise HTTPException(422, "A customer login cannot become a staff login, or the other way round")
    if "branch_ids" in upd:
        upd["branch_ids"] = await check_branches(upd["branch_ids"])
    if "reports_to" in upd:
        upd["reports_to"] = await check_manager(uid, upd["reports_to"])
    if uid == user["id"] and (upd.get("active") is False or upd.get("role", user["role"]) != user["role"]):
        raise HTTPException(422, "You cannot switch off your own login or change your own role")
    active = upd.pop("active", None)
    if upd:
        await db.users.update_one({"id": uid}, {"$set": upd})
        await audit(user, "user_updated", "users", uid, upd)
    if active is not None and active != target.get("active"):
        await set_active(target, active, user)
        upd["active"] = active
    if upd.get("role", target["role"]) != target["role"]:
        await end_sessions(uid)
    forget_account(uid)
    return public_user({**target, **upd})


@router.delete("/users/{uid}")
async def cancel_user(uid: str, user=Depends(require("users", "w"))):
    """Only for an invitation that was not used yet. A login that was used is switched off instead."""
    return await cancel_invitation(await _target(uid, user), user)


@router.post("/users/{uid}/revoke-sessions")
async def revoke_sessions(uid: str, user=Depends(require("users", "w"))):
    await _target(uid, user)
    n = await end_sessions(uid)
    await audit(user, "sessions_revoked", "users", uid)
    return {"revoked": n}


@router.post("/users/{uid}/mfa-reset")
async def admin_mfa_reset(uid: str, user=Depends(require("users", "w"))):
    target = await _target(uid, user)
    await db.users.update_many({"email": target["email"]}, {
        "$set": {"mfa_enabled": False}, "$unset": {"mfa_secret": "", "mfa_recovery": "", "mfa_pending_secret": ""}})
    await end_sessions(uid)
    await audit(user, "mfa_reset", "users", uid)
    return {"ok": True}


@router.post("/users/{uid}/reset-link")
async def admin_reset_link(uid: str, user=Depends(require("users", "w"))):
    target = await _target(uid, user)
    if not target.get("active") and not target.get("invited"):
        raise HTTPException(422, "This login is switched off. Switch it on first.")
    link, status = await issue_link(target, "activation" if target.get("invited") else "reset")
    await audit(user, "reset_link_issued", "users", uid)
    return {"link": link, "email_status": status}
