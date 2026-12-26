"""Branches and the towns and localities they look after."""
import re

from app.core.cache import Cache
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.text import same_text as exact

PUBLIC_BRANCH = ["id", "code", "name", "city", "district", "address", "pincode", "phone", "whatsapp", "email",
                 "office_hours", "lat", "lng", "is_head_office", "gbp_url"]
_head_office = Cache(60)


def place_slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:60] or "place"


async def ensure_city(name, district=None, branch_id=None):
    c = await db.locations.find_one({"kind": "city", "name": exact(name)}, {"_id": 0})
    if c:
        return c
    c = {"id": new_id(), "kind": "city", "name": name.strip(), "city": name.strip(), "district": district,
         "state": "Tamil Nadu", "pincode": None, "lat": None, "lng": None, "branch_id": branch_id,
         "slug": place_slug(name), "active": True, "intro": None, "created_at": now_iso()}
    await db.locations.insert_one(dict(c))
    return c


async def ensure_place(city, locality=None, pincode=None, lat=None, lng=None, branch_id=None, source="system",
                       active=True):
    """Adds a town / locality the first time it is used (a property or an owner's submission), so the list grows.
    Localities suggested from the public website start hidden until staff switch them on."""
    if not city:
        return None
    c = await ensure_city(city, branch_id=branch_id)
    if not locality:
        return c
    loc = await db.locations.find_one({"kind": "locality", "city": exact(c["name"]), "name": exact(locality)}, {"_id": 0})
    if loc:
        return loc
    loc = {"id": new_id(), "kind": "locality", "name": locality.strip()[:80], "city": c["name"], "city_id": c["id"],
           "district": c.get("district"), "state": "Tamil Nadu", "pincode": pincode, "lat": lat, "lng": lng,
           "branch_id": branch_id or c.get("branch_id"), "slug": place_slug(locality), "active": active, "intro": None,
           "source": source, "created_at": now_iso()}
    await db.locations.insert_one(dict(loc))
    return loc


def place_tree(rows, counts=None):
    counts = counts or {}
    cities = [r for r in rows if r["kind"] == "city"]
    out = []
    for c in sorted(cities, key=lambda x: x["name"]):
        locs = sorted([r for r in rows if r["kind"] == "locality" and r.get("city", "").lower() == c["name"].lower()],
                      key=lambda x: x["name"])
        out.append({**c, "listings": counts.get((c["name"].lower(), None), 0),
                    "localities": [{**x, "listings": counts.get((c["name"].lower(), x["name"].lower()), 0)} for x in locs]})
    return out


async def listing_counts():
    rows = await db.properties.find({"status": {"$in": ["published", "under_offer"]}, "deleted": {"$ne": True}},
                                    {"_id": 0, "city": 1, "locality": 1}).to_list(10000)
    counts = {}
    for p in rows:
        c, loc = (p.get("city") or "").lower(), (p.get("locality") or "").lower()
        counts[(c, None)] = counts.get((c, None), 0) + 1
        counts[(c, loc)] = counts.get((c, loc), 0) + 1
    return counts

async def head_office_id():
    async def load():
        b = await db.branches.find_one({"is_head_office": True, "active": {"$ne": False}}, {"_id": 0, "id": 1})
        if not b:
            b = await db.branches.find_one({"active": {"$ne": False}}, {"_id": 0, "id": 1}, sort=[("order", 1)])
        return b["id"] if b else None
    return await _head_office.fetch("id", load)


async def branch_for_place(city=None, locality=None):
    """Branch that looks after a town / locality: from the locations list, else a branch in that town, else head office."""
    if city:
        town = exact(city)
        if locality:
            loc = await db.locations.find_one({"kind": "locality", "city": town, "name": exact(locality)},
                                              {"_id": 0, "branch_id": 1})
            if loc and loc.get("branch_id"):
                return loc["branch_id"]
        c = await db.locations.find_one({"kind": "city", "name": town}, {"_id": 0, "branch_id": 1})
        if c and c.get("branch_id"):
            return c["branch_id"]
        b = await db.branches.find_one({"city": town, "active": {"$ne": False}}, {"_id": 0, "id": 1})
        if b:
            return b["id"]
    return await head_office_id()
