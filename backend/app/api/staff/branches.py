"""Branches, towns and localities."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import can, forget_everyone, require, staff_user
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.roles import PORTAL_ROLES
from app.core.text import same_text, tidy_phones
from app.services import catalogue
from app.services.people import check_assignee, check_our_branch
from app.services.places import all_places, ensure_city, ensure_place, place_slug, place_tree, places_changed

router = APIRouter()


class BranchPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=60)
    code: Optional[str] = Field(None, max_length=8)
    city: Optional[str] = Field(None, min_length=2, max_length=60)
    district: Optional[str] = Field(None, max_length=60)
    address: Optional[str] = Field(None, max_length=300)
    pincode: Optional[str] = Field(None, pattern=r"^(\d{6})?$")
    phone: Optional[str] = Field(None, max_length=20)
    whatsapp: Optional[str] = Field(None, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    office_hours: Optional[str] = Field(None, max_length=80)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    manager_id: Optional[str] = None
    is_head_office: Optional[bool] = None
    active: Optional[bool] = None
    gbp_url: Optional[str] = Field(None, max_length=300, pattern=r"^(https?://.+)?$")
    move_to: Optional[str] = None  # when closing: the branch that takes over its records


class BranchIn(BranchPatch):
    name: str = Field(min_length=2, max_length=60)
    city: str = Field(min_length=2, max_length=60)
    is_head_office: bool = False
    active: bool = True


async def _only_head_office(bid):
    await db.branches.update_many({"id": {"$ne": bid}, "is_head_office": True}, {"$set": {"is_head_office": False}})


@router.get("/branches")
async def branches(user=Depends(staff_user)):
    rows = await db.branches.find({}, {"_id": 0}).sort([("order", 1), ("name", 1)]).to_list(200)
    staff, homes = {}, {}
    async for u in db.users.find({"active": True, "role": {"$nin": PORTAL_ROLES}}, {"_id": 0, "branch_ids": 1}):
        for b in u.get("branch_ids") or []:
            staff[b] = staff.get(b, 0) + 1
    async for x in db.properties.aggregate([{"$match": {"deleted": {"$ne": True}}}, {"$group": {"_id": "$branch_id", "n": {"$sum": 1}}}]):
        homes[x["_id"]] = x["n"]
    return [{**b, "staff": staff.get(b["id"], 0), "properties": homes.get(b["id"], 0)} for b in rows]


@router.post("/branches")
async def new_branch(body: BranchIn, user=Depends(require("settings", "w"))):
    if await db.branches.find_one({"name": same_text(body.name)}):
        raise HTTPException(409, "A branch with this name already exists")
    await check_assignee(body.manager_id)
    data = tidy_phones(body.model_dump(exclude={"move_to"}), "phone", "whatsapp")
    bid = f"br-{place_slug(body.name)}"
    if await db.branches.find_one({"id": bid}):
        bid = f"{bid}-{new_id()[:4]}"
    b = {"id": bid, **data, "code": (body.code or body.name[:3]).upper(),
         "order": await db.branches.count_documents({}) + 1, "created_at": now_iso()}
    await db.branches.insert_one(dict(b))
    if b["is_head_office"]:
        await _only_head_office(bid)
    await ensure_city(body.city, body.district, bid)
    places_changed()
    await audit(user, "branch_created", "settings", bid, {"name": body.name})
    return b


MOVES = ("properties", "leads", "customers", "leases", "deals", "work_orders", "tickets", "bookings", "stay_channels", "stay_blocks", "locations", "agreements", "tasks")


async def _close(b, move_to, user):
    """A closed branch hands its records and staff to another one, so nothing is left where nobody looks."""
    if b.get("is_head_office"):
        raise HTTPException(422, "Choose another head office before closing this branch")
    used = await db.properties.count_documents({"branch_id": b["id"], "deleted": {"$ne": True}}) + await db.users.count_documents(
        {"branch_ids": b["id"], "active": True}) + await db.leases.count_documents({"branch_id": b["id"], "status": "active"})
    if not used and not move_to:
        return
    target = await db.branches.find_one({"id": move_to, "active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1}) if move_to else None
    if not target or target["id"] == b["id"]:
        raise HTTPException(422, "This branch still has properties, leases or staff. Choose the branch that takes them over.")
    for coll in MOVES:
        await db[coll].update_many({"branch_id": b["id"]}, {"$set": {"branch_id": target["id"]}})
    async for u in db.users.find({"branch_ids": b["id"]}, {"_id": 0, "id": 1, "branch_ids": 1}):
        ids = [x for x in u["branch_ids"] if x != b["id"]]
        await db.users.update_one({"id": u["id"]}, {"$set": {"branch_ids": ids if target["id"] in ids else [*ids, target["id"]]}})
    forget_everyone()
    await audit(user, "branch_moved", "settings", b["id"], {"to": target["name"]})


@router.patch("/branches/{bid}")
async def edit_branch(bid: str, body: BranchPatch, user=Depends(require("settings", "w"))):
    b = await db.branches.find_one({"id": bid}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Branch not found")
    upd = tidy_phones(body.model_dump(exclude_unset=True, exclude={"move_to"}), "phone", "whatsapp")
    for k in ("name", "city", "active", "is_head_office"):
        if k in upd and upd[k] in (None, ""):
            del upd[k]
    if upd.get("name") and await db.branches.find_one({"name": same_text(upd["name"]), "id": {"$ne": bid}}):
        raise HTTPException(409, "A branch with this name already exists")
    if upd.get("manager_id") != b.get("manager_id"):
        await check_assignee(upd.get("manager_id"))
    if upd.get("is_head_office") is False and b.get("is_head_office"):
        raise HTTPException(422, "Tick 'Head office' on the branch that becomes the head office instead")
    if upd.get("active") is False and b.get("active") is not False:
        await _close(b, body.move_to, user)
    await db.branches.update_one({"id": bid}, {"$set": upd})
    if upd.get("is_head_office"):
        await _only_head_office(bid)
    places_changed()
    await audit(user, "branch_updated", "settings", bid, upd)
    return {**b, **upd}


# ---------------- Towns and localities ----------------
class PlacePatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=80)
    district: Optional[str] = Field(None, max_length=60)
    pincode: Optional[str] = Field(None, pattern=r"^(\d{6})?$")
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    branch_id: Optional[str] = None
    intro: Optional[str] = Field(None, max_length=1500)
    active: Optional[bool] = None


class PlaceIn(PlacePatch):
    kind: Literal["city", "locality"] = "locality"
    name: str = Field(min_length=2, max_length=80)
    city: Optional[str] = Field(None, max_length=60)


@router.get("/locations")
async def locations(user=Depends(staff_user)):
    return place_tree(await all_places(), await catalogue.counts())


@router.post("/locations")
async def add_location(body: PlaceIn, user=Depends(staff_user)):
    """Towns need Settings access; localities can be added by anyone who adds properties."""
    town = body.kind == "city"
    if town and not can(user, "settings", "w"):
        raise HTTPException(403, "Only administrators can add a new town")
    if not town and not (can(user, "properties", "w") or can(user, "settings", "w")):
        raise HTTPException(403, "Your role may not do this")
    await check_our_branch(user, body.branch_id)
    if town:
        if await db.locations.find_one({"kind": "city", "name": same_text(body.name)}):
            raise HTTPException(409, f"{body.name} is already in the list")
        loc = await ensure_city(body.name, body.district, body.branch_id)
    else:
        if not body.city:
            raise HTTPException(422, "Choose the town this locality belongs to")
        if not await db.locations.find_one({"kind": "city", "name": same_text(body.city)}):
            raise HTTPException(422, "Add the town first")
        if await db.locations.find_one({"kind": "locality", "city": same_text(body.city), "name": same_text(body.name)}):
            raise HTTPException(409, f"{body.name} is already listed under {body.city}")
        loc = await ensure_place(body.city, body.name, body.pincode, body.branch_id, source=user["id"])
    upd = {k: v for k, v in body.model_dump(include={"pincode", "lat", "lng", "intro"}).items() if v not in (None, "")}
    if upd:
        await db.locations.update_one({"id": loc["id"]}, {"$set": upd})
        places_changed()
    await audit(user, "location_added", "settings" if town else "properties", loc["id"], {"city": loc["city"], "name": body.name})
    return {**loc, **upd}


@router.patch("/locations/{lid}")
async def edit_location(lid: str, body: PlacePatch, user=Depends(require("settings", "w"))):
    loc = await db.locations.find_one({"id": lid}, {"_id": 0})
    if not loc:
        raise HTTPException(404, "Not found")
    upd, town = body.model_dump(exclude_unset=True), loc["kind"] == "city"
    name = (upd.pop("name", None) or "").strip()
    if upd.get("active", True) is None:
        del upd["active"]
    await check_our_branch(user, upd.get("branch_id"))
    if name and name != loc["name"]:
        clash = {"kind": loc["kind"], "name": same_text(name), "id": {"$ne": lid}, **({} if town else {"city": same_text(loc["city"])})}
        if await db.locations.find_one(clash):
            raise HTTPException(409, "That name is already in the list")
        upd.update({"name": name, "slug": place_slug(name)})
        # keep listings, branches and customers pointing at the renamed place
        old, inside = same_text(loc["name"]), {} if town else {"city": same_text(loc["city"])}
        field = "city" if town else "locality"
        for coll in ("properties", "customers"):
            await db[coll].update_many({**inside, field: old}, {"$set": {field: name}})
        if town:
            upd["city"] = name
            await db.locations.update_many({"kind": "locality", "city": old}, {"$set": {"city": name}})
            await db.branches.update_many({"city": old}, {"$set": {"city": name}})
    await db.locations.update_one({"id": lid}, {"$set": upd})
    places_changed()
    await audit(user, "location_updated", "settings", lid, upd)
    return {**loc, **upd}
