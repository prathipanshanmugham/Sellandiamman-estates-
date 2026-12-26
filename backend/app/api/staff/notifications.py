"""Notifications and running the reminders now."""
from fastapi import APIRouter, Depends

from app.core.access import current_user, require
from app.core.db import db
from app.core.paging import Page, find_page, paging
from app.jobs.reminders import run_automations

router = APIRouter()


@router.get("/notifications")
async def my_notifications(unread: bool = False, page: Page = Depends(paging), user=Depends(current_user)):
    f = {"user_id": user["id"], **({"read": False} if unread else {})}
    out = await find_page("notifications", f, page, {"dedupe_key": 0, "email_status": 0, "user_id": 0})
    return {**out, "unread": await db.notifications.count_documents({"user_id": user["id"], "read": False})}


@router.get("/notifications/unread")
async def unread_count(user=Depends(current_user)):
    return {"unread": await db.notifications.count_documents({"user_id": user["id"], "read": False})}


@router.post("/notifications/read")
async def read_all(user=Depends(current_user)):
    await db.notifications.update_many({"user_id": user["id"], "read": False}, {"$set": {"read": True}})
    return {"ok": True}


@router.post("/notifications/{nid}/read")
async def read_one(nid: str, user=Depends(current_user)):
    await db.notifications.update_one({"id": nid, "user_id": user["id"]}, {"$set": {"read": True}})
    return {"ok": True}


@router.post("/automations/run")
async def run_now(user=Depends(require("settings", "r"))):
    """Checks for reminders now instead of at the next full hour."""
    return {"checked": await run_automations()}
