"""Service requests, customer side (every portal)."""
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.api.staff.tickets import TicketIn
from app.core.access import portal_user
from app.core.clock import now, now_iso
from app.core.db import db
from app.core.files import file_link
from app.domain.tickets import ACTIVE, ROLE_CATS, TICKET_TYPES, cat_label
from app.services.buyers import buyer_records
from app.services.tickets import cancel_job_of, create_ticket, due_after, message, save_ticket_file, tell_staff, ticket_files

router = APIRouter()
# What a customer sees of a request; the rest is for staff.
SHOWN = ("id", "code", "category", "group", "title", "description", "priority", "property_id", "property_title", "property_code", "lease_id",
         "channel", "preferred_time", "permission_to_enter", "status", "resolved_at", "closed_at", "rating", "created_at", "updated_at",
         "last_message_at", "unread_customer")


class RateIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=1000)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=3000)


class CancelIn(BaseModel):
    reason: Optional[str] = Field(None, max_length=300)


class ReopenIn(BaseModel):
    text: Optional[str] = Field(None, max_length=1000)


def _mine(user):
    """The requests this customer may follow: their own, those staff logged for them, and repairs on an owner's property."""
    who = [{"raised_by.user_id": user["id"]}]
    if user["role"] in ("tenant", "buyer"):
        who.append({"customer_id": user["customer_id"]})
    elif user["role"] == "owner":
        who.append({"owner_id": user["owner_id"], "visible_to_owner": True})
    elif user["role"] == "investor":
        who.append({"investor_id": user["investor_id"]})
    return {"$or": who}


async def _my_places(user):
    """The properties (and leases) this customer may raise requests for."""
    role, leases = user["role"], []
    if role == "tenant":
        leases = await db.leases.find({"customer_id": user["customer_id"]}, {"_id": 0, "id": 1, "code": 1, "property_id": 1,
                                                                             "status": 1, "end_date": 1}).to_list(50)
        pids = [ls["property_id"] for ls in leases if ls["status"] == "active"] or [ls["property_id"] for ls in leases]
    elif role == "owner":
        pids = await db.properties.distinct("id", {"owner_id": user["owner_id"], "deleted": {"$ne": True}})
    elif role == "buyer":
        _, leads, deals = await buyer_records(user["customer_id"])
        shared = await db.lead_activities.distinct("property_id", {"lead_id": {"$in": [x["id"] for x in leads]}, "kind": "shared_listing"})
        pids = [d["property_id"] for d in deals if d.get("property_id")] + [p for p in shared if p]
    else:
        pids = []
    props = await db.properties.find({"id": {"$in": pids}}, {"_id": 0, "id": 1, "title": 1, "code": 1, "locality": 1, "city": 1}).to_list(500) if pids else []
    return props, leases


async def _get_mine(user, tid):
    t = await db.tickets.find_one({"id": tid, **_mine(user)}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Request not found")
    return t


def _can_reply(t, user):
    """The person who raised it, or the one it was logged for. An owner only follows a tenant's repair."""
    return (t["raised_by"].get("user_id") == user["id"] or bool(t.get("customer_id") and t["customer_id"] == user.get("customer_id"))
            or bool(t.get("for_role") == "owner" and t.get("owner_id") and t["owner_id"] == user.get("owner_id")))


def _customer_view(t, user):
    by = t["raised_by"]
    return {**{k: t.get(k) for k in SHOWN}, "category_label": cat_label(t["category"]), "can_reply": _can_reply(t, user),
            "raised_by": {"name": by.get("name"), "role": by.get("role"), "me": by.get("user_id") == user["id"]},
            "assigned_name": (t.get("assigned_name") or "").split(" ")[0] or None, "owner_sees": bool(t.get("visible_to_owner")),
            "messages": [{k: v for k, v in m.items() if k != "user_id"} for m in t.get("messages", []) if not m.get("internal")]}


@router.get("/my/ticket-options")
async def my_options(user=Depends(portal_user)):
    props, leases = await _my_places(user)
    cats = ROLE_CATS.get(user["role"], ["other"])
    return {"categories": [{"key": k, "label": cat_label(k), "group": TICKET_TYPES[k][1]} for k in cats],
            "properties": props, "leases": leases}


@router.get("/my/tickets")
async def my_tickets(status: Optional[str] = None, user=Depends(portal_user)):
    f = _mine(user)
    if status == "active":
        f["status"] = {"$in": ACTIVE}
    rows = await db.tickets.find(f, {"_id": 0}).sort("last_message_at", -1).to_list(300)
    out = []
    for t in rows:
        v = _customer_view(t, user)
        v["message_count"] = len(v.pop("messages"))
        out.append(v)
    return out


@router.post("/my/tickets")
async def my_create(body: TicketIn, user=Depends(portal_user)):
    role = user["role"]
    props, leases = await _my_places(user)
    if body.category not in ROLE_CATS.get(role, []):
        raise HTTPException(422, "Choose a type of request")
    data = body.model_dump()
    if body.property_id and body.property_id not in {p["id"] for p in props}:
        raise HTTPException(404, "Property not found")
    if not body.property_id and len(props) == 1 and role in ("tenant", "owner"):
        data["property_id"] = props[0]["id"]
    if role in ("tenant", "buyer"):
        c = await db.customers.find_one({"id": user["customer_id"]}, {"_id": 0, "branch_id": 1})
        data.update({"customer_id": user["customer_id"], "branch_id": c and c.get("branch_id")})
    if role == "tenant" and data.get("property_id"):
        here = sorted((x for x in leases if x["property_id"] == data["property_id"]), key=lambda x: (x["status"] != "active", x["end_date"]))
        data["lease_id"] = here[0]["id"] if here else None
    if role == "owner":
        data["owner_id"] = user["owner_id"]
    if role == "investor":
        inv = await db.investors.find_one({"id": user["investor_id"]}, {"_id": 0, "branch_id": 1, "rm_id": 1}) or {}
        data.update({"investor_id": user["investor_id"], "branch_id": inv.get("branch_id"), "assigned_to": inv.get("rm_id")})
    t = await create_ticket(data, user, role, "portal")
    await tell_staff(t, f"New request {t['code']}: {t['title']}", f"{cat_label(t['category'])} · {user['name']}")
    return _customer_view(t, user)


@router.get("/my/tickets/{tid}")
async def my_get(tid: str, user=Depends(portal_user)):
    t = await _get_mine(user, tid)
    v = _customer_view(t, user)
    v["files"] = await ticket_files(tid, user["id"], customer=True)
    if t.get("work_order_id"):
        v["work_order"] = await db.work_orders.find_one({"id": t["work_order_id"]}, {"_id": 0, "code": 1, "status": 1, "due_date": 1})
    if t.get("unread_customer") and v["can_reply"]:
        await db.tickets.update_one({"id": tid}, {"$set": {"unread_customer": False}})
    return v


async def _writable(user, tid):
    t = await _get_mine(user, tid)
    if not _can_reply(t, user):
        raise HTTPException(403, "You can follow this request but not reply to it")
    return t


@router.post("/my/tickets/{tid}/messages")
async def my_message(tid: str, body: TextIn, user=Depends(portal_user)):
    t = await _writable(user, tid)
    if t["status"] == "cancelled":
        raise HTTPException(422, "This request was cancelled. Please send a new one.")
    m = message(user, body.text.strip(), user["role"])
    await db.tickets.update_one({"id": tid}, {"$set": {"updated_at": now_iso(), "last_message_at": now_iso(), "unread_staff": True},
                                              "$push": {"messages": m}})
    await tell_staff(t, f"Reply on {t['code']} from {user['name']}", body.text[:140])
    return m


@router.post("/my/tickets/{tid}/files")
async def my_file(tid: str, file: UploadFile = File(...), user=Depends(portal_user)):
    t = await _writable(user, tid)
    if t["status"] in ("cancelled", "closed"):
        raise HTTPException(422, "This request is closed")
    return await save_ticket_file(tid, file, user, user["role"])


@router.post("/my/tickets/{tid}/files/{did}/link")
async def my_file_link(tid: str, did: str, user=Depends(portal_user)):
    await _get_mine(user, tid)
    if not any(d["id"] == did for d in await ticket_files(tid, customer=True)):
        raise HTTPException(404, "File not found")
    return file_link(did, user["id"])


@router.post("/my/tickets/{tid}/cancel")
async def my_cancel(tid: str, body: CancelIn, user=Depends(portal_user)):
    t = await _writable(user, tid)
    if t["status"] not in ("open", "acknowledged", "on_hold"):
        raise HTTPException(422, "Work has started on this request; reply to it instead")
    reason = (body.reason or "").strip() or "No longer needed"
    await db.tickets.update_one({"id": tid}, {"$set": {"status": "cancelled", "updated_at": now_iso(), "unread_staff": True},
                                              "$push": {"messages": message(user, f"Cancelled: {reason}", user["role"], kind="event")}})
    await cancel_job_of(t, user)
    await tell_staff(t, f"{t['code']} cancelled by {user['name']}", reason)
    return {"ok": True}


@router.post("/my/tickets/{tid}/reopen")
async def my_reopen(tid: str, body: ReopenIn, user=Depends(portal_user)):
    t = await _writable(user, tid)
    if t["status"] not in ("resolved", "closed"):
        raise HTTPException(422, "Only a finished request can be opened again")
    if t.get("closed_at") and t["closed_at"] < (now() - timedelta(days=30)).isoformat():
        raise HTTPException(422, "This request was closed more than 30 days ago. Please send a new one.")
    text = (body.text or "").strip() or "It is still not fixed"
    upd = {"status": "in_progress", "resolved_at": None, "closed_at": None, "rating": None, "due_at": due_after(t["priority"], 1),
           "updated_at": now_iso(), "last_message_at": now_iso(), "unread_staff": True}
    job = await db.work_orders.find_one({"id": t.get("work_order_id")}, {"_id": 0, "status": 1}) if t.get("work_order_id") else None
    if job and job["status"] in ("completed", "closed", "cancelled"):
        upd["work_order_id"] = None  # the old job is over; staff can make a new one
    await db.tickets.update_one({"id": tid}, {
        "$set": upd,
        "$push": {"messages": {"$each": [message(user, "Reopened", user["role"], kind="event"), message(user, text, user["role"])]}}})
    await tell_staff(t, f"{t['code']} reopened by {user['name']}", text)
    return {"ok": True}


@router.post("/my/tickets/{tid}/rate")
async def my_rate(tid: str, body: RateIn, user=Depends(portal_user)):
    t = await _writable(user, tid)
    if t["status"] not in ("resolved", "closed"):
        raise HTTPException(422, "You can rate a request once it is done")
    rating = {"stars": body.stars, "comment": body.comment, "at": now_iso()}
    said = f"Rated {body.stars}/5" + (f": {body.comment}" if body.comment else "")
    await db.tickets.update_one({"id": tid}, {
        "$set": {"rating": rating, "status": "closed", "closed_at": t.get("closed_at") or now_iso(), "updated_at": now_iso(), "unread_customer": False},
        "$push": {"messages": message(user, said, user["role"], kind="event")}})
    if body.stars <= 2:
        await tell_staff(t, f"Low rating on {t['code']} ({body.stars}/5)", body.comment or t["title"])
    return {"ok": True, "rating": rating}
