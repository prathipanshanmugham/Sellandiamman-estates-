"""Owner statements and payouts: one owner at a time, or every owner at the end of a month."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.access import can, require, staff_user, takes_money
from app.core.clock import today_str
from app.core.db import db
from app.core.notify import notify
from app.core.paging import Page, find_page, paging
from app.core.text import DATE, MONTH, contains, given
from app.documents.pdf import inr
from app.domain.money import r2
from app.domain.rent import period_text
from app.services import statements as S

router = APIRouter()


class SettleIn(BaseModel):
    month: str = Field(pattern=MONTH)
    leave_out: List[str] = []  # line ids kept for the next statement


class SettleManyIn(BaseModel):
    month: str = Field(pattern=MONTH)
    owner_ids: List[str] = Field(min_length=1, max_length=500)


class PaidIn(BaseModel):
    reference: str = Field(min_length=3, max_length=80)
    date: Optional[str] = Field(None, pattern=DATE)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


async def statement_reader(user=Depends(staff_user)):
    if not (can(user, "finance") or (can(user, "owners") and can(user, "leases"))):
        raise HTTPException(403, "You do not have permission for this action")
    return user


async def _owner(oid):
    o = await db.owners.find_one({"id": oid, "deleted": {"$ne": True}}, {"_id": 0})
    if not o:
        raise HTTPException(404, "Owner not found")
    return o


async def _statement(sid):
    st = await db.owner_statements.find_one({"id": sid}, {"_id": 0})
    if not st:
        raise HTTPException(404, "Statement not found")
    return st


async def _tell_owner(st, title):
    users = await db.users.distinct("id", {"role": "owner", "owner_id": st["owner_id"], "active": True})
    await notify(users, title, inr(st["net_payable"]), "/owner/statements", dedupe=f"{title}:{st['id']}")


@router.get("/owners/{oid}/statement")
async def statement(oid: str, month: str, user=Depends(statement_reader)):
    await _owner(oid)
    return await S.statement_for(oid, month)


@router.get("/owners/{oid}/statement.pdf")
async def statement_pdf(oid: str, month: str, user=Depends(statement_reader)):
    await _owner(oid)
    return Response(await S.owner_statement_pdf(oid, month), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=statement-{month}.pdf"})


@router.post("/owners/{oid}/statement/settle")
async def settle_statement(oid: str, body: SettleIn, user=Depends(takes_money)):
    st = await S.settle(await _owner(oid), body.month, user, body.leave_out)
    await _tell_owner(st, f"Statement ready: {period_text(st['month'])}")
    return S.view(st)


@router.get("/owner-statements")
async def list_statements(status: Optional[str] = None, month: Optional[str] = None, q: Optional[str] = None,
                          page: Page = Depends(paging), user=Depends(statement_reader)):
    """status: pending_manual_transfer, paid, carried_forward, nothing_due."""
    mine = S.seen_by(user)
    f = {**mine, **given(payout_status=status, month=month)}
    if q:
        f = {"$and": [f, {"$or": [{k: contains(q)} for k in ("owner_name", "code", "payout_reference")]}]}
    out = await find_page("owner_statements", f, page, {"lines": 0, "by_branch": 0}, (("month", -1), ("created_at", -1)))
    due = await db.owner_statements.aggregate([{"$match": {**mine, "payout_status": "pending_manual_transfer"}},
                                               {"$group": {"_id": None, "t": {"$sum": "$net_payable"}, "n": {"$sum": 1}}}]).to_list(1)
    return {**out, "to_pay": r2(due[0]["t"]) if due else 0, "to_pay_count": due[0]["n"] if due else 0}


@router.get("/owner-statements/waiting")
async def waiting(month: str, user=Depends(statement_reader)):
    """Owners whose money or costs up to the end of this month are not in a statement yet."""
    rows = await S.owners_to_settle(month, user)
    return {"month": month, "owners": rows, "net_payable": r2(sum(max(0, r["net_payable"]) for r in rows)),
            "management_fee": r2(sum(r["management_fee"] for r in rows))}


@router.post("/owner-statements/settle")
async def settle_many(body: SettleManyIn, user=Depends(takes_money)):
    """Closes a month for many owners. One that cannot be closed does not stop the others."""
    done, failed = [], []
    for oid in dict.fromkeys(body.owner_ids):
        try:
            st = await S.settle(await _owner(oid), body.month, user)
            await _tell_owner(st, f"Statement ready: {period_text(st['month'])}")
            done.append({"owner_id": oid, "owner_name": st["owner_name"], "code": st["code"], "net_payable": st["net_payable"]})
        except HTTPException as e:
            failed.append({"owner_id": oid, "why": e.detail})
    return {"settled": done, "failed": failed}


@router.post("/owner-statements/{sid}/mark-paid")
async def mark_paid(sid: str, body: PaidIn, user=Depends(require("finance", "w"))):
    st = await _statement(sid)
    await S.pay_out(st, body.reference.strip(), body.date or today_str(), user)
    await _tell_owner(st, f"Payout sent: {period_text(st['month'])}")
    return {"ok": True}


@router.post("/owner-statements/{sid}/undo")
async def undo_statement(sid: str, body: ReasonIn, user=Depends(require("finance", "w"))):
    await S.cancel(await _statement(sid), body.reason, user)
    return {"ok": True}
