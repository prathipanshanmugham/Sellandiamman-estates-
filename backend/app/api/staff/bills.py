"""Tenant bills and payments tenants say they made."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.staff.leases import RentIn, record_rent
from app.core.access import require, scope
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.core.text import DATE, MONTH
from app.documents.pdf import inr
from app.documents.receipts import bill_receipt_pdf_bytes
from app.domain.rent import BILL_KINDS, PAY_METHODS, compute_amount, period_text
from app.services.bills import apply_charge_payment, charge_view, get_charge_or_404, get_lease_or_404, get_notice_or_404
from app.services.customers import link_customer
from app.services.logins import create_customer_login, tenant_user_ids

router = APIRouter()


class ChargeIn(BaseModel):
    kind: str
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


class NoticeIn(BaseModel):
    kind: str = Field(pattern=r"^(rent|charge)$")
    period: Optional[str] = Field(None, pattern=MONTH)
    charge_id: Optional[str] = None
    amount: float = Field(gt=0)
    date: str = Field(pattern=DATE)
    method: str = Field(pattern=PAY_METHODS)
    reference: Optional[str] = Field(None, max_length=80)
    note: Optional[str] = Field(None, max_length=300)
    idempotency_key: str = Field(min_length=8, max_length=80)


@router.get("/charges")
async def list_charges(status: Optional[str] = None, kind: Optional[str] = None, user=Depends(require("leases", "r"))):
    lids = [ls["id"] for ls in await db.leases.find(scope(user, "leases"), {"_id": 0, "id": 1}).to_list(5000)]
    f = {"lease_id": {"$in": lids}}
    if status == "open":
        f["status"] = {"$in": ["due", "partly_paid"]}
    elif status:
        f["status"] = status
    if kind:
        f["kind"] = kind
    return [charge_view(c) for c in await db.lease_charges.find(f, {"_id": 0}).sort("due_date", -1).to_list(3000)]


@router.post("/leases/{lid}/charges")
async def add_charge(lid: str, body: ChargeIn, user=Depends(require("leases", "w"))):
    lease = await get_lease_or_404(lid, user)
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
    await notify(await tenant_user_ids(lease), f"New bill: {c['label']}", f"{inr(amount)} due on {body.due_date}",
                 "/tenant/bills", dedupe=f"bill:{c['id']}")
    return charge_view(c)


@router.post("/charges/{cid}/pay")
async def pay_charge(cid: str, body: ChargePayIn, user=Depends(require("leases", "w"))):
    c = await get_charge_or_404(cid, user)
    p, status = await apply_charge_payment(c, body.model_dump(), user)
    lease = await db.leases.find_one({"id": c["lease_id"]}, {"_id": 0, "customer_id": 1})
    await notify(await tenant_user_ids(lease or {}), f"Payment received: {c['label']}", inr(p["amount"]), "/tenant/bills",
                 dedupe=f"billpay:{p['id']}")
    return {**p, "bill_status": status}


@router.post("/charges/{cid}/waive")
async def waive_charge(cid: str, body: dict, user=Depends(require("leases", "w"))):
    c = await get_charge_or_404(cid, user)
    if c.get("paid"):
        raise HTTPException(422, "Part of this bill is paid; it cannot be waived")
    reason = str(body.get("reason") or "").strip()
    if len(reason) < 3:
        raise HTTPException(422, "Give a reason")
    await db.lease_charges.update_one({"id": cid}, {"$set": {"status": "waived", "waived_reason": reason[:300], "waived_by": user["name"]}})
    await audit(user, "bill_waived", "leases", c["lease_id"], {"bill": c["code"], "reason": reason})
    return {"ok": True}


@router.delete("/charges/{cid}")
async def delete_charge(cid: str, user=Depends(require("leases", "w"))):
    c = await get_charge_or_404(cid, user)
    if c.get("paid"):
        raise HTTPException(422, "A bill with payments cannot be deleted")
    await db.lease_charges.delete_one({"id": cid})
    await audit(user, "bill_deleted", "leases", c["lease_id"], {"bill": c["code"]})
    return {"ok": True}


@router.get("/charge-payments/{pid}/receipt.pdf")
async def staff_bill_receipt(pid: str, user=Depends(require("leases", "r"))):
    p = await db.charge_payments.find_one({"id": pid}, {"_id": 0})
    if not p or not p.get("receipt_no"):
        raise HTTPException(404, "Receipt not found")
    await get_lease_or_404(p["lease_id"], user)
    return Response(await bill_receipt_pdf_bytes(p), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={p['receipt_no']}.pdf"})


@router.get("/charges/{cid}/payments")
async def charge_payments(cid: str, user=Depends(require("leases", "r"))):
    await get_charge_or_404(cid, user)
    return await db.charge_payments.find({"charge_id": cid}, {"_id": 0}).sort("date", -1).to_list(100)


@router.get("/payment-notices")
async def list_notices(status: str = "pending", user=Depends(require("leases", "r"))):
    lids = [ls["id"] for ls in await db.leases.find(scope(user, "leases"), {"_id": 0, "id": 1}).to_list(5000)]
    return await db.payment_notices.find({"lease_id": {"$in": lids}, **({"status": status} if status != "all" else {})},
                                         {"_id": 0}).sort("created_at", -1).to_list(500)


@router.post("/payment-notices/{nid}/confirm")
async def confirm_notice(nid: str, body: dict, user=Depends(require("leases", "w"))):
    """Checks the money arrived, then records it exactly as if staff had entered the payment."""
    n = await get_notice_or_404(nid, user)
    amount = float(body.get("amount") or n["amount"])
    date = body.get("date") or n["date"]
    if n["kind"] == "rent":
        rec = await record_rent(n["lease_id"], RentIn(period=n["period"], amount=amount, method=n["method"],
                                                     reference=n.get("reference"), date=date,
                                                     idempotency_key=f"notice-{nid}"), user)
        ref = {"rent_payment_id": rec["id"], "receipt_no": rec["receipt_no"]}
    else:
        c = await db.lease_charges.find_one({"id": n["charge_id"]}, {"_id": 0})
        if not c:
            raise HTTPException(404, "Bill not found")
        p, _ = await apply_charge_payment(c, {"amount": amount, "date": date, "method": n["method"], "reference": n.get("reference"),
                                              "idempotency_key": f"notice-{nid}"}, user, source="tenant_notice")
        ref = {"charge_payment_id": p["id"], "receipt_no": p.get("receipt_no")}
    await db.payment_notices.update_one({"id": nid}, {"$set": {"status": "confirmed", "handled_by": user["name"], "handled_at": now_iso(), **ref}})
    await notify([n["user_id"]], "Payment confirmed", f"{inr(amount)} · {n.get('label') or n['kind']}", "/tenant/rent" if n["kind"] == "rent" else "/tenant/bills",
                 dedupe=f"notice:{nid}")
    return {"ok": True, **ref}


@router.post("/payment-notices/{nid}/reject")
async def reject_notice(nid: str, body: dict, user=Depends(require("leases", "w"))):
    n = await get_notice_or_404(nid, user)
    reason = str(body.get("reason") or "").strip()
    if len(reason) < 3:
        raise HTTPException(422, "Tell the tenant why")
    await db.payment_notices.update_one({"id": nid}, {"$set": {"status": "rejected", "reason": reason[:300], "handled_by": user["name"],
                                                               "handled_at": now_iso()}})
    await notify([n["user_id"]], "We could not match your payment", reason, "/tenant/rent", dedupe=f"notice:{nid}")
    await audit(user, "payment_notice_rejected", "leases", n["lease_id"], {"reason": reason})
    return {"ok": True}


@router.post("/leases/{lid}/tenant-login")
async def tenant_login(lid: str, body: dict, user=Depends(require("users", "w"))):
    lease = await get_lease_or_404(lid, user)
    if not lease.get("customer_id"):
        c = await link_customer("leases", lid, {"name": lease["tenant_name"], "phone": lease["tenant_phone"], "email": lease.get("tenant_email"),
                                                "types": ["tenant"], "source": "lease", "branch_id": lease.get("branch_id")}, user)
        lease["customer_id"] = c and c["id"]
    if not lease.get("customer_id"):
        raise HTTPException(422, "Add the tenant's mobile number to the lease first")
    return await create_customer_login("tenant", lease["customer_id"], body.get("email") or lease.get("tenant_email"), user)
