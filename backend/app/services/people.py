"""What a request may point at: staff who can be given work, our branches, records that exist."""
from fastapi import HTTPException

from app.core.access import can, check_branch
from app.core.db import db
from app.core.roles import PORTAL_ROLES, ROLES


async def check_assignee(uid, module=None, what="this"):
    """Work goes only to someone who is active and can open it."""
    if not uid:
        return None
    u = await db.users.find_one({"id": uid, "active": True, "role": {"$nin": PORTAL_ROLES}}, {"_id": 0, "id": 1, "name": 1, "role": 1, "branch_ids": 1})
    if not u:
        raise HTTPException(422, "Choose someone from the active staff")
    if module and not can(u, module, "w"):
        raise HTTPException(422, f"{u['name']} ({ROLES[u['role']]}) cannot work on {what}. Choose someone else.")
    return u


async def check_our_branch(user, branch_id):
    """A branch named in a request: one of ours, still open, and within the person's reach."""
    check_branch(user, branch_id)
    if branch_id and not await db.branches.find_one({"id": branch_id, "active": {"$ne": False}}, {"_id": 0, "id": 1}):
        raise HTTPException(422, "Choose one of our branches")


async def there(coll, ids):
    """Those of the ids that lead to a record."""
    ids = [i for i in dict.fromkeys(ids or []) if i]
    known = {r["id"] async for r in db[coll].find({"id": {"$in": ids}, "deleted": {"$ne": True}}, {"_id": 0, "id": 1})} if ids else set()
    return [i for i in ids if i in known]


async def names_of(ids):
    """{user id: name}, for people who have left as well."""
    ids = [i for i in set(ids) if i]
    return {u["id"]: u["name"] async for u in db.users.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "name": 1})} if ids else {}
