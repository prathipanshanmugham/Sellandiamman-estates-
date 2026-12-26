"""Tasks."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import branch_filter, can, home_branch, reach, require
from app.core.audit import audit
from app.core.clock import now_iso, today_str
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify
from app.core.paging import Page, find_page, paging
from app.core.text import DATE, contains, given
from app.services.people import check_assignee, names_of

router = APIRouter()
BOSSES = ("super_admin", "director", "branch_manager")
Priority = Literal["low", "medium", "high", "urgent"]


class TaskPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=2, max_length=200)
    description: Optional[str] = Field(None, max_length=3000)
    assigned_to: Optional[str] = None
    due_date: Optional[str] = Field(None, pattern=DATE)
    priority: Optional[Priority] = None
    status: Optional[Literal["open", "in_progress", "done"]] = None
    comment: Optional[str] = Field(None, max_length=1000)


class TaskIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: Optional[str] = Field(None, max_length=3000)
    assigned_to: Optional[str] = None
    due_date: Optional[str] = Field(None, pattern=DATE)
    priority: Priority = "medium"
    kind: str = Field("general", max_length=30)
    related_type: Optional[str] = Field(None, max_length=30)
    related_id: Optional[str] = Field(None, max_length=60)


def _visible(user, lists=True):
    """Managers see the tasks of their branches; everyone sees their own; short-stay staff also see the cleaning."""
    own = [{"assigned_to": user["id"]}, {"created_by": user["id"]}]
    bf = branch_filter(user) if lists else reach(user, "leads") if user["role"] in BOSSES else {}
    if user["role"] in BOSSES:
        return {"$or": [*own, bf, *([{"branch_id": None}] if user["role"] != "branch_manager" else [])]} if bf else {}
    if can(user, "shortstay", "w"):
        own.append({"kind": "cleaning", **branch_filter(user)})
    return {"$or": own}


@router.get("/tasks")
async def list_tasks(status: str = "open", mine: bool = False, kind: Optional[str] = None, q: Optional[str] = None, assigned_to: Optional[str] = None,
                     related_id: Optional[str] = None, page: Page = Depends(paging), user=Depends(require("tasks", "r"))):
    """status: open (not done yet), overdue, today, done, all."""
    today, seen = today_str(), _visible(user)
    want = {"open": {"status": {"$ne": "done"}}, "overdue": {"status": {"$ne": "done"}, "due_date": {"$ne": None, "$lt": today}},
            "today": {"status": {"$ne": "done"}, "due_date": today}, "done": {"status": "done"}, "all": {}}
    if status not in want:
        raise HTTPException(422, "Unknown status")
    parts = [seen, want[status], given(kind=kind, related_id=related_id, assigned_to=user["id"] if mine else assigned_to)]
    if q:
        parts.append({"$or": [{"title": contains(q)}, {"description": contains(q)}]})
    order = [("done_at", -1), ("created_at", -1)] if status == "done" else [("due_date", 1), ("created_at", -1)]
    out = await find_page("tasks", {"$and": parts}, page, None, order)
    names = await names_of([t.get("assigned_to") for t in out["items"]] + [t.get("created_by") for t in out["items"]])
    late = await db.tasks.count_documents({"$and": [seen, want["overdue"]]})
    return {**out, "overdue": late, "items": [{**t, "assigned_name": names.get(t.get("assigned_to")), "created_by_name": names.get(t.get("created_by"))} for t in out["items"]]}


async def _task(user, tid):
    t = await db.tasks.find_one({"$and": [{"id": tid}, _visible(user, lists=False)]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Task not found")
    return t


@router.get("/tasks/{tid}")
async def get_task(tid: str, user=Depends(require("tasks", "r"))):
    t = await _task(user, tid)
    names = await names_of([t.get("assigned_to"), t.get("created_by")])
    return {**t, "assigned_name": names.get(t.get("assigned_to")), "created_by_name": names.get(t.get("created_by"))}


@router.post("/tasks")
async def new_task(body: TaskIn, user=Depends(require("tasks", "w"))):
    who = await check_assignee(body.assigned_to, "tasks", "tasks") if body.assigned_to and body.assigned_to != user["id"] else user
    t = {"id": new_id(), **body.model_dump(), "assigned_to": who["id"], "branch_id": home_branch(user) or home_branch(who), "status": "open",
         "created_by": user["id"], "comments": [], "created_at": now_iso()}
    await db.tasks.insert_one(dict(t))
    if t["assigned_to"] != user["id"]:
        await notify([t["assigned_to"]], f"A task for you: {t['title']}", t.get("description") or "", f"/erp/tasks?open={t['id']}", dedupe=f"task:{t['id']}")
    return t


@router.patch("/tasks/{tid}")
async def update_task(tid: str, body: TaskPatch, user=Depends(require("tasks", "w"))):
    t, upd = await _task(user, tid), body.model_dump(exclude_unset=True)
    comment = (upd.pop("comment", None) or "").strip()
    for k in ("title", "priority", "status", "assigned_to"):
        if k in upd and not upd[k]:
            del upd[k]
    if upd.get("assigned_to") and upd["assigned_to"] != t.get("assigned_to"):
        await check_assignee(upd["assigned_to"], "tasks", "tasks")
    if upd.get("status"):
        upd["done_at"] = now_iso() if upd["status"] == "done" else None
    op = {"$set": {**upd, "updated_at": now_iso()}}
    if comment:
        op["$push"] = {"comments": {"at": now_iso(), "by": user["name"], "text": comment}}
    await db.tasks.update_one({"id": tid}, op)
    link = f"/erp/tasks?open={tid}"
    if upd.get("assigned_to") and upd["assigned_to"] not in (t.get("assigned_to"), user["id"]):
        await notify([upd["assigned_to"]], f"A task for you: {upd.get('title') or t['title']}", "", link, dedupe=f"task:{tid}:{upd['assigned_to']}")
    others = {t.get("assigned_to"), t.get("created_by")} - {user["id"], None}
    if comment and others:
        await notify(others, f"{user['name']} on: {t['title']}", comment[:160], link)
    if upd.get("status") == "done" and t["status"] != "done" and t.get("created_by") not in (user["id"], None):
        await notify([t["created_by"]], f"Task done: {t['title']}", user["name"], link, dedupe=f"taskdone:{tid}:{now_iso()[:16]}")
    return {"ok": True}


@router.delete("/tasks/{tid}")
async def delete_task(tid: str, user=Depends(require("tasks", "w"))):
    t = await _task(user, tid)
    if t.get("created_by") != user["id"] and user["role"] not in BOSSES:
        raise HTTPException(403, "Only the person who made the task, or a manager, can delete it")
    await db.tasks.delete_one({"id": tid})
    await audit(user, "task_deleted", "tasks", tid, {"title": t["title"]})
    return {"ok": True}
