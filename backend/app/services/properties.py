"""Properties: saving a change everywhere it matters, photos, and what stands between a listing and the website."""

from fastapi import HTTPException

from app.core.access import can
from app.core.clock import now_iso, say_day, today_str
from app.core.db import db
from app.core.files import preview_link
from app.domain.listings import PROPERTY_FLOW, comparable
from app.services import catalogue
from app.services.media import MEDIA, forget, media_id

PRICE_FIELDS = ("price", "price_unit", "category", "built_area", "plot_area", "area_unit")
LET = ("rent", "lease")


def one_price(p, upd):
    """A short-stay home has one price per night, wherever it is typed (property, prices, website)."""
    if {**p, **upd}.get("transaction") != "short_stay":
        return upd
    rate = upd.get("nightly_rate") or upd.get("price")
    if not rate and "transaction" in upd:
        rate = p.get("nightly_rate") or p.get("price")
    if rate:
        upd.update({"nightly_rate": rate, "price": rate, "price_unit": "per_night"})
        if p.get("stay_pricing"):
            upd["stay_pricing"] = {**p["stay_pricing"], "base_rate": rate}
    return upd


async def save(p, upd, history=None):
    """Saves a change. The figures used for searching, the lease and calendars that belong to the home, and the
    website follow by themselves."""
    upd = one_price(p, dict(upd))
    if any(k in upd for k in PRICE_FIELDS):
        upd.update(comparable({**p, **upd}))
    upd["updated_at"] = now_iso()
    op = {"$set": upd}
    if history:
        op["$push"] = {"publication_history": {"at": now_iso(), **history}}
    await db.properties.update_one({"id": p["id"]}, op)
    catalogue.changed()
    await _carry_over(p, upd)
    return {**p, **upd}


async def _carry_over(p, upd):
    """A new owner, branch or title applies to what is running for this home from now on; what is past keeps its own."""
    mine = {"property_id": p["id"]}
    owner = {"owner_id": upd["owner_id"]} if "owner_id" in upd and upd["owner_id"] != p.get("owner_id") else {}
    branch = {"branch_id": upd["branch_id"]} if "branch_id" in upd and upd["branch_id"] != p.get("branch_id") else {}
    title = {"property_title": upd["title"]} if "title" in upd and upd["title"] != p.get("title") else {}
    if owner or branch or title:
        await db.leases.update_many({**mine, "status": "active"}, {"$set": {**owner, **branch, **title}})
        await db.bookings.update_many({**mine, "settled": False, "check_out": {"$gte": today_str()}}, {"$set": {**owner, **branch, **title}})
        await db.stay_channels.update_many(mine, {"$set": {**branch, **title}}) if branch or title else None
    if branch:
        await db.stay_blocks.update_many(mine, {"$set": branch})
        for coll in ("work_orders", "tickets"):
            await db[coll].update_many({**mine, "status": {"$nin": ["completed", "closed", "cancelled", "resolved"]}}, {"$set": branch})


async def off_the_website(p, action, by="System", status="ready_to_market"):
    return await save(p, {"status": status}, {"by": by, "action": action})


async def follow_deal(pid, changes, only_from=None, closed_as=None):
    """The listing follows its deal or lease (under offer, back on the market, sold, let, empty again)."""
    f = {"id": pid, **({"status": only_from} if only_from else {}), **({"closed_as": {"$in": closed_as}} if closed_as else {})}
    r = await db.properties.update_one(f, {"$set": {**changes, "updated_at": now_iso()}})
    if r.modified_count:
        catalogue.changed()


# ---------------- Publishing ----------------
async def blockers(p):
    """What is still missing before this listing can go on the website, in plain words."""
    out, v, a = [], p.get("verification") or {}, p.get("authorization") or {}
    if v.get("status") != "verified":
        out.append("Check the ownership papers")
    if not a.get("marketing_authorized") or not a.get("expiry") or a["expiry"] < today_str():
        out.append("Get the owner's permission to advertise it, with the date until which it holds")
    if not (p.get("title") or "").strip() or not (p.get("description_public") or "").strip():
        out.append("Write a title and a description for the website")
    if not p.get("price") and not p.get("price_on_request"):
        out.append("Enter the price, or tick “Price on request”")
    if p.get("transaction") in LET:
        lease = await db.leases.find_one({"property_id": p["id"], "status": "active"}, {"_id": 0, "code": 1, "end_date": 1})
        if lease:
            out.append(f"End the lease first: it is let until {say_day(lease['end_date'])} ({lease['code']})")
    return out


def next_steps(user, p):
    """The steps this person can take from here (buttons on the property page)."""
    edit, publish = can(user, "properties", "w"), can(user, "properties", "p")
    out = []
    for to in PROPERTY_FLOW.get(p["status"], []):
        if to == "verified":  # done with the verification form
            continue
        if to == "published" and not publish:
            continue
        if edit or to == "published" or (p["status"] == "published" and to == "ready_to_market" and publish):
            out.append(to)
    return out


# ---------------- Photos ----------------
async def photos_of(p, user):
    """Photos on the website in their order, then the ones waiting for approval."""
    docs = await db.documents.find({"entity_type": "property", "entity_id": p["id"], "doc_type": "photo", "is_latest": True},
                                   {"_id": 0, "id": 1, "original_name": 1, "uploaded_by_name": 1, "created_at": 1, "public_approved": 1, "size": 1}).to_list(300)
    by_id, live = {d["id"]: d for d in docs}, []
    for url in p.get("images") or []:
        d = by_id.pop(media_id(url), None)
        live.append({"url": url, "id": d and d["id"], "name": (d or {}).get("original_name"), "live": True})
    waiting = [{"id": d["id"], "url": preview_link(d["id"], user["id"]), "name": d["original_name"], "by": d.get("uploaded_by_name"), "live": False}
               for d in by_id.values()]
    return live + waiting


async def approve_photo(d):
    """Puts one uploaded photo on the website."""
    await db.documents.update_one({"id": d["id"]}, {"$set": {"public_approved": True}})
    forget(d["id"])
    await db.properties.update_one({"id": d["entity_id"]}, {"$addToSet": {"images": f"{MEDIA}{d['id']}"}, "$set": {"updated_at": now_iso()}})
    catalogue.changed()


async def arrange_photos(p, urls):
    """Puts the website photos in this order; the ones left out come off the website."""
    have = p.get("images") or []
    if any(u not in have for u in urls):
        raise HTTPException(409, "The photos changed meanwhile. Refresh and try again.")
    urls = list(dict.fromkeys(urls))
    gone = [media_id(u) for u in have if u not in urls]
    if any(gone):
        await db.documents.update_many({"id": {"$in": [g for g in gone if g]}}, {"$set": {"public_approved": False}})
        forget(*[g for g in gone if g])
    await save(p, {"images": urls})
    return gone
