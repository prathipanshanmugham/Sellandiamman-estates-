"""What the website shows, as the API sends it. The same data is written into the pages made on the server, so the
first screen is there before the browser has asked for anything."""
import os

from app.core.clock import say_day, today_str
from app.core.config import SITE_URL
from app.core.settings import get_settings_cached
from app.documents.pdf import inr_short
from app.domain.listings import public_card, public_view
from app.services import catalogue
from app.services.places import PUBLIC_BRANCH, active_branches, place_slug, public_places
from app.services.posts import live_post, live_posts, short
from app.services.site import published

SETTINGS = ("name", "legal_name", "phone", "whatsapp", "email", "address", "logo", "demo_mode", "office_hours", "social", "rera_no", "map_center")
TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY", "")
FOR = {"sale": "for sale", "rent": "for rent", "lease": "for lease", "short_stay": "for short stays"}


async def settings():
    s, site = await get_settings_cached(), await published()
    return {**{k: s.get(k) for k in SETTINGS}, "turnstile_site_key": TURNSTILE_SITE_KEY or None, "site_url": SITE_URL or None,
            "announcement": site["announcement"], "footer_tagline": site["footer_tagline"], "seo_title": site["seo"]["title"],
            "seo_description": site["seo"]["description"]}


async def site():
    return {k: v for k, v in (await published()).items() if k != "legal"}


async def branches():
    return [{k: b.get(k) for k in PUBLIC_BRANCH} for b in await active_branches()]


async def search(page=1, limit=12, **filters):
    rows = catalogue.search(await catalogue.listings(), **filters)
    limit, page = max(1, min(limit, 200)), max(1, page)
    return {"items": [public_card(p) for p in rows[(page - 1) * limit:page * limit]], "total": len(rows), "page": page, "limit": limit}


async def listing(listing_id):
    p = await catalogue.listing(listing_id)
    return p and {"property": public_view(p), "similar": [public_card(s) for s in catalogue.similar(await catalogue.listings(), p)]}


async def posts(category=None, page=1, limit=9):
    rows = [p for p in await live_posts() if not category or p["category"] == category]
    limit, page = max(1, min(limit, 30)), max(1, page)
    return {"items": [short(p) for p in rows[(page - 1) * limit:page * limit]], "total": len(rows), "page": page, "limit": limit}


async def post(slug):
    p = await live_post(slug)
    if not p:
        return None
    rows = [x for x in await live_posts() if x["slug"] != slug]
    near = [x for x in rows if x["category"] == p.get("category")] or rows
    return {"post": {k: v for k, v in p.items() if k not in ("deleted", "audience", "status", "publish_at", "author_id")}, "related": [short(x) for x in near[:3]]}


places = public_places


def price_ranges(rows):
    """"3 properties for rent, ₹8,000 to ₹22,000 a month": only prices of the same kind are put together."""
    groups = {}
    for p in rows:
        kind = "lump" if p["transaction"] == "lease" and p.get("price_unit") == "total" else ""
        groups.setdefault((p["transaction"], kind), []).append(p)
    out = []
    for (way, kind), ps in groups.items():
        prices = sorted(p["compare_price"] for p in ps if p.get("compare_price") and not p.get("price_on_request"))
        text = f"{len(ps)} {'property' if len(ps) == 1 else 'properties'} {FOR.get(way, way)}" + (" for a lump sum" if kind else "")
        if prices:
            per = "" if kind or way == "sale" else " a night" if way == "short_stay" else " a month"
            text += (f" at {inr_short(prices[0])}" if prices[0] == prices[-1] else f", {inr_short(prices[0])} to {inr_short(prices[-1])}") + per
        out.append(text)
    return out


async def place(town_slug, locality_slug=None):
    """A town or a locality of it: what it says about itself, its prices, common questions, and the listings there."""
    town = next((t for t in await public_places() if place_slug(t["name"]) == town_slug), None)
    loc = next((x for x in town["localities"] if place_slug(x["name"]) == locality_slug), None) if town and locality_slug else None
    if not town or (locality_slug and not loc):
        return None
    where = f"{loc['name']}, {town['name']}" if loc else town["name"]
    rows = [p for p in await catalogue.listings() if catalogue.same(p.get("city"), town["name"]) and (not loc or catalogue.same(p.get("locality"), loc["name"]))]
    s, facts = await get_settings_cached(), price_ranges(rows)
    name, phone = s.get("name") or "Sellandiamman Estates", s.get("phone")
    branch = next((b for b in await active_branches() if catalogue.same(b.get("city"), town["name"])), None)
    count = f"{len(rows)} verified {'property' if len(rows) == 1 else 'properties'}"
    faq = [{"q": f"How many properties are listed in {where}?", "a": f"On {say_day(today_str())}, {name} lists {count} in {where}{': ' + '; '.join(facts) if facts else ''}."},
           {"q": f"Who can help me buy, rent or lease property in {where}?", "a": f"{name}{' has a branch in ' + town['name'] if branch else ' looks after ' + where}. We arrange visits, "
            f"check the papers and prepare rental agreements.{f' Call {phone}.' if phone and '00000' not in phone else ''}"},
           {"q": f"Can I list my property in {where} with {name}?", "a": "Yes. Send it to us on the page 'List your property'. We check who owns it and agree the terms in writing before anything is published."}]
    return {"name": where, "count": count, "town": {k: town.get(k) for k in ("name", "district", "lat", "lng")}, "locality": loc and {k: loc.get(k) for k in ("name", "lat", "lng")},
            "intro": (loc or town).get("intro") or f"Homes, plots, shops, offices and industrial spaces for sale, rent and lease in {where}, verified by {name}.",
            "facts": facts, "faq": faq, "branch_id": branch and branch["id"], "total": len(rows), "items": [public_card(p) for p in rows[:60]],
            "localities": [{"name": x["name"], "listings": x["listings"]} for x in town["localities"] if x["listings"] and x is not loc]}
