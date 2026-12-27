"""Short stays on the website: free dates, prices for chosen dates, and the calendar links platforms read."""
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.clock import now_iso, say_days, today_ist, today_str
from app.core.db import db
from app.core.notify import notify_roles
from app.core.security import rate_limit
from app.core.text import DATE, Day, normalize_phone
from app.domain import ical
from app.domain.listings import is_public
from app.domain.money import r2, rupees
from app.domain.stays import LIVE, MAX_NIGHTS, pricing_of
from app.services.human import verify_human
from app.services.leads import create_lead
from app.services.stays import BookingIn, blocked_by, make_booking, quote_stay

router = APIRouter()

TAKEN = ["confirmed", "checked_in", "conflict"]
DAYS_AHEAD = 365  # how far ahead a guest can ask for dates on the website


@router.get("/public/ical/{token}.ics")
async def export_ics(token: str):
    c = await db.stay_channels.find_one({"export_token": token, "active": {"$ne": False}}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Calendar not found")
    since = (today_ist() - timedelta(days=30)).isoformat()
    # everything except what this platform already knows about (it came from it)
    others = {"property_id": c["property_id"], "channel_id": {"$ne": c["id"]}}
    events = [{"uid": b["id"], "start": b["check_in"], "end": b["check_out"], "summary": "Reserved"}
              async for b in db.bookings.find({**others, "status": {"$in": [*LIVE, "conflict"]}, "check_out": {"$gte": since}},
                                              {"_id": 0, "id": 1, "check_in": 1, "check_out": 1})]
    events += [{"uid": k["id"], "start": k["start"], "end": k["end"], "summary": "Not available"}
               async for k in db.stay_blocks.find({**others, "end": {"$gte": since}}, {"_id": 0, "id": 1, "start": 1, "end": 1})]
    await db.stay_channels.update_one({"id": c["id"]}, {"$set": {"last_export_at": now_iso()}})
    return Response(ical.build(f"{c.get('property_title') or 'Property'} · Sellandiamman Estates", events),
                    media_type="text/calendar; charset=utf-8", headers={"Cache-Control": "no-store"})


async def _home(listing_id):
    p = await db.properties.find_one({**is_public(), "listing_id": listing_id, "transaction": "short_stay"}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Listing not found")
    return p


async def _is_taken(pid, check_in, check_out):
    return bool(await blocked_by(pid, check_in, check_out) or await db.bookings.find_one(
        {"property_id": pid, "status": {"$in": TAKEN}, "check_in": {"$lt": check_out}, "check_out": {"$gt": check_in}}, {"_id": 0, "id": 1}))


@router.get("/public/properties/{listing_id}/availability")
async def availability(listing_id: str):
    p = await _home(listing_id)
    today, last = today_str(), (today_ist() + timedelta(days=DAYS_AHEAD)).isoformat()
    taken = [{"start": b["check_in"], "end": b["check_out"]}
             async for b in db.bookings.find({"property_id": p["id"], "status": {"$in": TAKEN}, "check_out": {"$gt": today}, "check_in": {"$lt": last}},
                                             {"_id": 0, "check_in": 1, "check_out": 1})]
    taken += [{"start": k["start"], "end": k["end"]}
              async for k in db.stay_blocks.find({"property_id": p["id"], "end": {"$gt": today}, "start": {"$lt": last}}, {"_id": 0, "start": 1, "end": 1})]
    pr = pricing_of(p)
    return {"taken": sorted(taken, key=lambda x: x["start"]), "min_nights": pr["min_nights"], "base_rate": pr["base_rate"],
            "weekend_rate": pr.get("weekend_rate"), "cleaning_fee": pr["cleaning_fee"], "max_guests": p.get("max_guests"),
            "today": today, "last_day": last}


def _check_dates(p, check_in, check_out, guests):
    try:
        a, b = date.fromisoformat(check_in), date.fromisoformat(check_out)
    except ValueError:
        raise HTTPException(422, "Choose your dates again")
    if a < today_ist():
        raise HTTPException(422, "Choose dates from today onwards")
    if b <= a:
        raise HTTPException(422, "Check-out must be after check-in")
    if (b - a).days > min(90, MAX_NIGHTS) or b > today_ist() + timedelta(days=DAYS_AHEAD):
        raise HTTPException(422, "For stays longer than 90 nights or more than a year ahead, please call us")
    if p.get("max_guests") and guests > p["max_guests"]:
        raise HTTPException(422, f"This home takes up to {p['max_guests']} guests")


@router.get("/public/properties/{listing_id}/quote")
async def quote(listing_id: str, check_in: Day, check_out: Day, guests: int = 1, request: Request = None):
    """The price for these dates, exactly as the request will be priced."""
    rate_limit(request, "stay_quote", 60, 60)
    p = await _home(listing_id)
    _check_dates(p, check_in, check_out, max(1, guests))
    q = await quote_stay(p, check_in, check_out, max(1, guests), "website")
    return {"available": not await _is_taken(p["id"], check_in, check_out),
            **{k: q[k] for k in ("nights", "room", "discount", "discount_pct", "extra_guests", "cleaning_fee", "total")}}


class StayRequestIn(BaseModel):
    listing_id: str = Field(max_length=40)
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
    p, phone = await _home(body.listing_id), normalize_phone(body.phone)
    _check_dates(p, body.check_in, body.check_out, body.guests)
    if await _is_taken(p["id"], body.check_in, body.check_out):
        raise HTTPException(409, "Those dates are already taken. Please choose other dates.")
    q, name = await quote_stay(p, body.check_in, body.check_out, body.guests, "website"), body.name.strip()
    again = await db.bookings.find_one({"property_id": p["id"], "guest_phone": phone, "status": "requested", "check_in": body.check_in,
                                        "check_out": body.check_out}, {"_id": 0, "code": 1})
    if again:  # the button pressed twice
        return {"ok": True, "reference": again["code"], "nights": q["nights"], "estimate": q["total"]}
    lead, _ = await create_lead({"name": name, "phone": phone, "email": body.email, "source": "website", "interest": "short_stay", "customer_type": "guest",
                                 "property_id": p["id"], "branch_id": p.get("branch_id"), "assigned_to": p.get("assigned_manager"),
                                 "requirements": f"Stay {say_days(body.check_in, body.check_out)}, {body.guests} guests. {body.message or ''}".strip(),
                                 "marketing_consent": body.marketing_consent, "preferred_contact": "whatsapp"},
                                None, f"Stay request on the website: {say_days(body.check_in, body.check_out)} ({q['nights']} nights)")
    bk = await make_booking(BookingIn(property_id=p["id"], guest_name=name, guest_phone=phone, guest_email=body.email, guests=body.guests,
                                      check_in=body.check_in, check_out=body.check_out, nightly_rate=q["avg_rate"],
                                      room_total=r2(q["room"] - q["discount"] + q["extra_guests"]), cleaning_fee=q["cleaning_fee"], platform="website",
                                      platform_fee=0, notes=body.message),
                            None, "requested", "website", {"lead_id": lead["id"], "quote_total": q["total"]})
    await notify_roles(["shortstay_ops", "branch_manager"], f"Stay request: {p['title']}",
                       f"{name} · {say_days(body.check_in, body.check_out)} · {body.guests} guests · about {rupees(q['total'])}",
                       f"/erp/short-stay?booking={bk['id']}", dedupe=f"stayreq:{bk['id']}", branch_id=p.get("branch_id"))
    return {"ok": True, "reference": bk["code"], "nights": q["nights"], "estimate": q["total"]}
