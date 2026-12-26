"""Insights articles, staff side."""
from datetime import datetime, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core.access import can, require
from app.core.audit import audit
from app.core.clock import IST, now, now_iso
from app.core.db import db
from app.core.files import IMAGE_TYPES, save_upload
from app.core.ids import new_id
from app.core.paging import Page, find_page, paging
from app.core.text import contains, given
from app.services.posts import post_slug, posts_changed, reading_minutes, unique_slug

router = APIRouter()
Category = Literal["market_update", "buying_guide", "owner_guide", "area_guide", "legal_tax", "company_news", "project_update"]


class PostPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=4, max_length=160)
    slug: Optional[str] = Field(None, max_length=90)
    excerpt: Optional[str] = Field(None, max_length=400)
    body: Optional[str] = Field(None, min_length=20, max_length=40000)
    category: Optional[Category] = None
    tags: Optional[List[str]] = Field(None, max_length=20)
    cover_image: Optional[str] = Field(None, max_length=500, pattern=r"^(/images/.+|/api/public/media/.+)?$")
    seo_title: Optional[str] = Field(None, max_length=160)
    seo_description: Optional[str] = Field(None, max_length=300)
    audience: Optional[Literal["public", "investors"]] = None
    featured: Optional[bool] = None
    status: Optional[Literal["draft", "published", "scheduled"]] = None
    publish_at: Optional[str] = Field(None, max_length=40)


class PostIn(PostPatch):
    title: str = Field(min_length=4, max_length=160)
    body: str = Field(min_length=20, max_length=40000)
    category: Category = "market_update"
    tags: List[str] = Field([], max_length=20)
    audience: Literal["public", "investors"] = "public"


async def _post(pid):
    p = await db.posts.find_one({"id": pid, "deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Post not found")
    return p


@router.get("/posts")
async def list_posts(q: Optional[str] = None, status: Optional[str] = None, category: Optional[str] = None, page: Page = Depends(paging),
                     user=Depends(require("cms", "r"))):
    f = {"deleted": {"$ne": True}, **given(status=status, category=category)}
    if q:
        f["$or"] = [{k: contains(q)} for k in ("title", "excerpt", "tags")]
    return await find_page("posts", f, page, {"body": 0}, (("updated_at", -1),))


@router.get("/posts/{pid}")
async def get_post(pid: str, user=Depends(require("cms", "r"))):
    return await _post(pid)


@router.post("/posts")
async def create_post(body: PostIn, user=Depends(require("cms", "w"))):
    data = body.model_dump(exclude={"status", "publish_at"})
    p = {"id": new_id(), **data, "slug": await unique_slug(post_slug(body.slug or body.title)), "tags": [t.strip()[:40] for t in body.tags if t.strip()][:10],
         "featured": bool(body.featured), "status": "draft", "reading_minutes": reading_minutes(body.body), "author_id": user["id"],
         "author_name": user["name"], "published_at": None, "created_at": now_iso(), "updated_at": now_iso(), "deleted": False}
    await db.posts.insert_one(dict(p))
    await audit(user, "post_created", "cms", p["id"], {"title": p["title"]})
    return p


def _publish_time(text):
    try:
        when = datetime.fromisoformat(str(text or "").replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, "Choose a date and time to publish")
    when = when if when.tzinfo else when.replace(tzinfo=IST)
    if when <= now():
        raise HTTPException(422, "Choose a time in the future, or publish now")
    return when.astimezone(timezone.utc).isoformat()


@router.patch("/posts/{pid}")
async def update_post(pid: str, body: PostPatch, user=Depends(require("cms", "w"))):
    p, upd = await _post(pid), body.model_dump(exclude_unset=True)
    status, publish_at = upd.pop("status", None), upd.pop("publish_at", None)
    for k in ("title", "body", "category", "audience", "slug"):
        if k in upd and not upd[k]:
            del upd[k]
    if "body" in upd:
        upd["reading_minutes"] = reading_minutes(upd["body"])
    if "slug" in upd:
        upd["slug"] = await unique_slug(post_slug(upd["slug"]), pid)
    if "tags" in upd:
        upd["tags"] = [t.strip()[:40] for t in (upd["tags"] or []) if t.strip()][:10]
    if status and (status != p["status"] or status == "scheduled"):
        if status != "draft" and not can(user, "cms", "p"):
            raise HTTPException(403, "You are not authorised to publish")
        upd.update({"status": status, "publish_at": _publish_time(publish_at) if status == "scheduled" else None})
        if status == "published" and not p.get("published_at"):
            upd["published_at"] = now_iso()
    upd["updated_at"] = now_iso()
    await db.posts.update_one({"id": pid}, {"$set": upd})
    posts_changed()
    await audit(user, "post_updated", "cms", pid, {k: v for k, v in upd.items() if k not in ("body", "updated_at")})
    return {**p, **upd}


@router.delete("/posts/{pid}")
async def delete_post(pid: str, user=Depends(require("cms", "w"))):
    await _post(pid)
    await db.posts.update_one({"id": pid}, {"$set": {"deleted": True, "status": "draft", "updated_at": now_iso()}})
    posts_changed()
    await audit(user, "post_deleted", "cms", pid)
    return {"ok": True}


async def _keep_picture(pid, file, user):
    saved = await save_upload(file, IMAGE_TYPES, 12 * 1024 * 1024)
    d = {"id": new_id(), **saved, "entity_type": "post", "entity_id": pid, "doc_type": "photo", "version": 1, "is_latest": True, "public_approved": True,
         "uploaded_by": user["id"], "uploaded_by_name": user["name"], "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    return f"/api/public/media/{d['id']}", saved["original_name"]


@router.post("/posts/{pid}/image")
async def upload_image(pid: str, file: UploadFile = File(...), user=Depends(require("cms", "w"))):
    """A picture to place inside the article text."""
    await _post(pid)
    url, name = await _keep_picture(pid, file, user)
    return {"url": url, "markdown": f"![{name.rsplit('.', 1)[0]}]({url})"}


@router.post("/posts/{pid}/cover")
async def upload_cover(pid: str, file: UploadFile = File(...), user=Depends(require("cms", "w"))):
    await _post(pid)
    url, _ = await _keep_picture(pid, file, user)
    await db.posts.update_one({"id": pid}, {"$set": {"cover_image": url, "updated_at": now_iso()}})
    posts_changed()
    return {"cover_image": url}
