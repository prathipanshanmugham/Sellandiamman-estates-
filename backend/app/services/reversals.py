"""Putting right money that was recorded by mistake or did not arrive (a returned cheque). Reversing an entry in the
ledger also undoes what it stands for: the month, bill or invoice is unpaid again, the deposit is corrected."""
from fastapi import HTTPException

from app.core.access import can
from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id
from app.domain.money import rupees
from app.services.approvals import ask_approval
from app.services.bills import undo_bill_payment
from app.services.invoices import undo_payment
from app.services.ledger import reverse_entry, reverse_for
from app.services.rent import undo_rent

ELSEWHERE = {"work_order": "Reopen the repair job instead; that reverses the vendor payment.",
             "owner_statement": "Undo the owner's statement instead.",
             "investment": "Record this in the investor's page instead.",
             "booking": "Undo the stay's settlement on the booking instead."}


async def _undo_expense(eid, reason, user):
    e = await db.expenses.find_one({"id": eid}, {"_id": 0})
    if e and e.get("statement_id"):
        raise HTTPException(422, "The owner was already charged for this in a statement. Undo the statement first.")
    r = await db.expenses.update_one({"id": eid, "reversed": {"$ne": True}}, {"$set": {
        "reversed": True, "reversed_on": today_str(), "reversed_reason": reason, "reversed_by": user["name"]}})
    if not r.modified_count:
        raise HTTPException(409, "This expense was already taken back")
    await audit(user, "expense_reversed", "finance", eid, {"reason": reason})


async def _undo_deposit(mid, reason, user):
    m = await db.deposit_movements.find_one({"id": mid}, {"_id": 0})
    if not m or m.get("kind") in ("used", "returned"):
        raise HTTPException(422, "This deposit was used for rent or a bill. Take that receipt back instead.")
    sign = -1 if m["direction"] == "in" else 1
    guard = {"deposit_held": {"$gte": m["amount"] - 0.001}} if sign < 0 else {}
    r = await db.leases.update_one({"id": m["lease_id"], **guard}, {"$inc": {"deposit_held": sign * m["amount"]}})
    if not r.modified_count:
        raise HTTPException(422, "Part of this deposit was already given back or used")
    await db.deposit_movements.update_one({"id": mid}, {"$set": {"reversed": True, "reversed_reason": reason}})
    await db.deposit_movements.insert_one({"id": new_id(), "lease_id": m["lease_id"], "amount": m["amount"], "direction": "out" if sign < 0 else "in",
                                           "reason": f"Taken back: {reason}", "kind": "reversal", "undoes": mid, "idempotency_key": new_id(),
                                           "by": user["id"], "by_name": user.get("name"), "created_at": now_iso()})


async def undo(entry, reason, user):
    """Reverses a ledger entry together with the record behind it."""
    kind, rid = entry["ref_type"], entry["ref_id"]
    if entry.get("reversed") or entry.get("reversal_of"):
        raise HTTPException(409, "Entry is already reversed or is itself a reversal")
    if kind in ELSEWHERE:
        raise HTTPException(422, ELSEWHERE[kind])
    if kind == "rent" and (p := await db.rent_payments.find_one({"id": rid}, {"_id": 0})):
        await undo_rent(p, reason, user)
    elif kind == "charge" and (p := await db.charge_payments.find_one({"id": rid}, {"_id": 0})):
        await undo_bill_payment(p, reason, user)
    elif kind == "payment" and (p := await db.payments.find_one({"id": rid}, {"_id": 0})):
        await undo_payment(p, reason, user)
    elif kind == "invoice":  # receipts posted by earlier versions carry the invoice, and the receipt number in the text
        p = next((x for x in await db.payments.find({"invoice_id": rid, "reversed": {"$ne": True}}, {"_id": 0}).to_list(100)
                  if x.get("receipt_no") and x["receipt_no"] in entry["description"]), None)
        if p:
            await undo_payment(p, reason, user)
        return await reverse_entry(entry, reason, user)
    elif kind == "expense":
        await _undo_expense(rid, reason, user)
    elif kind == "deposit":
        await _undo_deposit(rid, reason, user)
    elif kind == "lease" and entry["ledger"] == "deposits":  # deposits posted by earlier versions carry the lease
        m = await db.deposit_movements.find_one({"lease_id": rid, "amount": entry["amount"], "direction": entry["direction"], "reversed": {"$ne": True}},
                                                {"_id": 0, "id": 1}, sort=[("created_at", -1)])
        if m:
            await _undo_deposit(m["id"], reason, user)
        return await reverse_entry(entry, reason, user)
    else:
        return await reverse_entry(entry, reason, user)
    return next((e for e in await reverse_for(kind, rid, reason, user) if e), None)


async def undo_or_ask(entry, reason, user):
    """Directors reverse at once; anyone else sends it to them for approval."""
    if can(user, "finance", "a"):
        return {"approval_required": False, "entry": await undo(entry, reason, user)}
    return await ask_approval("ledger_reversal", "ledger", entry["id"], f"Take back {entry['code']}: {entry['description']} ({rupees(entry['amount'])})",
                              {"reason": reason}, user, reason)


async def entry_for(ref_type, ref_id):
    e = await db.ledger_entries.find_one({"ref_type": ref_type, "ref_id": ref_id, "reversed": False, "reversal_of": None}, {"_id": 0})
    if not e:
        raise HTTPException(409, "This was already taken back")
    return e
