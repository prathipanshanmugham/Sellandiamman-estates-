"""Website forms: enquiries, visit requests, owners' submissions, stay requests."""
import os
import re
from typing import List, Optional

import httpx
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.config import logger
from app.core.db import db
from app.core.files import IMAGE_TYPES, save_upload
from app.core.ids import new_id, next_code
from app.core.notify import notify, notify_roles
from app.core.security import client_ip, rate_limit
from app.core.text import DATE, normalize_phone
from app.documents.pdf import inr
from app.domain.listings import CATEGORIES, base_filter, geo_fields
from app.services.customers import link_customer
from app.services.leads import add_activity, create_lead
from app.services.places import branch_for_place, ensure_place
from app.services.stays import BookingIn, blocked_by, make_booking, quote_stay

router = APIRouter()
TURNSTILE_SECRET = os.environ.get("TURNSTILE_SECRET", "")


async def verify_human(request: Request, token: Optional[str]):
    """Optional Cloudflare Turnstile check (set TURNSTILE_SECRET + TURNSTILE_SITE_KEY). Honeypot + rate limits always apply."""
    if not TURNSTILE_SECRET:
        return
    if not token:
        raise HTTPException(422, "Please complete the 'I am human' check")
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.post("https://challenges.cloudflare.com/turnstile/v0/siteverify",
                             data={"secret": TURNSTILE_SECRET, "response": token, "remoteip": client_ip(request)})
            ok = r.json().get("success")
    except Exception:
        logger.exception("Turnstile verification failed; allowing request")
        return
    if not ok:
        raise HTTPException(422, "The 'I am human' check failed. Please try again.")


class EnquiryIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(min_length=10, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    message: Optional[str] = Field("", max_length=2000)
    listing_id: Optional[str] = Field(None, max_length=30)
    interest: str = Field("buy", pattern=r"^(buy|rent|lease|short_stay|sell|management|commercial|other)$")
    kind: str = Field("enquiry", pattern=r"^(enquiry|callback|management|visit|requirement)$")
    preferred_contact: str = Field("phone", pattern=r"^(phone|whatsapp|email)$")
    preferred_time: Optional[str] = Field(None, max_length=60)
    preferred_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    preferred_slot: Optional[str] = Field(None, pattern=r"^(morning|afternoon|evening)$")
    budget_max: Optional[float] = Field(None, ge=0, le=1e11)
    preferred_locations: Optional[str] = Field(None, max_length=200)
    category: Optional[str] = Field(None, max_length=120)
    consent: bool
    marketing_consent: bool = False
    website: Optional[str] = ""
    cf_token: Optional[str] = Field(None, max_length=4000)
    utm_source: Optional[str] = Field(None, max_length=60)
    utm_campaign: Optional[str] = Field(None, max_length=60)


SLOT_TIME = {"morning": "10:00", "afternoon": "14:00", "evening": "17:00"}


@router.post("/public/enquiry")
async def enquiry(body: EnquiryIn, request: Request):
    rate_limit(request, "public_form", 8, 600)
    if body.website:
        return {"ok": True, "reference": "received"}
    if not body.consent:
        raise HTTPException(422, "Please accept the privacy policy to continue")
    await verify_human(request, body.cf_token)
    phone = normalize_phone(body.phone)
    prop = None
    if body.listing_id:
        prop = await db.properties.find_one({**base_filter(), "listing_id": body.listing_id}, {"_id": 0})
    if body.kind == "visit":
        if not prop:
            raise HTTPException(422, "Choose a listing to visit")
        if not body.preferred_date:
            raise HTTPException(422, "Choose a preferred date for the visit")
        if body.preferred_date < today_ist().isoformat():
            raise HTTPException(422, "Choose a date from today onwards")
    camp = None
    if body.utm_campaign:
        camp = await db.campaigns.find_one({"code": body.utm_campaign}, {"_id": 0, "id": 1})
    note = f"[{body.kind}] {body.message}" if body.message else f"Website {body.kind}"
    if body.preferred_time:
        note += f" | Preferred time: {body.preferred_time}"
    if body.kind == "visit":
        note += f" | Visit requested for {body.preferred_date} ({body.preferred_slot or 'any time'})"
    if body.kind == "requirement":
        bits = [b for b in (body.category, body.preferred_locations,
                            f"budget up to {inr(body.budget_max)}" if body.budget_max else None) if b]
        if bits:
            note += " | " + ", ".join(bits)
    lead, dup = await create_lead({
        "name": body.name.strip(), "phone": phone, "email": body.email, "source": "website",
        "interest": body.interest, "customer_type": {"sell": "seller", "management": "landlord"}.get(body.interest, "buyer"),
        "property_id": prop["id"] if prop else None, "branch_id": prop.get("branch_id") if prop else None,
        "assigned_to": prop.get("assigned_agent") if prop else None,
        "requirements": " ".join(x for x in (body.category, body.message) if x) or None,
        "budget_max": body.budget_max, "preferred_locations": body.preferred_locations,
        "preferred_contact": body.preferred_contact, "marketing_consent": body.marketing_consent,
        "utm_source": body.utm_source, "campaign_id": camp["id"] if camp else None,
    }, None, note)
    if dup and (body.budget_max or body.preferred_locations):
        upd = {k: v for k, v in (("budget_max", body.budget_max), ("preferred_locations", body.preferred_locations)) if v}
        await db.leads.update_one({"id": lead["id"]}, {"$set": upd})
    if body.kind == "visit":
        when = f"{body.preferred_date}T{SLOT_TIME.get(body.preferred_slot or '', '11:00')}"
        v = {"id": new_id(), "lead_id": lead["id"], "lead_name": lead["name"], "property_id": prop["id"],
             "property_title": prop["title"], "property_code": prop["code"], "scheduled_at": when,
             "preferred_slot": body.preferred_slot, "status": "requested", "notes": body.message,
             "agent_id": prop.get("assigned_agent") or lead.get("assigned_to"), "source": "website",
             "branch_id": lead.get("branch_id"), "created_at": now_iso()}
        await db.site_visits.insert_one(dict(v))
        await add_activity(lead["id"], "site_visit", f"Visit requested on the website for {when} at {prop['code']}")
        if v["agent_id"]:
            await notify([v["agent_id"]], f"Visit request: {lead['name']}", f"{prop['title']} · {when}",
                         f"/erp/leads/{lead['id']}", dedupe=f"vreq:{v['id']}")
    title = {"visit": "Site visit request", "requirement": "New requirement"}.get(body.kind, f"New website {body.kind}")
    await notify_roles(["super_admin", "director", "branch_manager"], f"{title}: {body.name}",
                       note[:200], f"/erp/leads/{lead['id']}", dedupe=f"enq:{lead['id']}:{now_iso()[:16]}",
                       branch_id=lead.get("branch_id"))
    return {"ok": True, "reference": lead["code"]}


@router.post("/public/owner-submission")
async def owner_submission(
        request: Request, name: str = Form(..., min_length=2, max_length=100), phone: str = Form(...),
        email: Optional[str] = Form(None), preferred_contact: str = Form("phone"),
        city: str = Form(..., max_length=60), locality: str = Form(..., max_length=100),
        pincode: Optional[str] = Form(None), address: Optional[str] = Form(None, max_length=500),
        category: str = Form(...), transaction: str = Form(...), price: Optional[float] = Form(None),
        description: Optional[str] = Form(None, max_length=3000), services: Optional[str] = Form(None),
        declaration: bool = Form(...), website: Optional[str] = Form(""), cf_token: Optional[str] = Form(None),
        lat: Optional[float] = Form(None), lng: Optional[float] = Form(None), accuracy_m: Optional[float] = Form(None),
        location_source: Optional[str] = Form(None, max_length=20),
        photos: List[UploadFile] = File(default=[])):
    rate_limit(request, "owner_form", 4, 900)
    if website:
        return {"ok": True, "reference": "received"}
    await verify_human(request, cf_token)
    if not declaration:
        raise HTTPException(422, "You must confirm you are the owner or authorised representative")
    if transaction not in ("sale", "rent", "lease", "short_stay"):
        raise HTTPException(422, "Invalid intention")
    if category not in CATEGORIES:
        raise HTTPException(422, "Invalid property category")
    if pincode and not re.fullmatch(r"\d{6}", pincode):
        raise HTTPException(422, "PIN code must be 6 digits")
    if len(photos) > 6:
        raise HTTPException(422, "Up to 6 photos allowed")
    phone_n = normalize_phone(phone)
    city, locality = city.strip(), locality.strip()
    geo = geo_fields({"lat": lat, "lng": lng, "accuracy_m": accuracy_m,
                      "source": "owner_gps" if location_source == "gps" else "owner_pin", "captured_by": f"Owner ({name.strip()[:60]})"},
                     "approximate") if lat is not None and lng is not None else {}
    saved = [await save_upload(p, IMAGE_TYPES, 5 * 1024 * 1024) for p in photos if p.filename]
    owner = await db.owners.find_one({"phone": phone_n}, {"_id": 0})
    owner_match = bool(owner)
    if not owner:
        owner = {"id": new_id(), "code": await next_code("owner", "SE-O-"), "name": name.strip(), "phone": phone_n,
                 "email": email, "preferred_contact": preferred_contact, "kind": "individual", "is_nri": False,
                 "source": "owner_submission", "created_at": now_iso(), "deleted": False}
        await db.owners.insert_one(dict(owner))
    await link_customer("owners", owner["id"], {"name": owner["name"], "phone": phone_n, "email": email,
                                                "types": ["owner", "landlord"], "source": "website", "city": city})
    branch_id = await branch_for_place(city, locality)
    # an owner's new locality is added for staff to review before it shows on the website
    if await db.locations.find_one({"kind": "city", "name": {"$regex": f"^{re.escape(city)}$", "$options": "i"}}):
        await ensure_place(city, locality, pincode, (geo.get("geo") or {}).get("lat"), (geo.get("geo") or {}).get("lng"),
                           branch_id, "owner_submission", active=False)
    pid = new_id()
    prop = {"id": pid, "code": await next_code("property", "SE-P-"), "title": f"{category.title()} in {locality}",
            "category": category, "transaction": transaction, "ownership_type": "third_party", "owner_id": owner["id"],
            "city": city, "locality": locality, "pincode": pincode, "internal_address": address, "price": price,
            "price_unit": "total" if transaction == "sale" else "per_month", "description_public": "",
            "owner_description": description, "requested_services": services, "status": "verification_pending",
            "source": "owner_submission", "images": [], "amenities": [], "verification": {"status": "pending"},
            "owner_match_unverified": owner_match, "submitted_name": name.strip(), "branch_id": branch_id,
            "authorization": {}, "publication_history": [], "created_at": now_iso(), "updated_at": now_iso(),
            "deleted": False, "featured": False, "location_public": "approximate", **geo}
    await db.properties.insert_one(dict(prop))
    for s in saved:
        await db.documents.insert_one({"id": new_id(), **s, "entity_type": "property", "entity_id": pid,
                                       "doc_type": "photo", "version": 1, "is_latest": True, "public_approved": False,
                                       "uploaded_by": None, "created_at": now_iso()})
    lead, _ = await create_lead({"name": name.strip(), "phone": phone_n, "email": email, "source": "website",
                                 "interest": "sell" if transaction == "sale" else "management",
                                 "customer_type": "seller" if transaction == "sale" else "landlord", "branch_id": branch_id,
                                 "property_id": pid, "requirements": description, "preferred_contact": preferred_contact},
                                None, f"Owner submitted property {prop['code']} for review")
    await audit(None, "owner_submission", "properties", pid, {"photos": len(saved), "location": bool(geo)})
    await notify_roles(["super_admin", "director", "branch_manager"], f"Property submitted for verification: {prop['code']}",
                       f"{name} - {locality}, {city}", f"/erp/properties/{pid}", dedupe=f"sub:{pid}", branch_id=branch_id)
    return {"ok": True, "reference": prop["code"]}


class StayRequestIn(BaseModel):
    listing_id: str = Field(max_length=30)
    check_in: str = Field(pattern=DATE)
    check_out: str = Field(pattern=DATE)
    guests: int = Field(1, ge=1, le=50)
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(min_length=10, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    message: Optional[str] = Field(None, max_length=1000)
    consent: bool
    marketing_consent: bool = False
    website: Optional[str] = ""
    cf_token: Optional[str] = Field(None, max_length=4000)


@router.post("/public/stay-request")
async def stay_request(body: StayRequestIn, request: Request):
    """A website guest asks for dates. The dates are checked now; staff confirm by phone/WhatsApp and take payment."""
    rate_limit(request, "public_form", 8, 600)
    if body.website:
        return {"ok": True, "reference": "received"}
    if not body.consent:
        raise HTTPException(422, "Please accept the privacy policy to continue")
    await verify_human(request, body.cf_token)
    p = await db.properties.find_one({"listing_id": body.listing_id, "transaction": "short_stay",
                                      "status": {"$in": ["published", "under_offer"]}, "deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Listing not found")
    if body.check_in < today_ist().isoformat():
        raise HTTPException(422, "Choose dates from today onwards")
    if p.get("max_guests") and body.guests > p["max_guests"]:
        raise HTTPException(422, f"This home takes up to {p['max_guests']} guests")
    phone = normalize_phone(body.phone)
    if await blocked_by(p["id"], body.check_in, body.check_out) or await db.bookings.find_one(
            {"property_id": p["id"], "status": {"$in": ["confirmed", "checked_in", "conflict"]}, "check_in": {"$lt": body.check_out},
             "check_out": {"$gt": body.check_in}}):
        raise HTTPException(409, "Those dates are already taken. Please choose other dates.")
    q = await quote_stay(p, body.check_in, body.check_out, body.guests, "website")
    lead, _ = await create_lead({"name": body.name.strip(), "phone": phone, "email": body.email, "source": "website",
                                 "interest": "short_stay", "customer_type": "buyer", "property_id": p["id"],
                                 "branch_id": p.get("branch_id"), "assigned_to": p.get("assigned_manager"),
                                 "requirements": f"Stay {body.check_in} to {body.check_out}, {body.guests} guests. {body.message or ''}".strip(),
                                 "marketing_consent": body.marketing_consent, "preferred_contact": "whatsapp"},
                                None, f"Stay request on the website: {body.check_in} to {body.check_out} ({q['nights']} nights)")
    bk = await make_booking(BookingIn(property_id=p["id"], guest_name=body.name.strip(), guest_phone=phone, guest_email=body.email,
                                      guests=body.guests, check_in=body.check_in, check_out=body.check_out, nightly_rate=q["avg_rate"],
                                      cleaning_fee=q["cleaning_fee"], platform="website", platform_fee=0, notes=body.message),
                            None, "requested", "website", {"lead_id": lead["id"], "quote_total": q["total"]})
    await notify_roles(["shortstay_ops", "branch_manager"], f"Stay request: {p['title']}",
                       f"{body.name} · {body.check_in} to {body.check_out} · {body.guests} guests · about ₹{q['total']:,.0f}",
                       "/erp/short-stay", dedupe=f"stayreq:{bk['id']}", branch_id=p.get("branch_id"))
    return {"ok": True, "reference": bk["code"], "nights": q["nights"], "estimate": q["total"]}
