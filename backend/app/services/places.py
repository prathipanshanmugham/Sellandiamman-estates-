"""Branches and the towns and localities they look after."""
import re

from app.core.cache import Cache
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.text import same_text as exact
from app.services import catalogue

PUBLIC_BRANCH = ["id", "code", "name", "city", "district", "address", "pincode", "phone", "whatsapp", "email",
                 "office_hours", "lat", "lng", "is_head_office", "gbp_url"]
PUBLIC_PLACE = ["id", "kind", "name", "city", "district", "pincode", "slug", "intro", "lat", "lng"]
_cache = Cache(60)
catalogue.also_clear(_cache.clear)


def places_changed():
    _cache.clear()
    catalogue.changed()


def place_slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:60] or "place"


async def all_places():
    async def load():
        return await db.locations.find({}, {"_id": 0}).to_list(10000)
    return await _cache.fetch("places", load)


async def active_branches():
    """Open branches, head office first."""
    async def load():
        return await db.branches.find({"active": {"$ne": False}}, {"_id": 0}).sort([("is_head_office", -1), ("order", 1)]).to_list(200)
    return await _cache.fetch("branches", load)


def _find(rows, kind, name, city=None):
    n, c = (name or "").strip().lower(), (city or "").strip().lower()
    return next((r for r in rows if r["kind"] == kind and r["name"].lower() == n and (not city or (r.get("city") or "").lower() == c)), None)


async def place_names(city, locality):
    """The town and locality as they are written in the list, so "perundurai " and "Perundurai" are one place."""
    rows, city, locality = await all_places(), re.sub(r"\s+", " ", city or "").strip(), re.sub(r"\s+", " ", locality or "").strip()
    town = _find(rows, "city", city)
    city = town["name"] if town else city
    loc = _find(rows, "locality", locality, city)
    return city, loc["name"] if loc else locality


async def ensure_city(name, district=None, branch_id=None):
    c = await db.locations.find_one({"kind": "city", "name": exact(name)}, {"_id": 0})
    if c:
        return c
    c = {"id": new_id(), "kind": "city", "name": name.strip(), "city": name.strip(), "district": district,
         "state": "Tamil Nadu", "pincode": None, "lat": None, "lng": None, "branch_id": branch_id,
         "slug": place_slug(name), "active": True, "intro": None, "created_at": now_iso()}
    await db.locations.insert_one(dict(c))
    places_changed()
    return c


async def ensure_place(city, locality=None, pincode=None, branch_id=None, source="system", active=True):
    """Adds a town / locality the first time it is used (a property or an owner's submission), so the list grows.
    Localities suggested from the website start hidden until staff switch them on. A property's own GPS position is
    never copied here: places are public."""
    if not city:
        return None
    c = await ensure_city(city, branch_id=branch_id)
    if not locality:
        return c
    loc = await db.locations.find_one({"kind": "locality", "city": exact(c["name"]), "name": exact(locality)}, {"_id": 0})
    if loc:
        return loc
    loc = {"id": new_id(), "kind": "locality", "name": locality.strip()[:80], "city": c["name"], "city_id": c["id"],
           "district": c.get("district"), "state": "Tamil Nadu", "pincode": pincode, "lat": None, "lng": None,
           "branch_id": branch_id or c.get("branch_id"), "slug": place_slug(locality), "active": active, "intro": None,
           "source": source, "created_at": now_iso()}
    await db.locations.insert_one(dict(loc))
    places_changed()
    return loc


def place_tree(rows, counts=None, fields=None):
    counts, by_town = counts or {}, {}
    show = (lambda r: {k: r.get(k) for k in fields}) if fields else dict
    for r in rows:
        if r["kind"] == "locality":
            by_town.setdefault((r.get("city") or "").lower(), []).append(r)
    out = []
    for c in sorted((r for r in rows if r["kind"] == "city"), key=lambda x: x["name"]):
        town = c["name"].lower()
        out.append({**show(c), "listings": counts.get((town, None), 0),
                    "localities": [{**show(x), "listings": counts.get((town, x["name"].lower()), 0)}
                                   for x in sorted(by_town.get(town, []), key=lambda x: x["name"])]})
    return out


async def public_places():
    async def load():
        return place_tree([r for r in await all_places() if r.get("active") is not False], await catalogue.counts(), PUBLIC_PLACE)
    return await _cache.fetch("public", load)


async def head_office_id():
    return next((b["id"] for b in await active_branches()), None)


async def branch_for_place(city=None, locality=None):
    """Branch that looks after a town / locality: from the locations list, else a branch in that town, else head office."""
    if city:
        rows = await all_places()
        for place in (_find(rows, "locality", locality, city) if locality else None, _find(rows, "city", city)):
            if place and place.get("branch_id"):
                return place["branch_id"]
        for b in await active_branches():
            if (b.get("city") or "").strip().lower() == city.strip().lower():
                return b["id"]
    return await head_office_id()
