"""Buyer / client portal: homes picked for them, visits, and how their purchase or lease is going."""
import asyncio
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import buyer_user
from app.core.clock import ist_now_str, now_iso, say_time
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify, notify_roles
from app.core.text import DATE
from app.domain.tickets import ACTIVE as OPEN_REQUESTS
from app.services import catalogue
from app.services.buyers import buyer_records
from app.services.leads import add_activity, create_lead

router = APIRouter(prefix="/buyer")

STEPS = (("negotiation", "Agreeing the price"), ("agreement", "Agreement and papers"), ("closing", "Final payment and handover"), ("won", "Completed"))
HOME = ("id", "code", "listing_id", "title", "locality", "city", "price", "price_unit", "price_on_request", "bedrooms", "category", "transaction", "images",
        "built_area", "plot_area", "area_unit")
SLOTS = {"morning": "10:00", "afternoon": "14:00", "evening": "17:00"}


async def _homes(ids):
    """{id: home} as a customer may see it. `live` homes can be opened on the website."""
    if not ids:
        return {}
    live = {p["listing_id"] for p in await catalogue.listings()}
    out = {}
    async for p in db.properties.find({"id": {"$in": list(ids)}, "deleted": {"$ne": True}}, {"_id": 0, "status": 1, **dict.fromkeys(HOME, 1)}):
        hidden = p.get("price_on_request") or not p.get("price")
        out[p["id"]] = {**{k: p.get(k) for k in HOME}, "images": (p.get("images") or [])[:1], "price": None if hidden else p["price"], "price_on_request": bool(hidden),
                        "live": p.get("listing_id") in live, "available": p["status"] in ("published", "under_offer", "ready_to_market")}
    return out


async def _agents(ids):
    ids = [i for i in set(ids) if i]
    return {u.pop("id"): u async for u in db.users.find({"id": {"$in": ids}, "active": True},
                                                        {"_id": 0, "id": 1, "name": 1, "phone": 1, "whatsapp": 1, "email": 1, "designation": 1})}


def _deal(d):
    keys = [k for k, _ in STEPS]
    at = keys.index(d["stage"]) if d["stage"] in keys else -1
    return {**{k: d.get(k) for k in ("id", "code", "title", "deal_type", "property_id", "property_title", "stage", "expected_close", "agreed_value", "created_at", "closed_at")},
            "steps": [{"key": k, "label": text, "done": i < at or d["stage"] == "won", "current": i == at and d["stage"] != "won"} for i, (k, text) in enumerate(STEPS)],
            "checklist": [{"item": c["item"], "done": bool(c.get("done"))} for c in d.get("checklist", []) if "commission" not in c["item"].lower()],
            "history": [{"at": h["at"], "event": h["customer"]} for h in d.get("history", []) if h.get("customer")][-12:]}


async def _shown(leads):
    """Homes our staff picked for this customer."""
    return [p for p in await db.lead_activities.distinct("property_id", {"lead_id": {"$in": [x["id"] for x in leads]}, "kind": "shared_listing"}) if p]


@router.get("/overview")
async def overview(user=Depends(buyer_user)):
    c, leads, deals = await buyer_records(user["customer_id"])
    lead_ids = [x["id"] for x in leads]
    picked, visits, requests = await asyncio.gather(
        _shown(leads),
        db.site_visits.find({"lead_id": {"$in": lead_ids}}, {"_id": 0, "id": 1, "property_id": 1, "property_title": 1, "property_code": 1, "scheduled_at": 1,
                                                             "status": 1}).sort("scheduled_at", -1).to_list(100),
        db.tickets.count_documents({"customer_id": user["customer_id"], "status": {"$in": OPEN_REQUESTS}}))
    homes, people = await asyncio.gather(_homes({*picked, *(d["property_id"] for d in deals)}), _agents([d.get("assigned_to") for d in deals] + [x.get("assigned_to") for x in leads]))
    return {"customer": c, "deals": [{**_deal(d), "property": homes.get(d["property_id"]), "agent": people.get(d.get("assigned_to"))} for d in deals], "visits": visits,
            "shortlist": [homes[i] for i in picked if i in homes and homes[i]["available"]],
            "requirements": [{k: x.get(k) for k in ("code", "interest", "stage", "budget_min", "budget_max", "preferred_locations", "requirements", "created_at")} for x in leads],
            "agent": next((people[x["assigned_to"]] for x in leads if x.get("assigned_to") in people), None), "open_requests": requests}


class VisitIn(BaseModel):
    property_id: str
    date: str = Field(pattern=DATE)
    slot: Literal["morning", "afternoon", "evening"] = "morning"
    note: Optional[str] = Field(None, max_length=500)


@router.post("/visits")
async def ask_visit(body: VisitIn, user=Depends(buyer_user)):
    """Asks for a visit to one of the homes shown to this customer. Staff confirm the time."""
    c, leads, deals = await buyer_records(user["customer_id"])
    homes = await _homes([body.property_id])
    if body.property_id not in {*await _shown(leads), *(d["property_id"] for d in deals)} and not (homes.get(body.property_id) or {}).get("live"):
        raise HTTPException(404, "Property not found")
    when = f"{body.date}T{SLOTS[body.slot]}"
    if when < ist_now_str():
        raise HTTPException(422, "That time has passed. Please choose another time or day.")
    p = await db.properties.find_one({"id": body.property_id}, {"_id": 0, "id": 1, "title": 1, "code": 1, "assigned_agent": 1, "branch_id": 1})
    lead = next((x for x in leads if x["stage"] not in ("won", "lost")), None)
    if not lead:
        lead, _ = await create_lead({"name": c["name"], "phone": c["phone"], "email": c.get("email"), "source": "existing_customer", "property_id": p["id"],
                                     "branch_id": p.get("branch_id"), "assigned_to": p.get("assigned_agent")}, None, "Asked for a visit in the customer portal")
    same = {"lead_id": lead["id"], "property_id": p["id"], "status": {"$in": ["requested", "scheduled"]}}
    if await db.site_visits.find_one(same, {"_id": 0, "id": 1}):
        raise HTTPException(409, "A visit to this home is already planned or asked for")
    v = {"id": new_id(), "lead_id": lead["id"], "lead_name": c["name"], "lead_phone": c.get("phone"), "customer_id": c["id"], "property_id": p["id"],
         "property_title": p["title"], "property_code": p["code"], "scheduled_at": when, "preferred_slot": body.slot, "status": "requested", "notes": body.note,
         "agent_id": lead.get("assigned_to") or p.get("assigned_agent"), "source": "portal", "branch_id": lead.get("branch_id") or p.get("branch_id"), "created_at": now_iso()}
    await db.site_visits.insert_one(dict(v))
    await add_activity(lead["id"], "site_visit", f"Visit to {p['code']} asked for in the customer portal: {say_time(when)}")
    title, text, link = f"Visit request: {c['name']}", f"{p['title']} · {say_time(when)}", f"/erp/leads/{lead['id']}"
    if v["agent_id"]:
        await notify([v["agent_id"]], title, text, link, dedupe=f"vreq:{v['id']}")
    else:
        await notify_roles(["branch_manager", "director"], title, text, link, dedupe=f"vreq:{v['id']}", branch_id=v["branch_id"])
    return {k: v[k] for k in ("id", "property_id", "property_title", "property_code", "scheduled_at", "status")}
