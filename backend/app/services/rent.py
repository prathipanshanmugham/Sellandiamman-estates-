"""Rent: receiving it, taking a receipt back, the deposit, renewing and ending a lease.

The balance of every month lives on the lease itself. A payment first moves that balance (only if nobody else changed
it meanwhile), then its receipts and ledger entries are written, one receipt for each month it covers."""
from fastapi import HTTPException

from app.core.access import reach
from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.once import only_once
from app.documents.pdf import inr
from app.domain.money import r2
from app.domain.rent import add_paid, allocate, months_of, period_text, rent_position
from app.services.ledger import post_ledger

BUSY = "Someone else is changing this lease. Please try again."


async def lease_or_404(lid, user, fields=None):
    lease = await db.leases.find_one({"id": lid, **reach(user, "leases")}, fields or {"_id": 0})
    if not lease:
        raise HTTPException(404, "Lease not found")
    return lease


def check_received_on(day, start=None):
    """The day money was received cannot be in the future."""
    if day > today_str():
        raise HTTPException(422, "The date received cannot be in the future")


async def move_balance(lid, change, extra=None):
    """Applies change(lease) -> new schedule, but only on the schedule that was read; tries again when it moved."""
    for _ in range(5):
        lease = await db.leases.find_one({"id": lid}, {"_id": 0})
        new = change(lease)
        r = await db.leases.update_one({"id": lid, "schedule": lease["schedule"]},
                                       {"$set": {**months_of(new), "updated_at": now_iso(), **(extra or {})}})
        if r.matched_count:
            return lease, new
    raise HTTPException(409, BUSY)


async def take_from_deposit(lease, amount, user, what):
    """Uses the tenant's deposit to pay something they owe."""
    r = await db.leases.update_one({"id": lease["id"], "deposit_held": {"$gte": amount - 0.001}}, {"$inc": {"deposit_held": -amount}})
    if not r.modified_count:
        raise HTTPException(422, f"Only {inr(lease.get('deposit_held') or 0)} of the deposit is held")
    move = {"id": new_id(), "lease_id": lease["id"], "amount": amount, "direction": "out", "reason": f"Used for {what}",
            "kind": "used", "idempotency_key": new_id(), "by": user["id"], "created_at": now_iso()}
    await db.deposit_movements.insert_one(dict(move))
    await post_ledger("deposits", "out", amount, "deposit", move["id"], f"Deposit used for {what} {lease['code']}", user,
                      lease["tenant_name"], "tenant_deposit", lease.get("branch_id"))
    return move["id"]


async def return_to_deposit(lease, move_id, amount, user, why):
    """Undoes take_from_deposit when the payment it paid for is taken back."""
    await db.leases.update_one({"id": lease["id"]}, {"$inc": {"deposit_held": amount}})
    await db.deposit_movements.insert_one({"id": new_id(), "lease_id": lease["id"], "amount": amount, "direction": "in",
                                           "reason": why, "kind": "returned", "undoes": move_id, "idempotency_key": new_id(),
                                           "by": user["id"], "created_at": now_iso()})
    await post_ledger("deposits", "in", amount, "deposit", move_id, f"Deposit returned {lease['code']}: {why}", user,
                      lease["tenant_name"], "tenant_deposit", lease.get("branch_id"))


async def record_rent(lease, amount, method, day, key, user, period=None, reference=None, source="staff"):
    """Records rent received. More than one month's rent is spread over the unpaid months, with a receipt for each."""
    check_received_on(day)
    amount = r2(amount)
    if await db.rent_payments.find_one({"idempotency_key": key}, {"_id": 0, "id": 1}):
        raise HTTPException(409, "This rent payment was already recorded")
    async with only_once(f"rent:{key}", "This rent payment was already recorded"):
        used = await take_from_deposit(lease, amount, user, "rent") if method == "deposit" else None
        parts = []

        def pay(ls):
            nonlocal parts
            try:
                parts = allocate(ls["schedule"], amount, period)
            except ValueError as e:
                raise HTTPException(422, str(e))
            return add_paid(ls["schedule"], parts)
        try:
            await move_balance(lease["id"], pay)
        except HTTPException:
            if used:
                await return_to_deposit(lease, used, amount, user, "rent was not recorded")
            raise
        rows, batch = [], new_id()
        for i, (month, part) in enumerate(parts):
            p = {"id": new_id(), "batch_id": batch, "lease_id": lease["id"], "lease_code": lease["code"], "owner_id": lease.get("owner_id"),
                 "property_id": lease["property_id"], "branch_id": lease.get("branch_id"), "tenant_name": lease["tenant_name"],
                 "mgmt_fee_pct": lease.get("mgmt_fee_pct") or 0, "period": month, "amount": part, "method": method, "reference": reference,
                 "date": day, "idempotency_key": key if i == 0 else f"{key}:{month}", "deposit_move_id": used, "source": source,
                 "statement_id": None, "receipt_no": await next_code("rent_receipt", "RR-", 5), "by": user["id"],
                 "by_name": user.get("name"), "created_at": now_iso()}
            await db.rent_payments.insert_one(dict(p))
            await post_ledger("owner_funds", "in", part, "rent", p["id"], f"Rent {period_text(month)} {lease['code']} received on behalf of owner",
                              user, lease.get("owner_id"), "rent_collected", lease.get("branch_id"))
            rows.append(p)
    await audit(user, "rent_recorded", "leases", lease["id"], {"amount": amount, "months": [p["period"] for p in rows]})
    return rows


async def undo_rent(p, reason, user):
    """Takes a rent receipt back (cheque returned, entered by mistake): the month is unpaid again. When the owner was
    already given this rent, their next statement takes it off."""
    r = await db.rent_payments.update_one({"id": p["id"], "reversed": {"$ne": True}}, {"$set": {
        "reversed": True, "reversed_on": today_str(), "reversed_reason": reason, "reversed_by": user["name"], "reversal_statement_id": None}})
    if not r.modified_count:
        raise HTTPException(409, "This receipt was already taken back")
    lease, _ = await move_balance(p["lease_id"], lambda ls: add_paid(ls["schedule"], [(p["period"], p["amount"])], -1))
    if p.get("deposit_move_id"):
        await return_to_deposit(lease, p["deposit_move_id"], p["amount"], user, f"receipt {p['receipt_no']} taken back")
    await audit(user, "rent_reversed", "leases", p["lease_id"], {"receipt": p["receipt_no"], "amount": p["amount"], "reason": reason})


def lease_view(ls, today):
    """A lease for lists: where the rent stands, without the month-by-month lines."""
    out = {k: v for k, v in ls.items() if k not in ("schedule", "handovers", "issues")}
    out.update(rent_position(ls.get("schedule") or [], today))
    out["state"] = "ended" if ls["status"] == "ended" else "expired" if ls["end_date"] < today else "active"
    return out
