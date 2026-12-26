"""What an AI agent sends along with a call, brought into the form the tools expect. Models often write a number as text
or a whole object as JSON text; that is put right, and what cannot be is named, so the agent can correct itself."""
import json
import re

from app.ai.answers import ToolError
from app.core.db import db
from app.core.text import DATE, WRITTEN

SAY = {"object": 'an object, such as {"stage": "new"}', "array": 'a list, such as ["name", "phone"]', "integer": "a whole number", "number": "a number",
       "boolean": "true or false", "string": "text"}


def _parsed(v):
    try:
        return json.loads(v)
    except ValueError:
        return None


def _as(kind, v):
    """The value in the wanted form, or None when it cannot be."""
    if kind == "object":
        v = _parsed(v) if isinstance(v, str) else v
        return v if isinstance(v, dict) else None
    if kind == "array":
        if isinstance(v, str):
            whole = _parsed(v)
            v = whole if isinstance(whole, list) else [x.strip() for x in v.split(",") if x.strip()]
        return v if isinstance(v, list) else None
    if kind in ("integer", "number"):
        if isinstance(v, bool) or not re.fullmatch(r"-?\d{1,12}(\.\d+)?", str(v).strip()):
            return None
        return int(float(v)) if kind == "integer" else float(v)
    if kind == "boolean":
        return v if isinstance(v, bool) else {"true": True, "yes": True, "1": True, "false": False, "no": False, "0": False}.get(str(v).strip().lower())
    return str(v) if isinstance(v, (str, int, float)) and not isinstance(v, bool) else None


async def _branch(v):
    """A branch by its id, or by the name a person would use."""
    said, rows = v.strip().lower(), await db.branches.find({"active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1}).to_list(500)
    found = next((b["id"] for b in rows if said in (b["id"].lower(), b["name"].lower())), None)
    if not found:
        ours = ", ".join(f"{b['id']} ({b['name']})" for b in rows)
        raise ToolError(f"There is no branch '{v[:40]}'. The branches: {ours}")
    return found


async def tidy(schema, args):
    known, out = schema.get("properties") or {}, {}
    for k, v in args.items():
        if k not in known:
            raise ToolError(f"'{k}' is not known here. Known: {', '.join(known) or 'nothing, this tool takes no arguments'}")
        if v is None or v == "":
            continue
        new = _as(known[k]["type"], v)
        if new is None:
            raise ToolError(f"{k} must be {SAY[known[k]['type']]}")
        if known[k].get("enum") and new not in known[k]["enum"]:
            raise ToolError(f"{k} must be one of: {', '.join(known[k]['enum'])}")
        if k in ("from", "to") and not re.match(DATE, new):
            raise ToolError(f"{k} must be {WRITTEN[DATE]}")
        out[k] = await _branch(new) if k == "branch" else new
    missing = [k for k in schema.get("required") or [] if k not in out]
    if missing:
        raise ToolError(f"Missing: {', '.join(missing)}")
    return out
