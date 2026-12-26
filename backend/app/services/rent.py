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
from app.domain.money import r2, rupees
from app.domain.rent import add_paid, allocate, even_out, months_of, period_text, rent_position
from app.services.ledger import post_ledger

BUSY = "Someone else is changing this lease. Please try again."
MOVED = "moved"  # not money that came in: rent paid too much for one month that covers another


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
        raise HTTPException(422, f"Only {rupees(lease.get('deposit_held') or 0)} of the deposit is held")
    move = {"id": new_id(), "lease_id": lease["id"], "amount": amount, "direction": "out", "reason": f"Used for {what}",
            "kind": "used", "idempotency_key": new_id(), "by": user["id"], "by_name": user.get("name"), "created_at": now_iso()}
    await db.deposit_movements.insert_one(dict(move))
    await post_ledger("deposits", "out", amount, "deposit", move["id"], f"Deposit used for {what} {lease['code']}", user,
                      lease["tenant_name"], "tenant_deposit", lease.get("branch_id"))
    return move["id"]


async def return_to_deposit(lease, move_id, amount, user, why):
    """Undoes take_from_deposit when the payment it paid for is taken back."""
    await db.leases.update_one({"id": lease["id"]}, {"$inc": {"deposit_held": amount}})
    await db.deposit_movements.insert_one({"id": new_id(), "lease_id": lease["id"], "amount": amount, "direction": "in",
                                           "reason": why, "kind": "returned", "undoes": move_id, "idempotency_key": new_id(),
                                           "by": user["id"], "by_name": user.get("name"), "created_at": now_iso()})
    await post_ledger("deposits", "in", amount, "deposit", move_id, f"Deposit returned {lease['code']}: {why}", user,
                      lease["tenant_name"], "tenant_deposit", lease.get("branch_id"))


async def record_rent(lease, amount, method, day, key, user, period=None, reference=None, source="staff"):
    """Records rent received. More than one month's rent is spread over the unpaid months, with a receipt for each."""
    check_received_on(day)
    amount = r2(amount)
    if await db.rent_payments.find_one({"idempotency_key": key}, {"_id": 0, "id": 1}):
        raise HTTPException(409, "This rent payment was already recorded")
    async with only_once(f"rent:{key}", "This rent payment was already recorded"):
        parts, used = [], None

        def pay(ls):
            nonlocal parts
            try:
                parts = allocate(ls["schedule"], amount, period)
            except ValueError as e:
                raise HTTPException(422, str(e))
            return add_paid(ls["schedule"], parts)
        lease, _ = await move_balance(lease["id"], pay)
        if method == "deposit":
            try:
                used = await take_from_deposit(lease, amount, user, "rent")
            except HTTPException:
                await move_balance(lease["id"], lambda ls: add_paid(ls["schedule"], parts, -1))
                raise
        rows = await _receipts(lease, parts, method, day, key, user, reference, source, used)
    await audit(user, "rent_recorded", "leases", lease["id"], {"amount": amount, "months": [p["period"] for p in rows]})
    return rows


async def _receipts(lease, parts, method, day, key, user, reference=None, source="staff", used=None):
    """A receipt and a ledger entry for each (month, amount). An amount below zero is rent that went back."""
    rows, batch = [], new_id()
    for i, (month, part) in enumerate(parts):
        p = {"id": new_id(), "batch_id": batch, "lease_id": lease["id"], "lease_code": lease["code"], "owner_id": lease.get("owner_id"),
             "property_id": lease["property_id"], "branch_id": lease.get("branch_id"), "tenant_name": lease["tenant_name"],
             "mgmt_fee_pct": lease.get("mgmt_fee_pct") or 0, "period": month, "amount": part, "method": method, "reference": reference,
             "date": day, "idempotency_key": key if i == 0 else f"{key}:{i}", "deposit_move_id": used, "source": source,
             "statement_id": None, "receipt_no": await next_code("rent_receipt", "RR-", 5), "by": user["id"],
             "by_name": user.get("name"), "created_at": now_iso()}
        await db.rent_payments.insert_one(dict(p))
        what = "received on behalf of owner" if part > 0 else "moved to another month" if method == MOVED else "given back to the tenant"
        await post_ledger("owner_funds", "in" if part > 0 else "out", abs(part), "rent", p["id"], f"Rent {period_text(month)} {lease['code']} {what}",
                          user, lease.get("owner_id"), "rent_collected", lease.get("branch_id"))
        rows.append(p)
    return rows


async def give_back_rent(lease, method, day, reference, key, user):
    """Settles rent that was paid for days after the lease ended. It comes out of the owner's money, so the owner's next
    statement takes it off."""
    check_received_on(day)
    async with only_once(f"rent:{key}", "This was recorded already"):
        moves, back = [], []

        def settle(ls):
            nonlocal moves, back
            moves, back = even_out(ls["schedule"])
            if not moves and not back:
                raise HTTPException(422, "No rent was paid too much on this lease")
            return add_paid(ls["schedule"], moves + back)
        await move_balance(lease["id"], settle)
        rows = await _receipts(lease, moves, MOVED, day, f"{key}:moved", user) + await _receipts(lease, back, method, day, key, user, reference)
    out = r2(-sum(amount for _, amount in back))
    await audit(user, "rent_given_back", "leases", lease["id"], {"amount": out, "moved": r2(sum(amount for _, amount in moves if amount > 0))})
    return {"given_back": out, "receipts": rows}


async def undo_rent(p, reason, user):
    """Takes a rent receipt back (cheque returned, entered by mistake): the month is unpaid again. When the owner was
    already given this rent, their next statement takes it off."""
    if p["method"] == MOVED:
        raise HTTPException(422, "This only moved money from one month to another")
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
