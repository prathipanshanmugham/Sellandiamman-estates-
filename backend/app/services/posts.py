"""Insights articles: what is live, publishing on time."""
import re

from app.core.clock import now_iso
from app.core.db import db

POST_CATEGORIES = ["market_update", "buying_guide", "owner_guide", "area_guide", "legal_tax", "company_news", "project_update"]
AUDIENCES = ["public", "investors"]


def live_filter():
    """Published posts, plus scheduled ones whose time has come (for the public website)."""
    return {"deleted": {"$ne": True}, "audience": {"$ne": "investors"},
            "$or": [{"status": "published"}, {"status": "scheduled", "publish_at": {"$lte": now_iso()}}]}


async def publish_due():
    """Turns scheduled posts into published ones once their time comes (runs with the hourly reminders)."""
    rows = await db.posts.find({"status": "scheduled", "publish_at": {"$lte": now_iso()}, "deleted": {"$ne": True}}, {"_id": 0, "id": 1, "publish_at": 1}).to_list(500)
    for p in rows:
        await db.posts.update_one({"id": p["id"], "status": "scheduled"}, {"$set": {"status": "published", "published_at": p["publish_at"]}})
    return len(rows)


POST_LIST_FIELDS = {"_id": 0, "id": 1, "slug": 1, "title": 1, "excerpt": 1, "category": 1, "cover_image": 1,
               "published_at": 1, "author_name": 1, "reading_minutes": 1, "tags": 1}


def post_slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return s[:80] or "post"


def reading_minutes(body):
    return max(1, round(len(re.findall(r"\w+", body or "")) / 200))


async def unique_slug(slug, exclude_id=None):
    base, n = slug, 2
    while await db.posts.find_one({"slug": slug, "id": {"$ne": exclude_id}, "deleted": {"$ne": True}}):
        slug = f"{base}-{n}"
        n += 1
    return slug
