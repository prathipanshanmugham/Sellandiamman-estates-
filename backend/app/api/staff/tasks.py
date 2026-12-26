"""Tasks."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import can, require
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify

router = APIRouter()


class TaskIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: Optional[str] = None
    assigned_to: Optional[str] = None
    due_date: Optional[str] = None
    priority: str = Field("medium", pattern=r"^(low|medium|high|urgent)$")
    kind: str = "general"
    related_type: Optional[str] = None
    related_id: Optional[str] = None


@router.get("/tasks")
async def list_tasks(user=Depends(require("tasks", "r"))):
    f = {}
    if user["role"] not in ("super_admin", "director", "branch_manager"):
        f["$or"] = [{"assigned_to": user["id"]}, {"created_by": user["id"]}]
        if can(user, "shortstay", "w"):
            f["$or"].append({"kind": "cleaning"})
    return await db.tasks.find(f, {"_id": 0}).sort("due_date", 1).to_list(2000)


@router.post("/tasks")
async def new_task(body: TaskIn, user=Depends(require("tasks", "w"))):
    t = {"id": new_id(), **body.model_dump(), "status": "open", "created_by": user["id"], "comments": [],
         "created_at": now_iso()}
    t["assigned_to"] = t["assigned_to"] or user["id"]
    await db.tasks.insert_one(dict(t))
    if t["assigned_to"] != user["id"]:
        await notify([t["assigned_to"]], f"Task assigned: {t['title']}", "", "/erp/tasks", dedupe=f"task:{t['id']}")
    return t


@router.patch("/tasks/{tid}")
async def update_task(tid: str, body: dict, user=Depends(require("tasks", "w"))):
    t = await db.tasks.find_one({"id": tid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Task not found")
    mine = user["id"] in (t.get("assigned_to"), t.get("created_by")) or (t.get("kind") == "cleaning" and can(user, "shortstay", "w"))
    if not mine and user["role"] not in ("super_admin", "director", "branch_manager"):
        raise HTTPException(404, "Task not found")
    upd = {k: body[k] for k in ("status", "priority", "due_date", "assigned_to") if k in body}
    if upd.get("status") and upd["status"] not in ("open", "in_progress", "done"):
        raise HTTPException(422, "Invalid status")
    op = {"$set": upd} if upd else {}
    if body.get("comment"):
        op["$push"] = {"comments": {"at": now_iso(), "by": user["name"], "text": str(body["comment"])[:1000]}}
    if op:
        await db.tasks.update_one({"id": tid}, op)
    return {"ok": True}
