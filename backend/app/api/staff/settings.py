"""Company settings, logo, server status and the activity log."""
import os
import re
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core.access import can, require, staff_user
from app.core.audit import audit
from app.core.clock import moments_between, now_iso
from app.core.config import SITE_URL
from app.core.db import db
from app.core.files import IMAGE_TYPES, save_upload
from app.core.ids import new_id
from app.core.notify import email_configured
from app.core.paging import Page, find_page, paging
from app.core.roles import ROLES
from app.core.settings import clear_settings_cache, get_settings
from app.core.text import contains, given
from app.domain.health import PILLARS
from app.services import vault

router = APIRouter()


class Approvals(BaseModel):
    commission_change: bool = True
    ledger_reversal: bool = True
    credit_note: bool = True
    refunds: bool = True


class MapCentre(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    zoom: Optional[int] = Field(None, ge=1, le=19)


class SettingsIn(BaseModel):
    """What an administrator can change. Website text is edited in the website editor."""
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    legal_name: Optional[str] = Field(None, max_length=160)
    phone: Optional[str] = Field(None, max_length=30)
    whatsapp: Optional[str] = Field(None, max_length=30)
    email: Optional[str] = Field(None, max_length=120)
    address: Optional[str] = Field(None, max_length=400)
    office_hours: Optional[str] = Field(None, max_length=120)
    rera_no: Optional[str] = Field(None, max_length=80)
    social: Optional[Dict[str, Optional[str]]] = None
    map_center: Optional[MapCentre] = None
    gstin: Optional[str] = Field(None, max_length=15)
    gst_enabled: Optional[bool] = None
    gst_rate: Optional[float] = Field(None, ge=0, le=28)
    invoice_due_days: Optional[int] = Field(None, ge=0, le=120)
    approvals: Optional[Approvals] = None
    enquiry_routing: Optional[str] = Field(None, max_length=40)
    mfa_required_roles: Optional[List[str]] = None
    email_notifications: Optional[bool] = None
    demo_mode: Optional[bool] = None
    agreement_signatory: Optional[str] = Field(None, max_length=80)
    agreement_signatory_designation: Optional[str] = Field(None, max_length=80)
    targets: Optional[Dict[str, Dict[str, Optional[float]]]] = None
    health_weights: Optional[Dict[str, float]] = None
    pay_upi_id: Optional[str] = Field(None, max_length=80)
    pay_account_name: Optional[str] = Field(None, max_length=80)
    pay_bank_name: Optional[str] = Field(None, max_length=80)
    pay_account_no: Optional[str] = Field(None, max_length=30)
    pay_ifsc: Optional[str] = Field(None, max_length=11)
    pay_note: Optional[str] = Field(None, max_length=300)


class SeoIn(BaseModel):
    seo_title: Optional[str] = Field(None, max_length=160)
    seo_description: Optional[str] = Field(None, max_length=320)


SOCIAL = ("facebook", "instagram", "youtube", "linkedin", "x", "google_business")


@router.get("/settings")
async def get_all_settings(user=Depends(staff_user)):
    if not (can(user, "settings", "r") or can(user, "cms", "r")):
        raise HTTPException(403, "You do not have permission for this action")
    return await get_settings()


def _checked(upd, user):
    if "mfa_required_roles" in upd:
        upd["mfa_required_roles"] = [r for r in (upd["mfa_required_roles"] or []) if r in ROLES]
        if user["role"] in upd["mfa_required_roles"] and not user.get("mfa_enabled"):
            raise HTTPException(422, "Turn on 2-step sign-in for your own account first, then require it for your role")
    for k in [k for k in upd if k.startswith("pay_")]:
        upd[k] = str(upd[k] or "").strip() or None
    if upd.get("pay_upi_id") and not re.fullmatch(r"[\w.\-]{2,64}@[A-Za-z][\w]{1,30}", upd["pay_upi_id"]):
        raise HTTPException(422, "Enter a UPI ID like estates@okaxis")
    if upd.get("pay_ifsc"):
        upd["pay_ifsc"] = upd["pay_ifsc"].upper()
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", upd["pay_ifsc"]):
            raise HTTPException(422, "Enter a valid 11-character IFSC")
    if "social" in upd:
        links = {k: str(v).strip()[:200] for k, v in (upd["social"] or {}).items() if k in SOCIAL and v}
        if any(not v.startswith("https://") for v in links.values()):
            raise HTTPException(422, "Social links start with https://")
        upd["social"] = links
    if "targets" in upd:
        monthly = (upd["targets"] or {}).get("monthly_revenue") or {}
        if any((v or 0) < 0 for v in monthly.values()):
            raise HTTPException(422, "Targets must be amounts in rupees")
        upd["targets"] = {"monthly_revenue": {str(k)[:40]: float(v) for k, v in monthly.items() if v}}
    if "health_weights" in upd:
        keys = {k for k, _, _ in PILLARS}
        weights = {k: max(0, min(100, int(v))) for k, v in (upd["health_weights"] or {}).items() if k in keys}
        if weights and not sum(weights.values()):
            raise HTTPException(422, "At least one part of the health score needs a weight")
        upd["health_weights"] = weights
    for k in ("name", "gst_rate", "invoice_due_days", "gst_enabled"):  # never empty
        if k in upd and upd[k] is None:
            del upd[k]
    return upd


@router.put("/settings")
async def put_settings(body: SettingsIn, user=Depends(require("settings", "w"))):
    upd = _checked(body.model_dump(exclude_unset=True), user)
    if upd:
        await db.settings.update_one({"id": "company"}, {"$set": upd}, upsert=True)
        clear_settings_cache()
        await audit(user, "settings_updated", "settings", "company", upd)
    return await get_settings()


@router.get("/system/status")
async def system_status(user=Depends(require("settings", "r"))):
    """Go-live checklist: what is configured on this server."""
    s = await get_settings()
    return {"site_url": SITE_URL or None, "email": email_configured(), "vault": vault.configured(),
            "turnstile": bool(os.environ.get("TURNSTILE_SECRET")), "demo_mode": bool(s.get("demo_mode")),
            "demo_data": await db.users.count_documents({"email": {"$regex": "@demo\\.sellandiamman\\.test$"}}) > 0,
            "whatsapp": bool(s.get("whatsapp")), "contact_placeholder": "00000" in (s.get("phone") or "00000")
            or "example.com" in (s.get("email") or "example.com") or "[Office" in (s.get("address") or "[Office"),
            "gst": bool(s.get("gst_enabled")), "rera": bool(s.get("rera_no")), "rent_account": bool(s.get("pay_upi_id") or s.get("pay_account_no")),
            "mfa_roles": s.get("mfa_required_roles") or [],
            "admins_without_mfa": await db.users.count_documents({"role": {"$in": ["super_admin", "director"]},
                                                                  "active": True, "mfa_enabled": {"$ne": True}}),
            "cookie_secure": os.environ.get("COOKIE_SECURE", "true").lower() != "false"}


@router.post("/settings/logo")
async def upload_logo(file: UploadFile = File(...), user=Depends(require("settings", "w"))):
    """The logo is kept as a file with its own address, so pages stay light."""
    saved = await save_upload(file, IMAGE_TYPES, 2 * 1024 * 1024)
    d = {"id": new_id(), **saved, "entity_type": "company", "entity_id": "company", "doc_type": "logo", "version": 1, "is_latest": True, "public_approved": True,
         "uploaded_by": user["id"], "uploaded_by_name": user["name"], "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    await _set_logo(f"/api/public/media/{d['id']}?w=480")
    await audit(user, "logo_updated", "settings", "company")
    return {"ok": True, "logo": f"/api/public/media/{d['id']}?w=480"}


@router.delete("/settings/logo")
async def remove_logo(user=Depends(require("settings", "w"))):
    """Goes back to the built-in SA logo."""
    await _set_logo(None)
    await audit(user, "logo_removed", "settings", "company")
    return {"ok": True}


async def _set_logo(url):
    await db.settings.update_one({"id": "company"}, {"$set": {"logo": url}}, upsert=True)
    clear_settings_cache()


# ---------------- Activity log ----------------
@router.get("/audit")
async def audit_logs(entity: Optional[str] = None, entity_id: Optional[str] = None, user_id: Optional[str] = None, action: Optional[str] = None,
                     frm: Optional[str] = None, to: Optional[str] = None, page: Page = Depends(paging), user=Depends(require("audit", "r"))):
    f = given(entity=entity, entity_id=entity_id, user_id=user_id)
    if action:
        f["action"] = contains(action)
    if frm or to:
        f["at"] = moments_between(frm, to)
    return await find_page("audit_logs", f, page, None, (("at", -1),))


@router.get("/audit/areas")
async def audit_areas(user=Depends(require("audit", "r"))):
    return sorted(a for a in await db.audit_logs.distinct("entity") if a)
