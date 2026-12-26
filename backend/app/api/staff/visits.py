"""Site visits."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import branch_filter, get_scoped, is_scoped, require
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify
from app.domain.leads import LEAD_STAGES
from app.services.leads import add_activity

router = APIRouter()


class VisitIn(BaseModel):
    property_id: str
    scheduled_at: str
    notes: Optional[str] = None


class VisitPatch(BaseModel):
    status: str = Field(pattern=r"^(requested|scheduled|completed|cancelled|no_show)$")
    feedback: Optional[str] = None
    scheduled_at: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")


@router.post("/leads/{lid}/site-visits")
async def schedule_visit(lid: str, body: VisitIn, user=Depends(require("leads", "w"))):
    lead = await get_scoped("leads", "leads", user, lid)
    prop = await db.properties.find_one({"id": body.property_id, "deleted": {"$ne": True}}, {"_id": 0, "id": 1, "title": 1, "code": 1})
    if not prop:
        raise HTTPException(404, "Property not found")
    v = {"id": new_id(), "lead_id": lid, "lead_name": lead["name"], "property_id": prop["id"],
         "property_title": prop["title"], "property_code": prop["code"], "scheduled_at": body.scheduled_at,
         "status": "scheduled", "notes": body.notes, "agent_id": lead.get("assigned_to") or user["id"],
         "branch_id": lead.get("branch_id"), "created_at": now_iso()}
    await db.site_visits.insert_one(dict(v))
    stages = LEAD_STAGES
    if stages.index(lead["stage"]) < stages.index("site_visit"):
        await db.leads.update_one({"id": lid}, {"$set": {"stage": "site_visit", "updated_at": now_iso()}})
        await add_activity(lid, "stage_change", f"Stage: {lead['stage']} → site_visit", user)
    await add_activity(lid, "site_visit", f"Site visit scheduled at {prop['code']} for {body.scheduled_at}", user)
    await notify([v["agent_id"]], f"Site visit: {lead['name']}", f"{prop['title']} at {body.scheduled_at}",
                 f"/erp/leads/{lid}", dedupe=f"visit:{v['id']}")
    return v


@router.get("/site-visits")
async def list_visits(user=Depends(require("leads", "r"))):
    f = {"agent_id": user["id"]} if is_scoped(user, "leads") else {}
    f.update(branch_filter(user))
    return await db.site_visits.find(f, {"_id": 0}).sort("scheduled_at", -1).to_list(500)


@router.patch("/site-visits/{vid}")
async def update_visit(vid: str, body: VisitPatch, user=Depends(require("leads", "w"))):
    v = await db.site_visits.find_one({"id": vid}, {"_id": 0})
    if not v:
        raise HTTPException(404, "Visit not found")
    lead = await get_scoped("leads", "leads", user, v["lead_id"])
    upd = {"status": body.status, "feedback": body.feedback, "updated_at": now_iso()}
    if body.status == "scheduled":
        when = body.scheduled_at or v.get("scheduled_at")
        if not when:
            raise HTTPException(422, "Choose a date and time for the visit")
        upd["scheduled_at"] = when
        upd["agent_id"] = v.get("agent_id") or lead.get("assigned_to") or user["id"]
        await notify([upd["agent_id"]], f"Site visit confirmed: {v['lead_name']}", f"{v['property_title']} at {when}",
                     f"/erp/leads/{v['lead_id']}", dedupe=f"visit:{vid}:{when}")
    await db.site_visits.update_one({"id": vid}, {"$set": upd})
    note = f"Visit {body.status}" + (f" for {upd.get('scheduled_at')}" if body.status == "scheduled" else "")
    await add_activity(v["lead_id"], "site_visit", f"{note}: {body.feedback or ''}".strip(": "), user)
    return {**v, **upd}
