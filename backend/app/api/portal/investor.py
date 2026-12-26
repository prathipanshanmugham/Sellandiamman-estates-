"""Investor portal: holdings, payouts, statement and news. Internal notes never leave the office."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app.core.access import investor_user
from app.core.audit import audit
from app.core.clock import today_str
from app.core.db import db
from app.domain.returns import fy_start
from app.services.investors import LIVE, get_investor_or_404, investor_statement_pdf, portfolio, value_series

router = APIRouter()

HOLDING = ("id", "code", "project_id", "project_name", "amount", "date", "method", "status", "exit_date", "exit_amount", "share_pct", "current_value",
           "distributions", "net_distributions", "tds", "gain", "xirr", "project")
PROJECT = ("id", "code", "name", "kind", "city", "locality", "description", "status", "start_date", "horizon_months", "target_irr_pct",
           "expected_yield_pct", "cover_image")
PAYOUT = {"_id": 0, "id": 1, "code": 1, "project_id": 1, "project_name": 1, "investment_id": 1, "date": 1, "kind": 1, "gross": 1, "tds": 1, "net": 1, "period": 1,
          "reference": 1}


def _pick(row, fields):
    return {k: row.get(k) for k in fields}


def _updates(p):
    return [{**_pick(u, ("id", "title", "body", "at")), "project_name": p["name"], "project_id": p["id"]} for u in p.get("updates") or []]


async def _payouts(f, n):
    return await db.distributions.find({**f, **LIVE}, PAYOUT).sort("date", -1).to_list(n)


@router.get("/investor/overview")
async def portal_overview(user=Depends(investor_user)):
    iid = user["investor_id"]
    i = await get_investor_or_404(iid)
    holdings, totals, own = await portfolio(iid)
    news = sorted((u for p, _, _ in own.values() for u in _updates(p)), key=lambda u: u["at"], reverse=True)
    rm = await db.users.find_one({"id": i.get("rm_id"), "active": True}, {"_id": 0, "name": 1, "phone": 1, "email": 1, "whatsapp": 1}) if i.get("rm_id") else None
    return {"investor": _pick(i, ("code", "name", "kind", "kyc_status")), "totals": totals, "holdings": [_pick(h, HOLDING) for h in holdings],
            "series": value_series(iid, own), "updates": news[:10], "recent_payouts": await _payouts({"investor_id": iid}, 6), "rm": rm}


@router.get("/investor/payouts")
async def portal_payouts(user=Depends(investor_user)):
    return await _payouts({"investor_id": user["investor_id"]}, 5000)


@router.get("/investor/holdings/{mid}")
async def portal_holding(mid: str, user=Depends(investor_user)):
    holdings, _, own = await portfolio(user["investor_id"])
    h = next((x for x in holdings if x["id"] == mid), None)
    if not h:
        raise HTTPException(404, "Holding not found")
    p, _, _ = own[h["project_id"]]
    return {**_pick(h, HOLDING), "payouts": await _payouts({"investment_id": mid}, 2000),
            "project": {**_pick(p, PROJECT), "updates": _updates(p),
                        "valuations": [_pick(v, ("date", "value", "method")) for v in p.get("valuations") or []]}}


@router.get("/investor/updates")
async def portal_updates(user=Depends(investor_user)):
    _, _, own = await portfolio(user["investor_id"])
    posts = await db.posts.find({"audience": "investors", "status": "published", "deleted": {"$ne": True}},
                                {"_id": 0, "id": 1, "title": 1, "excerpt": 1, "body": 1, "published_at": 1, "cover_image": 1}).sort("published_at", -1).to_list(50)
    out = [u for p, _, _ in own.values() for u in _updates(p)]
    out += [{"id": x["id"], "title": x["title"], "body": x.get("body"), "at": x.get("published_at"), "project_name": "Company news"} for x in posts]
    return sorted(out, key=lambda u: u.get("at") or "", reverse=True)


@router.get("/investor/statement.pdf")
async def portal_statement(frm: Optional[str] = None, to: Optional[str] = None, user=Depends(investor_user)):
    to = min(to or today_str(), today_str())
    frm = frm or fy_start(to)
    await audit(user, "portal_statement_download", "investors", user["investor_id"], {"from": frm, "to": to})
    return Response(await investor_statement_pdf(user["investor_id"], frm, to), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=statement-{frm}-{to}.pdf"})
