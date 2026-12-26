"""Invoices, receipts for them, and credit notes. What is paid and credited is moved in one step on the invoice, only
if it still fits, so two people recording at once cannot overpay it."""
from datetime import timedelta

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from app.core.access import home_branch, reach
from app.core.audit import audit
from app.core.clock import now_iso, today_ist, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.once import only_once
from app.core.settings import get_settings_cached
from app.domain.money import calc_invoice, fy, r2
from app.services.ledger import post_ledger
from app.services.places import head_office_id

OPEN = ("issued", "partially_paid")


async def invoice_or_404(iid, user):
    inv = await db.invoices.find_one({"id": iid, **reach(user, "finance")}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return inv


def invoice_view(inv, today=None):
    left = 0.0 if inv["status"] in ("void", "credited") else r2(inv["total"] - inv["paid"] - (inv.get("credited") or 0))
    return {**inv, "balance": left, "overdue": inv["status"] in OPEN and inv["due_date"] < (today or today_str())}


async def create_invoice_doc(data, user):
    s = await get_settings_cached()
    try:
        calc = calc_invoice(data["lines"], s.get("gst_rate", 0), s.get("gst_enabled", False))
    except ValueError as e:
        raise HTTPException(422, str(e))
    if calc["total"] <= 0:
        raise HTTPException(422, "An invoice needs an amount above zero")
    t = today_ist()
    async with only_once(f"invoice:deal:{data['deal_id']}" if data.get("deal_id") else f"invoice:{new_id()}", "An invoice already exists for this deal"):
        inv = {"id": new_id(), "number": await next_code(f"inv-{fy(t)}", f"SE/{fy(t)}/", 4), "type": data["type"],
               "customer_name": data["customer_name"], "customer_phone": data.get("customer_phone"),
               "customer_gstin": (data.get("customer_gstin") or "").strip().upper() or None, **calc, "paid": 0.0, "credited": 0.0, "status": "issued",
               "issue_date": t.isoformat(), "due_date": (t + timedelta(days=int(s.get("invoice_due_days", 15)))).isoformat(),
               "deal_id": data.get("deal_id"), "booking_id": data.get("booking_id"), "owner_id": data.get("owner_id"),
               "customer_id": data.get("customer_id"), "branch_id": data.get("branch_id") or home_branch(user) or await head_office_id(),
               "notes": data.get("notes"), "created_by": user["id"], "created_at": now_iso()}
        try:
            await db.invoices.insert_one(dict(inv))
        except DuplicateKeyError:
            raise HTTPException(409, "An invoice already exists for this deal")
    await audit(user, "invoice_issued", "finance", inv["id"], {"total": inv["total"], "number": inv["number"]})
    return inv


def _status(inv):
    if inv["credited"] >= inv["total"] - 0.001 and inv["paid"] <= 0.001:
        return "credited"
    if inv["paid"] + inv["credited"] >= inv["total"] - 0.001:
        return "paid"
    return "partially_paid" if inv["paid"] > 0 else "issued"


async def _move(iid, check, paid=0.0, credited=0.0):
    """Changes paid / credited together, only on the figures that were read. Paid goes below zero when a payment bounces
    after part of it was given back: then that part is owed to us as well."""
    for _ in range(5):
        inv = await db.invoices.find_one({"id": iid}, {"_id": 0})
        check(inv)
        new = {**inv, "paid": r2(inv["paid"] + paid), "credited": max(0.0, r2(inv["credited"] + credited))}
        new["status"] = _status(new)
        r = await db.invoices.update_one({"id": iid, "paid": inv["paid"], "credited": inv["credited"], "status": inv["status"]},
                                         {"$set": {k: new[k] for k in ("paid", "credited", "status")}})
        if r.matched_count:
            return new
    raise HTTPException(409, "Someone else is changing this invoice. Please try again.")


async def _post(inv, amount, direction, ref_type, ref_id, text, user, account):
    """Money for an invoice: our income, and the GST in it, which is not ours to keep."""
    tax = r2(amount * inv["tax"] / inv["total"]) if inv.get("tax") else 0.0
    await post_ledger("company", direction, r2(amount - tax), ref_type, ref_id, text, user, inv["customer_name"], account, inv.get("branch_id"))
    if tax:
        await post_ledger("company", direction, tax, ref_type, ref_id, f"GST in: {text}", user, inv["customer_name"], "gst:output", inv.get("branch_id"))


async def receive_payment(inv, data, user):
    amount = r2(data["amount"])
    if data["date"] > today_str():
        raise HTTPException(422, "The date received cannot be in the future")
    if await db.payments.find_one({"idempotency_key": data["idempotency_key"]}, {"_id": 0, "id": 1}):
        raise HTTPException(409, "This payment was already recorded")

    def fits(i):
        if i["status"] not in OPEN or i["paid"] + i["credited"] + amount > i["total"] + 0.001:
            raise HTTPException(422, "That is more than is still to pay on this invoice")
    async with only_once(f"payment:{data['idempotency_key']}", "This payment was already recorded"):
        fresh = await _move(inv["id"], fits, paid=amount)
        pay = {"id": new_id(), "receipt_no": await next_code("receipt", "RCPT-", 5), "invoice_id": inv["id"], "invoice_number": inv["number"],
               "customer_name": inv["customer_name"], "branch_id": inv.get("branch_id"), "type": inv["type"], **data, "amount": amount,
               "recorded_by": user["id"], "created_at": now_iso()}
        await db.payments.insert_one(dict(pay))
        await _post(inv, amount, "in", "payment", pay["id"], f"Receipt {pay['receipt_no']} against {inv['number']}", user, f"revenue:{inv['type']}")
    await audit(user, "payment_recorded", "finance", inv["id"], {"amount": amount, "receipt": pay["receipt_no"]})
    return {**pay, "invoice_status": fresh["status"]}


async def undo_payment(p, reason, user):
    """Takes a receipt back (cheque returned, entered by mistake): the invoice is due again."""
    r = await db.payments.update_one({"id": p["id"], "reversed": {"$ne": True}}, {"$set": {
        "reversed": True, "reversed_on": today_str(), "reversed_reason": reason, "reversed_by": user["name"]}})
    if not r.modified_count:
        raise HTTPException(409, "This receipt was already taken back")
    await _move(p["invoice_id"], lambda i: None, paid=-p["amount"])
    await audit(user, "payment_reversed", "finance", p["invoice_id"], {"receipt": p["receipt_no"], "amount": p["amount"], "reason": reason})


async def apply_credit_note(inv, payload, user):
    """Lowers what a customer owes, or (refund) gives back money already received."""
    amount, refund = r2(payload["amount"]), bool(payload.get("refund"))

    def fits(i):
        if i["status"] == "void":
            raise HTTPException(422, "This invoice was cancelled")
        if refund and amount > i["paid"] + 0.001:
            raise HTTPException(422, "Refund exceeds amount paid")
        if not refund and i["paid"] + i["credited"] + amount > i["total"] + 0.001:
            raise HTTPException(422, "That is more than is still to pay on this invoice")
    await _move(inv["id"], fits, paid=-amount if refund else 0.0, credited=amount)
    cn = {"id": new_id(), "number": await next_code("credit", "CN-", 5), "invoice_id": inv["id"], "invoice_number": inv["number"], **payload,
          "amount": amount, "by": user["id"], "by_name": user["name"], "created_at": now_iso()}
    await db.credit_notes.insert_one(dict(cn))
    if refund:
        await _post(inv, amount, "out", "credit_note", cn["id"], f"Refund {cn['number']} on {inv['number']}", user, "refund")
    await audit(user, "credit_note", "finance", inv["id"], {"amount": amount, "refund": refund})
    return cn
