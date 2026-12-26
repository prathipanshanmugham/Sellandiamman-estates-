"""Enquiries: making them, their history, and removing a person's data on request."""
import re

from fastapi import HTTPException

from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify, notify_roles
from app.domain.leads import CLOSED, FROM_INTEREST
from app.services.customers import LEAD_TYPE, link_customer
from app.services.people import there
from app.services.places import all_places, branch_for_place, head_office_id

ASKED = ("source", "interest", "property_id", "budget_min", "budget_max", "preferred_locations", "requirements", "email", "preferred_contact",
         "utm_source", "campaign_id")
# Filled in on an open enquiry when it has nothing there yet
FILL = ("property_id", "budget_min", "budget_max", "preferred_locations", "requirements", "email", "organization", "assigned_to", "branch_id")


async def add_activity(lead_id, kind, notes, user=None, extra=None):
    await db.lead_activities.insert_one({"id": new_id(), "lead_id": lead_id, "kind": kind, "notes": notes,
                                         "user_id": user["id"] if user else None,
                                         "user_name": user.get("name") if user else "System",
                                         "created_at": now_iso(), **(extra or {})})


async def branch_from_text(text):
    """Branch for an enquiry from the places it mentions ("Thindal, Nasiyanur"), else the head office."""
    words = {w.strip().lower() for w in re.split(r"[,/;&]| and ", text or "") if w.strip()}
    if words:
        rows = [r for r in await all_places() if r.get("active") is not False and r["name"].lower() in words]
        for r in sorted(rows, key=lambda r: r["kind"] != "locality"):
            return r.get("branch_id") or await branch_for_place(r.get("city"))
    return await head_office_id()


async def tell_team(lead, title, body, dedupe):
    """The person who handles the enquiry; when nobody does yet, the managers of the branch."""
    link = f"/erp/leads/{lead['id']}"
    if lead.get("assigned_to"):
        await notify([lead["assigned_to"]], title, body, link, dedupe=dedupe)
    await notify_roles(["super_admin", "director", "branch_manager"], title, body, link, dedupe=dedupe, branch_id=lead.get("branch_id"))


async def _asked_again(lead, data, note, user):
    """The same person asks again: what they want now is kept as its own entry, and gaps in the enquiry are filled."""
    asked = {k: data.get(k) for k in ASKED if data.get(k) not in (None, "")}
    prop = await db.properties.find_one({"id": data.get("property_id")}, {"_id": 0, "code": 1, "title": 1}) if data.get("property_id") else None
    await add_activity(lead["id"], "duplicate_enquiry", note or "They asked again", user,
                       {"asked": {**asked, **({"property_code": prop["code"], "property_title": prop["title"]} if prop else {})}})
    upd = {k: data[k] for k in FILL if data.get(k) not in (None, "") and lead.get(k) in (None, "")}
    if data.get("marketing_consent"):
        upd["consent"] = {"marketing": True, "recorded_at": now_iso()}
    upd.update({"updated_at": now_iso(), "last_enquiry_at": now_iso()})
    op = {"$set": upd}
    if data.get("property_id"):
        op["$addToSet"] = {"property_ids": data["property_id"]}
    await db.leads.update_one({"id": lead["id"]}, op)
    if data.get("marketing_consent") or data.get("customer_type"):
        await link_customer("leads", lead["id"], {"name": data["name"], "phone": data["phone"], "email": data.get("email"), "source": data.get("source"),
                                                   "types": [LEAD_TYPE.get(data.get("customer_type"), "buyer")],
                                                   "marketing_consent": data.get("marketing_consent")}, user)
    if not user:
        await tell_team(lead, f"{lead['name']} asked again", (f"{prop['code']} {prop['title']}: " if prop else "") + (note or "")[:160],
                        f"again:{lead['id']}:{now_iso()[:16]}")
    return {**lead, **upd}


async def create_lead(data, user, note=None):
    """Returns (lead, already_open). Someone with an open enquiry gets a new entry in it instead of a second enquiry."""
    if data.get("property_id") and not await there("properties", [data["property_id"]]):
        raise HTTPException(422, "Property not found")
    data["campaign_id"] = next(iter(await there("campaigns", [data.get("campaign_id")])), None)
    if not data.get("force"):
        dup = await db.leads.find_one({"phone": data["phone"], "stage": {"$nin": CLOSED}, "deleted": {"$ne": True}}, {"_id": 0}, sort=[("created_at", -1)])
        if dup:
            return await _asked_again(dup, data, note, user), True
    interest = data.get("interest") or "buy"
    lead = {"id": new_id(), "code": await next_code("lead", "SE-LD-", 5), "stage": "new", "deleted": False,
            "created_at": now_iso(), "updated_at": now_iso(), "last_enquiry_at": now_iso(), "created_by": user["id"] if user else None,
            "contacts": [], "lost_reason": None, "closed_at": None,
            **{k: data.get(k) for k in ("name", "phone", "organization", "assigned_to", "branch_id", "next_follow_up", *ASKED)},
            "interest": interest, "customer_type": data.get("customer_type") or FROM_INTEREST.get(interest, "buyer"),
            "property_ids": [data["property_id"]] if data.get("property_id") else [],
            "consent": {"marketing": bool(data.get("marketing_consent")), "recorded_at": now_iso()}}
    if not lead["branch_id"]:
        lead["branch_id"] = await branch_from_text(lead.get("preferred_locations"))
    await db.leads.insert_one(dict(lead))
    c = await link_customer("leads", lead["id"], {
        "name": lead["name"], "phone": lead["phone"], "email": lead.get("email"), "organization": lead.get("organization"),
        "types": [LEAD_TYPE.get(lead["customer_type"], "buyer")], "source": lead.get("source"),
        "branch_id": lead["branch_id"], "rm_id": lead.get("assigned_to"), "preferred_contact": lead.get("preferred_contact"),
        "marketing_consent": data.get("marketing_consent")}, user)
    lead["customer_id"] = c and c["id"]
    await add_activity(lead["id"], "created", note or "Enquiry added", user)
    if lead.get("assigned_to") and lead["assigned_to"] != (user or {}).get("id"):
        await notify([lead["assigned_to"]], f"An enquiry for you: {lead['name']}", lead.get("requirements") or "",
                     f"/erp/leads/{lead['id']}", dedupe=f"assign:{lead['id']}:{lead['assigned_to']}")
    return lead, False


async def set_stage(lead, stage, user, reason=None):
    """Moves an enquiry to a stage; a closed one remembers when, a reopened one starts clean."""
    if stage == lead["stage"]:
        return {}
    upd = {"stage": stage, "updated_at": now_iso(), "closed_at": now_iso() if stage in CLOSED else None,
           "lost_reason": reason if stage == "lost" else None}
    if stage in CLOSED:
        upd["next_follow_up"] = None
    await db.leads.update_one({"id": lead["id"]}, {"$set": upd})
    await add_activity(lead["id"], "stage_change", f"Moved from {lead['stage'].replace('_', ' ')} to {stage.replace('_', ' ')}" + (f" ({reason})" if upd["lost_reason"] else ""), user)
    return upd


async def anonymise_lead_record(lead, user, reason=None):
    lid = lead["id"]
    await db.leads.update_one({"id": lid}, {"$set": {
        "name": "Anonymised contact", "phone": None, "email": None, "organization": None, "requirements": None,
        "preferred_locations": None, "contacts": [], "utm_source": None, "anonymised": True, "next_follow_up": None,
        "anonymised_at": now_iso(), "consent": {"marketing": False, "recorded_at": now_iso()},
        "stage": lead["stage"] if lead["stage"] in CLOSED else "lost", "closed_at": lead.get("closed_at") or now_iso(),
        "lost_reason": lead.get("lost_reason") or "data_removal_request", "updated_at": now_iso()}})
    await db.lead_activities.update_many({"lead_id": lid}, {"$set": {"notes": "[removed on request]", "outcome": None, "asked": None}})
    await db.site_visits.update_many({"lead_id": lid}, {"$set": {"lead_name": "Anonymised contact", "feedback": None, "notes": None}})
    await audit(user, "lead_anonymised", "leads", lid, {"code": lead["code"], "reason": reason})
