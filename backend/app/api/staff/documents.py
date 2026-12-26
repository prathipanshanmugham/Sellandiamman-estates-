"""Documents kept with a record."""
import re
from datetime import timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core.access import allowed_branches, branch_filter, can, is_scoped, require, staff_user
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.core.files import DOC_TYPES, IMAGE_TYPES, file_link, save_upload
from app.core.ids import new_id
from app.core.paging import Page, find_page, paging
from app.core.text import DATE, contains, given
from app.services import properties as P
from app.services.records import KINDS, about, record_or_404

router = APIRouter()

SHARE = {"owner": ("property", "owner"), "tenant": ("lease", "customer"), "buyer": ("deal", "lead", "customer"), "investor": ("investor", "inv_project")}
HIDE = {"stored_name": 0}
MAX_BYTES = 20 * 1024 * 1024


def may_open(user, d):
    """KYC papers open only for those who approve them; photos on requests and repairs for everyone who sees those."""
    kind = d["entity_type"]
    if kind in ("ticket", "work_order"):
        return can(user, "maintenance", "r")
    if d["doc_type"] == "kyc":
        return can(user, "documents", "a") or (kind in ("customer", "investor") and can(user, KINDS[kind][1], "a"))
    return can(user, "documents", "r") or kind == "agreement"


async def _document(did, user, action="r"):
    d = await db.documents.find_one({"id": did}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Not found")
    await record_or_404(d["entity_type"], d["entity_id"], user, action)
    return d


@router.get("/documents")
async def list_docs(entity_type: Optional[str] = None, entity_id: Optional[str] = None, doc_type: Optional[str] = None, q: Optional[str] = None,
                    expiring: bool = False, page: Page = Depends(paging), user=Depends(require("documents", "r"))):
    f = {"is_latest": True, **given(doc_type=doc_type)}
    if entity_type and entity_id:
        await record_or_404(entity_type, entity_id, user)
        f.update({"entity_type": entity_type, "entity_id": entity_id})
    else:
        f["entity_type"] = {"$in": [k for k, (_, m, _) in KINDS.items() if can(user, m, "r") and (not entity_type or k == entity_type)]}
        if is_scoped(user, "properties") or is_scoped(user, "leases"):
            f["uploaded_by"] = user["id"]
        elif allowed_branches(user) is not None:
            f["$and"] = [{"$or": [branch_filter(user), {"branch_id": None}]}]
        else:
            f.update(branch_filter(user))
    if q:
        f["$or"] = [{k: contains(q, 40)} for k in ("original_name", "doc_type", "notes")]
    if expiring:
        f["expiry_date"] = {"$ne": None, "$lte": (today_ist() + timedelta(days=30)).isoformat()}
    out = await find_page("documents", f, page, HIDE, [("expiry_date", 1)] if expiring else [("created_at", -1)])
    return {**out, "items": [{**d, "can_open": may_open(user, d)} for d in await about(out["items"])],
            "types": sorted(t for t in await db.documents.distinct("doc_type", {"is_latest": True}) if t)}


@router.post("/documents")
async def upload_doc(entity_type: str = Form(...), entity_id: str = Form(...), doc_type: str = Form(..., min_length=2, max_length=40),
                     expiry_date: Optional[str] = Form(None), notes: Optional[str] = Form(None, max_length=500),
                     file: UploadFile = File(...), user=Depends(require("documents", "w"))):
    rec = await record_or_404(entity_type, entity_id, user)
    if expiry_date and not re.fullmatch(DATE, expiry_date):
        raise HTTPException(422, "Choose the expiry date from the calendar")
    saved, doc_type = await save_upload(file, DOC_TYPES, MAX_BYTES), doc_type.strip().lower().replace(" ", "_")
    mine = {"entity_type": entity_type, "entity_id": entity_id, "doc_type": doc_type, "original_name": saved["original_name"], "is_latest": True}
    prev = await db.documents.find_one(mine, {"_id": 0}) if doc_type != "photo" else None
    if prev:
        await db.documents.update_one({"id": prev["id"]}, {"$set": {"is_latest": False}})
    d = {"id": new_id(), **saved, "entity_type": entity_type, "entity_id": entity_id, "doc_type": doc_type, "branch_id": rec.get("branch_id"),
         "expiry_date": expiry_date or None, "notes": notes, "version": (prev or {}).get("version", 0) + 1, "is_latest": True,
         "previous_id": prev and prev["id"], "public_approved": False, "uploaded_by": user["id"], "uploaded_by_name": user["name"], "created_at": now_iso(),
         # a new version is seen by the same customers as the one it replaces
         **{f"share_with_{who}": bool((prev or {}).get(f"share_with_{who}")) for who in SHARE}}
    await db.documents.insert_one(dict(d))
    await audit(user, "document_uploaded", "documents", d["id"], {"entity": f"{entity_type}:{entity_id}", "v": d["version"]})
    return {k: v for k, v in d.items() if k not in HIDE}


@router.get("/documents/{did}/versions")
async def versions(did: str, user=Depends(require("documents", "r"))):
    d = await _document(did, user)
    same = {k: d[k] for k in ("entity_type", "entity_id", "doc_type", "original_name")}
    return await db.documents.find(same, {"_id": 0, **HIDE}).sort("version", -1).to_list(50)


@router.post("/documents/{did}/link")
async def doc_link(did: str, user=Depends(staff_user)):
    """A link that opens the file for five minutes."""
    d = await _document(did, user)
    if not may_open(user, d):
        raise HTTPException(403, "KYC documents need elevated access" if d["doc_type"] == "kyc" else "You do not have permission for this action")
    await audit(user, "document_link", "documents", did)
    return file_link(did, user["id"])


class DocumentPatch(BaseModel):
    doc_type: Optional[str] = Field(None, min_length=2, max_length=40)
    expiry_date: Optional[str] = Field(None, pattern=DATE)
    notes: Optional[str] = Field(None, max_length=500)


@router.patch("/documents/{did}")
async def edit_document(did: str, body: DocumentPatch, user=Depends(require("documents", "w"))):
    d, upd = await _document(did, user), body.model_dump(exclude_unset=True)
    if upd.get("doc_type"):
        upd["doc_type"] = upd["doc_type"].strip().lower().replace(" ", "_")
    else:
        upd.pop("doc_type", None)
    await db.documents.update_one({"id": did}, {"$set": upd})
    await audit(user, "document_updated", "documents", did, upd)
    return {**{k: v for k, v in d.items() if k not in HIDE}, **upd}


@router.delete("/documents/{did}")
async def remove_document(did: str, user=Depends(require("documents", "w"))):
    """Takes a document out of sight. The file itself is kept for the activity log."""
    d = await _document(did, user)
    if d.get("uploaded_by") != user["id"] and not can(user, "documents", "a"):
        raise HTTPException(403, "Only the person who uploaded it, or a director, can remove a document")
    if d.get("agreement_id"):
        raise HTTPException(422, "This copy belongs to an agreement and stays with the record")
    if d["entity_type"] == "property" and d["doc_type"] == "photo":
        raise HTTPException(422, "Remove photos from the property's photo list")
    await db.documents.update_one({"id": did}, {"$set": {"is_latest": False, "removed_at": now_iso(), "removed_by": user["id"], **{f"share_with_{w}": False for w in SHARE}}})
    await audit(user, "document_removed", "documents", did, {"name": d["original_name"]})
    return {"ok": True}


@router.post("/documents/{did}/approve-public")
async def approve_public(did: str, user=Depends(require("cms", "p"))):
    d = await db.documents.find_one({"id": did}, {"_id": 0})
    if not d or d["content_type"] not in IMAGE_TYPES or d["entity_type"] != "property" or not d.get("is_latest"):
        raise HTTPException(422, "Only property photos can be approved for the website")
    await P.approve_photo(d)
    await audit(user, "media_approved", "documents", did)
    return {"ok": True}


class ShareIn(BaseModel):
    share: bool = False
    with_: Literal["owner", "tenant", "buyer", "investor"] = Field("owner", alias="with")


@router.patch("/documents/{did}/share")
async def share_doc(did: str, body: ShareIn, user=Depends(require("documents", "w"))):
    """Lets the owner, tenant, buyer or investor see this document in their portal (KYC is never shared)."""
    d, who = await _document(did, user), body.with_
    if d["doc_type"] == "kyc":
        raise HTTPException(422, "KYC documents are never shared")
    if d["entity_type"] not in SHARE[who]:
        raise HTTPException(422, f"Only {' or '.join(k.replace('inv_', '') for k in SHARE[who])} documents can be shared with the {who}")
    field = f"share_with_{who}"
    await db.documents.update_one({"id": did}, {"$set": {field: body.share}})
    await audit(user, f"document_{'shared' if body.share else 'unshared'}_{who}", "documents", did)
    return {"ok": True, field: body.share}
