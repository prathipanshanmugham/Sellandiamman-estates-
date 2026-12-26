"""The MCP address AI apps connect to: POST /api/mcp."""
import hashlib
import json
import os
import random
import re
import secrets
import time
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from app.ai.tools import APP_NAME, MAX_TEXT, PROMPTS, TOOL_MAP, Ctx, ToolError, instructions, tool_defs
from app.core.access import REQ_BRANCH
from app.core.agents import agent_identity, agent_is_live
from app.core.clock import now, now_iso
from app.core.config import logger
from app.core.db import db
from app.core.ids import new_id
from app.core.security import client_ip
from app.core.settings import get_settings

router = APIRouter()
KEY_PREFIX = "sae_"
CALLS_PER_MINUTE = 240
KEEP_CALLS_DAYS = 90
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(30)


_rate: dict = {}


def _rate_ok(aid):
    if os.environ.get("DISABLE_RATE_LIMIT") == "true":
        return True
    t = time.time()
    hits = [h for h in _rate.get(aid, []) if h > t - 60]
    if len(hits) >= CALLS_PER_MINUTE:
        _rate[aid] = hits
        return False
    hits.append(t)
    _rate[aid] = hits
    return True


def _key_from(request: Request):
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer ") and auth[7:].strip().startswith(KEY_PREFIX):
        return auth[7:].strip()
    return (request.headers.get("x-api-key") or request.query_params.get("key") or "").strip()


def _rpc_error(mid, code, message, status=200, headers=None):
    return JSONResponse({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}, status_code=status, headers=headers)


def _redact(args):
    try:
        text = json.dumps(args, ensure_ascii=False, default=str)
    except Exception:
        text = str(args)
    text = re.sub(r'("(?:password|secret|otp|token|key|upi_ref|reference)"\s*:\s*)"[^"]*"', r'\1"***"', text, flags=re.I)
    return text[:600]


async def _log(ctx: Ctx, method, tool, args, ok, error, ms):
    await db.ai_agent_calls.insert_one({"id": new_id(), "agent_id": ctx.agent["id"], "agent_name": ctx.agent["name"], "user_id": ctx.user["id"],
                                        "user_name": ctx.user["name"], "method": method, "tool": tool, "args": _redact(args) if args else None,
                                        "ok": ok, "error": (error or "")[:400] or None, "ms": ms, "ip": client_ip(ctx.request), "at": now_iso()})
    if random.random() < 0.01:
        await db.ai_agent_calls.delete_many({"at": {"$lt": (now() - timedelta(days=KEEP_CALLS_DAYS)).isoformat()}})


async def _handle(ctx: Ctx, msg, company):
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None, "error": {"code": -32600, "message": "Invalid request"}}
    mid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    is_note = "id" not in msg

    def ok(result):
        return None if is_note else {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code, text):
        return None if is_note else {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}

    if method.startswith("notifications/"):
        return None
    if method == "initialize":
        want = params.get("protocolVersion")
        ci = params.get("clientInfo") or {}
        await db.ai_agents.update_one({"id": ctx.agent["id"]}, {"$set": {"last_client": f"{ci.get('name', '')} {ci.get('version', '')}".strip()[:80] or None}})
        await _log(ctx, "initialize", None, {"client": ci.get("name")}, True, None, 0)
        return ok({"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                   "capabilities": {"tools": {"listChanged": False}, "prompts": {"listChanged": False}},
                   "serverInfo": {"name": "sellandiamman-estates", "title": APP_NAME, "version": ctx.request.app.version},
                   "instructions": instructions(ctx.agent, ctx.user, company)})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": tool_defs(ctx.agent)})
    if method == "prompts/list":
        return ok({"prompts": [{"name": p["name"], "title": p["title"], "description": p["description"], "arguments": []} for p in PROMPTS]})
    if method == "prompts/get":
        p = next((x for x in PROMPTS if x["name"] == params.get("name")), None)
        if not p:
            return err(-32602, "Unknown prompt")
        return ok({"description": p["description"], "messages": [{"role": "user", "content": {"type": "text", "text": p["text"]}}]})
    if method == "resources/list":
        return ok({"resources": []})
    if method == "resources/templates/list":
        return ok({"resourceTemplates": []})
    if method == "logging/setLevel":
        return ok({})
    if method == "completion/complete":
        return ok({"completion": {"values": [], "hasMore": False}})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        t = TOOL_MAP.get(name)
        if not t or (t.get("write") and ctx.agent.get("access") != "write"):
            return err(-32602, f"Unknown tool: {name}")
        if not isinstance(args, dict):
            return err(-32602, "arguments must be an object")
        missing = [k for k in t["input"].get("required", []) if args.get(k) in (None, "")]
        t0 = time.time()
        try:
            if missing:
                raise ToolError(f"Missing: {', '.join(missing)}")
            result = await t["fn"](ctx, args)
            text = json.dumps(result, ensure_ascii=False, default=str, separators=(",", ":"))
            if len(text) > MAX_TEXT:
                text = text[:MAX_TEXT] + ' …(cut short: ask for fewer rows, a smaller page_size or specific fields)'
            await _log(ctx, "tools/call", name, args, True, None, int((time.time() - t0) * 1000))
            return ok({"content": [{"type": "text", "text": text}], "isError": False})
        except (ToolError, HTTPException) as ex:
            text = str(ex) if isinstance(ex, ToolError) else str(ex.detail)
            await _log(ctx, "tools/call", name, args, False, text, int((time.time() - t0) * 1000))
            return ok({"content": [{"type": "text", "text": text}], "isError": True})
        except Exception as ex:  # a fault in the server: tell the agent plainly, keep the details in the server log
            logger.exception("MCP tool %s failed", name)
            await _log(ctx, "tools/call", name, args, False, f"server error: {type(ex).__name__}", int((time.time() - t0) * 1000))
            return ok({"content": [{"type": "text", "text": "Something went wrong on the server with this request. Try different arguments, or tell the person."}],
                       "isError": True})
    return err(-32601, f"Method not found: {method}")


@router.post("/mcp")
async def mcp(request: Request):
    """Model Context Protocol endpoint for AI agents (Streamable HTTP, JSON-RPC 2.0)."""
    from app.api.staff.ai_agents import status_of
    REQ_BRANCH.set(None)
    key = _key_from(request)
    agent = await db.ai_agents.find_one({"key_hash": hash_key(key)}, {"_id": 0}) if key.startswith(KEY_PREFIX) else None
    if not agent:
        return _rpc_error(None, -32001, "Missing or wrong AI agent key. Make one in the staff app: Team & admin -> AI agents & MCP.", 401,
                          {"WWW-Authenticate": 'Bearer realm="sellandiamman-estates"'})
    if not agent_is_live(agent):
        return _rpc_error(None, -32001, f"This AI agent is {status_of(agent)}. An administrator can switch it back on in AI agents & MCP.", 403)
    user = await agent_identity(agent)
    if not user:
        return _rpc_error(None, -32001, "The staff login this agent works as is switched off.", 403)
    try:
        body = await request.json()
    except Exception:
        return _rpc_error(None, -32700, "Parse error: send JSON-RPC 2.0", 400)
    if not _rate_ok(agent["id"]):
        mid = body.get("id") if isinstance(body, dict) else None
        return _rpc_error(mid, -32000, f"Too many calls: this agent may make {CALLS_PER_MINUTE} a minute. Wait a moment and try again.", 429)
    ctx = Ctx(request, agent, user)
    company = (await get_settings()).get("name") or APP_NAME
    await db.ai_agents.update_one({"id": agent["id"]}, {"$set": {"last_used_at": now_iso(), "last_ip": client_ip(request)}, "$inc": {"calls_total": 1}})
    if isinstance(body, list):
        if not body:
            return _rpc_error(None, -32600, "Empty batch", 400)
        out = [r for r in [await _handle(ctx, m, company) for m in body] if r is not None]
        return JSONResponse(out) if out else Response(status_code=202)
    res = await _handle(ctx, body, company)
    return JSONResponse(res) if res is not None else Response(status_code=202)


@router.get("/mcp")
async def mcp_get():
    """This server answers each POST directly and doesn't keep a stream open."""
    return Response(status_code=405, headers={"Allow": "POST"})


@router.delete("/mcp")
async def mcp_delete():
    return Response(status_code=405, headers={"Allow": "POST"})
