"""Who is calling and what they may see: sessions, permissions, own-record and branch limits.

Every request needs its session and its account. Both are kept in memory for a few seconds, so a screen that makes
ten calls reads them once. Signing out, password changes, role changes and deactivation clear them at once."""
from contextvars import ContextVar
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, Request

from app.core.audit import audit
from app.core.cache import Cache
from app.core.clock import now
from app.core.config import JWT_ALG, JWT_SECRET, PORTAL_IDLE_HOURS, PORTAL_MAX_HOURS, STAFF_IDLE_HOURS, STAFF_MAX_HOURS
from app.core.db import db
from app.core.roles import ALL_BRANCH_ROLES, BRANCH_SCOPED, OWN_SCOPE, PERMS, PORTAL_ROLES, ROLES
from app.core.settings import get_settings_cached

# Branch chosen in the staff app's picker for this request (header X-Branch); empty = all the person may see.
REQ_BRANCH: ContextVar = ContextVar("req_branch", default=None)
# Fields of an account that never leave the sign-in code.
SECRET_FIELDS = {"_id": 0, "password_hash": 0, "mfa_secret": 0, "mfa_pending_secret": 0, "mfa_recovery": 0, "photo": 0}
PROFILE_FIELDS = ("designation", "department", "reports_to", "whatsapp", "show_in_directory", "joined_on")
# Paths a signed-in user may still call while their role requires 2-step login and they have not set it up.
MFA_EXEMPT = ("/api/auth/",)

_sessions = Cache(15, 5000)
_accounts = Cache(15, 5000)


def forget_session(sid):
    _sessions.drop(sid)


def forget_account(uid):
    """Call after changing an account or its sessions, so the change applies to the very next request."""
    _accounts.drop(uid)
    _sessions.clear()


def forget_everyone():
    _accounts.clear()
    _sessions.clear()


def session_hours(role):
    """(hours without use, hours at most) a sign-in lasts."""
    return (PORTAL_IDLE_HOURS, PORTAL_MAX_HOURS) if role in PORTAL_ROLES else (STAFF_IDLE_HOURS, STAFF_MAX_HOURS)


def mfa_required_for(user, settings) -> bool:
    return user.get("role") in (settings.get("mfa_required_roles") or [])


def public_user(u, settings=None):
    """The account as the browser may see it."""
    out = {"id": u["id"], "email": u["email"], "name": u.get("name"), "role": u["role"],
           "role_label": ROLES.get(u["role"]), "branch_ids": u.get("branch_ids", []), "active": u.get("active"),
           "phone": u.get("phone"), "permissions": PERMS.get(u["role"], {}), "created_at": u.get("created_at"),
           "mfa_enabled": bool(u.get("mfa_enabled")), "owner_id": u.get("owner_id"),
           "investor_id": u.get("investor_id"), "customer_id": u.get("customer_id"), "last_login": u.get("last_login"),
           "all_branches": u["role"] in ALL_BRANCH_ROLES or not u.get("branch_ids"),
           **{k: u.get(k) for k in PROFILE_FIELDS}}
    if settings is not None:
        out["mfa_setup_required"] = mfa_required_for(u, settings) and not u.get("mfa_enabled")
    return out


# ---------------- Signed-in user ----------------
async def _session(sid):
    async def load():
        return await db.sessions.find_one({"sid": sid, "revoked": False},
                                          {"_id": 0, "sid": 1, "user_id": 1, "expires_at": 1, "created_at": 1})
    return await _sessions.fetch(sid, load) if sid else None


async def _account(uid):
    async def load():
        return await db.users.find_one({"id": uid, "active": True}, SECRET_FIELDS)
    return await _accounts.fetch(uid, load) if uid else None


async def _keep_alive(sess, role):
    """A session in use is extended once half of its idle time has passed, up to the longest a sign-in may last."""
    idle, longest = session_hours(role)
    t = now()
    if sess["expires_at"] - t > timedelta(hours=idle / 2):
        return
    until = min(t + timedelta(hours=idle), sess["created_at"] + timedelta(hours=longest))
    if until > sess["expires_at"]:
        await db.sessions.update_one({"sid": sess["sid"], "revoked": False}, {"$set": {"expires_at": until}})
        sess["expires_at"] = until


def read_branch(request: Request):
    """The picked branch comes with each call; a file opened in a new tab carries it in the address (?_branch=)."""
    REQ_BRANCH.set((request.headers.get("x-branch") or request.query_params.get("_branch") or "").strip()[:40] or None)


async def current_user(request: Request):
    token = request.cookies.get("access_token")
    auth = request.headers.get("Authorization", "")
    if not token and auth.startswith("Bearer "):
        token = auth[7:]
    if not token:
        raise HTTPException(401, "Please sign in")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Please sign in again")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Please sign in again")
    if payload.get("typ") == "agent":
        from app.core.agents import agent_user
        return await agent_user(request, payload)
    if payload.get("typ"):  # tokens for files, the 2-step code or the vault are not sign-ins
        raise HTTPException(401, "Please sign in again")
    sess = await _session(payload.get("sid"))
    if not sess or sess["expires_at"] < now() or sess["user_id"] != payload.get("sub"):
        raise HTTPException(401, "You were signed out. Please sign in again.")
    account = await _account(sess["user_id"])
    if not account:
        raise HTTPException(401, "This login is switched off")
    await _keep_alive(sess, account["role"])
    user = {**account, "sid": sess["sid"]}
    read_branch(request)
    if not user.get("mfa_enabled") and not request.url.path.startswith(MFA_EXEMPT):
        if mfa_required_for(user, await get_settings_cached()):
            raise HTTPException(403, "mfa_setup_required")
    return user


async def staff_user(user=Depends(current_user)):
    if user["role"] in PORTAL_ROLES:
        raise HTTPException(403, "This area is for staff accounts")
    return user


async def portal_user(user=Depends(current_user)):
    """Any customer sign-in (owner, investor, tenant, buyer)."""
    if user["role"] not in PORTAL_ROLES:
        raise HTTPException(403, "This area is for customer accounts")
    return user


def _portal(role, field, who):
    async def dep(user=Depends(current_user)):
        if user["role"] != role or not user.get(field):
            raise HTTPException(403, f"This area is for {who}")
        return user
    return dep


owner_user = _portal("owner", "owner_id", "property owners")
investor_user = _portal("investor", "investor_id", "investors")
tenant_user = _portal("tenant", "customer_id", "tenants")
buyer_user = _portal("buyer", "customer_id", "buyers and clients")


# ---------------- Permissions ----------------
def can(user, module, action="r"):
    return action in PERMS.get(user["role"], {}).get(module, "")


def require(module, action):
    return require_any((module, action))


def require_any(*rights):
    """Passes when the person has any one of these rights: ("leases", "w"), ("finance", "w")."""
    async def dep(request: Request, user=Depends(current_user)):
        if not any(can(user, m, a) for m, a in rights):
            await audit(user, "permission_denied", rights[0][0], None, {"action": rights[0][1], "path": request.url.path})
            raise HTTPException(403, "You do not have permission for this action")
        return user
    dep.rights = rights
    return dep


# Money from tenants is recorded by those who look after the leases and by the accountant.
takes_money = require_any(("leases", "w"), ("finance", "w"))


# ---------------- Branches and own records ----------------
def allowed_branches(user):
    """None = every branch; otherwise the branch ids on the person's account."""
    if not user or user.get("role") in ALL_BRANCH_ROLES or not user.get("branch_ids"):
        return None
    return list(user["branch_ids"])


def branch_filter(user, field="branch_id", selected=None):
    """Mongo filter for the branches this person may see, narrowed to the branch picked in the app (if any)."""
    allowed = allowed_branches(user)
    sel = selected if selected is not None else REQ_BRANCH.get()
    if sel and sel != "all" and (allowed is None or sel in allowed):
        return {field: sel}
    if allowed is not None:
        return {field: {"$in": allowed}}
    return {}


def in_branch(user, branch_id) -> bool:
    allowed = allowed_branches(user)
    return allowed is None or branch_id in allowed


def check_branch(user, branch_id):
    if branch_id and not in_branch(user, branch_id):
        raise HTTPException(403, "You can only work with records of your own branch")


def home_branch(user):
    """Branch for new records made in the 'all branches' view: the picked branch, else the person's first branch."""
    sel = REQ_BRANCH.get()
    if sel and sel != "all" and in_branch(user, sel):
        return sel
    return (user.get("branch_ids") or [None])[0] if user else None


def reach(user, module):
    """Mongo filter for the records of an area this person may open. The branch picked in the app narrows lists and
    totals, not single records: a message about another of their branches must still open."""
    f = {}
    field = OWN_SCOPE.get(user["role"], {}).get(module)
    if field:
        f[field] = user["id"]
    allowed = allowed_branches(user) if module in BRANCH_SCOPED else None
    if allowed is not None:
        f["branch_id"] = {"$in": allowed}
    return f


def scope(user, module):
    """Mongo filter for lists and totals: what the person may see, in the branch they picked."""
    f = reach(user, module)
    if module in BRANCH_SCOPED:
        f.update(branch_filter(user))
    return f


def is_scoped(user, module):
    return bool(OWN_SCOPE.get(user["role"], {}).get(module))


async def get_scoped(coll, module, user, rid, fields=None):
    doc = await db[coll].find_one({"id": rid, "deleted": {"$ne": True}, **reach(user, module)}, fields or {"_id": 0})
    if not doc:
        raise HTTPException(404, "Record not found")
    return doc
