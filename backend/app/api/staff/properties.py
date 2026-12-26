"""Properties: details, photos, verification and publishing."""
from datetime import timedelta
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core.access import can, check_branch, get_scoped, home_branch, in_branch, is_scoped, reach, require, scope
from app.core.audit import audit
from app.core.clock import now_iso, today_ist, today_str
from app.core.db import db
from app.core.errors import AlreadyThere
from app.core.files import IMAGE_TYPES, save_upload
from app.core.ids import new_id, next_code
from app.core.notify import notify_roles
from app.core.paging import Page, find_page, paging
from app.core.text import DATE, contains, given, same_text
from app.domain.listings import CATEGORIES, RESTRICTED_FOR_MARKETING, can_transition, comparable, geo_fields, sqft
from app.services import catalogue
from app.services import properties as P
from app.services.media import forget, media_id
from app.services.people import check_assignee
from app.services.places import branch_for_place, ensure_place, place_names

router = APIRouter()

Transaction = Literal["sale", "rent", "lease", "short_stay"]
PriceUnit = Literal["total", "per_month", "per_night", "per_sqft", "per_acre", "per_cent"]
AreaUnit = Literal["sq.ft", "sq.m", "acres", "cents", "grounds"]
Category = Literal["residential", "apartment", "villa", "land", "agricultural", "commercial", "shop", "office", "industrial", "warehouse", "factory_shed", "other"]
LIST_FIELDS = {"publication_history": 0, "description_public": 0, "notes_internal": 0, "owner_description": 0, "negotiated_terms": 0, "service_agreement": 0,
               "checkin_instructions": 0, "stay_pricing": 0, "amenities": 0}


class Geo(BaseModel):
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    accuracy_m: Optional[float] = Field(None, ge=0)
    source: Optional[str] = Field(None, max_length=20)
    captured_at: Optional[str] = Field(None, max_length=40)
    captured_by: Optional[str] = Field(None, max_length=80)


class PropertyPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=3, max_length=200)
    category: Optional[Category] = None
    transaction: Optional[Transaction] = None
    ownership_type: Optional[Literal["third_party", "company"]] = None
    owner_id: Optional[str] = None
    branch_id: Optional[str] = None
    city: Optional[str] = Field(None, min_length=2, max_length=60)
    locality: Optional[str] = Field(None, min_length=2, max_length=100)
    pincode: Optional[str] = Field(None, pattern=r"^(\d{6})?$")
    internal_address: Optional[str] = Field(None, max_length=500)
    survey_no: Optional[str] = Field(None, max_length=80)
    plot_area: Optional[float] = Field(None, ge=0)
    built_area: Optional[float] = Field(None, ge=0)
    area_unit: Optional[AreaUnit] = None
    bedrooms: Optional[int] = Field(None, ge=0, le=50)
    bathrooms: Optional[int] = Field(None, ge=0, le=50)
    furnishing: Optional[str] = Field(None, max_length=40)
    amenities: Optional[List[str]] = Field(None, max_length=60)
    price: Optional[float] = Field(None, ge=0)
    price_unit: Optional[PriceUnit] = None
    price_on_request: Optional[bool] = None
    negotiated_terms: Optional[str] = Field(None, max_length=3000)
    description_public: Optional[str] = Field(None, max_length=6000)
    notes_internal: Optional[str] = Field(None, max_length=6000)
    availability: Optional[str] = Field(None, max_length=60)
    occupancy: Optional[str] = Field(None, max_length=40)
    assigned_agent: Optional[str] = None
    assigned_manager: Optional[str] = None
    source: Optional[str] = Field(None, max_length=60)
    service_type: Optional[Literal["brokerage", "management", "short_stay"]] = None
    power_supply: Optional[str] = Field(None, max_length=120)
    loading_access: Optional[str] = Field(None, max_length=120)
    parking: Optional[str] = Field(None, max_length=120)
    checkin_instructions: Optional[str] = Field(None, max_length=3000)
    video_url: Optional[str] = Field(None, max_length=300, pattern=r"^(https://.+)?$")
    mgmt_fee_pct: Optional[float] = Field(None, ge=0, le=100)
    nightly_rate: Optional[float] = Field(None, ge=0)
    max_guests: Optional[int] = Field(None, ge=0, le=100)
    service_agreement: Optional[str] = Field(None, max_length=3000)
    geo: Optional[Geo] = None
    clear_geo: bool = False
    location_public: Optional[Literal["approximate", "exact", "hidden"]] = None


class PropertyIn(PropertyPatch):
    title: str = Field(min_length=3, max_length=200)
    category: Category
    transaction: Transaction
    ownership_type: Literal["third_party", "company"] = "third_party"
    city: str = Field(min_length=2, max_length=60)
    locality: str = Field(min_length=2, max_length=100)
    area_unit: AreaUnit = "sq.ft"
    amenities: List[str] = Field([], max_length=60)
    price_unit: PriceUnit = "total"
    price_on_request: bool = False
    availability: Optional[str] = Field("Immediate", max_length=60)
    occupancy: Optional[str] = Field("vacant", max_length=40)
    source: Optional[str] = Field("direct", max_length=60)
    service_type: Literal["brokerage", "management", "short_stay"] = "brokerage"
    location_public: Literal["approximate", "exact", "hidden"] = "approximate"
    force: bool = False


NEVER_EMPTY = ("title", "category", "transaction", "city", "locality", "area_unit", "price_unit", "ownership_type", "service_type", "location_public")


def view_for(user, p):
    if not can(user, "shortstay", "r"):
        p.pop("checkin_instructions", None)
    if user["role"] == "marketing":
        for k in RESTRICTED_FOR_MARKETING:
            p.pop(k, None)
    return p


# ---------------- Lists ----------------
@router.get("/properties")
async def list_props(status: Optional[str] = None, category: Optional[str] = None, transaction: Optional[str] = None, city: Optional[str] = None,
                     q: Optional[str] = None, service_type: Optional[str] = None, owner_id: Optional[str] = None, assigned_agent: Optional[str] = None,
                     expiring: bool = False, sort: str = "recent", page: Page = Depends(paging), user=Depends(require("properties", "r"))):
    """status can be several, separated by commas; "live" means on the website."""
    base = {"deleted": {"$ne": True}, **scope(user, "properties")}
    f = {**base, **given(category=category, transaction=transaction, service_type=service_type, owner_id=owner_id)}
    if status:
        f["status"] = {"$in": ["published", "under_offer"] if status == "live" else status.split(",")}
    if city:
        f["city"] = same_text(city)
    if assigned_agent and not is_scoped(user, "properties"):
        f["assigned_agent"] = None if assigned_agent == "unassigned" else assigned_agent
    if expiring:
        f.update({"status": {"$in": ["published", "under_offer", "ready_to_market", "verified"]},
                  "authorization.expiry": {"$lte": (today_ist() + timedelta(days=30)).isoformat()}})
    if q:
        f["$or"] = [{k: contains(q)} for k in ("title", "code", "listing_id", "locality", "city", *(() if user["role"] == "marketing" else ("internal_address", "survey_no")))]
    order = {"recent": [("created_at", -1)], "updated": [("updated_at", -1)], "title": [("title", 1)], "price": [("compare_price", -1)]}.get(sort, [("created_at", -1)])
    out = await find_page("properties", f, page, LIST_FIELDS, order)
    for p in out["items"]:
        p["images"] = (p.get("images") or [])[:1]
        view_for(user, p)
    groups = await db.properties.aggregate([{"$match": base}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]).to_list(20)
    return {**out, "counts": {g["_id"]: g["n"] for g in groups}}


# ---------------- Adding and editing ----------------
async def _owner_ok(user, oid):
    if oid and not await db.owners.find_one({"id": oid, "deleted": {"$ne": True}}, {"_id": 0, "id": 1}):
        raise HTTPException(422, "Choose the owner from the list")


async def _duplicate(body, besides=None):
    same = []
    if body.get("survey_no"):
        same.append({"survey_no": same_text(body["survey_no"]), "city": same_text(body.get("city"))})
    if len((body.get("internal_address") or "").strip()) > 8:
        same.append({"internal_address": same_text(body["internal_address"])})
    return await db.properties.find_one({"$or": same, "deleted": {"$ne": True}, "id": {"$ne": besides}}, {"_id": 0, "id": 1, "code": 1}) if same else None


@router.post("/properties")
async def create_prop(body: PropertyIn, user=Depends(require("properties", "w"))):
    data = body.model_dump()
    force, _ = data.pop("force"), data.pop("clear_geo")
    if not force:
        d = await _duplicate(data)
        if d:
            raise AlreadyThere(f"Possible duplicate of property {d['code']}", "property", d["id"])
    await _owner_ok(user, data.get("owner_id"))
    if is_scoped(user, "properties"):
        data["assigned_agent"] = user["id"]
    else:
        await check_assignee(data.get("assigned_agent"), "properties", "properties")
    await check_assignee(data.get("assigned_manager"), "leases", "rentals")
    data["city"], data["locality"] = await place_names(body.city, body.locality)
    if data.get("branch_id"):
        check_branch(user, data["branch_id"])
    else:
        # the branch that covers the town, unless that is outside the person's own branches
        place = await branch_for_place(data["city"], data["locality"])
        data["branch_id"] = place if in_branch(user, place) else home_branch(user) or place
    pid = new_id()
    data.update(geo_fields(pid, data.pop("geo", None), data["location_public"], user))
    await ensure_place(data["city"], data["locality"], body.pincode, data["branch_id"], user["id"])
    data = P.one_price({}, data)
    p = {"id": pid, "code": await next_code("property", "SE-P-"), **data, **comparable(data), "images": [], "status": "draft",
         "verification": {"status": "not_started"}, "authorization": {}, "publication_history": [],
         "featured": False, "listing_id": None, "created_by": user["id"], "created_at": now_iso(),
         "updated_at": now_iso(), "deleted": False}
    await db.properties.insert_one(dict(p))
    await audit(user, "property_created", "properties", p["id"])
    return p


@router.get("/properties/{pid}")
async def get_prop(pid: str, user=Depends(require("properties", "r"))):
    p = await get_scoped("properties", "properties", user, pid)
    mine = {"property_id": pid}
    p["verifications"] = await db.verifications.find(mine, {"_id": 0}).sort("at", -1).to_list(50)
    if can(user, "owners", "r"):
        p["owner"] = await db.owners.find_one({"id": p["owner_id"]}, {"_id": 0}) if p.get("owner_id") else None
        if p.get("owner_match"):  # sent in from the website with the number of an owner we know: staff confirm it is them
            p["owner_match"] = await db.owners.find_one({"id": p["owner_match"], "deleted": {"$ne": True}}, {"_id": 0, "id": 1, "code": 1, "name": 1, "phone": 1})
    if can(user, "leases", "r"):
        p["leases"] = await db.leases.find(mine, {"_id": 0, "id": 1, "code": 1, "tenant_name": 1, "tenant_phone": 1, "status": 1, "rent": 1, "start_date": 1,
                                                  "end_date": 1}).sort("start_date", -1).to_list(50)
    if can(user, "deals", "r"):
        p["deals"] = await db.deals.find({**mine, "deleted": {"$ne": True}, **reach(user, "deals")},
                                         {"_id": 0, "id": 1, "code": 1, "title": 1, "stage": 1}).sort("created_at", -1).to_list(20)
    p["photos"], p["next"], p["blockers"] = await P.photos_of(p, user), P.next_steps(user, p), await P.blockers(p)
    p["area_sqft"] = p.get("area_sqft") or sqft(p.get("built_area") or p.get("plot_area"), p.get("area_unit"))
    return view_for(user, p)


@router.patch("/properties/{pid}")
async def update_prop(pid: str, body: PropertyPatch, user=Depends(require("properties", "w"))):
    p = await get_scoped("properties", "properties", user, pid)
    upd = body.model_dump(exclude_unset=True)
    clear, geo = upd.pop("clear_geo", False), upd.pop("geo", None)
    for k in NEVER_EMPTY:
        if k in upd and upd[k] in (None, ""):
            del upd[k]
    if is_scoped(user, "properties"):
        upd.pop("assigned_agent", None)
    elif upd.get("assigned_agent") and upd["assigned_agent"] != p.get("assigned_agent"):
        await check_assignee(upd["assigned_agent"], "properties", "properties")
    if upd.get("assigned_manager") and upd["assigned_manager"] != p.get("assigned_manager"):
        await check_assignee(upd["assigned_manager"], "leases", "rentals")
    if "owner_id" in upd and upd["owner_id"] != p.get("owner_id"):
        await _owner_ok(user, upd["owner_id"])
        upd.update({"owner_match": None, "owner_match_unverified": False})
    if "branch_id" in upd:
        if not upd["branch_id"]:
            del upd["branch_id"]  # every property has a branch, or its staff could not see it
        else:
            check_branch(user, upd["branch_id"])
    if clear:
        upd.update({"geo": None, "public_lat": None, "public_lng": None})
    elif geo or ("location_public" in upd and upd["location_public"] != p.get("location_public")):
        upd.update(geo_fields(pid, geo or p.get("geo"), upd.get("location_public") or p.get("location_public"), user))
    if upd.get("city") or upd.get("locality"):
        upd["city"], upd["locality"] = await place_names(upd.get("city") or p.get("city"), upd.get("locality") or p.get("locality"))
        await ensure_place(upd["city"], upd["locality"], upd.get("pincode") or p.get("pincode"), upd.get("branch_id") or p.get("branch_id"), user["id"])
    new = await P.save(p, upd)
    await audit(user, "property_updated", "properties", pid, {k: v for k, v in upd.items() if v != p.get(k)})
    return view_for(user, new)


# ---------------- Photos ----------------
class PhotoOrder(BaseModel):
    images: List[str] = Field(max_length=100)


def _may_touch_photos(user):
    if not (can(user, "properties", "w") or can(user, "cms", "p")):
        raise HTTPException(403, "You do not have permission for this action")


@router.post("/properties/{pid}/photos")
async def add_photos(pid: str, files: List[UploadFile] = File(...), user=Depends(require("properties", "r"))):
    """Photos for the website. They go live at once when added by someone who may publish; otherwise after approval."""
    _may_touch_photos(user)
    p, live, out = await get_scoped("properties", "properties", user, pid), can(user, "cms", "p"), []
    if len(files) > 20:
        raise HTTPException(422, "Add up to 20 photos at a time")
    for file in files:
        d = {"id": new_id(), **await save_upload(file, IMAGE_TYPES, 15 * 1024 * 1024), "entity_type": "property", "entity_id": pid, "doc_type": "photo",
             "expiry_date": None, "notes": None, "version": 1, "is_latest": True, "previous_id": None, "public_approved": False,
             "uploaded_by": user["id"], "uploaded_by_name": user["name"], "created_at": now_iso()}
        await db.documents.insert_one(dict(d))
        if live:
            await P.approve_photo(d)
        out.append(d["id"])
    if not live:
        await notify_roles(["marketing", "branch_manager"], f"Photos to approve: {p['code']}", f"{p['title']} · {len(out)} new", f"/erp/properties/{pid}",
                           dedupe=f"photos:{pid}:{today_str()}", branch_id=p.get("branch_id"))
    await audit(user, "photos_added", "properties", pid, {"count": len(out), "live": live})
    return {"added": len(out), "live": live, "photos": await P.photos_of(await get_scoped("properties", "properties", user, pid), user)}


@router.put("/properties/{pid}/photos")
async def order_photos(pid: str, body: PhotoOrder, user=Depends(require("properties", "r"))):
    """The website photos in this order (the first one is the cover). Photos left out come off the website."""
    _may_touch_photos(user)
    p = await get_scoped("properties", "properties", user, pid)
    gone = await P.arrange_photos(p, body.images)
    await audit(user, "photos_arranged", "properties", pid, {"removed": len(gone)})
    return {"photos": await P.photos_of(await get_scoped("properties", "properties", user, pid), user)}


@router.delete("/properties/{pid}/photos/{did}")
async def delete_photo(pid: str, did: str, user=Depends(require("properties", "r"))):
    _may_touch_photos(user)
    p = await get_scoped("properties", "properties", user, pid)
    r = await db.documents.update_one({"id": did, "entity_type": "property", "entity_id": pid, "doc_type": "photo"},
                                      {"$set": {"is_latest": False, "public_approved": False, "removed_at": now_iso(), "removed_by": user["id"]}})
    if not r.matched_count:
        raise HTTPException(404, "Photo not found")
    await P.save(p, {"images": [u for u in p.get("images") or [] if media_id(u) != did]})
    forget(did)
    await audit(user, "photo_removed", "properties", pid, {"photo": did})
    return {"ok": True}


# ---------------- Steps ----------------
class TransitionIn(BaseModel):
    to: str
    notes: Optional[str] = Field(None, max_length=1000)
    closed_as: Optional[Literal["sold", "rented", "leased"]] = None


@router.post("/properties/{pid}/transition")
async def transition(pid: str, body: TransitionIn, user=Depends(require("properties", "r"))):
    p = await get_scoped("properties", "properties", user, pid)
    cur, to = p["status"], body.to
    if to == "verified":
        raise HTTPException(422, "Use the verification action to verify a property")
    if not can_transition(cur, to):
        raise HTTPException(422, f"Cannot move from {cur} to {to}")
    if to == "published" and user.get("_agent"):
        raise HTTPException(403, "AI agents can't put a listing on the website. A person publishes it in the app.")
    if to not in P.next_steps(user, p):
        raise HTTPException(403, "You are not authorised to publish listings" if to == "published" else "You do not have permission for this action")
    upd, history = {"status": to}, None
    if to == "published":
        missing = await P.blockers(p)
        if missing:
            raise HTTPException(422, missing[0])
        if not p.get("listing_id"):
            upd["listing_id"] = await next_code("listing", "SEL-", 5)
        if cur != "under_offer":
            upd["published_at"] = now_iso()
        history = {"by": user["name"], "action": "published", "notes": body.notes}
    elif cur in ("published", "under_offer") and to != "under_offer":
        history = {"by": user["name"], "action": f"unpublished ({to})", "notes": body.notes}
    if to == "closed":
        upd["closed_as"] = body.closed_as or {"sale": "sold", "rent": "rented"}.get(p.get("transaction"), "leased")
    elif cur == "closed":
        upd["closed_as"] = None
    new = await P.save(p, upd, history)
    await audit(user, "property_status", "properties", pid, {"from": cur, "to": to, "notes": body.notes})
    return view_for(user, new)


class VerifyIn(BaseModel):
    ownership_verified: bool
    authorization_signed: bool
    marketing_authorized: bool
    authorization_expiry: str = Field(pattern=DATE)
    notes: Optional[str] = Field(None, max_length=2000)


class RenewIn(BaseModel):
    expiry: str = Field(pattern=DATE)
    notes: Optional[str] = Field(None, max_length=500)


@router.post("/properties/{pid}/verify")
async def verify(pid: str, body: VerifyIn, user=Depends(require("properties", "a"))):
    p = await get_scoped("properties", "properties", user, pid)
    if p["status"] not in ("verification_pending", "verified", "ready_to_market", "published", "under_offer"):
        raise HTTPException(422, "Submit the property for verification first")
    ok = body.ownership_verified and body.authorization_signed and body.authorization_expiry >= today_str()
    result = "verified" if ok else "rejected"
    await db.verifications.insert_one({"id": new_id(), "property_id": pid, **body.model_dump(), "result": result,
                                       "by": user["id"], "by_name": user["name"], "at": now_iso()})
    upd, history = {"verification": {"status": result, "by": user["name"], "at": now_iso(), "notes": body.notes},
                    "authorization": {"signed": body.authorization_signed, "marketing_authorized": body.marketing_authorized,
                                      "expiry": body.authorization_expiry}}, None
    if ok and p["status"] == "verification_pending":
        upd["status"] = "verified"
    elif not ok and p["status"] != "verification_pending":  # a listing that fails its check comes off the website
        upd["status"] = "verification_pending"
        history = {"by": user["name"], "action": "unpublished (verification rejected)", "notes": body.notes}
    new = await P.save(p, upd, history)
    await audit(user, "property_verification", "properties", pid, {"result": result})
    return {**view_for(user, new), "verification_result": result}


@router.post("/properties/{pid}/renew-authorisation")
async def renew_authorisation(pid: str, body: RenewIn, user=Depends(require("properties", "a"))):
    """The owner extended the authorisation; nothing else about the check changes."""
    p = await get_scoped("properties", "properties", user, pid)
    if body.expiry < today_str():
        raise HTTPException(422, "Choose a date from today onwards")
    if (p.get("verification") or {}).get("status") != "verified":
        raise HTTPException(422, "Verify the property first")
    auth = {**(p.get("authorization") or {}), "expiry": body.expiry}
    await db.verifications.insert_one({"id": new_id(), "property_id": pid, "result": "authorisation renewed", "authorization_expiry": body.expiry,
                                       "notes": body.notes, "by": user["id"], "by_name": user["name"], "at": now_iso()})
    new = await P.save(p, {"authorization": auth})
    await audit(user, "authorisation_renewed", "properties", pid, {"until": body.expiry})
    return view_for(user, new)


class FeaturedIn(BaseModel):
    featured: bool


@router.patch("/properties/{pid}/featured")
async def featured(pid: str, body: FeaturedIn, user=Depends(require("cms", "w"))):
    r = await db.properties.update_one({"id": pid}, {"$set": {"featured": body.featured}})
    if not r.matched_count:
        raise HTTPException(404, "Record not found")
    catalogue.changed()
    await audit(user, "property_featured", "properties", pid, {"featured": body.featured})
    return {"ok": True}


assert set(Category.__args__) == set(CATEGORIES)
