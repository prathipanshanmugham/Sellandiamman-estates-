"""Leases: rent, deposit, handover, ending."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from app.core.access import check_branch, require, scope
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.text import DATE, normalize_phone
from app.documents.receipts import rent_receipt_pdf_bytes
from app.domain.rent import build_schedule
from app.services.bills import lease_extras
from app.services.customers import link_customer
from app.services.ledger import post_ledger

router = APIRouter()


class LeaseIn(BaseModel):
    property_id: str
    tenant_name: str = Field(min_length=2, max_length=120)
    tenant_phone: str
    tenant_email: Optional[str] = None
    tenant_kind: str = Field("individual", pattern=r"^(individual|business)$")
    lease_type: str = Field("residential", pattern=r"^(residential|commercial|industrial)$")
    start_date: str = Field(pattern=DATE)
    end_date: str = Field(pattern=DATE)
    rent: float = Field(gt=0)
    due_day: int = Field(5, ge=1, le=28)
    deposit: float = Field(0, ge=0)
    escalation_pct: float = Field(0, ge=0, le=100)
    escalation_every_months: int = Field(12, ge=0, le=120)
    mgmt_fee_pct: float = Field(0, ge=0, le=100)
    manager_id: Optional[str] = None
    notes: Optional[str] = None


class RentIn(BaseModel):
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    amount: float = Field(gt=0)
    method: str = Field(pattern=r"^(cash|upi|bank_transfer|cheque)$")
    reference: Optional[str] = None
    date: str = Field(pattern=DATE)
    idempotency_key: str = Field(min_length=8, max_length=80)


class DepositIn(BaseModel):
    amount: float = Field(gt=0)
    direction: str = Field(pattern=r"^(in|out)$")
    reason: str = Field(min_length=3, max_length=300)
    idempotency_key: str = Field(min_length=8, max_length=80)


class HandoverIn(BaseModel):
    kind: str = Field(pattern=r"^(move_in|move_out|inspection)$")
    items: List[dict] = []
    meter_readings: Optional[str] = None
    notes: Optional[str] = None
    date: str = Field(pattern=DATE)


@router.get("/leases")
async def list_leases(status: Optional[str] = None, user=Depends(require("leases", "r"))):
    f = scope(user, "leases")
    if status:
        f["status"] = status
    rows = await db.leases.find(f, {"_id": 0}).sort("end_date", 1).to_list(2000)
    t = today_ist().isoformat()
    for r in rows:
        r["arrears"] = round(sum(s["amount"] - s["paid"] for s in r.get("schedule", []) if s["due_date"] < t), 2)
        r.pop("schedule", None)
    return rows


@router.post("/leases")
async def create_lease(body: LeaseIn, user=Depends(require("leases", "w"))):
    if body.end_date <= body.start_date:
        raise HTTPException(422, "End date must be after start date")
    prop = await db.properties.find_one({"id": body.property_id, "deleted": {"$ne": True}}, {"_id": 0})
    if not prop:
        raise HTTPException(404, "Property not found")
    check_branch(user, prop.get("branch_id"))
    clash = await db.leases.find_one({"property_id": body.property_id, "status": "active",
                                      "start_date": {"$lt": body.end_date}, "end_date": {"$gt": body.start_date}})
    if clash:
        raise HTTPException(409, f"Property already has an active lease {clash['code']} in this period")
    data = body.model_dump()
    data["tenant_phone"] = normalize_phone(data["tenant_phone"])
    if user["role"] == "property_manager":
        data["manager_id"] = user["id"]
    data["manager_id"] = data.get("manager_id") or prop.get("assigned_manager") or user["id"]
    lease = {"id": new_id(), "code": await next_code("lease", "SE-LS-"), **data, "owner_id": prop.get("owner_id"),
             "property_title": prop["title"], "property_code": prop["code"], "status": "active",
             "branch_id": prop.get("branch_id"),
             "deposit_held": 0.0, "handovers": [], "issues": [],
             "schedule": build_schedule(body.start_date, body.end_date, body.rent, body.due_day, body.escalation_pct,
                                        body.escalation_every_months),
             "created_at": now_iso()}
    await db.leases.insert_one(dict(lease))
    await db.properties.update_one({"id": prop["id"]}, {"$set": {"occupancy": "occupied", "service_type": "management"}})
    c = await link_customer("leases", lease["id"], {"name": body.tenant_name, "phone": data["tenant_phone"], "email": body.tenant_email,
                                                    "types": ["tenant"], "source": "lease", "branch_id": lease["branch_id"],
                                                    "kind": "business" if body.tenant_kind == "business" else "individual"}, user)
    lease["customer_id"] = c and c["id"]
    await audit(user, "lease_created", "leases", lease["id"])
    return lease


@router.get("/leases/{lid}")
async def get_lease(lid: str, user=Depends(require("leases", "r"))):
    lease = await db.leases.find_one({"id": lid, **scope(user, "leases")}, {"_id": 0})
    if not lease:
        raise HTTPException(404, "Record not found")
    lease["payments"] = await db.rent_payments.find({"lease_id": lid}, {"_id": 0}).sort("date", -1).to_list(500)
    t = today_ist().isoformat()
    lease["arrears"] = round(sum(s["amount"] - s["paid"] for s in lease["schedule"] if s["due_date"] < t), 2)
    lease.update(await lease_extras(lease, user))
    return lease


async def _lease_for_write(lid, user):
    lease = await db.leases.find_one({"id": lid, **scope(user, "leases")}, {"_id": 0})
    if not lease:
        raise HTTPException(404, "Record not found")
    return lease


@router.post("/leases/{lid}/rent")
async def record_rent(lid: str, body: RentIn, user=Depends(require("leases", "w"))):
    lease = await _lease_for_write(lid, user)
    if await db.rent_payments.find_one({"idempotency_key": body.idempotency_key}):
        raise HTTPException(409, "This rent payment was already recorded")
    if lease["status"] != "active":
        raise HTTPException(422, "Rent can only be recorded on an active lease")
    sched = next((s for s in lease["schedule"] if s["period"] == body.period), None)
    if not sched:
        raise HTTPException(422, "Period is outside the lease schedule")
    if sched["paid"] + body.amount > sched["amount"] + 0.001:
        raise HTTPException(422, f"Amount exceeds the balance due for {body.period}")
    p = {"id": new_id(), "lease_id": lid, "lease_code": lease["code"], "owner_id": lease.get("owner_id"),
         "property_id": lease["property_id"], "mgmt_fee_pct": lease["mgmt_fee_pct"], **body.model_dump(),
         "receipt_no": await next_code("rent_receipt", "RR-", 5), "by": user["id"], "created_at": now_iso()}
    try:
        await db.rent_payments.insert_one(dict(p))
    except DuplicateKeyError:
        raise HTTPException(409, "This rent payment was already recorded")
    await db.leases.update_one({"id": lid, "schedule.period": body.period}, {"$inc": {"schedule.$.paid": body.amount}})
    await post_ledger("owner_funds", "in", body.amount, "rent", p["id"],
                      f"Rent {body.period} {lease['code']} received on behalf of owner", user, lease.get("owner_id"),
                      "rent_collected", lease.get("branch_id"))
    await audit(user, "rent_recorded", "leases", lid, {"amount": body.amount, "period": body.period})
    return p


@router.get("/rent-payments/{pid}/receipt.pdf")
async def rent_receipt(pid: str, user=Depends(require("leases", "r"))):
    p = await db.rent_payments.find_one({"id": pid}, {"_id": 0})
    if not p or not await db.leases.find_one({"id": p["lease_id"], **scope(user, "leases")}, {"_id": 0, "id": 1}):
        raise HTTPException(404, "Payment not found")
    return Response(await rent_receipt_pdf_bytes(p), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={p['receipt_no']}.pdf"})


@router.post("/leases/{lid}/deposit")
async def deposit(lid: str, body: DepositIn, user=Depends(require("leases", "w"))):
    lease = await _lease_for_write(lid, user)
    if body.direction == "out" and body.amount > lease.get("deposit_held", 0) + 0.001:
        raise HTTPException(422, "Refund exceeds deposit held")
    try:
        await db.deposit_movements.insert_one({"id": new_id(), "lease_id": lid, **body.model_dump(), "by": user["id"],
                                               "created_at": now_iso()})
    except DuplicateKeyError:
        raise HTTPException(409, "Already recorded")
    delta = body.amount if body.direction == "in" else -body.amount
    await db.leases.update_one({"id": lid}, {"$inc": {"deposit_held": delta}})
    await post_ledger("deposits", body.direction, body.amount, "lease", lid,
                      f"Deposit {'received' if body.direction == 'in' else 'refunded'} {lease['code']}: {body.reason}",
                      user, lease["tenant_name"], "tenant_deposit", lease.get("branch_id"))
    return {"ok": True, "deposit_held": round(lease.get("deposit_held", 0) + delta, 2)}


@router.post("/leases/{lid}/handover")
async def handover(lid: str, body: HandoverIn, user=Depends(require("leases", "w"))):
    await _lease_for_write(lid, user)
    rec = {"id": new_id(), **body.model_dump(), "by": user["name"], "at": now_iso()}
    await db.leases.update_one({"id": lid}, {"$push": {"handovers": rec}})
    return rec


@router.post("/leases/{lid}/terminate")
async def terminate(lid: str, body: dict, user=Depends(require("leases", "w"))):
    lease = await _lease_for_write(lid, user)
    if lease["status"] != "active":
        raise HTTPException(422, "Lease is not active")
    await db.leases.update_one({"id": lid}, {"$set": {"status": "ended", "ended_reason": body.get("reason"),
                                                      "ended_at": now_iso()}})
    await db.properties.update_one({"id": lease["property_id"]}, {"$set": {"occupancy": "vacant"}})
    await audit(user, "lease_ended", "leases", lid)
    return {"ok": True}
