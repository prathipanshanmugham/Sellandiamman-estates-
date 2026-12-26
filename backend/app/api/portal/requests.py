"""Service requests, customer side (every portal)."""
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.api.portal.buyer import buyer_records
from app.api.staff.tickets import MessageIn, TicketIn
from app.core.access import portal_user
from app.core.clock import now, now_iso
from app.core.db import db
from app.domain.tickets import ROLE_CATS, TICKET_TYPES, cat_label
from app.services.tickets import create_ticket, file_link, message, save_ticket_file, tell_staff

router = APIRouter()


class RateIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=1000)


async def _my_context(user):
    """Ticket filter and the properties this customer may raise requests for."""
    role, uid = user["role"], user["id"]
    props, leases = [], []
    if role == "tenant":
        leases = await db.leases.find({"customer_id": user["customer_id"]}, {"_id": 0, "id": 1, "code": 1, "property_id": 1,
                                                                             "status": 1, "end_date": 1}).to_list(50)
        pids = [ls["property_id"] for ls in leases]
        f = {"$or": [{"raised_by.user_id": uid}, {"customer_id": user["customer_id"]}]}
    elif role == "owner":
        pids = [p["id"] for p in await db.properties.find({"owner_id": user["owner_id"], "deleted": {"$ne": True}}, {"_id": 0, "id": 1}).to_list(500)]
        f = {"$or": [{"raised_by.user_id": uid}, {"owner_id": user["owner_id"], "visible_to_owner": True}]}
    elif role == "buyer":
        _, leads, deals = await buyer_records(user["customer_id"])
        shared = await db.lead_activities.find({"lead_id": {"$in": [x["id"] for x in leads]}, "kind": "shared_listing"},
                                               {"_id": 0, "property_id": 1}).to_list(500)
        pids = list(dict.fromkeys([d["property_id"] for d in deals if d.get("property_id")] +
                                  [a["property_id"] for a in shared if a.get("property_id")]))
        f = {"$or": [{"raised_by.user_id": uid}, {"customer_id": user["customer_id"]}]}
    else:
        pids = []
        f = {"raised_by.user_id": uid}
    if pids:
        props = await db.properties.find({"id": {"$in": pids}}, {"_id": 0, "id": 1, "title": 1, "code": 1, "locality": 1, "city": 1}).to_list(500)
    return f, props, leases


async def _get_mine(user, tid):
    f, _, _ = await _my_context(user)
    t = await db.tickets.find_one({"id": tid, **f}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Request not found")
    return t


def _customer_view(t, user):
    out = {k: v for k, v in t.items() if k not in ("messages", "assigned_to", "unread_staff", "work_order_id")}
    out["messages"] = [m for m in t.get("messages", []) if not m.get("internal")]
    out["category_label"] = cat_label(t["category"])
    out["can_reply"] = t["raised_by"].get("user_id") == user["id"] or (t.get("customer_id") and t.get("customer_id") == user.get("customer_id"))
    out["assigned_name"] = (t.get("assigned_name") or "").split(" ")[0] or None
    return out


@router.get("/my/ticket-options")
async def my_options(user=Depends(portal_user)):
    _, props, leases = await _my_context(user)
    cats = ROLE_CATS.get(user["role"], ["other"])
    return {"categories": [{"key": k, "label": cat_label(k), "group": TICKET_TYPES[k][1]} for k in cats],
            "properties": props, "leases": leases}


@router.get("/my/tickets")
async def my_tickets(user=Depends(portal_user)):
    f, _, _ = await _my_context(user)
    rows = await db.tickets.find(f, {"_id": 0}).sort("last_message_at", -1).to_list(500)
    out = []
    for t in rows:
        v = _customer_view(t, user)
        v["message_count"] = len(v.pop("messages"))
        out.append(v)
    return out


@router.post("/my/tickets")
async def my_create(body: TicketIn, user=Depends(portal_user)):
    _, props, leases = await _my_context(user)
    if body.category not in ROLE_CATS.get(user["role"], []):
        raise HTTPException(422, "Choose a type of request")
    data = body.model_dump()
    if body.property_id and body.property_id not in {p["id"] for p in props}:
        raise HTTPException(404, "Property not found")
    if not body.property_id and len(props) == 1 and user["role"] in ("tenant", "owner"):
        data["property_id"] = props[0]["id"]
    if user["role"] in ("tenant", "buyer"):
        data["customer_id"] = user["customer_id"]
        c = await db.customers.find_one({"id": user["customer_id"]}, {"_id": 0, "branch_id": 1})
        data["branch_id"] = c and c.get("branch_id")
    if user["role"] == "tenant" and data.get("property_id"):
        ls = next((x for x in leases if x["property_id"] == data["property_id"] and x["status"] == "active"), None) or \
            next((x for x in leases if x["property_id"] == data["property_id"]), None)
        data["lease_id"] = ls and ls["id"]
    if user["role"] == "owner":
        data["owner_id"] = user["owner_id"]
    if user["role"] == "investor":
        inv = await db.investors.find_one({"id": user["investor_id"]}, {"_id": 0, "branch_id": 1, "rm_id": 1})
        data["branch_id"] = inv and inv.get("branch_id")
        data["assigned_to"] = inv and inv.get("rm_id")
    t = await create_ticket(data, user, user["role"], "portal")
    await tell_staff(t, f"New request {t['code']}: {t['title']}", f"{cat_label(t['category'])} · {user['name']}")
    return _customer_view(t, user)


@router.get("/my/tickets/{tid}")
async def my_get(tid: str, user=Depends(portal_user)):
    t = await _get_mine(user, tid)
    v = _customer_view(t, user)
    v["files"] = [d for d in await db.documents.find({"entity_type": "ticket", "entity_id": tid, "is_latest": True},
                                                     {"_id": 0, "stored_name": 0}).sort("created_at", 1).to_list(100)]
    if t.get("work_order_id"):
        wo = await db.work_orders.find_one({"id": t["work_order_id"]}, {"_id": 0, "code": 1, "status": 1, "due_date": 1})
        v["work_order"] = wo
    if t.get("unread_customer") and v["can_reply"]:
        await db.tickets.update_one({"id": tid}, {"$set": {"unread_customer": False}})
    return v


async def _mine_writable(user, tid):
    t = await _get_mine(user, tid)
    if not _customer_view(t, user)["can_reply"]:
        raise HTTPException(403, "You can follow this request but not reply to it")
    return t


@router.post("/my/tickets/{tid}/messages")
async def my_message(tid: str, body: MessageIn, user=Depends(portal_user)):
    t = await _mine_writable(user, tid)
    if t["status"] == "cancelled":
        raise HTTPException(422, "This request was cancelled. Raise a new one.")
    m = message(user, body.text.strip(), user["role"])
    await db.tickets.update_one({"id": tid}, {"$set": {"updated_at": now_iso(), "last_message_at": now_iso(), "unread_staff": True},
                                              "$push": {"messages": m}})
    await tell_staff(t, f"Reply on {t['code']} from {user['name']}", body.text[:140])
    return m


@router.post("/my/tickets/{tid}/files")
async def my_file(tid: str, file: UploadFile = File(...), user=Depends(portal_user)):
    t = await _mine_writable(user, tid)
    if t["status"] in ("cancelled", "closed"):
        raise HTTPException(422, "This request is closed")
    return await save_ticket_file(tid, file, user, user["role"])


@router.post("/my/tickets/{tid}/files/{did}/link")
async def my_file_link(tid: str, did: str, user=Depends(portal_user)):
    await _get_mine(user, tid)
    d = await db.documents.find_one({"id": did, "entity_type": "ticket", "entity_id": tid}, {"_id": 0, "id": 1})
    if not d:
        raise HTTPException(404, "File not found")
    return file_link(did, user["id"])


@router.post("/my/tickets/{tid}/cancel")
async def my_cancel(tid: str, body: dict, user=Depends(portal_user)):
    t = await _mine_writable(user, tid)
    if t["status"] not in ("open", "acknowledged", "on_hold"):
        raise HTTPException(422, "Work has started on this request; reply to it instead")
    reason = str(body.get("reason") or "No longer needed")[:300]
    await db.tickets.update_one({"id": tid}, {"$set": {"status": "cancelled", "updated_at": now_iso(), "unread_staff": True},
                                              "$push": {"messages": message(user, f"Cancelled: {reason}", user["role"], kind="event")}})
    await tell_staff(t, f"{t['code']} cancelled by {user['name']}", reason)
    return {"ok": True}


@router.post("/my/tickets/{tid}/reopen")
async def my_reopen(tid: str, body: dict, user=Depends(portal_user)):
    t = await _mine_writable(user, tid)
    if t["status"] not in ("resolved", "closed"):
        raise HTTPException(422, "Only a resolved request can be reopened")
    if t.get("closed_at") and t["closed_at"] < (now() - timedelta(days=30)).isoformat():
        raise HTTPException(422, "This request was closed more than 30 days ago. Please raise a new one.")
    text = str(body.get("text") or "It is still not fixed")[:1000]
    await db.tickets.update_one({"id": tid}, {"$set": {"status": "in_progress", "resolved_at": None, "closed_at": None, "rating": None,
                                                       "updated_at": now_iso(), "last_message_at": now_iso(), "unread_staff": True},
                                              "$push": {"messages": {"$each": [message(user, "Reopened", user["role"], kind="event"), message(user, text, user["role"])]}}})
    await tell_staff(t, f"{t['code']} reopened by {user['name']}", text)
    return {"ok": True}


@router.post("/my/tickets/{tid}/rate")
async def my_rate(tid: str, body: RateIn, user=Depends(portal_user)):
    t = await _mine_writable(user, tid)
    if t["status"] not in ("resolved", "closed"):
        raise HTTPException(422, "You can rate a request once it is resolved")
    rating = {"stars": body.stars, "comment": body.comment, "at": now_iso()}
    await db.tickets.update_one({"id": tid}, {"$set": {"rating": rating, "status": "closed", "closed_at": t.get("closed_at") or now_iso(),
                                                       "updated_at": now_iso(), "unread_customer": False},
                                              "$push": {"messages": message(user, f"Rated {body.stars}/5" + (f": {body.comment}" if body.comment else ""), user["role"], kind="event")}})
    if body.stars <= 2:
        await tell_staff(t, f"Low rating on {t['code']} ({body.stars}/5)", body.comment or t["title"])
    return {"ok": True, "rating": rating}
