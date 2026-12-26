"""What needs doing now: one list for the whole app, made for the person who is looking. Each entry has a number (shown
on the menu) and the first few records, with a link to the full list."""
import asyncio
from datetime import timedelta

from app.core.access import branch_filter, can, is_scoped, scope
from app.core.clock import add_month, ist_day, ist_now_str, now_iso, say_days, today_ist, today_str
from app.core.db import db
from app.domain.leads import OPEN_STAGES
from app.domain.money import rupees
from app.domain.rent import rent_position
from app.domain.tickets import ACTIVE as OPEN_TICKETS
from app.services.approvals import KINDS
from app.services.bills import OPEN as OPEN_BILLS
from app.services.invoices import OPEN as OPEN_INVOICES
from app.services.statements import owners_waiting, seen_by

SHOW = 5


def _in(days):
    return (today_ist() + timedelta(days=days)).isoformat()


def _when(v):
    return (v or "").replace("T", " ")


def _entries(user):
    """[(key, title, urgent, link, collection, filter, sort, fields, line)] for this person."""
    out, today, soon, bf = [], today_str(), _in(30), branch_filter(user)
    see, edit, now = lambda m: can(user, m, "r"), lambda m: can(user, m, "w"), ist_now_str()

    def add(key, title, urgent, link, coll, f, sort, fields, line):
        out.append((key, title, urgent, link, coll, f, sort, fields, line))

    if edit("leads"):
        mine = {"deleted": {"$ne": True}, **scope(user, "leads"), "stage": {"$in": OPEN_STAGES}}
        lead = lambda x: {"title": x["name"], "sub": (x.get("requirements") or x.get("interest") or "")[:80], "when": _when(x.get("next_follow_up") or ist_day(x["created_at"])), "link": f"/erp/leads/{x['id']}"}  # noqa: E731
        fields = ("id", "name", "requirements", "interest", "next_follow_up", "created_at")
        add("follow_ups", "Follow-ups due", True, "/erp/leads?overdue=1", "leads", {**mine, "next_follow_up": {"$ne": None, "$lte": f"{today}T23:59"}}, ("next_follow_up", 1), fields, lead)
        if is_scoped(user, "leads"):
            add("new_leads", "New enquiries to call", True, "/erp/leads?stage=new", "leads", {**mine, "stage": "new"}, ("created_at", -1), fields, lead)
        else:
            add("unassigned", "Enquiries nobody has yet", True, "/erp/leads?assigned_to=unassigned", "leads", {**mine, "assigned_to": None}, ("created_at", -1), fields, lead)
        visits = {**bf, **({"agent_id": user["id"]} if is_scoped(user, "leads") else {})}
        visit = lambda x: {"title": x["lead_name"], "sub": f"{x.get('property_code')} {x.get('property_title')}", "when": _when(x["scheduled_at"]), "link": f"/erp/leads/{x['lead_id']}"}  # noqa: E731
        fields = ("lead_id", "lead_name", "property_code", "property_title", "scheduled_at")
        add("visit_requests", "Visits to confirm", True, "/erp/visits?status=waiting", "site_visits", {**visits, "status": "requested"}, ("scheduled_at", 1), fields, visit)
        add("visits_today", "Visits today", False, "/erp/visits?status=upcoming", "site_visits",
            {**visits, "status": "scheduled", "scheduled_at": {"$gte": today, "$lte": f"{today}T23:59"}}, ("scheduled_at", 1), fields, visit)
        add("visits_done", "Visits without a result", False, "/erp/visits?status=overdue", "site_visits", {**visits, "status": "scheduled", "scheduled_at": {"$lt": min(now, today)}},
            ("scheduled_at", 1), fields, visit)
    if edit("leases") or edit("finance"):
        branch = scope(user, "leases") if see("leases") else bf
        add("payments_to_check", "Payments tenants say they made", True, "/erp/collections?tab=check", "payment_notices", {**bf, "status": "pending"}, ("created_at", 1),
            ("id", "tenant_name", "amount", "reference", "date"), lambda x: {"title": f"{x.get('tenant_name') or 'Tenant'} · {rupees(x['amount'])}", "sub": x.get("reference") or "",
                                                                         "when": x.get("date"), "link": f"/erp/collections?tab=check&notice={x['id']}"})
        add("rent_late", "Tenants behind with rent", True, "/erp/collections?tab=rent", "leases", {**branch, "unpaid_from": {"$ne": None, "$lt": today}}, ("unpaid_from", 1),
            ("id", "tenant_name", "property_title", "schedule", "unpaid_from"),
            lambda x: {"title": f"{x['tenant_name']} · {rupees(rent_position(x['schedule'], today)['arrears'])}", "sub": x["property_title"], "when": x["unpaid_from"], "link": f"/erp/leases/{x['id']}"})
        add("bills_late", "Bills past their date", False, "/erp/collections?tab=bills&status=overdue", "lease_charges", {**bf, "status": {"$in": OPEN_BILLS}, "due_date": {"$lt": today}},
            ("due_date", 1), ("lease_id", "label", "tenant_name", "amount", "paid", "due_date"),
            lambda x: {"title": f"{x['tenant_name']} · {rupees(x['amount'] - (x.get('paid') or 0))}", "sub": x["label"], "when": x["due_date"], "link": f"/erp/leases/{x['lease_id']}"})
    if edit("leases"):
        add("leases_ending", "Leases ending within 60 days", False, "/erp/leases?status=ending", "leases", {**scope(user, "leases"), "status": "active", "end_date": {"$lte": _in(60)}},
            ("end_date", 1), ("id", "tenant_name", "property_title", "end_date"), lambda x: {"title": x["tenant_name"], "sub": x["property_title"], "when": x["end_date"], "link": f"/erp/leases/{x['id']}"})
        add("to_give_back", "Money to give back to tenants who left", False, "/erp/leases?status=deposit", "leases",
            {**scope(user, "leases"), "status": "ended", "$or": [{"deposit_held": {"$gt": 0}}, {"overpaid": {"$gt": 0}}]}, ("end_date", 1),
            ("id", "tenant_name", "property_title", "end_date", "deposit_held", "overpaid"),
            lambda x: {"title": f"{x['tenant_name']} · {rupees((x.get('deposit_held') or 0) + (x.get('overpaid') or 0))}", "sub": x["property_title"], "when": x["end_date"], "link": f"/erp/leases/{x['id']}"})
        add("statements_to_pay", "Owners to pay", True, "/erp/statements?tab=to-pay", "owner_statements", {**seen_by(user), "payout_status": "pending_manual_transfer"}, ("month", 1),
            ("id", "owner_name", "month", "net_payable"), lambda x: {"title": f"{x['owner_name']} · {rupees(x['net_payable'])}", "sub": "Statement ready", "when": x["month"], "link": "/erp/statements?tab=to-pay"})
    if edit("maintenance"):
        mine, at = scope(user, "maintenance"), now_iso()
        ticket = lambda x: {"title": x["title"], "sub": f"{x['code']} · {x.get('property_title') or (x.get('raised_by') or {}).get('name') or ''}", "when": ist_day(x["created_at"]), "link": f"/erp/tickets/{x['id']}"}  # noqa: E731
        fields = ("id", "code", "title", "property_title", "raised_by", "created_at")
        add("requests_new", "Requests waiting for a first reply", True, "/erp/tickets?status=unanswered", "tickets",
            {**mine, "status": {"$in": OPEN_TICKETS}, "first_response_at": None}, ("created_at", 1), fields, ticket)
        add("requests_unread", "New messages on requests", False, "/erp/tickets?status=unread", "tickets", {**mine, "status": {"$in": OPEN_TICKETS}, "unread_staff": True, "first_response_at": {"$ne": None}},
            ("last_message_at", -1), fields, ticket)
        add("requests_late", "Requests past their time", False, "/erp/tickets?status=overdue", "tickets", {**mine, "status": {"$in": OPEN_TICKETS}, "due_at": {"$lt": at}}, ("due_at", 1), fields, ticket)
        add("repairs_late", "Repairs past their date", True, "/erp/maintenance?status=late", "work_orders",
            {**mine, "status": {"$in": ["open", "assigned", "in_progress"]}, "due_date": {"$ne": None, "$lt": today}}, ("due_date", 1), ("id", "code", "title", "property_title", "due_date"),
            lambda x: {"title": x["title"], "sub": f"{x['code']} · {x.get('property_title') or ''}", "when": x["due_date"], "link": f"/erp/maintenance?open={x['id']}"})
    if edit("shortstay"):
        stay = lambda x: {"title": x["guest_name"], "sub": f"{x['property_title']} · {say_days(x['check_in'], x['check_out'])}", "when": x["check_in"], "link": f"/erp/short-stay?booking={x['id']}"}  # noqa: E731
        fields = ("id", "guest_name", "property_title", "check_in", "check_out")
        for key, title, urgent, f in (
                ("stay_requests", "Stay requests to answer", True, {"status": "requested"}), ("stay_conflicts", "Double bookings", True, {"status": "conflict"}),
                ("arrivals", "Guests arriving today", True, {"status": "confirmed", "check_in": today}),
                ("departures", "Guests leaving today", True, {"status": "checked_in", "check_out": {"$lte": today}}),
                ("no_check_in", "Arrivals not checked in", True, {"status": "confirmed", "check_in": {"$lt": today}}),
                ("stay_details", "Platform bookings without guest details", False, {"needs_details": True, "status": {"$in": ["confirmed", "checked_in", "completed"]}}),
                ("stays_to_settle", "Stays to settle", False, {"settled": False, "status": "completed"})):
            add(key, title, urgent, f"/erp/short-stay?tab=bookings&show={key}", "bookings", {**bf, **f}, ("check_in", 1), fields, stay)
        add("calendars_down", "Platform calendars not updating", True, "/erp/short-stay?tab=homes", "stay_channels", {**bf, "active": {"$ne": False}, "last_sync_status": "failed"}, ("last_sync_at", 1),
            ("property_title", "platform", "last_sync_error"), lambda x: {"title": x.get("property_title"), "sub": x.get("last_sync_error") or x["platform"], "link": "/erp/short-stay?tab=homes"})
    if see("properties"):
        prop = lambda x: {"title": x["title"], "sub": f"{x['code']} · {x.get('locality') or ''}", "when": (x.get("authorization") or {}).get("expiry") or "", "link": f"/erp/properties/{x['id']}"}  # noqa: E731
        fields, mine = ("id", "code", "title", "locality", "authorization.expiry"), {"deleted": {"$ne": True}, **scope(user, "properties")}
        if can(user, "properties", "a"):
            add("to_verify", "Properties to verify", True, "/erp/properties?status=verification_pending", "properties", {**mine, "status": "verification_pending"}, ("created_at", 1), fields, prop)
        if edit("properties") or can(user, "properties", "p"):
            add("authorisations", "Owner authorisations ending", False, "/erp/properties?expiring=1", "properties",
                {**mine, "status": {"$in": ["published", "under_offer", "ready_to_market", "verified"]}, "authorization.expiry": {"$ne": None, "$lte": soon}}, ("authorization.expiry", 1), fields, prop)
        if can(user, "properties", "p"):
            add("to_publish", "Verified and ready for the website", False, "/erp/properties?status=ready_to_market", "properties", {**mine, "status": "ready_to_market"}, ("updated_at", -1), fields, prop)
    if see("finance"):
        add("invoices_late", "Invoices past their date", True, "/erp/finance?status=overdue", "invoices", {**scope(user, "finance"), "status": {"$in": OPEN_INVOICES}, "due_date": {"$lt": today}},
            ("due_date", 1), ("id", "number", "customer_name", "total", "paid", "credited", "due_date"),
            lambda x: {"title": f"{x['customer_name']} · {rupees(x['total'] - x['paid'] - (x.get('credited') or 0))}", "sub": x["number"], "when": x["due_date"], "link": f"/erp/finance?open={x['id']}"})
    if see("tasks"):
        add("tasks", "My tasks due", True, "/erp/tasks", "tasks", {"assigned_to": user["id"], "status": {"$ne": "done"}, "due_date": {"$ne": None, "$lte": today}}, ("due_date", 1), ("title", "due_date", "id"),
            lambda x: {"title": x["title"], "when": x["due_date"], "link": f"/erp/tasks?open={x['id']}"})
        if edit("shortstay"):
            add("cleaning", "Cleaning today", False, "/erp/tasks?kind=cleaning", "tasks", {**bf, "kind": "cleaning", "status": {"$ne": "done"}, "due_date": {"$lte": today}}, ("due_date", 1), ("title", "due_date", "id"),
                lambda x: {"title": x["title"], "when": x["due_date"], "link": f"/erp/tasks?open={x['id']}"})
    if see("documents") and can(user, "documents", "w"):
        add("documents_ending", "My documents about to expire", False, "/erp/documents?expiring=1", "documents", {"is_latest": True, "uploaded_by": user["id"], "expiry_date": {"$ne": None, "$lte": soon}},
            ("expiry_date", 1), ("original_name", "doc_type", "expiry_date"), lambda x: {"title": x["original_name"], "sub": x["doc_type"], "when": x["expiry_date"], "link": "/erp/documents?expiring=1"})
    decides = [k for k, (module, right, _) in KINDS.items() if can(user, module, right)]
    if decides:
        add("approvals", "Waiting for your approval", True, "/erp/approvals", "approvals", {"status": "pending", "kind": {"$in": decides}, "requested_by": {"$ne": user["id"]}}, ("created_at", 1),
            ("id", "summary", "requested_by_name", "created_at"), lambda x: {"title": x["summary"], "sub": f"Asked by {x['requested_by_name']}", "when": ist_day(x["created_at"]), "link": "/erp/approvals"})
    return out


async def _month_to_close(user):
    """Last month's owner statements, from the first of the month until they are done."""
    if not can(user, "leases", "w"):
        return None
    month = add_month(today_str()[:7], -1)
    n = len(await owners_waiting(month, user))
    return {"key": "statements_to_settle", "title": f"Owner statements to make for {month}", "count": n, "urgent": False,
            "link": f"/erp/statements?tab=to-settle&month={month}", "items": []} if n else None


async def counts(user):
    """{entry: number}, for the menu."""
    rows = _entries(user)
    got = await asyncio.gather(*(db[coll].count_documents(f) for _, _, _, _, coll, f, _, _, _ in rows))
    return {r[0]: n for r, n in zip(rows, got, strict=True) if n}


async def todo(user):
    """The full list: urgent things first."""
    async def one(entry):
        key, title, urgent, link, coll, f, sort, fields, line = entry
        n = await db[coll].count_documents(f)
        if not n:
            return None
        rows = await db[coll].find(f, {"_id": 0, **dict.fromkeys(fields, 1)}).sort(*sort).limit(SHOW).to_list(SHOW)
        return {"key": key, "title": title, "count": n, "urgent": urgent, "link": link, "items": [line(x) for x in rows]}
    out = [x for x in await asyncio.gather(*(one(e) for e in _entries(user)), _month_to_close(user)) if x]
    return sorted(out, key=lambda x: not x["urgent"])
