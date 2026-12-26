"""Short-stay bookings: holding nights, amounts, changes, cancellations and settling with the owner.

One record per booked night with a unique (home, night) rule means two people saving overlapping bookings at the same
moment cannot both succeed. A stay is settled once: our fee and the running costs come off, and what is left for the
owner goes into their next monthly statement."""
from datetime import date
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from app.core.access import can, check_branch, reach
from app.core.audit import audit
from app.core.clock import now_iso, say_day, say_days, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.text import DATE, normalize_phone
from app.domain.money import r2, rupees
from app.domain.stays import LIVE, PLATFORMS, calc_shortstay, each_night, pricing_of, split_money, stay_quote
from app.services.customers import link_customer
from app.services.ledger import post_ledger, reverse_for

FLOW = {"requested": ("confirmed", "declined"), "conflict": ("confirmed",), "confirmed": ("checked_in", "no_show"),
        "checked_in": ("completed",), "no_show": ("confirmed",)}


class BookingIn(BaseModel):
    property_id: str
    guest_name: str = Field(min_length=2, max_length=120)
    guest_phone: Optional[str] = None
    guest_email: Optional[str] = Field(None, max_length=120)
    guests: int = Field(1, ge=1, le=50)
    check_in: str = Field(pattern=DATE)
    check_out: str = Field(pattern=DATE)
    nightly_rate: float = Field(gt=0)
    room_total: Optional[float] = Field(None, gt=0)  # when nights cost different amounts
    discount: float = Field(0, ge=0)
    cleaning_fee: float = Field(0, ge=0)
    platform: str = Field("direct", pattern=r"^(" + "|".join(PLATFORMS) + r")$")
    # blank = the platform's commission from the channel settings
    platform_fee: Optional[float] = Field(None, ge=0)
    operating_costs: float = Field(0, ge=0)
    mgmt_fee_pct: Optional[float] = Field(None, ge=0, le=100)
    source_ref: Optional[str] = Field(None, max_length=120)
    notes: Optional[str] = Field(None, max_length=2000)


async def booking_or_404(bid, user):
    b = await db.bookings.find_one({"id": bid, **reach(user, "shortstay")}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Booking not found")
    return b


def booking_view(user, b):
    """Guests' contact details are for the people who look after stays."""
    return b if can(user, "shortstay", "w") else {k: v for k, v in b.items() if k not in ("guest_phone", "guest_email")}


def _work_out(m):
    try:
        return calc_shortstay(date.fromisoformat(m["check_in"]), date.fromisoformat(m["check_out"]), m["nightly_rate"], m.get("discount") or 0,
                              m.get("cleaning_fee") or 0, m.get("platform_fee") or 0, m.get("operating_costs") or 0, m.get("mgmt_fee_pct") or 0,
                              m.get("room_total"))
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))


# ---------------- Nights ----------------
async def _taken_by(pid, nights, besides):
    row = await db.booking_nights.find_one({"property_id": pid, "night": {"$in": nights}, "booking_id": {"$ne": besides}}, {"_id": 0, "booking_id": 1})
    other = await db.bookings.find_one({"id": (row or {}).get("booking_id")}, {"_id": 0, "code": 1}) or {}
    return HTTPException(409, f"These dates overlap with booking {other.get('code', 'another booking')}")


async def hold_nights(bid, pid, nights):
    """Holds these nights for a booking, or none of them when one is taken."""
    held = []
    try:
        for night in nights:
            await db.booking_nights.insert_one({"property_id": pid, "night": night, "booking_id": bid})
            held.append(night)
    except DuplicateKeyError:
        if held:
            await db.booking_nights.delete_many({"booking_id": bid, "night": {"$in": held}})
        raise await _taken_by(pid, nights, bid)


async def reserve_nights(bk):
    """The nights of a booking; an overlap with an older booking that never held its nights counts too."""
    clash = await db.bookings.find_one({"property_id": bk["property_id"], "id": {"$ne": bk["id"]}, "status": {"$in": LIVE},
                                        "check_in": {"$lt": bk["check_out"]}, "check_out": {"$gt": bk["check_in"]}}, {"_id": 0, "code": 1})
    if clash:
        raise HTTPException(409, f"These dates overlap with booking {clash['code']}")
    await hold_nights(bk["id"], bk["property_id"], list(each_night(bk["check_in"], bk["check_out"])))


async def release_nights(booking_id, since=None):
    await db.booking_nights.delete_many({"booking_id": booking_id, **({"night": {"$gte": since}} if since else {})})


async def blocked_by(property_id, check_in, check_out):
    """A blocked period (owner stay, maintenance, dates closed on a platform) overlapping these dates."""
    return await db.stay_blocks.find_one({"property_id": property_id, "start": {"$lt": check_out}, "end": {"$gt": check_in}}, {"_id": 0})


def _closed(blk):
    return f"The home is closed from {say_days(blk['start'], blk['end'])} ({(blk.get('reason') or 'closed').replace('_', ' ')})"


async def check_not_blocked(property_id, check_in, check_out):
    blk = await blocked_by(property_id, check_in, check_out)
    if blk:
        raise HTTPException(409, _closed(blk))


async def taken_by(property_id, check_in, check_out):
    """What already holds one of these nights, in words. None when the home is free."""
    other = await db.bookings.find_one({"property_id": property_id, "status": {"$in": LIVE}, "check_in": {"$lt": check_out}, "check_out": {"$gt": check_in}},
                                       {"_id": 0, "code": 1})
    blk = None if other else await blocked_by(property_id, check_in, check_out)
    return f"These nights are taken by booking {other['code']}" if other else _closed(blk) if blk else None


# ---------------- Prices ----------------
async def platform_commission(property_id, platform):
    ch = await db.stay_channels.find_one({"property_id": property_id, "platform": platform}, {"_id": 0, "commission_pct": 1})
    if ch and ch.get("commission_pct") is not None:
        return float(ch["commission_pct"])
    return float(PLATFORMS.get(platform, ("", 0))[1])


async def quote_stay(p, ci, co, guests, platform):
    try:
        q = stay_quote(date.fromisoformat(ci), date.fromisoformat(co), pricing_of(p), guests)
    except ValueError as e:
        raise HTTPException(422, str(e))
    pct = await platform_commission(p["id"], platform)
    money = split_money(q["total"], r2(q["total"] * pct / 100), 0, p.get("mgmt_fee_pct") or 0)
    return {**q, "platform": platform, "platform_pct": pct, **{k: money[k] for k in ("platform_fee", "management_fee", "owner_payout")}}


# ---------------- Making and changing ----------------
async def make_booking(body: BookingIn, user, status="confirmed", source="staff", extra=None):
    """Creates a booking. Confirmed bookings hold their nights; 'requested' (website) and 'conflict' (a platform
    calendar clashing with another booking) do not, until someone confirms them."""
    prop = await db.properties.find_one({"id": body.property_id, "transaction": "short_stay", "deleted": {"$ne": True}}, {"_id": 0})
    if not prop:
        raise HTTPException(404, "Short-stay property not found")
    if user and user.get("role") not in (None, "system"):
        check_branch(user, prop.get("branch_id"))
    if prop.get("max_guests") and body.guests > prop["max_guests"]:
        raise HTTPException(422, f"This home takes up to {prop['max_guests']} guests")
    data = {**body.model_dump(), "platform_fee": body.platform_fee,
            "guest_phone": normalize_phone(body.guest_phone) if body.guest_phone else None,
            "mgmt_fee_pct": body.mgmt_fee_pct if body.mgmt_fee_pct is not None else (prop.get("mgmt_fee_pct") or 0)}
    if body.platform_fee is None:
        gross = _work_out({**data, "platform_fee": 0})["gross"]
        data["platform_fee"] = r2(gross * await platform_commission(prop["id"], body.platform) / 100)
    bk = {"id": new_id(), "code": await next_code("booking", "SE-B-", 5), **data, **_work_out(data), "property_title": prop["title"],
          "owner_id": prop.get("owner_id"), "branch_id": prop.get("branch_id"), "status": status, "source": source, "needs_details": False,
          "amounts_estimated": False, "settled": False, "statement_id": None, "issues": [], "created_by": user["id"] if user else None,
          "created_at": now_iso(), **(extra or {})}
    if status == "confirmed":
        await check_not_blocked(prop["id"], bk["check_in"], bk["check_out"])
        await reserve_nights(bk)
    try:
        await db.bookings.insert_one(dict(bk))
    except Exception:
        await release_nights(bk["id"])
        raise
    if bk["guest_phone"]:
        c = await link_customer("bookings", bk["id"], {"name": bk["guest_name"], "phone": bk["guest_phone"], "email": bk.get("guest_email"),
                                                       "types": ["guest"], "source": bk["platform"], "branch_id": bk["branch_id"]},
                                user if user and user.get("id") else None)
        bk["customer_id"] = c and c["id"]
    if status == "confirmed":
        await cleaning_task(bk, user)
    await audit(user, "booking_created", "shortstay", bk["id"], {"source": source, "status": status})
    return bk


async def move_dates(b, check_in, check_out):
    """Moves a booking that holds its nights: new nights are taken first, the ones no longer needed are freed after."""
    old, new = set(each_night(b["check_in"], b["check_out"])), set(each_night(check_in, check_out))
    await check_not_blocked(b["property_id"], check_in, check_out)
    await hold_nights(b["id"], b["property_id"], sorted(new - old))
    return sorted(old - new)


async def change_booking(b, data, user):
    """Edits guest, money or (for our own bookings) dates. `data` holds only what changes."""
    if b.get("settled"):
        raise HTTPException(422, "A settled booking cannot be changed")
    if b["status"] in ("cancelled", "declined"):
        raise HTTPException(422, "This booking was cancelled")
    if "guest_phone" in data:
        data["guest_phone"] = normalize_phone(data["guest_phone"]) if data["guest_phone"] else None
    m, drop = {**b, **data}, []
    moved = (m["check_in"], m["check_out"]) != (b["check_in"], b["check_out"])
    if moved:
        if b.get("channel_id"):
            raise HTTPException(422, "Dates of a platform booking are changed on the platform; the calendar brings them here")
        if b["status"] not in ("confirmed", "checked_in", "requested"):
            raise HTTPException(422, "The dates of this stay can no longer change")
    if moved or data.get("nightly_rate"):
        m["room_total"] = data.get("room_total")  # the old total no longer fits the new nights or price
    money = _work_out(m)
    if moved and b["status"] in ("confirmed", "checked_in"):
        drop = await move_dates(b, m["check_in"], m["check_out"])
    named = bool(m.get("guest_name") and m.get("guest_phone") and not str(m["guest_name"]).startswith("Guest via"))
    upd = {**data, **money, "room_total": m.get("room_total"), "needs_details": bool(b.get("needs_details")) and not named,
           "amounts_estimated": False if {"nightly_rate", "room_total"} & data.keys() else b.get("amounts_estimated", False), "updated_at": now_iso()}
    r = await db.bookings.update_one({"id": b["id"], "status": b["status"], "settled": False}, {"$set": upd})
    if not r.matched_count:
        if moved:
            await release_nights(b["id"])
            await hold_nights(b["id"], b["property_id"], list(each_night(b["check_in"], b["check_out"])))
        raise HTTPException(409, "The booking changed meanwhile. Refresh and try again.")
    if drop:
        await db.booking_nights.delete_many({"booking_id": b["id"], "night": {"$in": drop}})
    if moved:
        await db.tasks.update_many({"related_id": b["id"], "kind": "cleaning", "status": {"$ne": "done"}}, {"$set": {"due_date": m["check_out"]}})
    if data.get("guest_phone"):
        await link_customer("bookings", b["id"], {"name": m["guest_name"], "phone": data["guest_phone"], "email": m.get("guest_email"),
                                                  "types": ["guest"], "source": m.get("platform"), "branch_id": b.get("branch_id")}, user)
    await audit(user, "booking_updated", "shortstay", b["id"], data)
    return {**b, **upd}


async def cleaning_task(bk, user):
    await db.tasks.insert_one({"id": new_id(), "title": f"Turnover cleaning – {bk['property_title']} ({bk['code']})",
                               "due_date": bk["check_out"], "priority": "high", "status": "open", "kind": "cleaning",
                               "related_type": "booking", "related_id": bk["id"], "assigned_to": None, "branch_id": bk.get("branch_id"),
                               "created_by": user["id"] if user else None, "created_at": now_iso(), "comments": []})


async def drop_cleaning(bid):
    await db.tasks.delete_many({"related_id": bid, "kind": "cleaning", "status": "open"})


# ---------------- Moving along ----------------
async def move_booking(b, to, data, user):
    """Confirm, decline, check in, check out, or mark a guest who never came."""
    if to not in FLOW.get(b["status"], ()):
        raise HTTPException(422, f"This booking is {b['status'].replace('_', ' ')}, so it cannot be {to.replace('_', ' ')} next")
    today, upd = today_str(), {"status": to, f"{to}_at": now_iso()}
    if to == "confirmed":
        await check_not_blocked(b["property_id"], b["check_in"], b["check_out"])
        await reserve_nights(b)
    if to == "checked_in" and today < b["check_in"]:
        raise HTTPException(422, f"This guest arrives on {say_day(b['check_in'])}. Change the dates first if they came early.")
    if to == "no_show":
        if today < b["check_in"]:
            raise HTTPException(422, f"The guest is due on {say_day(b['check_in'])}. Cancel the booking if they are not coming.")
        upd.update(kept_money(b, data.get("kept_amount") or 0))
    if to == "completed" and b["check_in"] < today < b["check_out"]:  # left early: the rest of the nights can be sold again
        upd.update({"check_out": today, "booked_until": b["check_out"], "nights": len(list(each_night(b["check_in"], today)))})
    if to == "declined":
        upd["cancel_reason"] = data.get("reason")
    r = await db.bookings.update_one({"id": b["id"], "status": b["status"]}, {"$set": upd})
    if not r.modified_count:
        if to == "confirmed":
            await release_nights(b["id"])
        raise HTTPException(409, "The booking changed meanwhile. Refresh and try again.")
    if to == "confirmed":
        await cleaning_task(b, user)
    elif to == "no_show":
        await release_nights(b["id"], since=today)
        await drop_cleaning(b["id"])
    elif upd.get("booked_until"):
        await release_nights(b["id"], since=today)
        await db.tasks.update_many({"related_id": b["id"], "kind": "cleaning", "status": {"$ne": "done"}}, {"$set": {"due_date": today}})
    await audit(user, "booking_status", "shortstay", b["id"], {"from": b["status"], "to": to})
    return {**b, **upd}


def kept_money(b, kept):
    """Amounts of a stay that did not happen but for which money was kept (a no-show or a late cancellation)."""
    kept = r2(kept)
    if kept > b["gross"] + 0.001:
        raise HTTPException(422, f"That is more than the booking was worth ({rupees(b['gross'])})")
    fee = r2((b.get("platform_fee") or 0) * kept / b["gross"]) if b["gross"] else 0
    return {"kept_amount": kept, "booked_gross": b["gross"], "gross": kept, "room_revenue": kept, "discount": 0, "cleaning_fee": 0, "adr": 0,
            "amounts_estimated": False, **split_money(kept, fee, 0, b.get("mgmt_fee_pct") or 0)}


async def apply_booking_cancel(b, payload, user):
    """Cancels a booking. What is not refunded is kept and shared with the owner like any other stay."""
    kept = payload.get("kept_amount")
    upd = {"status": "cancelled", "cancel_reason": payload["reason"], "refund_amount": r2(payload.get("refund_amount") or 0),
           "cancelled_at": now_iso(), **kept_money(b, kept or 0)}
    r = await db.bookings.update_one({"id": b["id"], "status": {"$in": ["confirmed", "conflict", "requested"]}, "settled": False}, {"$set": upd})
    if not r.modified_count:
        raise HTTPException(409, "This booking can no longer be cancelled")
    await release_nights(b["id"])
    await drop_cleaning(b["id"])
    await audit(user, "booking_cancelled", "shortstay", b["id"], payload)
    return {"ok": True}


# ---------------- Settling ----------------
def can_settle(b):
    return not b.get("settled") and (b["status"] == "completed" or (b["status"] in ("no_show", "cancelled") and (b.get("kept_amount") or 0) > 0))


async def settle(b, user):
    """Shares out the money of a finished stay: our fee and the running costs come off, the rest is the owner's."""
    if b.get("settled"):
        raise HTTPException(409, "This booking is settled already")
    if not can_settle(b):
        raise HTTPException(422, "Only completed stays can be settled, or a cancelled one for which money was kept")
    if b.get("amounts_estimated"):
        raise HTTPException(422, "Enter the actual booking amounts from the platform before settling")
    r = await db.bookings.update_one({"id": b["id"], "settled": False}, {"$set": {
        "settled": True, "settled_at": now_iso(), "settled_on": today_str(), "payout_status": "in_next_statement" if b["owner_payout"] else "none"}})
    if not r.modified_count:
        raise HTTPException(409, "This booking is settled already")
    o, br, what = b.get("owner_id"), b.get("branch_id"), f"{b['code']} {b['property_title']}"
    await post_ledger("shortstay_owner", "in", b["net_after_platform"], "booking", b["id"], f"{what}: guest money less platform fee", user, o, "booking_net", br)
    await post_ledger("shortstay_owner", "out", b["management_fee"], "booking", b["id"], f"{what}: our fee", user, o, "mgmt_fee", br)
    await post_ledger("company", "in", b["management_fee"], "booking", b["id"], f"{what}: our fee", user, o, "revenue:shortstay", br)
    await post_ledger("shortstay_owner", "out", b["operating_costs"], "booking", b["id"], f"{what}: running costs paid", user, o, "operating_costs", br)
    await audit(user, "booking_settled", "shortstay", b["id"], {"owner_payout": b["owner_payout"]})


async def undo_settlement(b, reason, user):
    if not b.get("settled"):
        raise HTTPException(422, "This stay is not settled")
    if b.get("statement_id"):
        raise HTTPException(422, "The owner already has this stay in a statement. Undo the statement first.")
    r = await db.bookings.update_one({"id": b["id"], "settled": True, "statement_id": None}, {"$set": {"settled": False, "payout_status": None, "settled_on": None}})
    if not r.modified_count:
        raise HTTPException(409, "The booking changed meanwhile. Refresh and try again.")
    await reverse_for("booking", b["id"], reason, user)
    await audit(user, "booking_settlement_undone", "shortstay", b["id"], {"reason": reason})
