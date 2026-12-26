"""Owner statements and payouts."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pymongo.errors import DuplicateKeyError

from app.core.access import can, require
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id, next_code
from app.services.ledger import post_ledger
from app.services.statements import by_branch, owner_charge_items, owner_statement_pdf, statement_data

router = APIRouter()


@router.get("/owners/{oid}/statement")
async def statement(oid: str, month: str, user=Depends(require("owners", "r"))):
    if not (can(user, "leases", "r") or can(user, "finance", "r")):
        raise HTTPException(403, "You do not have permission for this action")
    rents, exps, calc = await statement_data(oid, month)
    existing = await db.owner_statements.find_one({"owner_id": oid, "month": month}, {"_id": 0})
    return {"month": month, "rents": rents, **calc, "expense_items": exps, "charge_items": await owner_charge_items(oid, month),
            "settled": existing}


@router.post("/owners/{oid}/statement/settle")
async def settle_statement(oid: str, body: dict, user=Depends(require("leases", "w"))):
    month = body.get("month") or ""
    owner = await db.owners.find_one({"id": oid}, {"_id": 0})
    if not owner or len(month) != 7:
        raise HTTPException(422, "Owner and month (YYYY-MM) are required")
    rents, exps, calc = await statement_data(oid, month)
    if calc["rent_collected"] <= 0 and calc["charges_collected"] <= 0:
        raise HTTPException(422, "No rent collected for this month")
    split = await by_branch(oid, rents, exps, await owner_charge_items(oid, month))
    st = {"id": new_id(), "code": await next_code("statement", "OS-", 5), "owner_id": oid, "owner_name": owner["name"],
          "month": month, **calc, "by_branch": split, "payout_status": "pending_manual_transfer", "by": user["id"],
          "created_at": now_iso()}
    try:
        await db.owner_statements.insert_one(dict(st))
    except DuplicateKeyError:
        raise HTTPException(409, "Statement already settled for this month")
    for b, v in split.items():
        b = None if b == "_none" else b
        await post_ledger("owner_funds", "out", v["fee"], "owner_statement", st["id"],
                          f"Management fee {month} transferred to company", user, oid, "mgmt_fee", b)
        await post_ledger("company", "in", v["fee"], "owner_statement", st["id"],
                          f"Management fee {month} – {owner['name']}", user, oid, "revenue:management", b)
        await post_ledger("owner_funds", "out", v["exp"], "owner_statement", st["id"],
                          f"Maintenance recovered {month}", user, oid, "expense_recovery", b)
        await post_ledger("company", "in", v["exp"], "owner_statement", st["id"],
                          f"Maintenance cost recovered from owner {month}", user, oid, "reimbursement", b)
    await audit(user, "owner_statement_settled", "owners", oid, {"month": month, **calc})
    return st


@router.get("/owner-statements")
async def list_statements(user=Depends(require("finance", "r"))):
    return await db.owner_statements.find({}, {"_id": 0}).sort("created_at", -1).to_list(2000)


@router.post("/owner-statements/{sid}/mark-paid")
async def mark_paid(sid: str, body: dict, user=Depends(require("finance", "w"))):
    st = await db.owner_statements.find_one({"id": sid}, {"_id": 0})
    if not st:
        raise HTTPException(404, "Statement not found")
    if not body.get("reference"):
        raise HTTPException(422, "Bank transfer reference is required")
    r = await db.owner_statements.update_one({"id": sid, "payout_status": "pending_manual_transfer"},
                                             {"$set": {"payout_status": "paid", "payout_reference": body["reference"],
                                                       "paid_at": now_iso()}})
    if not r.modified_count:
        raise HTTPException(409, "Payout already recorded")
    split = st.get("by_branch") or {"_none": {"net": st["net_payable"]}}
    for b, v in split.items():
        await post_ledger("owner_funds", "out", v["net"], "owner_statement", sid,
                          f"Owner payout {st['month']} ref {body['reference']}", user, st["owner_id"], "owner_payout",
                          None if b == "_none" else b)
    await audit(user, "owner_payout", "owners", st["owner_id"], {"reference": body["reference"]})
    return {"ok": True}


@router.get("/owners/{oid}/statement.pdf")
async def statement_pdf(oid: str, month: str, user=Depends(require("owners", "r"))):
    if not (can(user, "leases", "r") or can(user, "finance", "r")):
        raise HTTPException(403, "You do not have permission for this action")
    return Response(await owner_statement_pdf(oid, month), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=statement-{month}.pdf"})
