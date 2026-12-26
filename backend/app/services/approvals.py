"""Requests that need a second person: made here, decided on the Approvals screen."""
from fastapi import HTTPException

from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify_roles

# kind: (area, right needed to decide, title of the notification)
KINDS = {"commission_change": ("deals", "a", "commission change"), "ledger_reversal": ("finance", "a", "taking a posting back"),
         "credit_note": ("finance", "a", "credit note / refund"), "booking_refund": ("shortstay", "a", "guest refund")}


async def ask_approval(kind, entity_type, entity_id, summary, payload, user, reason=None):
    """Records the request and tells the directors. The same thing cannot be asked twice while it waits."""
    if await db.approvals.find_one({"kind": kind, "entity_id": entity_id, "status": "pending"}, {"_id": 0, "id": 1}):
        raise HTTPException(409, "This is already waiting for approval")
    ap = {"id": new_id(), "kind": kind, "entity_type": entity_type, "entity_id": entity_id, "summary": summary, "payload": payload,
          "status": "pending", "requested_by": user["id"], "requested_by_name": user["name"], "reason": reason, "created_at": now_iso()}
    await db.approvals.insert_one(dict(ap))
    await notify_roles(["director", "super_admin"], f"Approval needed: {KINDS[kind][2]}", summary, "/erp/approvals", dedupe=f"ap:{ap['id']}")
    return {"approval_required": True, "approval": ap}
