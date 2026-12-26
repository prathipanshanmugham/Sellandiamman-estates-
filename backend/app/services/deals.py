"""Deals: commission and closing."""

from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.documents.pdf import inr
from app.domain.commission import calc_commission


async def apply_commission(deal, payload, user):
    calc = calc_commission(deal.get("agreed_value") or 0, {"type": payload["type"], "value": payload["value"]},
                           payload.get("splits"))
    com = {"rule": {"type": payload["type"], "value": payload["value"]}, "payer": payload["payer"],
           "agreement_signed": payload.get("agreement_signed", False), **calc, "set_by": user["name"], "at": now_iso()}
    sets = {"commission": com, "expected_commission": calc["gross"]}
    if com["agreement_signed"]:
        sets["checklist.0.done"] = True
    await db.deals.update_one({"id": deal["id"]}, {"$set": sets,
                                                   "$push": {"history": {"at": now_iso(), "by": user["name"],
                                                                         "event": f"Commission set: {inr(calc['gross'])}"}}})
    await audit(user, "commission_set", "deals", deal["id"], {"gross": calc["gross"], "rule": com["rule"]})
    return com
