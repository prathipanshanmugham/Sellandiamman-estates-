"""Branches, towns and localities."""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import can, require, staff_user
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.roles import PORTAL_ROLES
from app.core.text import normalize_phone
from app.services.places import ensure_city, ensure_place, exact, listing_counts, place_slug, place_tree

router = APIRouter()


class BranchIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    code: Optional[str] = Field(None, max_length=8)
    city: str = Field(min_length=2, max_length=60)
    district: Optional[str] = Field(None, max_length=60)
    address: Optional[str] = Field(None, max_length=300)
    pincode: Optional[str] = Field(None, pattern=r"^\d{6}$")
    phone: Optional[str] = Field(None, max_length=20)
    whatsapp: Optional[str] = Field(None, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    office_hours: Optional[str] = Field(None, max_length=80)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    manager_id: Optional[str] = None
    is_head_office: bool = False
    active: bool = True
    gbp_url: Optional[str] = Field(None, max_length=300)


async def _clear_head_office(except_id):
    await db.branches.update_many({"id": {"$ne": except_id}, "is_head_office": True}, {"$set": {"is_head_office": False}})


@router.get("/branches")
async def branches(user=Depends(staff_user)):
    rows = await db.branches.find({}, {"_id": 0}).sort([("order", 1), ("name", 1)]).to_list(200)
    for b in rows:
        b["staff"] = await db.users.count_documents({"branch_ids": b["id"], "active": True, "role": {"$nin": PORTAL_ROLES}})
        b["properties"] = await db.properties.count_documents({"branch_id": b["id"], "deleted": {"$ne": True}})
    return rows


@router.post("/branches")
async def new_branch(body: BranchIn, user=Depends(require("settings", "w"))):
    if await db.branches.find_one({"name": exact(body.name)}):
        raise HTTPException(409, "A branch with this name already exists")
    data = body.model_dump()
    for k in ("phone", "whatsapp"):
        if data.get(k):
            data[k] = normalize_phone(data[k])
    bid = f"br-{place_slug(body.name)}"
    if await db.branches.find_one({"id": bid}):
        bid = f"{bid}-{new_id()[:4]}"
    b = {"id": bid, **data, "code": (body.code or body.name[:3]).upper(),
         "order": await db.branches.count_documents({}) + 1, "created_at": now_iso()}
    await db.branches.insert_one(dict(b))
    if b["is_head_office"]:
        await _clear_head_office(bid)
    await ensure_city(body.city, body.district, bid)
    await audit(user, "branch_created", "settings", bid, {"name": body.name})
    return b


@router.patch("/branches/{bid}")
async def edit_branch(bid: str, body: dict, user=Depends(require("settings", "w"))):
    b = await db.branches.find_one({"id": bid}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Branch not found")
    try:
        data = BranchIn(**{**b, **body}).model_dump()
    except Exception as e:  # pydantic validation error -> readable message
        raise HTTPException(422, str(e).split("\n")[1] if "\n" in str(e) else "Check the branch details")
    upd = {k: data[k] for k in body if k in data}
    for k in ("phone", "whatsapp"):
        if upd.get(k):
            upd[k] = normalize_phone(upd[k])
    if upd.get("active") is False and b.get("is_head_office"):
        raise HTTPException(422, "Choose another head office before closing this branch")
    await db.branches.update_one({"id": bid}, {"$set": upd})
    if upd.get("is_head_office"):
        await _clear_head_office(bid)
    await audit(user, "branch_updated", "settings", bid, upd)
    return {**b, **upd}


class LocationIn(BaseModel):
    kind: str = Field("locality", pattern=r"^(city|locality)$")
    name: str = Field(min_length=2, max_length=80)
    city: Optional[str] = Field(None, max_length=60)
    district: Optional[str] = Field(None, max_length=60)
    pincode: Optional[str] = Field(None, pattern=r"^\d{6}$")
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    branch_id: Optional[str] = None
    intro: Optional[str] = Field(None, max_length=1500)


@router.get("/locations")
async def locations(user=Depends(staff_user)):
    rows = await db.locations.find({}, {"_id": 0}).to_list(5000)
    return place_tree(rows, await listing_counts())


@router.post("/locations")
async def add_location(body: LocationIn, user=Depends(staff_user)):
    """Towns need Settings access; localities can be added by anyone who adds properties."""
    if body.kind == "city" and not can(user, "settings", "w"):
        raise HTTPException(403, "Only administrators can add a new town")
    if body.kind == "locality" and not (can(user, "properties", "w") or can(user, "settings", "w")):
        raise HTTPException(403, "You do not have permission for this action")
    if body.kind == "city":
        if await db.locations.find_one({"kind": "city", "name": exact(body.name)}):
            raise HTTPException(409, f"{body.name} is already in the list")
        c = await ensure_city(body.name, body.district, body.branch_id)
        upd = {k: v for k, v in body.model_dump().items() if k in ("pincode", "lat", "lng", "intro") and v is not None}
        if upd:
            await db.locations.update_one({"id": c["id"]}, {"$set": upd})
        await audit(user, "location_added", "settings", c["id"], {"city": body.name})
        return {**c, **upd}
    if not body.city:
        raise HTTPException(422, "Choose the town this locality belongs to")
    if not await db.locations.find_one({"kind": "city", "name": exact(body.city)}):
        raise HTTPException(422, "Add the town first")
    if await db.locations.find_one({"kind": "locality", "city": exact(body.city), "name": exact(body.name)}):
        raise HTTPException(409, f"{body.name} is already listed under {body.city}")
    loc = await ensure_place(body.city, body.name, body.pincode, body.lat, body.lng, body.branch_id, source=user["id"])
    if body.intro:
        await db.locations.update_one({"id": loc["id"]}, {"$set": {"intro": body.intro}})
    await audit(user, "location_added", "properties", loc["id"], {"city": body.city, "locality": body.name})
    return loc


@router.patch("/locations/{lid}")
async def edit_location(lid: str, body: dict, user=Depends(require("settings", "w"))):
    loc = await db.locations.find_one({"id": lid}, {"_id": 0})
    if not loc:
        raise HTTPException(404, "Not found")
    upd = {k: body[k] for k in ("district", "pincode", "lat", "lng", "branch_id", "intro", "active") if k in body}
    if upd.get("pincode") and not re.fullmatch(r"\d{6}", str(upd["pincode"])):
        raise HTTPException(422, "PIN code must be 6 digits")
    new_name = (body.get("name") or "").strip()
    if new_name and new_name != loc["name"]:
        clash = {"kind": loc["kind"], "name": exact(new_name), "id": {"$ne": lid}}
        if loc["kind"] == "locality":
            clash["city"] = exact(loc["city"])
        if await db.locations.find_one(clash):
            raise HTTPException(409, "That name is already in the list")
        upd.update({"name": new_name, "slug": place_slug(new_name)})
        # keep listings pointing at the renamed place
        if loc["kind"] == "city":
            upd["city"] = new_name
            await db.locations.update_many({"kind": "locality", "city": exact(loc["name"])}, {"$set": {"city": new_name}})
            await db.properties.update_many({"city": exact(loc["name"])}, {"$set": {"city": new_name}})
        else:
            await db.properties.update_many({"city": exact(loc["city"]), "locality": exact(loc["name"])},
                                            {"$set": {"locality": new_name}})
    await db.locations.update_one({"id": lid}, {"$set": upd})
    await audit(user, "location_updated", "settings", lid, upd)
    return {**loc, **upd}
