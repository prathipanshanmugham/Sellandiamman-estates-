"""The company's ledgers: posting and reversing entries."""
from fastapi import HTTPException

from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id, next_code


async def post_ledger(ledger, direction, amount, ref_type, ref_id, description, user, party=None, account=None,
                      branch_id=None):
    """Adds one entry. `day` is the day in India, which is what reports go by."""
    amount = round(float(amount), 2)
    if amount <= 0:
        return None
    entry = {"id": new_id(), "code": await next_code("ledger", "LE-", 6), "ledger": ledger, "direction": direction,
             "amount": amount, "account": account or ref_type, "ref_type": ref_type, "ref_id": ref_id,
             "party": party, "description": description, "posted_by": user["id"] if user else None,
             "posted_at": now_iso(), "day": today_str(), "reversal_of": None, "reversed": False, "branch_id": branch_id}
    await db.ledger_entries.insert_one(dict(entry))
    return entry


async def do_reverse(entry, reason, user):
    r = await db.ledger_entries.update_one({"id": entry["id"], "reversed": False, "reversal_of": None},
                                           {"$set": {"reversed": True}})
    if not r.modified_count:
        raise HTTPException(409, "Entry is already reversed or is itself a reversal")
    rev = await post_ledger(entry["ledger"], "out" if entry["direction"] == "in" else "in", entry["amount"],
                            entry["ref_type"], entry["ref_id"], f"Reversal of {entry['code']}: {reason}", user,
                            entry.get("party"), entry.get("account"), entry.get("branch_id"))
    await db.ledger_entries.update_one({"id": rev["id"]}, {"$set": {"reversal_of": entry["id"]}})
    await audit(user, "ledger_reversal", "finance", entry["id"], {"reason": reason})
    return rev
