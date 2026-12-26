"""Enquiries."""
import csv
import io
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.access import can, check_branch, get_scoped, home_branch, is_scoped, require, scope
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.core.text import normalize_phone
from app.domain.commission import default_checklist
from app.domain.leads import CUSTOMER_TYPES, LEAD_STAGES, SOURCES, match_query, match_score
from app.services.leads import add_activity, anonymise_lead_record, branch_from_text, create_lead, ist_now_str

router = APIRouter()


class LeadIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    phone: str
    email: Optional[str] = Field(None, max_length=120)
    organization: Optional[str] = Field(None, max_length=120)
    customer_type: str = "buyer"
    source: str = "phone"
    interest: str = "buy"
    budget_min: Optional[float] = Field(None, ge=0)
    budget_max: Optional[float] = Field(None, ge=0)
    preferred_locations: Optional[str] = None
    requirements: Optional[str] = Field(None, max_length=3000)
    property_id: Optional[str] = None
    assigned_to: Optional[str] = None
    branch_id: Optional[str] = None
    next_follow_up: Optional[str] = None
    marketing_consent: bool = False
    preferred_contact: str = "phone"
    campaign_id: Optional[str] = None
    force: bool = False


class LeadPatch(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    organization: Optional[str] = None
    customer_type: Optional[str] = None
    interest: Optional[str] = None
    budget_min: Optional[float] = None
    budget_max: Optional[float] = None
    preferred_locations: Optional[str] = None
    requirements: Optional[str] = None
    property_id: Optional[str] = None
    assigned_to: Optional[str] = None
    branch_id: Optional[str] = None
    next_follow_up: Optional[str] = None
    stage: Optional[str] = None
    lost_reason: Optional[str] = None
    preferred_contact: Optional[str] = None
    marketing_consent: Optional[bool] = None
    contacts: Optional[List[dict]] = None


class ActivityIn(BaseModel):
    kind: str = Field(pattern=r"^(call|whatsapp|email|meeting|note|sms)$")
    notes: str = Field(min_length=1, max_length=3000)
    outcome: Optional[str] = None
    next_follow_up: Optional[str] = None


class ConvertIn(BaseModel):
    property_id: str
    deal_type: str = Field(pattern=r"^(sale|rent|lease)$")


def _validate(data):
    if data.get("customer_type") and data["customer_type"] not in CUSTOMER_TYPES:
        raise HTTPException(422, "Invalid customer type")
    if data.get("source") and data["source"] not in SOURCES:
        raise HTTPException(422, "Invalid lead source")


@router.get("/leads")
async def list_leads(stage: Optional[str] = None, source: Optional[str] = None, assigned_to: Optional[str] = None,
                     q: Optional[str] = None, overdue: bool = False, user=Depends(require("leads", "r"))):
    f = {"deleted": {"$ne": True}, **scope(user, "leads")}
    if stage:
        f["stage"] = stage
    if source:
        f["source"] = source
    if assigned_to and not is_scoped(user, "leads"):
        f["assigned_to"] = None if assigned_to == "unassigned" else assigned_to
    if overdue:
        f["next_follow_up"] = {"$lt": ist_now_str(), "$ne": None}
        f["stage"] = {"$nin": ["won", "lost"]}
    if q:
        rx = {"$regex": re.escape(q[:60]), "$options": "i"}
        f["$or"] = [{"name": rx}, {"phone": rx}, {"code": rx}, {"email": rx}]
    rows = await db.leads.find(f, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return rows


@router.post("/leads")
async def new_lead(body: LeadIn, user=Depends(require("leads", "w"))):
    data = body.model_dump()
    _validate(data)
    data["phone"] = normalize_phone(data["phone"])
    if is_scoped(user, "leads"):
        data["assigned_to"] = user["id"]
    if data.get("branch_id"):
        check_branch(user, data["branch_id"])
    else:
        data["branch_id"] = home_branch(user) or await branch_from_text(data.get("preferred_locations"))
    existing = await db.leads.find_one({"phone": data["phone"], "stage": {"$nin": ["won", "lost"]},
                                        "deleted": {"$ne": True}}, {"_id": 0, "id": 1, "code": 1, "name": 1})
    if existing and not body.force:
        raise HTTPException(409, f"Possible duplicate: open lead {existing['code']} ({existing['name']}) has this phone")
    lead, _ = await create_lead({**data, "force": True}, user)
    await audit(user, "lead_created", "leads", lead["id"])
    return lead


@router.get("/leads/export.csv")
async def export_leads(user=Depends(require("leads", "e"))):
    rows = await db.leads.find({"deleted": {"$ne": True}, **scope(user, "leads")}, {"_id": 0}).to_list(10000)
    cols = ["code", "name", "phone", "email", "customer_type", "source", "interest", "stage", "assigned_to",
            "next_follow_up", "created_at"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    await audit(user, "export", "leads", None, {"count": len(rows)})
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=leads.csv"})


@router.post("/leads/import")
async def import_leads(file: UploadFile = File(...), user=Depends(require("leads", "e"))):
    if not can(user, "leads", "w"):
        raise HTTPException(403, "You do not have permission for this action")
    raw = (await file.read())[:2_000_000].decode("utf-8-sig", errors="ignore")
    created, skipped, errors = 0, 0, []
    for i, row in enumerate(csv.DictReader(io.StringIO(raw)), start=2):
        try:
            if not row.get("name") or not row.get("phone"):
                raise ValueError("name and phone are required")
            phone = normalize_phone(row["phone"])
            data = {"name": row["name"].strip()[:100], "phone": phone, "email": row.get("email"),
                    "source": row.get("source") if row.get("source") in SOURCES else "campaign",
                    "interest": row.get("interest") or "buy", "customer_type": "buyer",
                    "requirements": row.get("requirements"),
                    "assigned_to": user["id"] if is_scoped(user, "leads") else None}
            _, dup = await create_lead(data, user, "Imported from CSV")
            skipped += dup
            created += not dup
        except (ValueError, HTTPException) as e:
            errors.append(f"Row {i}: {getattr(e, 'detail', str(e))}")
    await audit(user, "import", "leads", None, {"created": created, "duplicates": skipped})
    return {"created": created, "duplicates": skipped, "errors": errors[:50]}


@router.get("/leads/{lid}")
async def get_lead(lid: str, user=Depends(require("leads", "r"))):
    lead = await get_scoped("leads", "leads", user, lid)
    acts = await db.lead_activities.find({"lead_id": lid}, {"_id": 0}).sort("created_at", -1).to_list(500)
    visits = await db.site_visits.find({"lead_id": lid}, {"_id": 0}).sort("scheduled_at", -1).to_list(100)
    deals = await db.deals.find({"lead_id": lid}, {"_id": 0, "id": 1, "code": 1, "stage": 1, "title": 1}).to_list(20)
    return {**lead, "activities": acts, "site_visits": visits, "deals": deals}


@router.patch("/leads/{lid}")
async def patch_lead(lid: str, body: LeadPatch, user=Depends(require("leads", "w"))):
    lead = await get_scoped("leads", "leads", user, lid)
    upd = body.model_dump(exclude_unset=True)
    _validate(upd)
    if "assigned_to" in upd and is_scoped(user, "leads"):
        raise HTTPException(403, "Only managers can reassign leads")
    if upd.get("branch_id"):
        check_branch(user, upd["branch_id"])
    if "stage" in upd:
        if upd["stage"] not in LEAD_STAGES:
            raise HTTPException(422, "Invalid stage")
        if upd["stage"] == "lost" and not (upd.get("lost_reason") or lead.get("lost_reason")):
            raise HTTPException(422, "A lost reason is required")
        if upd["stage"] == "won" and not await db.deals.find_one({"lead_id": lid, "stage": "won"}):
            raise HTTPException(422, "Close a deal for this lead to mark it won")
    if "marketing_consent" in upd:
        upd["consent"] = {"marketing": upd.pop("marketing_consent"), "recorded_at": now_iso()}
    upd["updated_at"] = now_iso()
    await db.leads.update_one({"id": lid}, {"$set": upd})
    if "stage" in upd and upd["stage"] != lead["stage"]:
        await add_activity(lid, "stage_change", f"Stage: {lead['stage']} → {upd['stage']}", user)
    if upd.get("assigned_to") and upd["assigned_to"] != lead.get("assigned_to"):
        await add_activity(lid, "assigned", "Lead reassigned", user)
        await notify([upd["assigned_to"]], f"Lead assigned to you: {lead['name']}", "", f"/erp/leads/{lid}",
                     dedupe=f"assign:{lid}:{upd['assigned_to']}")
    await audit(user, "lead_updated", "leads", lid, {k: v for k, v in upd.items() if k != "updated_at"})
    return {**lead, **upd}


@router.post("/leads/{lid}/activities")
async def add_lead_activity(lid: str, body: ActivityIn, user=Depends(require("leads", "w"))):
    lead = await get_scoped("leads", "leads", user, lid)
    await add_activity(lid, body.kind, body.notes, user, {"outcome": body.outcome})
    upd = {"updated_at": now_iso(), "last_contacted_at": now_iso(), "next_follow_up": body.next_follow_up}
    if lead["stage"] == "new" and body.kind in ("call", "whatsapp", "email", "meeting", "sms"):
        upd["stage"] = "contacted"
        await add_activity(lid, "stage_change", "Stage: new → contacted", user)
    await db.leads.update_one({"id": lid}, {"$set": upd})
    return {"ok": True}


@router.get("/leads/{lid}/matches")
async def lead_matches(lid: str, user=Depends(require("leads", "r"))):
    """Listings that fit a lead's interest, budget and preferred locations, best first."""
    lead = await get_scoped("leads", "leads", user, lid)
    if not can(user, "properties", "r"):
        raise HTTPException(403, "You do not have permission for this action")
    props = await db.properties.find({**match_query(lead), **scope(user, "properties")},
                                     {"_id": 0, "id": 1, "code": 1, "listing_id": 1, "title": 1, "locality": 1,
                                      "city": 1, "pincode": 1, "price": 1, "price_unit": 1, "price_on_request": 1,
                                      "bedrooms": 1, "category": 1, "transaction": 1, "status": 1, "images": 1,
                                      "built_area": 1, "plot_area": 1, "area_unit": 1}).to_list(500)
    out = []
    for p in props:
        s, why = match_score(lead, p)
        out.append({**p, "score": s, "reasons": why})
    out.sort(key=lambda x: (-x["score"], x.get("price") or 0))
    shared = {a.get("property_id") for a in await db.lead_activities.find(
        {"lead_id": lid, "kind": "shared_listing"}, {"_id": 0, "property_id": 1}).to_list(500)}
    for p in out:
        p["shared"] = p["id"] in shared
    return out[:20]


@router.post("/leads/{lid}/share-listings")
async def share_listings(lid: str, body: dict, user=Depends(require("leads", "w"))):
    """Records which listings were sent to the customer (the message itself is sent from the user's WhatsApp)."""
    lead = await get_scoped("leads", "leads", user, lid)
    ids = [str(x) for x in (body.get("property_ids") or [])][:20]
    props = await db.properties.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "code": 1, "listing_id": 1}).to_list(20)
    for p in props:
        await add_activity(lid, "shared_listing", f"Shared listing {p.get('listing_id') or p['code']}", user,
                           {"property_id": p["id"]})
    if props and lead["stage"] in ("new", "contacted", "qualified", "requirements"):
        await db.leads.update_one({"id": lid}, {"$set": {"stage": "matched", "updated_at": now_iso()}})
        await add_activity(lid, "stage_change", f"Stage: {lead['stage']} → matched", user)
    return {"shared": len(props)}


@router.post("/leads/{lid}/anonymise")
async def anonymise_lead(lid: str, body: dict, user=Depends(require("leads", "a"))):
    """Data-protection request: removes the person's identity from the lead and its history, keeps the numbers."""
    lead = await get_scoped("leads", "leads", user, lid)
    if not body.get("confirm"):
        raise HTTPException(422, "Confirm that the customer asked for their data to be removed")
    await anonymise_lead_record(lead, user, body.get("reason"))
    return {"ok": True}


@router.post("/leads/{lid}/convert")
async def convert_lead(lid: str, body: ConvertIn, user=Depends(require("deals", "w"))):
    lead = await get_scoped("leads", "leads", user, lid)
    prop = await db.properties.find_one({"id": body.property_id, "deleted": {"$ne": True}, **scope(user, "properties")}, {"_id": 0})
    if not prop:
        raise HTTPException(404, "Property not found")
    owner = await db.owners.find_one({"id": prop.get("owner_id")}, {"_id": 0, "name": 1}) or {}
    deal = {"id": new_id(), "code": await next_code("deal", "SE-D-"), "title": f"{lead['name']} – {prop['title']}",
            "deal_type": body.deal_type, "lead_id": lid, "property_id": prop["id"], "property_title": prop["title"],
            "buyer_name": lead["name"], "buyer_phone": lead["phone"], "seller_name": owner.get("name"),
            "stage": "negotiation", "assigned_to": lead.get("assigned_to") or user["id"],
            "branch_id": lead.get("branch_id") or prop.get("branch_id"), "offers": [], "agreed_value": None,
            "commission": None, "expected_commission": 0, "checklist": default_checklist(body.deal_type),
            "history": [{"at": now_iso(), "by": user["name"], "event": "Deal created from lead"}],
            "created_at": now_iso(), "deleted": False}
    await db.deals.insert_one(dict(deal))
    await db.leads.update_one({"id": lid}, {"$set": {"stage": "negotiation", "updated_at": now_iso()}})
    await add_activity(lid, "stage_change", f"Converted to deal {deal['code']}", user)
    await audit(user, "deal_created", "deals", deal["id"])
    return deal
