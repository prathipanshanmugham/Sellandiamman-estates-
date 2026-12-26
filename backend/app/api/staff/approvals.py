"""Requests that need a second person."""
from fastapi import APIRouter, Depends, HTTPException

from app.core.access import can, staff_user
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.notify import notify
from app.services.deals import apply_commission
from app.services.invoices import apply_credit_note
from app.services.ledger import do_reverse
from app.services.stays import apply_booking_cancel

router = APIRouter()
APPROVAL_PERM = {"commission_change": ("deals", "a"), "ledger_reversal": ("finance", "a"),
                 "credit_note": ("finance", "a"), "booking_refund": ("shortstay", "a")}


@router.get("/approvals")
async def list_approvals(user=Depends(staff_user)):
    kinds = [k for k, (m, a) in APPROVAL_PERM.items() if can(user, m, a)]
    f = {"$or": [{"kind": {"$in": kinds}}, {"requested_by": user["id"]}]}
    return await db.approvals.find(f, {"_id": 0}).sort("created_at", -1).to_list(500)


@router.post("/approvals/{aid}/decide")
async def decide(aid: str, body: dict, user=Depends(staff_user)):
    ap = await db.approvals.find_one({"id": aid}, {"_id": 0})
    if not ap:
        raise HTTPException(404, "Approval not found")
    m, a = APPROVAL_PERM[ap["kind"]]
    if not can(user, m, a):
        raise HTTPException(403, "You are not authorised to decide this approval")
    if ap["requested_by"] == user["id"]:
        raise HTTPException(403, "You cannot approve your own request")
    approve = bool(body.get("approve"))
    r = await db.approvals.update_one({"id": aid, "status": "pending"}, {"$set": {
        "status": "approved" if approve else "rejected", "decided_by": user["id"], "decided_by_name": user["name"],
        "decided_at": now_iso(), "decision_note": body.get("note")}})
    if not r.modified_count:
        raise HTTPException(409, "Already decided")
    if approve:
        try:
            if ap["kind"] == "commission_change":
                deal = await db.deals.find_one({"id": ap["entity_id"]}, {"_id": 0})
                await apply_commission(deal, ap["payload"], user)
            elif ap["kind"] == "ledger_reversal":
                e = await db.ledger_entries.find_one({"id": ap["entity_id"]}, {"_id": 0})
                await do_reverse(e, ap["payload"]["reason"], user)
            elif ap["kind"] == "credit_note":
                inv = await db.invoices.find_one({"id": ap["entity_id"]}, {"_id": 0})
                await apply_credit_note(inv, ap["payload"], user)
            elif ap["kind"] == "booking_refund":
                b = await db.bookings.find_one({"id": ap["entity_id"]}, {"_id": 0})
                await apply_booking_cancel(b, ap["payload"], user)
        except HTTPException as e:
            await db.approvals.update_one({"id": aid}, {"$set": {"status": "failed", "decision_note": e.detail}})
            raise
        except Exception:
            await db.approvals.update_one({"id": aid}, {"$set": {"status": "failed", "decision_note": "Action failed"}})
            raise HTTPException(500, "Approval recorded but the action failed; please retry")
    await audit(user, f"approval_{'approved' if approve else 'rejected'}", "approvals", aid, {"kind": ap["kind"]})
    await notify([ap["requested_by"]], f"Your request was {'approved' if approve else 'rejected'}", ap["summary"],
                 "/erp/approvals", dedupe=f"apd:{aid}")
    return {"ok": True}
