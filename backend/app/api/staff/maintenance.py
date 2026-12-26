"""Repair jobs (work orders) and vendors."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import require, scope
from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id
from app.core.paging import Page, find_page, paging
from app.core.text import DATE, contains, given, normalize_phone
from app.services.workorders import ACTIVE, DONE, change_work_order, create_work_order, work_order_or_404

router = APIRouter()
PRIORITY = r"^(low|medium|high|urgent)$"
PAYER = r"^(owner|company|tenant)$"


class WorkOrderIn(BaseModel):
    property_id: str
    title: str = Field(min_length=3, max_length=200)
    description: Optional[str] = Field(None, max_length=3000)
    category: str = Field("general", max_length=40)
    priority: str = Field("medium", pattern=PRIORITY)
    due_date: Optional[str] = Field(None, pattern=DATE)
    vendor_id: Optional[str] = None
    quote_amount: Optional[float] = Field(None, ge=0)
    charge_to: str = Field("owner", pattern=PAYER)
    reported_by: Optional[str] = Field(None, max_length=120)


class WorkOrderPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=3, max_length=200)
    description: Optional[str] = Field(None, max_length=3000)
    priority: Optional[str] = Field(None, pattern=PRIORITY)
    due_date: Optional[str] = Field(None, pattern=DATE)
    vendor_id: Optional[str] = None
    quote_amount: Optional[float] = Field(None, ge=0)
    charge_to: Optional[str] = Field(None, pattern=PAYER)
    status: Optional[str] = Field(None, pattern=r"^(open|assigned|in_progress|completed|closed|cancelled)$")
    actual_cost: Optional[float] = Field(None, ge=0)
    completed_on: Optional[str] = Field(None, pattern=DATE)
    note: Optional[str] = Field(None, max_length=1000)


class VendorIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str
    trade: str = Field(min_length=2, max_length=60)
    gstin: Optional[str] = Field(None, max_length=15)
    notes: Optional[str] = Field(None, max_length=1000)


class VendorPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    phone: Optional[str] = None
    trade: Optional[str] = Field(None, min_length=2, max_length=60)
    gstin: Optional[str] = Field(None, max_length=15)
    notes: Optional[str] = Field(None, max_length=1000)
    active: Optional[bool] = None


@router.get("/work-orders")
async def list_wo(status: Optional[str] = None, q: Optional[str] = None, property_id: Optional[str] = None, vendor_id: Optional[str] = None,
                  page: Page = Depends(paging), user=Depends(require("maintenance", "r"))):
    """status: active, late, done, or one exact status."""
    base = scope(user, "maintenance")
    late = {"status": {"$in": list(ACTIVE)}, "due_date": {"$lt": today_str(), "$ne": None}}
    groups = {"active": {"status": {"$in": list(ACTIVE)}}, "late": late, "done": {"status": {"$in": list(DONE)}}}
    f = {**base, **(groups.get(status) or ({"status": status} if status else {}))}
    f.update(given(property_id=property_id, vendor_id=vendor_id))
    if q:
        f["$or"] = [{k: contains(q)} for k in ("title", "code", "property_title", "vendor_name")]
    out = await find_page("work_orders", f, page, {"history": 0})
    counts = {k: await db.work_orders.count_documents({**base, **g}) for k, g in groups.items()}
    return {**out, "counts": counts}


@router.get("/work-orders/{wid}")
async def get_wo(wid: str, user=Depends(require("maintenance", "r"))):
    return await work_order_or_404(wid, user)


@router.post("/work-orders")
async def create_wo(body: WorkOrderIn, user=Depends(require("maintenance", "w"))):
    return await create_work_order(body.model_dump(), user)


@router.patch("/work-orders/{wid}")
async def update_wo(wid: str, body: WorkOrderPatch, user=Depends(require("maintenance", "w"))):
    return await change_work_order(await work_order_or_404(wid, user), body.model_dump(exclude_unset=True), user)


# ---------------- Vendors ----------------
@router.get("/vendors")
async def vendors(all: bool = False, user=Depends(require("maintenance", "r"))):
    """Vendors with the work they did for us; all=true also shows those switched off."""
    rows = await db.vendors.find({} if all else {"active": {"$ne": False}}, {"_id": 0}).sort("name", 1).to_list(2000)
    stats = {s["_id"]: s for s in await db.work_orders.aggregate([
        {"$match": {"vendor_id": {"$ne": None}}},
        {"$group": {"_id": "$vendor_id", "open": {"$sum": {"$cond": [{"$in": ["$status", list(ACTIVE)]}, 1, 0]}},
                    "done": {"$sum": {"$cond": [{"$in": ["$status", list(DONE)]}, 1, 0]}}, "paid": {"$sum": {"$ifNull": ["$actual_cost", 0]}}}}]).to_list(5000)}
    return [{**v, **{k: (stats.get(v["id"]) or {}).get(k, 0) for k in ("open", "done", "paid")}} for v in rows]


@router.post("/vendors")
async def new_vendor(body: VendorIn, user=Depends(require("maintenance", "w"))):
    phone = normalize_phone(body.phone)
    same = await db.vendors.find_one({"phone": phone}, {"_id": 0, "name": 1})
    if same:
        raise HTTPException(409, f"{same['name']} already has this mobile number")
    v = {"id": new_id(), **body.model_dump(), "phone": phone, "active": True, "created_at": now_iso()}
    await db.vendors.insert_one(dict(v))
    await audit(user, "vendor_added", "maintenance", v["id"], {"name": v["name"]})
    return v


@router.patch("/vendors/{vid}")
async def edit_vendor(vid: str, body: VendorPatch, user=Depends(require("maintenance", "w"))):
    v = await db.vendors.find_one({"id": vid}, {"_id": 0})
    if not v:
        raise HTTPException(404, "Vendor not found")
    upd = {k: x for k, x in body.model_dump(exclude_unset=True).items() if x is not None or k in ("gstin", "notes")}
    if "phone" in upd:
        upd["phone"] = normalize_phone(upd["phone"])
    await db.vendors.update_one({"id": vid}, {"$set": upd})
    if "name" in upd:
        await db.work_orders.update_many({"vendor_id": vid}, {"$set": {"vendor_name": upd["name"]}})
    await audit(user, "vendor_updated", "maintenance", vid, upd)
    return {**v, **upd}
