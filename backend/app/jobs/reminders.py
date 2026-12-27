"""Background work: reminders every hour; calendars and publishing on time every fifteen minutes.

Each thing is told once. The key names the thing and, where it matters, how close its date is, so a lease that ends is
mentioned 60, 30 and 7 days before, and rent that stays unpaid is mentioned once for every month it is late."""
from datetime import datetime, timedelta, timezone

from app.core.clock import ist_now_str, say_day, say_days, say_time, today_ist, today_str
from app.core.config import logger
from app.core.db import db
from app.core.notify import notify, notify_roles
from app.domain.leads import OPEN_STAGES
from app.domain.money import rupees
from app.domain.rent import period_text, rent_position
from app.services.bills import OPEN as OPEN_BILLS
from app.services.channels import sync_all
from app.services.invoices import OPEN as OPEN_INVOICES
from app.services.posts import publish_due
from app.services.properties import off_the_website
from app.services.tickets import close_resolved


def _in(days):
    return (today_ist() + timedelta(days=days)).isoformat()


def _hours_ago(n):
    return (datetime.now(timezone.utc) - timedelta(hours=n)).isoformat()


def _step(day, steps):
    """The nearest warning step for a date: 60, 30 or 7 days before, or "past"."""
    left = (datetime.fromisoformat(day).date() - today_ist()).days
    return "past" if left < 0 else next((s for s in sorted(steps) if left <= s), None)


async def _tenants_of(lease):
    return await db.users.distinct("id", {"role": "tenant", "customer_id": lease["customer_id"], "active": True}) if lease.get("customer_id") else []


# ---------------- One reminder each ----------------
async def follow_ups():
    async for x in db.leads.find({"stage": {"$in": OPEN_STAGES}, "deleted": {"$ne": True}, "assigned_to": {"$ne": None}, "next_follow_up": {"$ne": None, "$lt": ist_now_str()}},
                                 {"_id": 0, "id": 1, "name": 1, "assigned_to": 1, "next_follow_up": 1}):
        yield await notify([x["assigned_to"]], f"Follow-up is late: {x['name']}", f"It was planned for {say_time(x['next_follow_up'])}", f"/erp/leads/{x['id']}",
                           dedupe=f"fu:{x['id']}:{x['next_follow_up']}", kind="warning")


async def visits():
    async for v in db.site_visits.find({"status": "requested", "created_at": {"$lt": _hours_ago(4)}}, {"_id": 0}):
        yield await notify_roles(["branch_manager", "director"], f"Visit request waiting: {v['lead_name']}", f"{v['property_code']} · asked for {say_time(v['scheduled_at'])}",
                                 f"/erp/leads/{v['lead_id']}", dedupe=f"vwait:{v['id']}", kind="warning", branch_id=v.get("branch_id"))
    now, soon = ist_now_str(), (datetime.fromisoformat(ist_now_str()) + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
    async for v in db.site_visits.find({"status": "scheduled", "scheduled_at": {"$gte": now, "$lte": soon}, "agent_id": {"$ne": None}}, {"_id": 0}):
        yield await notify([v["agent_id"]], f"Visit at {say_time(v['scheduled_at']).split(', ')[-1]}: {v['lead_name']}", f"{v['property_code']} {v['property_title']}", f"/erp/leads/{v['lead_id']}",
                           dedupe=f"vsoon:{v['id']}:{v['scheduled_at']}")


async def leases():
    today = today_str()
    async for x in db.leases.find({"status": "active", "end_date": {"$lte": _in(60)}}, {"_id": 0, "schedule": 0}):
        step = _step(x["end_date"], (60, 30, 7))
        past = step == "past"
        title = f"Lease {x['code']} has run out: renew it or end it" if past else f"Lease {x['code']} ends in {step} days or less"
        yield await notify([x.get("manager_id")], title, f"{x['tenant_name']} · {x['property_title']} · {say_day(x['end_date'])}", f"/erp/leases/{x['id']}", dedupe=f"lexp:{x['id']}:{step}", kind="warning")
        if step in (30, 7):
            yield await notify(await _tenants_of(x), "Your lease ends soon", f"{x['property_title']} · {say_day(x['end_date'])}. Tell us if you want to stay on or move out.", "/tenant",
                               dedupe=f"tlexp:{x['id']}:{step}")
    async for x in db.leases.find({"unpaid_from": {"$ne": None, "$lt": today}}, {"_id": 0}):
        pos = rent_position(x["schedule"], today)
        if not pos["arrears"]:
            continue
        month = pos["oldest_period"] if pos["months_late"] == 1 else f"{pos['oldest_period']}+{pos['months_late']}"
        text = f"{rupees(pos['arrears'])} for {pos['months_late']} month{'s' if pos['months_late'] > 1 else ''}, since {period_text(pos['oldest_period'])}"
        yield await notify([x.get("manager_id")], f"Rent late: {x['tenant_name']}", text, f"/erp/leases/{x['id']}", dedupe=f"arr:{x['id']}:{month}", kind="warning")
        yield await notify(await _tenants_of(x), "Your rent is past its date", text, "/tenant/rent", dedupe=f"tarr:{x['id']}:{month}", kind="warning")
    soon = _in(3)
    async for x in db.leases.find({"status": "active", "schedule": {"$elemMatch": {"due_date": {"$gte": today, "$lte": soon}}}}, {"_id": 0}):
        nxt = rent_position(x["schedule"], today)["next_due"]
        if nxt and nxt["due_date"] <= soon:
            yield await notify(await _tenants_of(x), f"Rent for {period_text(nxt['period'])} is due on {say_day(nxt['due_date'])}", rupees(nxt["amount"]), "/tenant/rent",
                               dedupe=f"tdue:{x['id']}:{nxt['period']}")


async def bills():
    today = today_str()
    async for c in db.lease_charges.find({"status": {"$in": list(OPEN_BILLS)}, "due_date": {"$lte": _in(2)}}, {"_id": 0}):
        late, owed = c["due_date"] < today, c["amount"] - (c.get("paid") or 0)
        if c.get("customer_id"):
            yield await notify(await _tenants_of(c), f"{c['label']} {'is past its date' if late else 'is due soon'}", f"{rupees(owed)} · {say_day(c['due_date'])}", "/tenant/bills",
                               dedupe=f"tbill:{c['id']}:{late}", kind="warning" if late else "info")
    async for i in db.invoices.find({"status": {"$in": list(OPEN_INVOICES)}, "due_date": {"$lt": today}}, {"_id": 0}):
        days = (today_ist() - datetime.fromisoformat(i["due_date"]).date()).days
        yield await notify_roles(["accountant"], f"Invoice {i['number']} is late", f"{i['customer_name']} · {days} day{'' if days == 1 else 's'}", f"/erp/finance?open={i['id']}",
                                 dedupe=f"inv:{i['id']}:{days // 30}", kind="warning", branch_id=i.get("branch_id"))
    async for n in db.payment_notices.find({"status": "pending", "created_at": {"$lt": _hours_ago(24)}}, {"_id": 0}):
        yield await notify_roles(["accountant", "branch_manager"], f"Payment waiting to be checked: {n.get('tenant_name')}", rupees(n["amount"]),
                                 f"/erp/collections?tab=check&notice={n['id']}", dedupe=f"pnwait:{n['id']}", kind="warning", branch_id=n.get("branch_id"))


async def authorisations():
    today = today_str()
    f = {"status": {"$in": ["published", "under_offer", "ready_to_market", "verified"]}, "deleted": {"$ne": True}, "authorization.expiry": {"$ne": None, "$lte": _in(30)}}
    async for p in db.properties.find(f, {"_id": 0}):
        end = p["authorization"]["expiry"]
        yield await notify_roles(["branch_manager", "director"], f"The owner's permission for {p['code']} {'has run out' if end < today else 'runs out soon'}", f"{p['title']} · {say_day(end)}",
                                 f"/erp/properties/{p['id']}", dedupe=f"auth:{p['id']}:{end}:{_step(end, (30, 7))}", kind="warning", branch_id=p.get("branch_id"))
        if end < today and p["status"] == "published":
            await off_the_website(p, "unpublished (authorisation expired)")
    async for d in db.documents.find({"is_latest": True, "expiry_date": {"$ne": None, "$lte": _in(30)}, "uploaded_by": {"$ne": None}}, {"_id": 0}):
        yield await notify([d["uploaded_by"]], f"This paper runs out soon: {d['original_name']}", say_day(d["expiry_date"]), "/erp/documents?expiring=1",
                           dedupe=f"doc:{d['id']}:{_step(d['expiry_date'], (30, 7))}", kind="warning")


async def stays():
    today, tell = today_str(), ["shortstay_ops", "branch_manager"]

    async def each(f, title, dedupe, roles=tell, kind="warning"):
        async for b in db.bookings.find(f, {"_id": 0, "issues": 0}):
            yield await notify_roles(roles, title(b), f"{b['property_title']} · {say_days(b['check_in'], b['check_out'])}", f"/erp/short-stay?booking={b['id']}", dedupe=f"{dedupe}:{b['id']}",
                                     kind=kind, branch_id=b.get("branch_id"))
    for f, title, key, roles, kind in (
            ({"status": "confirmed", "check_in": {"$in": [today, _in(1)]}}, lambda b: f"Check-in {'today' if b['check_in'] == today else 'tomorrow'}: {b['guest_name']}", f"ci:{today}", tell[:1], "info"),
            ({"status": "checked_in", "check_out": {"$lte": today}}, lambda b: f"Check-out due: {b['guest_name']}", f"co:{today}", tell[:1], "info"),
            ({"needs_details": True, "status": {"$in": ["confirmed", "conflict"]}, "check_in": {"$gte": today, "$lte": _in(7)}}, lambda b: f"Add guest details: {b['code']}", "bk_details", tell, "warning"),
            ({"status": "conflict"}, lambda b: f"Double booking: {b['code']}", "bk_conflict", tell, "warning"),
            ({"status": "requested", "created_at": {"$lt": _hours_ago(4)}}, lambda b: f"Stay request waiting: {b['guest_name']}", "bk_req", tell, "warning")):
        async for x in each(f, title, key, roles, kind):
            yield x


async def repairs_and_tasks():
    today = today_str()
    async for w in db.work_orders.find({"status": {"$in": ["open", "assigned", "in_progress"]}, "due_date": {"$ne": None, "$lt": today}}, {"_id": 0, "history": 0}):
        yield await notify_roles(["branch_manager", "property_manager"], f"Repair job {w['code']} is late", w["title"], f"/erp/maintenance?open={w['id']}", dedupe=f"wo_due:{w['id']}",
                                 kind="warning", branch_id=w.get("branch_id"))
    async for t in db.tasks.find({"status": {"$ne": "done"}, "due_date": {"$ne": None, "$lte": today}, "assigned_to": {"$ne": None}}, {"_id": 0}):
        late = t["due_date"] < today
        yield await notify([t["assigned_to"]], f"{'Task is late' if late else 'Task for today'}: {t['title']}", say_day(t["due_date"]), f"/erp/tasks?open={t['id']}", dedupe=f"tdue:{t['id']}:{t['due_date']}:{late}",
                           kind="warning" if late else "info")


JOBS = (follow_ups, visits, leases, bills, authorisations, stays, repairs_and_tasks)


async def run_automations():
    """Everything that is due. One kind that fails does not stop the others."""
    n = 0
    for job in JOBS:
        try:
            async for _ in job():
                n += 1
        except Exception:
            logger.exception("Reminders for %s failed", job.__name__)
    await close_resolved()
    return n


async def run_frequent():
    """Every 15 minutes: pull booking-platform calendars (so a night sold on one platform closes on the others quickly)
    and publish insights whose scheduled time has come."""
    return {"calendars": await sync_all(), "posts_published": await publish_due()}
