"""Requests that need a second person."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import can, staff_user
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.config import logger
from app.core.db import db
from app.core.notify import notify
from app.core.paging import Page, find_page, paging
from app.services.approvals import KINDS
from app.services.deals import apply_commission
from app.services.invoices import apply_credit_note
from app.services.reversals import undo
from app.services.stays import apply_booking_cancel

router = APIRouter()


class DecideIn(BaseModel):
    approve: bool
    note: Optional[str] = Field(None, max_length=500)


def _may_decide(user):
    return [k for k, (area, right, _) in KINDS.items() if can(user, area, right)]


@router.get("/approvals")
async def list_approvals(status: Optional[str] = None, page: Page = Depends(paging), user=Depends(staff_user)):
    """Requests this person may decide, and their own."""
    f = {"$or": [{"kind": {"$in": _may_decide(user)}}, {"requested_by": user["id"]}]}
    if status:
        f["status"] = status
    out = await find_page("approvals", f, page)
    mine = _may_decide(user)
    for a in out["items"]:
        a["can_decide"] = a["status"] in ("pending", "failed") and a["kind"] in mine and a["requested_by"] != user["id"]
    return out


async def _carry_out(ap, user):
    """Does what was asked for, on the records as they are now."""
    coll = {"commission_change": "deals", "ledger_reversal": "ledger_entries", "credit_note": "invoices", "booking_refund": "bookings"}[ap["kind"]]
    rec = await db[coll].find_one({"id": ap["entity_id"]}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "The record is no longer there")
    if ap["kind"] == "commission_change":
        if rec["stage"] in ("won", "cancelled"):
            raise HTTPException(422, "The deal was closed meanwhile, so its commission can no longer change")
        await apply_commission(rec, ap["payload"], user)
    elif ap["kind"] == "ledger_reversal":
        await undo(rec, ap["payload"]["reason"], user)
    elif ap["kind"] == "credit_note":
        await apply_credit_note(rec, ap["payload"], user)
    else:
        await apply_booking_cancel(rec, ap["payload"], user)


@router.post("/approvals/{aid}/decide")
async def decide(aid: str, body: DecideIn, user=Depends(staff_user)):
    ap = await db.approvals.find_one({"id": aid}, {"_id": 0})
    if not ap:
        raise HTTPException(404, "Approval not found")
    if ap["kind"] not in _may_decide(user):
        raise HTTPException(403, "Your role does not decide this approval")
    if ap["requested_by"] == user["id"]:
        raise HTTPException(403, "You cannot approve your own request")
    done = {"decided_by": user["id"], "decided_by_name": user["name"], "decided_at": now_iso(), "decision_note": body.note}
    r = await db.approvals.update_one({"id": aid, "status": {"$in": ["pending", "failed"]}},
                                      {"$set": {**done, "status": "approved" if body.approve else "rejected"}})
    if not r.modified_count:
        raise HTTPException(409, "This was decided already")
    if body.approve:
        try:
            await _carry_out(ap, user)
        except HTTPException as e:
            await db.approvals.update_one({"id": aid}, {"$set": {"status": "failed", "decision_note": e.detail}})
            raise
        except Exception:
            logger.exception("Approval %s could not be carried out", aid)
            await db.approvals.update_one({"id": aid}, {"$set": {"status": "failed", "decision_note": "It could not be carried out"}})
            raise HTTPException(500, "It could not be carried out. The request is still open; please try again.")
    await audit(user, f"approval_{'approved' if body.approve else 'rejected'}", "approvals", aid, {"kind": ap["kind"]})
    await notify([ap["requested_by"]], f"Your request was {'approved' if body.approve else 'rejected'}",
                 ap["summary"] + (f" · {body.note}" if body.note else ""), "/erp/approvals", dedupe=f"apd:{aid}")
    return {"ok": True}
