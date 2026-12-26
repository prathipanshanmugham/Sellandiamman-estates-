"""Short-stay availability and the calendar links platforms read."""
from datetime import timedelta

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.domain import ical
from app.domain.stays import LIVE, pricing_of

router = APIRouter()


@router.get("/public/ical/{token}.ics")
async def export_ics(token: str):
    c = await db.stay_channels.find_one({"export_token": token, "active": {"$ne": False}}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Calendar not found")
    since = (today_ist() - timedelta(days=30)).isoformat()
    events = []
    # every booking except the ones this platform already knows about (they came from it)
    for b in await db.bookings.find({"property_id": c["property_id"], "status": {"$in": LIVE + ["conflict"]},
                                     "check_out": {"$gte": since}, "channel_id": {"$ne": c["id"]}},
                                    {"_id": 0, "id": 1, "check_in": 1, "check_out": 1}).to_list(5000):
        events.append({"uid": b["id"], "start": b["check_in"], "end": b["check_out"], "summary": "Reserved"})
    for k in await db.stay_blocks.find({"property_id": c["property_id"], "end": {"$gte": since},
                                        "channel_id": {"$ne": c["id"]}}, {"_id": 0}).to_list(2000):
        events.append({"uid": k["id"], "start": k["start"], "end": k["end"], "summary": "Not available"})
    await db.stay_channels.update_one({"id": c["id"]}, {"$set": {"last_export_at": now_iso()}})
    return Response(ical.build(f"{c.get('property_title') or 'Property'} · Sellandiamman Estates", events),
                    media_type="text/calendar; charset=utf-8", headers={"Cache-Control": "no-store"})


@router.get("/public/properties/{listing_id}/availability")
async def availability(listing_id: str):
    p = await db.properties.find_one({"listing_id": listing_id, "transaction": "short_stay",
                                      "status": {"$in": ["published", "under_offer"]}, "deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Listing not found")
    t = today_ist()
    to = (t + timedelta(days=210)).isoformat()
    taken = []
    for b in await db.bookings.find({"property_id": p["id"], "status": {"$in": ["confirmed", "checked_in", "conflict"]},
                                     "check_out": {"$gt": t.isoformat()}, "check_in": {"$lt": to}},
                                    {"_id": 0, "check_in": 1, "check_out": 1}).to_list(2000):
        taken.append({"start": b["check_in"], "end": b["check_out"]})
    for k in await db.stay_blocks.find({"property_id": p["id"], "end": {"$gt": t.isoformat()}}, {"_id": 0}).to_list(2000):
        taken.append({"start": k["start"], "end": k["end"]})
    pr = pricing_of(p)
    return {"taken": sorted(taken, key=lambda x: x["start"]), "min_nights": pr["min_nights"], "base_rate": pr["base_rate"],
            "weekend_rate": pr.get("weekend_rate"), "cleaning_fee": pr["cleaning_fee"], "max_guests": p.get("max_guests"),
            "today": t.isoformat()}
