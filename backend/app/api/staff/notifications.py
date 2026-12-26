"""Notifications and running the reminders now."""
from fastapi import APIRouter, Depends

from app.core.access import current_user, require
from app.core.db import db
from app.jobs.reminders import run_automations

router = APIRouter()


@router.get("/notifications")
async def my_notifications(user=Depends(current_user)):
    return await db.notifications.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(100)


@router.post("/notifications/read")
async def read_all(user=Depends(current_user)):
    await db.notifications.update_many({"user_id": user["id"], "read": False}, {"$set": {"read": True}})
    return {"ok": True}


@router.post("/automations/run")
async def run_now(user=Depends(require("dashboard", "r"))):
    return {"checked": await run_automations()}
