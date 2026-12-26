"""Service requests, staff side."""
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core.access import can, check_branch, home_branch, reach, require, scope
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.notify import notify
from app.core.paging import Page, find_page, paging
from app.core.roles import PORTAL_ROLES
from app.core.text import DATE, given, one_of, search
from app.domain.tickets import ACTIVE, FLOW, SLA, SOON, STATUS_WORDS, STATUSES, TICKET_TYPES, cat_label
from app.services.customers import customer_named
from app.services.rent import lease_or_404
from app.services.tickets import (
    cancel_job_of,
    create_ticket,
    due_after,
    message,
    owner_may_see,
    property_for_ticket,
    save_ticket_file,
    tell_customer,
    ticket_files,
)
from app.services.workorders import create_work_order

router = APIRouter()
PRIORITY = r"^(low|medium|high|urgent)$"


class TicketIn(BaseModel):
    category: str
    title: str = Field(min_length=3, max_length=160)
    description: Optional[str] = Field(None, max_length=3000)
    priority: str = Field("medium", pattern=PRIORITY)
    property_id: Optional[str] = None
    preferred_time: Optional[str] = Field(None, max_length=120)
    permission_to_enter: bool = False


class StaffTicketIn(TicketIn):
    lease_id: Optional[str] = None
    customer_id: Optional[str] = None
    for_role: Optional[str] = Field(None, pattern=r"^(tenant|owner|buyer)$")
    channel: str = Field("phone", pattern=r"^(phone|whatsapp|walk_in|email|staff)$")
    assigned_to: Optional[str] = None


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=3000)
    internal: bool = False


class TicketPatch(BaseModel):
    status: Optional[str] = Field(None, pattern=one_of(*STATUS_WORDS))
    assigned_to: Optional[str] = None
    priority: Optional[str] = Field(None, pattern=PRIORITY)
    category: Optional[str] = None
    note: Optional[str] = Field(None, max_length=1000)


class WoIn(BaseModel):
    vendor_id: Optional[str] = None
    quote_amount: Optional[float] = Field(None, ge=0)
    charge_to: str = Field("owner", pattern=r"^(owner|company|tenant)$")
    due_date: Optional[str] = Field(None, pattern=DATE)


async def _ticket(user, tid):
    t = await db.tickets.find_one({"id": tid, **reach(user, "maintenance")}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Request not found")
    return t


def _flags(t, at):
    active = t["status"] in ACTIVE
    t["overdue"] = active and (t.get("due_at") or at) < at
    t["reply_overdue"] = active and not t.get("first_response_at") and (t.get("respond_by") or at) < at
    t["category_label"] = cat_label(t["category"])
    return t


@router.get("/tickets/options")
async def staff_options(user=Depends(require("maintenance", "r"))):
    return {"categories": [{"key": k, "label": v[0], "group": v[1]} for k, v in TICKET_TYPES.items()],
            "statuses": STATUSES, "flow": FLOW, "sla": SLA}


def _groups(at):
    live = {"status": {"$in": ACTIVE}}
    return {"active": live, "new": {"status": "open"}, "unanswered": {**live, "first_response_at": None},
            "overdue": {**live, "due_at": {"$lt": at}}, "unread": {**live, "unread_staff": True}, "done": {"status": {"$in": ["resolved", "closed"]}}}


@router.get("/tickets")
async def list_tickets(status: Optional[str] = None, category: Optional[str] = None, mine: bool = False, q: Optional[str] = None,
                       property_id: Optional[str] = None, page: Page = Depends(paging), user=Depends(require("maintenance", "r"))):
    """status: active, new, unanswered, overdue, unread, done, or one exact status."""
    at = now_iso()
    f = {**scope(user, "maintenance"), **(_groups(at).get(status) or ({"status": status} if status else {}))}
    f.update(given(category=category, property_id=property_id, assigned_to=user["id"] if mine else None))
    f = search(f, q, "title", "code", "property_title", "raised_by.name")
    out = await find_page("tickets", f, page, {"messages": 0}, (("last_message_at", -1),))
    return {**out, "items": [_flags(t, at) for t in out["items"]]}


@router.get("/tickets/stats")
async def ticket_stats(user=Depends(require("maintenance", "r"))):
    base = scope(user, "maintenance")
    out = {k: await db.tickets.count_documents({**base, **g}) for k, g in _groups(now_iso()).items()}
    rated = await db.tickets.aggregate([{"$match": {**base, "rating": {"$ne": None}}},
                                        {"$group": {"_id": None, "avg": {"$avg": "$rating.stars"}, "n": {"$sum": 1}}}]).to_list(1)
    return {**out, "avg_rating": round(rated[0]["avg"], 1) if rated else None, "rated": rated[0]["n"] if rated else 0}


@router.post("/tickets")
async def staff_create(body: StaffTicketIn, user=Depends(require("maintenance", "w"))):
    data = body.model_dump()
    if body.lease_id:
        lease = await lease_or_404(body.lease_id, user) if can(user, "leases") else await db.leases.find_one({"id": body.lease_id}, {"_id": 0})
        if not lease:
            raise HTTPException(404, "Lease not found")
        data["property_id"] = data.get("property_id") or lease["property_id"]
        data["customer_id"] = data.get("customer_id") or lease.get("customer_id")
    if data.get("property_id"):
        p = await property_for_ticket(data["property_id"])
        if not p:
            raise HTTPException(404, "Property not found")
        check_branch(user, p.get("branch_id"))
    else:
        data["branch_id"] = home_branch(user)
    data["customer_id"] = await customer_named(data.get("customer_id"))
    t = await create_ticket(data, user, "staff", body.channel, body.for_role)
    await tell_customer(t, f"We logged your request {t['code']}", t["title"])
    if t.get("assigned_to") and t["assigned_to"] != user["id"]:
        await notify([t["assigned_to"]], f"Request {t['code']} is yours now", t["title"], f"/erp/tickets/{t['id']}", dedupe=f"tka:{t['id']}:{t['assigned_to']}")
    return t


@router.get("/tickets/{tid}")
async def staff_get(tid: str, user=Depends(require("maintenance", "r"))):
    t = _flags(await _ticket(user, tid), now_iso())
    t["files"] = await ticket_files(tid, user["id"])
    if t.get("work_order_id"):
        t["work_order"] = await db.work_orders.find_one({"id": t["work_order_id"]}, {"_id": 0, "history": 0})
    if t.get("customer_id"):
        t["customer"] = await db.customers.find_one({"id": t["customer_id"]}, {"_id": 0, "id": 1, "code": 1, "name": 1, "phone": 1, "email": 1, "language": 1})
    if t.get("lease_id"):
        t["lease"] = await db.leases.find_one({"id": t["lease_id"]}, {"_id": 0, "id": 1, "code": 1, "tenant_name": 1, "tenant_phone": 1, "status": 1})
    if t.get("unread_staff"):
        await db.tickets.update_one({"id": tid}, {"$set": {"unread_staff": False}})
    return t


@router.patch("/tickets/{tid}")
async def staff_update(tid: str, body: TicketPatch, user=Depends(require("maintenance", "w"))):
    t = await _ticket(user, tid)
    upd, events, at = {"updated_at": now_iso()}, [], now_iso()
    if body.status and body.status != t["status"]:
        if body.status not in FLOW[t["status"]]:
            raise HTTPException(422, f"This request is {STATUS_WORDS[t['status']]}, so it cannot be {STATUS_WORDS[body.status]} next")
        upd["status"] = body.status
        events.append(STATUS_WORDS[body.status].capitalize())
        if body.status == "resolved":
            upd["resolved_at"] = at
        elif body.status == "closed":
            upd["closed_at"] = at
        elif t["status"] in ("resolved", "closed"):  # opened again: the clock starts afresh
            upd.update({"resolved_at": None, "closed_at": None, "due_at": due_after(t["priority"], 1)})
    if body.assigned_to is not None and body.assigned_to != (t.get("assigned_to") or ""):
        if body.assigned_to:
            a = await db.users.find_one({"id": body.assigned_to, "active": True, "role": {"$nin": PORTAL_ROLES}}, {"_id": 0, "id": 1, "name": 1})
            if not a:
                raise HTTPException(422, "Choose a staff member")
            upd.update({"assigned_to": a["id"], "assigned_name": a["name"]})
            events.append(f"{a['name']} is looking after it")
            if a["id"] != user["id"]:
                await notify([a["id"]], f"Request {t['code']} is yours now", t["title"], f"/erp/tickets/{tid}", dedupe=f"tka:{tid}:{a['id']}")
        else:
            upd.update({"assigned_to": None, "assigned_name": None})
            events.append("Waiting for someone to look after it")
    if body.priority and body.priority != t["priority"]:
        upd.update({"priority": body.priority, "due_at": due_after(body.priority, 1, t["created_at"]),
                    "respond_by": due_after(body.priority, 0, t["created_at"])})
        events.append(f"How soon: {SOON[body.priority]}")
    if body.category and body.category != t["category"]:
        if body.category not in TICKET_TYPES:
            raise HTTPException(422, "Choose what kind of request it is")
        group = TICKET_TYPES[body.category][1]
        upd.update({"category": body.category, "group": group, "visible_to_owner": owner_may_see(group, t.get("for_role") or t["raised_by"]["role"])})
        events.append(f"Now under: {cat_label(body.category)}")
    if not events and not body.note:
        return t
    msgs = [message(user, e, "staff", kind="event") for e in events]
    if (body.note or "status" in upd) and not t.get("first_response_at"):
        upd["first_response_at"] = at
    if body.note:
        msgs.append(message(user, body.note.strip(), "staff"))
        upd.update({"unread_customer": True, "last_message_at": at})
        if t["status"] == "open":
            upd.setdefault("status", "acknowledged")
    r = await db.tickets.update_one({"id": tid, "status": t["status"]}, {"$set": upd, "$push": {"messages": {"$each": msgs}}})
    if not r.matched_count:
        raise HTTPException(409, "Someone else changed this request. Please refresh.")
    if upd.get("status") == "cancelled":
        await cancel_job_of(t, user)
    await audit(user, "ticket_updated", "maintenance", tid, {k: v for k, v in upd.items() if k != "updated_at"})
    nt = {**t, **upd}
    if "status" in upd or body.note:
        what = f"is {STATUS_WORDS[upd['status']]}" if "status" in upd else "has an answer"
        await tell_customer(nt, f"Your request {t['code']} {what}", body.note or t["title"])
    return {**nt, "messages": t["messages"] + msgs}


@router.post("/tickets/{tid}/messages")
async def staff_message(tid: str, body: MessageIn, user=Depends(require("maintenance", "w"))):
    t = await _ticket(user, tid)
    m = message(user, body.text.strip(), "staff", internal=body.internal)
    upd = {"updated_at": now_iso()}
    if not body.internal:
        upd.update({"last_message_at": now_iso(), "unread_customer": True})
        if not t.get("first_response_at"):
            upd["first_response_at"] = now_iso()
        if t["status"] == "open":
            upd["status"] = "acknowledged"
    await db.tickets.update_one({"id": tid}, {"$set": upd, "$push": {"messages": m}})
    if not body.internal:
        await tell_customer(t, f"An answer to your request {t['code']}", body.text[:140])
    return m


@router.post("/tickets/{tid}/files")
async def staff_file(tid: str, file: UploadFile = File(...), internal: bool = Form(False), user=Depends(require("maintenance", "w"))):
    await _ticket(user, tid)
    return await save_ticket_file(tid, file, user, "staff", internal)


@router.post("/tickets/{tid}/work-order")
async def to_work_order(tid: str, body: WoIn, user=Depends(require("maintenance", "w"))):
    """Makes a repair job for a vendor from the request."""
    t = await _ticket(user, tid)
    if not t.get("property_id"):
        raise HTTPException(422, "Say which property it is about first")
    if t.get("work_order_id"):
        raise HTTPException(409, "This request already has a repair job")
    if t["status"] in ("closed", "cancelled"):
        raise HTTPException(422, "This request is closed. Reopen it first.")
    wo = await create_work_order({"property_id": t["property_id"], "title": f"{t['title']} ({t['code']})", "description": t.get("description"),
                                  "category": t["group"], "priority": t["priority"], "due_date": body.due_date, "vendor_id": body.vendor_id,
                                  "quote_amount": body.quote_amount, "charge_to": body.charge_to,
                                  "reported_by": f"{t['raised_by']['name']} ({t['raised_by']['role']})"}, user, ticket_id=tid)
    upd = {"work_order_id": wo["id"], "updated_at": now_iso(), "first_response_at": t.get("first_response_at") or now_iso()}
    if t["status"] != "in_progress":
        upd["status"] = "in_progress"
    r = await db.tickets.update_one({"id": tid, "work_order_id": None}, {"$set": upd, "$push": {
        "messages": message(user, f"Somebody is being sent (job {wo['code']})", "staff", kind="event")}})
    if not r.modified_count:
        await db.work_orders.delete_one({"id": wo["id"]})
        raise HTTPException(409, "This request already has a repair job")
    if upd.get("status"):
        await tell_customer(t, f"We are sending somebody for your request {t['code']}", t["title"])
    return {**t, **upd, "work_order": wo}
