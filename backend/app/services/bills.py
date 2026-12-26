"""Tenant bills (electricity, water, maintenance): paying them and what a lease page shows."""
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from app.core.access import can, scope
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.core.ids import new_id, next_code
from app.documents.pdf import inr
from app.domain.rent import BILL_KINDS
from app.services.ledger import post_ledger


def charge_view(c):
    c = {k: v for k, v in c.items() if k != "_id"}
    c["balance"] = round(c["amount"] - c.get("paid", 0), 2) if c["status"] not in ("waived",) else 0
    c["kind_label"] = BILL_KINDS.get(c["kind"], c["kind"])
    c["overdue"] = c["status"] in ("due", "partly_paid") and c["due_date"] < today_ist().isoformat()
    return c


async def get_lease_or_404(lid, user):
    lease = await db.leases.find_one({"id": lid, **scope(user, "leases")}, {"_id": 0})
    if not lease:
        raise HTTPException(404, "Lease not found")
    return lease


async def get_charge_or_404(cid, user):
    c = await db.lease_charges.find_one({"id": cid}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Bill not found")
    await get_lease_or_404(c["lease_id"], user)
    return c


async def lease_extras(lease, user):
    """Bills, payment notices and portal logins shown on the staff lease page."""
    charges = [charge_view(c) for c in await db.lease_charges.find({"lease_id": lease["id"]}, {"_id": 0}).sort("due_date", -1).to_list(500)]
    pays = await db.charge_payments.find({"lease_id": lease["id"]}, {"_id": 0, "id": 1, "charge_id": 1, "amount": 1, "date": 1, "method": 1,
                                                                    "reference": 1, "receipt_no": 1, "source": 1}).sort("date", -1).to_list(2000)
    for c in charges:
        c["payments"] = [p for p in pays if p["charge_id"] == c["id"]]
    notices = await db.payment_notices.find({"lease_id": lease["id"]}, {"_id": 0}).sort("created_at", -1).to_list(100)
    logins = []
    if lease.get("customer_id") and can(user, "users", "r"):
        logins = await db.users.find({"role": "tenant", "customer_id": lease["customer_id"]},
                                     {"_id": 0, "id": 1, "email": 1, "active": 1, "last_login": 1}).to_list(10)
    tickets = await db.tickets.find({"lease_id": lease["id"]}, {"_id": 0, "id": 1, "code": 1, "title": 1, "status": 1,
                                                                "category": 1, "created_at": 1}).sort("created_at", -1).to_list(50)
    return {"charges": charges, "bills_due": round(sum(c["balance"] for c in charges if c["status"] in ("due", "partly_paid")), 2),
            "payment_notices": notices, "tenant_logins": logins, "tickets": tickets}


async def apply_charge_payment(c, body, user, source="staff"):
    if c["status"] in ("paid", "waived"):
        raise HTTPException(422, "This bill is already settled")
    bal = round(c["amount"] - c.get("paid", 0), 2)
    if body["amount"] > bal + 0.001:
        raise HTTPException(422, f"Amount exceeds the balance of {inr(bal)}")
    lease = await db.leases.find_one({"id": c["lease_id"]}, {"_id": 0, "schedule": 0}) or {}
    p = {"id": new_id(), "charge_id": c["id"], "charge_code": c["code"], "lease_id": c["lease_id"], "lease_code": c["lease_code"],
         "owner_id": c.get("owner_id"), "property_id": c["property_id"], "kind": c["kind"], "label": c["label"],
         "mode": c["mode"], "payee": c["payee"], "amount": round(body["amount"], 2), "date": body["date"],
         "month": body["date"][:7], "method": body["method"], "reference": body.get("reference"),
         "idempotency_key": body["idempotency_key"], "source": source,
         "receipt_no": await next_code("bill_receipt", "BR-", 5) if c["mode"] == "collect" else None,
         "by": user["id"], "by_name": user["name"], "created_at": now_iso()}
    try:
        await db.charge_payments.insert_one(dict(p))
    except DuplicateKeyError:
        raise HTTPException(409, "This payment was already recorded")
    paid = round(c.get("paid", 0) + p["amount"], 2)
    status = "paid" if paid >= c["amount"] - 0.001 else "partly_paid"
    await db.lease_charges.update_one({"id": c["id"]}, {"$set": {"paid": paid, "status": status, "paid_at": now_iso() if status == "paid" else None}})
    if c["mode"] == "collect":
        if c["payee"] == "owner":
            await post_ledger("owner_funds", "in", p["amount"], "charge", p["id"],
                              f"{c['label']} {c['lease_code']} collected for owner", user, c.get("owner_id"),
                              "charges_collected", c.get("branch_id"))
        else:
            await post_ledger("company", "in", p["amount"], "charge", p["id"], f"{c['label']} {c['lease_code']}", user,
                              lease.get("tenant_name"), "revenue:services", c.get("branch_id"))
    await audit(user, "bill_payment", "leases", c["lease_id"], {"bill": c["code"], "amount": p["amount"], "source": source})
    return p, status


async def get_notice_or_404(nid, user):
    n = await db.payment_notices.find_one({"id": nid}, {"_id": 0})
    if not n:
        raise HTTPException(404, "Notice not found")
    await get_lease_or_404(n["lease_id"], user)
    if n["status"] != "pending":
        raise HTTPException(409, "This notice was already handled")
    return n
