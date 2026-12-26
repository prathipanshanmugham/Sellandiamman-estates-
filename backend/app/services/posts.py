"""Insights articles: what is live, publishing on time."""
import re

from app.core.cache import Cache
from app.core.clock import now_iso
from app.core.db import db
from app.services import catalogue

POST_CATEGORIES = ["market_update", "buying_guide", "owner_guide", "area_guide", "legal_tax", "company_news", "project_update"]
AUDIENCES = ["public", "investors"]
LIST_FIELDS = ("id", "slug", "title", "excerpt", "category", "cover_image", "published_at", "author_name", "reading_minutes", "tags", "featured", "updated_at")
_cache = Cache(60)
catalogue.also_clear(_cache.clear)


def posts_changed():
    catalogue.changed()


async def live_posts():
    """Articles on the website, newest first: published ones, and scheduled ones whose time has come. Articles for
    investors are never among them."""
    async def load():
        rows = await db.posts.find({"deleted": {"$ne": True}, "audience": {"$ne": "investors"}, "status": {"$in": ["published", "scheduled"]}},
                                   {"_id": 0, "body": 0}).to_list(5000)
        return [{**p, "published_at": p["publish_at"] if p["status"] == "scheduled" else p.get("published_at")} for p in rows]
    at = now_iso()
    rows = [p for p in await _cache.fetch("live", load) if p["status"] == "published" or (p.get("publish_at") or "9") <= at]
    return sorted(rows, key=lambda p: p.get("published_at") or "", reverse=True)


def short(p):
    return {k: p.get(k) for k in LIST_FIELDS if k != "updated_at"}


async def live_post(slug):
    if not any(p["slug"] == slug for p in await live_posts()):
        return None

    async def load():
        return await db.posts.find_one({"slug": slug, "deleted": {"$ne": True}, "audience": {"$ne": "investors"}}, {"_id": 0, "author_id": 0})
    return await _cache.fetch(f"post:{slug}", load)


async def publish_due():
    """Turns scheduled posts into published ones once their time comes (every fifteen minutes)."""
    rows = await db.posts.find({"status": "scheduled", "publish_at": {"$lte": now_iso()}, "deleted": {"$ne": True}}, {"_id": 0, "id": 1, "publish_at": 1}).to_list(500)
    for p in rows:
        await db.posts.update_one({"id": p["id"], "status": "scheduled"}, {"$set": {"status": "published", "published_at": p["publish_at"]}})
    if rows:
        posts_changed()
    return len(rows)


def post_slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return s[:80] or "post"


def reading_minutes(body):
    return max(1, round(len(re.findall(r"\w+", body or "")) / 200))


async def unique_slug(slug, exclude_id=None):
    base, n = slug, 2
    while await db.posts.find_one({"slug": slug, "id": {"$ne": exclude_id}, "deleted": {"$ne": True}}, {"_id": 0, "id": 1}):
        slug = f"{base}-{n}"
        n += 1
    return slug
