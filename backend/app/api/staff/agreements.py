"""Agreements."""
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.access import check_branch, home_branch, require, scope
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.core.files import DOC_TYPES, save_upload
from app.core.ids import new_id, next_code
from app.core.settings import get_settings
from app.domain.agreements import OWNER_TPL, TEMPLATES, default_clauses, fy_label, render_blocks, stamp_line, template_list
from app.services.agreements import agreement_file, file_name, prefill, render_agreement, store_copy
from app.services.places import head_office_id

router = APIRouter()


class AgreementIn(BaseModel):
    template: str
    title: Optional[str] = Field(None, max_length=160)
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    data: dict = {}
    clauses: Optional[List[str]] = None
    extra_clauses: List[str] = []
    paper: str = Field("legal", pattern=r"^(legal|a4)$")
    stamp_top_mm: float = Field(100, ge=0, le=180)
    stamp_value: Optional[float] = Field(None, ge=0)
    estamp_no: Optional[str] = Field(None, max_length=40)
    estamp_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def _check(body):
    if body.template not in TEMPLATES:
        raise HTTPException(422, "Unknown template")
    if body.clauses is not None and (len(body.clauses) > 80 or any(len(c) > 4000 for c in body.clauses)):
        raise HTTPException(422, "Too many or too long clauses")
    for k, v in (body.data or {}).items():
        if isinstance(v, str) and len(v) > 2000:
            raise HTTPException(422, f"{k} is too long")


@router.get("/agreements/templates")
async def list_templates(user=Depends(require("agreements", "r"))):
    return template_list()


@router.get("/agreements/prefill")
async def get_prefill(template: str, entity_type: Optional[str] = None, entity_id: Optional[str] = None,
                      user=Depends(require("agreements", "w"))):
    if template not in TEMPLATES:
        raise HTTPException(422, "Unknown template")
    data, _ = await prefill(template, entity_type, entity_id, user)
    return {"data": data, "clauses": default_clauses(template, data, await get_settings())}


@router.post("/agreements/preview")
async def preview_agreement(body: AgreementIn, user=Depends(require("agreements", "r"))):
    _check(body)
    company = await get_settings()
    blocks, _, d = render_blocks(body.template, body.data, company, body.clauses, body.extra_clauses)
    return {"blocks": blocks, "stamp": TEMPLATES[body.template]["stamp"](d),
            "default_clauses": default_clauses(body.template, body.data, company),
            "stamp_line": stamp_line(body.model_dump())}


@router.get("/agreements")
async def list_agreements(entity_type: Optional[str] = None, entity_id: Optional[str] = None, q: Optional[str] = None,
                          status: Optional[str] = None, user=Depends(require("agreements", "r"))):
    f = {"deleted": {"$ne": True}, **scope(user, "agreements")}
    if entity_type and entity_id:
        f.update({"entity_type": entity_type, "entity_id": entity_id})
    if status:
        f["status"] = status
    if q:
        rx = {"$regex": re.escape(q[:60]), "$options": "i"}
        f["$or"] = [{"title": rx}, {"code": rx}, {"party_names": rx}]
    return await db.agreements.find(f, {"_id": 0, "data": 0, "clauses": 0, "extra_clauses": 0}).sort("created_at", -1).to_list(2000)


@router.post("/agreements")
async def create_agreement(body: AgreementIn, user=Depends(require("agreements", "w"))):
    _check(body)
    branch = None
    if body.entity_type and body.entity_id:
        _, branch = await prefill(body.template, body.entity_type, body.entity_id, user)
    branch = branch or home_branch(user) or await head_office_id()
    check_branch(user, branch)
    t = TEMPLATES[body.template]
    company = await get_settings()
    _, _, d = render_blocks(body.template, body.data, company, body.clauses, body.extra_clauses)
    names = [d.get(f"{k}_name") for k, _ in t["parties"] if d.get(f"{k}_name")]
    a = {"id": new_id(), "code": await next_code(f"ag-{fy_label(today_ist())}", f"AG/{fy_label(today_ist())}/", 4), **body.model_dump(),
         "title": body.title or f"{t['title'].title()} – {' & '.join(names) or 'draft'}", "party_names": " ".join(names),
         "status": "draft", "version": 1, "branch_id": branch, "stamp_estimate": t["stamp"](d), "created_by": user["id"],
         "created_by_name": user["name"], "created_at": now_iso(), "updated_at": now_iso(), "deleted": False}
    await db.agreements.insert_one(dict(a))
    await audit(user, "agreement_created", "agreements", a["id"], {"template": body.template, "entity": f"{body.entity_type}:{body.entity_id}"})
    return a


async def _get(user, aid):
    a = await db.agreements.find_one({"id": aid, "deleted": {"$ne": True}, **scope(user, "agreements")}, {"_id": 0})
    if not a:
        raise HTTPException(404, "Agreement not found")
    return a


@router.get("/agreements/{aid}")
async def get_agreement(aid: str, user=Depends(require("agreements", "r"))):
    a = await _get(user, aid)
    a["blocks"] = await render_agreement(a)
    a["documents"] = await db.documents.find({"entity_type": "agreement", "entity_id": aid}, {"_id": 0, "stored_name": 0}).sort("created_at", -1).to_list(20)
    return a


@router.patch("/agreements/{aid}")
async def edit_agreement(aid: str, body: dict, user=Depends(require("agreements", "w"))):
    a = await _get(user, aid)
    if a["status"] != "draft":
        raise HTTPException(422, "Final agreements cannot be edited. Make a copy to change it.")
    allowed = ["title", "data", "clauses", "extra_clauses", "paper", "stamp_top_mm", "stamp_value", "estamp_no", "estamp_date"]
    merged = {**a, **{k: body[k] for k in allowed if k in body}}
    try:
        chk = AgreementIn(**{k: merged.get(k) for k in AgreementIn.model_fields if k in merged})
    except Exception:
        raise HTTPException(422, "Check the agreement details")
    _check(chk)
    t = TEMPLATES[a["template"]]
    _, _, d = render_blocks(a["template"], merged.get("data") or {}, await get_settings(), merged.get("clauses"), merged.get("extra_clauses"))
    upd = {k: merged[k] for k in allowed if k in body}
    upd.update({"version": a["version"] + 1, "updated_at": now_iso(), "stamp_estimate": t["stamp"](d),
                "party_names": " ".join(d.get(f"{k}_name") or "" for k, _ in t["parties"]).strip()})
    await db.agreements.update_one({"id": aid}, {"$set": upd})
    return {**a, **upd}


@router.post("/agreements/{aid}/copy")
async def copy_agreement(aid: str, user=Depends(require("agreements", "w"))):
    a = await _get(user, aid)
    body = AgreementIn(**{k: a.get(k) for k in AgreementIn.model_fields if k in a})
    body.title = f"{a['title']} (copy)"
    return await create_agreement(body, user)


@router.get("/agreements/{aid}/pdf")
async def agreement_pdf(aid: str, user=Depends(require("agreements", "r"))):
    a = await _get(user, aid)
    data, mt = await agreement_file(a, "pdf")
    await audit(user, "agreement_downloaded", "agreements", aid, {"format": "pdf"})
    return Response(data, media_type=mt, headers={"Content-Disposition": f"inline; filename={file_name(a, 'pdf')}"})


@router.get("/agreements/{aid}/docx")
async def agreement_docx(aid: str, user=Depends(require("agreements", "r"))):
    a = await _get(user, aid)
    data, mt = await agreement_file(a, "docx")
    await audit(user, "agreement_downloaded", "agreements", aid, {"format": "docx"})
    return Response(data, media_type=mt, headers={"Content-Disposition": f"attachment; filename={file_name(a, 'docx')}"})


@router.post("/agreements/{aid}/finalise")
async def finalise(aid: str, body: dict, user=Depends(require("agreements", "w"))):
    a = await _get(user, aid)
    if a["status"] != "draft":
        raise HTTPException(409, "Already final")
    data, mt = await agreement_file(a, "pdf")
    share = bool(body.get("share"))
    await store_copy(a, data, mt, file_name(a, "pdf"), "agreement", user, share and a["template"] in OWNER_TPL,
                 share and a["template"] == "investor_coinvestment")
    await db.agreements.update_one({"id": aid}, {"$set": {"status": "final", "finalised_at": now_iso(), "finalised_by": user["name"]}})
    await audit(user, "agreement_finalised", "agreements", aid, {"shared": share})
    return {"ok": True}


@router.post("/agreements/{aid}/signed")
async def upload_signed(aid: str, file: UploadFile = File(...), user=Depends(require("agreements", "w"))):
    a = await _get(user, aid)
    if a["status"] == "draft":
        raise HTTPException(422, "Finalise the agreement before uploading the signed copy")
    saved = await save_upload(file, DOC_TYPES)
    d = {"id": new_id(), **saved, "entity_type": "agreement", "entity_id": aid, "doc_type": "signed_agreement",
         "expiry_date": None, "notes": a["code"], "version": 1, "is_latest": True, "previous_id": None, "public_approved": False,
         "uploaded_by": user["id"], "uploaded_by_name": user["name"], "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    await db.agreements.update_one({"id": aid}, {"$set": {"status": "signed", "signed_at": now_iso()}})
    await audit(user, "agreement_signed_uploaded", "agreements", aid)
    d.pop("stored_name", None)
    return d


@router.delete("/agreements/{aid}")
async def delete_agreement(aid: str, user=Depends(require("agreements", "w"))):
    a = await _get(user, aid)
    if a["status"] != "draft":
        raise HTTPException(422, "Only drafts can be deleted")
    await db.agreements.update_one({"id": aid}, {"$set": {"deleted": True}})
    await audit(user, "agreement_deleted", "agreements", aid)
    return {"ok": True}
