"""Short-stay bookings."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import can, require, scope
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify_roles
from app.core.settings import get_settings
from app.core.text import normalize_phone
from app.documents.pdf import inr
from app.domain.stays import PLATFORMS, calc_shortstay
from app.services.customers import link_customer
from app.services.ledger import post_ledger
from app.services.stays import (
    BookingIn,
    apply_booking_cancel,
    blocked_by,
    booking_view,
    cleaning_task,
    make_booking,
    release_nights,
    reserve_nights,
)

router = APIRouter()


class CancelBookingIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    refund_amount: float = Field(0, ge=0)


@router.get("/bookings")
async def list_bookings(property_id: Optional[str] = None, needs_details: bool = False, status: Optional[str] = None,
                        user=Depends(require("shortstay", "r"))):
    f = {"property_id": property_id} if property_id else {}
    f.update(scope(user, "shortstay"))
    if needs_details:
        f["needs_details"] = True
        f["status"] = {"$nin": ["cancelled", "declined"]}
    if status:
        f["status"] = status
    rows = await db.bookings.find(f, {"_id": 0}).sort("check_in", -1).to_list(5000)
    return [booking_view(user, b) for b in rows]


@router.post("/bookings")
async def create_booking(body: BookingIn, user=Depends(require("shortstay", "w"))):
    if not body.guest_phone:
        raise HTTPException(422, "Guest mobile is required")
    return await make_booking(body, user)


async def _booking_for(user, bid):
    b = await db.bookings.find_one({"id": bid, **scope(user, "shortstay")}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Booking not found")
    return b


@router.patch("/bookings/{bid}")
async def edit_booking(bid: str, body: dict, user=Depends(require("shortstay", "w"))):
    """Fill in a platform booking's guest and money details (calendar sync only brings the dates)."""
    b = await _booking_for(user, bid)
    if b.get("settled"):
        raise HTTPException(422, "Settled bookings cannot be changed")
    upd = {k: body[k] for k in ("guest_name", "guest_phone", "guest_email", "guests", "nightly_rate", "discount", "cleaning_fee",
                                "platform_fee", "operating_costs", "mgmt_fee_pct", "source_ref", "notes", "platform") if k in body}
    if "guest_phone" in upd:
        upd["guest_phone"] = normalize_phone(upd["guest_phone"]) if upd["guest_phone"] else None
    if upd.get("platform") and upd["platform"] not in PLATFORMS:
        raise HTTPException(422, "Unknown platform")
    m = {**b, **upd}
    try:
        calc = calc_shortstay(date.fromisoformat(m["check_in"]), date.fromisoformat(m["check_out"]), float(m["nightly_rate"]),
                              float(m.get("discount") or 0), float(m.get("cleaning_fee") or 0), float(m.get("platform_fee") or 0),
                              float(m.get("operating_costs") or 0), float(m.get("mgmt_fee_pct") or 0))
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))
    upd.update(calc)
    complete = bool(m.get("guest_name") and m.get("guest_phone") and not str(m.get("guest_name")).startswith("Guest via"))
    upd.update({"needs_details": not complete, "amounts_estimated": False if "nightly_rate" in body else b.get("amounts_estimated", False)})
    await db.bookings.update_one({"id": bid}, {"$set": upd})
    if upd.get("guest_phone"):
        await link_customer("bookings", bid, {"name": m["guest_name"], "phone": upd["guest_phone"], "email": m.get("guest_email"),
                                              "types": ["guest"], "source": m.get("platform"), "branch_id": b.get("branch_id")}, user)
    await audit(user, "booking_updated", "shortstay", bid, {k: v for k, v in upd.items() if k in body})
    return {**b, **upd}


@router.patch("/bookings/{bid}/status")
async def booking_status(bid: str, body: dict, user=Depends(require("shortstay", "w"))):
    st = body.get("status")
    flow = {"requested": ["confirmed", "declined"], "conflict": ["confirmed"], "confirmed": ["checked_in", "no_show"],
            "checked_in": ["completed"]}
    b = await _booking_for(user, bid)
    if st not in flow.get(b["status"], []):
        raise HTTPException(422, f"Cannot move from {b['status']} to {st}")
    if st == "confirmed":
        blk = await blocked_by(b["property_id"], b["check_in"], b["check_out"])
        if blk:
            raise HTTPException(409, f"Dates are blocked from {blk['start']} to {blk['end']}")
        await reserve_nights(b)
        prop = await db.properties.find_one({"id": b["property_id"]}, {"_id": 0})
        await cleaning_task(b, prop, user)
    r = await db.bookings.update_one({"id": bid, "status": b["status"]}, {"$set": {"status": st, f"{st}_at": now_iso()}})
    if not r.modified_count:
        if st == "confirmed":
            await release_nights(bid)
        raise HTTPException(409, "The booking changed meanwhile. Refresh and try again.")
    if st == "declined" and body.get("reason"):
        await db.bookings.update_one({"id": bid}, {"$set": {"cancel_reason": str(body["reason"])[:300]}})
    await audit(user, "booking_status", "shortstay", bid, {"from": b["status"], "to": st})
    return {"ok": True}


@router.post("/bookings/{bid}/issues")
async def booking_issue(bid: str, body: dict, user=Depends(require("shortstay", "w"))):
    if not body.get("note"):
        raise HTTPException(422, "Note is required")
    await _booking_for(user, bid)
    await db.bookings.update_one({"id": bid}, {"$push": {"issues": {"at": now_iso(), "by": user["name"],
                                                                    "note": str(body["note"])[:1000]}}})
    return {"ok": True}


@router.post("/bookings/{bid}/cancel")
async def cancel_booking(bid: str, body: CancelBookingIn, user=Depends(require("shortstay", "w"))):
    b = await _booking_for(user, bid)
    if body.refund_amount > b["gross"]:
        raise HTTPException(422, "Refund exceeds booking value")
    settings = await get_settings()
    if body.refund_amount > 0 and (settings.get("approvals") or {}).get("refunds", True) and not can(user, "shortstay", "a"):
        ap = {"id": new_id(), "kind": "booking_refund", "entity_type": "booking", "entity_id": bid,
              "summary": f"{b['code']}: cancel with refund {inr(body.refund_amount)}", "payload": body.model_dump(),
              "status": "pending", "requested_by": user["id"], "requested_by_name": user["name"],
              "reason": body.reason, "created_at": now_iso()}
        await db.approvals.insert_one(dict(ap))
        await notify_roles(["director", "super_admin"], "Approval needed: booking refund", ap["summary"],
                           "/erp/approvals", dedupe=f"ap:{ap['id']}")
        return {"approval_required": True, "approval": ap}
    return await apply_booking_cancel(b, body.model_dump(), user)


@router.post("/bookings/{bid}/settle")
async def settle_booking(bid: str, user=Depends(require("shortstay", "w"))):
    b = await _booking_for(user, bid)
    if b["status"] != "completed":
        raise HTTPException(422, "Only completed stays can be settled")
    if b.get("amounts_estimated"):
        raise HTTPException(422, "Enter the actual booking amounts from the platform before settling")
    r = await db.bookings.update_one({"id": bid, "settled": False}, {"$set": {"settled": True, "settled_at": now_iso(),
                                                                             "payout_status": "pending_manual_transfer"}})
    if not r.modified_count:
        raise HTTPException(409, "Booking already settled")
    o, br = b.get("owner_id"), b.get("branch_id")
    await post_ledger("shortstay_owner", "in", b["net_after_platform"], "booking", bid,
                      f"{b['code']} net booking proceeds (gross {inr(b['gross'])} less platform fee)", user, o, "booking_net", br)
    await post_ledger("shortstay_owner", "out", b["management_fee"], "booking", bid, f"{b['code']} management fee",
                      user, o, "mgmt_fee", br)
    await post_ledger("company", "in", b["management_fee"], "booking", bid, f"{b['code']} short-stay management fee",
                      user, o, "revenue:shortstay", br)
    await post_ledger("shortstay_owner", "out", b["operating_costs"], "booking", bid, f"{b['code']} operating costs",
                      user, o, "operating_costs", br)
    await audit(user, "booking_settled", "shortstay", bid, {"owner_payout": b["owner_payout"]})
    return {"ok": True, "owner_payout": b["owner_payout"], "management_fee": b["management_fee"]}
