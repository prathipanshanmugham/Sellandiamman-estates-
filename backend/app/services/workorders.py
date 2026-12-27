"""Repair jobs (work orders): making them, finishing them and who pays.

We pay the vendor. The cost then comes back from the owner in their next statement, from the tenant as a bill, or
stays ours. A job made from a service request keeps the request up to date."""
from fastapi import HTTPException

from app.core.access import check_branch, reach
from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.domain.money import r2, rupees
from app.services.ledger import post_ledger, reverse_for

ACTIVE = ("open", "assigned", "in_progress")
DONE = ("completed", "closed")
WORDS = {"open": "without a vendor", "assigned": "with a vendor", "in_progress": "being done", "completed": "finished", "closed": "closed", "cancelled": "cancelled"}
FLOW = {"open": ("assigned", "in_progress", "completed", "cancelled"), "assigned": ("open", "in_progress", "completed", "cancelled"),
        "in_progress": ("assigned", "completed", "cancelled"), "completed": ("closed", "in_progress"), "closed": ("in_progress",),
        "cancelled": ("open",)}


def event(user, text):
    return {"at": now_iso(), "by": user["name"], "event": text}


async def work_order_or_404(wid, user):
    wo = await db.work_orders.find_one({"id": wid, **reach(user, "maintenance")}, {"_id": 0})
    if not wo:
        raise HTTPException(404, "Repair job not found")
    return wo


async def _vendor(vid):
    if not vid:
        return None
    v = await db.vendors.find_one({"id": vid, "active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1})
    if not v:
        raise HTTPException(422, "Vendor not found")
    return v


async def _tenant_lease(pid):
    lease = await db.leases.find_one({"property_id": pid, "status": "active"}, {"_id": 0, "schedule": 0})
    if not lease:
        raise HTTPException(422, "Nobody is renting this property, so the tenant cannot be charged")
    return lease


async def create_work_order(data, user, ticket_id=None):
    prop = await db.properties.find_one({"id": data["property_id"], "deleted": {"$ne": True}},
                                        {"_id": 0, "title": 1, "code": 1, "assigned_manager": 1, "branch_id": 1, "owner_id": 1})
    if not prop:
        raise HTTPException(404, "Property not found")
    check_branch(user, prop.get("branch_id"))
    vendor = await _vendor(data.get("vendor_id"))
    if data["charge_to"] == "tenant":
        await _tenant_lease(data["property_id"])
    wo = {"id": new_id(), "code": await next_code("wo", "WO-", 5), **data, "property_title": prop["title"], "property_code": prop["code"],
          "branch_id": prop.get("branch_id"), "vendor_name": vendor and vendor["name"], "status": "assigned" if vendor else "open",
          "actual_cost": None, "completed_at": None, "completed_on": None, "statement_id": None, "ticket_id": ticket_id,
          "history": [event(user, "Created")], "created_by": user["id"], "created_at": now_iso()}
    await db.work_orders.insert_one(dict(wo))
    if prop.get("assigned_manager") != user["id"]:
        await notify([prop.get("assigned_manager")], f"Repair job {wo['code']}: {wo['title']}", prop["title"], f"/erp/maintenance?open={wo['id']}",
                     dedupe=f"wo:{wo['id']}")
    return wo


async def change_work_order(wo, data, user):
    """Edits a job or moves it on. `data` holds only what changes."""
    st, note = data.pop("status", None), data.pop("note", None)
    cost, done_on = data.pop("actual_cost", None), data.pop("completed_on", None)
    if st == wo["status"]:
        st = None
    if st != "completed" and any(v is not None and v != wo.get(k) for k, v in (("actual_cost", cost), ("completed_on", done_on))):
        raise HTTPException(422, "The cost is entered when the job is finished. To correct it, reopen the job first.")
    if data and wo["status"] in (*DONE, "cancelled") and st not in ("in_progress", "open"):
        raise HTTPException(422, "This job is finished. Reopen it to change its details.")
    if "vendor_id" in data:
        vendor = await _vendor(data["vendor_id"])
        data["vendor_name"] = vendor and vendor["name"]
        if vendor and wo["status"] == "open" and not st:
            st = "assigned"
    if data.get("charge_to") == "tenant":
        await _tenant_lease(wo["property_id"])
    if st and st not in FLOW[wo["status"]]:
        raise HTTPException(422, f"This job is {WORDS[wo['status']]}, so it cannot be {WORDS[st]} next")
    if st == "completed":
        return await _complete({**wo, **data}, data, cost, done_on, note, user)
    if st and wo["status"] in DONE and st == "in_progress":
        return await _reopen(wo, data, note, user)
    upd = {**data, **({"status": st} if st else {}), "updated_at": now_iso()}
    text = note or (WORDS[st].capitalize() if st else "Details changed")
    r = await db.work_orders.update_one({"id": wo["id"], "status": wo["status"]}, {"$set": upd, "$push": {"history": event(user, text)}})
    if not r.matched_count:
        raise HTTPException(409, "Someone else changed this job. Please refresh.")
    if st == "cancelled" and wo.get("ticket_id"):
        from app.services.tickets import work_order_cancelled
        await work_order_cancelled(wo, user, note)
    await audit(user, "work_order_updated", "maintenance", wo["id"], upd)
    return {**wo, **upd}


async def _complete(wo, data, cost, done_on, note, user):
    if cost is None:
        raise HTTPException(422, "Enter what the job cost")
    cost, day = r2(cost), done_on or today_str()
    if day > today_str():
        raise HTTPException(422, "The day the work was finished cannot be in the future")
    prop = await db.properties.find_one({"id": wo["property_id"]}, {"_id": 0, "owner_id": 1}) or {}
    upd = {**data, "status": "completed", "actual_cost": cost, "completed_on": day, "completed_at": now_iso(), "updated_at": now_iso(),
           "owner_id": prop.get("owner_id")}  # who owned the home when it was repaired pays for it
    lease = await _tenant_lease(wo["property_id"]) if wo["charge_to"] == "tenant" and cost > 0 else None
    r = await db.work_orders.update_one({"id": wo["id"], "status": {"$in": list(ACTIVE)}},
                                        {"$set": upd, "$push": {"history": event(user, note or f"Finished, cost {rupees(cost)}")}})
    if not r.modified_count:
        raise HTTPException(409, "This job was already finished")
    if cost > 0:
        await post_ledger("company", "out", cost, "work_order", wo["id"], f"Vendor paid {wo['code']}: {wo['title']}", user, wo.get("vendor_id"),
                          "expense:maintenance", wo.get("branch_id"))
    if lease:
        upd["charge_id"] = await _bill_tenant(wo, lease, cost, day, user)
        await db.work_orders.update_one({"id": wo["id"]}, {"$set": {"charge_id": upd["charge_id"]}})
    if wo.get("ticket_id"):
        from app.services.tickets import work_order_done
        await work_order_done(wo, user)
    await audit(user, "work_order_completed", "maintenance", wo["id"], {"cost": cost, "charge_to": wo["charge_to"]})
    return {**wo, **upd}


async def _bill_tenant(wo, lease, cost, day, user):
    """The repair cost as a bill on the tenant's lease, to be paid to us."""
    from app.services.logins import tenant_user_ids
    c = {"id": new_id(), "code": await next_code("bill", "BL-", 5), "lease_id": lease["id"], "lease_code": lease["code"],
         "property_id": lease["property_id"], "property_title": lease["property_title"], "owner_id": lease.get("owner_id"),
         "customer_id": lease.get("customer_id"), "branch_id": lease.get("branch_id"), "tenant_name": lease["tenant_name"], "kind": "repair",
         "label": f"Repair: {wo['title']}"[:80], "period": day[:7], "period_to": None, "consumer_no": None, "reading_prev": None,
         "reading_curr": None, "rate": None, "fixed": 0, "due_date": day, "mode": "collect", "payee": "company", "notes": wo["code"], "units": None,
         "amount": cost, "paid": 0.0, "status": "due", "work_order_id": wo["id"], "created_by": user["id"], "created_at": now_iso()}
    await db.lease_charges.insert_one(dict(c))
    await notify(await tenant_user_ids(lease), f"New bill: {c['label']}", rupees(cost), "/tenant/bills", dedupe=f"bill:{c['id']}")
    return c["id"]


async def _reopen(wo, data, note, user):
    """Undoes finishing a job: the vendor payment is reversed and an unpaid tenant bill for it is removed."""
    if wo.get("statement_id"):
        raise HTTPException(422, "The owner was already charged for this job in a statement, so it cannot be reopened")
    if wo.get("charge_id"):
        gone = await db.lease_charges.delete_one({"id": wo["charge_id"], "paid": {"$in": [0, None]}})
        if not gone.deleted_count:
            raise HTTPException(422, "The tenant has already paid part of the bill for this job")
    upd = {**data, "status": "in_progress", "actual_cost": None, "completed_on": None, "completed_at": None, "charge_id": None, "owner_id": None,
           "updated_at": now_iso()}
    r = await db.work_orders.update_one({"id": wo["id"], "status": {"$in": list(DONE)}},
                                        {"$set": upd, "$push": {"history": event(user, note or "Reopened")}})
    if not r.modified_count:
        raise HTTPException(409, "Someone else changed this job. Please refresh.")
    await reverse_for("work_order", wo["id"], f"{wo['code']} reopened", user)
    if wo.get("ticket_id"):
        await db.tickets.update_one({"id": wo["ticket_id"], "status": "resolved"}, {"$set": {"status": "in_progress", "resolved_at": None}})
    await audit(user, "work_order_reopened", "maintenance", wo["id"])
    return {**wo, **upd}
