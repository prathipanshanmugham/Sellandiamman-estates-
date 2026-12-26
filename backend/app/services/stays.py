"""Short-stay bookings: nights, amounts, cleaning and cancellations."""
from datetime import date
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from app.core.access import can, check_branch
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.text import DATE, normalize_phone
from app.domain.money import r2
from app.domain.stays import PLATFORMS, calc_shortstay, nights_between, pricing_of, ranges_overlap, stay_quote
from app.services.customers import link_customer


class BookingIn(BaseModel):
    property_id: str
    guest_name: str = Field(min_length=2, max_length=120)
    guest_phone: Optional[str] = None
    guest_email: Optional[str] = None
    guests: int = Field(1, ge=1, le=50)
    check_in: str = Field(pattern=DATE)
    check_out: str = Field(pattern=DATE)
    nightly_rate: float = Field(gt=0)
    discount: float = Field(0, ge=0)
    cleaning_fee: float = Field(0, ge=0)
    platform: str = Field("direct", pattern=r"^(" + "|".join(PLATFORMS) + r")$")
    # blank = the platform's commission from the channel settings
    platform_fee: Optional[float] = Field(None, ge=0)
    operating_costs: float = Field(0, ge=0)
    mgmt_fee_pct: Optional[float] = Field(None, ge=0, le=100)
    source_ref: Optional[str] = None
    notes: Optional[str] = None


async def reserve_nights(bk):
    """One document per booked night with a unique (property, night) index, so two people saving overlapping
    bookings at the same moment cannot both succeed - even with several backend processes."""
    done = []
    try:
        for night in nights_between(bk["check_in"], bk["check_out"]):
            await db.booking_nights.insert_one({"property_id": bk["property_id"], "night": night, "booking_id": bk["id"]})
            done.append(night)
    except DuplicateKeyError:
        if done:
            await db.booking_nights.delete_many({"booking_id": bk["id"]})
        clash = await db.booking_nights.find_one({"property_id": bk["property_id"], "night": {"$in": list(
            nights_between(bk["check_in"], bk["check_out"]))}}, {"_id": 0, "booking_id": 1})
        other = await db.bookings.find_one({"id": (clash or {}).get("booking_id")}, {"_id": 0, "code": 1}) or {}
        raise HTTPException(409, f"Dates overlap with booking {other.get('code', 'another booking')}")


async def release_nights(booking_id):
    await db.booking_nights.delete_many({"booking_id": booking_id})


def booking_view(user, b):
    if not can(user, "shortstay", "w"):
        b.pop("guest_phone", None)
        b.pop("guest_email", None)
    return b


async def blocked_by(property_id, check_in, check_out, ignore_block=None):
    """A blocked period (owner stay, maintenance, dates closed on a platform) overlapping these dates."""
    return await db.stay_blocks.find_one({"property_id": property_id, "start": {"$lt": check_out}, "end": {"$gt": check_in},
                                          "id": {"$ne": ignore_block}}, {"_id": 0})


async def platform_commission(property_id, platform):
    ch = await db.stay_channels.find_one({"property_id": property_id, "platform": platform}, {"_id": 0, "commission_pct": 1})
    if ch and ch.get("commission_pct") is not None:
        return float(ch["commission_pct"])
    return float(PLATFORMS.get(platform, ("", 0))[1])


async def make_booking(body: BookingIn, user, status="confirmed", source="staff", extra=None, check_overlap=True):
    """Creates a booking. Confirmed bookings hold their nights; 'requested' (website) and 'conflict' (a platform
    calendar clashing with another booking) do not, until someone confirms them."""
    prop = await db.properties.find_one({"id": body.property_id, "transaction": "short_stay"}, {"_id": 0})
    if not prop:
        raise HTTPException(404, "Short-stay property not found")
    if user and user.get("role") not in (None, "system"):
        check_branch(user, prop.get("branch_id"))
    if prop.get("max_guests") and body.guests > prop["max_guests"]:
        raise HTTPException(422, f"Maximum {prop['max_guests']} guests allowed")
    pct = body.mgmt_fee_pct if body.mgmt_fee_pct is not None else (prop.get("mgmt_fee_pct") or 0)
    platform_fee = body.platform_fee
    if platform_fee is None:
        gross_est = body.nightly_rate * len(list(nights_between(body.check_in, body.check_out))) - body.discount + body.cleaning_fee
        platform_fee = round(max(0, gross_est) * await platform_commission(prop["id"], body.platform) / 100, 2)
    try:
        calc = calc_shortstay(date.fromisoformat(body.check_in), date.fromisoformat(body.check_out), body.nightly_rate,
                              body.discount, body.cleaning_fee, platform_fee, body.operating_costs, pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if check_overlap and status == "confirmed":
        blk = await blocked_by(prop["id"], body.check_in, body.check_out)
        if blk:
            raise HTTPException(409, f"Dates are blocked ({blk.get('reason', 'closed').replace('_', ' ')}) from {blk['start']} to {blk['end']}")
        existing = await db.bookings.find({"property_id": body.property_id, "status": {"$in": ["confirmed", "checked_in", "completed"]}},
                                          {"_id": 0, "check_in": 1, "check_out": 1, "code": 1}).to_list(5000)
        for b in existing:
            if ranges_overlap(body.check_in, body.check_out, b["check_in"], b["check_out"]):
                raise HTTPException(409, f"Dates overlap with booking {b['code']}")
    data = body.model_dump()
    data["guest_phone"] = normalize_phone(data["guest_phone"]) if data.get("guest_phone") else None
    data["mgmt_fee_pct"] = pct
    data["platform_fee"] = platform_fee
    bk = {"id": new_id(), "code": await next_code("booking", "SE-B-", 5), **data, **calc,
          "property_title": prop["title"], "owner_id": prop.get("owner_id"), "branch_id": prop.get("branch_id"),
          "status": status, "source": source, "needs_details": False, "amounts_estimated": False, "settled": False,
          "issues": [], "created_by": user["id"] if user else None, "created_at": now_iso(), **(extra or {})}
    if status == "confirmed":
        await reserve_nights(bk)
    try:
        await db.bookings.insert_one(dict(bk))
    except Exception:
        await release_nights(bk["id"])
        raise
    if bk.get("guest_phone"):
        c = await link_customer("bookings", bk["id"], {"name": bk["guest_name"], "phone": bk["guest_phone"], "email": bk.get("guest_email"),
                                                       "types": ["guest"], "source": bk["platform"], "branch_id": bk["branch_id"]},
                                user if user and user.get("id") else None)
        bk["customer_id"] = c and c["id"]
    if status == "confirmed":
        await cleaning_task(bk, prop, user)
    await audit(user, "booking_created", "shortstay", bk["id"], {"source": source, "status": status})
    return bk


async def cleaning_task(bk, prop, user):
    await db.tasks.insert_one({"id": new_id(), "title": f"Turnover cleaning – {prop['title']} ({bk['code']})",
                               "due_date": bk["check_out"], "priority": "high", "status": "open", "kind": "cleaning",
                               "related_type": "booking", "related_id": bk["id"], "assigned_to": None,
                               "branch_id": prop.get("branch_id"), "created_by": user["id"] if user else None,
                               "created_at": now_iso(), "comments": []})


async def apply_booking_cancel(b, payload, user):
    r = await db.bookings.update_one({"id": b["id"], "status": {"$in": ["confirmed", "conflict", "requested"]}, "settled": False},
                                     {"$set": {"status": "cancelled", "cancel_reason": payload["reason"],
                                               "refund_amount": payload["refund_amount"], "cancelled_at": now_iso()}})
    if not r.modified_count:
        raise HTTPException(409, "Booking cannot be cancelled in its current state")
    await release_nights(b["id"])
    await audit(user, "booking_cancelled", "shortstay", b["id"], payload)
    return {"ok": True}


async def quote_stay(p, ci, co, guests, platform):
    try:
        q = stay_quote(date.fromisoformat(ci), date.fromisoformat(co), pricing_of(p), guests)
    except ValueError as e:
        raise HTTPException(422, str(e))
    pct = await platform_commission(p["id"], platform)
    fee = r2(q["total"] * pct / 100)
    calc = calc_shortstay(date.fromisoformat(ci), date.fromisoformat(co), q["avg_rate"], 0, q["cleaning_fee"], fee, 0,
                          p.get("mgmt_fee_pct") or 0)
    return {**q, "platform": platform, "platform_pct": pct, "platform_fee": fee, "management_fee": calc["management_fee"],
            "owner_payout": calc["owner_payout"]}
