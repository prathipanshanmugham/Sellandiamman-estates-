"""Company settings, logo, server status and the activity log."""
import base64
import re
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.core.access import can, require, staff_user
from app.core.audit import audit
from app.core.config import SITE_URL
from app.core.db import db
from app.core.notify import email_configured
from app.core.roles import ROLES
from app.core.settings import clear_settings_cache, get_settings
from app.domain.health import PILLARS

router = APIRouter()
SETTINGS_FIELDS = ["name", "legal_name", "phone", "whatsapp", "email", "address", "gstin", "gst_enabled", "gst_rate",
                   "cities", "localities", "approvals", "demo_mode", "invoice_due_days", "office_hours", "enquiry_routing",
                   "rera_no", "social", "mfa_required_roles", "email_notifications", "map_center", "agreement_signatory",
                   "agreement_signatory_designation", "targets", "health_weights", "pay_upi_id", "pay_account_name",
                   "pay_bank_name", "pay_account_no", "pay_ifsc", "pay_note"]
CMS_FIELDS = ["hero_title", "hero_subtitle", "seo_title", "seo_description", "testimonials", "announcement"]


@router.get("/settings")
async def get_all_settings(user=Depends(staff_user)):
    if not (can(user, "settings", "r") or can(user, "cms", "r")):
        raise HTTPException(403, "You do not have permission for this action")
    return await get_settings()


@router.put("/settings")
async def put_settings(body: dict, user=Depends(staff_user)):
    allowed = (SETTINGS_FIELDS if can(user, "settings", "w") else []) + (CMS_FIELDS if can(user, "cms", "w") else [])
    if not allowed:
        raise HTTPException(403, "You do not have permission for this action")
    upd = {k: v for k, v in body.items() if k in allowed}
    if "gst_rate" in upd:
        rate = float(upd["gst_rate"] or 0)
        if rate < 0 or rate > 28:
            raise HTTPException(422, "GST rate must be between 0 and 28")
        upd["gst_rate"] = rate
    if "mfa_required_roles" in upd:
        roles = [r for r in (upd["mfa_required_roles"] or []) if r in ROLES]
        if user["role"] in roles and not user.get("mfa_enabled"):
            raise HTTPException(422, "Turn on 2-step sign-in for your own account first, then require it for your role")
        upd["mfa_required_roles"] = roles
    for k in [k for k in upd if k.startswith("pay_")]:
        upd[k] = str(upd[k] or "").strip()[:300 if k == "pay_note" else 80] or None
    if upd.get("pay_upi_id") and not re.fullmatch(r"[\w.\-]{2,64}@[A-Za-z][\w]{1,30}", upd["pay_upi_id"]):
        raise HTTPException(422, "Enter a UPI ID like estates@okaxis")
    if upd.get("pay_ifsc") and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", upd["pay_ifsc"].upper()):
        raise HTTPException(422, "Enter a valid 11-character IFSC")
    if upd.get("pay_ifsc"):
        upd["pay_ifsc"] = upd["pay_ifsc"].upper()
    if "social" in upd:
        upd["social"] = {k: str(v)[:200] for k, v in (upd["social"] or {}).items()
                         if k in ("facebook", "instagram", "youtube", "linkedin", "x", "google_business") and v}
    if "testimonials" in upd:
        upd["testimonials"] = [{"quote": str(t.get("quote", ""))[:400], "name": str(t.get("name", ""))[:80]}
                               for t in (upd["testimonials"] or []) if isinstance(t, dict) and t.get("quote")][:9]
    if "targets" in upd:
        mr = (upd["targets"] or {}).get("monthly_revenue") or {}
        try:
            upd["targets"] = {"monthly_revenue": {str(k)[:40]: max(0.0, float(v)) for k, v in mr.items() if v not in (None, "")}}
        except (TypeError, ValueError):
            raise HTTPException(422, "Targets must be amounts in rupees")
    if "health_weights" in upd:
        keys = {k for k, _, _ in PILLARS}
        w = {k: max(0, min(100, int(v))) for k, v in (upd["health_weights"] or {}).items() if k in keys}
        if w and sum(w.values()) == 0:
            raise HTTPException(422, "At least one part of the health score needs a weight")
        upd["health_weights"] = w
    for k in ("agreement_signatory", "agreement_signatory_designation"):
        if k in upd:
            upd[k] = str(upd[k] or "")[:80]
    if "invoice_due_days" in upd:
        upd["invoice_due_days"] = max(0, min(120, int(upd["invoice_due_days"] or 15)))
    await db.settings.update_one({"id": "company"}, {"$set": upd}, upsert=True)
    clear_settings_cache()
    await audit(user, "settings_updated", "settings", "company", upd)
    return await get_settings()


@router.get("/system/status")
async def system_status(user=Depends(require("settings", "r"))):
    """Go-live checklist: what is configured on this server."""
    import os
    s = await get_settings()
    return {"site_url": SITE_URL or None, "email": email_configured(),
            "turnstile": bool(os.environ.get("TURNSTILE_SECRET")), "demo_mode": bool(s.get("demo_mode")),
            "demo_data": await db.users.count_documents({"email": {"$regex": "@demo\\.sellandiamman\\.test$"}}) > 0,
            "whatsapp": bool(s.get("whatsapp")), "contact_placeholder": "00000" in (s.get("phone") or "00000")
            or "example.com" in (s.get("email") or "example.com") or "[Office" in (s.get("address") or "[Office"),
            "gst": bool(s.get("gst_enabled")), "rera": bool(s.get("rera_no")),
            "mfa_roles": s.get("mfa_required_roles") or [],
            "admins_without_mfa": await db.users.count_documents({"role": {"$in": ["super_admin", "director"]},
                                                                  "active": True, "mfa_enabled": {"$ne": True}}),
            "cookie_secure": os.environ.get("COOKIE_SECURE", "true").lower() != "false"}


@router.post("/settings/logo")
async def upload_logo(file: UploadFile = File(...), user=Depends(require("settings", "w"))):
    data = await file.read()
    if file.content_type not in ("image/png", "image/jpeg", "image/webp") or len(data) > 1024 * 1024:
        raise HTTPException(422, "Logo must be PNG/JPEG/WebP under 1 MB")
    url = f"data:{file.content_type};base64,{base64.b64encode(data).decode()}"
    await db.settings.update_one({"id": "company"}, {"$set": {"logo": url}}, upsert=True)
    clear_settings_cache()
    await audit(user, "logo_updated", "settings", "company")
    return {"ok": True}


@router.delete("/settings/logo")
async def remove_logo(user=Depends(require("settings", "w"))):
    """Goes back to the built-in SA logo."""
    await db.settings.update_one({"id": "company"}, {"$set": {"logo": None}}, upsert=True)
    clear_settings_cache()
    await audit(user, "logo_removed", "settings", "company")
    return {"ok": True}


@router.get("/audit")
async def audit_logs(entity: Optional[str] = None, entity_id: Optional[str] = None, user=Depends(require("audit", "r"))):
    f = {}
    if entity:
        f["entity"] = entity
    if entity_id:
        f["entity_id"] = entity_id
    return await db.audit_logs.find(f, {"_id": 0}).sort("at", -1).to_list(1000)
