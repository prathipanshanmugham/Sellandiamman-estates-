"""Everything with a date, in one calendar."""
from fastapi import APIRouter, Depends, HTTPException

from app.core.access import branch_filter, can, is_scoped, scope, staff_user
from app.core.db import db

router = APIRouter()


@router.get("/calendar")
async def calendar(frm: str, to: str, user=Depends(staff_user)):
    """Site visits, stays, lease ends, rent due dates, task deadlines and listing-authorisation expiries in a range."""
    if len(frm) != 10 or len(to) != 10 or to < frm:
        raise HTTPException(422, "Use from/to dates as YYYY-MM-DD")
    ev = []
    bf = branch_filter(user)
    end = to + "T23:59"
    if can(user, "leads", "r"):
        vf = {**bf, **({"agent_id": user["id"]} if is_scoped(user, "leads") else {})}
        for v in await db.site_visits.find({**vf, "scheduled_at": {"$gte": frm, "$lte": end},
                                            "status": {"$in": ["requested", "scheduled", "completed"]}}, {"_id": 0}).to_list(2000):
            ev.append({"type": "visit", "date": v["scheduled_at"][:10], "time": v["scheduled_at"][11:16],
                       "title": f"Visit · {v['lead_name']}", "sub": f"{v['property_code']} {v['property_title']}",
                       "status": v["status"], "link": f"/erp/leads/{v['lead_id']}"})
    if can(user, "shortstay", "r"):
        for b in await db.bookings.find({**bf, "status": {"$nin": ["cancelled", "declined"]}, "check_in": {"$lte": to},
                                         "check_out": {"$gte": frm}}, {"_id": 0}).to_list(2000):
            ev.append({"type": "stay", "date": b["check_in"], "end": b["check_out"], "title": f"Stay · {b.get('guest_name') or 'Guest'}",
                       "sub": f"{b['code']} {b['property_title']} ({b['nights']} nights)", "status": b["status"],
                       "link": "/erp/short-stay"})
    if can(user, "leases", "r"):
        lf = scope(user, "leases")
        for ls in await db.leases.find({**lf, "status": "active"}, {"_id": 0}).to_list(2000):
            if frm <= ls["end_date"] <= to:
                ev.append({"type": "lease_end", "date": ls["end_date"], "title": f"Lease ends · {ls['tenant_name']}",
                           "sub": f"{ls['code']} {ls['property_title']}", "status": "active", "link": "/erp/leases"})
            for sch in ls["schedule"]:
                if frm <= sch["due_date"] <= to:
                    ev.append({"type": "rent", "date": sch["due_date"], "title": f"Rent due · {ls['tenant_name']}",
                               "sub": f"{ls['code']} {sch['period']}", "status": "paid" if sch["paid"] >= sch["amount"] else "due",
                               "link": "/erp/leases"})
    if can(user, "tasks", "r"):
        tf = {} if user["role"] in ("super_admin", "director", "branch_manager") else {"assigned_to": user["id"]}
        for t in await db.tasks.find({**tf, "due_date": {"$gte": frm, "$lte": to}, "status": {"$ne": "done"}},
                                     {"_id": 0}).to_list(2000):
            ev.append({"type": "task", "date": t["due_date"][:10], "title": t["title"], "sub": t.get("kind", "").replace("_", " "),
                       "status": t["status"], "link": "/erp/tasks"})
    if can(user, "properties", "r"):
        for p in await db.properties.find({**scope(user, "properties"), "deleted": {"$ne": True},
                                           "authorization.expiry": {"$gte": frm, "$lte": to}}, {"_id": 0}).to_list(2000):
            ev.append({"type": "authorisation", "date": p["authorization"]["expiry"], "title": f"Authorisation ends · {p['code']}",
                       "sub": p["title"], "status": p["status"], "link": f"/erp/properties/{p['id']}"})
    return sorted(ev, key=lambda e: (e["date"], e.get("time") or ""))
