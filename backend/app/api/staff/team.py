"""Team directory and organisation chart."""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.access import staff_user
from app.core.audit import audit
from app.core.db import db
from app.core.files import IMAGE_TYPES
from app.core.roles import PORTAL_ROLES, ROLES
from app.core.settings import get_settings
from app.core.text import normalize_phone
from app.documents.org_chart import org_pdf_bytes
from app.services.places import PUBLIC_BRANCH

router = APIRouter()
DIR_FIELDS = {"_id": 0, "id": 1, "name": 1, "email": 1, "phone": 1, "whatsapp": 1, "role": 1, "branch_ids": 1,
              "designation": 1, "department": 1, "reports_to": 1, "photo": 1, "show_in_directory": 1, "joined_on": 1}


async def directory():
    people = await db.users.find({"active": True, "role": {"$nin": PORTAL_ROLES},
                                  "show_in_directory": {"$ne": False}}, DIR_FIELDS).to_list(1000)
    ids = {p["id"] for p in people}
    for p in people:
        p["role_label"] = ROLES.get(p["role"])
        if p.get("reports_to") not in ids:
            p["reports_to"] = None
    return people


@router.get("/team/org")
async def org(user=Depends(staff_user)):
    s = await get_settings()
    br = await db.branches.find({"active": {"$ne": False}}, {"_id": 0}).sort([("is_head_office", -1), ("order", 1)]).to_list(100)
    return {"company": {"name": s.get("name"), "phone": s.get("phone"), "email": s.get("email"), "address": s.get("address")},
            "branches": [{k: b.get(k) for k in PUBLIC_BRANCH + ["manager_id"]} for b in br], "people": await directory()}


class MeIn(BaseModel):
    phone: Optional[str] = Field(None, max_length=20)
    whatsapp: Optional[str] = Field(None, max_length=20)
    photo: Optional[str] = Field(None, max_length=300_000)


@router.patch("/team/me")
async def update_me(body: MeIn, user=Depends(staff_user)):
    upd = body.model_dump(exclude_unset=True)
    for k in ("phone", "whatsapp"):
        if upd.get(k):
            upd[k] = normalize_phone(upd[k])
    if upd.get("photo"):
        m = re.match(r"^data:(image/(?:png|jpeg|webp));base64,", upd["photo"])
        if not m or m.group(1) not in IMAGE_TYPES:
            raise HTTPException(422, "Photo must be a PNG, JPEG or WebP image")
    await db.users.update_one({"id": user["id"]}, {"$set": upd})
    await audit(user, "profile_updated", "users", user["id"], {k: ("(photo)" if k == "photo" else v) for k, v in upd.items()})
    return {"ok": True}


@router.get("/team/org.pdf")
async def org_pdf(user=Depends(staff_user)):
    d = await org(user)
    await audit(user, "export", "users", "org_chart")
    return Response(org_pdf_bytes(d["company"], d["people"], d["branches"]), media_type="application/pdf",
                    headers={"Content-Disposition": "inline; filename=organisation-chart.pdf"})
