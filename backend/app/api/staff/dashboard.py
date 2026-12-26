"""The staff home page figures."""
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends

from app.core.access import branch_filter, can, is_scoped, require, scope
from app.core.clock import IST, today_ist
from app.core.db import db
from app.services.customers import customer_counts_for_dashboard

router = APIRouter()


def _rng(frm, to):
    return {"$gte": frm or "0000", "$lte": (to or "9999") + "T23:59:59~"}


async def _sum(coll, match, field):
    r = await db[coll].aggregate([{"$match": match}, {"$group": {"_id": None, "t": {"$sum": f"${field}"}}}]).to_list(1)
    return round(r[0]["t"], 2) if r else 0.0


@router.get("/dashboard")
async def dashboard(frm: Optional[str] = None, to: Optional[str] = None, user=Depends(require("dashboard", "r"))):
    rng = _rng(frm, to)
    nowl = datetime.now(IST).strftime("%Y-%m-%dT%H:%M")
    t = today_ist()
    out = {"range": {"from": frm, "to": to}}
    bf = branch_filter(user)
    if can(user, "leads", "r"):
        lf = {"deleted": {"$ne": True}, **scope(user, "leads")}
        out["leads"] = {
            "new": await db.leads.count_documents({**lf, "created_at": rng}),
            "awaiting_followup": await db.leads.count_documents({**lf, "stage": {"$nin": ["won", "lost"]},
                                                                 "next_follow_up": {"$lt": nowl, "$ne": None}}),
            "qualified": await db.leads.count_documents({**lf, "stage": {"$in": ["qualified", "requirements", "matched",
                                                                                  "site_visit", "negotiation"]}}),
            "by_stage": {r["_id"]: r["n"] for r in await db.leads.aggregate(
                [{"$match": lf}, {"$group": {"_id": "$stage", "n": {"$sum": 1}}}]).to_list(20)},
            "by_source": [{"source": r["_id"], "leads": r["n"], "won": r["won"]} for r in await db.leads.aggregate(
                [{"$match": {**lf, "created_at": rng}}, {"$group": {"_id": "$source", "n": {"$sum": 1}, "won": {
                    "$sum": {"$cond": [{"$eq": ["$stage", "won"]}, 1, 0]}}}}]).to_list(20)],
        }
        vf = {**bf, **({"agent_id": user["id"]} if is_scoped(user, "leads") else {})}
        out["site_visits"] = {"scheduled": await db.site_visits.count_documents({**vf, "status": "scheduled"}),
                              "requested": await db.site_visits.count_documents({**vf, "status": "requested"}),
                              "completed": await db.site_visits.count_documents({**vf, "status": "completed",
                                                                                 "updated_at": rng})}
        staff = await db.leads.aggregate([{"$match": {**lf, "assigned_to": {"$ne": None}}}, {"$group": {
            "_id": "$assigned_to", "open": {"$sum": {"$cond": [{"$in": ["$stage", ["won", "lost"]]}, 0, 1]}},
            "won": {"$sum": {"$cond": [{"$eq": ["$stage", "won"]}, 1, 0]}}, "total": {"$sum": 1}}}]).to_list(200)
        names = {u["id"]: u["name"] for u in await db.users.find({}, {"_id": 0, "id": 1, "name": 1}).to_list(500)}
        out["staff"] = [{"name": names.get(s["_id"], "-"), "open": s["open"], "won": s["won"],
                         "conversion": round(100 * s["won"] / s["total"], 1) if s["total"] else 0} for s in staff]
    if can(user, "deals", "r"):
        df = {"deleted": {"$ne": True}, **scope(user, "deals")}
        out["deals"] = {"negotiating": await db.deals.count_documents({**df, "stage": {"$in": ["negotiation", "agreement", "closing"]}}),
                        "closed": await db.deals.count_documents({**df, "stage": "won", "closed_at": rng})}
    if can(user, "leases", "r") or can(user, "maintenance", "r"):
        soon = (t + timedelta(days=60)).isoformat()
        leases = await db.leases.find({**bf, "status": "active"}, {"_id": 0, "rent": 1, "mgmt_fee_pct": 1, "end_date": 1}).to_list(5000)
        out["pm"] = {"active_leases": len(leases),
                     "expiring_60d": sum(1 for x in leases if x["end_date"] <= soon),
                     "vacant": await db.properties.count_documents({**bf, "transaction": {"$in": ["rent", "lease"]}, "deleted": {"$ne": True},
                                                                    "occupancy": "vacant", "status": {"$in": ["published", "ready_to_market"]}}),
                     "open_work_orders": await db.work_orders.count_documents({**bf, "status": {"$in": ["open", "assigned", "in_progress"]}})}
    if can(user, "shortstay", "r"):
        bks = await db.bookings.find({**bf, "status": {"$nin": ["cancelled", "declined", "requested"]}, "check_in": _rng(frm, to)},
                                     {"_id": 0, "nights": 1, "gross": 1, "room_revenue": 1}).to_list(5000)
        nights = sum(b["nights"] for b in bks)
        out["shortstay"] = {"bookings": len(bks), "gross": round(sum(b.get("gross") or 0 for b in bks), 2),
                            "nights": nights, "adr": round(sum(b.get("room_revenue") or 0 for b in bks) / nights, 2) if nights else 0,
                            "needs_details": await db.bookings.count_documents({**bf, "needs_details": True, "status": {"$ne": "cancelled"}}),
                            "conflicts": await db.bookings.count_documents({**bf, "status": "conflict"}),
                            "requests": await db.bookings.count_documents({**bf, "status": "requested"})}
    if can(user, "finance", "r"):
        open_deals = await db.deals.find({**bf, "deleted": {"$ne": True}, "stage": {"$in": ["negotiation", "agreement", "closing"]}},
                                         {"_id": 0, "commission": 1}).to_list(5000)
        quoted = sum((d.get("commission") or {}).get("gross", 0) for d in open_deals
                     if d.get("commission") and not d["commission"].get("agreement_signed"))
        expected = sum(d["commission"]["gross"] for d in open_deals
                       if d.get("commission") and d["commission"].get("agreement_signed"))
        inv_m = {**bf, "status": {"$ne": "void"}, "issue_date": rng}
        invs = await db.invoices.find({**bf, "status": {"$nin": ["void"]}}, {"_id": 0}).to_list(10000)
        receivable = round(sum(i["total"] - i["paid"] - i.get("credited", 0) for i in invs), 2)
        overdue = round(sum(i["total"] - i["paid"] - i.get("credited", 0) for i in invs
                            if i["due_date"] < t.isoformat() and i["status"] in ("issued", "partially_paid")), 2)
        collected = await _sum("ledger_entries", {**bf, "ledger": "company", "direction": "in", "account": {"$regex": "^revenue:"},
                                                  "posted_at": rng}, "amount")
        reversed_rev = await _sum("ledger_entries", {**bf, "ledger": "company", "direction": "out", "account": {"$regex": "^revenue:"},
                                                     "posted_at": rng}, "amount")
        expenses = await _sum("ledger_entries", {**bf, "ledger": "company", "direction": "out", "account": {"$regex": "^(expense|refund)"},
                                                 "posted_at": rng}, "amount")
        by_service = await db.ledger_entries.aggregate([{"$match": {**bf, "ledger": "company", "account": {"$regex": "^revenue:"},
                                                                    "posted_at": rng}},
                                                        {"$group": {"_id": "$account", "t": {"$sum": {"$cond": [
                                                            {"$eq": ["$direction", "in"]}, "$amount", {"$multiply": ["$amount", -1]}]}}}}]).to_list(20)
        leases = await db.leases.find({**bf, "status": "active"}, {"_id": 0, "rent": 1, "mgmt_fee_pct": 1}).to_list(5000)
        trend = []
        for i in range(5, -1, -1):
            y, m = t.year, t.month - i
            while m <= 0:
                m += 12
                y -= 1
            key = f"{y}-{m:02d}"
            trend.append({"month": key,
                          "collected": await _sum("ledger_entries", {**bf, "ledger": "company", "direction": "in",
                                                                     "account": {"$regex": "^revenue:"}, "posted_at": {"$regex": f"^{key}"}}, "amount"),
                          "expenses": await _sum("ledger_entries", {**bf, "ledger": "company", "direction": "out",
                                                                    "account": {"$regex": "^expense"}, "posted_at": {"$regex": f"^{key}"}}, "amount")})
        out["finance"] = {
            "quoted_commission": round(quoted, 2), "expected_commission": round(expected, 2),
            "earned_commission": await _sum("deals", {**bf, "stage": "won", "closed_at": rng}, "final_commission"),
            "invoiced": await _sum("invoices", inv_m, "total"), "collected": round(collected - reversed_rev, 2),
            "receivables": receivable, "overdue_receivables": overdue, "expenses": expenses,
            "operating_cash_flow": round(collected - reversed_rev - expenses, 2),
            "monthly_recurring_mgmt": round(sum(x["rent"] * x["mgmt_fee_pct"] / 100 for x in leases), 2),
            "by_service": [{"service": r["_id"].split(":")[1], "amount": round(r["t"], 2)} for r in by_service],
            "trend": trend,
            "marketing_spend": await _sum("expenses", {**bf, "category": {"$regex": "^marketing", "$options": "i"}, "date": rng}, "amount"),
        }
    if can(user, "customers", "r"):
        out["customers"] = await customer_counts_for_dashboard(user)
    if can(user, "investors", "r"):
        inv = await db.investments.find({"status": "active"}, {"_id": 0, "amount": 1}).to_list(10000)
        out["investors"] = {"investors": await db.investors.count_documents({"deleted": {"$ne": True}}),
                            "active_investments": len(inv), "capital": round(sum(i.get("amount") or 0 for i in inv), 2)}
    return out
