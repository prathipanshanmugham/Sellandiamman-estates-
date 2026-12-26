"""What an AI agent may do (used by the MCP address, see app/ai).

An AI agent works as one staff login: that person's role, branches and record scope apply to everything it does.
Its key is checked at /api/mcp; each tool call there runs as an ordinary request with a token that lives two
minutes and is never handed out. Whatever the role allows, an agent never deletes, never decides approvals, never
records money coming in or going out, and never touches logins, keys, settings, the website or the password vault."""
import re
from datetime import timedelta

import jwt
from fastapi import HTTPException, Request

from app.core.access import SECRET_FIELDS, read_branch
from app.core.clock import now, today_ist
from app.core.config import JWT_ALG, JWT_SECRET
from app.core.db import db
from app.core.roles import PORTAL_ROLES

AGENT_TOKEN_MINUTES = 2
AGENT_WRITE = ("POST", "PUT", "PATCH")
# POSTs that only work something out and change nothing: allowed for read-only agents too
AGENT_READ_POSTS = re.compile(r"^/api/(short-stay/quote|deals/commission-preview|agreements/preview|leases/preview)$")
_AGENT_RULES = (
    # (methods, path, why)
    ("*", r"^/api/(auth|vault|ai|mcp|portal|tenant|buyer|investor|my|files)(/|$)", "people"),
    ("*", r"^/api/users($|/(?!lite$))", "people"),  # the staff list (/api/users/lite) stays readable
    ("*", r"^/api/(team/me|automations/run|customers/[^/]+/data\.json)$", "people"),
    ("*", r"^/api/approvals/[^/]+/decide$", "approvals"),
    ("W", r"^/api/(settings|branches|locations|cms|posts)(/|$)", "settings"),
    ("W", r"^/api/(leads|customers)/(import|[^/]+/(anonymise|merge|logins|consent|kyc))(/|$)", "people"),
    ("W", r"^/api/(owners|investors)/[^/]+/portal-invite$", "people"),
    ("W", r"^/api/leases/[^/]+(/(tenant-login|rent|rent-back|deposit|terminate|handover|renew|months)(/|$)|$)", "money"),
    ("W", r"^/api/(invoices|expenses|investments|distributions|payments|rent-payments|charge-payments)(/|$)", "money"),
    ("W", r"^/api/(charges|payment-notices|owner-statements|ledger)/", "money"),
    ("W", r"^/api/owners/[^/]+/statement/settle$", "money"),
    ("W", r"^/api/bookings/[^/]+/(settle|undo-settlement)$", "money"),
    ("W", r"^/api/inv-projects/[^/]+/(distribute|valuations)$", "money"),
    ("W", r"^/api/deals/[^/]+/(close|commission|invoice|cancel|splits)(/|$)", "money"),
    ("W", r"^/api/short-stay/(units/[^/]+/pricing|channels)", "money"),
    ("W", r"^/api/documents(/|$)", "people"),
    ("W", r"^/api/properties/[^/]+/(verify|featured|renew-authorisation|photos)(/|$)", "approvals"),
    ("W", r"^/api/agreements/[^/]+/(finalise|signed)$", "approvals"),
)
AGENT_RULES = tuple((m, re.compile(rx), why) for m, rx, why in _AGENT_RULES)
AGENT_WHY = {
    "people": "AI agents can't use this part of the app: logins, customer portals, customer data exports, imports, merges and documents stay with people.",
    "approvals": "AI agents can't approve, verify, finalise or sign. A person does that in the app.",
    "settings": "AI agents can't change settings, branches or the website. A person does that in the app.",
    "money": "AI agents don't record money coming in or going out (rent, payments, invoices, expenses, payouts, prices). "
             "A person records it in the app; the agent can read it.",
}


def agent_blocked(access, method, path):
    """Why an agent may not make this call, or None if it may."""
    method = method.upper()
    if method == "DELETE":
        return "AI agents can't delete anything. Ask a person to do it in the app."
    if method not in ("GET", "HEAD") + AGENT_WRITE:
        return "Not allowed"
    write = method in AGENT_WRITE and not AGENT_READ_POSTS.search(path)
    if write and access != "write":
        return "This agent has read-only access."
    for when, rx, why in AGENT_RULES:
        if rx.search(path) and (when == "*" or write):
            return AGENT_WHY[why]
    return None


def make_agent_token(agent):
    return jwt.encode({"sub": agent["user_id"], "aid": agent["id"], "kv": agent.get("key_version", 1), "typ": "agent",
                       "exp": now() + timedelta(minutes=AGENT_TOKEN_MINUTES)}, JWT_SECRET, algorithm=JWT_ALG)


def agent_is_live(agent):
    if not agent or not agent.get("active") or agent.get("revoked"):
        return False
    exp = agent.get("expires_on")
    return not exp or exp >= today_ist().isoformat()


async def agent_identity(agent):
    """The staff login an agent works as, marked with the agent so the activity log shows both."""
    user = await db.users.find_one({"id": agent["user_id"], "active": True}, SECRET_FIELDS)
    if not user or user["role"] in PORTAL_ROLES:
        return None
    user["sid"] = f"agent:{agent['id']}"
    user["_agent"] = {"id": agent["id"], "name": agent["name"], "access": agent.get("access", "read")}
    return user


async def agent_user(request: Request, payload):
    agent = await db.ai_agents.find_one({"id": payload.get("aid")}, {"_id": 0, "key_hash": 0})
    if not agent_is_live(agent) or agent.get("key_version", 1) != payload.get("kv") or agent["user_id"] != payload.get("sub"):
        raise HTTPException(401, "This AI agent is paused, revoked or its key was changed")
    why = agent_blocked(agent.get("access"), request.method, request.url.path)
    if why:
        raise HTTPException(403, why)
    user = await agent_identity(agent)
    if not user:
        raise HTTPException(401, "The staff login this agent works as is not active")
    read_branch(request)
    return user
