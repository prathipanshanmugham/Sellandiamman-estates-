"""Service requests: raising them, telling people, files, and staying in step with the repair job made from them."""
from datetime import datetime, timedelta

from fastapi import HTTPException

from app.core.audit import audit
from app.core.clock import now, now_iso
from app.core.db import db
from app.core.files import DOC_TYPES, IMAGE_TYPES, preview_link, save_upload
from app.core.ids import new_id, next_code
from app.core.notify import notify, notify_roles
from app.domain.tickets import ACTIVE, KEEP_RESOLVED_DAYS, PORTAL_HOME, SLA, TICKET_TYPES

MAX_FILES = 20


def due_after(priority, hours_index, start=None):
    base = datetime.fromisoformat(start) if start else now()
    return (base + timedelta(hours=SLA[priority][hours_index])).isoformat()


def message(user, text, by_role, internal=False, kind="message"):
    return {"id": new_id(), "at": now_iso(), "user_id": user["id"] if user else None,
            "by": (user or {}).get("name") or "System", "by_role": by_role, "text": text, "internal": internal, "kind": kind}


def owner_may_see(group, for_role):
    """Owners follow repairs on their property and anything they asked for themselves."""
    return group == "repair" or for_role == "owner"


async def property_for_ticket(pid):
    return await db.properties.find_one({"id": pid, "deleted": {"$ne": True}},
                                        {"_id": 0, "id": 1, "title": 1, "code": 1, "owner_id": 1, "branch_id": 1,
                                         "assigned_manager": 1, "locality": 1, "city": 1})


# ---------------- Telling people ----------------
async def tell_staff(t, title, body=""):
    """The person handling the request and the property's manager; else the branch managers; else the directors."""
    link, key = f"/erp/tickets/{t['id']}", f"tk:{t['id']}:{now_iso()}"
    targets = [t.get("assigned_to")]
    if t.get("property_id"):
        p = await property_for_ticket(t["property_id"])
        targets.append(p and p.get("assigned_manager"))
    if any(targets):
        return await notify(targets, title, body, link, dedupe=key)
    managers = await db.users.count_documents({"role": "branch_manager", "active": True, "branch_ids": {"$in": [t.get("branch_id"), []]}})
    await notify_roles(["branch_manager"] if managers else ["director", "super_admin"], title, body, link, dedupe=key,
                       branch_id=t.get("branch_id") if managers else None)


async def tell_customer(t, title, body=""):
    """The customer(s) this request belongs to, in their own portal."""
    who = []
    if t["raised_by"].get("role") != "staff" and t["raised_by"].get("user_id"):
        who.append({"id": t["raised_by"]["user_id"]})
    if t.get("customer_id"):
        who.append({"customer_id": t["customer_id"], "role": {"$in": ["tenant", "buyer"]}})
    if t.get("for_role") == "owner" and t.get("owner_id"):
        who.append({"owner_id": t["owner_id"], "role": "owner"})
    if not who:
        return
    for u in await db.users.find({"$or": who, "active": True}, {"_id": 0, "id": 1, "role": 1}).to_list(50):
        if u["role"] in PORTAL_HOME:
            await notify([u["id"]], title, body, f"{PORTAL_HOME[u['role']]}/{t['id']}", dedupe=f"tkc:{t['id']}:{now_iso()}")


# ---------------- Raising ----------------
async def create_ticket(data, user, by_role, channel, for_role=None):
    """by_role is who typed it in (a portal role or 'staff'); for_role is the kind of customer it is for."""
    if data["category"] not in TICKET_TYPES:
        raise HTTPException(422, "Choose a type of request")
    prop = await property_for_ticket(data["property_id"]) if data.get("property_id") else None
    if data.get("property_id") and not prop:
        raise HTTPException(404, "Property not found")
    group, priority, t = TICKET_TYPES[data["category"]][1], data.get("priority") or "medium", now_iso()
    for_role = for_role or (by_role if by_role != "staff" else "tenant" if data.get("lease_id") else None)
    assigned = await db.users.find_one({"id": data["assigned_to"], "active": True}, {"_id": 0, "id": 1, "name": 1}) if data.get("assigned_to") else None
    tk = {"id": new_id(), "code": await next_code("ticket", "TK-", 5), "category": data["category"], "group": group,
          "title": data["title"].strip(), "description": (data.get("description") or "").strip() or None, "priority": priority,
          "property_id": prop and prop["id"], "property_title": prop and prop["title"], "property_code": prop and prop["code"],
          "owner_id": data.get("owner_id") or (prop and prop.get("owner_id")), "branch_id": (prop and prop.get("branch_id")) or data.get("branch_id"),
          "lease_id": data.get("lease_id"), "customer_id": data.get("customer_id"), "investor_id": data.get("investor_id"), "for_role": for_role,
          "visible_to_owner": owner_may_see(group, for_role), "raised_by": {"user_id": user["id"], "name": user.get("name"), "role": by_role},
          "channel": channel, "preferred_time": data.get("preferred_time"), "permission_to_enter": bool(data.get("permission_to_enter")),
          "status": "open", "assigned_to": assigned and assigned["id"], "assigned_name": assigned and assigned["name"], "work_order_id": None,
          "respond_by": due_after(priority, 0), "due_at": due_after(priority, 1), "first_response_at": t if by_role == "staff" else None,
          "resolved_at": None, "closed_at": None, "rating": None, "messages": [], "created_at": t, "updated_at": t, "last_message_at": t,
          "unread_staff": by_role != "staff", "unread_customer": False}
    if tk["description"]:
        tk["messages"].append(message(user, tk["description"], by_role))
    await db.tickets.insert_one(dict(tk))
    await audit(user, "ticket_created", "maintenance", tk["id"], {"category": tk["category"], "by": by_role})
    return tk


# ---------------- In step with the repair job ----------------
async def work_order_done(wo, user):
    """The job is finished: the request becomes resolved and the customer is told."""
    t = await db.tickets.find_one({"id": wo["ticket_id"], "status": {"$in": ACTIVE}}, {"_id": 0})
    if not t:
        return
    await db.tickets.update_one({"id": t["id"]}, {
        "$set": {"status": "resolved", "resolved_at": now_iso(), "updated_at": now_iso(), "unread_customer": True, "last_message_at": now_iso()},
        "$push": {"messages": message(user, "The work is complete. If anything is still not right, reopen this request.", "staff")}})
    await tell_customer(t, f"Your request {t['code']} is resolved", t["title"])


async def work_order_cancelled(wo, user, why=None):
    """The job was called off: the request needs a new plan, and a new job can be made for it."""
    text = f"Work order {wo['code']} cancelled" + (f": {why}" if why else "")
    await db.tickets.update_one({"id": wo["ticket_id"], "work_order_id": wo["id"]}, {
        "$set": {"work_order_id": None, "updated_at": now_iso()}, "$push": {"messages": message(user, text, "staff", internal=True, kind="event")}})


async def cancel_job_of(t, user):
    """A cancelled request calls off its job, unless work has already begun."""
    if not t.get("work_order_id"):
        return
    r = await db.work_orders.update_one({"id": t["work_order_id"], "status": {"$in": ["open", "assigned"]}}, {
        "$set": {"status": "cancelled", "updated_at": now_iso()},
        "$push": {"history": {"at": now_iso(), "by": user["name"], "event": f"Request {t['code']} was cancelled"}}})
    if not r.modified_count:
        await tell_staff(t, f"{t['code']} was cancelled but its job has begun", t["title"])


async def close_resolved():
    """Requests the customer has not come back to for a week after they were resolved are closed."""
    before = (now() - timedelta(days=KEEP_RESOLVED_DAYS)).isoformat()
    r = await db.tickets.update_many({"status": "resolved", "resolved_at": {"$lt": before}}, {
        "$set": {"status": "closed", "closed_at": now_iso()},
        "$push": {"messages": message(None, f"Closed after {KEEP_RESOLVED_DAYS} days without further messages", "staff", kind="event")}})
    return r.modified_count


# ---------------- Files ----------------
async def ticket_files(tid, user_id=None, customer=False):
    """The files on a request; photos come with a small picture for the person looking (user_id)."""
    f = {"entity_type": "ticket", "entity_id": tid, "is_latest": True, **({"internal": {"$ne": True}} if customer else {})}
    rows = await db.documents.find(f, {"_id": 0, "stored_name": 0}).sort("created_at", 1).to_list(100)
    return [{**d, "preview": preview_link(d["id"], user_id) if user_id and d.get("content_type") in IMAGE_TYPES else None} for d in rows]


async def save_ticket_file(tid, file, user, by_role, internal=False):
    """Files from staff can be kept internal, for example a vendor's quote."""
    if await db.documents.count_documents({"entity_type": "ticket", "entity_id": tid}) >= MAX_FILES:
        raise HTTPException(422, f"A request can hold up to {MAX_FILES} files")
    saved = await save_upload(file, {*IMAGE_TYPES, *DOC_TYPES} if by_role == "staff" else {*IMAGE_TYPES, "application/pdf"})
    internal = internal and by_role == "staff"
    d = {"id": new_id(), **saved, "entity_type": "ticket", "entity_id": tid, "doc_type": "photo" if saved["content_type"] in IMAGE_TYPES else "other",
         "expiry_date": None, "notes": None, "version": 1, "is_latest": True, "previous_id": None, "public_approved": False, "internal": internal,
         "uploaded_by": user["id"], "uploaded_by_name": user["name"], "by_role": by_role, "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    upd = {"updated_at": now_iso()}
    if not internal:
        upd.update({"last_message_at": now_iso(), ("unread_customer" if by_role == "staff" else "unread_staff"): True})
    await db.tickets.update_one({"id": tid}, {"$set": upd, "$push": {
        "messages": message(user, f"Added {d['original_name']}", by_role, internal=internal, kind="file")}})
    d.pop("stored_name")
    return d
