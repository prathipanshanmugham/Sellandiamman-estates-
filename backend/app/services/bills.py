"""Tenant bills (electricity, water, maintenance): paying them, taking a payment back, and what a lease page shows."""
from fastapi import HTTPException

from app.core.access import is_scoped, scope
from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.once import only_once
from app.documents.pdf import inr
from app.domain.money import r2
from app.domain.rent import BILL_KINDS
from app.services.ledger import post_ledger
from app.services.logins import may_manage_login
from app.services.rent import check_received_on, lease_or_404, return_to_deposit, take_from_deposit

OPEN = ("due", "partly_paid")


def charge_view(c):
    c = {k: v for k, v in c.items() if k != "_id"}
    c["balance"] = r2(c["amount"] - (c.get("paid") or 0)) if c["status"] in OPEN else 0
    c["kind_label"] = BILL_KINDS.get(c["kind"], c["kind"])
    c["overdue"] = c["status"] in OPEN and c["due_date"] < today_str()
    return c


async def bills_filter(user):
    """The bills a member of staff may see: their own leases for property managers, else their branches."""
    if is_scoped(user, "leases"):
        rows = await db.leases.find(scope(user, "leases"), {"_id": 0, "id": 1}).to_list(5000)
        return {"lease_id": {"$in": [r["id"] for r in rows]}}
    return scope(user, "leases")


async def charge_or_404(cid, user):
    c = await db.lease_charges.find_one({"id": cid}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Bill not found")
    await lease_or_404(c["lease_id"], user, {"_id": 0, "id": 1})
    return c


async def lease_extras(lease, user):
    """Bills, payment notices and portal logins shown on the staff lease page."""
    lid = lease["id"]
    charges = [charge_view(c) for c in await db.lease_charges.find({"lease_id": lid}, {"_id": 0}).sort("due_date", -1).to_list(500)]
    pays = await db.charge_payments.find({"lease_id": lid}, {"_id": 0, "id": 1, "charge_id": 1, "amount": 1, "date": 1, "method": 1, "reference": 1,
                                                            "receipt_no": 1, "source": 1, "reversed": 1}).sort("date", -1).to_list(2000)
    for c in charges:
        c["payments"] = [p for p in pays if p["charge_id"] == c["id"]]
    notices = await db.payment_notices.find({"lease_id": lid}, {"_id": 0}).sort("created_at", -1).to_list(100)
    manages = may_manage_login(user, "tenant")
    logins = await db.users.find({"role": "tenant", "customer_id": lease["customer_id"]},
                                 {"_id": 0, "id": 1, "email": 1, "active": 1, "last_login": 1}).to_list(10) \
        if manages and lease.get("customer_id") else []
    tickets = await db.tickets.find({"lease_id": lid}, {"_id": 0, "id": 1, "code": 1, "title": 1, "status": 1,
                                                       "category": 1, "created_at": 1}).sort("created_at", -1).to_list(50)
    return {"charges": charges, "bills_due": r2(sum(c["balance"] for c in charges)), "payment_notices": notices,
            "tenant_logins": logins, "can_manage_login": manages, "tickets": tickets}


async def _move_paid(cid, amount):
    """Adds to what is paid on a bill (or takes off, when negative), only if nobody changed it meanwhile."""
    for _ in range(5):
        c = await db.lease_charges.find_one({"id": cid}, {"_id": 0})
        if not c:
            raise HTTPException(404, "Bill not found")
        was = c.get("paid") or 0
        if amount > 0:
            if c["status"] not in OPEN:
                raise HTTPException(422, "This bill is already settled")
            if amount > c["amount"] - was + 0.001:
                raise HTTPException(422, f"Amount exceeds the balance of {inr(c['amount'] - was)}")
        paid = max(0.0, r2(was + amount))
        status = "waived" if c["status"] == "waived" else "paid" if paid >= c["amount"] - 0.001 else "partly_paid" if paid else "due"
        r = await db.lease_charges.update_one({"id": cid, "paid": c.get("paid"), "status": c["status"]}, {"$set": {
            "paid": paid, "status": status, "paid_at": now_iso() if status == "paid" else None}})
        if r.matched_count:
            return {**c, "paid": paid, "status": status}
    raise HTTPException(409, "Someone else is changing this bill. Please try again.")


async def pay_bill(c, amount, method, day, key, user, reference=None, source="staff"):
    """Records money for a bill. Bills we collect get a receipt and go to the owner's or the company's account."""
    check_received_on(day)
    amount = r2(amount)
    if await db.charge_payments.find_one({"idempotency_key": key}, {"_id": 0, "id": 1}):
        raise HTTPException(409, "This payment was already recorded")
    async with only_once(f"bill:{key}", "This payment was already recorded"):
        c = await _move_paid(c["id"], amount)
        used = None
        try:
            if method == "deposit":
                lease = await db.leases.find_one({"id": c["lease_id"]}, {"_id": 0})
                used = await take_from_deposit(lease, amount, user, c["label"])
        except HTTPException:
            await _move_paid(c["id"], -amount)
            raise
        collect = c["mode"] == "collect"
        p = {"id": new_id(), "charge_id": c["id"], "charge_code": c["code"], "lease_id": c["lease_id"], "lease_code": c["lease_code"],
             "owner_id": c.get("owner_id"), "property_id": c["property_id"], "branch_id": c.get("branch_id"), "tenant_name": c.get("tenant_name"),
             "kind": c["kind"], "label": c["label"], "mode": c["mode"], "payee": c["payee"], "amount": amount, "date": day,
             "month": day[:7], "method": method, "reference": reference, "idempotency_key": key, "source": source, "deposit_move_id": used,
             "statement_id": None, "receipt_no": await next_code("bill_receipt", "BR-", 5) if collect else None,
             "by": user["id"], "by_name": user["name"], "created_at": now_iso()}
        await db.charge_payments.insert_one(dict(p))
        if collect and c["payee"] == "owner":
            await post_ledger("owner_funds", "in", amount, "charge", p["id"], f"{c['label']} {c['lease_code']} collected for owner",
                              user, c.get("owner_id"), "charges_collected", c.get("branch_id"))
        elif collect:
            await post_ledger("company", "in", amount, "charge", p["id"], f"{c['label']} {c['lease_code']}", user,
                              c.get("tenant_name"), "revenue:services", c.get("branch_id"))
    await audit(user, "bill_payment", "leases", c["lease_id"], {"bill": c["code"], "amount": amount, "source": source})
    return p, c["status"]


async def undo_bill_payment(p, reason, user):
    """Takes a bill payment back; the bill is due again. An owner already given the money has it taken off next month."""
    r = await db.charge_payments.update_one({"id": p["id"], "reversed": {"$ne": True}}, {"$set": {
        "reversed": True, "reversed_on": today_str(), "reversed_reason": reason, "reversed_by": user["name"], "reversal_statement_id": None}})
    if not r.modified_count:
        raise HTTPException(409, "This receipt was already taken back")
    c = await _move_paid(p["charge_id"], -p["amount"])
    if p.get("deposit_move_id"):
        lease = await db.leases.find_one({"id": p["lease_id"]}, {"_id": 0})
        await return_to_deposit(lease, p["deposit_move_id"], p["amount"], user, f"{c['label']} payment taken back")
    await audit(user, "bill_payment_reversed", "leases", p["lease_id"], {"bill": c["code"], "amount": p["amount"], "reason": reason})


async def notice_or_404(nid, user):
    n = await db.payment_notices.find_one({"id": nid}, {"_id": 0})
    if not n:
        raise HTTPException(404, "Notice not found")
    await lease_or_404(n["lease_id"], user, {"_id": 0, "id": 1})
    if n["status"] != "pending":
        raise HTTPException(409, "This notice was already handled")
    return n
