"""Investors, projects, money received and payouts."""
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.access import branch_filter, can, require
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.core.text import DATE, normalize_phone
from app.documents.pdf import inr
from app.domain.money import r2
from app.domain.returns import DIST_KINDS, KINDS, fy_start, holding_values, split_pro_rata, xirr
from app.services.customers import link_customer
from app.services.investors import get_investor_or_404, get_project_or_404, investor_statement_pdf, portfolio, project_book, value_series
from app.services.ledger import post_ledger
from app.services.logins import UserIn, create_account
from app.services.places import head_office_id

router = APIRouter()


class InvestorIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str
    email: Optional[str] = Field(None, max_length=120)
    kind: str = Field("individual", pattern=r"^(individual|huf|company|nri|trust)$")
    city: Optional[str] = Field(None, max_length=60)
    pan_last4: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9]{4}$")
    rm_id: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=2000)


@router.get("/investors")
async def list_investors(q: Optional[str] = None, user=Depends(require("investors", "r"))):
    f = {"deleted": {"$ne": True}}
    if q:
        rx = {"$regex": re.escape(q[:60]), "$options": "i"}
        f["$or"] = [{"name": rx}, {"phone": rx}, {"code": rx}]
    rows = await db.investors.find(f, {"_id": 0}).sort("created_at", -1).to_list(2000)
    for r in rows:
        _, totals, _ = await portfolio(r["id"])
        r["totals"] = totals
    return rows


@router.post("/investors")
async def new_investor(body: InvestorIn, user=Depends(require("investors", "w"))):
    phone = normalize_phone(body.phone)
    if await db.investors.find_one({"phone": phone, "deleted": {"$ne": True}}):
        raise HTTPException(409, "An investor with this mobile number already exists")
    i = {"id": new_id(), "code": await next_code("investor", "SE-I-"), **body.model_dump(), "phone": phone,
         "email": (body.email or "").strip().lower() or None, "pan_last4": (body.pan_last4 or "").upper() or None,
         "kyc_status": "pending", "branch_id": await head_office_id(), "created_by": user["id"], "created_at": now_iso(),
         "deleted": False}
    await db.investors.insert_one(dict(i))
    c = await link_customer("investors", i["id"], {"name": i["name"], "phone": phone, "email": i["email"], "types": ["investor"],
                                                   "city": body.city, "source": "investor"}, user)
    i["customer_id"] = c and c["id"]
    await audit(user, "investor_created", "investors", i["id"])
    return i


@router.get("/investors/{iid}")
async def get_investor(iid: str, user=Depends(require("investors", "r"))):
    i = await get_investor_or_404(iid)
    holdings, totals, _ = await portfolio(iid)
    i.update({"holdings": holdings, "totals": totals,
              "distributions": await db.distributions.find({"investor_id": iid}, {"_id": 0}).sort("date", -1).to_list(2000),
              "series": await value_series(iid)})
    if can(user, "users", "r"):
        i["portal_users"] = await db.users.find({"investor_id": iid, "role": "investor"},
                                                {"_id": 0, "id": 1, "email": 1, "active": 1, "last_login": 1}).to_list(5)
    if i.get("rm_id"):
        rm = await db.users.find_one({"id": i["rm_id"]}, {"_id": 0, "name": 1, "phone": 1})
        i["rm"] = rm
    return i


@router.patch("/investors/{iid}")
async def edit_investor(iid: str, body: dict, user=Depends(require("investors", "w"))):
    i = await get_investor_or_404(iid)
    upd = {k: body[k] for k in ("name", "email", "kind", "city", "pan_last4", "rm_id", "notes", "kyc_status") if k in body}
    if upd.get("kyc_status") and upd["kyc_status"] not in ("pending", "verified", "rejected"):
        raise HTTPException(422, "Unknown KYC status")
    if upd.get("kyc_status") == "verified" and not can(user, "investors", "a"):
        raise HTTPException(403, "A director marks KYC as verified")
    if upd.get("pan_last4") and not re.fullmatch(r"[A-Za-z0-9]{4}", upd["pan_last4"]):
        raise HTTPException(422, "Enter only the last 4 characters of the PAN")
    await db.investors.update_one({"id": iid}, {"$set": upd})
    await audit(user, "investor_updated", "investors", iid, upd)
    return {**i, **upd}


@router.post("/investors/{iid}/portal-invite")
async def investor_invite(iid: str, body: dict, user=Depends(require("investors", "w"))):
    i = await get_investor_or_404(iid)
    email = (body.get("email") or i.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(422, "Add the investor's email address first")
    out = await create_account(UserIn(email=email, name=i["name"][:100], role="investor", investor_id=iid, phone=i.get("phone")), user)
    if not i.get("email"):
        await db.investors.update_one({"id": iid}, {"$set": {"email": email}})
    await audit(user, "investor_portal_invited", "investors", iid, {"email": email})
    return out


class ProjectIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    kind: str
    city: str = Field(min_length=2, max_length=60)
    locality: Optional[str] = Field(None, max_length=80)
    property_ids: List[str] = []
    branch_id: Optional[str] = None
    target_raise: float = Field(gt=0)
    min_ticket: float = Field(0, ge=0)
    target_irr_pct: Optional[float] = Field(None, ge=0, le=100)
    expected_yield_pct: Optional[float] = Field(None, ge=0, le=100)
    start_date: str = Field(pattern=DATE)
    horizon_months: int = Field(36, ge=1, le=600)
    description: Optional[str] = Field(None, max_length=5000)
    cover_image: Optional[str] = Field(None, max_length=300)
    status: str = Field("open", pattern=r"^(open|funded|operating|exiting|exited)$")


@router.get("/inv-projects")
async def list_projects(user=Depends(require("investors", "r"))):
    rows = await db.inv_projects.find({"deleted": {"$ne": True}, **branch_filter(user)}, {"_id": 0}).sort("created_at", -1).to_list(500)
    for p in rows:
        _, inv, dist = await project_book(p["id"])
        vals, capital, value = holding_values(p, inv, dist)
        flows = [f for v in vals.values() for f in v["flows"]]
        p.update({"raised": r2(sum(i["amount"] for i in inv)), "capital": r2(capital), "current_value": r2(value),
                  "investors": len({i["investor_id"] for i in inv if i["status"] == "active"}),
                  "distributed": r2(sum(d["gross"] for d in dist)), "xirr": xirr(flows)})
    return rows


@router.post("/inv-projects")
async def new_project(body: ProjectIn, user=Depends(require("investors", "w"))):
    if body.kind not in KINDS:
        raise HTTPException(422, "Unknown project type")
    p = {"id": new_id(), "code": await next_code("inv_project", "SE-PR-", 3), **body.model_dump(),
         "branch_id": body.branch_id or await head_office_id(), "valuations": [], "updates": [], "created_by": user["id"],
         "created_at": now_iso(), "deleted": False}
    await db.inv_projects.insert_one(dict(p))
    await audit(user, "project_created", "investors", p["id"], {"name": body.name})
    return p


@router.get("/inv-projects/{pid}")
async def get_project(pid: str, user=Depends(require("investors", "r"))):
    p = await get_project_or_404(pid)
    _, inv, dist = await project_book(pid)
    vals, capital, value = holding_values(p, inv, dist)
    names = {i["id"]: i["name"] for i in await db.investors.find({"id": {"$in": [x["investor_id"] for x in inv]}}, {"_id": 0, "id": 1, "name": 1}).to_list(1000)}
    p["investments"] = [{**i, "investor_name": names.get(i["investor_id"]), **{k: v for k, v in vals[i["id"]].items() if k != "flows"}} for i in inv]
    p["distributions"] = sorted([{**d, "investor_name": names.get(d["investor_id"])} for d in dist], key=lambda d: d["date"], reverse=True)
    flows = [f for v in vals.values() for f in v["flows"]]
    p["totals"] = {"raised": r2(sum(i["amount"] for i in inv)), "capital": r2(capital), "current_value": r2(value),
                   "distributed": r2(sum(d["gross"] for d in dist)), "xirr": xirr(flows),
                   "investors": len({i["investor_id"] for i in inv if i["status"] == "active"})}
    p["properties"] = await db.properties.find({"id": {"$in": p.get("property_ids") or []}}, {"_id": 0, "id": 1, "code": 1, "title": 1, "status": 1}).to_list(50)
    return p


@router.patch("/inv-projects/{pid}")
async def edit_project(pid: str, body: dict, user=Depends(require("investors", "w"))):
    p = await get_project_or_404(pid)
    allowed = ["name", "kind", "city", "locality", "property_ids", "target_raise", "min_ticket", "target_irr_pct",
               "expected_yield_pct", "horizon_months", "description", "cover_image", "status"]
    upd = {k: body[k] for k in allowed if k in body}
    try:
        ProjectIn(**{**p, **upd})
    except Exception:
        raise HTTPException(422, "Check the project details")
    await db.inv_projects.update_one({"id": pid}, {"$set": upd})
    await audit(user, "project_updated", "investors", pid, upd)
    return {**p, **upd}


class ValuationIn(BaseModel):
    date: str = Field(pattern=DATE)
    value: float = Field(gt=0)
    note: Optional[str] = Field(None, max_length=300)
    method: str = Field("internal", pattern=r"^(internal|valuer|sale_offer|guideline)$")


@router.post("/inv-projects/{pid}/valuations")
async def add_valuation(pid: str, body: ValuationIn, user=Depends(require("investors", "w"))):
    await get_project_or_404(pid)
    if body.date > today_ist().isoformat():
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
    p = await get_project_or_404(pid)
    u = {"id": new_id(), **body.model_dump(), "by": user["name"], "at": now_iso()}
    await db.inv_projects.update_one({"id": pid}, {"$push": {"updates": u}})
    holders = {i["investor_id"] for i in await db.investments.find({"project_id": pid, "status": "active"}, {"_id": 0, "investor_id": 1}).to_list(5000)}
    users = await db.users.find({"role": "investor", "investor_id": {"$in": list(holders)}, "active": True}, {"_id": 0, "id": 1}).to_list(5000)
    await notify([x["id"] for x in users], f"Update: {p['name']}", body.title, "/investor/updates", dedupe=f"pu:{u['id']}")
    await audit(user, "project_update_posted", "investors", pid, {"title": body.title})
    return u


class InvestmentIn(BaseModel):
    investor_id: str
    project_id: str
    amount: float = Field(gt=0)
    date: str = Field(pattern=DATE)
    method: str = Field("bank_transfer", pattern=r"^(bank_transfer|cheque|upi|other)$")
    reference: str = Field(min_length=3, max_length=80)
    notes: Optional[str] = Field(None, max_length=500)


@router.post("/investments")
async def add_investment(body: InvestmentIn, user=Depends(require("investors", "w"))):
    inv = await get_investor_or_404(body.investor_id)
    p = await get_project_or_404(body.project_id)
    if p["status"] in ("exiting", "exited"):
        raise HTTPException(422, "This project is no longer taking money")
    if body.amount < (p.get("min_ticket") or 0):
        raise HTTPException(422, f"The minimum for this project is {inr(p['min_ticket'])}")
    if body.date > today_ist().isoformat():
        raise HTTPException(422, "Record money when it has been received")
    if await db.investments.find_one({"reference": body.reference, "project_id": p["id"]}):
        raise HTTPException(409, "A payment with this reference is already recorded")
    m = {"id": new_id(), "code": await next_code("investment", "SE-IV-", 5), **body.model_dump(), "project_name": p["name"],
         "investor_name": inv["name"], "status": "active", "exit_date": None, "exit_amount": None,
         "created_by": user["id"], "created_at": now_iso()}
    await db.investments.insert_one(dict(m))
    await post_ledger("investor_funds", "in", body.amount, "investment", m["id"], f"Capital from {inv['name']} for {p['name']}",
                      user, inv["id"], "investor_capital", p.get("branch_id"))
    await audit(user, "investment_recorded", "investors", m["id"], {"amount": body.amount, "project": p["code"]})
    return m


class DistributeIn(BaseModel):
    date: str = Field(pattern=DATE)
    kind: str
    amount: float = Field(gt=0)
    tds_pct: float = Field(0, ge=0, le=40)
    period: Optional[str] = Field(None, max_length=40)
    reference: Optional[str] = Field(None, max_length=80)


@router.post("/inv-projects/{pid}/distribute")
async def distribute(pid: str, body: DistributeIn, user=Depends(require("investors", "w"))):
    p = await get_project_or_404(pid)
    if body.kind not in DIST_KINDS:
        raise HTTPException(422, "Unknown payout type")
    if body.date > today_ist().isoformat():
        raise HTTPException(422, "Record a payout on or after the day it is paid")
    active = [i for i in await db.investments.find({"project_id": pid, "status": "active", "date": {"$lte": body.date}},
                                                   {"_id": 0}).sort("date", 1).to_list(5000)]
    if not active:
        raise HTTPException(422, "No investors held this project on that date")
    batch = new_id()
    rows = []
    for i, part in split_pro_rata(body.amount, active):
        tds = r2(part * body.tds_pct / 100)
        d = {"id": new_id(), "code": await next_code("distribution", "SE-DS-", 5), "batch_id": batch, "project_id": pid,
             "project_name": p["name"], "investor_id": i["investor_id"], "investment_id": i["id"], "date": body.date,
             "kind": body.kind, "gross": part, "tds": tds, "net": r2(part - tds), "period": body.period,
             "reference": body.reference, "created_by": user["id"], "created_at": now_iso()}
        await db.distributions.insert_one(dict(d))
        await post_ledger("investor_funds", "out", d["net"], "distribution", d["id"],
                          f"{body.kind.replace('_', ' ').title()} {body.period or body.date} to {i['investor_name']} ({p['name']})",
                          user, i["investor_id"], f"investor_{body.kind}", p.get("branch_id"))
        if tds:
            await post_ledger("investor_funds", "out", tds, "distribution", d["id"], f"TDS withheld {i['investor_name']} ({p['name']})",
                              user, i["investor_id"], "tds_payable", p.get("branch_id"))
        rows.append(d)
    users = await db.users.find({"role": "investor", "investor_id": {"$in": [r["investor_id"] for r in rows]}, "active": True},
                                {"_id": 0, "id": 1, "investor_id": 1}).to_list(5000)
    for u in users:
        mine = next(r for r in rows if r["investor_id"] == u["investor_id"])
        await notify([u["id"]], f"Payout from {p['name']}", f"{inr(mine['net'])} ({body.period or body.date})", "/investor/payouts",
                     dedupe=f"dist:{mine['id']}")
    await audit(user, "distribution_posted", "investors", pid, {"amount": body.amount, "investors": len(rows), "kind": body.kind})
    return {"batch_id": batch, "rows": rows}


class ExitIn(BaseModel):
    date: str = Field(pattern=DATE)
    amount: float = Field(ge=0)
    reference: str = Field(min_length=3, max_length=80)


@router.post("/investments/{mid}/exit")
async def exit_investment(mid: str, body: ExitIn, user=Depends(require("investors", "a"))):
    m = await db.investments.find_one({"id": mid}, {"_id": 0})
    if not m:
        raise HTTPException(404, "Investment not found")
    if m["status"] != "active":
        raise HTTPException(409, "Already exited")
    if body.date < m["date"]:
        raise HTTPException(422, "The exit date is before the investment date")
    p = await get_project_or_404(m["project_id"])
    await db.investments.update_one({"id": mid}, {"$set": {"status": "exited", "exit_date": body.date, "exit_amount": body.amount,
                                                           "exit_reference": body.reference}})
    await post_ledger("investor_funds", "out", body.amount, "investment", mid, f"Exit paid to {m['investor_name']} ({p['name']})",
                      user, m["investor_id"], "investor_exit", p.get("branch_id"))
    await audit(user, "investment_exited", "investors", mid, {"amount": body.amount})
    return {"ok": True}


@router.get("/investors/{iid}/statement.pdf")
async def investor_statement(iid: str, frm: Optional[str] = None, to: Optional[str] = None,
                             user=Depends(require("investors", "r"))):
    to = to or today_ist().isoformat()
    frm = frm or fy_start(to)
    await audit(user, "investor_statement", "investors", iid, {"from": frm, "to": to})
    return Response(await investor_statement_pdf(iid, frm, to), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=investor-statement-{frm}-{to}.pdf"})
