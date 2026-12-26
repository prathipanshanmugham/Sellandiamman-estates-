"""Enquiries."""
import asyncio
import csv
import io
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.access import branch_filter, can, check_branch, get_scoped, home_branch, is_scoped, require, scope
from app.core.audit import audit
from app.core.clock import ist_day, ist_now_str, now_iso
from app.core.db import db
from app.core.errors import AlreadyThere
from app.core.notify import notify
from app.core.paging import Page, find_page, paging
from app.core.text import DATE_OR_MOMENT, FOR_EXCEL, csv_cell, csv_rows, given, normalize_phone, one_of, search
from app.domain.leads import CLOSED, CUSTOMER_TYPES, INTERESTS, LEAD_STAGES, OPEN_STAGES, SOURCES, match_query, match_score
from app.services.deals import OPEN as OPEN_DEALS
from app.services.deals import create_deal
from app.services.leads import add_activity, anonymise_lead_record, branch_from_text, create_lead, set_stage
from app.services.people import check_assignee, check_our_branch, names_of, there

router = APIRouter()

CustomerType = Literal["buyer", "seller", "tenant", "landlord", "guest", "investor", "business"]
Source = Literal["website", "whatsapp", "phone", "referral", "walk_in", "portal", "social", "broker", "existing_customer", "campaign"]
Interest = Literal["buy", "rent", "lease", "short_stay", "sell", "management", "commercial", "other"]
LIST_FIELDS = {"contacts": 0, "utm_source": 0, "consent": 0}
BOARD_FIELDS = {"_id": 0, **dict.fromkeys(("id", "code", "name", "phone", "stage", "interest", "budget_max", "preferred_locations", "next_follow_up", "assigned_to",
                                           "source", "last_enquiry_at"), 1)}


class LeadPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    phone: Optional[str] = Field(None, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    organization: Optional[str] = Field(None, max_length=120)
    customer_type: Optional[CustomerType] = None
    interest: Optional[Interest] = None
    budget_min: Optional[float] = Field(None, ge=0)
    budget_max: Optional[float] = Field(None, ge=0)
    preferred_locations: Optional[str] = Field(None, max_length=300)
    requirements: Optional[str] = Field(None, max_length=3000)
    property_id: Optional[str] = None
    assigned_to: Optional[str] = None
    branch_id: Optional[str] = None
    next_follow_up: Optional[str] = Field(None, pattern=DATE_OR_MOMENT)
    preferred_contact: Optional[Literal["phone", "whatsapp", "email"]] = None
    marketing_consent: Optional[bool] = None
    contacts: Optional[List[dict]] = Field(None, max_length=20)
    stage: Optional[str] = Field(None, pattern=one_of(*LEAD_STAGES))
    lost_reason: Optional[str] = Field(None, max_length=300)


class LeadIn(LeadPatch):
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(max_length=20)
    source: Source = "phone"
    interest: Interest = "buy"
    preferred_contact: Literal["phone", "whatsapp", "email"] = "phone"
    marketing_consent: bool = False
    campaign_id: Optional[str] = None
    force: bool = False


class ActivityIn(BaseModel):
    kind: Literal["call", "whatsapp", "email", "meeting", "note", "sms"]
    notes: str = Field(min_length=1, max_length=3000)
    outcome: Optional[str] = Field(None, max_length=200)
    next_follow_up: Optional[str] = Field(None, pattern=DATE_OR_MOMENT)
    clear_follow_up: bool = False


class ConvertIn(BaseModel):
    property_id: str
    deal_type: Literal["sale", "rent", "lease"]


def _filter(user, stage=None, source=None, assigned_to=None, interest=None, q=None, overdue=False):
    """stage can be one stage, "open", "all" or several separated by commas."""
    f = {"deleted": {"$ne": True}, **scope(user, "leads"), **given(source=source, interest=interest)}
    if stage and stage != "all":
        f["stage"] = {"$in": OPEN_STAGES if stage == "open" else stage.split(",")}
    if assigned_to and not is_scoped(user, "leads"):
        f["assigned_to"] = None if assigned_to == "unassigned" else assigned_to
    if overdue:
        f["next_follow_up"] = {"$lt": ist_now_str(), "$ne": None}
        if not stage:
            f["stage"] = {"$in": OPEN_STAGES}
    f = search(f, q, "name", "phone", "code", "email", "organization", "preferred_locations")
    return f


async def _named(rows):
    names = await names_of(r.get("assigned_to") for r in rows)
    return [{**r, "assigned_name": names.get(r.get("assigned_to"))} for r in rows]


@router.get("/leads")
async def list_leads(stage: Optional[str] = None, source: Optional[str] = None, assigned_to: Optional[str] = None, interest: Optional[str] = None,
                     q: Optional[str] = None, overdue: bool = False, sort: str = "recent", page: Page = Depends(paging), user=Depends(require("leads", "r"))):
    order = {"follow_up": [("next_follow_up", 1)], "name": [("name", 1)]}.get(sort, [("last_enquiry_at", -1), ("created_at", -1)])
    out = await find_page("leads", _filter(user, stage, source, assigned_to, interest, q, overdue), page, LIST_FIELDS, order)
    mine = _filter(user)
    groups, late, unassigned = await asyncio.gather(
        db.leads.aggregate([{"$match": _filter(user, None, source, assigned_to, interest, q)}, {"$group": {"_id": "$stage", "n": {"$sum": 1}}}]).to_list(20),
        db.leads.count_documents(_filter(user, overdue=True)), db.leads.count_documents({**mine, "assigned_to": None, "stage": {"$in": OPEN_STAGES}}))
    n = {g["_id"]: g["n"] for g in groups}
    return {**out, "items": await _named(out["items"]), "counts": {s: n.get(s, 0) for s in LEAD_STAGES}, "overdue": late, "unassigned": unassigned}


@router.get("/leads/board")
async def board(source: Optional[str] = None, assigned_to: Optional[str] = None, interest: Optional[str] = None, q: Optional[str] = None,
                user=Depends(require("leads", "r"))):
    """The newest enquiries of each open stage, for the board."""
    async def column(stage):
        f = _filter(user, stage, source, assigned_to, interest, q)
        total, rows = await asyncio.gather(db.leads.count_documents(f), db.leads.find(f, BOARD_FIELDS).sort("last_enquiry_at", -1).limit(30).to_list(30))
        return {"stage": stage, "total": total, "items": await _named(rows)}
    return await asyncio.gather(*(column(s) for s in OPEN_STAGES))


@router.post("/leads")
async def new_lead(body: LeadIn, user=Depends(require("leads", "w"))):
    data = body.model_dump()
    data["phone"] = normalize_phone(data["phone"])
    if is_scoped(user, "leads"):
        data["assigned_to"] = user["id"]
    else:
        await check_assignee(data.get("assigned_to"), "leads", "enquiries")
    if data.get("branch_id"):
        await check_our_branch(user, data["branch_id"])
    else:
        data["branch_id"] = home_branch(user) or await branch_from_text(data.get("preferred_locations"))
    existing = await db.leads.find_one({"phone": data["phone"], "stage": {"$nin": CLOSED}, "deleted": {"$ne": True}}, {"_id": 0, "id": 1, "code": 1, "name": 1})
    if existing and not body.force:
        raise AlreadyThere(f"Possible duplicate: open lead {existing['code']} ({existing['name']}) has this phone", "lead", existing["id"])
    lead, _ = await create_lead({**data, "force": True}, user)
    await audit(user, "lead_created", "leads", lead["id"])
    return lead


@router.get("/leads/export.csv")
async def export_leads(stage: Optional[str] = None, source: Optional[str] = None, assigned_to: Optional[str] = None, interest: Optional[str] = None,
                       q: Optional[str] = None, overdue: bool = False, user=Depends(require("leads", "e"))):
    """The list as filtered on the screen."""
    rows = await db.leads.find(_filter(user, stage, source, assigned_to, interest, q, overdue), {"_id": 0}).sort("created_at", -1).to_list(50000)
    names = await names_of(r.get("assigned_to") for r in rows)
    branches = {b["id"]: b["name"] async for b in db.branches.find({}, {"_id": 0, "id": 1, "name": 1})}
    cols = ["code", "name", "phone", "email", "customer_type", "source", "interest", "budget_max", "preferred_locations", "stage", "lost_reason", "assigned_to",
            "branch", "next_follow_up", "created_on"]
    buf = io.StringIO(newline="")
    buf.write(FOR_EXCEL)
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        row = {**r, "phone": f" {r['phone']}" if r.get("phone") else "", "assigned_to": names.get(r.get("assigned_to")),
               "branch": branches.get(r.get("branch_id")), "created_on": ist_day(r["created_at"])}
        w.writerow({k: csv_cell(row.get(k)) for k in cols})
    await audit(user, "export", "leads", None, {"count": len(rows)})
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": "attachment; filename=leads.csv"})


@router.post("/leads/import")
async def import_leads(file: UploadFile = File(...), user=Depends(require("leads", "e"))):
    """Columns: name, phone (needed); email, source, interest, type, budget, locations, requirements, branch."""
    if not can(user, "leads", "w"):
        raise HTTPException(403, "You do not have permission for this action")
    branches = {b["name"].lower(): b["id"] async for b in db.branches.find({"active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1})}
    created, skipped, errors = 0, 0, []
    for i, row in csv_rows(await file.read(), ("name", "phone")):
        try:
            if not row.get("name") or not row.get("phone"):
                raise ValueError("Name and phone are needed")
            interest, kind = (row.get("interest") or "buy").lower(), (row.get("type") or row.get("customer_type") or "").lower()
            if interest not in INTERESTS:
                raise ValueError(f"unknown interest '{interest}'. Use {', '.join(INTERESTS)}")
            if kind and kind not in CUSTOMER_TYPES:
                raise ValueError(f"unknown type '{kind}'. Use {', '.join(CUSTOMER_TYPES)}")
            branch = branches.get((row.get("branch") or "").lower())
            if row.get("branch") and not branch:
                raise ValueError(f"unknown branch '{row['branch']}'")
            if branch:
                check_branch(user, branch)
            budget = row.get("budget") or row.get("budget_max")
            _, dup = await create_lead({
                "name": row["name"][:100], "phone": normalize_phone(row["phone"]), "email": row.get("email") or None,
                "source": row.get("source") if row.get("source") in SOURCES else "campaign", "interest": interest, "customer_type": kind or None,
                "budget_max": float(budget.replace(",", "")) if budget else None, "requirements": row.get("requirements") or None,
                "preferred_locations": row.get("locations") or row.get("preferred_locations") or None, "branch_id": branch or home_branch(user),
                "assigned_to": user["id"] if is_scoped(user, "leads") else None}, user, "Imported from CSV")
            skipped += dup
            created += not dup
        except (ValueError, HTTPException) as e:
            errors.append(f"Row {i}: {getattr(e, 'detail', None) or e}")
    await audit(user, "import", "leads", None, {"created": created, "duplicates": skipped})
    return {"created": created, "duplicates": skipped, "errors": errors[:50]}


# ---------------- One enquiry ----------------
@router.get("/leads/{lid}")
async def get_lead(lid: str, user=Depends(require("leads", "r"))):
    lead = await get_scoped("leads", "leads", user, lid)
    ids = list(dict.fromkeys([x for x in [lead.get("property_id"), *(lead.get("property_ids") or [])] if x]))
    acts, visits, deals, props = await asyncio.gather(
        db.lead_activities.find({"lead_id": lid}, {"_id": 0}).sort("created_at", -1).to_list(500),
        db.site_visits.find({"lead_id": lid}, {"_id": 0}).sort("scheduled_at", -1).to_list(100),
        db.deals.find({"lead_id": lid, "deleted": {"$ne": True}}, {"_id": 0, "id": 1, "code": 1, "stage": 1, "title": 1}).sort("created_at", -1).to_list(20),
        db.properties.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "code": 1, "title": 1, "listing_id": 1, "status": 1}).to_list(50))
    named = (await _named([lead]))[0]
    return {**named, "activities": acts, "site_visits": visits, "deals": deals, "properties": sorted(props, key=lambda p: ids.index(p["id"])),
            "open_deal": next((d["id"] for d in deals if d["stage"] in OPEN_DEALS), None)}


@router.patch("/leads/{lid}")
async def patch_lead(lid: str, body: LeadPatch, user=Depends(require("leads", "w"))):
    lead = await get_scoped("leads", "leads", user, lid)
    upd = body.model_dump(exclude_unset=True)
    stage, reason = upd.pop("stage", None), upd.pop("lost_reason", None)
    for k in ("name", "customer_type", "interest", "branch_id", "preferred_contact"):
        if k in upd and not upd[k]:
            del upd[k]
    if "assigned_to" in upd and upd["assigned_to"] != lead.get("assigned_to"):
        if is_scoped(user, "leads"):
            raise HTTPException(403, "Only a manager can give an enquiry to someone else")
        await check_assignee(upd["assigned_to"], "leads", "enquiries")
    if upd.get("branch_id") != lead.get("branch_id"):
        await check_our_branch(user, upd.get("branch_id"))
    if upd.get("property_id") and not await there("properties", [upd["property_id"]]):
        raise HTTPException(422, "Property not found")
    if "phone" in upd:
        upd["phone"] = normalize_phone(upd["phone"])
    if stage and stage != lead["stage"]:
        if stage not in LEAD_STAGES:
            raise HTTPException(422, "Choose a stage")
        if stage == "lost" and not (reason or "").strip():
            raise HTTPException(422, "Write why it was lost")
        if stage == "won" and not await db.deals.find_one({"lead_id": lid, "stage": "won"}, {"_id": 0, "id": 1}):
            raise HTTPException(422, "An enquiry is won when its deal is closed")
    if "marketing_consent" in upd:
        upd["consent"] = {"marketing": bool(upd.pop("marketing_consent")), "recorded_at": now_iso()}
    if upd:
        upd["updated_at"] = now_iso()
        await db.leads.update_one({"id": lid}, {"$set": upd})
    if stage:
        upd.update(await set_stage(lead, stage, user, reason))
    if upd.get("assigned_to") and upd["assigned_to"] != lead.get("assigned_to"):
        await add_activity(lid, "assigned", f"Given to {(await names_of([upd['assigned_to']])).get(upd['assigned_to'])}", user)
        await db.site_visits.update_many({"lead_id": lid, "status": {"$in": ["requested", "scheduled"]}}, {"$set": {"agent_id": upd["assigned_to"]}})
        await notify([upd["assigned_to"]], f"An enquiry for you: {lead['name']}", lead.get("requirements") or "", f"/erp/leads/{lid}",
                     dedupe=f"assign:{lid}:{upd['assigned_to']}")
    await audit(user, "lead_updated", "leads", lid, {k: v for k, v in upd.items() if k != "updated_at"})
    return (await _named([{**lead, **upd}]))[0]


@router.post("/leads/{lid}/activities")
async def add_lead_activity(lid: str, body: ActivityIn, user=Depends(require("leads", "w"))):
    """Logs a call, message or note. The follow-up date changes only when a new one is given (or it is cleared)."""
    lead = await get_scoped("leads", "leads", user, lid)
    await add_activity(lid, body.kind, body.notes, user, {"outcome": body.outcome})
    upd = {"updated_at": now_iso()}
    if body.kind != "note":
        upd["last_contacted_at"] = now_iso()
    if body.next_follow_up or body.clear_follow_up:
        upd["next_follow_up"] = body.next_follow_up
    await db.leads.update_one({"id": lid}, {"$set": upd})
    if lead["stage"] == "new" and body.kind != "note":
        await set_stage(lead, "contacted", user)
    return {"ok": True}


@router.get("/leads/{lid}/matches")
async def lead_matches(lid: str, user=Depends(require("leads", "r"))):
    """Listings of the person's branches that fit what the customer wants, best first (any agent's listing can be offered)."""
    lead = await get_scoped("leads", "leads", user, lid)
    if not can(user, "properties", "r"):
        raise HTTPException(403, "You do not have permission for this action")
    props = await db.properties.find({**match_query(lead), **branch_filter(user)}, {
        "_id": 0, "id": 1, "code": 1, "listing_id": 1, "title": 1, "locality": 1, "city": 1, "pincode": 1, "price": 1, "price_unit": 1, "price_on_request": 1,
        "compare_price": 1, "bedrooms": 1, "category": 1, "transaction": 1, "status": 1, "images": {"$slice": 1}, "built_area": 1, "plot_area": 1,
        "area_unit": 1}).to_list(2000)
    shared = set(await db.lead_activities.distinct("property_id", {"lead_id": lid, "kind": "shared_listing"}))
    out = []
    for p in props:
        score, why = match_score(lead, p)
        out.append({**p, "score": score, "reasons": why, "shared": p["id"] in shared, "live": p["status"] in ("published", "under_offer") and bool(p.get("listing_id"))})
    out.sort(key=lambda x: (-x["score"], x.get("compare_price") or 0))
    return out[:20]


class ShareIn(BaseModel):
    property_ids: List[str] = Field(max_length=20)


@router.post("/leads/{lid}/share-listings")
async def share_listings(lid: str, body: ShareIn, user=Depends(require("leads", "w"))):
    """Records which listings were sent to the customer (the message itself is sent from the user's WhatsApp)."""
    lead = await get_scoped("leads", "leads", user, lid)
    props = await db.properties.find({"id": {"$in": body.property_ids}, **branch_filter(user)}, {"_id": 0, "id": 1, "code": 1, "listing_id": 1, "title": 1}).to_list(20)
    for p in props:
        await add_activity(lid, "shared_listing", f"Sent them {p.get('listing_id') or p['code']}, {p['title']}", user, {"property_id": p["id"]})
    if props and lead["stage"] in ("new", "contacted", "qualified", "requirements"):
        await set_stage(lead, "matched", user)
    return {"shared": len(props)}


class AnonymiseIn(BaseModel):
    confirm: bool = False
    reason: Optional[str] = Field(None, max_length=300)


@router.post("/leads/{lid}/anonymise")
async def anonymise_lead(lid: str, body: AnonymiseIn, user=Depends(require("leads", "a"))):
    """Data-protection request: removes the person's identity from the lead and its history, keeps the numbers."""
    lead = await get_scoped("leads", "leads", user, lid)
    if not body.confirm:
        raise HTTPException(422, "Confirm that the customer asked for their data to be removed")
    await anonymise_lead_record(lead, user, body.reason)
    return {"ok": True}


@router.post("/leads/{lid}/convert")
async def convert_lead(lid: str, body: ConvertIn, user=Depends(require("deals", "w"))):
    lead = await get_scoped("leads", "leads", user, lid)
    prop = await db.properties.find_one({"id": body.property_id}, {"_id": 0, "title": 1}) or {}
    return await create_deal({"property_id": body.property_id, "deal_type": body.deal_type, "title": f"{lead['name']} – {prop.get('title', '')}",
                              "buyer_name": lead["name"], "buyer_phone": lead.get("phone"), "assigned_to": lead.get("assigned_to")}, user, lead)
