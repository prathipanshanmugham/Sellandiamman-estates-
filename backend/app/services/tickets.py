"""Service requests: raising them, telling people, files."""
from datetime import datetime, timedelta

import jwt
from fastapi import HTTPException

from app.core.audit import audit
from app.core.clock import now, now_iso
from app.core.config import JWT_ALG, JWT_SECRET
from app.core.db import db
from app.core.files import DOC_TYPES, IMAGE_TYPES, save_upload
from app.core.ids import new_id, next_code
from app.core.notify import notify, notify_roles
from app.domain.tickets import PORTAL_HOME, SLA, TICKET_TYPES


def due_after(priority, hours_index, start=None):
    base = datetime.fromisoformat(start) if start else now()
    return (base + timedelta(hours=SLA[priority][hours_index])).isoformat()


def message(user, text, by_role, internal=False, kind="message"):
    return {"id": new_id(), "at": now_iso(), "user_id": user["id"] if user else None,
            "by": (user or {}).get("name") or "System", "by_role": by_role, "text": text, "internal": internal, "kind": kind}


async def property_for_ticket(pid):
    return await db.properties.find_one({"id": pid, "deleted": {"$ne": True}},
                                        {"_id": 0, "id": 1, "title": 1, "code": 1, "owner_id": 1, "branch_id": 1,
                                         "assigned_manager": 1, "locality": 1, "city": 1})


async def tell_staff(t, title, body=""):
    link = f"/erp/tickets/{t['id']}"
    targets = [t.get("assigned_to")]
    if t.get("property_id"):
        p = await property_for_ticket(t["property_id"])
        targets.append(p and p.get("assigned_manager"))
    if any(targets):
        await notify(targets, title, body, link, dedupe=f"tk:{t['id']}:{now_iso()}")
    if not t.get("assigned_to"):
        await notify_roles(["branch_manager"], title, body, link, dedupe=f"tk:{t['id']}:{now_iso()}", branch_id=t.get("branch_id"))


async def tell_customer(t, title, body=""):
    """Tells the customer(s) who can see this ticket in their portal."""
    ids, f = set(), []
    if t.get("raised_by", {}).get("user_id"):
        ids.add(t["raised_by"]["user_id"])
    if t.get("customer_id"):
        f.append({"customer_id": t["customer_id"], "role": {"$in": ["tenant", "buyer"]}})
    if f:
        for u in await db.users.find({"$or": f, "active": True}, {"_id": 0, "id": 1}).to_list(50):
            ids.add(u["id"])
    users = await db.users.find({"id": {"$in": list(ids)}, "active": True}, {"_id": 0, "id": 1, "role": 1}).to_list(50)
    for u in users:
        await notify([u["id"]], title, body, f"{PORTAL_HOME.get(u['role'], '/')}/{t['id']}", dedupe=f"tkc:{t['id']}:{now_iso()}")


async def create_ticket(data, user, by_role, channel):
    """data: category, title, description, priority, property_id, lease_id, customer_id, owner_id, preferred_time,
    permission_to_enter, assigned_to."""
    if data["category"] not in TICKET_TYPES:
        raise HTTPException(422, "Choose a type of request")
    prop = await property_for_ticket(data["property_id"]) if data.get("property_id") else None
    if data.get("property_id") and not prop:
        raise HTTPException(404, "Property not found")
    group = TICKET_TYPES[data["category"]][1]
    t = {"id": new_id(), "code": await next_code("ticket", "TK-", 5), "category": data["category"],
         "group": group, "title": data["title"].strip(), "description": (data.get("description") or "").strip() or None,
         "priority": data.get("priority") or "medium", "property_id": prop and prop["id"],
         "property_title": prop and prop["title"], "property_code": prop and prop["code"],
         "owner_id": data.get("owner_id") or (prop and prop.get("owner_id")),
         "branch_id": (prop and prop.get("branch_id")) or data.get("branch_id"),
         "lease_id": data.get("lease_id"), "customer_id": data.get("customer_id"),
         "visible_to_owner": group == "repair" or by_role == "owner",
         "raised_by": {"user_id": user["id"], "name": user.get("name"), "role": by_role}, "channel": channel,
         "preferred_time": data.get("preferred_time"), "permission_to_enter": bool(data.get("permission_to_enter")),
         "status": "open", "assigned_to": data.get("assigned_to"), "assigned_name": None, "work_order_id": None,
         "respond_by": due_after(data.get("priority") or "medium", 0), "due_at": due_after(data.get("priority") or "medium", 1),
         "first_response_at": None, "resolved_at": None, "closed_at": None, "rating": None, "files": [],
         "messages": [], "created_at": now_iso(), "updated_at": now_iso(), "last_message_at": now_iso(),
         "unread_staff": by_role != "staff", "unread_customer": by_role == "staff"}
    if t["assigned_to"]:
        a = await db.users.find_one({"id": t["assigned_to"]}, {"_id": 0, "name": 1})
        t["assigned_name"] = a and a["name"]
    if t["description"]:
        t["messages"].append(message(user, t["description"], by_role if by_role != "staff" else "staff", kind="message"))
    await db.tickets.insert_one(dict(t))
    await audit(user, "ticket_created", "maintenance", t["id"], {"category": t["category"], "by": by_role})
    return t


async def on_work_order_done(wo, user):
    """Called when a linked work order is completed: the ticket becomes resolved and the customer is told."""
    t = await db.tickets.find_one({"work_order_id": wo["id"]}, {"_id": 0})
    if not t or t["status"] in ("resolved", "closed", "cancelled"):
        return
    await db.tickets.update_one({"id": t["id"]}, {"$set": {"status": "resolved", "resolved_at": now_iso(), "updated_at": now_iso(),
                                                           "unread_customer": True, "last_message_at": now_iso()},
                                                  "$push": {"messages": message(user, "The work is complete. If anything is still not right, reopen this request.", "staff")}})
    await tell_customer(t, f"Your request {t['code']} is resolved", t["title"])


async def save_ticket_file(tid, file, user, by_role):
    saved = await save_upload(file, {*IMAGE_TYPES, *DOC_TYPES} if by_role == "staff" else {*IMAGE_TYPES, "application/pdf"})
    n = await db.documents.count_documents({"entity_type": "ticket", "entity_id": tid})
    if n >= 20:
        raise HTTPException(422, "A ticket can hold up to 20 files")
    d = {"id": new_id(), **saved, "entity_type": "ticket", "entity_id": tid, "doc_type": "photo" if saved["content_type"] in IMAGE_TYPES else "other",
         "expiry_date": None, "notes": None, "version": 1, "is_latest": True, "previous_id": None, "public_approved": False,
         "uploaded_by": user["id"], "uploaded_by_name": user["name"], "by_role": by_role, "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    await db.tickets.update_one({"id": tid}, {"$push": {"messages": message(user, f"Added {d['original_name']}", by_role if by_role != "staff" else "staff", kind="file")},
                                              "$set": {"updated_at": now_iso(), "last_message_at": now_iso(),
                                                       ("unread_staff" if by_role != "staff" else "unread_customer"): True}})
    d.pop("stored_name")
    return d


def file_link(did, uid):
    tok = jwt.encode({"doc": did, "uid": uid, "typ": "file", "exp": now() + timedelta(minutes=5)}, JWT_SECRET, algorithm=JWT_ALG)
    return {"url": f"/api/files/{tok}", "expires_in": 300}
