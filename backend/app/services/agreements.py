"""Agreements: filling in from a record, files, filing the final copy."""
import re

from fastapi import HTTPException

from app.core.access import scope
from app.core.clock import now_iso, today_ist
from app.core.config import UPLOAD_DIR
from app.core.db import db
from app.core.ids import new_id
from app.core.settings import get_settings
from app.documents.agreements import to_docx, to_pdf
from app.domain.agreements import ENTITY, TEMPLATES, months_between, property_text, render_blocks, stamp_line


async def owner_party(prefix, owner):
    if not owner:
        return {}
    c = await db.customers.find_one({"id": owner.get("customer_id")}, {"_id": 0, "address": 1}) if owner.get("customer_id") else None
    return {f"{prefix}_name": owner.get("name"), f"{prefix}_address": owner.get("address") or (c or {}).get("address")}


async def prefill(template, entity_type, entity_id, user):
    s = await get_settings()
    director = await db.users.find_one({"role": "director", "active": True}, {"_id": 0, "name": 1})
    out = {"execution_date": today_ist().isoformat(), "execution_place": "Erode",
           "company_signatory": s.get("agreement_signatory") or (director or {}).get("name") or "",
           "company_signatory_designation": s.get("agreement_signatory_designation") or "Director"}
    branch = None
    if not entity_type or not entity_id:
        return out, branch
    coll = ENTITY.get(entity_type)
    if not coll:
        raise HTTPException(422, "Unknown record type")
    rec = await db[coll].find_one({"id": entity_id}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Record not found")
    if entity_type in ("lease", "deal", "property"):
        mod = {"lease": "leases", "deal": "deals", "property": "properties"}[entity_type]
        if not await db[coll].find_one({"id": entity_id, **scope(user, mod)}, {"_id": 0, "id": 1}):
            raise HTTPException(404, "Record not found")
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


async def render_agreement(a):
    company = await get_settings()
    blocks, ctx, d = render_blocks(a["template"], a.get("data") or {}, company, a.get("clauses"), a.get("extra_clauses"))
    return blocks


async def agreement_file(a, kind):
    blocks = await render_agreement(a)
    t = TEMPLATES[a["template"]]
    if kind == "pdf":
        return to_pdf(blocks, a["template"], a["title"], a.get("paper") or "legal", a.get("stamp_top_mm") or 0, stamp_line(a)), "application/pdf"
    return (to_docx(blocks, a["template"], a.get("paper") or "legal", a.get("stamp_top_mm") or 0, stamp_line(a)),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


def file_name(a, ext):
    return re.sub(r"[^\w.-]+", "-", f"{a['code']}-{a['title']}")[:90].strip("-") + f".{ext}"


async def store_copy(a, data, ctype, name, doc_type, user, share_owner=False, share_investor=False):
    import asyncio
    stored = new_id()
    await asyncio.to_thread((UPLOAD_DIR / stored).write_bytes, data)
    d = {"id": new_id(), "stored_name": stored, "size": len(data), "content_type": ctype, "original_name": name,
         "entity_type": "agreement", "entity_id": a["id"], "doc_type": doc_type, "expiry_date": None, "notes": a["code"],
         "version": 1, "is_latest": True, "previous_id": None, "public_approved": False, "share_with_owner": False,
         "share_with_investor": False, "uploaded_by": user["id"], "uploaded_by_name": user["name"], "created_at": now_iso()}
    await db.documents.insert_one(dict(d))
    # a copy on the linked record so it shows with the property / owner / investor files and in their portal
    if a.get("entity_type") in ("property", "owner", "investor") or a.get("entity_type") in ("lease", "deal", "investment"):
        et, eid = a["entity_type"], a["entity_id"]
        if et in ("lease", "deal"):
            rec = await db[ENTITY[et]].find_one({"id": eid}, {"_id": 0, "property_id": 1})
            et, eid = "property", (rec or {}).get("property_id")
        elif et == "investment":
            rec = await db.investments.find_one({"id": eid}, {"_id": 0, "investor_id": 1})
            et, eid = "investor", (rec or {}).get("investor_id")
        if eid:
            await db.documents.insert_one({**d, "id": new_id(), "entity_type": et, "entity_id": eid,
                                           "share_with_owner": share_owner and et in ("property", "owner"),
                                           "share_with_investor": share_investor and et == "investor"})
    # a rental or lease agreement also sits on the lease, where the tenant sees it in their portal when shared
    if a.get("entity_type") == "lease" and a.get("entity_id"):
        await db.documents.insert_one({**d, "id": new_id(), "entity_type": "lease", "entity_id": a["entity_id"],
                                       "share_with_owner": False, "share_with_investor": False,
                                       "share_with_tenant": bool(share_owner)})
    return d
