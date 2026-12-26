"""Everything with a date, in one calendar."""
import asyncio
from datetime import date

from fastapi import APIRouter, Depends, HTTPException

from app.core.access import branch_filter, can, is_scoped, scope, staff_user
from app.core.db import db
from app.core.text import Day

router = APIRouter()


@router.get("/calendar")
async def calendar(frm: Day, to: Day, user=Depends(staff_user)):
    """Site visits, stays, lease ends, rent due dates, task deadlines and listing-authorisation expiries in a range."""
    try:
        days = (date.fromisoformat(to) - date.fromisoformat(frm)).days
    except ValueError:
        raise HTTPException(422, "Use from/to dates as YYYY-MM-DD")
    if days < 0 or days > 100:
        raise HTTPException(422, "Choose up to 100 days")
    bf, between = branch_filter(user), {"$gte": frm, "$lte": to}

    async def rows(module, coll, f, fields, n=3000):
        return await db[coll].find(f, {"_id": 0, **dict.fromkeys(fields, 1)}).to_list(n) if can(user, module, "r") else []

    boss = user["role"] in ("super_admin", "director", "branch_manager")
    visits, stays, ending, due, tasks, auth = await asyncio.gather(
        rows("leads", "site_visits", {**bf, **({"agent_id": user["id"]} if is_scoped(user, "leads") else {}), "scheduled_at": {"$gte": frm, "$lte": f"{to}T23:59"},
                                      "status": {"$in": ["requested", "scheduled", "completed"]}}, ("lead_id", "lead_name", "property_code", "property_title", "scheduled_at", "status")),
        rows("shortstay", "bookings", {**bf, "status": {"$in": ["requested", "conflict", "confirmed", "checked_in", "completed"]}, "check_in": {"$lte": to}, "check_out": {"$gte": frm}},
             ("id", "code", "guest_name", "property_title", "check_in", "check_out", "nights", "status")),
        rows("leases", "leases", {**scope(user, "leases"), "status": "active", "end_date": between}, ("id", "code", "tenant_name", "property_title", "end_date")),
        rows("leases", "leases", {**scope(user, "leases"), "schedule.due_date": between}, ("id", "code", "tenant_name", "schedule.period", "schedule.due_date", "schedule.amount", "schedule.paid")),
        rows("tasks", "tasks", {**(bf if boss else {"assigned_to": user["id"]}), "due_date": between, "status": {"$ne": "done"}}, ("id", "title", "kind", "due_date", "status")),
        rows("properties", "properties", {**scope(user, "properties"), "deleted": {"$ne": True}, "authorization.expiry": between}, ("id", "code", "title", "status", "authorization.expiry")))
    ev = [{"type": "visit", "date": v["scheduled_at"][:10], "time": v["scheduled_at"][11:16], "title": f"Visit · {v['lead_name']}",
           "sub": f"{v['property_code']} {v['property_title']}", "status": v["status"], "link": f"/erp/leads/{v['lead_id']}"} for v in visits]
    ev += [{"type": "stay", "date": b["check_in"], "end": b["check_out"], "title": f"Stay · {b.get('guest_name') or 'Guest'}",
            "sub": f"{b['code']} {b['property_title']} ({b['nights']} nights)", "status": b["status"], "link": f"/erp/short-stay?booking={b['id']}"} for b in stays]
    ev += [{"type": "lease_end", "date": x["end_date"], "title": f"Lease ends · {x['tenant_name']}", "sub": f"{x['code']} {x['property_title']}", "status": "active",
            "link": f"/erp/leases/{x['id']}"} for x in ending]
    ev += [{"type": "rent", "date": m["due_date"], "title": f"Rent due · {x['tenant_name']}", "sub": f"{x['code']} {m['period']}",
            "status": "paid" if m["paid"] >= m["amount"] else "due", "link": f"/erp/leases/{x['id']}"} for x in due for m in x["schedule"] if frm <= m["due_date"] <= to]
    ev += [{"type": "task", "date": t["due_date"][:10], "title": t["title"], "sub": (t.get("kind") or "").replace("_", " "), "status": t["status"],
            "link": f"/erp/tasks?open={t['id']}"} for t in tasks]
    ev += [{"type": "authorisation", "date": p["authorization"]["expiry"], "title": f"Authorisation ends · {p['code']}", "sub": p["title"], "status": p["status"],
            "link": f"/erp/properties/{p['id']}"} for p in auth]
    return sorted(ev, key=lambda e: (e["date"], e.get("time") or ""))
