"""Short-stay homes, booking platforms, prices, blocked dates and performance."""
import secrets
from datetime import date, timedelta
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import reach, require, scope
from app.core.audit import audit
from app.core.clock import ist_day, now_iso, today_ist, today_str
from app.core.config import SITE_URL
from app.core.db import db
from app.core.ids import new_id
from app.core.text import DATE, Day, given, one_of
from app.domain.money import r2
from app.domain.stays import BOOK_AHEAD_DAYS, LIVE, PLATFORMS, each_night, pricing_of
from app.services.channels import platform_label, safe_url, sync_channel
from app.services.stays import quote_stay, taken_by

router = APIRouter()

HOMES = {"transaction": "short_stay", "deleted": {"$ne": True}}


async def _unit(user, pid):
    p = await db.properties.find_one({**HOMES, "id": pid, **reach(user, "shortstay")}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Short-stay property not found")
    return p


async def _channel(user, cid):
    c = await db.stay_channels.find_one({"id": cid, **reach(user, "shortstay")}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Channel not found")
    return c


def _dates(frm, to, longest=400):
    try:
        a, b = date.fromisoformat(frm), date.fromisoformat(to)
    except ValueError:
        raise HTTPException(422, "Use from/to dates as YYYY-MM-DD")
    if b < a:
        raise HTTPException(422, "The end date is before the start date")
    if (b - a).days > longest:
        raise HTTPException(422, f"Choose at most {longest} days")
    return a, b


# ---------------- Homes ----------------
@router.get("/short-stay/platforms")
async def platforms(user=Depends(require("shortstay", "r"))):
    return [{"key": k, "label": v[0], "commission_pct": v[1]} for k, v in PLATFORMS.items()]


@router.get("/short-stay/units")
async def units(user=Depends(require("shortstay", "r"))):
    """Every home with its platforms, how full the next 30 days are, who arrives next and what needs attention."""
    homes = await db.properties.find({**HOMES, **scope(user, "shortstay")}, {
        "_id": 0, "id": 1, "code": 1, "title": 1, "locality": 1, "city": 1, "branch_id": 1, "nightly_rate": 1, "price": 1, "max_guests": 1, "status": 1,
        "images": {"$slice": 1}, "stay_pricing": 1, "listing_id": 1, "mgmt_fee_pct": 1}).sort("title", 1).to_list(500)
    mine, frm = {"property_id": {"$in": [p["id"] for p in homes]}}, today_str()
    to = (today_ist() + timedelta(days=30)).isoformat()
    channels, attention, booked, arrivals = {}, {}, {}, {}
    async for c in db.stay_channels.find({**mine, "active": {"$ne": False}}, {"_id": 0, "export_token": 0, "last_sync_result": 0}):
        channels.setdefault(c["property_id"], []).append(c)
    async for b in db.bookings.find({**mine, "status": {"$in": [*LIVE, "conflict"]}, "check_out": {"$gt": frm}}, {
            "_id": 0, "property_id": 1, "code": 1, "check_in": 1, "check_out": 1, "guest_name": 1, "platform": 1, "status": 1}).sort("check_in", 1):
        pid = b.pop("property_id")
        if b["status"] == "conflict":
            attention.setdefault(pid, [0, 0])[1] += 1
            continue
        if b["check_in"] < to:
            booked[pid] = booked.get(pid, 0) + sum(1 for _ in each_night(max(b["check_in"], frm), min(b["check_out"], to)))
        if b["status"] == "confirmed" and b["check_in"] >= frm:
            arrivals.setdefault(pid, b)
    async for x in db.bookings.aggregate([{"$match": {**mine, "needs_details": True, "status": {"$nin": ["cancelled", "declined"]}}},
                                          {"$group": {"_id": "$property_id", "n": {"$sum": 1}}}]):
        attention.setdefault(x["_id"], [0, 0])[0] = x["n"]
    return [{**p, "pricing": pricing_of(p), "channels": channels.get(p["id"], []), "occupancy_30d": round(booked.get(p["id"], 0) / 30 * 100),
             "next_booking": arrivals.get(p["id"]), "needs_details": attention.get(p["id"], (0, 0))[0], "conflicts": attention.get(p["id"], (0, 0))[1]}
            for p in homes]


# ---------------- Platforms ----------------
class ChannelIn(BaseModel):
    property_id: str
    platform: str = Field(pattern=one_of(*PLATFORMS))
    listing_url: Optional[str] = Field(None, max_length=500)
    ical_import_url: Optional[str] = Field(None, max_length=1000)
    commission_pct: Optional[float] = Field(None, ge=0, le=60)
    active: bool = True


class ChannelPatch(BaseModel):
    listing_url: Optional[str] = Field(None, max_length=500)
    ical_import_url: Optional[str] = Field(None, max_length=1000)
    commission_pct: Optional[float] = Field(None, ge=0, le=60)
    active: Optional[bool] = None


@router.get("/short-stay/channels")
async def list_channels(property_id: Optional[str] = None, user=Depends(require("shortstay", "r"))):
    rows = await db.stay_channels.find({**scope(user, "shortstay"), **given(property_id=property_id)}, {"_id": 0}).sort("created_at", 1).to_list(1000)
    return [{**c, "label": platform_label(c["platform"]), "export_url": f"{SITE_URL or ''}/api/public/ical/{c['export_token']}.ics" if c.get("export_token") else None}
            for c in rows]


@router.post("/short-stay/channels")
async def add_channel(body: ChannelIn, user=Depends(require("shortstay", "w"))):
    p = await _unit(user, body.property_id)
    if body.platform not in PLATFORMS:
        raise HTTPException(422, "Choose the platform")
    if await db.stay_channels.find_one({"property_id": p["id"], "platform": body.platform}):
        raise HTTPException(409, f"{platform_label(body.platform)} is already set up for this property")
    c = {"id": new_id(), **body.model_dump(), "ical_import_url": await safe_url(body.ical_import_url) if body.ical_import_url else None,
         "property_title": p["title"], "branch_id": p.get("branch_id"),
         "commission_pct": body.commission_pct if body.commission_pct is not None else PLATFORMS[body.platform][1],
         "export_token": secrets.token_urlsafe(24), "last_sync_at": None, "last_sync_status": None, "last_sync_error": None,
         "last_sync_events": 0, "created_at": now_iso(), "created_by": user["id"]}
    await db.stay_channels.insert_one(dict(c))
    await audit(user, "channel_added", "shortstay", c["id"], {"platform": body.platform, "property": p["code"]})
    return c


@router.patch("/short-stay/channels/{cid}")
async def edit_channel(cid: str, body: ChannelPatch, user=Depends(require("shortstay", "w"))):
    c, upd = await _channel(user, cid), body.model_dump(exclude_unset=True)
    if upd.get("ical_import_url"):
        upd["ical_import_url"] = await safe_url(upd["ical_import_url"])
    if upd.get("active", True) is None:
        del upd["active"]
    if upd:
        await db.stay_channels.update_one({"id": cid}, {"$set": upd})
        await audit(user, "channel_updated", "shortstay", cid, upd)
    return {**c, **upd}


@router.post("/short-stay/channels/{cid}/rotate-link")
async def rotate(cid: str, user=Depends(require("shortstay", "w"))):
    await _channel(user, cid)
    token = secrets.token_urlsafe(24)
    await db.stay_channels.update_one({"id": cid}, {"$set": {"export_token": token, "last_export_at": None}})
    await audit(user, "channel_link_rotated", "shortstay", cid)
    return {"export_url": f"{SITE_URL}/api/public/ical/{token}.ics"}


@router.post("/short-stay/channels/{cid}/sync")
async def sync_now(cid: str, user=Depends(require("shortstay", "w"))):
    c = await _channel(user, cid)
    if not c.get("ical_import_url"):
        raise HTTPException(422, "Paste this platform's calendar (iCal) link first")
    res = await sync_channel(c)
    await audit(user, "channel_synced", "shortstay", cid, res)
    return res


class CalendarText(BaseModel):
    ics: Optional[str] = Field(None, max_length=3_000_000)
    text: Optional[str] = Field(None, max_length=3_000_000)


@router.post("/short-stay/channels/{cid}/import-text")
async def import_text(cid: str, body: CalendarText, user=Depends(require("shortstay", "w"))):
    """For a calendar file downloaded from the platform (or when its link cannot be reached)."""
    c, text = await _channel(user, cid), body.ics or body.text or ""
    if "BEGIN:VCALENDAR" not in text:
        raise HTTPException(422, "That is not a calendar file (.ics)")
    res = await sync_channel(c, text)
    await audit(user, "channel_imported", "shortstay", cid, res)
    return res


# ---------------- Closed dates ----------------
class BlockIn(BaseModel):
    property_id: str
    start: str = Field(pattern=DATE)
    end: str = Field(pattern=DATE)
    reason: Literal["owner_stay", "maintenance", "hold", "other"] = "owner_stay"
    note: Optional[str] = Field(None, max_length=300)


@router.post("/short-stay/blocks")
async def add_block(body: BlockIn, user=Depends(require("shortstay", "w"))):
    p = await _unit(user, body.property_id)
    _dates(body.start, body.end, BOOK_AHEAD_DAYS)
    if body.end <= body.start:
        raise HTTPException(422, "The end date must be after the start date")
    clash = await db.bookings.find_one({"property_id": p["id"], "status": {"$in": LIVE}, "check_in": {"$lt": body.end},
                                        "check_out": {"$gt": body.start}}, {"_id": 0, "code": 1})
    if clash:
        raise HTTPException(409, f"Booking {clash['code']} is on these dates")
    k = {"id": new_id(), **body.model_dump(), "channel_id": None, "uid": None, "branch_id": p.get("branch_id"),
         "created_by": user["id"], "created_by_name": user["name"], "created_at": now_iso()}
    await db.stay_blocks.insert_one(dict(k))
    await audit(user, "dates_blocked", "shortstay", k["id"], {"property": p["code"], "start": body.start, "end": body.end})
    return k


@router.delete("/short-stay/blocks/{kid}")
async def remove_block(kid: str, user=Depends(require("shortstay", "w"))):
    k = await db.stay_blocks.find_one({"id": kid}, {"_id": 0})
    if not k:
        raise HTTPException(404, "Not found")
    await _unit(user, k["property_id"])
    if k.get("channel_id"):
        raise HTTPException(422, "These dates are closed on the platform; open them there and sync")
    await db.stay_blocks.delete_one({"id": kid})
    await audit(user, "dates_unblocked", "shortstay", kid, {"start": k["start"], "end": k["end"]})
    return {"ok": True}


# ---------------- Prices ----------------
class Season(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    start: str = Field(pattern=DATE)
    end: str = Field(pattern=DATE)
    rate: float = Field(gt=0)


class PricingIn(BaseModel):
    base_rate: float = Field(gt=0)
    weekend_rate: Optional[float] = Field(None, ge=0)
    cleaning_fee: float = Field(0, ge=0)
    min_nights: int = Field(1, ge=1, le=60)
    weekly_discount_pct: float = Field(0, ge=0, le=60)
    monthly_discount_pct: float = Field(0, ge=0, le=70)
    included_guests: int = Field(2, ge=1, le=50)
    extra_guest_fee: float = Field(0, ge=0)
    seasons: List[Season] = Field([], max_length=60)


class QuoteIn(BaseModel):
    property_id: str
    check_in: str = Field(pattern=DATE)
    check_out: str = Field(pattern=DATE)
    guests: int = Field(1, ge=1, le=50)
    platform: str = Field("direct", max_length=20)


@router.put("/short-stay/units/{pid}/pricing")
async def set_pricing(pid: str, body: PricingIn, user=Depends(require("shortstay", "w"))):
    """Prices per night. The rate shown on the website is the same figure."""
    await _unit(user, pid)
    for s in body.seasons:
        _dates(s.start, s.end)
    pr = body.model_dump()
    await db.properties.update_one({"id": pid}, {"$set": {"stay_pricing": pr, "nightly_rate": body.base_rate, "price": body.base_rate, "updated_at": now_iso()}})
    await audit(user, "pricing_updated", "shortstay", pid, {"base_rate": body.base_rate, "seasons": len(body.seasons)})
    return pr


@router.post("/short-stay/quote")
async def quote(body: QuoteIn, user=Depends(require("shortstay", "r"))):
    p = await _unit(user, body.property_id)
    if body.check_out > body.check_in:
        _dates(body.check_in, body.check_out)
    q = await quote_stay(p, body.check_in, body.check_out, body.guests, body.platform)
    return {**q, "taken": await taken_by(p["id"], body.check_in, body.check_out)}


# ---------------- Calendar and performance ----------------
async def _homes(user, **fields):
    return await db.properties.find({**HOMES, **scope(user, "shortstay")}, {"_id": 0, "id": 1, "code": 1, "title": 1, **fields}).sort("title", 1).to_list(500)


@router.get("/short-stay/calendar")
async def calendar(frm: Day, to: Day, user=Depends(require("shortstay", "r"))):
    _dates(frm, to)
    homes = await _homes(user, locality=1, city=1, branch_id=1)
    mine = {"property_id": {"$in": [u["id"] for u in homes]}}
    bookings = await db.bookings.find({**mine, "status": {"$nin": ["cancelled", "declined", "no_show"]}, "check_in": {"$lt": to}, "check_out": {"$gt": frm}},
                                      {"_id": 0, "id": 1, "code": 1, "property_id": 1, "check_in": 1, "check_out": 1, "guest_name": 1,
                                       "platform": 1, "status": 1, "nights": 1, "needs_details": 1, "gross": 1}).to_list(5000)
    blocks = await db.stay_blocks.find({**mine, "start": {"$lt": to}, "end": {"$gt": frm}}, {"_id": 0, "uid": 0}).to_list(2000)
    return {"units": homes, "bookings": bookings, "blocks": blocks}


MONEY = {"gross": "gross", "commission": "platform_fee", "net": "net_after_platform", "mgmt_fee": "management_fee", "room": "room_revenue"}


@router.get("/short-stay/performance")
async def performance(frm: Day, to: Day, user=Depends(require("shortstay", "r"))):
    """By platform and by home. Nights and money count on the nights between the dates, so a stay that runs into the
    next month is shared between the two; bookings and cancellations count on the day of arrival."""
    first, last = _dates(frm, to, 1100)
    after, days = (last + timedelta(days=1)).isoformat(), (last - first).days + 1
    homes = await _homes(user)
    mine = {"property_id": {"$in": [u["id"] for u in homes]}}
    zero = {"bookings": 0, "nights": 0, **dict.fromkeys(MONEY, 0.0)}
    by_platform, by_home = {}, {u["id"]: {**u, **zero} for u in homes}
    async for b in db.bookings.find({**mine, "status": {"$nin": ["requested", "conflict"]}, "check_in": {"$lt": after}, "check_out": {"$gt": frm}}, {
            "_id": 0, "property_id": 1, "platform": 1, "status": 1, "check_in": 1, "check_out": 1, "created_at": 1, "kept_amount": 1, **dict.fromkeys(MONEY.values(), 1)}):
        k = by_platform.setdefault(b["platform"], {"platform": b["platform"], "label": platform_label(b["platform"]), **zero, "cancelled": 0, "lead_days": 0})
        u, arrives = by_home[b["property_id"]], frm <= b["check_in"] < after
        if b["status"] in LIVE:
            nights = sum(1 for _ in each_night(b["check_in"], b["check_out"]))
            here = sum(1 for _ in each_night(max(b["check_in"], frm), min(b["check_out"], after)))
            share = here / nights if nights else 0
            if arrives:
                k["lead_days"] += max(0, (date.fromisoformat(b["check_in"]) - date.fromisoformat(ist_day(b["created_at"]))).days)
        else:  # cancelled or never came: only money that was kept counts, on the day of arrival
            here, share = 0, 1 if arrives and b.get("kept_amount") else 0
            k["cancelled"] += int(arrives)
        for row in (k, u):
            row["nights"] += here
            row["bookings"] += int(arrives and b["status"] in LIVE)
            for name, field in MONEY.items():
                row[name] += (b.get(field) or 0) * share
    closed = {}
    async for x in db.stay_blocks.find({**mine, "channel_id": None, "start": {"$lt": after}, "end": {"$gt": frm}}, {"_id": 0, "property_id": 1, "start": 1, "end": 1}):
        closed.setdefault(x["property_id"], set()).update(each_night(max(x["start"], frm), min(x["end"], after)))

    def tidy(row):
        return {**{k: (r2(v) if isinstance(v, float) else v) for k, v in row.items()}, "adr": r2(row["room"] / row["nights"]) if row["nights"] else 0}

    platforms_out = [{**tidy(k), "avg_lead_days": round(k["lead_days"] / k["bookings"]) if k["bookings"] else None,
                      "commission_pct": r2(k["commission"] / k["gross"] * 100) if k["gross"] else 0} for k in by_platform.values()]
    homes_out = []
    for u in by_home.values():
        open_nights = max(1, days - len(closed.get(u["id"], ())))
        homes_out.append({**tidy(u), "fees": r2(u["mgmt_fee"]), "available_nights": open_nights,
                          "occupancy_pct": round(min(100, u["nights"] / open_nights * 100), 1), "revpar": r2(u["room"] / open_nights)})
    return {"from": frm, "to": to, "platforms": sorted(platforms_out, key=lambda x: -x["gross"]), "units": homes_out}
