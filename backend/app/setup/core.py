"""What every new installation needs: settings, the first administrator, branches and places."""
import os

from app.core.clock import now_iso
from app.core.config import logger
from app.core.db import db
from app.core.ids import new_id
from app.core.security import hash_password, verify_password
from app.services.places import branch_for_place, ensure_place
from app.setup.indexes import ensure_indexes


async def seed_core():
    email = (os.environ.get("ADMIN_EMAIL") or "").strip().lower()
    pw = os.environ.get("ADMIN_PASSWORD") or ""
    if email:
        u = await db.users.find_one({"email": email})
        if not u:
            if len(pw) < 10:
                logger.warning("ADMIN_PASSWORD missing or shorter than 10 characters: first admin not created")
            else:
                await db.users.insert_one({"id": new_id(), "email": email, "name": "Super Administrator",
                                           "role": "super_admin", "active": True, "branch_ids": [],
                                           "password_hash": await hash_password(pw), "created_at": now_iso()})
                logger.info("First Super Administrator created for %s", email)
        elif os.environ.get("ADMIN_RESET_PASSWORD") == "true" and pw and not await verify_password(pw, u.get("password_hash") or ""):
            # Emergency only: set ADMIN_RESET_PASSWORD=true for one restart, then remove it again.
            await db.users.update_one({"email": email}, {"$set": {"password_hash": await hash_password(pw), "active": True}})
            await db.sessions.update_many({"user_id": u["id"]}, {"$set": {"revoked": True}})
            logger.warning("Admin password reset from environment for %s", email)
    await seed_branches()
    await db.settings.update_one({"id": "company"}, {"$setOnInsert": {
        "id": "company", "name": "Sellandiamman Estates", "legal_name": "Sellandiamman Estates (Sellandiamman Group)",
        "phone": "+91 00000 00000", "whatsapp": "", "email": "info@example.com",
        "address": "[Head office address], Perundurai, Tamil Nadu", "gstin": "", "gst_enabled": False, "gst_rate": 0,
        "rera_no": "", "social": {}, "cities": [b["city"] for b in BRANCHES], "localities": [], "invoice_due_days": 15,
        "approvals": {"commission_change": True, "refunds": True, "write_offs": True},
        "demo_mode": os.environ.get("SEED_DEMO") == "true", "office_hours": "Mon–Sat, 9:30 AM – 6:30 PM",
        "hero_title": "Property services for Erode & Perundurai",
        "hero_subtitle": "Buy, sell, rent, lease and professionally managed homes, land and industrial spaces.",
        "announcement": "", "testimonials": [], "mfa_required_roles": [], "email_notifications": False,
        "map_center": {"lat": 11.36, "lng": 77.68, "zoom": 9}, "agreement_signatory": "", "targets": {}}}, upsert=True)
    # settings added after the first release
    await db.settings.update_one({"id": "company", "map_center": {"$exists": False}},
                                 {"$set": {"map_center": {"lat": 11.31, "lng": 77.65, "zoom": 11}, "social": {},
                                           "rera_no": "", "announcement": "", "mfa_required_roles": [],
                                           "email_notifications": False}})


# The five branches. Perundurai is the head office. Addresses and phone numbers are placeholders for the team to fill in
# (Settings → Branches); map points are town centres and can be moved to the exact office.
BRANCHES = [
    {"id": "br-perundurai", "code": "PDR", "name": "Perundurai", "city": "Perundurai", "district": "Erode", "pincode": "638052",
     "lat": 11.2750, "lng": 77.5874, "is_head_office": True, "order": 1},
    {"id": "br-erode", "code": "ERD", "name": "Erode", "city": "Erode", "district": "Erode", "pincode": "638001",
     "lat": 11.3410, "lng": 77.7172, "is_head_office": False, "order": 2},
    {"id": "br-kadambur", "code": "KDB", "name": "Kadambur", "city": "Kadambur", "district": "Erode", "pincode": None,
     "lat": None, "lng": None, "is_head_office": False, "order": 3},
    {"id": "br-sathyamangalam", "code": "STY", "name": "Sathyamangalam", "city": "Sathyamangalam", "district": "Erode",
     "pincode": "638401", "lat": 11.5048, "lng": 77.2384, "is_head_office": False, "order": 4},
    {"id": "br-namakkal", "code": "NMK", "name": "Namakkal", "city": "Namakkal", "district": "Namakkal", "pincode": "637001",
     "lat": 11.2189, "lng": 78.1677, "is_head_office": False, "order": 5},
]
CITY_BRANCH = {b["city"]: b["id"] for b in BRANCHES}


async def seed_branches():
    for b in BRANCHES:
        doc = {**b, "address": f"[Office address], {b['city']}, Tamil Nadu", "phone": None, "whatsapp": None, "email": None,
               "office_hours": None, "manager_id": None, "active": True, "gbp_url": None, "created_at": now_iso()}
        await db.branches.update_one({"id": b["id"]}, {"$setOnInsert": doc}, upsert=True)
        # branches made by the first release only had a name and town
        await db.branches.update_one({"id": b["id"], "code": {"$exists": False}},
                                     {"$set": {k: v for k, v in doc.items() if k not in ("id", "name", "city", "created_at", "is_head_office")}})
    if not await db.branches.find_one({"is_head_office": True}):
        await db.branches.update_one({"id": "br-perundurai"}, {"$set": {"is_head_office": True}})


async def seed_locations():
    """Town and locality list (used for search, location pages and branch routing) from the branches and every property."""
    for b in await db.branches.find({}, {"_id": 0}).to_list(100):
        c = await ensure_place(b["city"], branch_id=b["id"])
        if c and (not c.get("branch_id") or not c.get("district")):
            await db.locations.update_one({"id": c["id"]}, {"$set": {"branch_id": c.get("branch_id") or b["id"], "district": c.get("district") or b.get("district")}})
        if b.get("lat") and c and not c.get("lat"):
            await db.locations.update_one({"id": c["id"]}, {"$set": {"lat": b["lat"], "lng": b["lng"], "pincode": b.get("pincode")}})
    n = 0
    for p in await db.properties.find({"deleted": {"$ne": True}}, {"_id": 0, "city": 1, "locality": 1, "pincode": 1, "branch_id": 1}).to_list(50000):
        if p.get("city"):
            await ensure_place(p["city"], p.get("locality"), p.get("pincode"), branch_id=p.get("branch_id") or await branch_for_place(p["city"]))
            n += 1
    s = await db.settings.find_one({"id": "company"}, {"_id": 0, "localities": 1}) or {}
    for loc in s.get("localities") or []:
        if isinstance(loc, dict) and loc.get("city") and loc.get("name"):
            await ensure_place(loc["city"], loc["name"], branch_id=await branch_for_place(loc["city"]))
    return {"from_properties": n, "places": await db.locations.count_documents({})}


async def seed():
    from app.setup.demo import seed_demo
    from app.setup.migrations import migrate
    await ensure_indexes()
    await seed_core()
    await seed_demo()
    await migrate()
