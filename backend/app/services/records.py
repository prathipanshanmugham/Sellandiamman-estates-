"""Finds the record a document or agreement belongs to, checks that the person may open it, and names it in words."""
from fastapi import HTTPException

from app.core.access import can, reach
from app.core.db import db

# type: (collection, area of the app, fields that name it)
KINDS = {"property": ("properties", "properties", ("code", "title")), "lead": ("leads", "leads", ("code", "name")), "deal": ("deals", "deals", ("code", "title")),
         "lease": ("leases", "leases", ("code", "tenant_name")), "owner": ("owners", "owners", ("code", "name")),
         "booking": ("bookings", "shortstay", ("code", "guest_name")), "work_order": ("work_orders", "maintenance", ("code", "title")),
         "vendor": ("vendors", "maintenance", ("name",)), "customer": ("customers", "customers", ("code", "name")),
         "investor": ("investors", "investors", ("code", "name")), "inv_project": ("inv_projects", "investors", ("code", "name")),
         "agreement": ("agreements", "agreements", ("code", "title")), "ticket": ("tickets", "maintenance", ("code", "title")),
         "post": ("posts", "cms", ("title",)), "company": (None, "settings", ())}
SCREEN = {"property": "/erp/properties/", "lead": "/erp/leads/", "deal": "/erp/deals/", "lease": "/erp/leases/", "owner": "/erp/owners/", "booking": "/erp/short-stay?booking=",
          "work_order": "/erp/maintenance?open=", "customer": "/erp/customers/", "investor": "/erp/investors/", "inv_project": "/erp/investors/projects/",
          "agreement": "/erp/agreements/", "ticket": "/erp/tickets/", "post": "/erp/insights/"}


async def record_or_404(kind, rid, user, action="r"):
    """The record, when it exists and is in this person's reach."""
    coll, module, names = KINDS.get(kind) or (None, None, ())
    if not module or not can(user, module, action):
        raise HTTPException(404, "Record not found")
    if not coll:
        return {"id": rid}
    r = await db[coll].find_one({"id": rid, "deleted": {"$ne": True}, **reach(user, module)}, {"_id": 0, "id": 1, "branch_id": 1, **dict.fromkeys(names, 1)})
    if not r:
        raise HTTPException(404, "Record not found")
    return r


def label(kind, r):
    return " ".join(str(r[f]) for f in KINDS[kind][2] if r.get(f))[:120] or ("Company" if kind == "company" else kind.replace("_", " ").title())


async def about(docs):
    """Adds to each document the name of its record and a link to it: "SE-P-0004 House in Thindal"."""
    wanted, names = {}, {}
    for d in docs:
        wanted.setdefault(d["entity_type"], set()).add(d["entity_id"])
    for kind, ids in wanted.items():
        coll, _, fields = KINDS.get(kind) or (None, None, ())
        if coll:
            async for r in db[coll].find({"id": {"$in": list(ids)}}, {"_id": 0, "id": 1, **dict.fromkeys(fields, 1)}):
                names[(kind, r["id"])] = label(kind, r)
    return [{**d, "about": names.get((d["entity_type"], d["entity_id"])) or d["entity_type"].replace("_", " ").title(),
             "about_link": f"{SCREEN[d['entity_type']]}{d['entity_id']}" if d["entity_type"] in SCREEN else None} for d in docs]
