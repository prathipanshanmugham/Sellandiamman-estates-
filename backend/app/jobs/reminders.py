"""Background work: reminders, calendar sync and publishing on time."""
from datetime import datetime, timedelta

from app.core.clock import IST, now_iso, today_ist
from app.core.db import db
from app.core.notify import notify, notify_roles
from app.services.channels import sync_all
from app.services.posts import publish_due


async def run_automations():
    t = today_ist()
    ts = t.isoformat()
    nowl = datetime.now(IST).strftime("%Y-%m-%dT%H:%M")
    n = 0
    async for ld in db.leads.find({"stage": {"$nin": ["won", "lost"]}, "next_follow_up": {"$lt": nowl, "$ne": None},
                                   "assigned_to": {"$ne": None}}, {"_id": 0}):
        await notify([ld["assigned_to"]], f"Overdue follow-up: {ld['name']}", ld["next_follow_up"],
                     f"/erp/leads/{ld['id']}", dedupe=f"fu:{ld['id']}:{ld['next_follow_up']}", kind="warning")
        n += 1
    soon = (t + timedelta(days=60)).isoformat()
    async for ls in db.leases.find({"status": "active", "end_date": {"$lte": soon}}, {"_id": 0, "schedule": 0}):
        await notify([ls.get("manager_id")], f"Lease expiring: {ls['code']}", f"Ends {ls['end_date']}", "/erp/leases",
                     dedupe=f"lexp:{ls['id']}", kind="warning")
        n += 1
    async for ls in db.leases.find({"status": "active"}, {"_id": 0}):
        due = [s for s in ls["schedule"] if s["due_date"] < ts and s["paid"] < s["amount"]]
        if due:
            await notify([ls.get("manager_id")], f"Rent arrears: {ls['code']}", f"{len(due)} period(s) unpaid",
                         "/erp/leases", dedupe=f"arr:{ls['id']}:{due[-1]['period']}", kind="warning")
            n += 1
    auth_soon = (t + timedelta(days=30)).isoformat()
    async for p in db.properties.find({"status": {"$in": ["published", "ready_to_market", "verified"]},
                                       "authorization.expiry": {"$lte": auth_soon}}, {"_id": 0}):
        await notify_roles(["branch_manager", "director"], f"Listing authorisation expiring: {p['code']}",
                           p["authorization"].get("expiry", ""), f"/erp/properties/{p['id']}",
                           dedupe=f"auth:{p['id']}:{p['authorization'].get('expiry')}", kind="warning", branch_id=p.get("branch_id"))
        if p["authorization"].get("expiry", "9999") < ts and p["status"] == "published":
            await db.properties.update_one({"id": p["id"]}, {"$set": {"status": "ready_to_market"},
                                                             "$push": {"publication_history": {"at": now_iso(), "by": "System",
                                                                                               "action": "unpublished (authorisation expired)"}}})
        n += 1
    async for d in db.documents.find({"is_latest": True, "expiry_date": {"$ne": None, "$lte": auth_soon}}, {"_id": 0}):
        await notify([d.get("uploaded_by")], f"Document expiring: {d['original_name']}", d["expiry_date"], "/erp/documents",
                     dedupe=f"doc:{d['id']}", kind="warning")
        n += 1
    async for i in db.invoices.find({"status": {"$in": ["issued", "partially_paid"]}, "due_date": {"$lt": ts}}, {"_id": 0}):
        await notify_roles(["accountant"], f"Invoice overdue: {i['number']}", i["customer_name"], "/erp/finance",
                           dedupe=f"inv:{i['id']}", kind="warning", branch_id=i.get("branch_id"))
        n += 1
    tmr = (t + timedelta(days=1)).isoformat()
    async for b in db.bookings.find({"status": "confirmed", "check_in": {"$in": [ts, tmr]}}, {"_id": 0}):
        await notify_roles(["shortstay_ops"], f"Check-in {b['check_in']}: {b['code']}", b["property_title"],
                           "/erp/short-stay", dedupe=f"ci:{b['id']}", branch_id=b.get("branch_id"))
        n += 1
    stale = (datetime.now(IST) - timedelta(hours=4)).isoformat()
    async for v in db.site_visits.find({"status": "requested", "created_at": {"$lt": stale}}, {"_id": 0}):
        await notify_roles(["branch_manager", "director"], f"Visit request waiting: {v['lead_name']}",
                           f"{v['property_code']} · asked for {v['scheduled_at']}", f"/erp/leads/{v['lead_id']}",
                           dedupe=f"vwait:{v['id']}", kind="warning", branch_id=v.get("branch_id"))
        n += 1
    async for w in db.work_orders.find({"status": {"$in": ["open", "assigned", "in_progress"]}, "due_date": {"$lt": ts, "$ne": None}}, {"_id": 0}):
        await notify_roles(["branch_manager", "property_manager"], f"Work order overdue: {w['code']}", w["title"],
                           "/erp/maintenance", dedupe=f"wo_due:{w['id']}", kind="warning", branch_id=w.get("branch_id"))
        n += 1
    async for b in db.bookings.find({"needs_details": True, "status": {"$in": ["confirmed", "conflict"]}, "check_in": {"$gte": ts, "$lte": (t + timedelta(days=7)).isoformat()}},
                                    {"_id": 0}):
        await notify_roles(["shortstay_ops", "branch_manager"], f"Add guest details: {b['code']}",
                           f"{b['property_title']} · arrives {b['check_in']} ({b.get('platform')})", "/erp/short-stay",
                           dedupe=f"bk_details:{b['id']}", kind="warning", branch_id=b.get("branch_id"))
        n += 1
    async for b in db.bookings.find({"status": "conflict"}, {"_id": 0}):
        await notify_roles(["shortstay_ops", "branch_manager"], f"Double booking: {b['code']}", f"{b['property_title']} · {b['check_in']}",
                           "/erp/short-stay", dedupe=f"bk_conflict:{b['id']}", kind="warning", branch_id=b.get("branch_id"))
        n += 1
    async for b in db.bookings.find({"status": "requested", "created_at": {"$lt": stale}}, {"_id": 0}):
        await notify_roles(["shortstay_ops", "branch_manager"], f"Stay request waiting: {b.get('guest_name')}",
                           f"{b['property_title']} · {b['check_in']}", "/erp/short-stay", dedupe=f"bk_req:{b['id']}", kind="warning",
                           branch_id=b.get("branch_id"))
        n += 1
    return n


async def run_frequent():
    """Every 15 minutes: pull booking-platform calendars (so a night sold on one platform closes on the others quickly)
    and publish insights whose scheduled time has come."""
    return {"calendars": await sync_all(), "posts_published": await publish_due()}
