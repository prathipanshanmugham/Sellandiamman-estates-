"""Website text, branches and places."""
import os
from typing import Optional

from fastapi import APIRouter, HTTPException

from app.core.config import SITE_URL
from app.core.db import db
from app.core.settings import get_settings
from app.services.places import PUBLIC_BRANCH, listing_counts, place_tree
from app.services.posts import POST_LIST_FIELDS, live_filter, publish_due
from app.services.site import published

router = APIRouter()
PUBLIC_SETTINGS = ["name", "phone", "whatsapp", "email", "address", "cities", "localities", "logo", "demo_mode",
                   "hero_title", "hero_subtitle", "seo_title", "seo_description", "testimonials", "office_hours",
                   "social", "rera_no", "announcement", "map_center"]
TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY", "")


@router.get("/public/settings")
async def public_settings():
    s = await get_settings()
    site = await published()
    return {**{k: s.get(k) for k in PUBLIC_SETTINGS}, "turnstile_site_key": TURNSTILE_SITE_KEY or None,
            "site_url": SITE_URL or None, "announcement": site["announcement"], "testimonials": site["testimonials"],
            "hero_title": site["hero"]["title"], "hero_subtitle": site["hero"]["subtitle"],
            "seo_title": site["seo"]["title"], "seo_description": site["seo"]["description"],
            "footer_tagline": site["footer_tagline"]}


@router.get("/public/site")
async def public_site():
    return await published()


@router.get("/public/branches")
async def public_branches():
    rows = await db.branches.find({"active": {"$ne": False}}, {"_id": 0}).sort([("is_head_office", -1), ("order", 1)]).to_list(100)
    return [{k: b.get(k) for k in PUBLIC_BRANCH} for b in rows]


@router.get("/public/locations")
async def public_locations():
    rows = await db.locations.find({"active": {"$ne": False}}, {"_id": 0, "source": 0}).to_list(5000)
    return place_tree(rows, await listing_counts())


@router.get("/public/posts")
async def public_posts(category: Optional[str] = None, page: int = 1, limit: int = 9):
    await publish_due()
    f = live_filter()
    if category:
        f["category"] = category
    limit, page = max(1, min(limit, 30)), max(1, page)
    total = await db.posts.count_documents(f)
    items = await db.posts.find(f, POST_LIST_FIELDS).sort("published_at", -1).skip((page - 1) * limit).limit(limit).to_list(limit)
    return {"items": items, "total": total, "page": page, "limit": limit}


@router.get("/public/posts/{slug}")
async def public_post(slug: str):
    await publish_due()
    p = await db.posts.find_one({"slug": slug, **live_filter()}, {"_id": 0, "author_id": 0})
    if not p:
        raise HTTPException(404, "Article not found")
    related = await db.posts.find({**live_filter(), "slug": {"$ne": slug}, "category": p.get("category")},
                                  POST_LIST_FIELDS).sort("published_at", -1).limit(3).to_list(3)
    return {"post": p, "related": related}
