"""What the website shows, as the API sends it. The same data is written into the pages made on the server, so the
first screen is there before the browser has asked for anything."""
import os

from app.core.config import SITE_URL
from app.core.settings import get_settings_cached
from app.domain.listings import public_card, public_view
from app.services import catalogue
from app.services.places import PUBLIC_BRANCH, active_branches, public_places
from app.services.posts import live_post, live_posts, short
from app.services.site import published

SETTINGS = ("name", "legal_name", "phone", "whatsapp", "email", "address", "logo", "demo_mode", "office_hours", "social", "rera_no", "map_center")
TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY", "")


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
