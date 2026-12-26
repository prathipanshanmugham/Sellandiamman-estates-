"""Enquiries: making them, their history, and removing a person's data on request."""
import re
from datetime import datetime

from app.core.audit import audit
from app.core.clock import IST, now_iso
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.services.customers import LEAD_TYPE, link_customer
from app.services.places import branch_for_place, head_office_id


def ist_now_str():
    return datetime.now(IST).strftime("%Y-%m-%dT%H:%M")


async def add_activity(lead_id, kind, notes, user=None, extra=None):
    await db.lead_activities.insert_one({"id": new_id(), "lead_id": lead_id, "kind": kind, "notes": notes,
                                         "user_id": user["id"] if user else None,
                                         "user_name": user.get("name") if user else "System",
                                         "created_at": now_iso(), **(extra or {})})


async def branch_from_text(text):
    """Branch for a lead from the places it mentions ("Thindal, Nasiyanur"), else the head office."""
    if text:
        words = [w.strip().lower() for w in re.split(r"[,/;&]| and ", text) if w.strip()]
        rows = await db.locations.find({"active": {"$ne": False}}, {"_id": 0, "name": 1, "kind": 1, "branch_id": 1, "city": 1}).to_list(5000)
        for kind in ("locality", "city"):
            for r in rows:
                if r["kind"] == kind and r["name"].lower() in words:
                    return r.get("branch_id") or await branch_for_place(r.get("city"))
    return await head_office_id()


async def create_lead(data, user, note=None):
    """Returns (lead, is_duplicate). Duplicate open lead with same phone gets an activity instead."""
    dup = await db.leads.find_one({"phone": data["phone"], "stage": {"$nin": ["won", "lost"]}, "deleted": {"$ne": True}},
                                  {"_id": 0})
    if dup and not data.get("force"):
        await add_activity(dup["id"], "duplicate_enquiry", note or "Repeat enquiry received", user)
        return dup, True
    lead = {"id": new_id(), "code": await next_code("lead", "SE-LD-", 5), "stage": "new", "deleted": False,
            "created_at": now_iso(), "updated_at": now_iso(), "created_by": user["id"] if user else None,
            "contacts": [], "lost_reason": None, "next_follow_up": None,
            **{k: data.get(k) for k in ("name", "phone", "email", "organization", "customer_type", "source", "interest",
                                        "budget_min", "budget_max", "preferred_locations", "requirements",
                                        "property_id", "assigned_to", "branch_id", "next_follow_up",
                                        "preferred_contact", "utm_source", "campaign_id")},
            "consent": {"marketing": bool(data.get("marketing_consent")), "recorded_at": now_iso()}}
    if not lead.get("branch_id"):
        lead["branch_id"] = await branch_from_text(lead.get("preferred_locations"))
    await db.leads.insert_one(dict(lead))
    c = await link_customer("leads", lead["id"], {
        "name": lead["name"], "phone": lead["phone"], "email": lead.get("email"), "organization": lead.get("organization"),
        "types": [LEAD_TYPE.get(lead.get("customer_type"), "buyer")], "source": lead.get("source"),
        "branch_id": lead["branch_id"], "rm_id": lead.get("assigned_to"), "preferred_contact": lead.get("preferred_contact"),
        "marketing_consent": data.get("marketing_consent")}, user)
    lead["customer_id"] = c and c["id"]
    await add_activity(lead["id"], "created", note or "Lead created", user)
    if lead.get("assigned_to"):
        await notify([lead["assigned_to"]], f"New lead assigned: {lead['name']}", lead.get("requirements") or "",
                     f"/erp/leads/{lead['id']}", dedupe=f"assign:{lead['id']}:{lead['assigned_to']}")
    return lead, False


async def anonymise_lead_record(lead, user, reason=None):
    lid = lead["id"]
    await db.leads.update_one({"id": lid}, {"$set": {
        "name": "Anonymised contact", "phone": None, "email": None, "organization": None, "requirements": None,
        "preferred_locations": None, "contacts": [], "utm_source": None, "anonymised": True,
        "anonymised_at": now_iso(), "consent": {"marketing": False, "recorded_at": now_iso()},
        "stage": lead["stage"] if lead["stage"] in ("won", "lost") else "lost",
        "lost_reason": lead.get("lost_reason") or "data_removal_request", "updated_at": now_iso()}})
    await db.lead_activities.update_many({"lead_id": lid}, {"$set": {"notes": "[removed on request]", "outcome": None}})
    await db.site_visits.update_many({"lead_id": lid}, {"$set": {"lead_name": "Anonymised contact", "feedback": None,
                                                                 "notes": None}})
    await audit(user, "lead_anonymised", "leads", lid, {"code": lead["code"], "reason": reason})
