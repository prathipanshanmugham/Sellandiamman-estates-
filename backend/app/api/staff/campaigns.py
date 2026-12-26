"""Marketing campaigns and the enquiries they bring."""
from fastapi import APIRouter, Depends, HTTPException

from app.core.access import require
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id

router = APIRouter()


@router.get("/campaigns")
async def campaigns(user=Depends(require("cms", "r"))):
    rows = await db.campaigns.find({}, {"_id": 0}).to_list(200)
    for c in rows:
        c["leads"] = await db.leads.count_documents({"campaign_id": c["id"]})
        c["won"] = await db.leads.count_documents({"campaign_id": c["id"], "stage": "won"})
    return rows


@router.post("/campaigns")
async def new_campaign(body: dict, user=Depends(require("cms", "w"))):
    if not body.get("name") or not body.get("code"):
        raise HTTPException(422, "Name and code are required")
    if await db.campaigns.find_one({"code": body["code"]}):
        raise HTTPException(409, "Campaign code already exists")
    c = {"id": new_id(), "name": str(body["name"])[:120], "code": str(body["code"])[:40], "channel": body.get("channel"),
         "budget": float(body.get("budget") or 0), "start_date": body.get("start_date"), "created_at": now_iso()}
    await db.campaigns.insert_one(dict(c))
    return c
