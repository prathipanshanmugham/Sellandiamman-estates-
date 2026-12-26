"""Short-stay bookings."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import can, require, scope
from app.core.clock import days_between, now_iso, today_str
from app.core.db import db
from app.core.paging import Page, find_page, paging
from app.core.settings import get_settings_cached
from app.core.text import DATE, contains, given
from app.domain.money import rupees
from app.domain.stays import PLATFORMS
from app.services import stays as S
from app.services.approvals import ask_approval

router = APIRouter()


class BookingPatch(BaseModel):
    guest_name: Optional[str] = Field(None, min_length=2, max_length=120)
    guest_phone: Optional[str] = None
    guest_email: Optional[str] = Field(None, max_length=120)
    guests: Optional[int] = Field(None, ge=1, le=50)
    check_in: Optional[str] = Field(None, pattern=DATE)
    check_out: Optional[str] = Field(None, pattern=DATE)
    nightly_rate: Optional[float] = Field(None, gt=0)
    room_total: Optional[float] = Field(None, gt=0)
    discount: Optional[float] = Field(None, ge=0)
    cleaning_fee: Optional[float] = Field(None, ge=0)
    platform: Optional[str] = Field(None, pattern=r"^(" + "|".join(PLATFORMS) + r")$")
    platform_fee: Optional[float] = Field(None, ge=0)
    operating_costs: Optional[float] = Field(None, ge=0)
    mgmt_fee_pct: Optional[float] = Field(None, ge=0, le=100)
    source_ref: Optional[str] = Field(None, max_length=120)
    notes: Optional[str] = Field(None, max_length=2000)


class StatusIn(BaseModel):
    status: str = Field(max_length=20)
    reason: Optional[str] = Field(None, max_length=300)
    kept_amount: Optional[float] = Field(None, ge=0)  # money kept from a guest who never came


class CancelBookingIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    refund_amount: float = Field(0, ge=0)
    kept_amount: float = Field(0, ge=0)


class NoteIn(BaseModel):
    note: str = Field(min_length=1, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


def _groups(today):
    return {"upcoming": {"status": "confirmed", "check_in": {"$gte": today}}, "staying": {"status": "checked_in"},
            "arriving": {"status": "confirmed", "check_in": {"$lte": today}}, "leaving": {"status": "checked_in", "check_out": {"$lte": today}},
            "requested": {"status": "requested"}, "conflict": {"status": "conflict"},
            "needs_details": {"needs_details": True, "status": {"$in": ["confirmed", "checked_in", "completed", "conflict"]}},
            "to_settle": {"settled": False, "$or": [{"status": "completed"}, {"status": {"$in": ["no_show", "cancelled"]}, "kept_amount": {"$gt": 0}}]},
            "past": {"status": {"$in": ["completed", "no_show"]}}, "cancelled": {"status": {"$in": ["cancelled", "declined"]}}}


@router.get("/bookings")
async def list_bookings(status: Optional[str] = None, property_id: Optional[str] = None, platform: Optional[str] = None, q: Optional[str] = None,
                        frm: Optional[str] = None, to: Optional[str] = None, page: Page = Depends(paging), user=Depends(require("shortstay", "r"))):
    """status: upcoming, staying, arriving, leaving, requested, conflict, needs_details, to_settle, past, cancelled, all, or one exact status."""
    status = None if status == "all" else status
    base, groups = scope(user, "shortstay"), _groups(today_str())
    f = {**base, **(groups.get(status) or ({"status": status} if status else {})), **given(property_id=property_id, platform=platform)}
    if frm or to:
        f.setdefault("check_in", {}).update(days_between(frm, to))
    if q:
        text = [{k: contains(q)} for k in ("code", "guest_name", "property_title", "source_ref", *(["guest_phone"] if can(user, "shortstay", "w") else []))]
        f = {"$and": [f, {"$or": text}]}
    first = 1 if status in ("upcoming", "arriving", "staying", "leaving", "requested") else -1
    out = await find_page("bookings", f, page, {"issues": 0}, (("check_in", first), ("created_at", -1)))
    counts = {k: await db.bookings.count_documents({**base, **groups[k]}) for k in ("upcoming", "staying", "arriving", "leaving", "requested", "conflict",
                                                                                   "needs_details", "to_settle")}
    return {**out, "items": [S.booking_view(user, b) for b in out["items"]], "counts": counts}


@router.get("/bookings/{bid}")
async def get_booking(bid: str, user=Depends(require("shortstay", "r"))):
    b = S.booking_view(user, await S.booking_or_404(bid, user))
    return {**b, "can_settle": S.can_settle(b)}


@router.post("/bookings")
async def create_booking(body: S.BookingIn, user=Depends(require("shortstay", "w"))):
    if not body.guest_phone:
        raise HTTPException(422, "Enter the guest's mobile number")
    return await S.make_booking(body, user)


@router.patch("/bookings/{bid}")
async def edit_booking(bid: str, body: BookingPatch, user=Depends(require("shortstay", "w"))):
    """Guest, money and (for our own bookings) dates. Calendar sync only brings the dates of platform bookings."""
    return await S.change_booking(await S.booking_or_404(bid, user), body.model_dump(exclude_unset=True), user)


@router.patch("/bookings/{bid}/status")
async def booking_status(bid: str, body: StatusIn, user=Depends(require("shortstay", "w"))):
    b = await S.move_booking(await S.booking_or_404(bid, user), body.status, body.model_dump(), user)
    return {"ok": True, "status": b["status"], "check_out": b["check_out"]}


@router.post("/bookings/{bid}/issues")
async def booking_issue(bid: str, body: NoteIn, user=Depends(require("shortstay", "w"))):
    await S.booking_or_404(bid, user)
    await db.bookings.update_one({"id": bid}, {"$push": {"issues": {"at": now_iso(), "by": user["name"], "note": body.note}}})
    return {"ok": True}


@router.post("/bookings/{bid}/cancel")
async def cancel_booking(bid: str, body: CancelBookingIn, user=Depends(require("shortstay", "w"))):
    b = await S.booking_or_404(bid, user)
    if body.refund_amount + body.kept_amount > b["gross"] + 0.001:
        raise HTTPException(422, "That is more than the booking was worth")
    needs = ((await get_settings_cached()).get("approvals") or {}).get("refunds", True)
    if body.refund_amount > 0 and needs and not can(user, "shortstay", "a"):
        return await ask_approval("booking_refund", "booking", bid, f"{b['code']}: cancel with refund {rupees(body.refund_amount)}",
                                  body.model_dump(), user, body.reason)
    return await S.apply_booking_cancel(b, body.model_dump(), user)


@router.post("/bookings/{bid}/settle")
async def settle_booking(bid: str, user=Depends(require("shortstay", "w"))):
    b = await S.booking_or_404(bid, user)
    await S.settle(b, user)
    return {"ok": True, "owner_payout": b["owner_payout"], "management_fee": b["management_fee"]}


@router.post("/bookings/{bid}/undo-settlement")
async def undo_settlement(bid: str, body: ReasonIn, user=Depends(require("finance", "w"))):
    await S.undo_settlement(await S.booking_or_404(bid, user), body.reason, user)
    return {"ok": True}
