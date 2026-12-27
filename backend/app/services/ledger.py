"""The company's ledgers: posting entries and reversing them. Entries are never changed or deleted; a mistake is put
right by an entry the other way round."""
from fastapi import HTTPException

from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id, next_code


async def post_ledger(ledger, direction, amount, ref_type, ref_id, description, user, party=None, account=None,
                      branch_id=None, reversal_of=None):
    """Adds one entry. `day` is the day in India, which is what reports go by."""
    amount = round(float(amount), 2)
    if amount <= 0:
        return None
    entry = {"id": new_id(), "code": await next_code("ledger", "LE-", 6), "ledger": ledger, "direction": direction,
             "amount": amount, "account": account or ref_type, "ref_type": ref_type, "ref_id": ref_id,
             "party": party, "description": description, "posted_by": user["id"] if user else None,
             "posted_at": now_iso(), "day": today_str(), "reversal_of": reversal_of, "reversed": False, "branch_id": branch_id}
    await db.ledger_entries.insert_one(dict(entry))
    return entry


async def reverse_entry(entry, reason, user):
    """Posts the opposite of an entry, once."""
    r = await db.ledger_entries.update_one({"id": entry["id"], "reversed": False, "reversal_of": None},
                                           {"$set": {"reversed": True}})
    if not r.modified_count:
        raise HTTPException(409, "This entry was already taken back, or takes another one back")
    rev = await post_ledger(entry["ledger"], "out" if entry["direction"] == "in" else "in", entry["amount"],
                            entry["ref_type"], entry["ref_id"], f"Reversal of {entry['code']}: {reason}", user,
                            entry.get("party"), entry.get("account"), entry.get("branch_id"), entry["id"])
    await audit(user, "ledger_reversal", "finance", entry["id"], {"reason": reason})
    return rev


async def reverse_for(ref_type, ref_id, reason, user):
    """Reverses every live entry made for one record (a repair, a payment, an expense)."""
    rows = await db.ledger_entries.find({"ref_type": ref_type, "ref_id": ref_id, "reversed": False, "reversal_of": None}, {"_id": 0}).to_list(100)
    return [await reverse_entry(e, reason, user) for e in rows]
