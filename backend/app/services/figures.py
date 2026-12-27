"""Business figures. One set of definitions for the staff home page, the CEO dashboard and its reports:

revenue    brokerage we keep on deals closed (after shares promised to others), our fee on rent received, our fee on
           stays that ended, and marketing or other invoices when they are paid (without GST)
expenses   company expenses, and repairs the company paid for, on the day they were finished
collected  the same revenue as it reached the company's own ledger

Everything is read once for the whole stretch of time needed and sorted by branch; each period and branch is then
worked out from that."""
import asyncio
from datetime import date, datetime, timedelta
from statistics import median

from fastapi import HTTPException

from app.core.access import allowed_branches, can
from app.core.cache import Cache
from app.core.clock import day_start, today_str
from app.core.db import db
from app.core.settings import get_settings
from app.core.text import same_text
from app.domain.health import PILLARS, combine, grade_for, metrics, pct, status_for
from app.domain.money import r2

_ready = Cache(60, 200)
ACTIVE_STAY = ("completed", "checked_in", "confirmed")


def _d(s):
    return date.fromisoformat(s[:10])


def shift(day, n):
    return (_d(day) + timedelta(days=n)).isoformat()


class Period:
    """Days from..to in India, and the same as stored moments."""

    def __init__(self, frm, to):
        self.frm, self.to = frm, to
        self.start, self.end = day_start(frm), day_start(shift(to, 1))
        self.days = (_d(to) - _d(frm)).days + 1

    def day(self, v):
        return bool(v) and self.frm <= v[:10] <= self.to

    def moment(self, v):
        return bool(v) and self.start <= v < self.end

    def before(self):
        return Period(shift(self.frm, -self.days), shift(self.frm, -1))


# ---------------- Reading ----------------
async def _rows(coll, f, fields):
    return await db[coll].find(f, {"_id": 0, **dict.fromkeys(fields, 1)}).to_list(None)


async def load(start, branches=None):
    """Everything that can matter from a day on, for the branches given (None = all): only the fields that are used."""
    at, br = day_start(start), {} if branches is None else {"branch_id": {"$in": branches}}
    alive = {**br, "deleted": {"$ne": True}}
    names = ("properties", "deals", "leases", "rents", "bookings", "leads", "work_orders", "expenses", "invoices", "payments", "visits", "ledger", "answers")
    got = await asyncio.gather(
        _rows("properties", alive, ("id", "branch_id", "transaction", "service_type", "status", "occupancy", "published_at", "authorization.expiry")),
        _rows("deals", {**alive, "$or": [{"created_at": {"$gte": at}}, {"closed_at": {"$gte": at}}]},
              ("id", "branch_id", "property_id", "lead_id", "stage", "closed_at", "created_at", "final_commission", "company_net_commission")),
        _rows("leases", br, ("id", "branch_id", "property_id", "status", "schedule.due_date", "schedule.amount", "schedule.paid")),
        _rows("rent_payments", {**br, "date": {"$gte": start}, "reversed": {"$ne": True}}, ("branch_id", "property_id", "lease_id", "date", "amount", "mgmt_fee_pct")),
        _rows("bookings", {**br, "check_out": {"$gte": start}}, ("branch_id", "property_id", "status", "check_in", "check_out", "nights", "gross", "room_revenue",
                                                                "management_fee", "kept_amount")),
        _rows("leads", {**alive, "$or": [{"created_at": {"$gte": at}}, {"closed_at": {"$gte": at}}]},
              ("id", "branch_id", "property_id", "created_at", "closed_at", "stage", "preferred_locations")),
        _rows("work_orders", {**br, "$or": [{"completed_on": {"$gte": start}}, {"status": {"$in": ["open", "assigned", "in_progress"]}}]},
              ("branch_id", "property_id", "status", "charge_to", "actual_cost", "completed_on", "due_date", "created_at")),
        _rows("expenses", {**br, "date": {"$gte": start}, "paid_from": {"$ne": "owner_funds"}, "reversed": {"$ne": True}}, ("branch_id", "property_id", "date", "amount", "category")),
        _rows("invoices", {**br, "status": {"$in": ["issued", "partially_paid", "paid"]}}, ("id", "branch_id", "type", "deal_id", "status", "total", "subtotal", "paid", "credited", "due_date")),
        _rows("payments", {"date": {"$gte": start}, "reversed": {"$ne": True}}, ("invoice_id", "date", "amount")),
        _rows("site_visits", {**br, "status": "completed", "updated_at": {"$gte": at}}, ("branch_id", "property_id", "lead_id", "updated_at")),
        db.ledger_entries.aggregate([{"$match": {**br, "ledger": "company", "account": {"$regex": "^revenue:"}, "day": {"$gte": start}}},
                                     {"$group": {"_id": {"b": "$branch_id", "d": "$day", "way": "$direction"}, "t": {"$sum": "$amount"}}}]).to_list(None),
        db.lead_activities.aggregate([{"$match": {"created_at": {"$gte": at}, "kind": {"$nin": ["created", "duplicate_enquiry", "assigned"]}, "user_id": {"$ne": None}}},
                                      {"$group": {"_id": "$lead_id", "at": {"$min": "$created_at"}}}]).to_list(None))
    data = dict(zip(names, got, strict=True))
    data["ledger"] = [{"branch_id": x["_id"]["b"], "day": x["_id"]["d"], "amount": x["t"] if x["_id"]["way"] == "in" else -x["t"]} for x in data["ledger"]]
    data["answers"] = {x["_id"]: x["at"] for x in data["answers"]}
    inv = {i["id"]: i for i in data["invoices"]}
    data["payments"] = [{**p, "branch_id": inv[p["invoice_id"]].get("branch_id"), "invoice": inv[p["invoice_id"]]} for p in data["payments"] if p["invoice_id"] in inv]
    return data


def by_branch(data):
    """The same data split once by branch, so the comparison between branches does not go through everything again."""
    out = {}
    for name, rows in data.items():
        if name == "answers":
            continue
        for r in rows:
            out.setdefault(r.get("branch_id"), {}).setdefault(name, []).append(r)
    for part in out.values():
        for name in data:
            part.setdefault(name, data["answers"] if name == "answers" else [])
    return out


async def in_place(data, city, locality):
    """Only what belongs to homes in a town or locality."""
    town, loc = (city or "").strip().lower(), (locality or "").strip().lower()
    if not town and not loc:
        return data, False
    f = {**({"city": same_text(town)} if town else {}), **({"locality": same_text(loc)} if loc else {})}
    ids = set(await db.properties.distinct("id", f))

    def fits(name, r):
        if name == "properties":
            return r["id"] in ids
        if name == "leads" and r.get("property_id") not in ids:
            return (loc or town) in (r.get("preferred_locations") or "").lower()
        return r.get("property_id") in ids
    return {k: v if k == "answers" else [] if k in ("payments", "ledger", "invoices") else [r for r in v if fits(k, r)] for k, v in data.items()}, True


# ---------------- Working out ----------------
def _open_amount(i):
    return i["total"] - i["paid"] - (i.get("credited") or 0)


def _without_gst(p):
    i = p["invoice"]
    return p["amount"] * (i.get("subtotal") or i["total"]) / i["total"] if i.get("total") else p["amount"]


def _nights(b, p):
    return max(0, (min(_d(b["check_out"]), _d(p.to) + timedelta(days=1)) - max(_d(b["check_in"]), _d(p.frm))).days)


def figures(data, p, located=False):
    """Every figure for one period."""
    today = today_str()
    won = [d for d in data["deals"] if d["stage"] == "won" and p.moment(d.get("closed_at"))]
    paid = [x for x in data["payments"] if p.day(x["date"])]
    loose = sum(_without_gst(x) for x in paid if x["invoice"]["type"] == "brokerage" and not x["invoice"].get("deal_id"))  # brokerage billed without a deal
    brokerage = sum(d.get("company_net_commission") if d.get("company_net_commission") is not None else d.get("final_commission") or 0 for d in won) + loose
    rents = [r for r in data["rents"] if p.day(r["date"])]
    management = sum(r["amount"] * float(r.get("mgmt_fee_pct") or 0) / 100 for r in rents)
    shortstay = sum(b.get("management_fee") or 0 for b in data["bookings"]
                    if p.day(b["check_out"]) and (b["status"] == "completed" or (b["status"] in ("no_show", "cancelled") and b.get("kept_amount"))))
    other = sum(_without_gst(x) for x in paid if x["invoice"]["type"] in ("marketing", "other"))
    revenue = r2(brokerage + management + shortstay + other)
    spent = sum(e["amount"] for e in data["expenses"] if p.day(e["date"]))
    repairs = [w for w in data["work_orders"] if p.day(w.get("completed_on"))]
    spent += sum(w.get("actual_cost") or 0 for w in repairs if w.get("charge_to") == "company")
    owed = [i for i in data["invoices"] if i["status"] in ("issued", "partially_paid")]
    due = got = late = 0.0
    for ls in data["leases"]:
        for m in ls.get("schedule") or []:
            if m["due_date"] > today:
                continue
            if m["paid"] < m["amount"]:
                late += m["amount"] - m["paid"] if m["due_date"] < today else 0
            if p.day(m["due_date"]):
                due += m["amount"]
                got += min(m["paid"], m["amount"])
    new = [ld for ld in data["leads"] if p.moment(ld["created_at"])]
    closed = [ld for ld in data["leads"] if ld["stage"] in ("won", "lost") and p.moment(ld.get("closed_at"))]
    waits = [max(0.0, (datetime.fromisoformat(data["answers"][ld["id"]]) - datetime.fromisoformat(ld["created_at"])).total_seconds() / 3600)
             for ld in new if ld["id"] in data["answers"]]
    managed = [x for x in data["properties"] if x.get("transaction") in ("rent", "lease") and x.get("service_type") == "management" and x["status"] not in ("inactive", "archived")]
    homes = [x for x in data["properties"] if x.get("transaction") == "short_stay" and x["status"] not in ("inactive", "archived", "draft")]
    live = [x for x in data["properties"] if x["status"] == "published"]
    soon, old = shift(today, 30), day_start(shift(today, -90))
    stays = [b for b in data["bookings"] if b["status"] in ACTIVE_STAY]
    arrivals = [b for b in stays if p.day(b["check_in"])]
    jobs = [w for w in data["work_orders"] if w["status"] in ("open", "assigned", "in_progress")]
    nights = sum(b["nights"] for b in arrivals)
    visited = [v for v in data["visits"] if p.moment(v["updated_at"])]
    visitors, dealt = {v["lead_id"] for v in visited if v.get("lead_id")}, {d.get("lead_id") for d in data["deals"]}
    return {
        "revenue": revenue, "by_service": {"brokerage": r2(brokerage), "management": r2(management), "shortstay": r2(shortstay), "other": r2(other)},
        "expenses": r2(spent), "net": r2(revenue - spent), "collected": None if located else r2(sum(e["amount"] for e in data["ledger"] if p.day(e["day"]))),
        "receivables": r2(sum(map(_open_amount, owed))), "overdue": r2(sum(_open_amount(i) for i in owed if i["due_date"] < today)),
        "rent_due": r2(due), "rent_paid": r2(got), "arrears": r2(late), "rent_collected": r2(sum(r["amount"] for r in rents)),
        "new_leads": len(new), "closed_leads": len(closed), "won_leads": sum(ld["stage"] == "won" for ld in closed),
        "first_response_h": round(median(waits), 1) if waits else None, "visits_done": len(visited),
        "visitors": len(visitors), "visitors_with_deal": len(visitors & dealt),
        "deals_new": sum(p.moment(d["created_at"]) for d in data["deals"]), "deals_won": len(won), "commission": r2(brokerage),
        "managed": len(managed), "occupied": sum(x.get("occupancy") == "occupied" for x in managed), "units": len(homes),
        "ss_available": len(homes) * p.days, "ss_nights": sum(_nights(b, p) for b in stays), "ss_bookings": len(arrivals),
        "ss_gross": r2(sum(b["gross"] or 0 for b in arrivals)), "ss_adr": r2(sum(b.get("room_revenue") or 0 for b in arrivals) / nights) if nights else 0,
        "published": len(live), "stale": sum((x.get("published_at") or "9") < old for x in live),
        "auth_bad": sum(((x.get("authorization") or {}).get("expiry") or "0") < soon for x in live), "wo_done": len(repairs),
        "wo_on_time": sum(w["completed_on"] <= (w.get("due_date") or shift(w["created_at"], 7)) for w in repairs),
        "wo_open_overdue": sum((w.get("due_date") or "9") < today for w in jobs), "active_leases": sum(x["status"] == "active" for x in data["leases"]),
        "listings_total": len(data["properties"])}


def months_back(to, n):
    """The last n months as periods, the last one ending on `to`."""
    first, out = _d(to).replace(day=1), []
    for _ in range(n):
        last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        out.append(Period(first.isoformat(), min(last.isoformat(), to)))
        first = (first - timedelta(days=1)).replace(day=1)
    return out[::-1]


# ---------------- The CEO view ----------------
async def _compliance():
    admins, with2, inv, kyc = await asyncio.gather(
        db.users.count_documents({"role": {"$in": ["super_admin", "director"]}, "active": True}),
        db.users.count_documents({"role": {"$in": ["super_admin", "director"]}, "active": True, "mfa_enabled": True}),
        db.investors.count_documents({"deleted": {"$ne": True}}), db.investors.count_documents({"deleted": {"$ne": True}, "kyc_status": "verified"}))
    return {"admins": admins, "admins_2step": with2, "investors": inv, "investors_kyc": kyc}


def _target(settings, branches):
    monthly = {k: float(v or 0) for k, v in ((settings.get("targets") or {}).get("monthly_revenue") or {}).items()}
    if branches is None and monthly.get("all"):
        return monthly["all"]
    return sum(v for k, v in monthly.items() if k != "all" and (branches is None or k in branches))


def _score(cur, prev, comp, target, days, weights):
    rows = metrics(cur, prev, comp, target or None, days)
    score, pillars = combine([{"key": k, "label": label, "weight": weights[k], "metrics": [m for m in rows if m["pillar"] == k]} for k, label, _ in PILLARS])
    return score, pillars, rows


def _view_of(user, branch):
    allowed = allowed_branches(user)
    if branch and branch != "all":
        if allowed is not None and branch not in allowed:
            raise HTTPException(403, "You can only see your own branches")
        return [branch]
    return allowed


async def ceo(user, frm, to, branch=None, city=None, locality=None):
    """The whole CEO dashboard. Kept for a minute, so moving between its tabs and downloads does not work it out again."""
    branches, investors = _view_of(user, branch), can(user, "investors", "r")
    key = (tuple(sorted(branches)) if branches is not None else None, frm, to, (city or "").lower(), (locality or "").lower(), investors)
    out = await _ready.fetch(key, lambda: _ceo(branches, frm, to, city, locality, investors))
    return {**out, "filters": {"branch": branch or "all", "city": city, "locality": locality}}


async def _ceo(branches, frm, to, city, locality, investors):
    now = Period(frm, to)
    before = now.before()
    earlier, trend = before.before(), months_back(to, 6)
    data, comp, settings, names = await asyncio.gather(
        load(min(earlier.frm, trend[0].frm), branches), _compliance(), get_settings(),
        db.branches.find({"active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1}).sort("order", 1).to_list(200))
    data, located = await in_place(data, city, locality)
    weights = {k: int((settings.get("health_weights") or {}).get(k, w)) for k, _, w in PILLARS}

    def work():
        cur, prev, old = (figures(data, p, located) for p in (now, before, earlier))
        target = _target(settings, branches)
        score, pillars, rows = _score(cur, prev, comp, target, now.days, weights)
        prev_score, _, _ = _score(prev, old, comp, target, now.days, weights)
        fix = sorted((m for m in rows if m["score"] is not None and m["score"] < 75), key=lambda m: -(100 - m["score"]) * weights[m["pillar"]])[:6]
        months = [(p, figures(data, p, located)) for p in trend]
        league, parts = [], by_branch(data)
        empty = {name: data["answers"] if name == "answers" else [] for name in data}
        for b in names:
            if branches is not None and b["id"] not in branches:
                continue
            part = parts.get(b["id"], empty)
            k, k_prev = figures(part, now, located), figures(part, before, located)
            s, _, _ = _score(k, k_prev, comp, _target(settings, [b["id"]]), now.days, weights)
            league.append({"branch_id": b["id"], "branch": b["name"], "score": s, "grade": grade_for(s), "revenue": k["revenue"], "net": k["net"],
                           "new_leads": k["new_leads"], "deals_won": k["deals_won"], "conversion": pct(k["won_leads"], k["closed_leads"]),
                           "occupancy": pct(k["occupied"], k["managed"]), "arrears": k["arrears"], "listings": k["published"]})
        return {"period": {"from": frm, "to": to, "days": now.days, "prev_from": before.frm, "prev_to": before.to}, "score": score, "grade": grade_for(score),
                "status": status_for(score), "prev_score": prev_score, "pillars": pillars, "fix_first": fix,
                "kpis": {**cur, "prev": {k: prev[k] for k in ("revenue", "expenses", "net", "new_leads", "deals_won", "commission", "ss_gross")}},
                "trend": [{"month": p.frm[:7], **{k: g[k] for k in ("revenue", "expenses", "net", "new_leads", "deals_won", "rent_collected", "ss_gross")}} for p, g in months],
                "league": sorted(league, key=lambda r: -(r["score"] or 0))}
    out = await asyncio.to_thread(work)
    if investors:
        held, paid = await asyncio.gather(
            db.investments.aggregate([{"$match": {"status": "active", "reversed": {"$ne": True}}}, {"$group": {"_id": "$project_id", "t": {"$sum": "$amount"}}}]).to_list(None),
            db.distributions.aggregate([{"$match": {"date": {"$gte": frm, "$lte": to}, "reversed": {"$ne": True}}}, {"$group": {"_id": None, "t": {"$sum": "$gross"}}}]).to_list(1))
        out["investors"] = {"capital": r2(sum(x["t"] for x in held)), "projects": len(held), "payouts": r2(paid[0]["t"]) if paid else 0}
    return out
