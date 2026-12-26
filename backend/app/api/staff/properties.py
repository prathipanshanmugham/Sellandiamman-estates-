"""Properties: details, verification and publishing."""
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import can, check_branch, get_scoped, home_branch, in_branch, is_scoped, require, scope
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.core.ids import new_id, next_code
from app.domain.listings import CATEGORIES, EDITABLE, RESTRICTED_FOR_MARKETING, can_transition, geo_fields
from app.services.places import branch_for_place, ensure_place

router = APIRouter()


class PropertyIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    category: str
    transaction: str = Field(pattern=r"^(sale|rent|lease|short_stay)$")
    ownership_type: str = Field("third_party", pattern=r"^(third_party|company)$")
    owner_id: Optional[str] = None
    branch_id: Optional[str] = None
    city: str = Field(min_length=2, max_length=60)
    locality: str = Field(min_length=2, max_length=100)
    pincode: Optional[str] = Field(None, pattern=r"^\d{6}$")
    internal_address: Optional[str] = None
    public_lat: Optional[float] = None
    public_lng: Optional[float] = None
    survey_no: Optional[str] = None
    plot_area: Optional[float] = Field(None, ge=0)
    built_area: Optional[float] = Field(None, ge=0)
    area_unit: str = "sq.ft"
    bedrooms: Optional[int] = Field(None, ge=0, le=50)
    bathrooms: Optional[int] = Field(None, ge=0, le=50)
    furnishing: Optional[str] = None
    amenities: List[str] = []
    price: Optional[float] = Field(None, ge=0)
    price_unit: str = Field("total", pattern=r"^(total|per_month|per_night|per_sqft|per_acre|per_cent)$")
    price_on_request: bool = False
    negotiated_terms: Optional[str] = None
    description_public: Optional[str] = None
    notes_internal: Optional[str] = None
    images: List[str] = []
    availability: Optional[str] = "Immediate"
    occupancy: Optional[str] = "vacant"
    assigned_agent: Optional[str] = None
    assigned_manager: Optional[str] = None
    source: Optional[str] = "direct"
    service_type: str = Field("brokerage", pattern=r"^(brokerage|management|short_stay)$")
    power_supply: Optional[str] = None
    loading_access: Optional[str] = None
    parking: Optional[str] = None
    checkin_instructions: Optional[str] = None
    video_url: Optional[str] = None
    mgmt_fee_pct: Optional[float] = Field(None, ge=0, le=100)
    nightly_rate: Optional[float] = Field(None, ge=0)
    max_guests: Optional[int] = Field(None, ge=0)
    service_agreement: Optional[str] = None
    geo: Optional[dict] = None
    location_public: str = Field("approximate", pattern=r"^(approximate|exact|hidden)$")
    force: bool = False


class TransitionIn(BaseModel):
    to: str
    notes: Optional[str] = None
    closed_as: Optional[str] = Field(None, pattern=r"^(sold|rented|leased)$")


class VerifyIn(BaseModel):
    ownership_verified: bool
    authorization_signed: bool
    marketing_authorized: bool
    authorization_expiry: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    notes: Optional[str] = Field(None, max_length=2000)


def view_for(user, p):
    if not can(user, "shortstay", "r"):
        p.pop("checkin_instructions", None)
    if user["role"] == "marketing":
        for k in RESTRICTED_FOR_MARKETING:
            p.pop(k, None)
    return p


@router.get("/properties")
async def list_props(status: Optional[str] = None, category: Optional[str] = None, transaction: Optional[str] = None,
                     q: Optional[str] = None, service_type: Optional[str] = None, owner_id: Optional[str] = None,
                     user=Depends(require("properties", "r"))):
    f = {"deleted": {"$ne": True}, **scope(user, "properties")}
    for k, v in (("status", status), ("category", category), ("transaction", transaction),
                 ("service_type", service_type), ("owner_id", owner_id)):
        if v:
            f[k] = v
    if q:
        rx = {"$regex": re.escape(q[:60]), "$options": "i"}
        f["$or"] = [{"title": rx}, {"code": rx}, {"listing_id": rx}, {"locality": rx}]
    rows = await db.properties.find(f, {"_id": 0, "publication_history": 0}).sort("created_at", -1).to_list(2000)
    return [view_for(user, r) for r in rows]


@router.post("/properties")
async def create_prop(body: PropertyIn, user=Depends(require("properties", "w"))):
    if body.category not in CATEGORIES:
        raise HTTPException(422, "Invalid category")
    data = body.model_dump()
    force = data.pop("force")
    if not force:
        dupq = []
        if body.survey_no:
            dupq.append({"survey_no": body.survey_no, "city": body.city})
        if body.internal_address:
            dupq.append({"internal_address": {"$regex": f"^{re.escape(body.internal_address.strip())}$", "$options": "i"}})
        if dupq:
            d = await db.properties.find_one({"$or": dupq, "deleted": {"$ne": True}}, {"_id": 0, "code": 1})
            if d:
                raise HTTPException(409, f"Possible duplicate of property {d['code']}")
    if is_scoped(user, "properties"):
        data["assigned_agent"] = user["id"]
    if data.get("branch_id"):
        check_branch(user, data["branch_id"])
    else:
        # the branch that covers the town, unless that is outside the person's own branches
        place = await branch_for_place(body.city, body.locality)
        data["branch_id"] = place if in_branch(user, place) else home_branch(user) or place
    data.update(geo_fields(data.pop("geo", None), data.get("location_public"), user))
    await ensure_place(body.city.strip(), body.locality.strip(), body.pincode,
                       (data.get("geo") or {}).get("lat"), (data.get("geo") or {}).get("lng"), data["branch_id"], user["id"])
    p = {"id": new_id(), "code": await next_code("property", "SE-P-"), **data, "status": "draft",
         "verification": {"status": "not_started"}, "authorization": {}, "publication_history": [],
         "featured": False, "listing_id": None, "created_by": user["id"], "created_at": now_iso(),
         "updated_at": now_iso(), "deleted": False}
    await db.properties.insert_one(dict(p))
    await audit(user, "property_created", "properties", p["id"])
    return p


@router.get("/properties/{pid}")
async def get_prop(pid: str, user=Depends(require("properties", "r"))):
    p = await get_scoped("properties", "properties", user, pid)
    p["verifications"] = await db.verifications.find({"property_id": pid}, {"_id": 0}).sort("at", -1).to_list(50)
    if can(user, "owners", "r") and p.get("owner_id"):
        p["owner"] = await db.owners.find_one({"id": p["owner_id"]}, {"_id": 0})
    if can(user, "leases", "r"):
        p["leases"] = await db.leases.find({"property_id": pid}, {"_id": 0, "schedule": 0}).to_list(50)
    return view_for(user, p)


@router.patch("/properties/{pid}")
async def update_prop(pid: str, body: dict, user=Depends(require("properties", "w"))):
    p = await get_scoped("properties", "properties", user, pid)
    upd = {k: v for k, v in body.items() if k in EDITABLE}
    if is_scoped(user, "properties"):
        upd.pop("assigned_agent", None)
    if "category" in upd and upd["category"] not in CATEGORIES:
        raise HTTPException(422, "Invalid category")
    if "pincode" in upd and upd["pincode"] and not re.fullmatch(r"\d{6}", str(upd["pincode"])):
        raise HTTPException(422, "PIN code must be 6 digits")
    for k in ("price", "plot_area", "built_area", "mgmt_fee_pct", "nightly_rate"):
        if upd.get(k) not in (None, "") and float(upd[k]) < 0:
            raise HTTPException(422, f"{k} cannot be negative")
    if upd.get("branch_id"):
        check_branch(user, upd["branch_id"])
    if "geo" in upd or "location_public" in upd:
        geo = upd.pop("geo", None) or p.get("geo")
        mode = upd.get("location_public") or p.get("location_public") or "approximate"
        g = geo_fields(geo, mode, user, (geo or {}).get("source") or "pin")
        if g:
            upd.update(g)
        elif mode == "hidden":
            upd.update({"public_lat": None, "public_lng": None})
    if upd.get("city") or upd.get("locality"):
        await ensure_place(upd.get("city") or p.get("city"), upd.get("locality") or p.get("locality"),
                           upd.get("pincode") or p.get("pincode"), branch_id=p.get("branch_id"), source=user["id"])
    upd["updated_at"] = now_iso()
    await db.properties.update_one({"id": pid}, {"$set": upd})
    await audit(user, "property_updated", "properties", pid, {k: v for k, v in upd.items() if k != "updated_at"})
    return view_for(user, {**p, **upd})


@router.post("/properties/{pid}/transition")
async def transition(pid: str, body: TransitionIn, user=Depends(require("properties", "w"))):
    p = await get_scoped("properties", "properties", user, pid)
    cur, to = p["status"], body.to
    if to == "verified":
        raise HTTPException(422, "Use the verification action to verify a property")
    if not can_transition(cur, to):
        raise HTTPException(422, f"Cannot move from {cur} to {to}")
    upd = {"status": to, "updated_at": now_iso()}
    hist = None
    if to == "published":
        if not can(user, "properties", "p"):
            raise HTTPException(403, "You are not authorised to publish listings")
        v, a = p.get("verification") or {}, p.get("authorization") or {}
        if v.get("status") != "verified":
            raise HTTPException(422, "Ownership verification is required before publishing")
        if not a.get("marketing_authorized") or not a.get("expiry") or a["expiry"] < today_ist().isoformat():
            raise HTTPException(422, "A valid, unexpired marketing authorisation is required before publishing")
        if not p.get("description_public") or not p.get("title"):
            raise HTTPException(422, "Public title and description are required before publishing")
        if not p.get("listing_id"):
            upd["listing_id"] = await next_code("listing", "SEL-", 5)
        upd["published_at"] = now_iso()
        hist = {"at": now_iso(), "by": user["name"], "action": "published", "notes": body.notes}
    elif cur == "published":
        hist = {"at": now_iso(), "by": user["name"], "action": f"unpublished ({to})", "notes": body.notes}
    if to == "closed":
        upd["closed_as"] = body.closed_as or {"sale": "sold", "rent": "rented"}.get(p.get("transaction"), "leased")
    update = {"$set": upd}
    if hist:
        update["$push"] = {"publication_history": hist}
    await db.properties.update_one({"id": pid}, update)
    await audit(user, "property_status", "properties", pid, {"from": cur, "to": to, "notes": body.notes})
    return {**p, **upd}


@router.post("/properties/{pid}/verify")
async def verify(pid: str, body: VerifyIn, user=Depends(require("properties", "a"))):
    p = await get_scoped("properties", "properties", user, pid)
    if p["status"] not in ("verification_pending", "verified", "ready_to_market", "published"):
        raise HTTPException(422, "Submit the property for verification first")
    ok = body.ownership_verified and body.authorization_signed and body.authorization_expiry >= today_ist().isoformat()
    rec = {"id": new_id(), "property_id": pid, **body.model_dump(), "result": "verified" if ok else "rejected",
           "by": user["id"], "by_name": user["name"], "at": now_iso()}
    await db.verifications.insert_one(dict(rec))
    upd = {"verification": {"status": "verified" if ok else "rejected", "by": user["name"], "at": now_iso(),
                            "notes": body.notes},
           "authorization": {"signed": body.authorization_signed, "marketing_authorized": body.marketing_authorized,
                             "expiry": body.authorization_expiry}, "updated_at": now_iso()}
    if ok and p["status"] == "verification_pending":
        upd["status"] = "verified"
    await db.properties.update_one({"id": pid}, {"$set": upd})
    await audit(user, "property_verification", "properties", pid, {"result": rec["result"]})
    return {**p, **upd, "verification_result": rec["result"]}


@router.patch("/properties/{pid}/featured")
async def featured(pid: str, body: dict, user=Depends(require("cms", "w"))):
    p = await db.properties.find_one({"id": pid}, {"_id": 0, "id": 1})
    if not p:
        raise HTTPException(404, "Record not found")
    await db.properties.update_one({"id": pid}, {"$set": {"featured": bool(body.get("featured"))}})
    await audit(user, "property_featured", "properties", pid, {"featured": bool(body.get("featured"))})
    return {"ok": True}
