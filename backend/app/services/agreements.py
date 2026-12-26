"""Agreements: filling in from a record, files, filing the final copy."""
import asyncio
import re

from fastapi import HTTPException

from app.core.access import can, reach
from app.core.clock import now_iso, today_str
from app.core.config import UPLOAD_DIR
from app.core.db import db
from app.core.ids import new_id
from app.core.settings import get_settings
from app.documents.agreements import to_docx, to_pdf
from app.domain.agreements import ENTITY, months_between, property_text, render_blocks, stamp_line

WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MODULE = {"lease": "leases", "deal": "deals", "property": "properties", "owner": "owners", "investor": "investors", "investment": "investors"}


async def record_for(entity_type, entity_id, user):
    """The record an agreement is about, if this member of staff may open it."""
    coll = ENTITY.get(entity_type)
    if not coll:
        raise HTTPException(422, "Choose a record")
    rec = await db[coll].find_one({"id": entity_id, **reach(user, MODULE[entity_type])}, {"_id": 0}) if can(user, MODULE[entity_type], "r") else None
    if not rec:
        raise HTTPException(404, "Record not found")
    return rec


async def owner_party(prefix, owner):
    if not owner:
        return {}
    c = await db.customers.find_one({"id": owner.get("customer_id")}, {"_id": 0, "address": 1}) if owner.get("customer_id") else None
    return {f"{prefix}_name": owner.get("name"), f"{prefix}_address": owner.get("address") or (c or {}).get("address")}


async def prefill(template, entity_type, entity_id, user):
    s = await get_settings()
    director = await db.users.find_one({"role": "director", "active": True}, {"_id": 0, "name": 1})
    out = {"execution_date": today_str(), "execution_place": "Erode",
           "company_signatory": s.get("agreement_signatory") or (director or {}).get("name") or "",
           "company_signatory_designation": s.get("agreement_signatory_designation") or "Director"}
    branch = None
    if not entity_type or not entity_id:
        return out, branch
    rec = await record_for(entity_type, entity_id, user)
    prop = None
    if entity_type == "property":
        prop = rec
    elif rec.get("property_id"):
        prop = await db.properties.find_one({"id": rec["property_id"]}, {"_id": 0})
    if prop:
        branch = prop.get("branch_id")
        out.update({"property_address": prop.get("internal_address") or f"{prop.get('locality')}, {prop.get('city')} {prop.get('pincode') or ''}".strip(),
                    "property_description": property_text(prop), "survey_no": prop.get("survey_no"),
                    "execution_place": prop.get("city") or out["execution_place"],
                    "mgmt_fee_pct": prop.get("mgmt_fee_pct") or None, "expected_price": prop.get("price"),
                    "power": prop.get("power_supply")})
        owner = await db.owners.find_one({"id": prop.get("owner_id")}, {"_id": 0}) if prop.get("owner_id") else None
        key = "lessor" if template in ("rental_residential", "lease_commercial", "leave_licence") else (
            "seller" if template in ("sale_agreement", "token_receipt") else "owner")
        out.update(await owner_party(key, owner))
    if entity_type == "owner":
        out.update(await owner_party("owner", rec))
    if entity_type == "lease":
        c = await db.customers.find_one({"id": rec.get("customer_id")}, {"_id": 0, "address": 1}) if rec.get("customer_id") else None
        out.update({"lessee_name": rec["tenant_name"], "lessee_address": (c or {}).get("address"), "rent": rec["rent"],
                    "deposit": rec.get("deposit"), "start_date": rec["start_date"], "term_months": months_between(rec["start_date"], rec["end_date"]),
                    "due_day": rec.get("due_day"), "escalation_pct": rec.get("escalation_pct"),
                    "escalation_every_months": rec.get("escalation_every_months")})
    if entity_type == "deal":
        out.update({"buyer_name": rec.get("buyer_name"), "price": rec.get("agreed_value"),
                    "lessee_name": rec.get("buyer_name"), "rent": rec.get("agreed_value") if rec.get("deal_type") != "sale" else None})
    if entity_type in ("investment", "investor"):
        inv = rec if entity_type == "investor" else await db.investors.find_one({"id": rec["investor_id"]}, {"_id": 0})
        c = await db.customers.find_one({"id": inv.get("customer_id")}, {"_id": 0, "address": 1}) if inv and inv.get("customer_id") else None
        out.update({"investor_name": inv and inv["name"], "investor_address": (c or {}).get("address"),
                    "investor_id": inv and inv.get("pan_last4")})
        if entity_type == "investment":
            p = await db.inv_projects.find_one({"id": rec["project_id"]}, {"_id": 0})
            branch = p and p.get("branch_id")
            out.update({"project_name": p and p["name"], "project_location": p and ", ".join(x for x in (p.get("locality"), p.get("city")) if x),
                        "project_description": p and (p.get("description") or "")[:300], "amount": rec["amount"],
                        "investment_date": rec["date"], "reference": rec.get("reference"),
                        "horizon_months": p and p.get("horizon_months")})
    return {k: v for k, v in out.items() if v not in (None, "")}, branch


# ---------------- Files ----------------
async def render_agreement(a):
    """The text of an agreement. A final one never changes: it is kept word for word as it was finalised."""
    if a.get("final_blocks"):
        return a["final_blocks"]
    return render_blocks(a["template"], a.get("data") or {}, await get_settings(), a.get("clauses"), a.get("extra_clauses"))[0]


async def _filed(a):
    """The PDF stored when the agreement was finalised."""
    d = await db.documents.find_one({"id": a.get("final_document_id")}, {"_id": 0, "stored_name": 1}) if a.get("final_document_id") else None
    path = d and UPLOAD_DIR / d["stored_name"]
    return await asyncio.to_thread(path.read_bytes) if path and path.exists() else None


async def agreement_file(a, kind):
    if kind == "pdf" and a["status"] != "draft":
        stored = await _filed(a)
        if stored:
            return stored, "application/pdf"
    make = to_pdf if kind == "pdf" else to_docx
    args = [await render_agreement(a), a["template"], *([a["title"]] if kind == "pdf" else []), a.get("paper") or "legal", a.get("stamp_top_mm") or 0, stamp_line(a)]
    return await asyncio.to_thread(make, *args), "application/pdf" if kind == "pdf" else WORD


def file_name(a, ext):
    """The name of the download. Only plain letters: a title in Tamil cannot travel in the header, then the number stands alone."""
    return re.sub(r"[^A-Za-z0-9_.]+", "-", f"{a['code']}-{a['title']}")[:90].strip("-") + f".{ext}"


async def places_for(a):
    """Where copies of this agreement belong, and which customer sees each one when it is shared: [(type, id, viewer)]."""
    et, eid = a.get("entity_type"), a.get("entity_id")
    if not et or not eid:
        return []
    if et in ("lease", "deal"):
        rec = await db[ENTITY[et]].find_one({"id": eid}, {"_id": 0, "property_id": 1}) or {}
        out = [(et, eid, "tenant" if et == "lease" else "buyer")]
        return out + ([("property", rec["property_id"], "owner")] if rec.get("property_id") else [])
    if et == "investment":
        rec = await db.investments.find_one({"id": eid}, {"_id": 0, "investor_id": 1}) or {}
        return [("investor", rec["investor_id"], "investor")] if rec.get("investor_id") else []
    return [(et, eid, "investor" if et == "investor" else "owner")]


async def file_copies(a, saved, doc_type, user, share_with=None):
    """Files a copy with the agreement and with every record it belongs to. A signed copy takes the place of the
    unsigned one, and is seen by the same customers unless said otherwise. Returns the agreement's own document."""
    base = {**saved, "doc_type": doc_type, "expiry_date": None, "notes": a["code"], "agreement_id": a["id"], "is_latest": True, "public_approved": False,
            "uploaded_by": user["id"], "uploaded_by_name": user["name"], "created_at": now_iso()}
    main = None
    for et, eid, viewer in [("agreement", a["id"], None), *await places_for(a)]:
        mine = {"entity_type": et, "entity_id": eid, "notes": a["code"], "is_latest": True}
        old = await db.documents.find_one(mine, {"_id": 0})
        shared = {f"share_with_{who}": viewer == who and (who in share_with if share_with is not None else bool((old or {}).get(f"share_with_{who}")))
                  for who in ("owner", "tenant", "buyer", "investor")}
        d = {**base, "id": new_id(), "entity_type": et, "entity_id": eid, "version": (old or {}).get("version", 0) + 1, "previous_id": old and old["id"], **shared}
        if old:
            await db.documents.update_many(mine, {"$set": {"is_latest": False}})
        await db.documents.insert_one(dict(d))
        main = main or d
    return main


async def store_pdf(a, data):
    stored = new_id()
    await asyncio.to_thread((UPLOAD_DIR / stored).write_bytes, data)
    return {"stored_name": stored, "size": len(data), "content_type": "application/pdf", "original_name": file_name(a, "pdf")}
