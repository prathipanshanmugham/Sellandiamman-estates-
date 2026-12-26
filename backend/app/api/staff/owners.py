"""Property owners."""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import can, require
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.text import normalize_phone
from app.services.customers import link_customer
from app.services.logins import UserIn, create_account

router = APIRouter()


class OwnerIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str
    email: Optional[str] = None
    kind: str = Field("individual", pattern=r"^(individual|company|trust|other)$")
    is_nri: bool = False
    address: Optional[str] = None
    preferred_contact: str = "phone"
    representative_name: Optional[str] = None
    representative_phone: Optional[str] = None
    notes: Optional[str] = None


@router.get("/owners")
async def list_owners(q: Optional[str] = None, user=Depends(require("owners", "r"))):
    f = {"deleted": {"$ne": True}}
    if q:
        rx = {"$regex": re.escape(q[:60]), "$options": "i"}
        f["$or"] = [{"name": rx}, {"phone": rx}, {"code": rx}]
    return await db.owners.find(f, {"_id": 0}).sort("created_at", -1).to_list(2000)


@router.post("/owners")
async def create_owner(body: OwnerIn, user=Depends(require("owners", "w"))):
    data = body.model_dump()
    data["phone"] = normalize_phone(data["phone"])
    if await db.owners.find_one({"phone": data["phone"], "deleted": {"$ne": True}}):
        raise HTTPException(409, "An owner with this phone already exists")
    o = {"id": new_id(), "code": await next_code("owner", "SE-O-"), **data, "created_at": now_iso(), "deleted": False}
    await db.owners.insert_one(dict(o))
    c = await link_customer("owners", o["id"], {"name": o["name"], "phone": o["phone"], "email": o.get("email"),
                                                "types": ["owner", "landlord"], "source": "direct", "address": o.get("address"),
                                                "kind": "business" if o.get("kind") == "company" else "individual"}, user)
    o["customer_id"] = c and c["id"]
    await audit(user, "owner_created", "owners", o["id"])
    return o


@router.get("/owners/{oid}")
async def get_owner(oid: str, user=Depends(require("owners", "r"))):
    o = await db.owners.find_one({"id": oid, "deleted": {"$ne": True}}, {"_id": 0})
    if not o:
        raise HTTPException(404, "Record not found")
    o["properties"] = await db.properties.find({"owner_id": oid, "deleted": {"$ne": True}},
                                               {"_id": 0, "id": 1, "code": 1, "title": 1, "status": 1}).to_list(200)
    o["statements"] = await db.owner_statements.find({"owner_id": oid}, {"_id": 0}).sort("month", -1).to_list(60)
    if can(user, "users", "r"):
        o["portal_users"] = await db.users.find({"owner_id": oid, "role": "owner"},
                                                {"_id": 0, "id": 1, "email": 1, "active": 1, "last_login": 1}).to_list(10)
    return o


@router.post("/owners/{oid}/portal-invite")
async def portal_invite(oid: str, body: dict, user=Depends(require("owners", "w"))):
    """Creates an owner-portal login for this owner; the owner sets a password from the emailed one-time link."""
    o = await db.owners.find_one({"id": oid, "deleted": {"$ne": True}}, {"_id": 0})
    if not o:
        raise HTTPException(404, "Record not found")
    email = (body.get("email") or o.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(422, "Add the owner's email address first")
    out = await create_account(UserIn(email=email, name=o["name"][:100], role="owner", owner_id=oid,
                                   phone=o.get("phone")), user)
    if not o.get("email"):
        await db.owners.update_one({"id": oid}, {"$set": {"email": email}})
    await audit(user, "owner_portal_invited", "owners", oid, {"email": email})
    return out


@router.patch("/owners/{oid}")
async def update_owner(oid: str, body: dict, user=Depends(require("owners", "w"))):
    allowed = ["name", "email", "kind", "is_nri", "address", "preferred_contact", "representative_name",
               "representative_phone", "notes"]
    upd = {k: v for k, v in body.items() if k in allowed}
    r = await db.owners.update_one({"id": oid}, {"$set": upd})
    if not r.matched_count:
        raise HTTPException(404, "Record not found")
    await audit(user, "owner_updated", "owners", oid, upd)
    return {"ok": True}
