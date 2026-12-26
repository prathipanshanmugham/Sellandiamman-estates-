"""Staff who can be given work."""
from fastapi import HTTPException

from app.core.access import can
from app.core.db import db
from app.core.roles import PORTAL_ROLES, ROLES


async def check_assignee(uid, module, what="this"):
    """Work goes only to someone who is active and can open it."""
    if not uid:
        return None
    u = await db.users.find_one({"id": uid, "active": True, "role": {"$nin": PORTAL_ROLES}}, {"_id": 0, "id": 1, "name": 1, "role": 1, "branch_ids": 1})
    if not u:
        raise HTTPException(422, "Choose someone from the active staff")
    if not can(u, module, "w"):
        raise HTTPException(422, f"{u['name']} ({ROLES[u['role']]}) cannot work on {what}. Choose someone else.")
    return u


async def names_of(ids):
    """{user id: name}, for people who have left as well."""
    ids = [i for i in set(ids) if i]
    return {u["id"]: u["name"] async for u in db.users.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "name": 1})} if ids else {}
