"""Owner / lessor portal: properties, rent, bills, repairs, stays and monthly statements."""
import asyncio
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Path
from fastapi.responses import Response

from app.core.access import owner_user
from app.core.audit import audit
from app.core.clock import today_ist, today_str
from app.core.db import db
from app.core.text import MONTH
from app.documents.receipts import rent_receipt_pdf_bytes
from app.domain.money import r2
from app.domain.rent import rent_position
from app.domain.stays import LIVE
from app.domain.tickets import ACTIVE as OPEN_REQUESTS
from app.services import statements as S
from app.services.bills import OPEN, charge_view
from app.services.workorders import ACTIVE as OPEN_JOBS

router = APIRouter(prefix="/portal")
PROP_FIELDS = {"_id": 0, "id": 1, "code": 1, "listing_id": 1, "title": 1, "category": 1, "transaction": 1, "status": 1, "closed_as": 1,
               "occupancy": 1, "locality": 1, "city": 1, "price": 1, "price_unit": 1, "images": 1, "service_type": 1,
               "mgmt_fee_pct": 1, "published_at": 1, "authorization.expiry": 1}
LEASE_FIELDS = {"_id": 0, "id": 1, "code": 1, "property_id": 1, "property_title": 1, "property_code": 1, "tenant_name": 1, "tenant_kind": 1,
                "lease_type": 1, "start_date": 1, "end_date": 1, "rent": 1, "due_day": 1, "deposit": 1, "deposit_held": 1, "escalation_pct": 1,
                "escalation_every_months": 1, "mgmt_fee_pct": 1, "status": 1, "schedule": 1, "terms": 1}
JOB_FIELDS = {"_id": 0, "id": 1, "code": 1, "property_id": 1, "property_title": 1, "title": 1, "category": 1, "priority": 1, "due_date": 1,
              "status": 1, "charge_to": 1, "quote_amount": 1, "actual_cost": 1, "completed_on": 1, "created_at": 1}
STAY_FIELDS = {"_id": 0, **dict.fromkeys(("id", "code", "property_id", "property_title", "check_in", "check_out", "nights", "guests", "platform",
                                          "gross", "platform_fee", "net_after_platform", "management_fee", "mgmt_fee_pct", "operating_costs",
                                          "owner_payout", "status", "settled", "payout_status"), 1)}
STATEMENT_HIDDEN = ("by", "by_name", "by_branch", "paid_by", "carried_from", "carried_to")
Month = Path(pattern=MONTH)


def _for_owner(st):
    out = {k: v for k, v in st.items() if k not in STATEMENT_HIDDEN}
    if out.get("settled"):
        out["settled"] = {k: v for k, v in out["settled"].items() if k not in STATEMENT_HIDDEN}
    return out


async def _property_ids(user):
    return await db.properties.distinct("id", {"owner_id": user["owner_id"], "deleted": {"$ne": True}})


@router.get("/overview")
async def overview(user=Depends(owner_user)):
    oid, today, soon = user["owner_id"], today_str(), (today_ist() + timedelta(days=90)).isoformat()
    pids = await _property_ids(user)
    owner, props, leases, this_month, last, jobs, stays, bills, requests = await asyncio.gather(
        db.owners.find_one({"id": oid}, {"_id": 0, "id": 1, "code": 1, "name": 1, "is_nri": 1}),
        db.properties.find({"id": {"$in": pids}}, PROP_FIELDS).to_list(500),
        db.leases.find({"owner_id": oid}, {"_id": 0, "code": 1, "property_title": 1, "tenant_name": 1, "status": 1, "end_date": 1, "schedule": 1}).to_list(500),
        S.statement_for(oid, today[:7]),
        db.owner_statements.find_one({"owner_id": oid}, {"_id": 0, "lines": 0}, sort=[("month", -1)]),
        db.work_orders.count_documents({"property_id": {"$in": pids}, "status": {"$in": list(OPEN_JOBS)}}),
        db.bookings.count_documents({"property_id": {"$in": pids}, "status": "confirmed", "check_in": {"$gte": today}}),
        db.lease_charges.count_documents({"owner_id": oid, "status": {"$in": list(OPEN)}}),
        db.tickets.count_documents({"$or": [{"raised_by.user_id": user["id"]}, {"owner_id": oid, "visible_to_owner": True}],
                                    "status": {"$in": OPEN_REQUESTS}}))
    due, arrears = [], 0.0
    for ls in leases:
        pos = rent_position(ls["schedule"], today)
        arrears += pos["arrears"]
        if ls["status"] == "active" and pos["next_due"]:
            due.append({"lease_code": ls["code"], "property_title": ls["property_title"], "tenant_name": ls["tenant_name"],
                        **pos["next_due"], "balance": pos["next_due"]["amount"]})
    active = [ls for ls in leases if ls["status"] == "active"]
    return {"owner": owner or {}, "properties": props, "month": today[:7], "this_month": _for_owner({k: v for k, v in this_month.items() if k != "lines"}),
            "arrears": r2(arrears), "bills_open": bills, "open_tickets": requests, "active_leases": len(active),
            "occupied": sum(1 for p in props if p.get("occupancy") == "occupied"), "last_statement": _for_owner(last) if last else None,
            "open_requests": jobs, "upcoming_stays": stays, "rent_due": sorted(due, key=lambda x: x["due_date"])[:10],
            "ending_soon": sorted(({"lease_code": ls["code"], "property_title": ls["property_title"], "end_date": ls["end_date"]} for ls in active
                                   if ls["end_date"] <= soon), key=lambda x: x["end_date"])}


@router.get("/leases")
async def leases(user=Depends(owner_user)):
    """Each lease with its months and the receipts for the rent received."""
    rows = await db.leases.find({"owner_id": user["owner_id"]}, LEASE_FIELDS).sort([("status", 1), ("end_date", -1)]).to_list(500)
    paid = await db.rent_payments.find({"lease_id": {"$in": [r["id"] for r in rows]}, "reversed": {"$ne": True}}, {
        "_id": 0, "id": 1, "lease_id": 1, "period": 1, "amount": 1, "date": 1, "method": 1, "receipt_no": 1}).sort("date", -1).to_list(20000)
    by, today = {}, today_str()
    for p in paid:
        by.setdefault(p.pop("lease_id"), []).append(p)
    return [{**r, **rent_position(r["schedule"], today), "payments": by.get(r["id"], [])} for r in rows]


@router.get("/rent-receipts/{pid}/pdf")
async def rent_receipt(pid: str, user=Depends(owner_user)):
    p = await db.rent_payments.find_one({"id": pid, "owner_id": user["owner_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Receipt not found")
    return Response(await rent_receipt_pdf_bytes(p), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={p['receipt_no']}.pdf"})


@router.get("/statements")
async def statements(user=Depends(owner_user)):
    rows = await db.owner_statements.find({"owner_id": user["owner_id"]}, {"_id": 0, "lines": 0}).sort("month", -1).to_list(240)
    return {"settled": [_for_owner(r) for r in rows], "months": await S.months_for(user["owner_id"])}


@router.get("/statements/{month}")
async def statement(month: str = Month, user=Depends(owner_user)):
    return _for_owner(await S.statement_for(user["owner_id"], month))


@router.get("/statements/{month}/pdf")
async def statement_pdf(month: str = Month, user=Depends(owner_user)):
    await audit(user, "portal_statement_download", "owners", user["owner_id"], {"month": month})
    return Response(await S.owner_statement_pdf(user["owner_id"], month), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=statement-{month}.pdf"})


@router.get("/work-orders")
async def work_orders(user=Depends(owner_user)):
    """Repairs on the owner's properties: what, when and at whose cost (staff notes are not included)."""
    return await db.work_orders.find({"property_id": {"$in": await _property_ids(user)}, "status": {"$ne": "cancelled"}},
                                     JOB_FIELDS).sort("created_at", -1).to_list(500)


@router.get("/bills")
async def bills(user=Depends(owner_user)):
    """Tenant bills on the owner's properties (EB, water, maintenance…) and whether they are paid."""
    rows = await db.lease_charges.find({"owner_id": user["owner_id"]}, {"_id": 0, "created_by": 0, "customer_id": 0, "notes": 0}).sort("due_date", -1).to_list(1000)
    return [charge_view(r) for r in rows]


@router.get("/bookings")
async def bookings(user=Depends(owner_user)):
    """Guests who are coming, staying or have stayed. Requests we have not accepted are not shown."""
    return await db.bookings.find({"property_id": {"$in": await _property_ids(user)}, "status": {"$in": [*LIVE, "no_show"]}},
                                  STAY_FIELDS).sort("check_in", -1).to_list(1000)
