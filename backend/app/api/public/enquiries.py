"""Website forms: enquiries, visit requests and owners' submissions."""
import re
from datetime import timedelta
from typing import List, Literal, Optional

import jwt
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from app.core.audit import audit
from app.core.clock import ist_now_str, now, now_iso, say_time, today_str
from app.core.config import JWT_ALG, JWT_SECRET
from app.core.db import db
from app.core.files import IMAGE_TYPES, save_upload
from app.core.ids import new_id, next_code
from app.core.notify import notify, notify_roles
from app.core.once import only_once
from app.core.security import rate_limit
from app.core.text import DATE, normalize_phone
from app.domain.leads import FROM_LISTING
from app.domain.listings import CATEGORIES, TRANSACTIONS, USUAL_UNIT, comparable, geo_fields
from app.domain.money import rupees
from app.services import catalogue
from app.services.customers import link_customer
from app.services.human import verify_human
from app.services.leads import add_activity, create_lead, tell_team
from app.services.places import all_places, branch_for_place, ensure_place, place_names

router = APIRouter()

SLOT_TIME = {"morning": "10:00", "afternoon": "14:00", "evening": "17:00"}
SLOT_ENDS = {"morning": "12:30", "afternoon": "16:30", "evening": "19:00"}
PHOTO_MAX = 12 * 1024 * 1024


class EnquiryIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(min_length=10, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    message: Optional[str] = Field("", max_length=2000)
    listing_id: Optional[str] = Field(None, max_length=30)
    interest: Literal["buy", "rent", "lease", "short_stay", "sell", "management", "commercial", "other"] = "buy"
    kind: Literal["enquiry", "callback", "management", "visit", "requirement"] = "enquiry"
    preferred_contact: Literal["phone", "whatsapp", "email"] = "phone"
    preferred_time: Optional[str] = Field(None, max_length=60)
    preferred_date: Optional[str] = Field(None, pattern=DATE)
    preferred_slot: Optional[Literal["morning", "afternoon", "evening"]] = None
    budget_max: Optional[float] = Field(None, ge=0, le=1e11)
    preferred_locations: Optional[str] = Field(None, max_length=200)
    category: Optional[str] = Field(None, max_length=120)
    consent: bool
    marketing_consent: bool = False
    website: Optional[str] = ""
    cf_token: Optional[str] = Field(None, max_length=4000)
    utm_source: Optional[str] = Field(None, max_length=60)
    utm_campaign: Optional[str] = Field(None, max_length=60)


def _note(body):
    """The enquiry in one line, for its history and the message to staff."""
    bits = [f"[{body.kind}] {body.message}" if body.message else f"Website {body.kind}"]
    if body.preferred_time:
        bits.append(f"Preferred time: {body.preferred_time}")
    if body.kind == "visit":
        bits.append(f"Visit requested for {body.preferred_date} ({body.preferred_slot or 'any time'})")
    if body.kind == "requirement":
        bits.append(", ".join(b for b in (body.category, body.preferred_locations, f"budget up to {rupees(body.budget_max)}" if body.budget_max else None) if b))
    return " | ".join(b for b in bits if b)


def _check_visit(body, prop):
    if not prop:
        raise HTTPException(422, "Choose a listing to visit")
    if not body.preferred_date:
        raise HTTPException(422, "Choose a preferred date for the visit")
    if body.preferred_date < today_str():
        raise HTTPException(422, "Choose a date from today onwards")
    if f"{body.preferred_date}T{SLOT_ENDS.get(body.preferred_slot, '17:00')}" < ist_now_str():
        raise HTTPException(422, "That time has passed today. Please choose another time or day.")


async def _ask_visit(body, lead, prop):
    when = f"{body.preferred_date}T{SLOT_TIME.get(body.preferred_slot, '11:00')}"
    same = {"lead_id": lead["id"], "property_id": prop["id"], "status": "requested", "scheduled_at": when}
    if await db.site_visits.find_one(same, {"_id": 0, "id": 1}):
        return
    v = {"id": new_id(), **same, "lead_name": lead["name"], "lead_phone": lead.get("phone"), "customer_id": lead.get("customer_id"),
         "property_title": prop["title"], "property_code": prop["code"], "preferred_slot": body.preferred_slot, "notes": body.message,
         "agent_id": prop.get("assigned_agent") or lead.get("assigned_to"), "source": "website", "branch_id": lead.get("branch_id"), "created_at": now_iso()}
    await db.site_visits.insert_one(dict(v))
    await add_activity(lead["id"], "site_visit", f"Visit to {prop['code']} asked for on the website: {say_time(when)}")
    if v["agent_id"]:
        await notify([v["agent_id"]], f"Visit request: {lead['name']}", f"{prop['title']} · {say_time(when)}",
                     f"/erp/leads/{lead['id']}", dedupe=f"vreq:{v['id']}")


@router.post("/public/enquiry")
async def enquiry(body: EnquiryIn, request: Request):
    rate_limit(request, "public_form", 8, 600)
    if body.website:
        return {"ok": True, "reference": "received"}
    if not body.consent:
        raise HTTPException(422, "Please accept the privacy policy to continue")
    await verify_human(request, body.cf_token)
    phone, prop = normalize_phone(body.phone), None
    if body.listing_id and await catalogue.listing(body.listing_id):
        prop = await db.properties.find_one({"listing_id": body.listing_id}, {"_id": 0})
    if body.kind == "visit":
        _check_visit(body, prop)
    camp = await db.campaigns.find_one({"code": body.utm_campaign}, {"_id": 0, "id": 1}) if body.utm_campaign else None
    # what someone wants from a listing is what the listing offers, whatever the form was set to
    interest, kind = FROM_LISTING[prop["transaction"]] if prop else (body.interest, None)
    note = _note(body)
    lead, again = await create_lead({
        "name": body.name.strip(), "phone": phone, "email": body.email, "source": "website", "interest": interest, "customer_type": kind,
        "property_id": prop["id"] if prop else None, "branch_id": prop.get("branch_id") if prop else None,
        "assigned_to": prop.get("assigned_agent") if prop else None,
        "requirements": " ".join(x for x in (body.category, body.message) if x) or None,
        "budget_max": body.budget_max, "preferred_locations": body.preferred_locations,
        "preferred_contact": body.preferred_contact, "marketing_consent": body.marketing_consent,
        "utm_source": body.utm_source, "campaign_id": camp["id"] if camp else None,
    }, None, note)
    if body.kind == "visit":
        await _ask_visit(body, lead, prop)
    if not again:
        title = {"visit": "Site visit request", "requirement": "New requirement"}.get(body.kind, f"New website {body.kind}")
        await tell_team(lead, f"{title}: {body.name}", note[:200], f"enq:{lead['id']}")
    return {"ok": True, "reference": lead["code"]}


# ---------------- Owners offering a property ----------------
def _photo_token(pid):
    return jwt.encode({"pid": pid, "typ": "submission", "exp": now() + timedelta(hours=2)}, JWT_SECRET, algorithm=JWT_ALG)


async def _keep_photo(pid, saved):
    await db.documents.insert_one({"id": new_id(), **saved, "entity_type": "property", "entity_id": pid, "doc_type": "photo", "version": 1,
                                   "is_latest": True, "public_approved": False, "uploaded_by": None, "uploaded_by_name": "Owner (website)",
                                   "created_at": now_iso()})


async def _submitted_owner(name, phone, email, preferred_contact, city):
    """(owner to link, owner who may be the same person). A number we know is only a hint: staff confirm it first, so
    nobody can hang a property on someone else's account by typing their number."""
    known = await db.owners.find_one({"phone": phone, "deleted": {"$ne": True}}, {"_id": 0, "id": 1})
    if known:
        return None, known["id"]
    o = {"id": new_id(), "code": await next_code("owner", "SE-O-"), "name": name, "phone": phone, "email": email, "preferred_contact": preferred_contact,
         "kind": "individual", "is_nri": False, "source": "owner_submission", "created_at": now_iso(), "deleted": False}
    await db.owners.insert_one(dict(o))
    await link_customer("owners", o["id"], {"name": name, "phone": phone, "email": email, "types": ["owner", "landlord"], "source": "website", "city": city})
    return o["id"], None


@router.post("/public/owner-submission")
async def owner_submission(
        request: Request, name: str = Form(..., min_length=2, max_length=100), phone: str = Form(..., max_length=20),
        email: Optional[str] = Form(None, max_length=120), preferred_contact: str = Form("phone", max_length=20),
        city: str = Form(..., min_length=2, max_length=60), locality: str = Form(..., min_length=2, max_length=100),
        pincode: Optional[str] = Form(None), address: Optional[str] = Form(None, max_length=500),
        category: str = Form(...), transaction: str = Form(...), price: Optional[float] = Form(None, ge=0),
        description: Optional[str] = Form(None, max_length=3000), services: Optional[str] = Form(None, max_length=500),
        declaration: bool = Form(...), website: Optional[str] = Form(""), cf_token: Optional[str] = Form(None),
        lat: Optional[float] = Form(None), lng: Optional[float] = Form(None), accuracy_m: Optional[float] = Form(None),
        location_source: Optional[str] = Form(None, max_length=20), submission_key: Optional[str] = Form(None, max_length=60),
        photos: List[UploadFile] = File(default=[])):
    """The details are saved first; the website then sends the photos one at a time (see below), so one that fails can
    be tried again without sending the form twice."""
    rate_limit(request, "owner_form", 4, 900)
    if website:
        return {"ok": True, "reference": "received"}
    await verify_human(request, cf_token)
    if not declaration:
        raise HTTPException(422, "Please confirm that you are the owner, or may act for the owner")
    if transaction not in TRANSACTIONS:
        raise HTTPException(422, "Choose what you want to do with the property")
    if category not in CATEGORIES:
        raise HTTPException(422, "Choose the kind of property")
    if pincode and not re.fullmatch(r"\d{6}", pincode):
        raise HTTPException(422, "The PIN code has 6 digits")
    if len(photos) > 6:
        raise HTTPException(422, "Up to 6 photos, please")
    phone, name = normalize_phone(phone), name.strip()
    if submission_key:
        done = await db.properties.find_one({"submission_key": submission_key}, {"_id": 0, "id": 1, "code": 1})
        if done:  # the same form sent again after a dropped connection
            return {"ok": True, "reference": done["code"], "photo_token": _photo_token(done["id"])}
    saved = [await save_upload(f, IMAGE_TYPES, PHOTO_MAX) for f in photos if f.filename]  # checked before anything is stored
    city, locality = await place_names(city, locality)
    async with only_once(f"submission:{submission_key or new_id()}"):
        branch_id = await branch_for_place(city, locality)
        # an owner's new locality is added for staff to review before it shows on the website
        if any(r["kind"] == "city" and r["name"].lower() == city.lower() for r in await all_places()):
            await ensure_place(city, locality, pincode, branch_id, "owner_submission", active=False)
        owner_id, match = await _submitted_owner(name, phone, email, preferred_contact, city)
        pid = new_id()
        prop = {"id": pid, "code": await next_code("property", "SE-P-"), "title": f"{category.replace('_', ' ').title()} in {locality}",
                "category": category, "transaction": transaction, "ownership_type": "third_party", "owner_id": owner_id,
                "city": city, "locality": locality, "pincode": pincode, "internal_address": address, "price": price or None,
                "price_unit": USUAL_UNIT[transaction], "area_unit": "sq.ft", "price_on_request": False, "description_public": "",
                "owner_description": description, "requested_services": services, "status": "verification_pending",
                "source": "owner_submission", "images": [], "amenities": [], "verification": {"status": "pending"}, "service_type": "brokerage",
                "submitted_by": {"name": name, "phone": phone, "email": email, "preferred_contact": preferred_contact, "at": now_iso()},
                "owner_match": match, "owner_match_unverified": bool(match), "submitted_name": name, "submission_key": submission_key,
                "branch_id": branch_id, "authorization": {}, "publication_history": [], "created_at": now_iso(), "updated_at": now_iso(),
                "deleted": False, "featured": False, "listing_id": None}
        if transaction == "short_stay":
            prop["nightly_rate"] = price or None
        prop.update(comparable(prop))
        prop.update(geo_fields(pid, {"lat": lat, "lng": lng, "accuracy_m": accuracy_m, "source": "owner_gps" if location_source == "gps" else "owner_pin",
                                     "captured_by": f"Owner ({name[:60]})"} if lat is not None and lng is not None else None, "approximate"))
        await db.properties.insert_one(dict(prop))
    for s in saved:
        await _keep_photo(pid, s)
    await create_lead({"name": name, "phone": phone, "email": email, "source": "website", "interest": "sell" if transaction == "sale" else "management",
                       "customer_type": "seller" if transaction == "sale" else "landlord", "branch_id": branch_id,
                       "property_id": pid, "requirements": description, "preferred_contact": preferred_contact},
                      None, f"Owner submitted property {prop['code']} for review")
    await audit(None, "owner_submission", "properties", pid, {"photos": len(saved), "location": lat is not None})
    await notify_roles(["super_admin", "director", "branch_manager"], f"An owner sent in a property: {prop['code']}",
                       f"{name} - {locality}, {city}", f"/erp/properties/{pid}", dedupe=f"sub:{pid}", branch_id=branch_id)
    return {"ok": True, "reference": prop["code"], "photo_token": _photo_token(pid)}


@router.post("/public/owner-submission/photo")
async def submission_photo(request: Request, token: str = Form(...), file: UploadFile = File(...)):
    """One photo for a property that was just submitted."""
    rate_limit(request, "owner_photo", 30, 900)
    try:
        t = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.InvalidTokenError:
        t = {}
    if t.get("typ") != "submission":
        raise HTTPException(403, "The time for adding photos has passed. Please send them to us on WhatsApp.")
    if await db.documents.count_documents({"entity_type": "property", "entity_id": t["pid"], "doc_type": "photo"}) >= 12:
        raise HTTPException(422, "Up to 12 photos, please")
    await _keep_photo(t["pid"], await save_upload(file, IMAGE_TYPES, PHOTO_MAX))
    return {"ok": True}
