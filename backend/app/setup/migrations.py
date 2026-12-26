"""One-time updates to data made by earlier versions. Each one is marked as done only after it finished, and can be
run again without harm if the server stopped half-way."""
import base64
import re

from pymongo import UpdateOne

from app.core.clock import ist_day, now_iso
from app.core.config import UPLOAD_DIR, logger
from app.core.db import IN_MEMORY, db
from app.core.ids import new_id
from app.core.settings import clear_settings_cache
from app.core.text import normalize_phone
from app.core.updates import LEFT, careful
from app.domain.listings import USUAL_UNIT, comparable, geo_fields
from app.domain.rent import cut_schedule, months_of
from app.services import catalogue
from app.services.agreements import render_agreement
from app.services.bills import undo_bill_payment
from app.services.customers import BELONGS, backfill_customers
from app.services.invoices import undo_payment
from app.services.leads import branch_from_text
from app.services.places import branch_for_place, head_office_id
from app.services.rent import undo_rent
from app.services.site import seed_site
from app.services.statements import tag_settled_before
from app.setup.core import BRANCHES, seed_locations

EMPTY = {"$in": [None]}  # not there, or empty


class Changes:
    """Collects changes to records and sends them a thousand at a time; one by one, a large database would take minutes."""

    def __init__(self, coll):
        self.coll, self.waiting, self.n = db[coll], [], 0

    async def set(self, rid, fields):
        self.waiting.append(({"id": rid}, {"$set": fields}))
        self.n += 1
        if len(self.waiting) >= 1000:
            await self.send()

    async def send(self):
        if IN_MEMORY:  # the stand-in database cannot take many at once
            for which, change in self.waiting:
                await self.coll.update_one(which, change)
        elif self.waiting:
            await self.coll.bulk_write([UpdateOne(*w) for w in self.waiting], ordered=False)
        self.waiting = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, failed, *_):
        if not failed:
            await self.send()


async def once(key, fn):
    if await db.migrations.find_one({"id": key}):
        return
    before, res = LEFT.total(), None
    with careful(key, {}):
        res = await fn()
    if LEFT.total() > before:
        return logger.error("Migration %s is not finished. The app runs on; it is tried again at the next start", key)
    await db.migrations.insert_one({"id": key, "at": now_iso(), "result": str(res)[:300]})
    logger.info("Migration %s done: %s", key, res)


# ---------------- Earlier versions ----------------
async def _branch_ids():
    """Records made before branches existed get the branch of their property (or the head office)."""
    ho, n = await head_office_id(), 0
    missing = {"branch_id": EMPTY}
    async for p in db.properties.find(missing, {"_id": 0, "id": 1, "city": 1, "locality": 1}):
        await db.properties.update_one({"id": p["id"]}, {"$set": {"branch_id": await branch_for_place(p.get("city"), p.get("locality"))}})
        n += 1
    home = {p["id"]: p.get("branch_id") async for p in db.properties.find({}, {"_id": 0, "id": 1, "branch_id": 1})}
    for coll in ("leases", "bookings", "work_orders", "site_visits", "deals", "stay_channels"):
        async for r in db[coll].find(missing, {"_id": 0, "id": 1, "property_id": 1}):
            await db[coll].update_one({"id": r["id"]}, {"$set": {"branch_id": home.get(r.get("property_id")) or ho}})
            n += 1
    async for ld in db.leads.find(missing, {"_id": 0, "id": 1, "property_id": 1, "preferred_locations": 1}):
        await db.leads.update_one({"id": ld["id"]}, {"$set": {"branch_id": home.get(ld.get("property_id")) or await branch_from_text(ld.get("preferred_locations"))}})
        n += 1
    of_deal = {d["id"]: d.get("branch_id") async for d in db.deals.find({}, {"_id": 0, "id": 1, "branch_id": 1})}
    async for i in db.invoices.find(missing, {"_id": 0, "id": 1, "deal_id": 1}):
        await db.invoices.update_one({"id": i["id"]}, {"$set": {"branch_id": of_deal.get(i.get("deal_id")) or ho}})
        n += 1
    await db.expenses.update_many(missing, {"$set": {"branch_id": ho}})
    # ledger lines follow the record they came from
    ref = {}
    for coll in ("invoices", "leases", "bookings", "work_orders", "deals", "expenses"):
        ref.update({r["id"]: r.get("branch_id") async for r in db[coll].find({}, {"_id": 0, "id": 1, "branch_id": 1})})
    async for r in db.payments.find({}, {"_id": 0, "id": 1, "invoice_id": 1}):
        ref[r["id"]] = ref.get(r.get("invoice_id"))
    for coll in ("rent_payments", "deposit_movements"):
        async for r in db[coll].find({}, {"_id": 0, "id": 1, "lease_id": 1}):
            ref[r["id"]] = ref.get(r.get("lease_id"))
    async for e in db.ledger_entries.find(missing, {"_id": 0, "id": 1, "ref_id": 1}):
        await db.ledger_entries.update_one({"id": e["id"]}, {"$set": {"branch_id": ref.get(e.get("ref_id")) or ho}})
        n += 1
    return {"updated": n}


async def _settings_r3():
    await db.settings.update_one({"id": "company", "map_center.zoom": 11}, {"$set": {"map_center": {"lat": 11.36, "lng": 77.68, "zoom": 9}}})
    await db.settings.update_one({"id": "company", "cities": ["Erode", "Perundurai"]}, {"$set": {"cities": [b["city"] for b in BRANCHES]}})
    return "ok"


# ---------------- Version 2026.12 ----------------
def _phone(v):
    try:
        return normalize_phone(v) if v else v
    except Exception:
        return v


async def _days():
    """Days in India, next to the moments that were stored before."""
    vendors = {v["id"]: v["name"] async for v in db.vendors.find({}, {"_id": 0, "id": 1, "name": 1})}
    async with Changes("ledger_entries") as ledger, Changes("work_orders") as jobs, Changes("deals") as deals, Changes("leads") as leads, Changes("bookings") as stays:
        async for e in db.ledger_entries.find({"day": EMPTY}, {"_id": 0, "id": 1, "posted_at": 1}):
            with careful("ledger entry", e):
                await ledger.set(e["id"], {"day": ist_day(e["posted_at"])})
        async for w in db.work_orders.find({"$or": [{"completed_at": {"$ne": None}, "completed_on": EMPTY}, {"vendor_id": {"$ne": None}, "vendor_name": EMPTY}]},
                                           {"_id": 0, "history": 0}):
            with careful("repair", w):
                await jobs.set(w["id"], {"completed_on": ist_day(w.get("completed_on") or w.get("completed_at")), "vendor_name": vendors.get(w.get("vendor_id"))})
        async for d in db.deals.find({"closed_at": {"$ne": None}, "closed_on": EMPTY}, {"_id": 0, "id": 1, "closed_at": 1}):
            with careful("deal", d):
                await deals.set(d["id"], {"closed_on": ist_day(d["closed_at"])})
        async for ld in db.leads.find({"last_enquiry_at": EMPTY}, {"_id": 0, "id": 1, "stage": 1, "created_at": 1, "updated_at": 1, "closed_at": 1, "property_id": 1}):
            with careful("enquiry", ld):
                done = ld["stage"] in ("won", "lost")
                await leads.set(ld["id"], {"last_enquiry_at": ld["created_at"], "closed_at": ld.get("closed_at") or (ld.get("updated_at") or ld["created_at"] if done else None),
                                           "property_ids": [ld["property_id"]] if ld.get("property_id") else []})
        async for b in db.bookings.find({"settled": True, "settled_on": EMPTY}, {"_id": 0, "id": 1, "settled_at": 1, "check_out": 1, "owner_payout": 1}):
            with careful("stay", b):
                await stays.set(b["id"], {"settled_on": ist_day(b.get("settled_at")) or b["check_out"], "statement_id": None,
                                          "payout_status": "in_next_statement" if b.get("owner_payout") else "none"})
    return sum(c.n for c in (ledger, jobs, deals, leads, stays))


async def _leases():
    """Ended leases stop on the day they ended; every lease remembers its oldest unpaid month; money received carries
    the lease's name and branch."""
    n, by_id = 0, {}
    async for x in db.leases.find({}, {"_id": 0}):
        with careful("lease", x):
            upd = {}
            if x["status"] == "ended" and not x.get("planned_end_date") and x.get("ended_at"):
                end = min(max(ist_day(x["ended_at"]), x["start_date"]), x["end_date"])
                if end < x["end_date"]:
                    upd = {"planned_end_date": x["end_date"], "end_date": end, "schedule": cut_schedule(x["schedule"], x["start_date"], x["end_date"], end)}
            upd.update(months_of(upd.get("schedule") or x["schedule"]))
            if not x.get("terms"):
                upd["terms"] = []
            await db.leases.update_one({"id": x["id"]}, {"$set": upd})
            by_id[x["id"]] = {"lease_code": x["code"], "tenant_name": x["tenant_name"], "branch_id": x.get("branch_id")}
            n += 1
    for coll in ("rent_payments", "charge_payments", "payment_notices", "lease_charges"):
        async with Changes(coll) as rows:
            async for p in db[coll].find({"$or": [{"tenant_name": EMPTY}, {"branch_id": EMPTY}, {"lease_code": EMPTY}]},
                                         {"_id": 0, "id": 1, "lease_id": 1, "tenant_name": 1, "branch_id": 1, "lease_code": 1}):
                info = {k: v for k, v in (by_id.get(p.get("lease_id")) or {}).items() if v and not p.get(k)}
                if info:
                    await rows.set(p["id"], info)
        n += rows.n
    return n


async def _properties():
    """Figures that can be compared, a pin that no longer gives the exact place away, one price for short-stay homes,
    and homes that are let come off the website."""
    n, let = 0, set(await db.leases.distinct("property_id", {"status": "active"}))
    async for p in db.properties.find({}, {"_id": 0}):
        with careful("property", p):
            upd = {}
            if p.get("transaction") == "short_stay":
                rate = (p.get("stay_pricing") or {}).get("base_rate") or p.get("nightly_rate") or p.get("price")
                if rate:
                    upd = {"nightly_rate": rate, "price": rate, "price_unit": "per_night"}
                    if p.get("stay_pricing"):
                        upd["stay_pricing"] = {**p["stay_pricing"], "base_rate": rate}
            elif p.get("source") == "owner_submission" and p.get("price_unit") == "per_month" and p.get("transaction") == "sale":
                upd["price_unit"] = USUAL_UNIT["sale"]
            upd.update(comparable({**p, **upd}))
            if p.get("geo") and (p.get("location_public") or "approximate") == "approximate":
                g = geo_fields(p["id"], p["geo"], "approximate")
                upd.update({"public_lat": g["public_lat"], "public_lng": g["public_lng"], "location_public": "approximate"})
            if p["id"] in let and p.get("transaction") in ("rent", "lease") and p["status"] in ("published", "under_offer", "ready_to_market"):
                upd.update({"status": "closed", "closed_as": "leased" if p["transaction"] == "lease" else "rented", "occupancy": "occupied"})
            await db.properties.update_one({"id": p["id"]}, {"$set": upd})
            n += 1
    # a locality never shows the exact place of one of its properties
    async for loc in db.locations.find({"kind": "locality", "lat": {"$ne": None}, "lng": {"$ne": None}}, {"_id": 0, "id": 1, "lat": 1, "lng": 1}):
        near = {"$gte": loc["lat"] - 0.0002, "$lte": loc["lat"] + 0.0002}, {"$gte": loc["lng"] - 0.0002, "$lte": loc["lng"] + 0.0002}
        if await db.properties.find_one({"geo.lat": near[0], "geo.lng": near[1]}, {"_id": 0, "id": 1}):
            await db.locations.update_one({"id": loc["id"]}, {"$set": {"lat": None, "lng": None}})
    catalogue.changed()
    return n


async def _people():
    """Deals know their customer, requests know which portal they came from, tasks and documents know their branch,
    and logins that were never used are marked as invited."""
    n = 0
    by_phone = {c["phone"]: c["id"] async for c in db.customers.find({"phone": {"$ne": None}, "merged_into": None}, {"_id": 0, "id": 1, "phone": 1})}
    of_lead = {x["id"]: x.get("customer_id") async for x in db.leads.find({}, {"_id": 0, "id": 1, "customer_id": 1})}
    async with Changes("deals") as deals:
        async for d in db.deals.find({"customer_id": EMPTY}, {"_id": 0, "id": 1, "lead_id": 1, "buyer_phone": 1}):
            with careful("deal", d):
                phone = _phone(d.get("buyer_phone"))
                await deals.set(d["id"], {"buyer_phone": phone, "customer_id": of_lead.get(d.get("lead_id")) or by_phone.get(phone)})
    roles = {u["id"]: u async for u in db.users.find({}, {"_id": 0, "id": 1, "role": 1, "branch_ids": 1})}
    async with Changes("tickets") as tickets:
        async for t in db.tickets.find({"for_role": EMPTY}, {"_id": 0, "id": 1, "raised_by": 1, "lease_id": 1, "customer_id": 1, "owner_id": 1}):
            with careful("request", t):
                role = (roles.get((t.get("raised_by") or {}).get("user_id")) or {}).get("role")
                if role not in ("owner", "investor", "tenant", "buyer"):
                    role = "tenant" if t.get("lease_id") else "buyer" if t.get("customer_id") else "owner" if t.get("owner_id") else None
                await tickets.set(t["id"], {"for_role": role})
    stays = {b["id"]: b.get("branch_id") async for b in db.bookings.find({}, {"_id": 0, "id": 1, "branch_id": 1})}
    async with Changes("tasks") as tasks:
        async for t in db.tasks.find({"branch_id": {"$exists": False}}, {"_id": 0, "id": 1, "related_id": 1, "assigned_to": 1, "created_by": 1}):
            with careful("task", t):
                person = roles.get(t.get("assigned_to")) or roles.get(t.get("created_by")) or {}
                await tasks.set(t["id"], {"branch_id": stays.get(t.get("related_id")) or next(iter(person.get("branch_ids") or []), None)})
    for kind, coll in (("property", "properties"), ("lead", "leads"), ("deal", "deals"), ("lease", "leases"), ("customer", "customers"), ("booking", "bookings"),
                       ("work_order", "work_orders"), ("agreement", "agreements"), ("ticket", "tickets")):
        left = [d async for d in db.documents.find({"entity_type": kind, "branch_id": {"$exists": False}}, {"_id": 0, "id": 1, "entity_id": 1})]
        branch = {r["id"]: r.get("branch_id") async for r in db[coll].find({"id": {"$in": list({d["entity_id"] for d in left})}}, {"_id": 0, "id": 1, "branch_id": 1})}
        async with Changes("documents") as documents:
            for d in left:
                await documents.set(d["id"], {"branch_id": branch.get(d["entity_id"])})
        n += documents.n
    await db.users.update_many({"active": False, "password_hash": None, "invited": {"$exists": False}}, {"$set": {"invited": True}})  # their link is still open
    names = {i["id"]: i["name"] async for i in db.investors.find({}, {"_id": 0, "id": 1, "name": 1})}
    for iid, name in names.items():
        await db.distributions.update_many({"investor_id": iid, "investor_name": EMPTY}, {"$set": {"investor_name": name}})
    return n + deals.n + tickets.n + tasks.n


async def _merged():
    """Whatever still points at a customer that was merged into another one follows it: requests, deals, bills, logins."""
    into, n = {c["id"]: c["merged_into"] async for c in db.customers.find({"merged_into": {"$ne": None}}, {"_id": 0, "id": 1, "merged_into": 1})}, 0
    for old, kept in into.items():
        seen = {old}
        while kept in into and kept not in seen:
            seen.add(kept)
            kept = into[kept]
        for coll in BELONGS:
            n += (await db[coll].update_many({"customer_id": old}, {"$set": {"customer_id": kept}})).modified_count
    return n


async def _taken_back():
    """Earlier versions took an entry in the ledger back, but left the rent, bill, invoice or expense behind it as paid.
    It is taken back there too, with the reason and the day it had."""
    n, names = 0, {u["id"]: u["name"] async for u in db.users.find({}, {"_id": 0, "id": 1, "name": 1})}
    async for e in db.ledger_entries.find({"reversed": True, "ref_type": {"$in": ["rent", "charge", "invoice", "expense"]}}, {"_id": 0}):
        with careful("reversal", e):
            back = await db.ledger_entries.find_one({"reversal_of": e["id"]}, {"_id": 0}) or {}
            reason, day = (back.get("description") or "").partition(": ")[2] or "Taken back in the ledger", back.get("day") or ist_day(back.get("posted_at") or now_iso())
            who, left = {"id": back.get("posted_by") or "system", "name": names.get(back.get("posted_by")) or "System", "role": "system"}, {"reversed": {"$ne": True}}
            coll, undo = {"rent": ("rent_payments", undo_rent), "charge": ("charge_payments", undo_bill_payment), "invoice": ("payments", undo_payment)}.get(
                e["ref_type"], ("expenses", None))
            f = {"invoice_id": e["ref_id"], "receipt_no": next((w for w in e["description"].split() if w.startswith("RCPT-")), "-")} if coll == "payments" else {"id": e["ref_id"]}
            rec = await db[coll].find_one({**f, **left}, {"_id": 0})
            if not rec:
                continue
            if undo:
                await undo(rec, reason, who)
            await db[coll].update_one({"id": rec["id"]}, {"$set": {"reversed": True, "reversed_on": day, "reversed_reason": reason, "reversed_by": who["name"]}})
            n += 1
    return n


async def _agreements():
    """Agreements that are final keep their words from now on, and serve the PDF that was filed."""
    n = 0
    async for a in db.agreements.find({"status": {"$in": ["final", "signed"]}, "final_blocks": {"$exists": False}}, {"_id": 0}):
        with careful("agreement", a):
            d = await db.documents.find_one({"entity_type": "agreement", "entity_id": a["id"], "doc_type": "agreement"}, {"_id": 0, "id": 1}, sort=[("created_at", -1)])
            await db.agreements.update_one({"id": a["id"]}, {"$set": {"final_blocks": await render_agreement(a), "final_document_id": d and d["id"]}})
            await db.documents.update_many({"notes": a["code"], "doc_type": {"$in": ["agreement", "signed_agreement"]}}, {"$set": {"agreement_id": a["id"]}})
            n += 1
    return n


async def _logo():
    """The logo moves out of the settings (it was sent with every page) into a file."""
    s = await db.settings.find_one({"id": "company"}, {"_id": 0, "logo": 1}) or {}
    m = re.match(r"^data:(image/(?:png|jpeg|webp));base64,(.+)$", s.get("logo") or "", re.S)
    if not m:
        return "nothing to move"
    data, stored = base64.b64decode(m.group(2)), new_id()
    (UPLOAD_DIR / stored).write_bytes(data)
    d = {"id": new_id(), "stored_name": stored, "size": len(data), "content_type": m.group(1), "original_name": "logo", "entity_type": "company", "entity_id": "company",
         "doc_type": "logo", "version": 1, "is_latest": True, "public_approved": True, "uploaded_by": None, "created_at": now_iso()}
    await db.documents.insert_one(d)
    await db.settings.update_one({"id": "company"}, {"$set": {"logo": f"/api/public/media/{d['id']}?w=480"}})
    clear_settings_cache()
    return "moved"


async def migrate():
    await once("r3_settings", _settings_r3)
    await once("r3_locations", seed_locations)
    await once("r3_branch_ids", _branch_ids)
    await once("r3_customers", backfill_customers)
    await once("2026_12_days", _days)
    await once("2026_12_leases", _leases)
    await once("2026_12_properties", _properties)
    await once("2026_12_merged", _merged)
    await once("2026_12_people", _people)
    await once("2026_12_statements", tag_settled_before)
    await once("2026_12_taken_back", _taken_back)
    await once("2026_12_agreements", _agreements)
    await once("2026_12_logo", _logo)
    await seed_site()
