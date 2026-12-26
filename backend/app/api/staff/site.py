"""Website editor."""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.core.access import require
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.files import IMAGE_TYPES, save_upload
from app.core.ids import new_id
from app.core.settings import clear_settings_cache
from app.domain.site_defaults import DEFAULT_SITE, SECTION_TYPES
from app.services.site import KEEP_VERSIONS, clean, published

router = APIRouter()


@router.get("/cms/site")
async def get_site(user=Depends(require("cms", "r"))):
    pub = await db.site_content.find_one({"id": "published"}, {"_id": 0}) or {}
    draft = await db.site_content.find_one({"id": "draft"}, {"_id": 0}) or {}
    hist = await db.site_versions.find({}, {"_id": 0, "content": 0}).sort("published_at", -1).to_list(KEEP_VERSIONS)
    d = clean(draft.get("content") or pub.get("content") or DEFAULT_SITE)
    p = clean(pub.get("content") or DEFAULT_SITE)
    return {"draft": d, "published": p, "dirty": d != p, "draft_saved_at": draft.get("updated_at"), "draft_by": draft.get("updated_by"),
            "published_at": pub.get("updated_at"), "published_by": pub.get("updated_by"), "history": hist, "section_types": SECTION_TYPES}


@router.put("/cms/site/draft")
async def save_draft(body: dict, user=Depends(require("cms", "w"))):
    c = clean(body)
    await db.site_content.update_one({"id": "draft"}, {"$set": {"content": c, "updated_at": now_iso(), "updated_by": user["name"]}}, upsert=True)
    return {"ok": True, "draft": c}


@router.post("/cms/site/publish")
async def publish(user=Depends(require("cms", "p"))):
    draft = await db.site_content.find_one({"id": "draft"}, {"_id": 0})
    c = clean((draft or {}).get("content") or (await published()))
    await db.site_content.update_one({"id": "published"}, {"$set": {"content": c, "updated_at": now_iso(), "updated_by": user["name"]}}, upsert=True)
    await db.site_versions.insert_one({"id": new_id(), "content": c, "published_at": now_iso(), "by": user["name"]})
    old = await db.site_versions.find({}, {"_id": 0, "id": 1}).sort("published_at", -1).skip(KEEP_VERSIONS).to_list(1000)
    if old:
        await db.site_versions.delete_many({"id": {"$in": [o["id"] for o in old]}})
    clear_settings_cache()
    await audit(user, "website_published", "cms", "site")
    return {"ok": True}


@router.post("/cms/site/discard")
async def discard(user=Depends(require("cms", "w"))):
    await db.site_content.update_one({"id": "draft"}, {"$set": {"content": await published(), "updated_at": now_iso(), "updated_by": user["name"]}}, upsert=True)
    return {"ok": True}


@router.post("/cms/site/restore/{vid}")
async def restore(vid: str, user=Depends(require("cms", "w"))):
    v = await db.site_versions.find_one({"id": vid}, {"_id": 0})
    if not v:
        raise HTTPException(404, "Version not found")
    await db.site_content.update_one({"id": "draft"}, {"$set": {"content": clean(v["content"]), "updated_at": now_iso(), "updated_by": user["name"]}}, upsert=True)
    await audit(user, "website_version_restored", "cms", vid)
    return {"ok": True}


@router.post("/cms/media")
async def upload_media(file: UploadFile = File(...), user=Depends(require("cms", "w"))):
    saved = await save_upload(file, IMAGE_TYPES, 5 * 1024 * 1024)
    d = {"id": new_id(), **saved, "entity_type": "site", "entity_id": "site", "doc_type": "photo", "version": 1, "is_latest": True,
         "public_approved": True, "uploaded_by": user["id"], "uploaded_by_name": user["name"], "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    await audit(user, "website_image_uploaded", "cms", d["id"])
    return {"id": d["id"], "url": f"/api/public/media/{d['id']}", "name": saved["original_name"]}


@router.get("/cms/media")
async def list_media(user=Depends(require("cms", "r"))):
    rows = await db.documents.find({"entity_type": {"$in": ["site", "post"]}, "public_approved": True}, {"_id": 0, "stored_name": 0}).sort("created_at", -1).to_list(200)
    return [{"id": r["id"], "url": f"/api/public/media/{r['id']}", "name": r.get("original_name"), "created_at": r.get("created_at")} for r in rows]
