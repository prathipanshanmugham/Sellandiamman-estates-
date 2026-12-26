"""The staff home page: what needs doing now, and how the period went."""
import asyncio
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from app.core.access import branch_filter, can, is_scoped, require, scope, staff_user
from app.core.cache import Cache
from app.core.clock import add_month, ist_now_str, moments_between, today_ist, today_str
from app.core.db import db
from app.domain.leads import OPEN_STAGES
from app.domain.money import r2
from app.services import figures as F
from app.services import today as T
from app.services.customers import customer_counts
from app.services.people import names_of

router = APIRouter()
_money = Cache(60, 200)
_todo = Cache(20, 500)


@router.get("/today")
async def today(user=Depends(staff_user)):
    """Everything waiting for this person, urgent things first."""
    return await T.todo(user)


@router.get("/today/counts")
async def today_counts(user=Depends(staff_user)):
    """The numbers on the menu, and unread notifications. Asked for every minute, so kept for a few seconds."""
    async def load():
        found, unread = await asyncio.gather(T.counts(user), db.notifications.count_documents({"user_id": user["id"], "read": False}))
        return {"counts": found, "unread": unread}
    return await _todo.fetch((user["id"], str(branch_filter(user))), load)


async def _groups(coll, match, by, **sums):
    rows = await db[coll].aggregate([{"$match": match}, {"$group": {"_id": f"${by}" if by else None, "n": {"$sum": 1}, **sums}}]).to_list(500)
    return {r["_id"]: r for r in rows}


async def _leads(user, when):
    mine = {"deleted": {"$ne": True}, **scope(user, "leads")}
    visits = {**branch_filter(user), **({"agent_id": user["id"]} if is_scoped(user, "leads") else {})}
    won = {"$sum": {"$cond": [{"$eq": ["$stage", "won"]}, 1, 0]}}
    closed = {"$sum": {"$cond": [{"$in": ["$stage", ["won", "lost"]]}, 1, 0]}}
    stages, sources, late, people, by_status, done = await asyncio.gather(
        _groups("leads", mine, "stage"), _groups("leads", {**mine, "created_at": when}, "source", won=won),
        db.leads.count_documents({**mine, "stage": {"$in": OPEN_STAGES}, "next_follow_up": {"$ne": None, "$lt": ist_now_str()}}),
        _groups("leads", {**mine, "assigned_to": {"$ne": None}}, "assigned_to", won=won, closed=closed),
        _groups("site_visits", {**visits, "status": {"$in": ["scheduled", "requested"]}}, "status"),
        db.site_visits.count_documents({**visits, "status": "completed", "updated_at": when}))
    names, n = await names_of(people), {k: v["n"] for k, v in stages.items()}
    return {"leads": {"new": sum(v["n"] for v in sources.values()), "awaiting_followup": late,
                      "qualified": sum(n.get(s, 0) for s in ("qualified", "requirements", "matched", "site_visit", "negotiation")), "by_stage": n,
                      "by_source": sorted(({"source": k, "leads": v["n"], "won": v["won"]} for k, v in sources.items()), key=lambda x: -x["leads"])},
            "site_visits": {"scheduled": by_status.get("scheduled", {}).get("n", 0), "requested": by_status.get("requested", {}).get("n", 0), "completed": done},
            "staff": sorted(({"name": names.get(k, "Former staff"), "open": v["n"] - v["closed"], "won": v["won"],
                              "conversion": round(100 * v["won"] / v["closed"], 1) if v["closed"] else 0} for k, v in people.items()), key=lambda x: -x["open"])}


async def _deals(user, when):
    mine = {"deleted": {"$ne": True}, **scope(user, "deals")}
    going, closed = await asyncio.gather(db.deals.count_documents({**mine, "stage": {"$in": ["negotiation", "agreement", "closing"]}}),
                                         db.deals.count_documents({**mine, "stage": "won", "closed_at": when}))
    return {"deals": {"negotiating": going, "closed": closed}}


async def _rentals(user):
    bf, soon = branch_filter(user), (today_ist() + timedelta(days=60)).isoformat()
    mine = {**(scope(user, "leases") if can(user, "leases", "r") else bf), "status": "active"}
    active, ending, vacant, jobs = await asyncio.gather(
        db.leases.count_documents(mine), db.leases.count_documents({**mine, "end_date": {"$lte": soon}}),
        db.properties.count_documents({**bf, "transaction": {"$in": ["rent", "lease"]}, "deleted": {"$ne": True}, "occupancy": "vacant",
                                       "status": {"$in": ["published", "ready_to_market"]}}),
        db.work_orders.count_documents({**bf, "status": {"$in": ["open", "assigned", "in_progress"]}}))
    return {"pm": {"active_leases": active, "expiring_60d": ending, "vacant": vacant, "open_work_orders": jobs}}


async def _stays(user, frm, to):
    bf = branch_filter(user)
    total, details, clashes, asked = await asyncio.gather(
        _groups("bookings", {**bf, "status": {"$in": list(F.ACTIVE_STAY)}, "check_in": {"$gte": frm, "$lte": to}}, None,
                nights={"$sum": "$nights"}, gross={"$sum": "$gross"}, room={"$sum": "$room_revenue"}),
        db.bookings.count_documents({**bf, "needs_details": True, "status": {"$in": [*F.ACTIVE_STAY, "conflict"]}}),
        db.bookings.count_documents({**bf, "status": "conflict"}), db.bookings.count_documents({**bf, "status": "requested"}))
    t = total.get(None) or {"n": 0, "nights": 0, "gross": 0, "room": 0}
    return {"shortstay": {"bookings": t["n"], "gross": r2(t["gross"]), "nights": t["nights"], "adr": r2(t["room"] / t["nights"]) if t["nights"] else 0,
                          "needs_details": details, "conflicts": clashes, "requests": asked}}


async def _finance(user, frm, to):
    bf = branch_filter(user)
    branches = [bf["branch_id"]] if isinstance(bf.get("branch_id"), str) else bf["branch_id"]["$in"] if bf else None

    async def load():
        now, trend = F.Period(frm, to), F.months_back(today_str(), 6)
        data, going, rents = await asyncio.gather(
            F.load(min(now.before().frm, trend[0].frm), branches),
            db.deals.find({**bf, "deleted": {"$ne": True}, "stage": {"$in": ["negotiation", "agreement", "closing"]}, "commission": {"$ne": None}},
                          {"_id": 0, "commission.gross": 1, "commission.agreement_signed": 1}).to_list(5000),
            db.leases.find({**bf, "status": "active"}, {"_id": 0, "rent": 1, "mgmt_fee_pct": 1}).to_list(20000))

        def work():
            g, before = F.figures(data, now), F.figures(data, now.before())
            months = [(p, F.figures(data, p)) for p in trend]
            signed = lambda want: r2(sum(d["commission"]["gross"] for d in going if bool(d["commission"].get("agreement_signed")) == want))  # noqa: E731
            return {"revenue": g["revenue"], "revenue_before": before["revenue"], "collected": g["collected"], "expenses": g["expenses"], "net": g["net"],
                    "operating_cash_flow": r2((g["collected"] or 0) - g["expenses"]), "receivables": g["receivables"], "overdue_receivables": g["overdue"],
                    "arrears": g["arrears"], "earned_commission": g["commission"], "quoted_commission": signed(False), "expected_commission": signed(True),
                    "monthly_recurring_mgmt": r2(sum(x["rent"] * float(x.get("mgmt_fee_pct") or 0) / 100 for x in rents)),
                    "by_service": [{"service": k, "amount": v} for k, v in g["by_service"].items() if v],
                    "marketing_spend": r2(sum(e["amount"] for e in data["expenses"] if now.day(e["date"]) and (e.get("category") or "").lower().startswith("marketing"))),
                    "trend": [{"month": p.frm[:7], "collected": x["collected"], "revenue": x["revenue"], "expenses": x["expenses"]} for p, x in months]}
        return await asyncio.to_thread(work)
    out = await _money.fetch((tuple(branches) if branches is not None else None, frm, to), load)
    billed = await _groups("invoices", {**bf, "status": {"$ne": "void"}, "issue_date": {"$gte": frm, "$lte": to}}, None, t={"$sum": "$total"})
    return {"finance": {**out, "invoiced": r2((billed.get(None) or {}).get("t"))}}


async def _investors():
    n, held = await asyncio.gather(db.investors.count_documents({"deleted": {"$ne": True}}),
                                   _groups("investments", {"status": "active", "reversed": {"$ne": True}}, None, t={"$sum": "$amount"}))
    h = held.get(None) or {"n": 0, "t": 0}
    return {"investors": {"investors": n, "active_investments": h["n"], "capital": r2(h["t"])}}


async def _customers(user):
    return {"customers": await customer_counts(user)}


@router.get("/dashboard")
async def dashboard(frm: Optional[str] = None, to: Optional[str] = None, user=Depends(require("dashboard", "r"))):
    """Figures for a period: this month unless other dates are given."""
    to = to or today_str()
    frm = frm or f"{to[:7]}-01"
    if frm > to:
        raise HTTPException(422, "The start date is after the end date")
    if frm < f"{add_month(today_str()[:7], -60)}-01":
        raise HTTPException(422, "Choose dates in the last five years")
    see, when = lambda m: can(user, m, "r"), moments_between(frm, to)
    parts = [(see("leads"), lambda: _leads(user, when)), (see("deals"), lambda: _deals(user, when)), (see("leases") or see("maintenance"), lambda: _rentals(user)),
             (see("shortstay"), lambda: _stays(user, frm, to)), (see("finance"), lambda: _finance(user, frm, to)), (see("customers"), lambda: _customers(user)),
             (see("investors"), _investors)]
    out = {"range": {"from": frm, "to": to}}
    for part in await asyncio.gather(*(make() for ok, make in parts if ok)):
        out.update(part)
    return out
