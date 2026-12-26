"""Insights articles, staff side."""
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core.access import can, require
from app.core.audit import audit
from app.core.clock import IST, now, now_iso
from app.core.db import db
from app.core.files import IMAGE_TYPES, save_upload
from app.core.ids import new_id
from app.services.posts import AUDIENCES, POST_CATEGORIES, post_slug, reading_minutes, unique_slug

router = APIRouter()


class PostIn(BaseModel):
    title: str = Field(min_length=4, max_length=160)
    slug: Optional[str] = Field(None, max_length=90)
    excerpt: Optional[str] = Field(None, max_length=400)
    body: str = Field(min_length=20, max_length=40000)
    category: str = "market_update"
    tags: List[str] = []
    cover_image: Optional[str] = Field(None, max_length=500)
    seo_title: Optional[str] = Field(None, max_length=160)
    seo_description: Optional[str] = Field(None, max_length=300)
    audience: str = Field("public", pattern=r"^(public|investors)$")


@router.get("/posts")
async def list_posts(user=Depends(require("cms", "r"))):
    return await db.posts.find({"deleted": {"$ne": True}}, {"_id": 0, "body": 0}).sort("updated_at", -1).to_list(1000)


@router.get("/posts/{pid}")
async def get_post(pid: str, user=Depends(require("cms", "r"))):
    p = await db.posts.find_one({"id": pid, "deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Post not found")
    return p


@router.post("/posts")
async def create_post(body: PostIn, user=Depends(require("cms", "w"))):
    if body.category not in POST_CATEGORIES:
        raise HTTPException(422, "Invalid category")
    data = body.model_dump()
    data["slug"] = await unique_slug(post_slug(body.slug or body.title))
    data["tags"] = [t.strip()[:40] for t in body.tags if t.strip()][:10]
    p = {"id": new_id(), **data, "status": "draft", "reading_minutes": reading_minutes(body.body), "author_id": user["id"],
         "author_name": user["name"], "published_at": None, "created_at": now_iso(), "updated_at": now_iso(),
         "deleted": False}
    await db.posts.insert_one(dict(p))
    await audit(user, "post_created", "cms", p["id"], {"title": p["title"]})
    return p


@router.patch("/posts/{pid}")
async def update_post(pid: str, body: dict, user=Depends(require("cms", "w"))):
    p = await db.posts.find_one({"id": pid, "deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Post not found")
    allowed = ["title", "slug", "excerpt", "body", "category", "tags", "cover_image", "seo_title", "seo_description", "audience",
               "featured"]
    upd = {k: v for k, v in body.items() if k in allowed}
    if "audience" in upd and upd["audience"] not in AUDIENCES:
        raise HTTPException(422, "Invalid audience")
    if "featured" in upd:
        upd["featured"] = bool(upd["featured"])
    if "category" in upd and upd["category"] not in POST_CATEGORIES:
        raise HTTPException(422, "Invalid category")
    if "title" in upd and not (4 <= len(str(upd["title"]).strip()) <= 160):
        raise HTTPException(422, "Title must be 4–160 characters")
    if "body" in upd:
        if len(str(upd["body"])) < 20:
            raise HTTPException(422, "The article is too short")
        upd["reading_minutes"] = reading_minutes(upd["body"])
    if "slug" in upd:
        upd["slug"] = await unique_slug(post_slug(upd["slug"] or upd.get("title") or p["title"]), pid)
    if "tags" in upd:
        upd["tags"] = [str(t).strip()[:40] for t in (upd["tags"] or []) if str(t).strip()][:10]
    status = body.get("status")
    if status and (status != p["status"] or status == "scheduled"):
        if status not in ("draft", "published", "scheduled"):
            raise HTTPException(422, "Invalid status")
        if status in ("published", "scheduled") and not can(user, "cms", "p"):
            raise HTTPException(403, "You are not authorised to publish")
        upd["status"] = status
        if status == "scheduled":
            at = str(body.get("publish_at") or "")
            try:
                from datetime import datetime
                when = datetime.fromisoformat(at.replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=IST)
            except ValueError:
                raise HTTPException(422, "Choose a date and time to publish")
            if when <= now():
                raise HTTPException(422, "Choose a time in the future, or publish now")
            upd["publish_at"] = when.astimezone(now().tzinfo).isoformat()
        if status == "published" and not p.get("published_at"):
            upd["published_at"] = now_iso()
        if status == "draft":
            upd["publish_at"] = None
    upd["updated_at"] = now_iso()
    await db.posts.update_one({"id": pid}, {"$set": upd})
    await audit(user, "post_updated", "cms", pid, {k: v for k, v in upd.items() if k not in ("body", "updated_at")})
    return {**p, **upd}


@router.delete("/posts/{pid}")
async def delete_post(pid: str, user=Depends(require("cms", "w"))):
    r = await db.posts.update_one({"id": pid}, {"$set": {"deleted": True, "status": "draft", "updated_at": now_iso()}})
    if not r.matched_count:
        raise HTTPException(404, "Post not found")
    await audit(user, "post_deleted", "cms", pid)
    return {"ok": True}


@router.post("/posts/{pid}/image")
async def upload_image(pid: str, file: UploadFile = File(...), user=Depends(require("cms", "w"))):
    """A picture to place inside the article text."""
    p = await db.posts.find_one({"id": pid, "deleted": {"$ne": True}}, {"_id": 0, "id": 1})
    if not p:
        raise HTTPException(404, "Post not found")
    saved = await save_upload(file, IMAGE_TYPES, 5 * 1024 * 1024)
    d = {"id": new_id(), **saved, "entity_type": "post", "entity_id": pid, "doc_type": "photo", "version": 1,
         "is_latest": True, "public_approved": True, "uploaded_by": user["id"], "uploaded_by_name": user["name"],
         "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    return {"url": f"/api/public/media/{d['id']}", "markdown": f"![{saved['original_name'].rsplit('.', 1)[0]}](/api/public/media/{d['id']})"}


@router.post("/posts/{pid}/cover")
async def upload_cover(pid: str, file: UploadFile = File(...), user=Depends(require("cms", "w"))):
    p = await db.posts.find_one({"id": pid, "deleted": {"$ne": True}}, {"_id": 0, "id": 1})
    if not p:
        raise HTTPException(404, "Post not found")
    saved = await save_upload(file, IMAGE_TYPES, 5 * 1024 * 1024)
    d = {"id": new_id(), **saved, "entity_type": "post", "entity_id": pid, "doc_type": "photo", "version": 1,
         "is_latest": True, "public_approved": True, "uploaded_by": user["id"], "uploaded_by_name": user["name"],
         "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    url = f"/api/public/media/{d['id']}"
    await db.posts.update_one({"id": pid}, {"$set": {"cover_image": url, "updated_at": now_iso()}})
    return {"cover_image": url}
