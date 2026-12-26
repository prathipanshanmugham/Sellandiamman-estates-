"""Short-stay homes, platforms, prices, blocked dates and performance."""
import secrets
from datetime import date, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import require, scope
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.config import SITE_URL
from app.core.db import db
from app.core.ids import new_id
from app.core.text import DATE
from app.domain.money import r2
from app.domain.stays import LIVE, PLATFORMS, each_night, pricing_of
from app.services.channels import safe_url, sync_channel
from app.services.stays import quote_stay

router = APIRouter()


async def _unit(user, pid):
    p = await db.properties.find_one({"id": pid, "transaction": "short_stay", "deleted": {"$ne": True},
                                      **scope(user, "shortstay")}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Short-stay property not found")
    return p


class ChannelIn(BaseModel):
    property_id: str
    platform: str
    listing_url: Optional[str] = Field(None, max_length=500)
    ical_import_url: Optional[str] = Field(None, max_length=1000)
    commission_pct: Optional[float] = Field(None, ge=0, le=60)
    active: bool = True


@router.get("/short-stay/platforms")
async def platforms(user=Depends(require("shortstay", "r"))):
    return [{"key": k, "label": v[0], "commission_pct": v[1]} for k, v in PLATFORMS.items()]


@router.get("/short-stay/units")
async def units(user=Depends(require("shortstay", "r"))):
    props = await db.properties.find({"transaction": "short_stay", "deleted": {"$ne": True}, **scope(user, "shortstay")},
                                     {"_id": 0, "id": 1, "code": 1, "title": 1, "locality": 1, "city": 1, "branch_id": 1,
                                      "nightly_rate": 1, "price": 1, "max_guests": 1, "status": 1, "images": 1,
                                      "stay_pricing": 1, "listing_id": 1, "mgmt_fee_pct": 1}).to_list(500)
    t = today_ist()
    frm, to = t.isoformat(), (t + timedelta(days=30)).isoformat()
    out = []
    for p in props:
        chans = await db.stay_channels.find({"property_id": p["id"], "active": {"$ne": False}}, {"_id": 0, "export_token": 0}).to_list(50)
        bks = await db.bookings.find({"property_id": p["id"], "status": {"$in": LIVE}, "check_in": {"$lt": to},
                                      "check_out": {"$gt": frm}}, {"_id": 0, "check_in": 1, "check_out": 1}).to_list(500)
        booked = sum(len([d for d in each_night(b["check_in"], b["check_out"]) if frm <= d < to]) for b in bks)
        nxt = await db.bookings.find({"property_id": p["id"], "status": "confirmed", "check_in": {"$gte": frm}},
                                     {"_id": 0, "code": 1, "check_in": 1, "guest_name": 1, "platform": 1}).sort("check_in", 1).limit(1).to_list(1)
        out.append({**p, "pricing": pricing_of(p), "channels": chans, "occupancy_30d": round(booked / 30 * 100),
                    "next_booking": nxt[0] if nxt else None,
                    "needs_details": await db.bookings.count_documents({"property_id": p["id"], "needs_details": True,
                                                                        "status": {"$nin": ["cancelled", "declined"]}}),
                    "conflicts": await db.bookings.count_documents({"property_id": p["id"], "status": "conflict"})})
    return out


@router.get("/short-stay/channels")
async def list_channels(property_id: Optional[str] = None, user=Depends(require("shortstay", "r"))):
    f = {"property_id": property_id} if property_id else {}
    f.update({k: v for k, v in scope(user, "shortstay").items()})
    rows = await db.stay_channels.find(f, {"_id": 0}).sort("created_at", 1).to_list(1000)
    base = SITE_URL or ""
    for c in rows:
        c["export_url"] = f"{base}/api/public/ical/{c['export_token']}.ics" if c.get("export_token") else None
        c["label"] = PLATFORMS.get(c["platform"], (c["platform"],))[0]
    return rows


@router.post("/short-stay/channels")
async def add_channel(body: ChannelIn, user=Depends(require("shortstay", "w"))):
    p = await _unit(user, body.property_id)
    if body.platform not in PLATFORMS:
        raise HTTPException(422, "Unknown platform")
    if await db.stay_channels.find_one({"property_id": p["id"], "platform": body.platform}):
        raise HTTPException(409, f"{PLATFORMS[body.platform][0]} is already set up for this property")
    if body.ical_import_url:
        safe_url(body.ical_import_url)
    c = {"id": new_id(), **body.model_dump(), "property_title": p["title"], "branch_id": p.get("branch_id"),
         "commission_pct": body.commission_pct if body.commission_pct is not None else PLATFORMS[body.platform][1],
         "export_token": secrets.token_urlsafe(24), "last_sync_at": None, "last_sync_status": None, "last_sync_error": None,
         "last_sync_events": 0, "created_at": now_iso(), "created_by": user["id"]}
    await db.stay_channels.insert_one(dict(c))
    await audit(user, "channel_added", "shortstay", c["id"], {"platform": body.platform, "property": p["code"]})
    return c


async def _channel(user, cid):
    c = await db.stay_channels.find_one({"id": cid, **scope(user, "shortstay")}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Channel not found")
    return c


@router.patch("/short-stay/channels/{cid}")
async def edit_channel(cid: str, body: dict, user=Depends(require("shortstay", "w"))):
    c = await _channel(user, cid)
    upd = {k: body[k] for k in ("listing_url", "ical_import_url", "commission_pct", "active") if k in body}
    if upd.get("ical_import_url"):
        safe_url(upd["ical_import_url"])
    if "commission_pct" in upd and upd["commission_pct"] is not None and not (0 <= float(upd["commission_pct"]) <= 60):
        raise HTTPException(422, "Commission must be between 0 and 60%")
    await db.stay_channels.update_one({"id": cid}, {"$set": upd})
    await audit(user, "channel_updated", "shortstay", cid, upd)
    return {**c, **upd}


@router.post("/short-stay/channels/{cid}/rotate-link")
async def rotate(cid: str, user=Depends(require("shortstay", "w"))):
    await _channel(user, cid)
    tok = secrets.token_urlsafe(24)
    await db.stay_channels.update_one({"id": cid}, {"$set": {"export_token": tok}})
    await audit(user, "channel_link_rotated", "shortstay", cid)
    return {"export_url": f"{SITE_URL}/api/public/ical/{tok}.ics"}


@router.post("/short-stay/channels/{cid}/sync")
async def sync_now(cid: str, user=Depends(require("shortstay", "w"))):
    c = await _channel(user, cid)
    if not c.get("ical_import_url"):
        raise HTTPException(422, "Paste this platform's calendar (iCal) link first")
    res = await sync_channel(c)
    await audit(user, "channel_synced", "shortstay", cid, res)
    return res


@router.post("/short-stay/channels/{cid}/import-text")
async def import_text(cid: str, body: dict, user=Depends(require("shortstay", "w"))):
    """For a calendar file downloaded from the platform (or when its link cannot be reached)."""
    c = await _channel(user, cid)
    text = str(body.get("ics") or body.get("text") or "")
    if "BEGIN:VCALENDAR" not in text:
        raise HTTPException(422, "That is not a calendar file (.ics)")
    res = await sync_channel(c, text[:3_000_000])
    await audit(user, "channel_imported", "shortstay", cid, res)
    return res


class BlockIn(BaseModel):
    property_id: str
    start: str = Field(pattern=DATE)
    end: str = Field(pattern=DATE)
    reason: str = Field("owner_stay", pattern=r"^(owner_stay|maintenance|hold|other)$")
    note: Optional[str] = Field(None, max_length=300)


@router.post("/short-stay/blocks")
async def add_block(body: BlockIn, user=Depends(require("shortstay", "w"))):
    p = await _unit(user, body.property_id)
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
    await audit(user, "dates_unblocked", "shortstay", kid)
    return {"ok": True}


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
    seasons: List[Season] = []


@router.put("/short-stay/units/{pid}/pricing")
async def set_pricing(pid: str, body: PricingIn, user=Depends(require("shortstay", "w"))):
    await _unit(user, pid)
    for s in body.seasons:
        if s.end < s.start:
            raise HTTPException(422, f"{s.name}: the end date is before the start date")
    pr = body.model_dump()
    await db.properties.update_one({"id": pid}, {"$set": {"stay_pricing": pr, "nightly_rate": body.base_rate}})
    await audit(user, "pricing_updated", "shortstay", pid, {"base_rate": body.base_rate, "seasons": len(body.seasons)})
    return pr


class QuoteIn(BaseModel):
    property_id: str
    check_in: str = Field(pattern=DATE)
    check_out: str = Field(pattern=DATE)
    guests: int = Field(1, ge=1, le=50)
    platform: str = "direct"


@router.post("/short-stay/quote")
async def quote(body: QuoteIn, user=Depends(require("shortstay", "r"))):
    p = await _unit(user, body.property_id)
    return await quote_stay(p, body.check_in, body.check_out, body.guests, body.platform)


@router.get("/short-stay/calendar")
async def calendar(frm: str, to: str, user=Depends(require("shortstay", "r"))):
    if len(frm) != 10 or len(to) != 10 or to <= frm:
        raise HTTPException(422, "Use from/to dates as YYYY-MM-DD")
    sc = scope(user, "shortstay")
    units = await db.properties.find({"transaction": "short_stay", "deleted": {"$ne": True}, **sc},
                                     {"_id": 0, "id": 1, "code": 1, "title": 1, "locality": 1, "city": 1, "branch_id": 1}).to_list(500)
    ids = [u["id"] for u in units]
    bks = await db.bookings.find({"property_id": {"$in": ids}, "status": {"$nin": ["cancelled", "declined"]},
                                  "check_in": {"$lt": to}, "check_out": {"$gt": frm}},
                                 {"_id": 0, "id": 1, "code": 1, "property_id": 1, "check_in": 1, "check_out": 1, "guest_name": 1,
                                  "platform": 1, "status": 1, "nights": 1, "needs_details": 1, "gross": 1}).to_list(5000)
    blocks = await db.stay_blocks.find({"property_id": {"$in": ids}, "start": {"$lt": to}, "end": {"$gt": frm}}, {"_id": 0}).to_list(2000)
    return {"units": units, "bookings": bks, "blocks": blocks}


@router.get("/short-stay/performance")
async def performance(frm: str, to: str, user=Depends(require("shortstay", "r"))):
    """By platform and by unit for stays checking in between the dates (cancellations counted separately)."""
    sc = scope(user, "shortstay")
    units = await db.properties.find({"transaction": "short_stay", "deleted": {"$ne": True}, **sc},
                                     {"_id": 0, "id": 1, "code": 1, "title": 1}).to_list(500)
    ids = [u["id"] for u in units]
    rows = await db.bookings.find({"property_id": {"$in": ids}, "check_in": {"$gte": frm, "$lte": to}}, {"_id": 0}).to_list(10000)
    days = (date.fromisoformat(to) - date.fromisoformat(frm)).days + 1
    by_p, by_u = {}, {u["id"]: {**u, "nights": 0, "room": 0.0, "gross": 0.0, "fees": 0.0, "bookings": 0} for u in units}
    for b in rows:
        k = by_p.setdefault(b["platform"], {"platform": b["platform"], "label": PLATFORMS.get(b["platform"], (b["platform"],))[0],
                                           "bookings": 0, "nights": 0, "gross": 0.0, "commission": 0.0, "net": 0.0,
                                           "mgmt_fee": 0.0, "room": 0.0, "cancelled": 0, "lead_days": 0})
        if b["status"] in ("cancelled", "declined"):
            k["cancelled"] += 1
            continue
        if b["status"] in ("requested", "conflict"):
            continue
        k["bookings"] += 1
        k["nights"] += b["nights"]
        k["gross"] += b["gross"]
        k["commission"] += b.get("platform_fee") or 0
        k["net"] += b.get("net_after_platform") or 0
        k["mgmt_fee"] += b.get("management_fee") or 0
        k["room"] += b.get("room_revenue") or 0
        k["lead_days"] += max(0, (date.fromisoformat(b["check_in"]) - date.fromisoformat(b["created_at"][:10])).days)
        u = by_u[b["property_id"]]
        u["bookings"] += 1
        u["nights"] += b["nights"]
        u["room"] += b.get("room_revenue") or 0
        u["gross"] += b["gross"]
        u["fees"] += b.get("management_fee") or 0
    plat = []
    for k in by_p.values():
        plat.append({**{x: (r2(v) if isinstance(v, float) else v) for x, v in k.items()},
                     "adr": r2(k["room"] / k["nights"]) if k["nights"] else 0,
                     "avg_lead_days": round(k["lead_days"] / k["bookings"]) if k["bookings"] else None,
                     "commission_pct": r2(k["commission"] / k["gross"] * 100) if k["gross"] else 0})
    blocked = {}
    for k in await db.stay_blocks.find({"property_id": {"$in": ids}, "start": {"$lte": to}, "end": {"$gt": frm}}, {"_id": 0}).to_list(2000):
        blocked[k["property_id"]] = blocked.get(k["property_id"], 0) + len([d for d in each_night(k["start"], k["end"]) if frm <= d <= to])
    unit_rows = []
    for u in by_u.values():
        avail = max(1, days - blocked.get(u["id"], 0))
        unit_rows.append({**{x: (r2(v) if isinstance(v, float) else v) for x, v in u.items()}, "available_nights": avail,
                          "occupancy_pct": round(min(100, u["nights"] / avail * 100), 1),
                          "adr": r2(u["room"] / u["nights"]) if u["nights"] else 0, "revpar": r2(u["room"] / avail)})
    return {"from": frm, "to": to, "platforms": sorted(plat, key=lambda x: -x["gross"]), "units": unit_rows}
