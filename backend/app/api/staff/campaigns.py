"""Marketing campaigns and the enquiries they bring."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import require
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.text import DATE

router = APIRouter()


class CampaignPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    channel: Optional[str] = Field(None, max_length=60)
    budget: Optional[float] = Field(None, ge=0)
    start_date: Optional[str] = Field(None, pattern=DATE)
    end_date: Optional[str] = Field(None, pattern=DATE)
    active: Optional[bool] = None


class CampaignIn(CampaignPatch):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(min_length=2, max_length=40, pattern=r"^[\w-]+$")
    budget: float = Field(0, ge=0)
    active: bool = True


@router.get("/campaigns")
async def campaigns(user=Depends(require("cms", "r"))):
    rows = await db.campaigns.find({}, {"_id": 0}).sort("created_at", -1).to_list(500)
    n = {x["_id"]: x async for x in db.leads.aggregate([{"$match": {"campaign_id": {"$ne": None}, "deleted": {"$ne": True}}}, {"$group": {
        "_id": "$campaign_id", "leads": {"$sum": 1}, "won": {"$sum": {"$cond": [{"$eq": ["$stage", "won"]}, 1, 0]}}}}])}
    return [{**c, "leads": n.get(c["id"], {}).get("leads", 0), "won": n.get(c["id"], {}).get("won", 0)} for c in rows]


@router.post("/campaigns")
async def new_campaign(body: CampaignIn, user=Depends(require("cms", "w"))):
    if await db.campaigns.find_one({"code": body.code}):
        raise HTTPException(409, "Another campaign has this code")
    c = {"id": new_id(), **body.model_dump(), "created_by": user["id"], "created_at": now_iso()}
    await db.campaigns.insert_one(dict(c))
    await audit(user, "campaign_created", "cms", c["id"], {"code": body.code})
    return c


@router.patch("/campaigns/{cid}")
async def edit_campaign(cid: str, body: CampaignPatch, user=Depends(require("cms", "w"))):
    """The code stays as it is: links already sent out carry it."""
    c, upd = await db.campaigns.find_one({"id": cid}, {"_id": 0}), body.model_dump(exclude_unset=True)
    if not c:
        raise HTTPException(404, "Campaign not found")
    await db.campaigns.update_one({"id": cid}, {"$set": upd})
    await audit(user, "campaign_updated", "cms", cid, upd)
    return {**c, **upd}


@router.delete("/campaigns/{cid}")
async def delete_campaign(cid: str, user=Depends(require("cms", "w"))):
    if await db.leads.find_one({"campaign_id": cid}, {"_id": 0, "id": 1}):
        raise HTTPException(422, "Enquiries came from this campaign. Switch it off instead.")
    if not (await db.campaigns.delete_one({"id": cid})).deleted_count:
        raise HTTPException(404, "Campaign not found")
    await audit(user, "campaign_deleted", "cms", cid)
    return {"ok": True}
