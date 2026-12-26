"""Tenant bills and payments tenants say they made."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.access import require, takes_money
from app.core.audit import audit
from app.core.clock import now_iso, say_day, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.core.paging import Page, find_page, paging
from app.core.text import DATE, MONTH, one_of, search
from app.documents.receipts import bill_receipt_pdf_bytes
from app.domain.money import r2, rupees
from app.domain.rent import BILL_KINDS, PAY_METHODS, compute_amount, period_text
from app.services.bills import OPEN, bills_filter, charge_or_404, charge_view, notice_or_404, pay_bill
from app.services.customers import link_customer
from app.services.logins import create_customer_login, tenant_user_ids
from app.services.rent import lease_or_404, record_rent

router = APIRouter()


class ChargeIn(BaseModel):
    kind: str = Field(pattern=one_of(*BILL_KINDS))
    label: Optional[str] = Field(None, max_length=80)
    period: str = Field(pattern=MONTH)
    period_to: Optional[str] = Field(None, pattern=MONTH)
    consumer_no: Optional[str] = Field(None, max_length=40)
    reading_prev: Optional[float] = Field(None, ge=0)
    reading_curr: Optional[float] = Field(None, ge=0)
    rate: Optional[float] = Field(None, ge=0, le=1000)
    fixed: float = Field(0, ge=0)
    amount: Optional[float] = Field(None, gt=0)
    due_date: str = Field(pattern=DATE)
    mode: str = Field("collect", pattern=r"^(collect|direct)$")
    payee: str = Field("owner", pattern=r"^(owner|company)$")
    notes: Optional[str] = Field(None, max_length=500)


class ChargePayIn(BaseModel):
    amount: float = Field(gt=0)
    date: str = Field(pattern=DATE)
    method: str = Field(pattern=PAY_METHODS)
    reference: Optional[str] = Field(None, max_length=80)
    idempotency_key: str = Field(min_length=8, max_length=80)


class ConfirmIn(BaseModel):
    """What actually reached the bank, when it differs from what the tenant wrote."""
    amount: Optional[float] = Field(None, gt=0)
    date: Optional[str] = Field(None, pattern=DATE)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class LoginIn(BaseModel):
    email: Optional[str] = Field(None, max_length=200)


# ---------------- Bills ----------------
@router.get("/charges")
async def list_charges(status: Optional[str] = None, kind: Optional[str] = None, q: Optional[str] = None,
                       page: Page = Depends(paging), user=Depends(require("leases", "r"))):
    """status: open, overdue, or one of due, partly_paid, paid, waived."""
    f = await bills_filter(user)
    if status in ("open", "overdue"):
        f["status"] = {"$in": list(OPEN)}
        if status == "overdue":
            f["due_date"] = {"$lt": today_str()}
    elif status:
        f["status"] = status
    if kind:
        f["kind"] = kind
    f = search(f, q, "label", "tenant_name", "property_title", "code", "lease_code", "consumer_no")
    out = await find_page("lease_charges", f, page, sort=(("due_date", -1), ("created_at", -1)))
    due = await db.lease_charges.aggregate([{"$match": {**f, "status": {"$in": list(OPEN)}}}, {"$group": {
        "_id": None, "amount": {"$sum": "$amount"}, "paid": {"$sum": "$paid"}}}]).to_list(1) if status not in ("paid", "waived") else []
    return {**out, "items": [charge_view(c) for c in out["items"]], "balance": round(due[0]["amount"] - due[0]["paid"], 2) if due else 0}


@router.post("/leases/{lid}/charges")
async def add_charge(lid: str, body: ChargeIn, user=Depends(require("leases", "w"))):
    lease = await lease_or_404(lid, user)
    if body.kind not in BILL_KINDS:
        raise HTTPException(422, "Choose the type of bill")
    if body.period_to and body.period_to < body.period:
        raise HTTPException(422, "The billing period ends before it starts")
    data = body.model_dump()
    units, amount = compute_amount(data)
    period_txt = period_text(body.period, body.period_to)
    c = {"id": new_id(), "code": await next_code("bill", "BL-", 5), "lease_id": lid, "lease_code": lease["code"],
         "property_id": lease["property_id"], "property_title": lease["property_title"], "owner_id": lease.get("owner_id"),
         "customer_id": lease.get("customer_id"), "branch_id": lease.get("branch_id"), "tenant_name": lease["tenant_name"],
         **data, "label": (body.label or f"{BILL_KINDS[body.kind]} {period_txt}").strip(), "units": units, "amount": amount,
         "paid": 0.0, "status": "due", "created_by": user["id"], "created_at": now_iso()}
    await db.lease_charges.insert_one(dict(c))
    await audit(user, "bill_added", "leases", lid, {"bill": c["code"], "amount": amount, "kind": body.kind})
    await notify(await tenant_user_ids(lease), f"New bill: {c['label']}", f"{rupees(amount)} due on {say_day(body.due_date)}",
                 "/tenant/bills", dedupe=f"bill:{c['id']}")
    return charge_view(c)


@router.post("/charges/{cid}/pay")
async def pay_charge(cid: str, body: ChargePayIn, user=Depends(takes_money)):
    c = await charge_or_404(cid, user)
    p, status = await pay_bill(c, body.amount, body.method, body.date, body.idempotency_key, user, body.reference)
    await notify(await tenant_user_ids(c), f"Payment received: {c['label']}", rupees(p["amount"]), "/tenant/bills", dedupe=f"billpay:{p['id']}")
    return {**p, "bill_status": status}


@router.post("/charges/{cid}/waive")
async def waive_charge(cid: str, body: ReasonIn, user=Depends(require("leases", "w"))):
    """Lets the tenant off a bill, or off what is left of it."""
    c = await charge_or_404(cid, user)
    r = await db.lease_charges.update_one({"id": cid, "status": {"$in": list(OPEN)}}, {"$set": {
        "status": "waived", "waived_amount": round(c["amount"] - (c.get("paid") or 0), 2), "waived_reason": body.reason,
        "waived_by": user["name"], "waived_at": now_iso()}})
    if not r.modified_count:
        raise HTTPException(422, "This bill is already settled")
    await audit(user, "bill_waived", "leases", c["lease_id"], {"bill": c["code"], "reason": body.reason})
    await notify(await tenant_user_ids(c), f"Nothing more to pay: {c['label']}", "We let you off this bill.", "/tenant/bills", dedupe=f"waived:{cid}")
    return {"ok": True}


@router.delete("/charges/{cid}")
async def delete_charge(cid: str, user=Depends(require("leases", "w"))):
    c = await charge_or_404(cid, user)
    if c.get("paid") or await db.charge_payments.find_one({"charge_id": cid}, {"_id": 0, "id": 1}):
        raise HTTPException(422, "A bill with payments cannot be removed. Let the tenant off what is left instead.")
    if c.get("work_order_id"):
        raise HTTPException(422, f"This bill comes from repair {c.get('notes') or ''}. Reopen the repair, or let the tenant off instead.")
    await db.lease_charges.delete_one({"id": cid})
    await db.payment_notices.update_many({"charge_id": cid, "status": "pending"}, {"$set": {
        "status": "rejected", "reason": "This bill was removed", "handled_by": user["name"], "handled_at": now_iso()}})
    await audit(user, "bill_deleted", "leases", c["lease_id"], {"bill": c["code"]})
    return {"ok": True}


@router.get("/charge-payments/{pid}/receipt.pdf")
async def staff_bill_receipt(pid: str, user=Depends(require("leases", "r"))):
    p = await db.charge_payments.find_one({"id": pid}, {"_id": 0})
    if not p or not p.get("receipt_no"):
        raise HTTPException(404, "Receipt not found")
    await lease_or_404(p["lease_id"], user)
    return Response(await bill_receipt_pdf_bytes(p), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={p['receipt_no']}.pdf"})


@router.get("/charges/{cid}/payments")
async def charge_payments(cid: str, user=Depends(require("leases", "r"))):
    await charge_or_404(cid, user)
    return await db.charge_payments.find({"charge_id": cid}, {"_id": 0}).sort("date", -1).to_list(100)


# ---------------- Payments tenants say they made ----------------
@router.get("/payment-notices")
async def list_notices(status: str = "pending", page: Page = Depends(paging), user=Depends(require("leases", "r"))):
    f = await bills_filter(user)
    if status != "all":
        f["status"] = status
    return await find_page("payment_notices", f, page)


def _parts(n):
    """What a notice covers. Notices from before parts were kept cover one month or one bill."""
    return n.get("parts") or [{"kind": n["kind"], "period": n.get("period"), "charge_id": n.get("charge_id"), "amount": n["amount"]}]


@router.post("/payment-notices/{nid}/confirm")
async def confirm_notice(nid: str, body: ConfirmIn, user=Depends(takes_money)):
    """The money has arrived: records it exactly as if staff had entered the payment, rent first and then the bills."""
    n = await notice_or_404(nid, user)
    lease = await lease_or_404(n["lease_id"], user)
    amount, day, receipts = r2(body.amount or n["amount"]), body.date or n["date"], []
    parts, bills = _parts(n), {}
    for p in parts:
        if p["kind"] == "charge":
            c = await db.lease_charges.find_one({"id": p["charge_id"]}, {"_id": 0})
            if not c or c["status"] not in OPEN:
                raise HTTPException(422, f"{p.get('label') or 'A bill'} is no longer due. Reject this and record what the money was for.")
            bills[c["id"]] = c
    rent = [p for p in parts if p["kind"] == "rent"]
    for_rent = amount if not bills else min(amount, r2(sum(p["amount"] for p in rent)))
    if amount > for_rent + sum(c["amount"] - (c.get("paid") or 0) for c in bills.values()) + 0.001:
        raise HTTPException(422, "That is more than the tenant told us about. Record the rest as rent on the lease.")
    if rent and for_rent > 0:
        rows = await record_rent(lease, for_rent, n["method"], day, f"notice-{nid}", user, rent[0].get("period"), n.get("reference"), "tenant_notice")
        receipts += [p["receipt_no"] for p in rows]
    left = r2(amount - for_rent) if rent else amount
    for c in bills.values():
        part = min(left, r2(c["amount"] - (c.get("paid") or 0)))
        if part > 0:
            p, _ = await pay_bill(c, part, n["method"], day, f"notice-{nid}-{c['id']}", user, n.get("reference"), "tenant_notice")
            receipts += [p["receipt_no"]] if p.get("receipt_no") else []
            left = r2(left - part)
    done = {"status": "confirmed", "confirmed_amount": amount, "receipt_no": ", ".join(receipts), "handled_by": user["name"], "handled_at": now_iso()}
    await db.payment_notices.update_one({"id": nid}, {"$set": done})
    await notify([n["user_id"]], "Payment confirmed", f"{rupees(amount)} · {n.get('label') or n['kind']}", "/tenant/bills" if not rent else "/tenant/rent",
                 dedupe=f"notice:{nid}")
    return {"ok": True, "receipt_no": done["receipt_no"]}


@router.post("/payment-notices/{nid}/reject")
async def reject_notice(nid: str, body: ReasonIn, user=Depends(takes_money)):
    n = await notice_or_404(nid, user)
    await db.payment_notices.update_one({"id": nid, "status": "pending"}, {"$set": {
        "status": "rejected", "reason": body.reason, "handled_by": user["name"], "handled_at": now_iso()}})
    await notify([n["user_id"]], "We could not match your payment", body.reason, "/tenant/bills" if n["kind"] == "charge" else "/tenant/rent",
                 dedupe=f"notice:{nid}")
    await audit(user, "payment_notice_rejected", "leases", n["lease_id"], {"reason": body.reason})
    return {"ok": True}


# ---------------- Tenant login ----------------
@router.post("/leases/{lid}/tenant-login")
async def tenant_login(lid: str, body: LoginIn, user=Depends(require("leases", "w"))):
    """Opens a tenant portal login for the person on this lease."""
    lease = await lease_or_404(lid, user)
    if not lease.get("customer_id"):
        c = await link_customer("leases", lid, {"name": lease["tenant_name"], "phone": lease["tenant_phone"], "email": lease.get("tenant_email"),
                                                "types": ["tenant"], "source": "lease", "branch_id": lease.get("branch_id")}, user)
        lease["customer_id"] = c and c["id"]
    if not lease.get("customer_id"):
        raise HTTPException(422, "Add the tenant's mobile number to the lease first")
    return await create_customer_login("tenant", lease["customer_id"], body.email or lease.get("tenant_email"), user)
