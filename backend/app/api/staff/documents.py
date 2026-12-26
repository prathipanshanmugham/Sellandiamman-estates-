"""Documents kept with a record."""
from datetime import timedelta
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.core.access import can, get_scoped, is_scoped, require
from app.core.audit import audit
from app.core.clock import now, now_iso, today_ist
from app.core.config import JWT_ALG, JWT_SECRET
from app.core.db import db
from app.core.files import DOC_TYPES, IMAGE_TYPES, save_upload
from app.core.ids import new_id

router = APIRouter()
ENTITY_MODULE = {"property": "properties", "lead": "leads", "deal": "deals", "lease": "leases", "owner": "owners",
                 "booking": "shortstay", "work_order": "maintenance", "vendor": "maintenance", "company": "settings",
                 "post": "cms", "customer": "customers", "investor": "investors", "inv_project": "investors",
                 "agreement": "agreements", "ticket": "maintenance"}
ENTITY_COLL = {"property": "properties", "lead": "leads", "deal": "deals", "customer": "customers", "agreement": "agreements"}


async def _check_entity(user, etype, eid, action="r"):
    mod = ENTITY_MODULE.get(etype)
    if not mod or not can(user, mod, action):
        raise HTTPException(404, "Record not found")
    if etype in ENTITY_COLL:
        await get_scoped(ENTITY_COLL[etype], mod, user, eid)


@router.get("/documents")
async def list_docs(entity_type: Optional[str] = None, entity_id: Optional[str] = None, q: Optional[str] = None,
                    expiring: bool = False, user=Depends(require("documents", "r"))):
    f = {"is_latest": True}
    if entity_type and entity_id:
        await _check_entity(user, entity_type, entity_id)
        f.update({"entity_type": entity_type, "entity_id": entity_id})
    else:
        allowed = [k for k, m in ENTITY_MODULE.items() if can(user, m, "r")]
        f["entity_type"] = {"$in": allowed}
        if is_scoped(user, "properties") or is_scoped(user, "leases"):
            f["uploaded_by"] = user["id"]
    if q:
        f["$or"] = [{"original_name": {"$regex": q[:40], "$options": "i"}}, {"doc_type": q[:40]}]
    if expiring:
        f["expiry_date"] = {"$ne": None, "$lte": (today_ist() + timedelta(days=30)).isoformat()}
    return await db.documents.find(f, {"_id": 0, "stored_name": 0}).sort("created_at", -1).to_list(2000)


@router.post("/documents")
async def upload_doc(entity_type: str = Form(...), entity_id: str = Form(...), doc_type: str = Form(...),
                     expiry_date: Optional[str] = Form(None), notes: Optional[str] = Form(None),
                     file: UploadFile = File(...), user=Depends(require("documents", "w"))):
    await _check_entity(user, entity_type, entity_id)
    saved = await save_upload(file, DOC_TYPES)
    prev = await db.documents.find_one({"entity_type": entity_type, "entity_id": entity_id, "doc_type": doc_type,
                                        "original_name": saved["original_name"], "is_latest": True}, {"_id": 0})
    version = (prev["version"] + 1) if prev else 1
    if prev:
        await db.documents.update_one({"id": prev["id"]}, {"$set": {"is_latest": False}})
    d = {"id": new_id(), **saved, "entity_type": entity_type, "entity_id": entity_id, "doc_type": doc_type[:40],
         "expiry_date": expiry_date or None, "notes": notes, "version": version, "is_latest": True,
         "previous_id": prev["id"] if prev else None, "public_approved": False, "uploaded_by": user["id"],
         "uploaded_by_name": user["name"], "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    await audit(user, "document_uploaded", "documents", d["id"], {"entity": f"{entity_type}:{entity_id}", "v": version})
    d.pop("stored_name")
    return d


@router.get("/documents/{did}/versions")
async def versions(did: str, user=Depends(require("documents", "r"))):
    d = await db.documents.find_one({"id": did}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Not found")
    await _check_entity(user, d["entity_type"], d["entity_id"])
    return await db.documents.find({"entity_type": d["entity_type"], "entity_id": d["entity_id"], "doc_type": d["doc_type"],
                                    "original_name": d["original_name"]}, {"_id": 0, "stored_name": 0}).sort("version", -1).to_list(50)


@router.post("/documents/{did}/link")
async def doc_link(did: str, user=Depends(require("documents", "r"))):
    d = await db.documents.find_one({"id": did}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Not found")
    await _check_entity(user, d["entity_type"], d["entity_id"])
    if d["doc_type"] == "kyc" and not can(user, "documents", "a"):
        raise HTTPException(403, "KYC documents need elevated access")
    tok = jwt.encode({"doc": did, "uid": user["id"], "typ": "file", "exp": now() + timedelta(minutes=5)}, JWT_SECRET,
                     algorithm=JWT_ALG)
    await audit(user, "document_link", "documents", did)
    return {"url": f"/api/files/{tok}", "expires_in": 300}


@router.post("/documents/{did}/approve-public")
async def approve_public(did: str, user=Depends(require("cms", "p"))):
    d = await db.documents.find_one({"id": did}, {"_id": 0})
    if not d or d["content_type"] not in IMAGE_TYPES or d["entity_type"] != "property":
        raise HTTPException(422, "Only property photos can be approved for the website")
    await db.documents.update_one({"id": did}, {"$set": {"public_approved": True}})
    await db.properties.update_one({"id": d["entity_id"]}, {"$addToSet": {"images": f"/api/public/media/{did}"}})
    await audit(user, "media_approved", "documents", did)
    return {"ok": True}


@router.patch("/documents/{did}/share")
async def share_doc(did: str, body: dict, user=Depends(require("documents", "w"))):
    """Lets the property owner see this document in their owner portal (KYC is never shared)."""
    d = await db.documents.find_one({"id": did}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Not found")
    await _check_entity(user, d["entity_type"], d["entity_id"])
    if d["doc_type"] == "kyc":
        raise HTTPException(422, "KYC documents are never shared")
    if body.get("with") == "investor":
        if d["entity_type"] not in ("investor", "inv_project"):
            raise HTTPException(422, "Only investor or project documents can be shared with investors")
        share = bool(body.get("share"))
        await db.documents.update_one({"id": did}, {"$set": {"share_with_investor": share}})
        await audit(user, "document_shared_investor" if share else "document_unshared_investor", "documents", did)
        return {"ok": True, "share_with_investor": share}
    if body.get("with") in ("tenant", "buyer"):
        ok = {"tenant": ("lease", "customer"), "buyer": ("deal", "lead", "customer")}[body["with"]]
        if d["entity_type"] not in ok:
            raise HTTPException(422, f"Only {' or '.join(ok)} documents can be shared with the {body['with']}")
        share = bool(body.get("share"))
        field = f"share_with_{body['with']}"
        await db.documents.update_one({"id": did}, {"$set": {field: share}})
        await audit(user, f"document_{'shared' if share else 'unshared'}_{body['with']}", "documents", did)
        return {"ok": True, field: share}
    if d["entity_type"] not in ("property", "owner"):
        raise HTTPException(422, "Only property or owner documents can be shared with the owner")
    share = bool(body.get("share"))
    await db.documents.update_one({"id": did}, {"$set": {"share_with_owner": share}})
    await audit(user, "document_shared" if share else "document_unshared", "documents", did)
    return {"ok": True, "share_with_owner": share}
