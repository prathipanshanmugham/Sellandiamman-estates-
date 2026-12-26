"""The tools an AI agent gets. Each one runs as an ordinary request inside this server."""
import asyncio
import csv
import io
import json
import re

import httpx
from fastapi import Request
from fastapi.routing import APIRoute

from app.ai.answers import MAX_TEXT, ToolError
from app.ai.catalogue import CODE_FIELDS, RECORD_TYPES, SEARCHABLE, UUID_RE
from app.api.staff.reports import REPORTS, may_download
from app.core.access import can
from app.core.agents import AGENT_WRITE, agent_blocked, make_agent_token
from app.core.clock import ist_day, today_ist
from app.core.db import db
from app.core.roles import PERMS, PORTAL_ROLES, ROLES
from app.core.security import client_ip
from app.core.settings import get_settings
from app.core.text import FOR_EXCEL, WRITTEN

APP_NAME = "Sellandiamman Estates"


class Ctx:
    def __init__(self, request: Request, agent: dict, user: dict):
        self.request, self.agent, self.user = request, agent, user
        self.write = agent.get("access") == "write"

    def can(self, module, action="r"):
        return can(self.user, module, action)

    async def api(self, method, path, params=None, body=None, raw=False, branch=None):
        """One request to this server's own API as the agent, with the person's permissions."""
        method = method.upper()
        if not path.startswith("/api/"):
            path = "/api/" + path.lstrip("/")
        why = agent_blocked(self.agent.get("access"), method, path.split("?")[0])
        if why:
            raise ToolError(why)
        headers = {"Authorization": f"Bearer {make_agent_token(self.agent)}", "X-Forwarded-For": client_ip(self.request),
                   "X-Forwarded-Host": self.request.headers.get("x-forwarded-host") or self.request.headers.get("host") or "",
                   "User-Agent": f"sae-ai-agent/{self.agent['id'][:8]}"}
        if branch:
            headers["X-Branch"] = str(branch)[:40]
        params = {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in (params or {}).items() if v not in (None, "")}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.request.app), base_url="http://sae.internal", timeout=120) as c:
            r = await c.request(method, path, params=params, json=body if method in AGENT_WRITE else None, headers=headers)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except Exception:
                detail = r.text[:300]
            if isinstance(detail, list):  # validation errors
                detail = "; ".join(f"{'.'.join(str(x) for x in d.get('loc', [])[1:])}: {d.get('msg')}" for d in detail[:6])
            raise ToolError(f"{r.status_code}: {detail or 'Request failed'}")
        if raw:
            return r
        ctype = r.headers.get("content-type", "")
        if "json" in ctype:
            return r.json()
        if ctype.startswith("text/") and "html" not in ctype:
            return {"content_type": ctype, "text": r.text[:MAX_TEXT]}
        return {"file": True, "content_type": ctype, "bytes": len(r.content),
                "note": "This address returns a file (PDF, Word, calendar). Open it in the app; its figures are also available from the matching list or report."}


def compact(doc):
    """Drops empty values so answers stay short."""
    if isinstance(doc, dict):
        return {k: compact(v) for k, v in doc.items() if v not in (None, "", [], {}) and not (k == "deleted" and v is False)}
    if isinstance(doc, list):
        return [compact(x) for x in doc]
    return doc


def schema(props=None, required=None):
    return {"type": "object", "properties": props or {}, "required": required or [], "additionalProperties": False}


TYPE_ARG = {"type": "string", "description": "Record type from list_record_types, e.g. leads, customers, properties, leases, service_requests, stay_bookings"}
BRANCH_ARG = {"type": "string", "description": "Branch id (from whoami) to narrow to one branch; leave out for every branch the person may see"}


def _rtype(ctx, key):
    rt = RECORD_TYPES.get(key or "")
    if not rt or not ctx.can(rt["module"]):
        raise ToolError(f"Unknown or not available record type '{key}'. Use list_record_types.")
    return rt


def _items(res):
    if isinstance(res, dict):
        for k in ("items", "rows", "units", "results"):
            if isinstance(res.get(k), list):
                return res[k], res.get("total")
        return [], None
    return (res if isinstance(res, list) else []), None


def _title(rt, it):
    for k in rt["title"] + ("name", "title"):
        if it.get(k):
            return it[k]
    return None


def _code(it):
    return next((it[k] for k in CODE_FIELDS if it.get(k)), None)


_ROUTES = {}


def _route(app, method, path):
    """The FastAPI route for METHOD /api/path/{id} (path written with {id})."""
    if not _ROUTES:
        for r in app.routes:
            if isinstance(r, APIRoute):
                norm = re.sub(r"\{[^}]+\}", "{id}", r.path)
                for m in r.methods:
                    _ROUTES[(m, norm)] = r
    return _ROUTES.get((method, path))


def _model_fields(route):
    """Fields of a route's JSON body, from its Pydantic model."""
    if not route or route.body_field is None:
        return None
    model = getattr(route.body_field, "type_", None)
    if not hasattr(model, "model_json_schema"):
        return [{"note": "Free-form JSON object; see the app's form for the fields."}]
    sch = model.model_json_schema()
    defs = sch.get("$defs", {})
    req = set(sch.get("required", []))

    def one(name, p, required):
        if "$ref" in p:
            p = defs.get(p["$ref"].split("/")[-1], {})
        opts = p.get("anyOf") or [p]
        typ, choices, inner, pattern = [], None, None, p.get("pattern")
        for o in opts:
            pattern = pattern or o.get("pattern")
            if "$ref" in o:
                o = defs.get(o["$ref"].split("/")[-1], {})
                typ.append("object")
                inner = o
                continue
            if o.get("enum"):
                choices = o["enum"]
            t = o.get("type")
            if t and t != "null":
                typ.append(t)
            if t == "array" and o.get("items"):
                it = o["items"]
                if "$ref" in it:
                    inner = defs.get(it["$ref"].split("/")[-1], {})
                elif it.get("enum"):
                    choices = it["enum"]
        m = re.fullmatch(r"\^\(([\w|]+)\)\$", pattern or "")
        if m and not choices:
            choices, pattern = m.group(1).split("|"), None
        d = {"key": name, "type": "/".join(dict.fromkeys(typ)) or "any", "required": required or None, "choices": choices,
             "format": WRITTEN.get(pattern, pattern), "default": p.get("default"), "about": p.get("description")}
        if inner and inner.get("properties"):
            ireq = set(inner.get("required", []))
            d["fields"] = [one(k, v, k in ireq) for k, v in inner["properties"].items()]
        return compact(d)
    return [one(k, v, k in req) for k, v in (sch.get("properties") or {}).items()]


def _query_params(route):
    """What the list can be asked for, with the page and its size, which all lists share as one part."""
    def names(part):
        return [p.name for p in part.query_params] + [n for x in part.dependencies for n in names(x)]
    return list(dict.fromkeys(names(route.dependant))) if route else []


async def t_whoami(ctx: Ctx, a):
    s = await get_settings()
    branches = await db.branches.find({}, {"_id": 0, "id": 1, "name": 1, "city": 1, "is_head_office": 1}).to_list(50)
    allowed = ctx.user.get("branch_ids") or []
    all_b = ctx.user["role"] in ("super_admin", "director") or not allowed
    team = await db.users.find({"active": True, "role": {"$nin": PORTAL_ROLES}}, {"_id": 0, "id": 1, "name": 1, "role": 1}).to_list(300)
    return compact({"agent": ctx.agent["name"], "job": ctx.agent.get("purpose") or None,
                    "access": "read & write (never deletes, never records money)" if ctx.write else "read only",
                    "works_as": {"name": ctx.user["name"], "role": ROLES.get(ctx.user["role"]), "email": ctx.user.get("email")},
                    "branches": [b for b in branches if all_b or b["id"] in allowed],
                    "can_open": sorted(m for m, p in PERMS.get(ctx.user["role"], {}).items() if "r" in p and m not in ("ai", "vault", "users", "settings")),
                    "team": [{"id": u["id"], "name": u["name"], "role": ROLES.get(u["role"])} for u in team],
                    "company": s.get("name") or APP_NAME, "today": today_ist().isoformat(), "timezone": "Asia/Kolkata (IST)",
                    "currency": "INR (₹); lakh (L) = 1,00,000 and crore (Cr) = 1,00,00,000"})


async def _try(ctx, path, params=None):
    try:
        return await ctx.api("GET", path, params)
    except ToolError as ex:
        return {"not_available": str(ex)}


async def t_overview(ctx: Ctx, a):
    out = {"to_do": await _try(ctx, "/api/today")}
    if ctx.can("dashboard"):
        out["dashboard"] = await _try(ctx, "/api/dashboard")
    if ctx.can("ceo"):
        ceo = await _try(ctx, "/api/ceo/dashboard")
        if isinstance(ceo, dict) and "not_available" not in ceo:
            ceo = {k: ceo.get(k) for k in ("score", "health", "alerts", "kpis", "totals", "range") if ceo.get(k) is not None} or ceo
        out["ceo_view"] = ceo
    pend, waiting = _items(await _try(ctx, "/api/approvals", {"status": "pending", "limit": 15}))
    out["approvals_waiting"] = {"count": waiting or len(pend), "items": [compact({k: x.get(k) for k in ("kind", "summary", "requested_by_name", "created_at")}) for x in pend],
                                "note": "AI agents can't decide approvals; a person decides them in the app."}
    if ctx.can("tasks"):
        mine, _ = _items(await _try(ctx, "/api/tasks", {"mine": True, "limit": 20}))
        out["my_open_tasks"] = [compact({k: t.get(k) for k in ("id", "title", "due_date", "priority", "status")}) for t in mine]
    if ctx.can("maintenance"):
        out["service_requests"] = await _try(ctx, "/api/tickets/stats")
    notes, _ = _items(await _try(ctx, "/api/notifications", {"unread": True, "limit": 15}))
    out["unread_notifications"] = [compact({k: n.get(k) for k in ("title", "body", "created_at")}) for n in notes]
    return compact(out)


async def t_list_types(ctx: Ctx, a):
    groups = {}
    for k, rt in RECORD_TYPES.items():
        if not ctx.can(rt["module"]):
            continue
        w = ctx.write and ctx.can(rt["module"], "w")
        writes = [x for x in (("add" if rt["create"] else None), ("change" if rt["update"] else None)) if x]
        acts = [n for n, (m, p, _) in rt["actions"].items() if agent_blocked(ctx.agent.get("access"), m, p.replace("{id}", "x")) is None] if w else []
        groups.setdefault(rt["group"], []).append(compact({"type": k, "label": rt["label"], "about": rt["about"],
                                                           "you_can": ["read"] + (writes if w else []) + acts}))
    order = ["Customers & sales", "Operations", "Work", "Money", "Website & marketing"]
    return {"groups": [{"group": g, "types": groups[g]} for g in order if g in groups],
            "tip": "describe_record_type gives the filters, fields and actions of a type."}


async def t_describe(ctx: Ctx, a):
    rt = _rtype(ctx, a.get("type"))
    app = ctx.request.app
    w = ctx.write and ctx.can(rt["module"], "w")
    lr = _route(app, "GET", rt["list"])
    out = {"type": a["type"], "label": rt["label"], "about": rt["about"],
           "list_filters": [q for q in _query_params(lr) if q not in ("page", "limit")],
           "search": "query looks in names, codes, phones and titles" if "q" in _query_params(lr) else "no text search on this list; filter on fields instead",
           "open_one": "get_record by id or code" + ("" if rt["get"] else " (looked up from the list)")}
    if w and rt["create"]:
        out["fields_to_add"] = _model_fields(_route(app, "POST", rt["create"]))
    if w and rt["update"]:
        out["fields_to_change"] = _model_fields(_route(app, rt["update"][0], rt["update"][1]))
    if w:
        acts = []
        for name, (m, p, about) in rt["actions"].items():
            if agent_blocked(ctx.agent.get("access"), m, p.replace("{id}", "x")):
                continue
            acts.append(compact({"action": name, "what": about, "fields": _model_fields(_route(app, m, p))}))
        out["actions"] = acts
    if rt["related"]:
        out["related_screens"] = {k: v for k, v in rt["related"].items()}
    out["notes"] = ("Refer to other records by id. Dates YYYY-MM-DD, date-times ISO in India time. Money in rupees as plain numbers. "
                    "Codes and totals are given by the system. Phone numbers as 10-digit Indian mobiles.")
    return compact(out)


async def t_search(ctx: Ctx, a):
    q = str(a.get("query") or "").strip()
    if len(q) < 2:
        raise ToolError("Search needs at least 2 characters")
    keys = [k for k in SEARCHABLE if ctx.can(RECORD_TYPES[k]["module"])]

    async def one(k):
        rt = RECORD_TYPES[k]
        try:
            res = await ctx.api("GET", rt["list"], {"q": q, "limit": 8})
        except ToolError:
            return k, []
        items, _ = _items(res)
        return k, [compact({"id": it.get("id"), "code": _code(it), "name": _title(rt, it),
                            "status": it.get("status") or it.get("stage"), "phone": it.get("phone")}) for it in items[:8]]
    found = await asyncio.gather(*(one(k) for k in keys))
    return {"query": q, "results": {k: v for k, v in found if v}, "searched": keys}


def _match(it, filters):
    for k, v in filters.items():
        have = it.get(k)
        if v == "__empty":
            if have not in (None, "", []):
                return False
            continue
        want = v if isinstance(v, list) else [v]
        want = [str(x).lower() for x in want]
        if isinstance(have, list):
            if not any(str(x).lower() in want for x in have):
                return False
        elif str(have).lower() not in want:
            return False
    return True


def _summarise(item):
    out = {}
    for k, v in item.items():
        if isinstance(v, list) and len(v) > 3 and v and isinstance(v[0], dict):
            out[k] = f"{len(v)} entries (get_record for detail)"
        elif k in ("photo", "images") and isinstance(v, list):
            out[k] = f"{len(v)} images"
        else:
            out[k] = v
    return out


MOST_ROWS = 3000  # read at most, when a filter or a sort has to be worked out here


def _plan(ctx, rt, a):
    """What the list can do by itself (its own filters, search and pages), and what is left to do here."""
    qp, params, rest = _query_params(_route(ctx.request.app, "GET", rt["list"])), {}, {}
    if a.get("query") and "q" in qp:
        params["q"] = a["query"]
    for k, v in (a.get("filters") or {}).items():
        if k in qp and not isinstance(v, list) and v != "__empty":
            params[k] = v
        else:
            rest[k] = v
    return qp, params, rest


async def _fetch(ctx, rt, a):
    """All rows that fit, page by page: (rows, how many there are in all)."""
    qp, params, rest = _plan(ctx, rt, a)
    rows, total = _items(await ctx.api("GET", rt["list"], {**params, **({"limit": 500} if "limit" in qp else {})}, branch=a.get("branch")))
    page = 1
    while total and "page" in qp and len(rows) < min(total, MOST_ROWS):
        page += 1
        more, _ = _items(await ctx.api("GET", rt["list"], {**params, "limit": 500, "page": page}, branch=a.get("branch")))
        if not more:
            break
        rows = rows + more
    if a.get("query") and "q" not in qp:
        ql = str(a["query"]).lower()
        rows = [it for it in rows if ql in json.dumps(it, ensure_ascii=False, default=str).lower()]
    if rest:
        rows = [it for it in rows if _match(it, rest)]
    return rows, total


async def t_list(ctx: Ctx, a):
    rt = _rtype(ctx, a.get("type"))
    size, page = max(1, min(100, int(a.get("page_size") or 20))), max(1, int(a.get("page") or 1))
    qp, params, rest = _plan(ctx, rt, a)
    dates, df, partial = a.get("from") or a.get("to"), None, None
    if "page" in qp and not rest and not dates and not a.get("sort") and (not a.get("query") or "q" in qp):
        chunk, total = _items(await ctx.api("GET", rt["list"], {**params, "limit": size, "page": page}, branch=a.get("branch")))  # the list does it all
    else:
        items, there = await _fetch(ctx, rt, a)
        partial = f"Looked through the first {MOST_ROWS} of {there} records; add a filter to be exact" if (there or 0) > MOST_ROWS else None
        if dates:
            df = a.get("date_field") or next((k for k in ("date", "due_date", "check_in", "scheduled_at", "issue_date", "start_date", "created_at")
                                              if items and k in items[0]), "created_at")
            lo, hi = a.get("from") or "", a.get("to") or "9999"
            items = [it for it in items if it.get(df) and lo <= ist_day(it[df]) <= hi]
        if a.get("sort"):
            key = a["sort"].lstrip("-")

            def sk(it):
                v = it.get(key)
                return (0, v, "") if isinstance(v, (int, float)) and not isinstance(v, bool) else (1, 0, str(v))
            have = sorted((it for it in items if it.get(key) not in (None, "")), key=sk, reverse=a["sort"].startswith("-"))
            items = have + [it for it in items if it.get(key) in (None, "")]
        chunk, total = items[(page - 1) * size: page * size], len(items)
    fields = a.get("fields")
    if fields:
        chunk = [{k: v for k, v in it.items() if k in fields or k in ("id", *CODE_FIELDS)} for it in chunk]
    else:
        chunk = [_summarise(it) for it in chunk]
    total = len(chunk) if total is None else total
    return {"type": a["type"], "total": total, "page": page, "page_size": size, "items": compact(chunk), "more": total > page * size or None, "date_field": df, "note": partial}


async def _find(ctx, rt, rid, typ):
    rid = str(rid).strip()
    if UUID_RE.match(rid) and rt["get"]:
        return rid, None
    items, _ = await _fetch(ctx, rt, {"query": rid})
    if not items and UUID_RE.match(rid):
        items, _ = await _fetch(ctx, rt, {})
    low = rid.lower()
    hit = next((x for x in items if x.get("id") == rid or str(_code(x) or "").lower() == low
                or any(str(x.get(k, "")).lower() == low for k in CODE_FIELDS)), None)
    if not hit and len(items) == 1:
        hit = items[0]
    if not hit:
        raise ToolError(f"No {typ} record with id or code '{rid}'")
    return hit["id"], hit


async def t_get(ctx: Ctx, a):
    rt = _rtype(ctx, a.get("type"))
    rid, hit = await _find(ctx, rt, a.get("id"), a["type"])
    doc = await ctx.api("GET", rt["get"].replace("{id}", rid)) if rt["get"] else hit
    out = {"record": compact(doc)}
    out["related_screens"] = None
    if a.get("include_history") and ctx.can("audit"):
        try:
            hist, _ = _items(await ctx.api("GET", "/api/audit", {"entity_id": rid, "limit": 40}))
            out["history"] = [compact({k: h.get(k) for k in ("at", "user_name", "action", "details")}) for h in hist]
        except ToolError as ex:
            out["history"] = str(ex)
    if rt["related"]:
        out["related_screens"] = {k: v.replace("{id}", rid) for k, v in rt["related"].items()}
    return compact(out)


def _need_write(ctx, rt, what):
    if not ctx.write:
        raise ToolError("This agent has read-only access.")
    if not ctx.can(rt["module"], "w"):
        raise ToolError(f"{ctx.user['name']} can't {what} {rt['label'].lower()}.")


async def t_create(ctx: Ctx, a):
    rt = _rtype(ctx, a.get("type"))
    _need_write(ctx, rt, "add")
    if not rt["create"]:
        raise ToolError(f"{rt['label']} can't be added through the AI tools.")
    doc = await ctx.api("POST", rt["create"], body=a.get("data") or {}, branch=a.get("branch"))
    if isinstance(doc, dict):
        return {"created": compact({k: doc.get(k) for k in ("id",) + CODE_FIELDS + ("status", "stage", "name", "title") if doc.get(k) is not None}),
                "record": compact(doc)}
    return {"created": doc}


async def t_update(ctx: Ctx, a):
    rt = _rtype(ctx, a.get("type"))
    _need_write(ctx, rt, "change")
    if not rt["update"]:
        raise ToolError(f"{rt['label']} can't be changed through the AI tools; describe_record_type lists its actions.")
    rid, _ = await _find(ctx, rt, a.get("id"), a["type"])
    doc = await ctx.api(rt["update"][0], rt["update"][1].replace("{id}", rid), body=a.get("changes") or {})
    return {"updated": True, "record": compact(doc) if isinstance(doc, dict) else doc}


async def t_action(ctx: Ctx, a):
    rt = _rtype(ctx, a.get("type"))
    _need_write(ctx, rt, "do that with")
    act = rt["actions"].get(a.get("action") or "")
    if not act:
        raise ToolError(f"Unknown action '{a.get('action')}' for {a['type']}. describe_record_type lists them.")
    rid, _ = await _find(ctx, rt, a.get("id"), a["type"])
    res = await ctx.api(act[0], act[1].replace("{id}", rid), body=a.get("data") or {})
    return {"done": a["action"], "result": compact(res) if isinstance(res, (dict, list)) else res}


def _report_list(ctx):
    return [{"report": k, "columns": v[3]} for k, v in REPORTS.items() if may_download(ctx.user, k)]


async def t_reports(ctx: Ctx, a):
    reps = _report_list(ctx)
    return {"reports": reps, "also": "The CEO view, owner statements, rent schedules and short-stay performance are screens: list_endpoints with "
                                     "'ceo', 'owner', 'lease' or 'short-stay'.",
            "none": None if reps else f"{ctx.user['name']} has no reports to export."}


async def t_run_report(ctx: Ctx, a):
    name = str(a.get("report") or "")
    if name not in {r["report"] for r in _report_list(ctx)}:
        raise ToolError(f"Unknown or not available report '{name}'. Use list_reports.")
    mx = max(1, min(1000, int(a.get("max_rows") or 200)))
    r = await ctx.api("GET", f"/api/reports/{name}.csv", {"frm": a.get("from"), "to": a.get("to")}, raw=True, branch=a.get("branch"))
    rows = list(csv.reader(io.StringIO(r.text.lstrip(FOR_EXCEL))))
    cols, data = (rows[0], rows[1:]) if rows else ([], [])
    return {"report": name, "columns": cols, "rows": data[:mx], "total_rows": len(data), "truncated": len(data) > mx or None,
            "dates": {"from": a.get("from") or "all", "to": a.get("to") or "today"}}


ENDPOINT_HIDE = re.compile(r"^/api/(public|seo|robots|sitemap|llms|portal|tenant|buyer|investor|my|auth|vault|ai|mcp|files|share|health|"
                           r"openapi|docs|users(?!/lite)|team/me|automations)(/|\.|$)")
FILE_PATH = re.compile(r"\.(pdf|docx|csv|ics|json)$")


def _endpoints(ctx: Ctx):
    out = []
    for r in ctx.request.app.routes:
        if not isinstance(r, APIRoute) or ENDPOINT_HIDE.search(r.path) or FILE_PATH.search(r.path):
            continue
        for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
            if m == "DELETE":
                continue
            ok = agent_blocked(ctx.agent.get("access"), m, re.sub(r"\{[^}]+\}", "x", r.path)) is None
            if m != "GET" and not ok:
                continue
            doc = (r.endpoint.__doc__ or "").strip().split("\n")[0]
            q = [p.name for p in r.dependant.query_params]
            out.append(compact({"method": m, "path": r.path, "what": doc or r.name.replace("_", " ").strip().capitalize(), "query": q or None,
                                "takes_body": m in AGENT_WRITE or None, "allowed": ok or None}))
    return out


async def t_endpoints(ctx: Ctx, a):
    f = str(a.get("filter") or "").lower()
    eps = [x for x in _endpoints(ctx) if not f or f in x["path"].lower() or f in x["what"].lower()]
    return {"endpoints": eps, "notes": "Paths with {braces} take an id. Lists of records are easier with the record tools. "
                                       "The person's role still decides what each one returns."}


async def t_call(ctx: Ctx, a):
    method = str(a.get("method") or "GET").upper()
    path = str(a.get("path") or "")
    bare = path.split("?")[0]
    if not path.startswith("/api/") or ".." in path or ENDPOINT_HIDE.search(bare):
        raise ToolError("Use a path from list_endpoints, starting with /api/")
    res = await ctx.api(method, path, a.get("query") or {}, a.get("body") if method != "GET" else None, branch=a.get("branch"))
    return compact(res) if isinstance(res, (dict, list)) else res


T_ARGS_LIST = {
    "type": TYPE_ARG,
    "query": {"type": "string", "description": "Text to look for (name, code, phone, title…)"},
    "filters": {"type": "object", "description": "Field = value, e.g. {\"stage\": \"new\"}, {\"status\": [\"open\", \"in_progress\"]}, {\"overdue\": true} "
                "or {\"next_follow_up\": \"__empty\"}. Filters from describe_record_type run on the server; other fields are matched on the results.",
                "additionalProperties": True},
    "from": {"type": "string", "description": "Start date YYYY-MM-DD (on date_field)"},
    "to": {"type": "string", "description": "End date YYYY-MM-DD"},
    "date_field": {"type": "string", "description": "Which date the range applies to (default: the record's main date, else created_at)"},
    "sort": {"type": "string", "description": "Field to sort by; '-' first for newest or largest first, e.g. -created_at, due_date, -arrears"},
    "page": {"type": "integer", "minimum": 1},
    "page_size": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Default 20"},
    "fields": {"type": "array", "items": {"type": "string"}, "description": "Only these fields (id and code always come)"},
    "branch": BRANCH_ARG,
}
TOOLS = [
    {"name": "whoami", "title": "Who am I working as", "fn": t_whoami, "input": schema(),
     "description": "The agent, the staff login it works as (role, branches, what it can open), the team (for assigning), today's date in India and the "
                    "currency conventions. Start here."},
    {"name": "overview", "title": "Today's position", "fn": t_overview, "input": schema(),
     "description": "The person's dashboard for today: enquiries, deals, rent and short-stay figures, the CEO view and alerts (if allowed), approvals "
                    "waiting, their open tasks, service requests and unread notifications."},
    {"name": "list_record_types", "title": "Record types", "fn": t_list_types, "input": schema(),
     "description": "Every kind of record this agent can open (leads, customers, properties, owners, deals, leases, tenant bills, service requests, "
                    "short-stay bookings, invoices, owner statements, investors…), grouped like the app's menu, with what it may do on each."},
    {"name": "describe_record_type", "title": "Fields of a record type", "fn": t_describe, "input": schema({"type": TYPE_ARG}, ["type"]),
     "description": "The list filters, the fields to add or change (key, type, required, choices) and the actions of one record type. Read this before "
                    "adding, changing or filtering records."},
    {"name": "search", "title": "Search everything", "fn": t_search,
     "input": schema({"query": {"type": "string", "description": "Name, code, phone, title…"}}, ["query"]),
     "description": "Searches leads, customers, properties, owners, investors, service requests, agreements and documents at once."},
    {"name": "list_records", "title": "List records", "fn": t_list, "input": schema(T_ARGS_LIST, ["type"]),
     "description": "Records of one type with text search, field filters, a date range, sorting and pages. Long lists inside a record show as a count; "
                    "use get_record for the full record."},
    {"name": "get_record", "title": "Open a record", "fn": t_get,
     "input": schema({"type": TYPE_ARG, "id": {"type": "string", "description": "Record id, or its code such as SE-LD-00010, SE-P-0022, SE-LS-0001, "
                                                                                  "TK-00004 or an invoice number"},
                      "include_history": {"type": "boolean", "description": "Also return who changed what and when (if the person may read the audit log)"}},
                     ["type", "id"]),
     "description": "One record in full (a lead with its activities, a lease with its rent schedule, a request with its conversation…) and related screens."},
    {"name": "create_record", "title": "Add a record", "fn": t_create, "write": True,
     "input": schema({"type": TYPE_ARG, "data": {"type": "object", "description": "Field values by key (see describe_record_type). Leave out codes and totals.",
                                                  "additionalProperties": True}, "branch": BRANCH_ARG}, ["type", "data"]),
     "description": "Adds a record (a lead, a customer, a service request, a work order, a task, a booking…) exactly as a person would in the app: "
                    "numbering, branch, matching and notifications happen as usual. Confirm with the person first."},
    {"name": "update_record", "title": "Change a record", "fn": t_update, "write": True,
     "input": schema({"type": TYPE_ARG, "id": {"type": "string", "description": "Record id or code"},
                      "changes": {"type": "object", "description": "Only the fields to change", "additionalProperties": True}}, ["type", "id", "changes"]),
     "description": "Changes some fields of a record, with the same checks as the app. Confirm with the person first."},
    {"name": "run_action", "title": "Act on a record", "fn": t_action, "write": True,
     "input": schema({"type": TYPE_ARG, "id": {"type": "string", "description": "Record id or code"},
                      "action": {"type": "string", "description": "Action from describe_record_type, e.g. log_activity, book_site_visit, reply, make_work_order, add_bill"},
                      "data": {"type": "object", "description": "Fields the action needs (see describe_record_type)", "additionalProperties": True}},
                     ["type", "id", "action"]),
     "description": "Does one thing on a record: log a call on a lead, book a site visit, reply to a service request, raise a work order, add a tenant bill, "
                    "check a guest in… Money, approvals and deletes stay with people."},
    {"name": "list_reports", "title": "Reports", "fn": t_reports, "input": schema(),
     "description": "The reports this person may export (leads, deals, invoices, ledger, leases, bookings, work orders, properties, owner statements, "
                    "site visits, expenses, customers, agreements)."},
    {"name": "run_report", "title": "Run a report", "fn": t_run_report,
     "input": schema({"report": {"type": "string", "description": "Report key from list_reports"}, "from": {"type": "string", "description": "YYYY-MM-DD"},
                      "to": {"type": "string", "description": "YYYY-MM-DD"}, "branch": BRANCH_ARG,
                      "max_rows": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "Default 200"}}, ["report"]),
     "description": "Runs a report for a date range and returns its columns and rows (the same as the spreadsheet download)."},
    {"name": "list_endpoints", "title": "Other screens", "fn": t_endpoints,
     "input": schema({"filter": {"type": "string", "description": "Word to narrow the list, e.g. ceo, owner, lease, short-stay, ledger, calendar, team"}}),
     "description": "The app's other screens as API addresses: CEO view, calendar, ledger balances, owner statements, short-stay calendar and performance, "
                    "lead matches, team chart, ticket options."},
    {"name": "call_api", "title": "Open a screen's data", "fn": t_call,
     "input": schema({"method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH"], "description": "GET to read"},
                      "path": {"type": "string", "description": "Path from list_endpoints with ids filled in, e.g. /api/ceo/dashboard or /api/owners/<id>/statement"},
                      "query": {"type": "object", "description": "Query parameters", "additionalProperties": True},
                      "body": {"type": "object", "description": "JSON body for POST, PUT or PATCH", "additionalProperties": True},
                      "branch": BRANCH_ARG}, ["path"]),
     "description": "Calls one address from list_endpoints as this person and returns its JSON. Read-only agents can only use GET (and the quote and "
                    "preview calculators)."},
]
TOOL_MAP = {t["name"]: t for t in TOOLS}


def tool_defs(agent):
    write = agent.get("access") == "write"
    out = []
    for t in TOOLS:
        if t.get("write") and not write:
            continue
        inp = t["input"]
        if t["name"] == "call_api" and not write:
            inp = json.loads(json.dumps(inp))
            inp["properties"]["method"]["enum"] = ["GET", "POST"]
            inp["properties"]["method"]["description"] = "GET to read; POST only for the calculators /api/short-stay/quote, /api/deals/commission-preview, /api/agreements/preview"
        out.append({"name": t["name"], "title": t["title"], "description": t["description"], "inputSchema": inp,
                    "annotations": {"title": t["title"], "readOnlyHint": not t.get("write") and t["name"] != "call_api",
                                    "destructiveHint": False, "idempotentHint": not t.get("write") and t["name"] != "call_api", "openWorldHint": False}})
    return out


PROMPTS = [
    {"name": "daily_brief", "title": "Daily brief",
     "description": "Today's position: what needs attention, approvals waiting, rent overdue, requests past target and the three things to do first.",
     "text": f"Give me today's brief for {APP_NAME}. Use overview first. Then list approvals waiting, leads with an overdue follow-up, rent in arrears, "
             "service requests past their reply or fix target, and short-stay arrivals and departures today and tomorrow (whatever this login can see). "
             "End with the three things I should do first today. Keep it short and give record codes."},
    {"name": "lead_followups", "title": "Lead follow-ups",
     "description": "Leads waiting for a first reply or with an overdue follow-up, oldest first, with a suggested next step.",
     "text": "Find leads that are still new or whose next follow-up has passed (list_records on leads with the overdue filter, then stage new). "
             "Sort oldest first and show code, name, phone, interest, source, owner and days waiting, with a one-line next step for each. "
             "For buyers and tenants, mention one or two matching listings if get_record's related screens show any."},
    {"name": "rent_collections", "title": "Rent collections list",
     "description": "Leases in arrears, tenant bills due and payments waiting for a check, as a calling list.",
     "text": "Make a rent collections list: leases with arrears (list_records on leases, sort -arrears), tenant bills due or overdue (tenant_bills), and "
             "payments tenants reported that are still waiting for a check (payment_notices). Group by tenant with amounts and days overdue, and "
             "suggest who to call first. Don't record any payment."},
    {"name": "service_desk", "title": "Service desk check",
     "description": "Open service requests past target, urgent ones without someone on them, and open work orders.",
     "text": "Review open service requests (list_records on service_requests, status active): which are past the reply or fix target, which urgent ones "
             "have nobody assigned, and which have been waiting on the customer. Add open work orders and their vendors. Rank by urgency with codes."},
    {"name": "short_stay_week", "title": "Short stays this week",
     "description": "Arrivals and departures for the next 7 days, bookings missing guest details, and clashes.",
     "text": "List short-stay arrivals and departures for the next 7 days (stay_bookings, check_in and check_out), bookings that still need guest details, "
             "and any clashes between platforms (list_endpoints 'short-stay' for the calendar). Note cleaning needed between stays."},
]


def instructions(agent, user, company):
    acc = ("read and write (it can add and change records and do things on them, but never deletes, decides approvals or records money)"
           if agent.get("access") == "write" else "read only")
    job = (agent.get("purpose") or "").strip()
    return (f"You are connected to the business system of {company}, a property services company in Tamil Nadu, India, with branches in Perundurai "
            f"(head office), Erode, Kadambur, Sathyamangalam and Namakkal: buying, selling, rentals and leases, managed properties for owners (rent "
            f"collection, tenant bills, repairs), short stays on Airbnb, Booking.com and others, and property co-investment. This connection is the AI "
            f"agent '{agent['name']}', working as {user['name']} ({ROLES.get(user['role'])}); that person's permissions, branches and record scope apply. "
            f"Access: {acc}.\n"
            "How to work: whoami and overview first. Find records with search, or list_record_types -> describe_record_type -> list_records / get_record. "
            "Other screens (CEO view, calendar, owner statements, short-stay calendar and performance, ledger balances) are in list_endpoints and "
            "call_api; spreadsheet reports in list_reports and run_report.\n"
            "Money is in Indian rupees (lakh and crore); dates are YYYY-MM-DD in India time. Rent received is owner money held in the owner-funds "
            "ledger, not company income. Every change is recorded in the audit log under the person's name with this agent's name. Approvals, "
            "payments and deletes are done by people in the app. Confirm with the person you are working for before adding or changing anything, "
            "and before sending anything to a customer."
            + (f"\nThis agent's job: {job}" if job else ""))
