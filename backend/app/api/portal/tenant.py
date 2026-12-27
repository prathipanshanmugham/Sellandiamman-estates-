"""Tenant portal: rent, bills, receipts, deposit, how to pay, and telling us a payment was made."""
import asyncio
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from app.core.access import tenant_user
from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify, notify_roles
from app.core.settings import get_settings_cached
from app.core.text import DATE, MONTH
from app.documents.receipts import bill_receipt_pdf_bytes, rent_receipt_pdf_bytes
from app.domain.money import r2, rupees
from app.domain.rent import allocate, balance_of, period_text, rent_position
from app.domain.tickets import ACTIVE as OPEN_REQUESTS
from app.services.bills import OPEN, charge_view
from app.services.mfa import qr_svg

router = APIRouter(prefix="/tenant")
SEEN = {"_id": 0, "id": 1, "code": 1, "property_id": 1, "property_title": 1, "property_code": 1, "tenant_name": 1, "lease_type": 1, "status": 1,
        "start_date": 1, "end_date": 1, "rent": 1, "due_day": 1, "deposit": 1, "deposit_held": 1, "escalation_pct": 1,
        "escalation_every_months": 1, "schedule": 1, "terms": 1, "handovers": 1, "manager_id": 1, "branch_id": 1}
STAFF_ONLY = ("manager_id", "branch_id")
PROPERTY = {"_id": 0, "id": 1, "title": 1, "locality": 1, "city": 1, "images": 1, "category": 1}
PAYMENT = {"_id": 0, "id": 1, "period": 1, "amount": 1, "date": 1, "method": 1, "reference": 1, "receipt_no": 1}


class NoticeIn(BaseModel):
    kind: str = Field(pattern=r"^(rent|charge|all)$")
    period: Optional[str] = Field(None, pattern=MONTH)
    charge_id: Optional[str] = None
    amount: float = Field(gt=0)
    date: str = Field(pattern=DATE)
    method: str = Field(pattern=r"^(cash|upi|bank_transfer|cheque)$")
    reference: Optional[str] = Field(None, max_length=80)
    note: Optional[str] = Field(None, max_length=300)
    idempotency_key: str = Field(min_length=8, max_length=80)


async def _lease(user, lid):
    ls = await db.leases.find_one({"id": lid, "customer_id": user["customer_id"]}, SEEN)
    if not ls:
        raise HTTPException(404, "Lease not found")
    return ls


def _position(ls):
    pos = rent_position(ls["schedule"], today_str())
    if pos["next_due"]:
        pos["next_due"] = {**pos["next_due"], "balance": pos["next_due"]["amount"]}
    return {**pos, "paid_total": r2(sum(s["paid"] for s in ls["schedule"]))}


async def _pay_to():
    s = await get_settings_cached()
    out = {k: s.get(f"pay_{k}") for k in ("upi_id", "account_name", "bank_name", "account_no", "ifsc", "note")}
    return {**out, "company_phone": s.get("phone"), "company_whatsapp": s.get("whatsapp")}


async def _open_bills(lids):
    rows = await db.lease_charges.find({"lease_id": {"$in": lids}, "status": {"$in": list(OPEN)}},
                                       {"_id": 0, "owner_id": 0, "branch_id": 0, "customer_id": 0, "payee": 0, "created_by": 0, "notes": 0}).sort("due_date", 1).to_list(200)
    return [charge_view(b) for b in rows]


# ---------------- Home and lease ----------------
@router.get("/overview")
async def overview(user=Depends(tenant_user)):
    leases = await db.leases.find({"customer_id": user["customer_id"]}, SEEN).sort([("status", 1), ("end_date", -1)]).to_list(50)
    lids = [ls["id"] for ls in leases]
    customer, props, managers, bills, requests, notices, pay_to = await asyncio.gather(
        db.customers.find_one({"id": user["customer_id"]}, {"_id": 0, "id": 1, "code": 1, "name": 1, "phone": 1, "email": 1}),
        db.properties.find({"id": {"$in": [ls["property_id"] for ls in leases]}}, PROPERTY).to_list(50),
        db.users.find({"id": {"$in": [ls.get("manager_id") for ls in leases]}, "active": True},
                      {"_id": 0, "id": 1, "name": 1, "phone": 1, "whatsapp": 1, "email": 1}).to_list(50),
        _open_bills(lids),
        db.tickets.count_documents({"customer_id": user["customer_id"], "status": {"$in": OPEN_REQUESTS}}),
        db.payment_notices.find({"user_id": user["id"], "status": "pending"}, {"_id": 0, "lease_id": 1, "amount": 1, "label": 1, "created_at": 1}).to_list(50),
        _pay_to())
    props, managers = {p["id"]: p for p in props}, {m["id"]: m for m in managers}
    out, today = [], today_str()
    for ls in leases:
        checking = [n for n in notices if n["lease_id"] == ls["id"]]
        rent = sum(balance_of(s) for s in ls["schedule"] if s["due_date"] <= today)
        ours = sum(b["balance"] for b in bills if b["lease_id"] == ls["id"] and b["mode"] == "collect")
        out.append({**{k: v for k, v in ls.items() if k not in ("schedule", "handovers", "terms", *STAFF_ONLY)}, **_position(ls),
                    "property": props.get(ls["property_id"]), "manager": {k: v for k, v in (managers.get(ls.get("manager_id")) or {}).items() if k != "id"} or None,
                    "due_now": {"rent": r2(rent), "bills": r2(ours), "total": r2(rent + ours)}, "checking": r2(sum(n["amount"] for n in checking))})
    return {"customer": customer or {}, "leases": out, "bills_due": bills, "bills_total": r2(sum(b["balance"] for b in bills)),
            "open_requests": requests, "pending_notices": len(notices), "notices": notices, "pay_to": pay_to}


@router.get("/leases/{lid}")
async def lease(lid: str, user=Depends(tenant_user)):
    ls = await _lease(user, lid)
    ls.update(_position(ls))
    payments, moves, notices = await asyncio.gather(
        db.rent_payments.find({"lease_id": lid, "reversed": {"$ne": True}}, PAYMENT).sort("date", -1).to_list(500),
        db.deposit_movements.find({"lease_id": lid}, {"_id": 0, "amount": 1, "direction": 1, "reason": 1, "created_at": 1}).sort("created_at", -1).to_list(50),
        db.payment_notices.find({"lease_id": lid, "user_id": user["id"]}, {"_id": 0, "user_id": 0, "idempotency_key": 0}).sort("created_at", -1).to_list(50))
    handovers = [{k: h.get(k) for k in ("kind", "date", "meter_readings", "notes", "items")} for h in ls.pop("handovers", None) or []]
    waiting = {}
    for n in notices:
        for p in (n.get("parts") or []) if n["status"] == "pending" else []:
            if p["kind"] == "rent":
                waiting[p["period"]] = r2(waiting.get(p["period"], 0) + p["amount"])
    ls["schedule"] = [{**s, "checking": waiting.get(s["period"], 0)} for s in ls["schedule"]]
    return {**{k: v for k, v in ls.items() if k not in STAFF_ONLY}, "payments": payments, "deposit_movements": moves, "handovers": handovers, "notices": notices}


@router.get("/bills")
async def bills(user=Depends(tenant_user)):
    lids = await db.leases.distinct("id", {"customer_id": user["customer_id"]})
    rows, pays = await asyncio.gather(
        db.lease_charges.find({"lease_id": {"$in": lids}}, {"_id": 0, "created_by": 0, "owner_id": 0, "branch_id": 0, "customer_id": 0, "payee": 0,
                                                            "notes": 0}).sort("due_date", -1).to_list(1000),
        db.charge_payments.find({"lease_id": {"$in": lids}, "reversed": {"$ne": True}}, {**PAYMENT, "charge_id": 1}).sort("date", -1).to_list(3000))
    by = {}
    for p in pays:
        by.setdefault(p.pop("charge_id"), []).append(p)
    return [{**charge_view(r), "payments": by.get(r["id"], [])} for r in rows]


# ---------------- Receipts ----------------
@router.get("/rent-receipts/{pid}/pdf")
async def rent_receipt(pid: str, user=Depends(tenant_user)):
    p = await db.rent_payments.find_one({"id": pid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Receipt not found")
    await _lease(user, p["lease_id"])
    await audit(user, "tenant_receipt_download", "leases", p["lease_id"], {"receipt": p["receipt_no"]})
    return Response(await rent_receipt_pdf_bytes(p), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={p['receipt_no']}.pdf"})


@router.get("/bill-receipts/{pid}/pdf")
async def bill_receipt(pid: str, user=Depends(tenant_user)):
    p = await db.charge_payments.find_one({"id": pid}, {"_id": 0})
    if not p or not p.get("receipt_no"):
        raise HTTPException(404, "Receipt not found")
    await _lease(user, p["lease_id"])
    return Response(await bill_receipt_pdf_bytes(p), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={p['receipt_no']}.pdf"})


# ---------------- Paying ----------------
async def _what_is_due(ls, kind, period=None, charge_id=None):
    """The parts a payment covers: one month (or every overdue one), one bill, or everything due now."""
    today = today_str()
    parts, label, bill = [], "", None
    ours = [b for b in await _open_bills([ls["id"]]) if b["mode"] == "collect"] if kind == "all" else []
    if kind in ("rent", "all"):
        due = [s for s in ls["schedule"] if balance_of(s) > 0 and (s["period"] == period if period else s["due_date"] <= today)]
        if not due and not period and not ours:  # nothing is due: the next month can be paid early
            due = [s for s in ls["schedule"] if balance_of(s) > 0][:1]
        parts += [{"kind": "rent", "period": s["period"], "amount": balance_of(s)} for s in due]
        if due:
            label = f"Rent {period_text(due[0]['period'], due[-1]['period'])}"
    if kind == "charge":
        bill = await db.lease_charges.find_one({"id": charge_id, "lease_id": ls["id"]}, {"_id": 0})
        if not bill or bill["status"] not in OPEN:
            raise HTTPException(422, "Choose a bill that is still due")
        parts.append({"kind": "charge", "charge_id": bill["id"], "label": bill["label"], "amount": charge_view(bill)["balance"]})
        label = f"{bill['code']} {bill['label']}"
    if kind == "all":
        parts += [{"kind": "charge", "charge_id": b["id"], "label": b["label"], "amount": b["balance"]} for b in ours]
        if ours:
            label = " + ".join(x for x in (label, f"{len(ours)} bill{'s' if len(ours) > 1 else ''}") if x)
    if not parts:
        raise HTTPException(404, "Nothing is due")
    return parts, label, bill


@router.get("/pay")
async def pay(lease_id: str, kind: str = "rent", period: Optional[str] = None, charge_id: Optional[str] = None,
              user=Depends(tenant_user)):
    """What to pay and how: the amount, the collection account, and a UPI link and QR with the amount filled in."""
    ls = await _lease(user, lease_id)
    parts, label, bill = await _what_is_due(ls, kind, period, charge_id)
    amount = r2(sum(p["amount"] for p in parts))
    if bill and bill["mode"] == "direct":
        return {"amount": amount, "label": label, "direct": True, "consumer_no": bill.get("consumer_no"), "parts": parts,
                "message": "Pay this bill straight to the provider (for EB: TNPDCL / TANGEDCO online or at the EB office), then tell us the reference."}
    to = await _pay_to()
    out = {"amount": amount, "label": label, "period": parts[0].get("period"), "parts": parts, "pay_to": to, "direct": False}
    if to.get("upi_id") and amount > 0:
        q = lambda s: quote(s, safe="!~*'()")  # noqa: E731  same escaping as JavaScript's encodeURIComponent
        note = f"{label} {ls['code']}"[:60]
        uri = (f"upi://pay?pa={q(to['upi_id'])}&pn={q(to.get('account_name') or 'Sellandiamman Estates')}&am={amount:.2f}&cu=INR"
               f"&tn={q(note)}")
        out.update({"upi_uri": uri, "qr_svg": qr_svg(uri)})
    return out


@router.post("/leases/{lease_id}/payment-notices")
async def payment_notice(lease_id: str, body: NoticeIn, user=Depends(tenant_user)):
    """The tenant says they paid. Staff check the bank and confirm; only then does the receipt appear."""
    ls = await _lease(user, lease_id)
    if body.date > today_str():
        raise HTTPException(422, "The payment date cannot be in the future")
    if await db.payment_notices.count_documents({"user_id": user["id"], "status": "pending"}) >= 10:
        raise HTTPException(429, "You have several payments waiting for us to check. We will confirm them soon.")
    if body.kind == "rent":
        try:
            parts = [{"kind": "rent", "period": p, "amount": a} for p, a in allocate(ls["schedule"], body.amount, body.period)]
        except ValueError as e:
            raise HTTPException(422, str(e))
        label = f"Rent {', '.join(period_text(p['period']) for p in parts)}"
    else:
        parts, label, _ = await _what_is_due(ls, body.kind, None, body.charge_id)
        if body.amount > sum(p["amount"] for p in parts) + 0.001:
            raise HTTPException(422, "That is more than what is due. Enter what you paid for this.")
    told = {(p["kind"], p.get("period") or p.get("charge_id")) for p in parts}
    for n in await db.payment_notices.find({"lease_id": lease_id, "status": "pending"}, {"_id": 0, "parts": 1, "amount": 1}).to_list(50):
        if n["amount"] == body.amount and told & {(p["kind"], p.get("period") or p.get("charge_id")) for p in n.get("parts") or []}:
            raise HTTPException(409, "You already told us about this payment. We are checking it.")
    n = {"id": new_id(), "lease_id": lease_id, "lease_code": ls["code"], "property_title": ls["property_title"], "branch_id": ls.get("branch_id"),
         "tenant_name": ls["tenant_name"], "user_id": user["id"], **body.model_dump(), "parts": parts, "label": label, "status": "pending",
         "created_at": now_iso()}
    try:
        await db.payment_notices.insert_one(dict(n))
    except DuplicateKeyError:
        raise HTTPException(409, "We already have this payment")
    title, link = f"Payment to check: {ls['tenant_name']}, {rupees(body.amount)} ({label})", f"/erp/collections?tab=check&notice={n['id']}"
    await notify([ls.get("manager_id")], title, f"{ls['code']} · {body.method.replace('_', ' ')} {body.reference or ''}", link, dedupe=f"pn:{n['id']}")
    await notify_roles(["accountant"], title, ls["code"], link, dedupe=f"pn:{n['id']}", branch_id=ls.get("branch_id"))
    await audit(user, "payment_notice", "leases", lease_id, {"amount": body.amount, "kind": body.kind})
    return n
