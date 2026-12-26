"""AI agents: making them, their keys and what they did."""
import re

from fastapi import APIRouter, Depends, HTTPException, Request

from app.ai.catalogue import TEMPLATE_KEYS, TEMPLATES
from app.ai.server import CALLS_PER_MINUTE, KEEP_CALLS_DAYS, KEY_PREFIX, hash_key, new_key
from app.ai.tools import PROMPTS, TOOLS
from app.core.access import can, require
from app.core.audit import audit
from app.core.clock import now_iso, today_ist
from app.core.config import SITE_URL
from app.core.db import db
from app.core.ids import new_id
from app.core.roles import PORTAL_ROLES, ROLES

router = APIRouter()


def base_url(request: Request) -> str:
    if SITE_URL:
        return SITE_URL
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "localhost").split(",")[0].strip()
    return f"{proto}://{host}"


def status_of(a):
    if a.get("revoked"):
        return "revoked"
    if a.get("expires_on") and a["expires_on"] < today_ist().isoformat():
        return "expired"
    return "active" if a.get("active") else "paused"


async def public_agents(rows):
    ids = list({a["user_id"] for a in rows})
    users = {u["id"]: u for u in await db.users.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "name": 1, "role": 1, "active": 1}).to_list(500)}
    out = []
    for a in rows:
        u = users.get(a["user_id"]) or {}
        d = {k: v for k, v in a.items() if k not in ("_id", "key_hash")}
        d.update({"status": status_of(a), "user_name": u.get("name"), "user_role": u.get("role"), "user_role_label": ROLES.get(u.get("role")),
                  "user_active": bool(u.get("active"))})
        out.append(d)
    return out


@router.get("/ai/info")
async def ai_info(request: Request, user=Depends(require("ai", "r"))):
    staff = []
    if can(user, "ai", "w"):
        rows = await db.users.find({"active": True, "role": {"$nin": PORTAL_ROLES}}, {"_id": 0, "id": 1, "name": 1, "role": 1}).sort("name", 1).to_list(500)
        staff = [{**u, "role_label": ROLES.get(u["role"])} for u in rows if u["role"] != "super_admin" or user["role"] == "super_admin"]
    return {"mcp_url": f"{base_url(request)}/api/mcp", "templates": TEMPLATES, "calls_per_minute": CALLS_PER_MINUTE, "keep_calls_days": KEEP_CALLS_DAYS,
            "key_prefix": KEY_PREFIX, "staff": staff,
            "tools": [{"name": t["name"], "title": t["title"], "description": t["description"].split("\n")[0], "write": t.get("write", False)} for t in TOOLS],
            "prompts": [{"name": p["name"], "title": p["title"], "description": p["description"]} for p in PROMPTS]}


@router.get("/ai/agents")
async def ai_agents(user=Depends(require("ai", "r"))):
    rows = await db.ai_agents.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
    return await public_agents(rows)


async def _works_as(user, uid):
    target = await db.users.find_one({"id": uid}, {"_id": 0, "id": 1, "role": 1, "active": 1, "name": 1})
    if not target or not target.get("active"):
        raise HTTPException(422, "Choose an active staff login for the agent to work as")
    if target["role"] in PORTAL_ROLES:
        raise HTTPException(422, "An agent can only work as a staff login, not a customer login")
    if target["role"] == "super_admin" and user["role"] != "super_admin":
        raise HTTPException(403, "Only a super admin can let an agent work as a super admin")
    return target


def _clean(body, partial=False):
    out = {}
    if "name" in body or not partial:
        name = str(body.get("name") or "").strip()[:60]
        if not name:
            raise HTTPException(422, "Give the agent a name")
        out["name"] = name
    if "purpose" in body:
        out["purpose"] = str(body.get("purpose") or "").strip()[:2000]
    if "access" in body or not partial:
        acc = body.get("access") or "read"
        if acc not in ("read", "write"):
            raise HTTPException(422, "Access is read or write")
        out["access"] = acc
    if "expires_on" in body:
        exp = body.get("expires_on") or None
        if exp and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(exp)):
            raise HTTPException(422, "Expiry date should look like 2026-12-31")
        out["expires_on"] = exp
    if "template" in body:
        out["template"] = body.get("template") if body.get("template") in TEMPLATE_KEYS else None
    return out


@router.post("/ai/agents")
async def ai_create(body: dict, request: Request, user=Depends(require("ai", "w"))):
    data = _clean(body)
    target = await _works_as(user, body.get("user_id") or user["id"])
    key = new_key()
    doc = {"id": new_id(), **data, "purpose": data.get("purpose", ""), "template": data.get("template"), "expires_on": data.get("expires_on"),
           "user_id": target["id"], "active": True, "revoked": False, "key_hash": hash_key(key), "key_prefix": key[:10], "key_version": 1,
           "created_by": user["id"], "created_by_name": user["name"], "created_at": now_iso(), "updated_at": now_iso(),
           "last_used_at": None, "last_ip": None, "last_client": None, "calls_total": 0}
    await db.ai_agents.insert_one(dict(doc))
    await audit(user, "ai_agent_created", "ai_agents", doc["id"], {"name": doc["name"], "works_as": target["name"], "access": doc["access"]})
    mcp = f"{base_url(request)}/api/mcp"
    return {"agent": (await public_agents([doc]))[0], "key": key, "mcp_url": mcp, "url_with_key": f"{mcp}?key={key}"}


async def _agent_or_404(aid):
    a = await db.ai_agents.find_one({"id": aid}, {"_id": 0})
    if not a:
        raise HTTPException(404, "Agent not found")
    return a


@router.patch("/ai/agents/{aid}")
async def ai_update(aid: str, body: dict, user=Depends(require("ai", "w"))):
    a = await _agent_or_404(aid)
    if a.get("revoked"):
        raise HTTPException(409, "This agent's key was revoked. Make a new agent instead.")
    upd = _clean(body, partial=True)
    if "user_id" in body and body["user_id"] and body["user_id"] != a["user_id"]:
        upd["user_id"] = (await _works_as(user, body["user_id"]))["id"]
    if "active" in body:
        upd["active"] = bool(body["active"])
    if not upd:
        return (await public_agents([a]))[0]
    upd["updated_at"] = now_iso()
    await db.ai_agents.update_one({"id": aid}, {"$set": upd})
    changed = {k: v for k, v in upd.items() if k not in ("updated_at", "purpose")}
    await audit(user, "ai_agent_paused" if upd.get("active") is False else "ai_agent_changed", "ai_agents", aid, {"name": a["name"], **changed})
    return (await public_agents([await _agent_or_404(aid)]))[0]


@router.post("/ai/agents/{aid}/rotate")
async def ai_rotate(aid: str, request: Request, user=Depends(require("ai", "w"))):
    a = await _agent_or_404(aid)
    if a.get("revoked"):
        raise HTTPException(409, "This agent's key was revoked. Make a new agent instead.")
    key = new_key()
    await db.ai_agents.update_one({"id": aid}, {"$set": {"key_hash": hash_key(key), "key_prefix": key[:10], "updated_at": now_iso()}, "$inc": {"key_version": 1}})
    await audit(user, "ai_agent_new_key", "ai_agents", aid, {"name": a["name"]})
    mcp = f"{base_url(request)}/api/mcp"
    return {"agent": (await public_agents([await _agent_or_404(aid)]))[0], "key": key, "mcp_url": mcp, "url_with_key": f"{mcp}?key={key}"}


@router.post("/ai/agents/{aid}/revoke")
async def ai_revoke(aid: str, user=Depends(require("ai", "w"))):
    a = await _agent_or_404(aid)
    await db.ai_agents.update_one({"id": aid}, {"$set": {"revoked": True, "active": False, "revoked_at": now_iso(), "revoked_by": user["name"],
                                                          "updated_at": now_iso()}, "$inc": {"key_version": 1}})
    await audit(user, "ai_agent_revoked", "ai_agents", aid, {"name": a["name"]})
    return (await public_agents([await _agent_or_404(aid)]))[0]


@router.get("/ai/calls")
async def ai_calls(user=Depends(require("ai", "r")), agent_id: str = "", errors: bool = False, page: int = 1):
    f = {}
    if agent_id:
        f["agent_id"] = agent_id
    if errors:
        f["ok"] = False
    total = await db.ai_agent_calls.count_documents(f)
    rows = await db.ai_agent_calls.find(f, {"_id": 0}).sort("at", -1).skip((max(1, page) - 1) * 50).limit(50).to_list(50)
    return {"items": rows, "total": total, "page": page, "size": 50}
