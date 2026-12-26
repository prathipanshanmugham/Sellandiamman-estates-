"""Property owners."""
import asyncio
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import can, reach, require
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.errors import AlreadyThere
from app.core.ids import new_id, next_code
from app.core.paging import Page, find_page, paging
from app.core.text import contains, given, normalize_phone
from app.services.customers import change_phone, link_customer
from app.services.logins import UserIn, create_account, may_manage_login

router = APIRouter()


class OwnerPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    phone: Optional[str] = Field(None, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    kind: Optional[Literal["individual", "company", "trust", "other"]] = None
    is_nri: Optional[bool] = None
    address: Optional[str] = Field(None, max_length=500)
    preferred_contact: Optional[Literal["phone", "whatsapp", "email"]] = None
    representative_name: Optional[str] = Field(None, max_length=120)
    representative_phone: Optional[str] = Field(None, max_length=20)
    notes: Optional[str] = Field(None, max_length=3000)


class OwnerIn(OwnerPatch):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(max_length=20)
    kind: Literal["individual", "company", "trust", "other"] = "individual"
    is_nri: bool = False
    preferred_contact: Literal["phone", "whatsapp", "email"] = "phone"


class InviteIn(BaseModel):
    email: Optional[str] = Field(None, max_length=200)


async def owner_or_404(oid):
    o = await db.owners.find_one({"id": oid, "deleted": {"$ne": True}}, {"_id": 0})
    if not o:
        raise HTTPException(404, "Record not found")
    return o


async def _free(phone, besides=None):
    taken = await db.owners.find_one({"phone": phone, "deleted": {"$ne": True}, "id": {"$ne": besides}}, {"_id": 0, "id": 1})
    if taken:
        raise AlreadyThere("An owner with this phone already exists", "owner", taken["id"])


@router.get("/owners")
async def list_owners(q: Optional[str] = None, kind: Optional[str] = None, sort: str = "recent", page: Page = Depends(paging),
                      user=Depends(require("owners", "r"))):
    f = {"deleted": {"$ne": True}, **given(kind=kind)}
    if q:
        f["$or"] = [{k: contains(q)} for k in ("name", "phone", "code", "email", "representative_name")]
    out = await find_page("owners", f, page, {"notes": 0}, [("name", 1)] if sort == "name" else [("created_at", -1)])
    ids = [o["id"] for o in out["items"]]
    homes = {x["_id"]: x["n"] async for x in db.properties.aggregate([{"$match": {"owner_id": {"$in": ids}, "deleted": {"$ne": True}}},
                                                                      {"$group": {"_id": "$owner_id", "n": {"$sum": 1}}}])}
    logins = {u["owner_id"] async for u in db.users.find({"owner_id": {"$in": ids}, "role": "owner"}, {"_id": 0, "owner_id": 1})}
    return {**out, "items": [{**o, "properties": homes.get(o["id"], 0), "has_login": o["id"] in logins} for o in out["items"]]}


@router.post("/owners")
async def create_owner(body: OwnerIn, user=Depends(require("owners", "w"))):
    data = {**body.model_dump(), "phone": normalize_phone(body.phone)}
    await _free(data["phone"])
    if data.get("representative_phone"):
        data["representative_phone"] = normalize_phone(data["representative_phone"])
    o = {"id": new_id(), "code": await next_code("owner", "SE-O-"), **data, "created_by": user["id"], "created_at": now_iso(), "deleted": False}
    await db.owners.insert_one(dict(o))
    c = await link_customer("owners", o["id"], {"name": o["name"], "phone": o["phone"], "email": o.get("email"),
                                                "types": ["owner", "landlord"], "source": "direct", "address": o.get("address"),
                                                "kind": "business" if o["kind"] == "company" else "individual"}, user)
    o["customer_id"] = c and c["id"]
    await audit(user, "owner_created", "owners", o["id"])
    return o


@router.get("/owners/{oid}")
async def get_owner(oid: str, user=Depends(require("owners", "r"))):
    o, mine = await owner_or_404(oid), {"owner_id": oid}
    o["properties"], o["statements"], o["leases"], users = await asyncio.gather(
        db.properties.find({**mine, "deleted": {"$ne": True}, **reach(user, "properties")},
                           {"_id": 0, "id": 1, "code": 1, "title": 1, "status": 1, "locality": 1, "city": 1, "transaction": 1, "occupancy": 1}).sort("created_at", -1).to_list(300),
        db.owner_statements.find(mine, {"_id": 0, "lines": 0, "by_branch": 0}).sort("month", -1).to_list(60),
        db.leases.find({**mine, "status": "active", **reach(user, "leases")}, {"_id": 0, "id": 1, "code": 1, "tenant_name": 1, "property_title": 1, "rent": 1, "end_date": 1}).to_list(300)
        if can(user, "leases", "r") else asyncio.sleep(0, []),
        db.users.find({**mine, "role": "owner"}, {"_id": 0, "id": 1, "email": 1, "active": 1, "invited": 1, "last_login": 1}).to_list(10))
    o["portal_users"], o["can_manage_login"] = users, may_manage_login(user, "owner")
    return o


@router.post("/owners/{oid}/portal-invite")
async def portal_invite(oid: str, body: InviteIn, user=Depends(require("owners", "w"))):
    """Creates an owner-portal login for this owner; the owner sets a password from the emailed one-time link."""
    o = await owner_or_404(oid)
    email = (body.email or o.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(422, "Add the owner's email address first")
    out = await create_account(UserIn(email=email, name=o["name"][:100], role="owner", owner_id=oid, phone=o.get("phone")), user)
    if not o.get("email"):
        await db.owners.update_one({"id": oid}, {"$set": {"email": email}})
    await audit(user, "owner_portal_invited", "owners", oid, {"email": email})
    return out


@router.patch("/owners/{oid}")
async def update_owner(oid: str, body: OwnerPatch, user=Depends(require("owners", "w"))):
    o, upd = await owner_or_404(oid), body.model_dump(exclude_unset=True)
    for k in ("name", "kind", "preferred_contact"):
        if k in upd and not upd[k]:
            del upd[k]
    if "phone" in upd:
        upd["phone"] = normalize_phone(upd["phone"])
        if upd["phone"] != o.get("phone"):
            await _free(upd["phone"], oid)
            c = await db.customers.find_one({"id": o.get("customer_id")}, {"_id": 0}) if o.get("customer_id") else None
            if c and c.get("phone") == o.get("phone"):
                await change_phone(c, upd["phone"])
                await db.customers.update_one({"id": c["id"]}, {"$set": {"phone": upd["phone"], "updated_at": now_iso()}})
    if upd.get("representative_phone"):
        upd["representative_phone"] = normalize_phone(upd["representative_phone"])
    if upd.get("email"):
        upd["email"] = upd["email"].strip().lower()
    upd["updated_at"] = now_iso()
    await db.owners.update_one({"id": oid}, {"$set": upd})
    await audit(user, "owner_updated", "owners", oid, {k: v for k, v in upd.items() if k != "updated_at" and v != o.get(k)})
    return {**o, **upd}
