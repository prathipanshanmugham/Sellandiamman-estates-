"""Deals: making them, offers, commission, closing and calling off, and paying co-brokers their share.

The listing follows the deal: an accepted offer puts it 'under offer', calling the deal off puts it back on the
market, closing takes it off the website and ends other deals on the same property."""
from fastapi import HTTPException

from app.core.access import branch_filter
from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify, notify_roles
from app.core.once import only_once
from app.core.text import normalize_phone
from app.domain.commission import calc_commission, default_checklist
from app.domain.money import r2, rupees
from app.services.customers import link_customer
from app.services.leads import add_activity, set_stage
from app.services.ledger import post_ledger
from app.services.properties import follow_deal

OPEN = ("negotiation", "agreement", "closing", "disputed")
CLOSED_AS = {"sale": "sold", "rent": "rented", "lease": "leased"}


def event(user, text, customer=None):
    """A line in the deal's history. `customer` is what the buyer reads in their portal; without it they see nothing."""
    return {"at": now_iso(), "by": user["name"], "event": text, **({"customer": customer} if customer else {})}


async def create_deal(data, user, lead=None):
    """Any listing of the person's branches can be sold by any agent, not only by the one who brought it in."""
    prop = await db.properties.find_one({"id": data["property_id"], "deleted": {"$ne": True}, **branch_filter(user)}, {"_id": 0})
    if not prop:
        raise HTTPException(404, "Property not found")
    if prop["status"] in ("closed", "archived", "inactive"):
        raise HTTPException(422, "This property is closed or withdrawn. Put it back on the market first.")
    if lead:
        same = await db.deals.find_one({"lead_id": lead["id"], "property_id": prop["id"], "stage": {"$in": list(OPEN)}, "deleted": {"$ne": True}},
                                       {"_id": 0, "code": 1})
        if same:
            raise HTTPException(409, f"Deal {same['code']} is already open for this enquiry and property")
    owner = await db.owners.find_one({"id": prop.get("owner_id")}, {"_id": 0, "name": 1}) if prop.get("owner_id") else None
    phone = data.get("buyer_phone") or (lead or {}).get("phone")
    d = {"id": new_id(), "code": await next_code("deal", "SE-D-"), "title": data["title"], "deal_type": data["deal_type"], "property_id": prop["id"],
         "property_title": prop["title"], "property_code": prop["code"], "lead_id": lead and lead["id"], "customer_id": (lead or {}).get("customer_id"),
         "buyer_name": data["buyer_name"], "buyer_phone": normalize_phone(phone) if phone else None,
         "seller_name": data.get("seller_name") or (owner or {}).get("name"), "expected_close": data.get("expected_close"), "notes": data.get("notes"),
         "assigned_to": data.get("assigned_to") or user["id"], "stage": "negotiation", "branch_id": prop.get("branch_id"), "offers": [],
         "agreed_value": None, "commission": None, "expected_commission": 0, "checklist": default_checklist(data["deal_type"]),
         "history": [event(user, "Deal created from enquiry" if lead else "Deal created", "We opened your file")],
         "created_by": user["id"], "created_at": now_iso(), "deleted": False}
    await db.deals.insert_one(dict(d))
    if not d["customer_id"] and d["buyer_phone"]:
        c = await link_customer("deals", d["id"], {"name": d["buyer_name"], "phone": d["buyer_phone"], "types": ["buyer"], "source": "deal",
                                                   "branch_id": d["branch_id"], "rm_id": d["assigned_to"]}, user)
        d["customer_id"] = c and c["id"]
    if lead:
        await add_activity(lead["id"], "deal", f"Deal {d['code']} opened for {d['property_code']}", user)
        if lead["stage"] != "won":
            await set_stage(lead, "negotiation", user)
    await audit(user, "deal_created", "deals", d["id"])
    return d


# ---------------- Offers ----------------
async def accept_offer(d, offer, user):
    """One offer is accepted: it sets the value, the others are declined, and the listing shows 'under offer'."""
    if (d.get("commission") or {}).get("agreement_signed") and d.get("agreed_value") != offer["amount"]:
        raise HTTPException(422, "The commission was agreed on another price. Ask for a change of the commission first.")
    offers = [{**o, "status": "accepted" if o["id"] == offer["id"] else "declined" if o["status"] in ("pending", "countered", "accepted") else o["status"]}
              for o in d["offers"]]
    r = await db.deals.update_one({"id": d["id"], "offers": d["offers"]}, {
        "$set": {"offers": offers, "agreed_value": offer["amount"], "stage": "agreement" if d["stage"] == "negotiation" else d["stage"]},
        "$push": {"history": event(user, f"Offer of {rupees(offer['amount'])} by {offer['party']} accepted", "Offer accepted")}})
    if not r.modified_count:
        raise HTTPException(409, "Someone else changed this deal. Please refresh.")
    if d.get("commission"):
        c = d["commission"]
        await apply_commission({**d, "agreed_value": offer["amount"]},
                               {**c["rule"], "payer": c["payer"], "splits": c["splits"], "agreement_signed": c["agreement_signed"]}, user)
    await follow_deal(d["property_id"], {"status": "under_offer"}, "published")


async def release_listing(d):
    """Back on the market, unless another open deal on it has an accepted offer."""
    other = await db.deals.find_one({"property_id": d["property_id"], "id": {"$ne": d["id"]}, "stage": {"$in": ["agreement", "closing"]},
                                     "deleted": {"$ne": True}}, {"_id": 0, "id": 1})
    if not other:
        await follow_deal(d["property_id"], {"status": "published"}, "under_offer")


# ---------------- Commission ----------------
async def apply_commission(deal, payload, user):
    calc = calc_commission(deal.get("agreed_value") or 0, {"type": payload["type"], "value": payload["value"]}, payload.get("splits"))
    com = {"rule": {"type": payload["type"], "value": payload["value"]}, "payer": payload["payer"],
           "agreement_signed": payload.get("agreement_signed", False), **calc, "set_by": user["name"], "at": now_iso()}
    sets = {"commission": com, "expected_commission": calc["gross"]}
    if com["agreement_signed"]:
        sets["checklist.0.done"] = True
    await db.deals.update_one({"id": deal["id"]}, {"$set": sets, "$push": {"history": event(user, f"Commission set: {rupees(calc['gross'])}")}})
    await audit(user, "commission_set", "deals", deal["id"], {"gross": calc["gross"], "rule": com["rule"]})
    return com


async def pay_split(d, index, reference, day, user):
    """Pays a co-broker or referrer the share promised to them when the deal closed."""
    splits = (d.get("commission") or {}).get("splits") or []
    if d["stage"] != "won" or not 0 <= index < len(splits):
        raise HTTPException(422, "Shares are paid once the deal is closed")
    s = splits[index]
    # "exists", not "is empty": inside a list, a check for empty is true as soon as the path can be read another way
    r = await db.deals.update_one({"id": d["id"], f"commission.splits.{index}.paid_on": {"$exists": False}}, {
        "$set": {f"commission.splits.{index}.paid_on": day or today_str(), f"commission.splits.{index}.paid_reference": reference},
        "$push": {"history": event(user, f"{rupees(s['amount'])} paid to {s['party']}, ref {reference}")}})
    if not r.modified_count:
        raise HTTPException(409, "This share was already paid")
    text = f"{s['kind'].replace('_', ' ')} share paid to {s['party']} ({d['code']}), ref {reference}"
    await post_ledger("commission_payable", "out", s["amount"], "deal", d["id"], text, user, s["party"], branch_id=d.get("branch_id"))
    await post_ledger("company", "out", s["amount"], "deal", d["id"], text, user, s["party"], "expense:commission_shared", d.get("branch_id"))
    await audit(user, "commission_share_paid", "deals", d["id"], {"party": s["party"], "amount": s["amount"], "reference": reference})


# ---------------- Closing and calling off ----------------
async def close_deal(d, user):
    c = d.get("commission")
    if not d.get("agreed_value"):
        raise HTTPException(422, "Accept an offer before closing")
    if not c:
        raise HTTPException(422, "Set the commission before closing")
    if not c.get("agreement_signed"):
        raise HTTPException(422, "The commission must be agreed in writing before closing")
    if await db.approvals.find_one({"entity_id": d["id"], "status": {"$in": ["pending", "failed"]}}, {"_id": 0, "id": 1}):
        raise HTTPException(422, "An approval is still waiting. It is decided before the deal can close.")
    async with only_once(f"deal-close:{d['id']}", "This deal is already closed"):
        r = await db.deals.update_one({"id": d["id"], "stage": {"$nin": ["won", "cancelled"]}}, {
            "$set": {"stage": "won", "closed_at": now_iso(), "closed_on": today_str(), "final_commission": c["gross"], "company_net_commission": c["company_net"]},
            "$push": {"history": event(user, "Deal closed (won)", "Completed. Congratulations!")}})
        if not r.modified_count:
            raise HTTPException(409, "This deal is already closed")
    for s in c.get("splits", []):
        await post_ledger("commission_payable", "in", s["amount"], "deal", d["id"], f"{s['kind'].replace('_', ' ')} share due to {s['party']} ({d['code']})",
                          user, s["party"], branch_id=d.get("branch_id"))
    await follow_deal(d["property_id"], {"status": "closed", "closed_as": CLOSED_AS[d["deal_type"]]})
    await _move_lead(d, "won", user)
    await _end_other_deals(d, user)
    await audit(user, "deal_closed", "deals", d["id"], {"commission": c["gross"]})
    await notify_roles(["director", "accountant"], f"Deal closed: {d['code']}", f"Commission earned {rupees(c['gross'])}", f"/erp/deals/{d['id']}",
                       dedupe=f"won:{d['id']}", branch_id=d.get("branch_id"))
    return r2(c["gross"])


async def _move_lead(d, stage, user, only_from=None):
    lead = await db.leads.find_one({"id": d["lead_id"], "deleted": {"$ne": True}}, {"_id": 0}) if d.get("lead_id") else None
    if lead and (not only_from or lead["stage"] == only_from):
        await set_stage(lead, stage, user)


async def _end_other_deals(d, user):
    """The property is gone: other open deals on it cannot go ahead."""
    why = f"The property was {CLOSED_AS[d['deal_type']]} through {d['code']}"
    for o in await db.deals.find({"property_id": d["property_id"], "id": {"$ne": d["id"]}, "stage": {"$in": list(OPEN)}, "deleted": {"$ne": True}},
                                 {"_id": 0, "id": 1, "code": 1, "assigned_to": 1, "lead_id": 1}).to_list(50):
        await db.deals.update_one({"id": o["id"]}, {"$set": {"stage": "cancelled", "cancel_reason": why},
                                                    "$push": {"history": event(user, f"Cancelled: {why}", "This property is no longer available")}})
        if o.get("lead_id") != d.get("lead_id"):
            await _move_lead(o, "matched", user, only_from="negotiation")
        await notify([o["assigned_to"]], f"{o['code']} ended", why, f"/erp/deals/{o['id']}", dedupe=f"dealend:{o['id']}")


async def call_off(d, status, reason, user):
    r = await db.deals.update_one({"id": d["id"], "stage": {"$nin": ["won", "cancelled"]}}, {
        "$set": {"stage": status, "cancel_reason": reason},
        "$push": {"history": event(user, f"{status.capitalize()}: {reason}", "This deal did not go ahead" if status == "cancelled" else None)}})
    if not r.modified_count:
        raise HTTPException(422, "This deal is already closed")
    if status == "cancelled":
        await release_listing(d)
        await _move_lead(d, "matched", user, only_from="negotiation")  # the enquiry goes on: the customer may still want another property
    await audit(user, f"deal_{status}", "deals", d["id"], {"reason": reason})
