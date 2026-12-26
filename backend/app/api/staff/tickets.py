"""Service requests, staff side."""
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.api.staff.maintenance import WorkOrderIn, create_wo
from app.core.access import can, check_branch, home_branch, require, scope
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.notify import notify
from app.domain.tickets import FLOW, SLA, STATUSES, TICKET_TYPES, cat_label
from app.services.tickets import create_ticket, due_after, message, property_for_ticket, save_ticket_file, tell_customer

router = APIRouter()
LIST_FIELDS = {"_id": 0, "messages": 0}


class TicketIn(BaseModel):
    category: str
    title: str = Field(min_length=3, max_length=160)
    description: Optional[str] = Field(None, max_length=3000)
    priority: str = Field("medium", pattern=r"^(low|medium|high|urgent)$")
    property_id: Optional[str] = None
    preferred_time: Optional[str] = Field(None, max_length=120)
    permission_to_enter: bool = False


class StaffTicketIn(TicketIn):
    lease_id: Optional[str] = None
    customer_id: Optional[str] = None
    channel: str = Field("phone", pattern=r"^(phone|whatsapp|walk_in|email|staff)$")
    assigned_to: Optional[str] = None


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=3000)
    internal: bool = False


class TicketPatch(BaseModel):
    status: Optional[str] = None
    assigned_to: Optional[str] = None
    priority: Optional[str] = Field(None, pattern=r"^(low|medium|high|urgent)$")
    category: Optional[str] = None
    note: Optional[str] = Field(None, max_length=1000)


class WoIn(BaseModel):
    vendor_id: Optional[str] = None
    quote_amount: Optional[float] = Field(None, ge=0)
    charge_to: str = Field("owner", pattern=r"^(owner|company)$")
    due_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


async def _get_staff(user, tid):
    t = await db.tickets.find_one({"id": tid, **scope(user, "maintenance")}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found")
    return t


@router.get("/tickets/options")
async def staff_options(user=Depends(require("maintenance", "r"))):
    return {"categories": [{"key": k, "label": v[0], "group": v[1]} for k, v in TICKET_TYPES.items()],
            "statuses": STATUSES, "flow": FLOW, "sla": SLA}


@router.get("/tickets")
async def list_tickets(status: Optional[str] = None, category: Optional[str] = None, mine: bool = False,
                       q: Optional[str] = None, user=Depends(require("maintenance", "r"))):
    f = scope(user, "maintenance")
    if status == "active":
        f["status"] = {"$in": ["open", "acknowledged", "in_progress", "on_hold"]}
    elif status:
        f["status"] = status
    if category:
        f["category"] = category
    if mine:
        f["assigned_to"] = user["id"]
    if q:
        f["$or"] = [{"title": {"$regex": q[:40], "$options": "i"}}, {"code": {"$regex": q[:20], "$options": "i"}},
                    {"property_title": {"$regex": q[:40], "$options": "i"}}, {"raised_by.name": {"$regex": q[:40], "$options": "i"}}]
    rows = await db.tickets.find(f, LIST_FIELDS).sort("last_message_at", -1).to_list(1000)
    n = now_iso()
    for r in rows:
        active = r["status"] in ("open", "acknowledged", "in_progress", "on_hold")
        r["overdue"] = active and r.get("due_at", n) < n
        r["reply_overdue"] = active and not r.get("first_response_at") and r.get("respond_by", n) < n
        r["category_label"] = cat_label(r["category"])
    return rows


@router.get("/tickets/stats")
async def ticket_stats(user=Depends(require("maintenance", "r"))):
    rows = await list_tickets(user=user)
    active = [r for r in rows if r["status"] in ("open", "acknowledged", "in_progress", "on_hold")]
    rated = [r["rating"]["stars"] for r in rows if r.get("rating")]
    return {"active": len(active), "new": sum(1 for r in rows if r["status"] == "open"),
            "overdue": sum(1 for r in active if r["overdue"]), "unanswered": sum(1 for r in active if r["reply_overdue"]),
            "unread": sum(1 for r in active if r.get("unread_staff")),
            "avg_rating": round(sum(rated) / len(rated), 1) if rated else None, "rated": len(rated)}


@router.post("/tickets")
async def staff_create(body: StaffTicketIn, user=Depends(require("maintenance", "w"))):
    data = body.model_dump()
    if body.lease_id:
        lease = await db.leases.find_one({"id": body.lease_id, **scope(user, "leases")} if can(user, "leases", "r") else {"id": body.lease_id},
                                         {"_id": 0, "property_id": 1, "customer_id": 1, "owner_id": 1})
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
    t = await create_ticket(data, user, "staff", body.channel)
    t["first_response_at"] = now_iso()
    await db.tickets.update_one({"id": t["id"]}, {"$set": {"first_response_at": t["first_response_at"], "unread_customer": False}})
    await tell_customer(t, f"We logged your request {t['code']}", t["title"])
    return t


@router.get("/tickets/{tid}")
async def staff_get(tid: str, user=Depends(require("maintenance", "r"))):
    t = await _get_staff(user, tid)
    t["category_label"] = cat_label(t["category"])
    t["files"] = await db.documents.find({"entity_type": "ticket", "entity_id": tid, "is_latest": True},
                                         {"_id": 0, "stored_name": 0}).sort("created_at", 1).to_list(100)
    if t.get("work_order_id"):
        t["work_order"] = await db.work_orders.find_one({"id": t["work_order_id"]}, {"_id": 0, "history": 0})
    if t.get("customer_id"):
        t["customer"] = await db.customers.find_one({"id": t["customer_id"]}, {"_id": 0, "id": 1, "code": 1, "name": 1,
                                                                               "phone": 1, "email": 1, "language": 1})
    if t.get("lease_id"):
        t["lease"] = await db.leases.find_one({"id": t["lease_id"]}, {"_id": 0, "id": 1, "code": 1, "tenant_name": 1,
                                                                     "tenant_phone": 1, "status": 1})
    if t.get("unread_staff"):
        await db.tickets.update_one({"id": tid}, {"$set": {"unread_staff": False}})
    return t


@router.patch("/tickets/{tid}")
async def staff_update(tid: str, body: TicketPatch, user=Depends(require("maintenance", "w"))):
    t = await _get_staff(user, tid)
    upd, events = {"updated_at": now_iso()}, []
    if body.status and body.status != t["status"]:
        if body.status not in FLOW[t["status"]]:
            raise HTTPException(422, f"Cannot move a {t['status'].replace('_', ' ')} ticket to {body.status.replace('_', ' ')}")
        upd["status"] = body.status
        events.append(f"Status: {body.status.replace('_', ' ')}")
        if body.status == "resolved":
            upd["resolved_at"] = now_iso()
        if body.status == "closed":
            upd["closed_at"] = now_iso()
        if not t.get("first_response_at"):
            upd["first_response_at"] = now_iso()
    if body.assigned_to is not None and body.assigned_to != t.get("assigned_to"):
        if body.assigned_to:
            a = await db.users.find_one({"id": body.assigned_to, "active": True}, {"_id": 0, "id": 1, "name": 1, "role": 1})
            if not a or a["role"] in ("owner", "investor", "tenant", "buyer"):
                raise HTTPException(422, "Assign the ticket to a staff member")
            upd.update({"assigned_to": a["id"], "assigned_name": a["name"]})
            events.append(f"Assigned to {a['name']}")
            await notify([a["id"]], f"Ticket {t['code']} assigned to you", t["title"], f"/erp/tickets/{tid}", dedupe=f"tka:{tid}:{a['id']}")
        else:
            upd.update({"assigned_to": None, "assigned_name": None})
            events.append("Unassigned")
    if body.priority and body.priority != t["priority"]:
        upd.update({"priority": body.priority, "due_at": due_after(body.priority, 1, t["created_at"]),
                    "respond_by": due_after(body.priority, 0, t["created_at"])})
        events.append(f"Priority: {body.priority}")
    if body.category and body.category != t["category"]:
        if body.category not in TICKET_TYPES:
            raise HTTPException(422, "Unknown category")
        upd.update({"category": body.category, "group": TICKET_TYPES[body.category][1]})
        events.append(f"Type: {cat_label(body.category)}")
    if not events and not body.note:
        return t
    msgs = [message(user, e, "staff", kind="event") for e in events]
    if body.note:
        msgs.append(message(user, body.note.strip(), "staff"))
        upd["unread_customer"] = True
        upd["last_message_at"] = now_iso()
        if not t.get("first_response_at"):
            upd["first_response_at"] = now_iso()
        if t["status"] == "open" and "status" not in upd:
            upd["status"] = "acknowledged"
    await db.tickets.update_one({"id": tid}, {"$set": upd, "$push": {"messages": {"$each": msgs}}})
    await audit(user, "ticket_updated", "maintenance", tid, {k: v for k, v in upd.items() if k != "updated_at"})
    nt = {**t, **upd}
    if "status" in upd or body.note:
        what = f"is {upd['status'].replace('_', ' ')}" if "status" in upd else "has a reply"
        await tell_customer(nt, f"Your request {t['code']} {what}", body.note or t["title"])
    return {**nt, "messages": t["messages"] + msgs}


@router.post("/tickets/{tid}/messages")
async def staff_message(tid: str, body: MessageIn, user=Depends(require("maintenance", "w"))):
    t = await _get_staff(user, tid)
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
        await tell_customer(t, f"Reply on your request {t['code']}", body.text[:140])
    return m


@router.post("/tickets/{tid}/files")
async def staff_file(tid: str, file: UploadFile = File(...), user=Depends(require("maintenance", "w"))):
    await _get_staff(user, tid)
    return await save_ticket_file(tid, file, user, "staff")


@router.post("/tickets/{tid}/work-order")
async def to_work_order(tid: str, body: WoIn, user=Depends(require("maintenance", "w"))):
    t = await _get_staff(user, tid)
    if not t.get("property_id"):
        raise HTTPException(422, "Link the ticket to a property first")
    if t.get("work_order_id"):
        raise HTTPException(409, "This ticket already has a work order")
    wo = await create_wo(WorkOrderIn(property_id=t["property_id"], title=f"{t['title']} ({t['code']})",
                                     description=t.get("description"), category=t["group"], priority=t["priority"],
                                     due_date=body.due_date, vendor_id=body.vendor_id, quote_amount=body.quote_amount,
                                     charge_to=body.charge_to, reported_by=f"{t['raised_by']['name']} ({t['raised_by']['role']})"), user)
    await db.work_orders.update_one({"id": wo["id"]}, {"$set": {"ticket_id": tid}})
    upd = {"work_order_id": wo["id"], "updated_at": now_iso()}
    if t["status"] in ("open", "acknowledged", "on_hold"):
        upd["status"] = "in_progress"
    if not t.get("first_response_at"):
        upd["first_response_at"] = now_iso()
    await db.tickets.update_one({"id": tid}, {"$set": upd, "$push": {"messages": message(user, f"Work order {wo['code']} raised", "staff", kind="event")}})
    if upd.get("status"):
        await tell_customer(t, f"Work has been scheduled for {t['code']}", t["title"])
    return {**t, **upd, "work_order": wo}
