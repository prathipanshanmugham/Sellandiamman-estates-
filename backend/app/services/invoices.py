"""Invoices and credit notes."""
from datetime import timedelta

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from app.core.access import home_branch
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.settings import get_settings
from app.domain.money import calc_invoice, fy
from app.services.ledger import post_ledger
from app.services.places import head_office_id


async def create_invoice_doc(data, user):
    s = await get_settings()
    try:
        calc = calc_invoice(data["lines"], s.get("gst_rate", 0), s.get("gst_enabled", False))
    except ValueError as e:
        raise HTTPException(422, str(e))
    if data.get("deal_id") and await db.invoices.find_one({"deal_id": data["deal_id"]}):
        raise HTTPException(409, "An invoice already exists for this deal")
    t = today_ist()
    inv = {"id": new_id(), "number": await next_code(f"inv-{fy(t)}", f"SE/{fy(t)}/", 4), "type": data["type"],
           "customer_name": data["customer_name"], "customer_phone": data.get("customer_phone"),
           "customer_gstin": data.get("customer_gstin"), **calc, "paid": 0.0, "credited": 0.0, "status": "issued",
           "issue_date": t.isoformat(), "due_date": (t + timedelta(days=int(s.get("invoice_due_days", 15)))).isoformat(),
           "deal_id": data.get("deal_id"), "booking_id": data.get("booking_id"), "owner_id": data.get("owner_id"),
           "customer_id": data.get("customer_id"),
           "branch_id": data.get("branch_id") or home_branch(user) or await head_office_id(),
           "notes": data.get("notes"), "created_by": user["id"], "created_at": now_iso()}
    try:
        await db.invoices.insert_one(dict(inv))
    except DuplicateKeyError:
        raise HTTPException(409, "An invoice already exists for this deal")
    await audit(user, "invoice_issued", "finance", inv["id"], {"total": inv["total"], "number": inv["number"]})
    return inv


async def apply_credit_note(inv, payload, user):
    amount = float(payload["amount"])
    used = "$credited" if payload.get("refund") else {"$add": ["$credited", "$paid"]}
    r = await db.invoices.update_one(
        {"id": inv["id"], "status": {"$ne": "void"},
         "$expr": {"$lte": [{"$add": [used, amount]}, {"$add": ["$total", 0.001]}]}},
        {"$inc": {"credited": amount}})
    if not r.modified_count:
        raise HTTPException(422, "Credit exceeds the invoice's outstanding amount")
    cn = {"id": new_id(), "number": await next_code("credit", "CN-", 5), "invoice_id": inv["id"], **payload,
          "by": user["id"], "created_at": now_iso()}
    await db.credit_notes.insert_one(dict(cn))
    if payload.get("refund"):
        await post_ledger("company", "out", amount, "credit_note", cn["id"], f"Refund {cn['number']} on {inv['number']}",
                          user, inv["customer_name"], "refund", inv.get("branch_id"))
        await db.invoices.update_one({"id": inv["id"]}, {"$inc": {"paid": -amount}})
    fresh = await db.invoices.find_one({"id": inv["id"]}, {"_id": 0})
    status = "paid" if fresh["paid"] + fresh["credited"] >= fresh["total"] - 0.001 else (
        "partially_paid" if fresh["paid"] > 0 else "issued")
    if fresh["credited"] >= fresh["total"] - 0.001 and fresh["paid"] <= 0.001:
        status = "credited"
    await db.invoices.update_one({"id": inv["id"]}, {"$set": {"status": status}})
    await audit(user, "credit_note", "finance", inv["id"], {"amount": amount, "refund": payload.get("refund")})
    return cn
