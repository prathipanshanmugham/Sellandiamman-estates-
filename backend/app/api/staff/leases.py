"""Leases: making them, rent, deposit, handover, renewing and ending."""
import asyncio
from datetime import date, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from app.core.access import check_branch, reach, require, scope, takes_money
from app.core.audit import audit
from app.core.clock import now_iso, today_ist, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.once import one_at_a_time, only_once
from app.core.paging import Page, find_page, paging
from app.core.text import DATE, MONTH, given, normalize_phone, search
from app.documents.receipts import rent_receipt_pdf_bytes
from app.domain.money import r2, rupees
from app.domain.rent import PAY_METHODS, build_schedule, cut_schedule, join_schedules, months_of, period_text, rent_position
from app.services.bills import lease_extras
from app.services.customers import link_customer
from app.services.ledger import post_ledger
from app.services.logins import tenant_user_ids
from app.services.people import check_assignee
from app.services.properties import follow_deal
from app.services.rent import give_back_rent, lease_or_404, lease_view, move_balance, record_rent

router = APIRouter()
# A property can be let unless it is sold, withdrawn or archived.
CANNOT_LET = ("archived", "inactive")


class Terms(BaseModel):
    start_date: str = Field(pattern=DATE)
    end_date: str = Field(pattern=DATE)
    rent: float = Field(gt=0)
    due_day: int = Field(5, ge=1, le=28)
    escalation_pct: float = Field(0, ge=0, le=100)
    escalation_every_months: int = Field(12, ge=0, le=120)


class LeaseIn(Terms):
    property_id: str
    tenant_name: str = Field(min_length=2, max_length=120)
    tenant_phone: str
    tenant_email: Optional[str] = Field(None, max_length=120)
    tenant_kind: str = Field("individual", pattern=r"^(individual|business)$")
    lease_type: str = Field("residential", pattern=r"^(residential|commercial|industrial)$")
    deposit: float = Field(0, ge=0)
    mgmt_fee_pct: float = Field(0, ge=0, le=100)
    manager_id: Optional[str] = None
    deal_id: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=3000)


class LeasePatch(BaseModel):
    tenant_name: Optional[str] = Field(None, min_length=2, max_length=120)
    tenant_phone: Optional[str] = None
    tenant_email: Optional[str] = Field(None, max_length=120)
    manager_id: Optional[str] = None
    mgmt_fee_pct: Optional[float] = Field(None, ge=0, le=100)
    deposit: Optional[float] = Field(None, ge=0)
    due_day: Optional[int] = Field(None, ge=1, le=28)
    notes: Optional[str] = Field(None, max_length=3000)


class RentIn(BaseModel):
    period: Optional[str] = Field(None, pattern=MONTH)  # leave out to pay the oldest months first
    amount: float = Field(gt=0)
    method: str = Field(pattern=PAY_METHODS)
    reference: Optional[str] = Field(None, max_length=80)
    date: str = Field(pattern=DATE)
    idempotency_key: str = Field(min_length=8, max_length=80)


class RentBackIn(BaseModel):
    method: str = Field("bank_transfer", pattern=r"^(cash|upi|bank_transfer|cheque)$")
    reference: Optional[str] = Field(None, max_length=80)
    date: str = Field(pattern=DATE)
    idempotency_key: str = Field(min_length=8, max_length=80)


class MonthIn(BaseModel):
    amount: float = Field(ge=0)
    reason: str = Field(min_length=3, max_length=300)


class DepositIn(BaseModel):
    amount: float = Field(gt=0)
    direction: str = Field(pattern=r"^(in|out)$")
    reason: str = Field(min_length=3, max_length=300)
    method: Optional[str] = Field(None, pattern=r"^(cash|upi|bank_transfer|cheque)$")
    reference: Optional[str] = Field(None, max_length=80)
    idempotency_key: str = Field(min_length=8, max_length=80)


class HandoverIn(BaseModel):
    kind: str = Field(pattern=r"^(move_in|move_out|inspection)$")
    items: List[dict] = []
    meter_readings: Optional[str] = Field(None, max_length=300)
    notes: Optional[str] = Field(None, max_length=2000)
    date: str = Field(pattern=DATE)


class RenewIn(BaseModel):
    end_date: str = Field(pattern=DATE)
    rent: float = Field(gt=0)
    escalation_pct: float = Field(0, ge=0, le=100)
    escalation_every_months: int = Field(12, ge=0, le=120)
    deposit: Optional[float] = Field(None, ge=0)


class EndIn(BaseModel):
    end_date: Optional[str] = Field(None, pattern=DATE)
    reason: Optional[str] = Field(None, max_length=300)


# ---------------- Lists ----------------
def _state(status, today):
    """active, ending (within 60 days), expired (past its end, not renewed), ended, arrears (rent past its date)."""
    soon = (today_ist() + timedelta(days=60)).isoformat()
    return {"active": {"status": "active", "end_date": {"$gte": today}}, "ending": {"status": "active", "end_date": {"$gte": today, "$lte": soon}},
            "expired": {"status": "active", "end_date": {"$lt": today}}, "ended": {"status": "ended"}, "arrears": {"unpaid_from": {"$ne": None, "$lt": today}},
            "deposit": {"status": "ended", "$or": [{"deposit_held": {"$gt": 0}}, {"overpaid": {"$gt": 0}}]}}[status]


STATES = ("active", "ending", "expired", "ended", "arrears", "deposit")


@router.get("/leases")
async def list_leases(status: Optional[str] = None, q: Optional[str] = None, property_id: Optional[str] = None, owner_id: Optional[str] = None,
                      sort: str = "end", page: Page = Depends(paging), user=Depends(require("leases", "r"))):
    """status: active, ending, expired, ended, arrears, or deposit (ended, deposit or rent still to be given back)."""
    today, mine = today_str(), scope(user, "leases")
    f = {**mine, **given(property_id=property_id, owner_id=owner_id), **(_state(status, today) if status in STATES else {})}
    f = search(f, q, "code", "tenant_name", "tenant_phone", "property_title", "property_code")
    order = {"tenant": [("tenant_name", 1)], "arrears": [("unpaid_from", 1)], "new": [("start_date", -1)]}.get(sort, [("status", 1), ("end_date", 1)])
    out = await find_page("leases", f, page, {"handovers": 0, "issues": 0, "notes": 0}, order)
    numbers = await asyncio.gather(*(db.leases.count_documents({**mine, **_state(s, today)}) for s in STATES))
    late = await db.leases.find({**f, "unpaid_from": {"$ne": None, "$lt": today}}, {"_id": 0, "schedule": 1}).to_list(20000)
    return {**out, "items": [lease_view(ls, today) for ls in out["items"]], "counts": dict(zip(STATES, numbers, strict=True)),
            "arrears": r2(sum(rent_position(ls["schedule"], today)["arrears"] for ls in late))}


# ---------------- One lease ----------------
def _check_dates(start, end):
    if end <= start:
        raise HTTPException(422, "The end date must be after the start date")
    if date.fromisoformat(end).year - date.fromisoformat(start).year > 99:
        raise HTTPException(422, "Check the end date")


@router.post("/leases")
async def create_lease(body: LeaseIn, user=Depends(require("leases", "w"))):
    _check_dates(body.start_date, body.end_date)
    prop = await db.properties.find_one({"id": body.property_id, "deleted": {"$ne": True}}, {"_id": 0})
    if not prop:
        raise HTTPException(404, "Property not found")
    check_branch(user, prop.get("branch_id"))
    if prop["status"] in CANNOT_LET or prop.get("closed_as") == "sold":
        raise HTTPException(422, "This property was sold or withdrawn, so it cannot be let")
    if prop.get("transaction") == "short_stay":
        raise HTTPException(422, "This home is let for short stays. Change it to rent or lease first.")
    phone = normalize_phone(body.tenant_phone)
    async with one_at_a_time(f"lease:{prop['id']}"):
        clash = await db.leases.find_one({"property_id": prop["id"], "status": "active", "start_date": {"$lte": body.end_date},
                                          "end_date": {"$gte": body.start_date}}, {"_id": 0, "code": 1})
        if clash:
            raise HTTPException(409, f"This property already has a lease in that time ({clash['code']})")
        await check_assignee(body.manager_id, "leases", "rentals")
        data = {**body.model_dump(), "tenant_phone": phone}
        data["manager_id"] = user["id"] if user["role"] == "property_manager" else body.manager_id or prop.get("assigned_manager") or user["id"]
        lease = {"id": new_id(), "code": await next_code("lease", "SE-LS-"), **data, "owner_id": prop.get("owner_id"),
                 "property_title": prop["title"], "property_code": prop["code"], "status": "active", "branch_id": prop.get("branch_id"),
                 "deposit_held": 0.0, "handovers": [], "issues": [], "terms": [],
                 **months_of(build_schedule(body.start_date, body.end_date, body.rent, body.due_day, body.escalation_pct,
                                            body.escalation_every_months)),
                 "created_by": user["id"], "created_at": now_iso()}
        await db.leases.insert_one(dict(lease))
    # a let home leaves the website: nobody should enquire about it
    upd = {"occupancy": "occupied", "service_type": "management"}
    if prop["status"] in ("published", "under_offer", "ready_to_market"):
        upd.update({"status": "closed", "closed_as": "leased" if prop.get("transaction") == "lease" else "rented"})
    await follow_deal(prop["id"], upd)
    c = await link_customer("leases", lease["id"], {
        "name": body.tenant_name, "phone": phone, "email": body.tenant_email, "types": ["tenant"], "source": "lease",
        "branch_id": lease["branch_id"], "kind": "business" if body.tenant_kind == "business" else "individual"}, user)
    lease["customer_id"] = c and c["id"]
    await audit(user, "lease_created", "leases", lease["id"])
    return lease


@router.get("/leases/{lid}")
async def get_lease(lid: str, user=Depends(require("leases", "r"))):
    lease = await lease_or_404(lid, user)
    lease.update(rent_position(lease["schedule"], today_str()))
    lease["state"] = lease_view(lease, today_str())["state"]
    lease["payments"] = await db.rent_payments.find({"lease_id": lid}, {"_id": 0}).sort([("date", -1), ("created_at", -1)]).to_list(1000)
    lease["deposit_moves"] = await db.deposit_movements.find({"lease_id": lid}, {"_id": 0, "idempotency_key": 0}).sort("created_at", -1).to_list(200)
    lease.update(await lease_extras(lease, user))
    return lease


@router.patch("/leases/{lid}")
async def edit_lease(lid: str, body: LeasePatch, user=Depends(require("leases", "w"))):
    """Corrects the tenant's details, the manager, our fee (for money received from now on) or the rent day."""
    lease = await lease_or_404(lid, user)
    upd = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k in ("tenant_email", "notes")}
    if "tenant_phone" in upd:
        upd["tenant_phone"] = normalize_phone(upd["tenant_phone"])
    if "manager_id" in upd and user["role"] == "property_manager" and upd["manager_id"] != user["id"]:
        raise HTTPException(403, "Only a branch manager can hand a lease to someone else")
    if "manager_id" in upd and upd["manager_id"] != lease.get("manager_id"):
        await check_assignee(upd["manager_id"], "leases", "rentals")
    day = upd.get("due_day")
    if day and day != lease.get("due_day"):
        today = today_str()

        def moved(ls):
            return [{**s, "due_date": f"{s['period']}-{day:02d}"} if s["due_date"] > today and s["period"] > ls["start_date"][:7]
                    and not s["paid"] else s for s in ls["schedule"]]
        await move_balance(lid, moved)
    upd["updated_at"] = now_iso()
    await db.leases.update_one({"id": lid}, {"$set": upd})
    if "tenant_name" in upd or "tenant_phone" in upd or "tenant_email" in upd:
        await db.lease_charges.update_many({"lease_id": lid}, {"$set": {"tenant_name": upd.get("tenant_name", lease["tenant_name"])}})
    await audit(user, "lease_updated", "leases", lid, {k: v for k, v in upd.items() if k != "updated_at"})
    return {**await lease_or_404(lid, user)}


# ---------------- Rent ----------------
@router.post("/leases/{lid}/rent")
async def receive_rent(lid: str, body: RentIn, user=Depends(takes_money)):
    lease = await lease_or_404(lid, user)
    rows = await record_rent(lease, body.amount, body.method, body.date, body.idempotency_key, user, body.period, body.reference)
    from app.core.notify import notify
    await notify(await tenant_user_ids(lease), "Rent received", f"{rupees(body.amount)} · {', '.join(period_text(p['period']) for p in rows)}",
                 "/tenant/rent", dedupe=f"rent:{rows[0]['id']}")
    return {**rows[0], "receipts": rows}


@router.post("/leases/{lid}/rent-back")
async def give_back(lid: str, body: RentBackIn, user=Depends(takes_money)):
    """Gives back rent paid for days after the lease ended; months that are still open are covered first."""
    lease = await lease_or_404(lid, user)
    out = await give_back_rent(lease, body.method, body.date, body.reference, body.idempotency_key, user)
    if out["given_back"]:
        from app.core.notify import notify
        await notify(await tenant_user_ids(lease), "Rent given back", f"{rupees(out['given_back'])}, paid for days after you left", "/tenant/rent",
                     dedupe=f"rentback:{out['receipts'][-1]['id']}")
    return out


@router.get("/rent-payments/{pid}/receipt.pdf")
async def rent_receipt(pid: str, user=Depends(require("leases", "r"))):
    p = await db.rent_payments.find_one({"id": pid}, {"_id": 0})
    if not p or not await db.leases.find_one({"id": p["lease_id"], **reach(user, "leases")}, {"_id": 0, "id": 1}):
        raise HTTPException(404, "Payment not found")
    return Response(await rent_receipt_pdf_bytes(p), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={p['receipt_no']}.pdf"})


@router.patch("/leases/{lid}/months/{period}")
async def change_month(lid: str, period: str, body: MonthIn, user=Depends(require("leases", "w"))):
    """Changes what one month costs: a concession, a waiver or a correction. Never below what was already paid."""
    lease = await lease_or_404(lid, user)
    row = next((s for s in lease["schedule"] if s["period"] == period), None)
    if not row:
        raise HTTPException(404, "That month is not part of the lease")
    if body.amount < row["paid"] - 0.001:
        raise HTTPException(422, f"{rupees(row['paid'])} is already paid for this month")
    await move_balance(lid, lambda ls: [{**s, "amount": r2(body.amount), "note": body.reason} if s["period"] == period else s
                                        for s in ls["schedule"]])
    await audit(user, "rent_changed", "leases", lid, {"month": period, "from": row["amount"], "to": body.amount, "reason": body.reason})
    return {"ok": True}


# ---------------- Deposit, handover ----------------
@router.post("/leases/{lid}/deposit")
async def deposit(lid: str, body: DepositIn, user=Depends(takes_money)):
    """Deposit received from the tenant, or given back."""
    lease = await lease_or_404(lid, user)
    amount = r2(body.amount)
    delta = amount if body.direction == "in" else -amount
    async with only_once(f"deposit:{body.idempotency_key}", "This was recorded already"):
        guard = {} if body.direction == "in" else {"deposit_held": {"$gte": amount - 0.001}}
        r = await db.leases.update_one({"id": lid, **guard}, {"$inc": {"deposit_held": delta}})
        if not r.modified_count:
            raise HTTPException(422, "That is more than the deposit we hold")
        move = {"id": new_id(), "lease_id": lid, **body.model_dump(), "amount": amount, "kind": "received" if body.direction == "in" else "refunded",
                "by": user["id"], "by_name": user["name"], "created_at": now_iso()}
        try:
            await db.deposit_movements.insert_one(dict(move))
        except DuplicateKeyError:
            await db.leases.update_one({"id": lid}, {"$inc": {"deposit_held": -delta}})
            raise HTTPException(409, "This was recorded already")
        await post_ledger("deposits", body.direction, amount, "deposit", move["id"],
                          f"Deposit {'received' if body.direction == 'in' else 'refunded'} {lease['code']}: {body.reason}",
                          user, lease["tenant_name"], "tenant_deposit", lease.get("branch_id"))
    await audit(user, "deposit_recorded", "leases", lid, {"amount": amount, "direction": body.direction})
    now_held = await db.leases.find_one({"id": lid}, {"_id": 0, "deposit_held": 1})
    return {"ok": True, "deposit_held": r2(now_held["deposit_held"])}


@router.post("/leases/{lid}/handover")
async def handover(lid: str, body: HandoverIn, user=Depends(require("leases", "w"))):
    await lease_or_404(lid, user, {"_id": 0, "id": 1})
    rec = {"id": new_id(), **body.model_dump(), "by": user["name"], "at": now_iso()}
    await db.leases.update_one({"id": lid}, {"$push": {"handovers": rec}})
    return rec


# ---------------- Renewing and ending ----------------
@router.post("/leases/{lid}/renew")
async def renew(lid: str, body: RenewIn, user=Depends(require("leases", "w"))):
    """Continues the same lease for a new term from the day after it ends, at the new rent."""
    lease = await lease_or_404(lid, user)
    if lease["status"] != "active":
        raise HTTPException(422, "This lease has ended. Make a new lease instead.")
    start = (date.fromisoformat(lease["end_date"]) + timedelta(days=1)).isoformat()
    _check_dates(start, body.end_date)
    clash = await db.leases.find_one({"property_id": lease["property_id"], "id": {"$ne": lid}, "status": "active",
                                      "start_date": {"$lte": body.end_date}, "end_date": {"$gte": start}}, {"_id": 0, "code": 1})
    if clash:
        raise HTTPException(409, f"Lease {clash['code']} already covers part of that period")
    old = {k: lease.get(k) for k in ("start_date", "end_date", "rent", "escalation_pct", "escalation_every_months")}
    if lease.get("terms"):
        old["start_date"] = (date.fromisoformat(lease["terms"][-1]["end_date"]) + timedelta(days=1)).isoformat()
    new = build_schedule(start, body.end_date, body.rent, lease.get("due_day") or 5, body.escalation_pct, body.escalation_every_months)
    upd = {"end_date": body.end_date, "rent": r2(body.rent), "escalation_pct": body.escalation_pct,
           "escalation_every_months": body.escalation_every_months, "terms": (lease.get("terms") or []) + [old],
           "renewed_at": now_iso()}
    if body.deposit is not None:
        upd["deposit"] = r2(body.deposit)
    r = await db.leases.update_one({"id": lid, "schedule": lease["schedule"], "end_date": lease["end_date"]},
                                   {"$set": {**upd, **months_of(join_schedules(lease["schedule"], new))}})
    if not r.modified_count:
        raise HTTPException(409, "Someone else changed this lease. Please try again.")
    await audit(user, "lease_renewed", "leases", lid, {"from": start, "to": body.end_date, "rent": body.rent})
    return {**await lease_or_404(lid, user)}


@router.post("/leases/{lid}/terminate")
async def terminate(lid: str, body: EndIn, user=Depends(require("leases", "w"))):
    """Ends the lease on a date. Rent is charged up to that day; unpaid months stay to be collected."""
    lease = await lease_or_404(lid, user)
    if lease["status"] != "active":
        raise HTTPException(422, "This lease has ended")
    today = today_str()
    end = body.end_date or min(today, lease["end_date"])
    if end < lease["start_date"]:
        raise HTTPException(422, "The lease had not started on that date")
    if end > lease["end_date"]:
        raise HTTPException(422, "That is after the lease ends. Use Renew to continue it.")
    r = await db.leases.update_one({"id": lid, "status": "active", "schedule": lease["schedule"]}, {"$set": {
        "status": "ended", "end_date": end, "planned_end_date": lease["end_date"], "ended_reason": body.reason, "ended_at": now_iso(),
        "ended_by": user["name"], **months_of(cut_schedule(lease["schedule"], lease["start_date"], lease["end_date"], end))}})
    if not r.modified_count:
        raise HTTPException(409, "Someone else changed this lease. Please try again.")
    other = await db.leases.find_one({"property_id": lease["property_id"], "status": "active", "id": {"$ne": lid}}, {"_id": 0, "id": 1})
    if not other:
        await follow_deal(lease["property_id"], {"occupancy": "vacant"})
        await follow_deal(lease["property_id"], {"status": "ready_to_market", "closed_as": None}, only_from="closed", closed_as=["rented", "leased"])
    await audit(user, "lease_ended", "leases", lid, {"on": end, "reason": body.reason})
    after = await lease_or_404(lid, user)
    return {"ok": True, "end_date": end, **rent_position(after["schedule"], today), "deposit_held": after.get("deposit_held") or 0}
