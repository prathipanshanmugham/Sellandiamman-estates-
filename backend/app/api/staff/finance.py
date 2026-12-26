"""Invoices, receipts, expenses and the ledger."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.access import branch_filter, can, home_branch, reach, require, scope, takes_money
from app.core.audit import audit
from app.core.clock import days_between, now_iso, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.paging import Page, find_page, paging
from app.core.text import DATE, MaybeDay, one_of, search, tidy_phones
from app.documents.invoices import invoice_pdf_bytes, receipt_pdf_bytes
from app.domain.money import INV_TYPES, r2, rupees
from app.domain.rent import LEDGERS
from app.services.approvals import ask_approval
from app.services.customers import customer_named
from app.services.invoices import OPEN, apply_credit_note, create_invoice_doc, invoice_or_404, invoice_view, receive_payment
from app.services.ledger import post_ledger
from app.services.people import check_our_branch, there
from app.services.places import head_office_id
from app.services.rent import lease_or_404
from app.services.reversals import entry_for, undo_or_ask

router = APIRouter()


class LineIn(BaseModel):
    description: str = Field(min_length=2, max_length=300)
    qty: float = Field(1, gt=0)
    rate: float = Field(ge=0)


class InvoiceIn(BaseModel):
    type: str = Field(pattern=one_of(*INV_TYPES))
    customer_name: str = Field(min_length=2, max_length=150)
    customer_phone: Optional[str] = None
    customer_gstin: Optional[str] = Field(None, max_length=15)
    customer_id: Optional[str] = None
    branch_id: Optional[str] = None
    lines: List[LineIn]
    notes: Optional[str] = Field(None, max_length=2000)


class PaymentIn(BaseModel):
    amount: float = Field(gt=0)
    method: str = Field(pattern=r"^(cash|upi|bank_transfer|cheque|card)$")
    reference: Optional[str] = Field(None, max_length=100)
    date: str = Field(pattern=DATE)
    idempotency_key: str = Field(min_length=8, max_length=80)


class CreditIn(BaseModel):
    amount: float = Field(gt=0)
    reason: str = Field(min_length=3, max_length=500)
    refund: bool = False


class ReverseIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class ExpenseIn(BaseModel):
    date: str = Field(pattern=DATE)
    category: str = Field(min_length=2, max_length=60)
    description: str = Field(min_length=2, max_length=300)
    amount: float = Field(gt=0)
    gst_amount: float = Field(0, ge=0)
    vendor: Optional[str] = Field(None, max_length=120)
    bill_ref: Optional[str] = Field(None, max_length=80)
    paid_from: str = Field("company", pattern=r"^(company|owner_funds)$")
    owner_id: Optional[str] = None
    property_id: Optional[str] = None
    branch_id: Optional[str] = None


# ---------------- Invoices ----------------
@router.get("/invoices")
async def list_invoices(status: Optional[str] = None, type: Optional[str] = None, q: Optional[str] = None, frm: MaybeDay = None,
                        to: MaybeDay = None, page: Page = Depends(paging), user=Depends(require("finance", "r"))):
    """status: open, overdue, or one of issued, partially_paid, paid, credited."""
    today, f = today_str(), scope(user, "finance")
    if status in ("open", "overdue"):
        f["status"] = {"$in": list(OPEN)}
        if status == "overdue":
            f["due_date"] = {"$lt": today}
    elif status and status != "all":
        f["status"] = status
    if type:
        f["type"] = type
    if frm or to:
        f["issue_date"] = days_between(frm, to)
    f = search(f, q, "number", "customer_name", "customer_phone")
    out = await find_page("invoices", f, page, {"lines": 0}, (("issue_date", -1), ("created_at", -1)))
    due = await db.invoices.aggregate([{"$match": {**scope(user, "finance"), "status": {"$in": list(OPEN)}}}, {"$group": {
        "_id": {"$lt": ["$due_date", today]}, "left": {"$sum": {"$subtract": ["$total", {"$add": ["$paid", "$credited"]}]}}}}]).to_list(2)
    left = {d["_id"]: d["left"] for d in due}
    return {**out, "items": [invoice_view(i, today) for i in out["items"]], "owed": r2(sum(left.values())), "overdue": r2(left.get(True, 0))}


@router.post("/invoices")
async def new_invoice(body: InvoiceIn, user=Depends(require("finance", "w"))):
    if body.type not in INV_TYPES:
        raise HTTPException(422, "Choose what the invoice is for")
    await check_our_branch(user, body.branch_id)
    return await create_invoice_doc({**tidy_phones(body.model_dump(), "customer_phone"), "customer_id": await customer_named(body.customer_id)}, user)


@router.get("/invoices/{iid}")
async def get_invoice(iid: str, user=Depends(require("finance", "r"))):
    inv = invoice_view(await invoice_or_404(iid, user))
    inv["payments"] = await db.payments.find({"invoice_id": iid}, {"_id": 0}).sort("date", -1).to_list(200)
    inv["credit_notes"] = await db.credit_notes.find({"invoice_id": iid}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return inv


@router.post("/invoices/{iid}/payments")
async def record_payment(iid: str, body: PaymentIn, user=Depends(require("finance", "w"))):
    return await receive_payment(await invoice_or_404(iid, user), body.model_dump(), user)


@router.post("/invoices/{iid}/credit-note")
async def credit_note(iid: str, body: CreditIn, user=Depends(require("finance", "w"))):
    inv = await invoice_or_404(iid, user)
    if body.refund and body.amount > inv["paid"] + 0.001:
        raise HTTPException(422, "That is more than was paid")
    if can(user, "finance", "a"):
        return {"approval_required": False, "credit_note": await apply_credit_note(inv, body.model_dump(), user)}
    return await ask_approval("credit_note", "invoice", iid, f"Invoice {inv['number']}: {'give back' if body.refund else 'take off'} {rupees(body.amount)}",
                              body.model_dump(), user, body.reason)


@router.get("/invoices/{iid}/pdf")
async def invoice_pdf(iid: str, user=Depends(require("finance", "r"))):
    inv = await invoice_or_404(iid, user)
    return Response(await invoice_pdf_bytes(inv), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={inv['number'].replace('/', '-')}.pdf"})


@router.get("/payments/{pid}/receipt.pdf")
async def receipt_pdf(pid: str, user=Depends(require("finance", "r"))):
    p = await db.payments.find_one({"id": pid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Payment not found")
    inv = await invoice_or_404(p["invoice_id"], user)
    return Response(await receipt_pdf_bytes(p, inv), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={p['receipt_no']}.pdf"})


# ---------------- Taking back what was recorded by mistake ----------------
@router.post("/payments/{pid}/reverse")
async def reverse_payment(pid: str, body: ReverseIn, user=Depends(require("finance", "w"))):
    p = await db.payments.find_one({"id": pid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Payment not found")
    await invoice_or_404(p["invoice_id"], user)
    e = await db.ledger_entries.find_one({"ref_type": {"$in": ["payment", "invoice"]}, "ref_id": {"$in": [pid, p["invoice_id"]]}, "reversed": False,
                                          "reversal_of": None, "description": {"$regex": p["receipt_no"]}}, {"_id": 0})
    if not e or p.get("reversed"):
        raise HTTPException(409, "This was already taken back")
    return await undo_or_ask(e, body.reason, user)


@router.post("/rent-payments/{pid}/reverse")
async def reverse_rent(pid: str, body: ReverseIn, user=Depends(takes_money)):
    p = await db.rent_payments.find_one({"id": pid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Payment not found")
    await lease_or_404(p["lease_id"], user, {"_id": 0, "id": 1})
    return await undo_or_ask(await entry_for("rent", pid), body.reason, user)


@router.post("/charge-payments/{pid}/reverse")
async def reverse_bill_payment(pid: str, body: ReverseIn, user=Depends(takes_money)):
    p = await db.charge_payments.find_one({"id": pid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Payment not found")
    await lease_or_404(p["lease_id"], user, {"_id": 0, "id": 1})
    if p["mode"] == "direct":  # paid straight to the provider: nothing was posted in our books
        from app.services.bills import undo_bill_payment
        await undo_bill_payment(p, body.reason, user)
        return {"approval_required": False, "entry": None}
    return await undo_or_ask(await entry_for("charge", pid), body.reason, user)


@router.post("/expenses/{eid}/reverse")
async def reverse_expense(eid: str, body: ReverseIn, user=Depends(require("finance", "w"))):
    if not await db.expenses.find_one({"id": eid, **reach(user, "finance")}, {"_id": 0, "id": 1}):
        raise HTTPException(404, "Expense not found")
    return await undo_or_ask(await entry_for("expense", eid), body.reason, user)


@router.post("/ledger/{eid}/reverse")
async def reverse(eid: str, body: ReverseIn, user=Depends(require("finance", "w"))):
    e = await db.ledger_entries.find_one({"id": eid, **branch_filter(user)}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Entry not found")
    return await undo_or_ask(e, body.reason, user)


# ---------------- Ledger ----------------
@router.get("/ledger")
async def ledger(ledger: Optional[str] = None, ref_id: Optional[str] = None, account: Optional[str] = None, q: Optional[str] = None,
                 frm: MaybeDay = None, to: MaybeDay = None, page: Page = Depends(paging), user=Depends(require("finance", "r"))):
    f = branch_filter(user)
    for k, v in (("ledger", ledger), ("ref_id", ref_id), ("account", account)):
        if v:
            f[k] = v
    if frm or to:
        f["day"] = days_between(frm, to)
    f = search(f, q, "description", "code")
    out = await find_page("ledger_entries", f, page, sort=(("posted_at", -1), ("code", -1)))
    sums = {s["_id"]: s["t"] for s in await db.ledger_entries.aggregate([{"$match": f}, {"$group": {"_id": "$direction", "t": {"$sum": "$amount"}}}]).to_list(2)}
    return {**out, "in": r2(sums.get("in", 0)), "out": r2(sums.get("out", 0))}


@router.get("/ledger/balances")
async def balances(user=Depends(require("finance", "r"))):
    rows = await db.ledger_entries.aggregate([{"$match": branch_filter(user)},
                                              {"$group": {"_id": {"l": "$ledger", "d": "$direction"}, "t": {"$sum": "$amount"}}}]).to_list(50)
    out = {k: {"name": v, "in": 0.0, "out": 0.0, "balance": 0.0} for k, v in LEDGERS.items()}
    for r in rows:
        o = out.setdefault(r["_id"]["l"], {"name": r["_id"]["l"], "in": 0.0, "out": 0.0, "balance": 0.0})
        o[r["_id"]["d"]] = r2(r["t"])
    for o in out.values():
        o["balance"] = r2(o["in"] - o["out"])
    return out


# ---------------- Expenses ----------------
@router.get("/expenses")
async def list_expenses(category: Optional[str] = None, q: Optional[str] = None, frm: MaybeDay = None, to: MaybeDay = None,
                        page: Page = Depends(paging), user=Depends(require("finance", "r"))):
    f = scope(user, "finance")
    if category:
        f["category"] = category
    if frm or to:
        f["date"] = days_between(frm, to)
    f = search(f, q, "description", "vendor", "code", "bill_ref", "category")
    out = await find_page("expenses", f, page, sort=(("date", -1), ("created_at", -1)))
    live = {**f, "reversed": {"$ne": True}}
    s = await db.expenses.aggregate([{"$match": live}, {"$group": {"_id": None, "t": {"$sum": "$amount"}, "g": {"$sum": {"$ifNull": ["$gst_amount", 0]}}}}]).to_list(1)
    cats = await db.expenses.distinct("category", scope(user, "finance"))
    return {**out, "amount": r2(s[0]["t"]) if s else 0, "gst": r2(s[0]["g"]) if s else 0, "categories": sorted(c for c in cats if c)}


@router.post("/expenses")
async def new_expense(body: ExpenseIn, user=Depends(require("finance", "w"))):
    if body.date > today_str():
        raise HTTPException(422, "The date cannot be in the future")
    await check_our_branch(user, body.branch_id)
    branch, owner_id = body.branch_id, body.owner_id
    if body.property_id:
        prop = await db.properties.find_one({"id": body.property_id, "deleted": {"$ne": True}}, {"_id": 0, "branch_id": 1, "owner_id": 1})
        if not prop:
            raise HTTPException(404, "Property not found")
        branch, owner_id = branch or prop.get("branch_id"), owner_id or prop.get("owner_id")
    if (body.paid_from == "owner_funds" or body.owner_id) and not await there("owners", [owner_id]):
        raise HTTPException(422, "Choose the owner whose money pays for this" if body.paid_from == "owner_funds" else "Owner not found")
    amount, gst = r2(body.amount), r2(body.gst_amount)
    e = {"id": new_id(), "code": await next_code("expense", "EXP-", 5), **body.model_dump(), "amount": amount, "gst_amount": gst,
         "owner_id": owner_id if body.paid_from == "owner_funds" else body.owner_id, "branch_id": branch or home_branch(user) or await head_office_id(),
         "statement_id": None, "by": user["id"], "by_name": user["name"], "created_at": now_iso()}
    await db.expenses.insert_one(dict(e))
    party, text = body.vendor or owner_id, f"{body.category.replace('_', ' ').capitalize()}: {body.description}"
    if body.paid_from == "owner_funds":
        await post_ledger("owner_funds", "out", amount + gst, "expense", e["id"], text, user, owner_id, f"expense:{body.category}", e["branch_id"])
    else:
        await post_ledger("company", "out", amount, "expense", e["id"], text, user, party, f"expense:{body.category}", e["branch_id"])
        await post_ledger("company", "out", gst, "expense", e["id"], f"GST in: {text}", user, party, "gst:input", e["branch_id"])
    await audit(user, "expense_recorded", "finance", e["id"], {"amount": amount})
    return e
