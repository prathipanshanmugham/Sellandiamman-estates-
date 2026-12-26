"""The figures behind the CEO dashboard."""
import re
from datetime import date, datetime, timedelta
from statistics import median

from fastapi import HTTPException

from app.core.access import allowed_branches, can
from app.core.clock import today_ist
from app.core.db import db
from app.core.settings import get_settings
from app.domain.health import PILLARS, combine, grade_for, metrics, pct, status_for
from app.domain.money import r2


def _d(s):
    return date.fromisoformat(s[:10])


def _in(v, frm, to):
    return bool(v) and frm <= str(v)[:10] <= to


class Scope:
    """Which branches / properties a CEO view covers."""

    def __init__(self, branches, city=None, locality=None):
        self.branches = branches  # None = all
        self.city = (city or "").strip().lower() or None
        self.locality = (locality or "").strip().lower() or None
        self.pids = None

    async def load(self):
        if self.city or self.locality:
            f = {}
            if self.city:
                f["city"] = {"$regex": f"^{re.escape(self.city)}$", "$options": "i"}
            if self.locality:
                f["locality"] = {"$regex": f"^{re.escape(self.locality)}$", "$options": "i"}
            self.pids = {p["id"] for p in await db.properties.find(f, {"_id": 0, "id": 1}).to_list(100000)}
        return self

    def br(self, doc):
        return self.branches is None or doc.get("branch_id") in self.branches

    def place(self, pid):
        return self.pids is None or pid in self.pids

    def ok(self, doc, pid_field="property_id"):
        return self.br(doc) and self.place(doc.get(pid_field) if pid_field else None)

    @property
    def located(self):
        return self.pids is not None


async def load_all():
    """Reads the collections once per dashboard request; every period / branch is then worked out in memory."""
    nd = {"deleted": {"$ne": True}}
    return {"properties": await db.properties.find(nd, {"_id": 0, "publication_history": 0, "geo": 0}).to_list(100000),
            "deals": await db.deals.find(nd, {"_id": 0, "history": 0, "offers": 0, "checklist": 0}).to_list(100000),
            "leases": await db.leases.find({}, {"_id": 0}).to_list(100000),
            "rent_payments": await db.rent_payments.find({}, {"_id": 0}).to_list(200000),
            "bookings": await db.bookings.find({}, {"_id": 0, "issues": 0}).to_list(100000),
            "leads": await db.leads.find(nd, {"_id": 0}).to_list(100000),
            "work_orders": await db.work_orders.find({}, {"_id": 0, "history": 0}).to_list(100000),
            "expenses": await db.expenses.find({"paid_from": {"$ne": "owner_funds"}}, {"_id": 0}).to_list(100000),
            "invoices": await db.invoices.find({"status": {"$ne": "void"}}, {"_id": 0, "lines": 0}).to_list(100000),
            "payments": await db.payments.find({}, {"_id": 0}).to_list(100000),
            "site_visits": await db.site_visits.find({}, {"_id": 0}).to_list(100000),
            "ledger_rev": await db.ledger_entries.find({"ledger": "company", "account": {"$regex": "^revenue:"}},
                                                       {"_id": 0, "amount": 1, "direction": 1, "branch_id": 1, "posted_at": 1}).to_list(200000),
            "first_acts": {}}


async def gather(sc, frm, to, data=None):
    """All figures for one period and scope."""
    data = data or await load_all()
    props = [p for p in data["properties"] if sc.ok(p, "id")]
    deals = [d for d in data["deals"] if sc.ok(d)]
    leases = [x for x in data["leases"] if sc.ok(x)]
    lease_map = {x["id"]: x for x in leases}
    rents = [r for r in data["rent_payments"] if frm <= r["date"] <= to and r["lease_id"] in lease_map]
    bookings = [b for b in data["bookings"] if sc.ok(b)]
    leads_all = data["leads"]

    def lead_ok(ld):
        if not sc.br(ld):
            return False
        if not sc.located:
            return True
        if ld.get("property_id") in (sc.pids or set()):
            return True
        txt = (ld.get("preferred_locations") or "").lower()
        return bool((sc.locality and sc.locality in txt) or (sc.city and not sc.locality and sc.city in txt))
    leads = [ld for ld in leads_all if lead_ok(ld)]
    wos = [w for w in data["work_orders"] if sc.ok(w)]
    expenses = [e for e in data["expenses"] if frm <= e["date"] <= to and sc.br(e) and (not sc.located or e.get("property_id") in sc.pids)]
    invoices = [i for i in data["invoices"] if sc.br(i)]
    payments = [p for p in data["payments"] if frm <= p["date"] <= to]
    inv_map = {i["id"]: i for i in invoices}
    visits = [v for v in data["site_visits"] if sc.ok(v)]

    brokerage = sum(d.get("final_commission") or 0 for d in deals if d["stage"] == "won" and _in(d.get("closed_at"), frm, to))
    def net_of_gst(p):
        i = inv_map[p["invoice_id"]]
        return p["amount"] * (i.get("subtotal") or i.get("total") or 0) / i["total"] if i.get("total") else p["amount"]
    # brokerage billed without a deal record (e.g. older deals entered straight in Finance) counts when it is paid
    if not sc.located:
        brokerage += sum(net_of_gst(p) for p in payments if p["invoice_id"] in inv_map and inv_map[p["invoice_id"]]["type"] == "brokerage"
                         and not inv_map[p["invoice_id"]].get("deal_id"))
    management = sum(r["amount"] * float(r.get("mgmt_fee_pct") or 0) / 100 for r in rents)
    shortstay = sum(b.get("management_fee") or 0 for b in bookings if b["status"] in ("completed", "checked_in") and _in(b["check_out"], frm, to))
    other = 0.0 if sc.located else sum(net_of_gst(p) for p in payments if p["invoice_id"] in inv_map and inv_map[p["invoice_id"]]["type"] in ("marketing", "other"))
    revenue = r2(brokerage + management + shortstay + other)
    wo_company = sum(w.get("actual_cost") or 0 for w in wos if w.get("charge_to") == "company" and _in(w.get("completed_at"), frm, to))
    expense_total = r2(sum(e["amount"] for e in expenses) + wo_company)
    t = today_ist().isoformat()
    outstanding = [i for i in invoices if i["status"] in ("issued", "partially_paid")]
    out_total = sum(i["total"] - i["paid"] - (i.get("credited") or 0) for i in outstanding)
    overdue = sum(i["total"] - i["paid"] - (i.get("credited") or 0) for i in outstanding if i["due_date"] < min(t, to))
    rent_due = rent_paid = 0.0
    for x in leases:
        for s in x.get("schedule") or []:
            if frm <= s["due_date"] <= min(to, t):
                rent_due += s["amount"]
                rent_paid += min(s["paid"], s["amount"])
    arrears = sum(s["amount"] - s["paid"] for x in leases if x["status"] == "active" for s in x.get("schedule") or [] if s["due_date"] < t)
    new_leads = [ld for ld in leads if _in(ld["created_at"], frm, to)]
    closed = [ld for ld in leads if ld["stage"] in ("won", "lost") and _in(ld.get("updated_at"), frm, to)]
    won = [ld for ld in closed if ld["stage"] == "won"]
    acts = data["first_acts"]
    missing = [ld["id"] for ld in new_leads if ld["id"] not in acts]
    if missing:
        for lid in missing:
            acts[lid] = None
        for a in await db.lead_activities.find({"lead_id": {"$in": missing}, "kind": {"$nin": ["created", "duplicate_enquiry"]}},
                                               {"_id": 0, "lead_id": 1, "created_at": 1}).to_list(100000):
            if acts.get(a["lead_id"]) is None or a["created_at"] < acts[a["lead_id"]]:
                acts[a["lead_id"]] = a["created_at"]
    resp = []
    for ld in new_leads:
        if acts.get(ld["id"]):
            try:
                resp.append(max(0.0, (datetime.fromisoformat(acts[ld["id"]]) - datetime.fromisoformat(ld["created_at"])).total_seconds() / 3600))
            except ValueError:
                pass
    visits_done = [v for v in visits if v["status"] == "completed" and _in(v.get("updated_at") or v.get("scheduled_at"), frm, to)]
    deals_new = [d for d in deals if _in(d["created_at"], frm, to)]
    managed = [p for p in props if p.get("transaction") in ("rent", "lease") and p.get("service_type") == "management"
               and p.get("status") not in ("inactive", "archived")]
    occupied = [p for p in managed if p.get("occupancy") == "occupied"]
    units = [p for p in props if p.get("transaction") == "short_stay" and p.get("status") not in ("inactive", "archived", "draft")]
    days = (_d(to) - _d(frm)).days + 1
    ss_nights = 0
    for b in bookings:
        if b["status"] in ("confirmed", "checked_in", "completed"):
            d0, d1 = max(_d(b["check_in"]), _d(frm)), min(_d(b["check_out"]), _d(to) + timedelta(days=1))
            ss_nights += max(0, (d1 - d0).days)
    published = [p for p in props if p.get("status") == "published"]
    stale = [p for p in published if p.get("published_at") and (_d(t) - _d(p["published_at"])).days > 90]
    auth_bad = [p for p in published if (p.get("authorization") or {}).get("expiry", "0000") < (_d(t) + timedelta(days=30)).isoformat()]
    wo_done = [w for w in wos if _in(w.get("completed_at"), frm, to)]

    def on_time(w):
        if w.get("due_date"):
            return w["completed_at"][:10] <= w["due_date"]
        return (_d(w["completed_at"]) - _d(w["created_at"])).days <= 7
    wo_open_overdue = [w for w in wos if w["status"] in ("open", "assigned", "in_progress") and w.get("due_date") and w["due_date"] < t]
    ledger_rev = [e for e in data["ledger_rev"] if frm <= (e.get("posted_at") or "")[:10] <= to]
    collected = sum(e["amount"] * (1 if e["direction"] == "in" else -1) for e in ledger_rev if sc.br(e)) if not sc.located else None
    ss_live = [b for b in bookings if b["status"] in ("completed", "checked_in", "confirmed") and _in(b["check_in"], frm, to)]
    return {
        "revenue": revenue, "by_service": {"brokerage": r2(brokerage), "management": r2(management), "shortstay": r2(shortstay), "other": r2(other)},
        "expenses": expense_total, "net": r2(revenue - expense_total), "collected": r2(collected) if collected is not None else None,
        "receivables": r2(out_total), "overdue": r2(overdue), "rent_due": r2(rent_due), "rent_paid": r2(rent_paid), "arrears": r2(arrears),
        "rent_collected": r2(sum(r["amount"] for r in rents)),
        "new_leads": len(new_leads), "closed_leads": len(closed), "won_leads": len(won),
        "first_response_h": round(median(resp), 1) if resp else None, "visits_done": len(visits_done), "deals_new": len(deals_new),
        "deals_won": len([d for d in deals if d["stage"] == "won" and _in(d.get("closed_at"), frm, to)]),
        "commission": r2(brokerage), "managed": len(managed), "occupied": len(occupied), "units": len(units),
        "ss_available": len(units) * days, "ss_nights": ss_nights, "ss_bookings": len(ss_live),
        "ss_gross": r2(sum(b["gross"] for b in ss_live)), "ss_adr": r2(sum(b.get("room_revenue") or 0 for b in ss_live) / max(1, sum(b["nights"] for b in ss_live))),
        "published": len(published), "stale": len(stale), "auth_bad": len(auth_bad), "wo_done": len(wo_done),
        "wo_on_time": len([w for w in wo_done if on_time(w)]), "wo_open_overdue": len(wo_open_overdue),
        "active_leases": len([x for x in leases if x["status"] == "active"]), "listings_total": len(props),
    }


async def company_compliance():
    admins = await db.users.find({"role": {"$in": ["super_admin", "director"]}, "active": True}, {"_id": 0, "mfa_enabled": 1}).to_list(100)
    inv = await db.investors.find({"deleted": {"$ne": True}}, {"_id": 0, "kyc_status": 1}).to_list(10000)
    return {"admins": len(admins), "admins_2step": len([a for a in admins if a.get("mfa_enabled")]),
            "investors": len(inv), "investors_kyc": len([i for i in inv if i.get("kyc_status") == "verified"])}


def last_months(to, n=6):
    d = _d(to).replace(day=1)
    out = []
    for _ in range(n):
        out.append(d)
        d = (d - timedelta(days=1)).replace(day=1)
    return list(reversed(out))


async def compute(user, frm, to, branch=None, city=None, locality=None, league=True, trend=True, data=None, comp=None):
    data = data or await load_all()
    allowed = allowed_branches(user)
    if branch and branch != "all":
        if allowed is not None and branch not in allowed:
            raise HTTPException(403, "You can only see your own branches")
        brs = [branch]
    else:
        brs = allowed
    sc = await Scope(brs, city, locality).load()
    days = (_d(to) - _d(frm)).days + 1
    pfrm, pto = (_d(frm) - timedelta(days=days)).isoformat(), (_d(frm) - timedelta(days=1)).isoformat()
    cur, prev = await gather(sc, frm, to, data), await gather(sc, pfrm, pto, data)
    comp = comp or await company_compliance()
    s = await get_settings()
    tg = (s.get("targets") or {}).get("monthly_revenue") or {}
    target = sum(float(v or 0) for k, v in tg.items() if k != "all" and (brs is None or k in brs)) if brs is not None else float(tg.get("all") or 0) or sum(
        float(v or 0) for k, v in tg.items() if k != "all")
    ms = metrics(cur, prev, comp, target or None, days)
    cw = s.get("health_weights") or {}
    W = [(k, lab, int(cw.get(k, w))) for k, lab, w in PILLARS]
    pillars = [{"key": k, "label": lab, "weight": w, "metrics": [m for m in ms if m["pillar"] == k]} for k, lab, w in W]
    score, pillars = combine(pillars)
    prev_score = None
    if league:  # the top-level view also shows how the previous period scored
        pms = metrics(prev, await gather(sc, (_d(pfrm) - timedelta(days=days)).isoformat(), (_d(pfrm) - timedelta(days=1)).isoformat(), data),
                      comp, target or None, days)
        prev_score, _ = combine([{"key": k, "label": lab, "weight": w, "metrics": [m for m in pms if m["pillar"] == k]} for k, lab, w in W])
    weight = {k: w for k, _, w in W}
    fix = sorted([m for m in ms if m["score"] is not None and m["score"] < 75],
                 key=lambda m: -(100 - m["score"]) * weight[m["pillar"]])[:6]
    out = {"period": {"from": frm, "to": to, "days": days, "prev_from": pfrm, "prev_to": pto}, "score": score, "grade": grade_for(score),
           "status": status_for(score), "prev_score": prev_score, "pillars": pillars, "fix_first": fix,
           "kpis": {**cur, "prev": {k: prev[k] for k in ("revenue", "expenses", "net", "new_leads", "deals_won", "commission", "ss_gross")}},
           "filters": {"branch": branch or "all", "city": city, "locality": locality}}
    if trend:
        rows = []
        for m in last_months(to):
            mf = m.isoformat()
            mt = min(((m.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)), _d(to)).isoformat()
            g = await gather(sc, mf, mt, data)
            rows.append({"month": mf[:7], "revenue": g["revenue"], "expenses": g["expenses"], "net": g["net"], "new_leads": g["new_leads"],
                         "deals_won": g["deals_won"], "rent_collected": g["rent_collected"], "ss_gross": g["ss_gross"]})
        out["trend"] = rows
    if league:
        bl = await db.branches.find({"active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1}).sort("order", 1).to_list(100)
        rows = []
        for b in bl:
            if brs is not None and b["id"] not in brs:
                continue
            sub = await compute(user, frm, to, b["id"], city, locality, league=False, trend=False, data=data, comp=comp)
            k = sub["kpis"]
            rows.append({"branch_id": b["id"], "branch": b["name"], "score": sub["score"], "grade": sub["grade"], "revenue": k["revenue"],
                         "net": k["net"], "new_leads": k["new_leads"], "deals_won": k["deals_won"],
                         "conversion": pct(k["won_leads"], k["closed_leads"]), "occupancy": pct(k["occupied"], k["managed"]),
                         "arrears": k["arrears"], "listings": k["published"]})
        out["league"] = sorted(rows, key=lambda r: -(r["score"] or 0))
    inv = await db.investments.find({"status": "active"}, {"_id": 0, "amount": 1, "project_id": 1}).to_list(100000)
    if can(user, "investors", "r") or user["role"] in ("super_admin", "director"):
        dist = await db.distributions.find({"date": {"$gte": frm, "$lte": to}}, {"_id": 0, "gross": 1}).to_list(100000)
        out["investors"] = {"capital": r2(sum(i["amount"] for i in inv)), "projects": len({i["project_id"] for i in inv}),
                            "payouts": r2(sum(d["gross"] for d in dist))}
    return out
