"""One-time updates to data made by earlier versions."""

from app.core.clock import now_iso
from app.core.config import logger
from app.core.db import db
from app.services.customers import backfill_customers
from app.services.leads import branch_from_text
from app.services.places import branch_for_place, head_office_id
from app.services.site import seed_site
from app.setup.core import BRANCHES, seed_locations


async def once(key, fn):
    if await db.migrations.find_one({"id": key}):
        return
    res = await fn()
    await db.migrations.insert_one({"id": key, "at": now_iso(), "result": str(res)[:300]})
    logger.info("Migration %s done: %s", key, res)


async def _branch_ids():
    """Records made before branches existed get the branch of their property (or the head office)."""
    ho = await head_office_id()
    missing = {"$or": [{"branch_id": {"$exists": False}}, {"branch_id": None}]}
    n = 0
    for p in await db.properties.find(missing, {"_id": 0, "id": 1, "city": 1, "locality": 1}).to_list(50000):
        await db.properties.update_one({"id": p["id"]}, {"$set": {"branch_id": await branch_for_place(p.get("city"), p.get("locality"))}})
        n += 1
    pb = {p["id"]: p.get("branch_id") for p in await db.properties.find({}, {"_id": 0, "id": 1, "branch_id": 1}).to_list(50000)}
    for coll in ("leases", "bookings", "work_orders", "site_visits", "deals", "stay_channels"):
        for r in await db[coll].find(missing, {"_id": 0, "id": 1, "property_id": 1}).to_list(50000):
            await db[coll].update_one({"id": r["id"]}, {"$set": {"branch_id": pb.get(r.get("property_id")) or ho}})
            n += 1
    for ld in await db.leads.find(missing, {"_id": 0, "id": 1, "property_id": 1, "preferred_locations": 1}).to_list(50000):
        await db.leads.update_one({"id": ld["id"]}, {"$set": {"branch_id": pb.get(ld.get("property_id")) or await branch_from_text(ld.get("preferred_locations"))}})
        n += 1
    db_ = {d["id"]: d.get("branch_id") for d in await db.deals.find({}, {"_id": 0, "id": 1, "branch_id": 1}).to_list(50000)}
    for i in await db.invoices.find(missing, {"_id": 0, "id": 1, "deal_id": 1}).to_list(50000):
        await db.invoices.update_one({"id": i["id"]}, {"$set": {"branch_id": db_.get(i.get("deal_id")) or ho}})
        n += 1
    await db.expenses.update_many(missing, {"$set": {"branch_id": ho}})
    # ledger lines follow the record they came from
    ref = {}
    for coll in ("invoices", "leases", "bookings", "work_orders", "deals", "expenses"):
        for r in await db[coll].find({}, {"_id": 0, "id": 1, "branch_id": 1}).to_list(100000):
            ref[r["id"]] = r.get("branch_id")
    for r in await db.payments.find({}, {"_id": 0, "id": 1, "invoice_id": 1}).to_list(100000):
        ref[r["id"]] = ref.get(r.get("invoice_id"))
    for coll in ("rent_payments", "deposit_movements"):
        for r in await db[coll].find({}, {"_id": 0, "id": 1, "lease_id": 1}).to_list(100000):
            ref[r["id"]] = ref.get(r.get("lease_id"))
    for e in await db.ledger_entries.find(missing, {"_id": 0, "id": 1, "ref_id": 1}).to_list(200000):
        await db.ledger_entries.update_one({"id": e["id"]}, {"$set": {"branch_id": ref.get(e.get("ref_id")) or ho}})
        n += 1
    return {"updated": n}


async def _settings_r3():
    await db.settings.update_one({"id": "company", "map_center.zoom": 11}, {"$set": {"map_center": {"lat": 11.36, "lng": 77.68, "zoom": 9}}})
    await db.settings.update_one({"id": "company", "cities": ["Erode", "Perundurai"]}, {"$set": {"cities": [b["city"] for b in BRANCHES]}})
    return "ok"


async def migrate():
    await once("r3_settings", _settings_r3)
    await once("r3_locations", seed_locations)
    await once("r3_branch_ids", _branch_ids)
    await once("r3_customers", backfill_customers)
    await seed_site()
