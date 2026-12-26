"""Agreements."""
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.access import check_branch, get_scoped, home_branch, require, scope
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.core.files import DOC_TYPES, save_upload
from app.core.ids import new_id, next_code
from app.core.once import only_once
from app.core.paging import Page, find_page, paging
from app.core.settings import get_settings
from app.core.text import DATE, contains, given
from app.domain.agreements import TEMPLATES, default_clauses, fy_label, nice_title, render_blocks, stamp_line, template_list
from app.services.agreements import agreement_file, file_copies, file_name, places_for, prefill, render_agreement, store_pdf
from app.services.places import head_office_id

router = APIRouter()
Viewer = Literal["owner", "tenant", "buyer", "investor"]


class AgreementPatch(BaseModel):
    title: Optional[str] = Field(None, max_length=160)
    data: Optional[dict] = None
    clauses: Optional[List[str]] = Field(None, max_length=80)
    extra_clauses: Optional[List[str]] = Field(None, max_length=40)
    paper: Optional[Literal["legal", "a4"]] = None
    stamp_top_mm: Optional[float] = Field(None, ge=0, le=180)
    stamp_value: Optional[float] = Field(None, ge=0)
    estamp_no: Optional[str] = Field(None, max_length=40)
    estamp_date: Optional[str] = Field(None, pattern=DATE)


class AgreementIn(AgreementPatch):
    template: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    data: dict = {}
    extra_clauses: List[str] = Field([], max_length=40)
    paper: Literal["legal", "a4"] = "legal"
    stamp_top_mm: float = Field(100, ge=0, le=180)


def _check(template, data, clauses):
    if template not in TEMPLATES:
        raise HTTPException(422, "Choose a kind of agreement")
    if any(len(c) > 4000 for c in clauses or []):
        raise HTTPException(422, "The extra clauses are too many or too long")
    for k, v in (data or {}).items():
        if isinstance(v, str) and len(v) > 2000:
            raise HTTPException(422, f"{k} is too long")


async def _worked_out(template, data, clauses, extra):
    """(blocks, values used, parties' names, stamp duty estimate)"""
    t = TEMPLATES[template]
    blocks, _, d = render_blocks(template, data or {}, await get_settings(), clauses, extra)
    return blocks, d, [d[f"{k}_name"] for k, _ in t["parties"] if d.get(f"{k}_name")], t["stamp"](d)


@router.get("/agreements/templates")
async def list_templates(user=Depends(require("agreements", "r"))):
    return template_list()


@router.get("/agreements/prefill")
async def get_prefill(template: str, entity_type: Optional[str] = None, entity_id: Optional[str] = None,
                      user=Depends(require("agreements", "w"))):
    if template not in TEMPLATES:
        raise HTTPException(422, "Choose a kind of agreement")
    data, _ = await prefill(template, entity_type, entity_id, user)
    return {"data": data, "clauses": default_clauses(template, data, await get_settings())}


@router.post("/agreements/preview")
async def preview_agreement(body: AgreementIn, user=Depends(require("agreements", "r"))):
    _check(body.template, body.data, body.clauses)
    blocks, _, _, stamp = await _worked_out(body.template, body.data, body.clauses, body.extra_clauses)
    return {"blocks": blocks, "stamp": stamp, "default_clauses": default_clauses(body.template, body.data, await get_settings()),
            "stamp_line": stamp_line(body.model_dump())}


@router.get("/agreements")
async def list_agreements(entity_type: Optional[str] = None, entity_id: Optional[str] = None, q: Optional[str] = None, status: Optional[str] = None,
                          template: Optional[str] = None, page: Page = Depends(paging), user=Depends(require("agreements", "r"))):
    f = {"deleted": {"$ne": True}, **scope(user, "agreements"), **given(entity_type=entity_type, entity_id=entity_id, status=status, template=template)}
    if q:
        f["$or"] = [{k: contains(q)} for k in ("title", "code", "party_names")]
    return await find_page("agreements", f, page, {"data": 0, "clauses": 0, "extra_clauses": 0, "final_blocks": 0})


@router.post("/agreements")
async def create_agreement(body: AgreementIn, user=Depends(require("agreements", "w"))):
    _check(body.template, body.data, body.clauses)
    branch = None
    if body.entity_type and body.entity_id:
        _, branch = await prefill(body.template, body.entity_type, body.entity_id, user)
    branch = branch or home_branch(user) or await head_office_id()
    check_branch(user, branch)
    _, _, names, stamp = await _worked_out(body.template, body.data, body.clauses, body.extra_clauses)
    year = fy_label(today_ist())
    a = {"id": new_id(), "code": await next_code(f"ag-{year}", f"AG/{year}/", 4), **body.model_dump(),
         "title": body.title or f"{nice_title(TEMPLATES[body.template]['title'])} – {' & '.join(names) or 'draft'}", "party_names": " ".join(names),
         "status": "draft", "version": 1, "branch_id": branch, "stamp_estimate": stamp, "created_by": user["id"],
         "created_by_name": user["name"], "created_at": now_iso(), "updated_at": now_iso(), "deleted": False}
    await db.agreements.insert_one(dict(a))
    await audit(user, "agreement_created", "agreements", a["id"], {"template": body.template, "entity": f"{body.entity_type}:{body.entity_id}"})
    return a


async def _get(user, aid):
    return await get_scoped("agreements", "agreements", user, aid)


@router.get("/agreements/{aid}")
async def get_agreement(aid: str, user=Depends(require("agreements", "r"))):
    a = await _get(user, aid)
    a["blocks"] = await render_agreement(a)
    a.pop("final_blocks", None)
    a["documents"] = await db.documents.find({"entity_type": "agreement", "entity_id": aid}, {"_id": 0, "stored_name": 0}).sort("created_at", -1).to_list(20)
    a["viewers"] = [who for _, _, who in await places_for(a)]
    return a


@router.patch("/agreements/{aid}")
async def edit_agreement(aid: str, body: AgreementPatch, user=Depends(require("agreements", "w"))):
    a, upd = await _get(user, aid), body.model_dump(exclude_unset=True)
    if a["status"] != "draft":
        raise HTTPException(422, "This agreement is final. Make a copy to change it.")
    for k in ("title", "data", "extra_clauses", "paper", "stamp_top_mm"):
        if k in upd and upd[k] is None:
            del upd[k]
    new = {**a, **upd}
    _check(a["template"], new["data"], new.get("clauses"))
    _, _, names, stamp = await _worked_out(a["template"], new["data"], new.get("clauses"), new.get("extra_clauses"))
    upd.update({"version": a["version"] + 1, "updated_at": now_iso(), "stamp_estimate": stamp, "party_names": " ".join(names)})
    r = await db.agreements.update_one({"id": aid, "status": "draft"}, {"$set": upd})
    if not r.matched_count:
        raise HTTPException(409, "This agreement was made final in the meantime")
    return {**a, **upd}


@router.post("/agreements/{aid}/copy")
async def copy_agreement(aid: str, user=Depends(require("agreements", "w"))):
    a = await _get(user, aid)
    body = AgreementIn(**{k: a[k] for k in AgreementIn.model_fields if a.get(k) is not None})
    body.title = f"{a['title']} (copy)"[:160]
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


class FinaliseIn(BaseModel):
    share: bool = False  # with everyone it concerns
    share_with: Optional[List[Viewer]] = None


@router.post("/agreements/{aid}/finalise")
async def finalise(aid: str, body: FinaliseIn, user=Depends(require("agreements", "w"))):
    """Freezes the text, files the PDF with the records it belongs to, and shares it with the customers chosen."""
    a = await _get(user, aid)
    if a["status"] != "draft":
        raise HTTPException(409, "This agreement is final already")
    share = body.share_with if body.share_with is not None else [who for _, _, who in await places_for(a)] if body.share else []
    async with only_once(f"finalise:{aid}", "This agreement is final already"):
        blocks = await render_agreement(a)
        data, _ = await agreement_file(a, "pdf")
        d = await file_copies(a, await store_pdf(a, data), "agreement", user, share)
        await db.agreements.update_one({"id": aid}, {"$set": {"status": "final", "finalised_at": now_iso(), "finalised_by": user["name"],
                                                              "final_blocks": blocks, "final_document_id": d["id"]}})
    await audit(user, "agreement_finalised", "agreements", aid, {"shared": share})
    return {"ok": True, "shared_with": share}


@router.post("/agreements/{aid}/signed")
async def upload_signed(aid: str, file: UploadFile = File(...), share: Optional[bool] = Form(None), user=Depends(require("agreements", "w"))):
    """The signed copy takes the place of the unsigned one everywhere it is filed."""
    a = await _get(user, aid)
    if a["status"] == "draft":
        raise HTTPException(422, "Make the agreement final before you add the signed copy")
    everyone = [who for _, _, who in await places_for(a)]
    d = await file_copies(a, await save_upload(file, DOC_TYPES, 20 * 1024 * 1024), "signed_agreement", user, None if share is None else everyone if share else [])
    await db.agreements.update_one({"id": aid}, {"$set": {"status": "signed", "signed_at": now_iso(), "signed_document_id": d["id"]}})
    await audit(user, "agreement_signed_uploaded", "agreements", aid)
    return {k: v for k, v in d.items() if k != "stored_name"}


@router.delete("/agreements/{aid}")
async def delete_agreement(aid: str, user=Depends(require("agreements", "w"))):
    a = await _get(user, aid)
    if a["status"] != "draft":
        raise HTTPException(422, "Only drafts can be deleted")
    await db.agreements.update_one({"id": aid}, {"$set": {"deleted": True}})
    await audit(user, "agreement_deleted", "agreements", aid)
    return {"ok": True}
