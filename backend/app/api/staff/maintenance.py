"""Work orders and vendors."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import check_branch, require, scope
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.core.text import normalize_phone
from app.services.ledger import post_ledger
from app.services.tickets import on_work_order_done

router = APIRouter()


class WorkOrderIn(BaseModel):
    property_id: str
    title: str = Field(min_length=3, max_length=200)
    description: Optional[str] = None
    category: str = "general"
    priority: str = Field("medium", pattern=r"^(low|medium|high|urgent)$")
    due_date: Optional[str] = None
    vendor_id: Optional[str] = None
    quote_amount: Optional[float] = Field(None, ge=0)
    charge_to: str = Field("owner", pattern=r"^(owner|company)$")
    reported_by: Optional[str] = None


class VendorIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str
    trade: str = Field(min_length=2, max_length=60)
    gstin: Optional[str] = None
    notes: Optional[str] = None


WO_FLOW = {"open": ["assigned", "cancelled"], "assigned": ["in_progress", "cancelled"],
           "in_progress": ["completed", "cancelled"], "completed": ["closed"], "closed": [], "cancelled": []}


@router.get("/work-orders")
async def list_wo(status: Optional[str] = None, user=Depends(require("maintenance", "r"))):
    f = {"status": status} if status else {}
    f.update(scope(user, "maintenance"))
    return await db.work_orders.find(f, {"_id": 0}).sort("created_at", -1).to_list(2000)


@router.post("/work-orders")
async def create_wo(body: WorkOrderIn, user=Depends(require("maintenance", "w"))):
    prop = await db.properties.find_one({"id": body.property_id}, {"_id": 0, "title": 1, "code": 1, "assigned_manager": 1,
                                                                   "branch_id": 1})
    if not prop:
        raise HTTPException(404, "Property not found")
    check_branch(user, prop.get("branch_id"))
    wo = {"id": new_id(), "code": await next_code("wo", "WO-", 5), **body.model_dump(), "property_title": prop["title"],
          "branch_id": prop.get("branch_id"),
          "status": "assigned" if body.vendor_id else "open", "actual_cost": None,
          "history": [{"at": now_iso(), "by": user["name"], "event": "Created"}], "created_by": user["id"],
          "created_at": now_iso()}
    await db.work_orders.insert_one(dict(wo))
    await notify([prop.get("assigned_manager")], f"Work order {wo['code']}: {body.title}", prop["title"],
                 "/erp/maintenance", dedupe=f"wo:{wo['id']}")
    return wo


@router.patch("/work-orders/{wid}")
async def update_wo(wid: str, body: dict, user=Depends(require("maintenance", "w"))):
    wo = await db.work_orders.find_one({"id": wid, **scope(user, "maintenance")}, {"_id": 0})
    if not wo:
        raise HTTPException(404, "Work order not found")
    upd = {k: body[k] for k in ("vendor_id", "quote_amount", "due_date", "priority", "charge_to") if k in body}
    st = body.get("status")
    if st and st != wo["status"]:
        if st not in WO_FLOW[wo["status"]]:
            raise HTTPException(422, f"Cannot move from {wo['status']} to {st}")
        upd["status"] = st
        if st == "completed":
            cost = body.get("actual_cost")
            if cost is None or float(cost) < 0:
                raise HTTPException(422, "Actual cost is required to complete")
            upd["actual_cost"] = float(cost)
            upd["completed_at"] = now_iso()
    ev = body.get("note") or (f"Status → {st}" if st else "Updated")
    await db.work_orders.update_one({"id": wid}, {"$set": upd, "$push": {"history": {"at": now_iso(), "by": user["name"],
                                                                                      "event": ev}}})
    if upd.get("status") == "completed" and upd["actual_cost"] > 0:
        await post_ledger("company", "out", upd["actual_cost"], "work_order", wid, f"Vendor paid {wo['code']}", user,
                          wo.get("vendor_id"), "expense:maintenance", wo.get("branch_id"))
    if upd.get("status") == "completed" and wo.get("ticket_id"):
        await on_work_order_done(wo, user)
    await audit(user, "work_order_updated", "maintenance", wid, upd)
    return {**wo, **upd}


@router.get("/vendors")
async def vendors(user=Depends(require("maintenance", "r"))):
    return await db.vendors.find({}, {"_id": 0}).sort("name", 1).to_list(1000)


@router.post("/vendors")
async def new_vendor(body: VendorIn, user=Depends(require("maintenance", "w"))):
    v = {"id": new_id(), **body.model_dump(), "phone": normalize_phone(body.phone), "created_at": now_iso()}
    await db.vendors.insert_one(dict(v))
    return v
