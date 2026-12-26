"""Investors, projects, money received and payouts."""
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.access import branch_filter, can, require
from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.errors import AlreadyThere
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.core.once import only_once
from app.core.paging import Page, find_page, paging
from app.core.text import DATE, MaybeDay, normalize_phone, same_text, search
from app.domain.money import r2, rupees
from app.domain.returns import fy_start, holding_values, xirr
from app.services import investors as S
from app.services.customers import link_customer
from app.services.ledger import post_ledger
from app.services.logins import UserIn, create_account, logins_for, may_manage_login
from app.services.people import check_assignee, check_our_branch, there
from app.services.places import head_office_id

router = APIRouter()


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


# ---------------- Investors ----------------
class InvestorPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    phone: Optional[str] = Field(None, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    kind: Optional[Literal["individual", "huf", "company", "nri", "trust"]] = None
    city: Optional[str] = Field(None, max_length=60)
    pan_last4: Optional[str] = Field(None, pattern=r"^([A-Za-z0-9]{4})?$")
    rm_id: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=2000)
    kyc_status: Optional[Literal["pending", "verified", "rejected"]] = None


class InvestorIn(InvestorPatch):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(max_length=20)
    kind: Literal["individual", "huf", "company", "nri", "trust"] = "individual"


class InviteIn(BaseModel):
    email: Optional[str] = Field(None, max_length=200)


@router.get("/investors")
async def list_investors(q: Optional[str] = None, page: Page = Depends(paging), user=Depends(require("investors", "r"))):
    f = {"deleted": {"$ne": True}}
    f = search(f, q, "name", "phone", "code", "email")
    out = await find_page("investors", f, page, {"notes": 0})
    ids = [i["id"] for i in out["items"]]
    own = await S.books(await db.investments.distinct("project_id", {"investor_id": {"$in": ids}}))
    values = S.portfolio_from(own, ids, today_str())
    return {**out, "items": [{**i, "totals": values[i["id"]][1]} for i in out["items"]]}


def _tidy(data):
    if data.get("phone"):
        data["phone"] = normalize_phone(data["phone"])
    if "email" in data:
        data["email"] = (data["email"] or "").strip().lower() or None
    if "pan_last4" in data:
        data["pan_last4"] = (data["pan_last4"] or "").upper() or None
    return data


async def _free(phone, besides=None):
    taken = await db.investors.find_one({"phone": phone, "deleted": {"$ne": True}, "id": {"$ne": besides}}, {"_id": 0, "id": 1})
    if taken:
        raise AlreadyThere("An investor with this mobile number already exists", "investor", taken["id"])


@router.post("/investors")
async def new_investor(body: InvestorIn, user=Depends(require("investors", "w"))):
    data = _tidy(body.model_dump(exclude={"kyc_status"}))
    await _free(data["phone"])
    await check_assignee(body.rm_id)
    i = {"id": new_id(), "code": await next_code("investor", "SE-I-"), **data, "kyc_status": "pending", "branch_id": await head_office_id(),
         "created_by": user["id"], "created_at": now_iso(), "deleted": False}
    await db.investors.insert_one(dict(i))
    c = await link_customer("investors", i["id"], {"name": i["name"], "phone": i["phone"], "email": i["email"], "types": ["investor"],
                                                   "city": body.city, "source": "investor"}, user)
    i["customer_id"] = c and c["id"]
    await audit(user, "investor_created", "investors", i["id"])
    return i


@router.get("/investors/{iid}")
async def get_investor(iid: str, user=Depends(require("investors", "r"))):
    i = await S.get_investor_or_404(iid)
    holdings, totals, own = await S.portfolio(iid)
    i.update({"holdings": holdings, "totals": totals, "series": S.value_series(iid, own),
              "distributions": await db.distributions.find({"investor_id": iid, **S.LIVE}, {"_id": 0}).sort("date", -1).to_list(2000),
              "portal_users": await logins_for("investor", investor_id=iid),
              "can_manage_login": may_manage_login(user, "investor"), "can_verify_kyc": can(user, "investors", "a"),
              "rm": await db.users.find_one({"id": i.get("rm_id")}, {"_id": 0, "id": 1, "name": 1, "phone": 1}) if i.get("rm_id") else None})
    return i


@router.patch("/investors/{iid}")
async def edit_investor(iid: str, body: InvestorPatch, user=Depends(require("investors", "w"))):
    i, upd = await S.get_investor_or_404(iid), _tidy(body.model_dump(exclude_unset=True))
    for k in ("name", "phone", "kind", "kyc_status"):
        if k in upd and not upd[k]:
            del upd[k]
    if upd.get("phone") and upd["phone"] != i["phone"]:
        await _free(upd["phone"], iid)
    if upd.get("kyc_status") == "verified" and i.get("kyc_status") != "verified" and not can(user, "investors", "a"):
        raise HTTPException(403, "A director marks KYC as verified")
    if upd.get("rm_id") != i.get("rm_id"):
        await check_assignee(upd.get("rm_id"))
    await db.investors.update_one({"id": iid}, {"$set": {**upd, "updated_at": now_iso()}})
    if upd.get("name") and upd["name"] != i["name"]:
        await db.investments.update_many({"investor_id": iid}, {"$set": {"investor_name": upd["name"]}})
    await audit(user, "investor_updated", "investors", iid, upd)
    return {**i, **upd}


@router.post("/investors/{iid}/portal-invite")
async def investor_invite(iid: str, body: InviteIn, user=Depends(require("investors", "w"))):
    i = await S.get_investor_or_404(iid)
    email = (body.email or i.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(422, "Add the investor's email address first")
    out = await create_account(UserIn(email=email, name=i["name"][:100], role="investor", investor_id=iid, phone=i.get("phone")), user)
    if not i.get("email"):
        await db.investors.update_one({"id": iid}, {"$set": {"email": email}})
    await audit(user, "investor_portal_invited", "investors", iid, {"email": email})
    return out


# ---------------- Projects ----------------
Kind = Literal["rental_income", "land_bank", "development", "short_stay", "commercial_lease"]
Status = Literal["open", "funded", "operating", "exiting", "exited"]


class ProjectPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=3, max_length=120)
    kind: Optional[Kind] = None
    city: Optional[str] = Field(None, min_length=2, max_length=60)
    locality: Optional[str] = Field(None, max_length=80)
    property_ids: Optional[List[str]] = Field(None, max_length=50)
    branch_id: Optional[str] = None
    target_raise: Optional[float] = Field(None, gt=0)
    min_ticket: Optional[float] = Field(None, ge=0)
    target_irr_pct: Optional[float] = Field(None, ge=0, le=100)
    expected_yield_pct: Optional[float] = Field(None, ge=0, le=100)
    start_date: Optional[str] = Field(None, pattern=DATE)
    horizon_months: Optional[int] = Field(None, ge=1, le=600)
    description: Optional[str] = Field(None, max_length=5000)
    cover_image: Optional[str] = Field(None, max_length=300)
    status: Optional[Status] = None


class ProjectIn(ProjectPatch):
    name: str = Field(min_length=3, max_length=120)
    kind: Kind
    city: str = Field(min_length=2, max_length=60)
    property_ids: List[str] = Field([], max_length=50)
    target_raise: float = Field(gt=0)
    min_ticket: float = Field(0, ge=0)
    start_date: str = Field(pattern=DATE)
    horizon_months: int = Field(36, ge=1, le=600)
    status: Status = "open"


def _project_totals(p, invs, dists):
    values, capital, value = holding_values(p, invs, dists)
    return values, {"raised": r2(sum(i["amount"] for i in invs)), "capital": capital, "current_value": value,
                    "investors": len({i["investor_id"] for i in invs if i["status"] == "active"}), "distributed": r2(sum(d["gross"] for d in dists)),
                    "xirr": xirr([f for v in values.values() for f in v["flows"]])}


@router.get("/inv-projects")
async def list_projects(user=Depends(require("investors", "r"))):
    ids = await db.inv_projects.distinct("id", {"deleted": {"$ne": True}, **branch_filter(user)})
    rows = [{**p, **_project_totals(p, invs, dists)[1]} for p, invs, dists in (await S.books(ids)).values()]
    return sorted(rows, key=lambda p: p["created_at"], reverse=True)


@router.post("/inv-projects")
async def new_project(body: ProjectIn, user=Depends(require("investors", "w"))):
    await check_our_branch(user, body.branch_id)
    p = {"id": new_id(), "code": await next_code("inv_project", "SE-PR-", 3), **body.model_dump(), "property_ids": await there("properties", body.property_ids),
         "branch_id": body.branch_id or await head_office_id(), "valuations": [], "updates": [], "created_by": user["id"],
         "created_at": now_iso(), "deleted": False}
    await db.inv_projects.insert_one(dict(p))
    await audit(user, "project_created", "investors", p["id"], {"name": body.name})
    return p


@router.get("/inv-projects/{pid}")
async def get_project(pid: str, user=Depends(require("investors", "r"))):
    await S.get_project_or_404(pid)
    p, invs, dists = await S.project_book(pid)
    values, totals = _project_totals(p, invs, dists)
    names = {i["id"]: i["name"] async for i in db.investors.find({"id": {"$in": [x["investor_id"] for x in invs]}}, {"_id": 0, "id": 1, "name": 1})}
    return {**p, "totals": totals,
            "investments": [{**i, "investor_name": names.get(i["investor_id"]), **{k: v for k, v in values.get(i["id"], {}).items() if k != "flows"}} for i in invs],
            "distributions": sorted(({**d, "investor_name": names.get(d["investor_id"])} for d in dists), key=lambda d: (d["date"], d["code"]), reverse=True),
            "properties": await db.properties.find({"id": {"$in": p.get("property_ids") or []}}, {"_id": 0, "id": 1, "code": 1, "title": 1, "status": 1}).to_list(50)}


@router.patch("/inv-projects/{pid}")
async def edit_project(pid: str, body: ProjectPatch, user=Depends(require("investors", "w"))):
    p, upd = await S.get_project_or_404(pid), body.model_dump(exclude_unset=True)
    for k in ("name", "kind", "city", "target_raise", "start_date", "horizon_months", "status", "branch_id"):
        if k in upd and not upd[k]:
            del upd[k]
    await check_our_branch(user, upd.get("branch_id"))
    if "property_ids" in upd:
        upd["property_ids"] = await there("properties", upd["property_ids"])
    await db.inv_projects.update_one({"id": pid}, {"$set": upd})
    if upd.get("name") and upd["name"] != p["name"]:
        for coll in ("investments", "distributions"):
            await db[coll].update_many({"project_id": pid}, {"$set": {"project_name": upd["name"]}})
    await audit(user, "project_updated", "investors", pid, upd)
    return {**p, **upd}


class ValuationIn(BaseModel):
    date: str = Field(pattern=DATE)
    value: float = Field(gt=0)
    note: Optional[str] = Field(None, max_length=300)
    method: Literal["internal", "valuer", "sale_offer", "guideline"] = "internal"


@router.post("/inv-projects/{pid}/valuations")
async def add_valuation(pid: str, body: ValuationIn, user=Depends(require("investors", "w"))):
    await S.get_project_or_404(pid)
    if body.date > today_str():
        raise HTTPException(422, "A valuation cannot be dated in the future")
    v = {**body.model_dump(), "by": user["name"], "at": now_iso()}
    await db.inv_projects.update_one({"id": pid}, {"$push": {"valuations": v}})
    await audit(user, "valuation_added", "investors", pid, {"value": body.value, "date": body.date})
    return v


class UpdateIn(BaseModel):
    title: str = Field(min_length=3, max_length=140)
    body: str = Field(min_length=3, max_length=4000)


@router.post("/inv-projects/{pid}/updates")
async def add_update(pid: str, body: UpdateIn, user=Depends(require("investors", "w"))):
    p = await S.get_project_or_404(pid)
    u = {"id": new_id(), **body.model_dump(), "by": user["name"], "at": now_iso()}
    await db.inv_projects.update_one({"id": pid}, {"$push": {"updates": u}})
    holders = await db.investments.distinct("investor_id", {"project_id": pid, "status": "active", **S.LIVE})
    ids = await db.users.distinct("id", {"role": "investor", "investor_id": {"$in": holders}, "active": True})
    await notify(ids, f"Update: {p['name']}", body.title, "/investor/updates", dedupe=f"pu:{u['id']}")
    await audit(user, "project_update_posted", "investors", pid, {"title": body.title})
    return u


# ---------------- Money in ----------------
class InvestmentIn(BaseModel):
    investor_id: str
    project_id: str
    amount: float = Field(gt=0)
    date: str = Field(pattern=DATE)
    method: Literal["bank_transfer", "cheque", "upi", "other"] = "bank_transfer"
    reference: str = Field(min_length=3, max_length=80)
    notes: Optional[str] = Field(None, max_length=500)


async def _investment_or_404(mid):
    m = await db.investments.find_one({"id": mid, **S.LIVE}, {"_id": 0})
    if not m:
        raise HTTPException(404, "Investment not found")
    return m


@router.post("/investments")
async def add_investment(body: InvestmentIn, user=Depends(require("investors", "w"))):
    inv, p = await S.get_investor_or_404(body.investor_id), await S.get_project_or_404(body.project_id)
    if p["status"] in ("exiting", "exited"):
        raise HTTPException(422, "This project is no longer taking money")
    if body.amount < (p.get("min_ticket") or 0):
        raise HTTPException(422, f"The minimum for this project is {rupees(p['min_ticket'])}")
    if body.date > today_str():
        raise HTTPException(422, "Record money when it has been received")
    already = "A payment with this reference is already recorded"
    async with only_once(f"investment:{p['id']}:{body.reference.strip().lower()}", already):
        if await db.investments.find_one({"reference": same_text(body.reference), "project_id": p["id"], **S.LIVE}, {"_id": 0, "id": 1}):
            raise HTTPException(409, already)
        m = {"id": new_id(), "code": await next_code("investment", "SE-IV-", 5), **body.model_dump(), "project_name": p["name"],
             "investor_name": inv["name"], "status": "active", "exit_date": None, "exit_amount": None,
             "created_by": user["id"], "created_at": now_iso()}
        await db.investments.insert_one(dict(m))
    await post_ledger("investor_funds", "in", body.amount, "investment", m["id"], f"Capital from {inv['name']} for {p['name']}",
                      user, inv["id"], "investor_capital", p.get("branch_id"))
    await audit(user, "investment_recorded", "investors", m["id"], {"amount": body.amount, "project": p["code"]})
    return m


@router.post("/investments/{mid}/reverse")
async def reverse_investment(mid: str, body: ReasonIn, user=Depends(require("investors", "a"))):
    """Money recorded by mistake. The reference can be used again afterwards."""
    m = await _investment_or_404(mid)
    await S.undo_investment(m, body.reason, user)
    await db.request_keys.delete_one({"_id": f"investment:{m['project_id']}:{m['reference'].strip().lower()}"})
    return {"ok": True}


# ---------------- Money out ----------------
class DistributeIn(BaseModel):
    date: str = Field(pattern=DATE)
    kind: Literal["rental_income", "profit_share", "interest", "capital_return"]
    amount: float = Field(gt=0)
    tds_pct: float = Field(0, ge=0, le=40)
    period: Optional[str] = Field(None, max_length=40)
    reference: Optional[str] = Field(None, max_length=80)
    idempotency_key: Optional[str] = Field(None, max_length=80)


@router.post("/inv-projects/{pid}/distribute")
async def distribute(pid: str, body: DistributeIn, user=Depends(require("investors", "w"))):
    p = await S.get_project_or_404(pid)
    if body.date > today_str():
        raise HTTPException(422, "Record a payout on or after the day it is paid")
    async with only_once(f"distribute:{pid}:{body.idempotency_key or new_id()}", "This payout was already recorded"):
        same = {"project_id": pid, "date": body.date, "kind": body.kind, "period": body.period, "reference": body.reference, **S.LIVE}
        if (body.reference or body.period) and await db.distributions.find_one(same, {"_id": 0, "id": 1}):
            raise HTTPException(409, "A payout with the same date, type, period and reference is already recorded")
        batch, rows = await S.distribute(p, body.date, body.kind, body.amount, body.tds_pct, body.period, body.reference, user)
    return {"batch_id": batch, "rows": rows}


@router.post("/distributions/{batch_id}/reverse")
async def reverse_distribution(batch_id: str, body: ReasonIn, user=Depends(require("investors", "a"))):
    return {"ok": True, "rows": await S.undo_distribution(batch_id, body.reason, user)}


class ExitIn(BaseModel):
    date: str = Field(pattern=DATE)
    amount: float = Field(ge=0)
    reference: str = Field(min_length=3, max_length=80)


@router.post("/investments/{mid}/exit")
async def exit_investment(mid: str, body: ExitIn, user=Depends(require("investors", "a"))):
    m = await _investment_or_404(mid)
    if m["status"] != "active":
        raise HTTPException(409, "Already exited")
    if body.date < m["date"]:
        raise HTTPException(422, "The exit date is before the investment date")
    if body.date > today_str():
        raise HTTPException(422, "Record the exit on or after the day it is paid")
    p = await S.get_project_or_404(m["project_id"])
    r = await db.investments.update_one({"id": mid, "status": "active"}, {"$set": {"status": "exited", "exit_date": body.date, "exit_amount": body.amount,
                                                                                   "exit_reference": body.reference}})
    if not r.modified_count:
        raise HTTPException(409, "Already exited")
    await post_ledger("investor_funds", "out", body.amount, "investment", mid, f"Exit paid to {m['investor_name']} ({p['name']})",
                      user, m["investor_id"], "investor_exit", p.get("branch_id"))
    await audit(user, "investment_exited", "investors", mid, {"amount": body.amount})
    return {"ok": True}


@router.get("/investors/{iid}/statement.pdf")
async def investor_statement(iid: str, frm: MaybeDay = None, to: MaybeDay = None,
                             user=Depends(require("investors", "r"))):
    to = to or today_str()
    frm = frm or fy_start(to)
    await audit(user, "investor_statement", "investors", iid, {"from": frm, "to": to})
    return Response(await S.investor_statement_pdf(iid, frm, to), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=investor-statement-{frm}-{to}.pdf"})
