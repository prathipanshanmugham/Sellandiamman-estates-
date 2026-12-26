"""Site visits."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import branch_filter, get_scoped, is_scoped, require
from app.core.clock import ist_now_str, now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify
from app.core.paging import Page, find_page, paging
from app.core.text import given
from app.domain.leads import LEAD_STAGES
from app.services.leads import add_activity, set_stage

router = APIRouter()
WHEN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$"


class VisitIn(BaseModel):
    property_id: str
    scheduled_at: str = Field(pattern=WHEN)
    notes: Optional[str] = Field(None, max_length=1000)


class VisitPatch(BaseModel):
    status: Literal["requested", "scheduled", "completed", "cancelled", "no_show"]
    feedback: Optional[str] = Field(None, max_length=2000)
    scheduled_at: Optional[str] = Field(None, pattern=WHEN)


@router.post("/leads/{lid}/site-visits")
async def schedule_visit(lid: str, body: VisitIn, user=Depends(require("leads", "w"))):
    lead = await get_scoped("leads", "leads", user, lid)
    prop = await db.properties.find_one({"id": body.property_id, "deleted": {"$ne": True}, **branch_filter(user)}, {"_id": 0, "id": 1, "title": 1, "code": 1})
    if not prop:
        raise HTTPException(404, "Property not found")
    if body.scheduled_at < ist_now_str():
        raise HTTPException(422, "Choose a time from now on")
    v = {"id": new_id(), "lead_id": lid, "lead_name": lead["name"], "lead_phone": lead.get("phone"), "customer_id": lead.get("customer_id"),
         "property_id": prop["id"], "property_title": prop["title"], "property_code": prop["code"], "scheduled_at": body.scheduled_at,
         "status": "scheduled", "notes": body.notes, "agent_id": lead.get("assigned_to") or user["id"],
         "branch_id": lead.get("branch_id"), "created_at": now_iso()}
    await db.site_visits.insert_one(dict(v))
    await db.leads.update_one({"id": lid}, {"$addToSet": {"property_ids": prop["id"]}})
    if LEAD_STAGES.index(lead["stage"]) < LEAD_STAGES.index("site_visit"):
        await set_stage(lead, "site_visit", user)
    await add_activity(lid, "site_visit", f"Site visit scheduled at {prop['code']} for {body.scheduled_at.replace('T', ' ')}", user)
    if v["agent_id"] != user["id"]:
        await notify([v["agent_id"]], f"Site visit: {lead['name']}", f"{prop['title']} at {body.scheduled_at.replace('T', ' ')}",
                     f"/erp/leads/{lid}", dedupe=f"visit:{v['id']}")
    return v


@router.get("/site-visits")
async def list_visits(status: Optional[str] = None, frm: Optional[str] = None, to: Optional[str] = None, property_id: Optional[str] = None,
                      page: Page = Depends(paging), user=Depends(require("leads", "r"))):
    """status: upcoming, waiting (asked for, not yet confirmed), overdue (time passed, no result), or one exact status."""
    f = {**branch_filter(user), **given(property_id=property_id)}
    if is_scoped(user, "leads"):
        f["agent_id"] = user["id"]
    if status:
        f.update({"upcoming": {"status": "scheduled", "scheduled_at": {"$gte": ist_now_str()}}, "waiting": {"status": "requested"},
                  "overdue": {"status": "scheduled", "scheduled_at": {"$lt": ist_now_str()}}}.get(status, {"status": status}))
    if frm or to:
        f["scheduled_at"] = {**({"$gte": frm} if frm else {}), **({"$lte": f"{to}T23:59"} if to else {})}
    return await find_page("site_visits", f, page, None, (("scheduled_at", 1 if status in ("upcoming", "waiting") else -1),))


@router.patch("/site-visits/{vid}")
async def update_visit(vid: str, body: VisitPatch, user=Depends(require("leads", "w"))):
    v = await db.site_visits.find_one({"id": vid}, {"_id": 0})
    if not v:
        raise HTTPException(404, "Visit not found")
    lead = await get_scoped("leads", "leads", user, v["lead_id"])
    upd = {"status": body.status, "updated_at": now_iso(), **({"feedback": body.feedback} if body.feedback is not None else {})}
    if body.status == "scheduled":
        when = body.scheduled_at or v.get("scheduled_at")
        if not when:
            raise HTTPException(422, "Choose a date and time for the visit")
        upd.update({"scheduled_at": when, "agent_id": v.get("agent_id") or lead.get("assigned_to") or user["id"], "reminded": False})
        if upd["agent_id"] != user["id"]:
            await notify([upd["agent_id"]], f"Site visit confirmed: {v['lead_name']}", f"{v['property_title']} at {when.replace('T', ' ')}",
                         f"/erp/leads/{v['lead_id']}", dedupe=f"visit:{vid}:{when}")
        if LEAD_STAGES.index(lead["stage"]) < LEAD_STAGES.index("site_visit"):
            await set_stage(lead, "site_visit", user)
    await db.site_visits.update_one({"id": vid}, {"$set": upd})
    note = f"Visit {body.status.replace('_', ' ')}" + (f" for {upd['scheduled_at'].replace('T', ' ')}" if body.status == "scheduled" else "")
    await add_activity(v["lead_id"], "site_visit", f"{note}: {body.feedback or ''}".strip(": "), user)
    return {**v, **upd}
