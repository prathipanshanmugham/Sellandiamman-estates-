"""Customers."""
import csv
import io
import json
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.core.access import can, check_branch, home_branch, is_scoped, require, scope
from app.core.audit import audit
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.text import normalize_phone
from app.services.customers import (
    CUSTOMER_LIST_FIELDS,
    LANGS,
    TYPES,
    clean_tags,
    customer_filter,
    get_customer_or_404,
    timeline,
    upsert_customer,
)
from app.services.leads import anonymise_lead_record
from app.services.logins import create_customer_login, customer_logins, login_types
from app.services.places import head_office_id

router = APIRouter()


class CustomerIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str
    alt_phone: Optional[str] = None
    email: Optional[str] = Field(None, max_length=120)
    kind: str = Field("individual", pattern=r"^(individual|business)$")
    organization: Optional[str] = Field(None, max_length=120)
    types: List[str] = []
    tags: List[str] = []
    city: Optional[str] = Field(None, max_length=60)
    locality: Optional[str] = Field(None, max_length=80)
    address: Optional[str] = Field(None, max_length=400)
    language: str = "english"
    preferred_contact: str = Field("phone", pattern=r"^(phone|whatsapp|email)$")
    source: str = "direct"
    gstin: Optional[str] = Field(None, max_length=15)
    notes: Optional[str] = Field(None, max_length=3000)
    marketing_consent: bool = False
    rm_id: Optional[str] = None
    branch_id: Optional[str] = None
    force: bool = False


@router.get("/customers")
async def list_customers(q: Optional[str] = None, type: Optional[str] = None, tag: Optional[str] = None,
                        city: Optional[str] = None, consent: Optional[str] = None, kyc: Optional[str] = None,
                        inactive_days: Optional[int] = None, sort: str = "recent", page: int = 1, limit: int = 50,
                        user=Depends(require("customers", "r"))):
    f = customer_filter(user, q, type, tag, city, consent, kyc, inactive_days)
    order = {"recent": [("created_at", -1)], "name": [("name", 1)], "activity": [("last_activity_at", -1)]}.get(sort, [("created_at", -1)])
    limit, page = max(1, min(limit, 200)), max(1, page)
    total = await db.customers.count_documents(f)
    items = await db.customers.find(f, CUSTOMER_LIST_FIELDS).sort(order).skip((page - 1) * limit).limit(limit).to_list(limit)
    tags = sorted({t for c in await db.customers.find({"deleted": {"$ne": True}, **scope(user, "customers")}, {"_id": 0, "tags": 1}).to_list(20000) for t in c.get("tags") or []})
    counts = {t: await db.customers.count_documents({**customer_filter(user), "types": t}) for t in TYPES}
    return {"items": items, "total": total, "page": page, "limit": limit, "tags": tags, "type_counts": counts}


@router.post("/customers")
async def new_customer(body: CustomerIn, user=Depends(require("customers", "w"))):
    phone = normalize_phone(body.phone)
    dup = await db.customers.find_one({"$or": [{"phone": phone}, {"alt_phone": phone}], "merged_into": None,
                                       "deleted": {"$ne": True}}, {"_id": 0, "code": 1, "name": 1})
    if dup and not body.force:
        raise HTTPException(409, f"{dup['name']} ({dup['code']}) already has this mobile number")
    if body.branch_id:
        check_branch(user, body.branch_id)
    if body.language not in LANGS:
        raise HTTPException(422, "Unknown language")
    alt = normalize_phone(body.alt_phone) if body.alt_phone else None
    consent = {"marketing": body.marketing_consent, "whatsapp": body.marketing_consent, "recorded_at": now_iso(), "method": "staff"}
    c = {"id": new_id(), "code": await next_code("customer", "SE-C-", 5), "name": body.name.strip(),
         # a forced second record keeps the shared number as its alternate, so look-ups by mobile still find the first
         "phone": None if dup else phone, "alt_phone": phone if dup else alt,
         "email": (body.email or "").strip().lower() or None, "kind": body.kind, "organization": body.organization,
         "types": [t for t in body.types if t in TYPES], "tags": clean_tags(body.tags), "city": body.city,
         "locality": body.locality, "address": body.address, "language": body.language,
         "preferred_contact": body.preferred_contact, "source": body.source, "gstin": body.gstin, "notes": body.notes,
         "branch_id": body.branch_id or home_branch(user) or await head_office_id(),
         "rm_id": user["id"] if is_scoped(user, "customers") else body.rm_id, "consent": consent,
         "consent_history": [{"at": consent["recorded_at"], "marketing": body.marketing_consent,
                              "whatsapp": body.marketing_consent, "by": user["name"], "method": "staff"}],
         "kyc": {"status": "not_started"}, "pan_last4": None, "created_at": now_iso(), "updated_at": now_iso(),
         "last_activity_at": now_iso(), "merged_into": None, "anonymised": False, "deleted": False, "created_by": user["id"]}
    await db.customers.insert_one(dict(c))
    await audit(user, "customer_created", "customers", c["id"])
    return c


@router.get("/customers/duplicates")
async def duplicates(user=Depends(require("customers", "w"))):
    rows = await db.customers.find({"deleted": {"$ne": True}, "merged_into": None, "anonymised": {"$ne": True},
                                    **scope(user, "customers")}, {"_id": 0, "id": 1, "code": 1, "name": 1, "phone": 1,
                                                                    "alt_phone": 1, "email": 1, "city": 1, "types": 1}).to_list(20000)
    pairs, seen = [], set()

    def key_name(c):
        return re.sub(r"[^a-z]", "", (c.get("name") or "").lower())
    by = {}
    for c in rows:
        for k in filter(None, [c.get("email") and f"e:{c['email']}", c.get("alt_phone") and f"p:{c['alt_phone']}",
                               c.get("phone") and f"p:{c['phone']}", len(key_name(c)) > 5 and f"n:{key_name(c)}:{(c.get('city') or '').lower()}"]):
            by.setdefault(k, []).append(c)
    for k, group in by.items():
        if len(group) < 2:
            continue
        for i in range(len(group) - 1):
            a, b = group[i], group[i + 1]
            pk = tuple(sorted([a["id"], b["id"]]))
            if pk in seen:
                continue
            seen.add(pk)
            pairs.append({"a": a, "b": b, "reason": {"e": "Same email", "p": "Same mobile number", "n": "Same name and town"}[k[0]]})
    return pairs


@router.get("/customers/export.csv")
async def export_csv(q: Optional[str] = None, type: Optional[str] = None, tag: Optional[str] = None,
                     city: Optional[str] = None, consent: Optional[str] = None, kyc: Optional[str] = None,
                     user=Depends(require("customers", "e"))):
    rows = await db.customers.find(customer_filter(user, q, type, tag, city, consent, kyc), CUSTOMER_LIST_FIELDS).to_list(50000)
    cols = ["code", "name", "phone", "email", "kind", "organization", "types", "tags", "city", "locality", "language",
            "preferred_contact", "marketing_consent", "whatsapp_consent", "kyc_status", "source", "created_at", "last_activity_at"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for c in rows:
        w.writerow([c.get("code"), c.get("name"), c.get("phone"), c.get("email"), c.get("kind"), c.get("organization"),
                    "|".join(c.get("types") or []), "|".join(c.get("tags") or []), c.get("city"), c.get("locality"),
                    c.get("language"), c.get("preferred_contact"), (c.get("consent") or {}).get("marketing"),
                    (c.get("consent") or {}).get("whatsapp"), (c.get("kyc") or {}).get("status"), c.get("source"),
                    c.get("created_at"), c.get("last_activity_at")])
    await audit(user, "export", "customers", None, {"rows": len(rows), "consent": consent})
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=customers.csv"})


@router.post("/customers/import")
async def import_csv(file: UploadFile = File(...), user=Depends(require("customers", "e"))):
    if not can(user, "customers", "w"):
        raise HTTPException(403, "You do not have permission for this action")
    raw = (await file.read())[:3_000_000].decode("utf-8-sig", errors="ignore")
    created, updated, errors = 0, 0, []
    for i, row in enumerate(csv.DictReader(io.StringIO(raw)), start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        try:
            if not row.get("name") or not (row.get("phone") or row.get("email")):
                raise ValueError("name and phone (or email) are required")
            phone = normalize_phone(row["phone"]) if row.get("phone") else None
            existed = phone and await db.customers.find_one({"phone": phone, "merged_into": None})
            types = [t.strip() for t in re.split(r"[|,;]", row.get("types") or row.get("type") or "") if t.strip() in TYPES]
            c = await upsert_customer({"name": row["name"], "phone": phone, "email": row.get("email"), "types": types,
                                       "city": row.get("city"), "locality": row.get("locality"), "source": "import",
                                       "marketing_consent": (row.get("marketing_consent") or "").lower() in ("yes", "true", "1", "y")}, user)
            if row.get("tags"):
                await db.customers.update_one({"id": c["id"]}, {"$addToSet": {"tags": {"$each": clean_tags(re.split(r"[|,;]", row["tags"]))}}})
            updated += bool(existed)
            created += not existed
        except (ValueError, HTTPException) as e:
            errors.append(f"Row {i}: {getattr(e, 'detail', str(e))}")
    await audit(user, "import", "customers", None, {"created": created, "updated": updated})
    return {"created": created, "updated": updated, "errors": errors[:50]}


@router.get("/customers/{cid}")
async def get_customer(cid: str, user=Depends(require("customers", "r"))):
    c = await get_customer_or_404(user, cid)
    c["timeline"] = await timeline(c)
    c["leads"] = await db.leads.find({"customer_id": cid}, {"_id": 0, "id": 1, "code": 1, "stage": 1, "interest": 1, "created_at": 1}).to_list(100)
    c["owner"] = await db.owners.find_one({"customer_id": cid}, {"_id": 0, "id": 1, "code": 1, "name": 1})
    c["investor"] = await db.investors.find_one({"customer_id": cid}, {"_id": 0, "id": 1, "code": 1})
    c["leases"] = await db.leases.find({"customer_id": cid}, {"_id": 0, "id": 1, "code": 1, "property_title": 1, "status": 1, "rent": 1}).to_list(50)
    c["bookings"] = await db.bookings.find({"customer_id": cid}, {"_id": 0, "id": 1, "code": 1, "property_title": 1, "check_in": 1, "nights": 1, "status": 1}).to_list(100)
    if c.get("rm_id"):
        rm = await db.users.find_one({"id": c["rm_id"]}, {"_id": 0, "name": 1})
        c["rm_name"] = rm and rm["name"]
    c["kyc_documents"] = await db.documents.count_documents({"entity_type": "customer", "entity_id": cid, "doc_type": "kyc", "is_latest": True})
    if can(user, "users", "r"):
        c["logins"] = await customer_logins(c)
    c["login_types"] = await login_types(c)
    c["tickets"] = await db.tickets.find({"customer_id": cid}, {"_id": 0, "id": 1, "code": 1, "title": 1, "status": 1,
                                                                "created_at": 1}).sort("created_at", -1).to_list(50)
    return c


@router.post("/customers/{cid}/logins")
async def new_customer_login(cid: str, body: dict, user=Depends(require("users", "w"))):
    if can(user, "customers", "r"):
        await get_customer_or_404(user, cid)
    return await create_customer_login(body.get("type") or "", cid, body.get("email"), user)


@router.patch("/customers/{cid}")
async def edit_customer(cid: str, body: dict, user=Depends(require("customers", "w"))):
    c = await get_customer_or_404(user, cid)
    if c.get("anonymised"):
        raise HTTPException(422, "This customer's personal data was removed on request")
    allowed = ["name", "email", "alt_phone", "kind", "organization", "types", "tags", "city", "locality", "address",
               "language", "preferred_contact", "gstin", "notes"]
    if not is_scoped(user, "customers"):
        allowed += ["rm_id", "branch_id"]
    upd = {k: body[k] for k in allowed if k in body}
    if "name" in upd and len(str(upd["name"]).strip()) < 2:
        raise HTTPException(422, "Name is required")
    if "types" in upd:
        upd["types"] = [t for t in upd["types"] or [] if t in TYPES]
    if "tags" in upd:
        upd["tags"] = clean_tags(upd["tags"])
    if upd.get("alt_phone"):
        upd["alt_phone"] = normalize_phone(upd["alt_phone"])
    if upd.get("email"):
        upd["email"] = upd["email"].strip().lower()
    if upd.get("branch_id"):
        check_branch(user, upd["branch_id"])
    if upd.get("language") and upd["language"] not in LANGS:
        raise HTTPException(422, "Unknown language")
    upd["updated_at"] = now_iso()
    await db.customers.update_one({"id": cid}, {"$set": upd})
    await audit(user, "customer_updated", "customers", cid, {k: v for k, v in upd.items() if k != "updated_at"})
    return {**c, **upd}


@router.post("/customers/{cid}/notes")
async def add_note(cid: str, body: dict, user=Depends(require("customers", "w"))):
    await get_customer_or_404(user, cid)
    text = str(body.get("text") or "").strip()
    if not text:
        raise HTTPException(422, "Write a note")
    await db.customers.update_one({"id": cid}, {"$push": {"notes_log": {"at": now_iso(), "by": user["name"], "text": text[:2000]}},
                                                "$set": {"last_activity_at": now_iso()}})
    return {"ok": True}


class ConsentIn(BaseModel):
    marketing: bool
    whatsapp: bool
    method: str = Field("phone call", max_length=60)


@router.patch("/customers/{cid}/consent")
async def set_consent(cid: str, body: ConsentIn, user=Depends(require("customers", "w"))):
    await get_customer_or_404(user, cid)
    rec = {"at": now_iso(), "marketing": body.marketing, "whatsapp": body.whatsapp, "by": user["name"], "method": body.method}
    await db.customers.update_one({"id": cid}, {"$set": {"consent": {"marketing": body.marketing, "whatsapp": body.whatsapp,
                                                                     "recorded_at": rec["at"], "method": body.method}},
                                                "$push": {"consent_history": rec}})
    await db.leads.update_many({"customer_id": cid}, {"$set": {"consent": {"marketing": body.marketing, "recorded_at": rec["at"]}}})
    await audit(user, "consent_changed", "customers", cid, rec)
    return {"ok": True}


class KycIn(BaseModel):
    status: str = Field(pattern=r"^(not_started|pending|verified|rejected)$")
    id_type: Optional[str] = Field(None, pattern=r"^(aadhaar|pan|passport|voter_id|driving_licence|gst|other)$")
    id_last4: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9]{4}$")
    note: Optional[str] = Field(None, max_length=300)


@router.patch("/customers/{cid}/kyc")
async def set_kyc(cid: str, body: KycIn, user=Depends(require("customers", "w"))):
    """Only the ID type and its last 4 characters are stored here; the document itself goes in KYC documents."""
    await get_customer_or_404(user, cid)
    if body.status == "verified" and not can(user, "customers", "a"):
        raise HTTPException(403, "A manager marks KYC as verified")
    kyc = {**body.model_dump(), "id_last4": (body.id_last4 or "").upper() or None, "by": user["name"], "at": now_iso()}
    await db.customers.update_one({"id": cid}, {"$set": {"kyc": kyc}})
    await audit(user, "kyc_updated", "customers", cid, {"status": body.status, "id_type": body.id_type})
    return kyc


@router.post("/customers/{cid}/merge")
async def merge(cid: str, body: dict, user=Depends(require("customers", "a"))):
    """Moves everything from this customer onto the one kept, then retires this record (kept for the audit trail)."""
    src = await get_customer_or_404(user, cid)
    dst = await get_customer_or_404(user, str(body.get("into_id") or ""))
    if src["id"] == dst["id"]:
        raise HTTPException(422, "Choose a different customer to keep")
    for coll in ("leads", "owners", "leases", "bookings", "investors", "invoices", "agreements"):
        await db[coll].update_many({"customer_id": src["id"]}, {"$set": {"customer_id": dst["id"]}})
    await db.documents.update_many({"entity_type": "customer", "entity_id": src["id"]}, {"$set": {"entity_id": dst["id"]}})
    upd = {"types": sorted(set((dst.get("types") or []) + (src.get("types") or []))),
           "tags": sorted(set((dst.get("tags") or []) + (src.get("tags") or []))), "updated_at": now_iso()}
    for k in ("email", "city", "locality", "address", "organization", "gstin"):
        if not dst.get(k) and src.get(k):
            upd[k] = src[k]
    if src.get("phone") and src["phone"] != dst.get("phone") and not dst.get("alt_phone"):
        upd["alt_phone"] = src["phone"]
    await db.customers.update_one({"id": dst["id"]}, {"$set": upd, "$push": {"notes_log": {"$each": (src.get("notes_log") or []) + [
        {"at": now_iso(), "by": user["name"], "text": f"Merged {src['code']} ({src['name']}) into this record"}]}}})
    await db.customers.update_one({"id": src["id"]}, {"$set": {"merged_into": dst["id"], "phone": None,
                                                               "merged_phone": src.get("phone"), "updated_at": now_iso()}})
    await audit(user, "customer_merged", "customers", dst["id"], {"from": src["code"], "into": dst["code"]})
    return {"ok": True, "kept": dst["id"]}


@router.get("/customers/{cid}/data.json")
async def data_access(cid: str, user=Depends(require("customers", "e"))):
    """Everything held about the person, for a data access request."""
    c = await get_customer(cid, user)
    c.pop("timeline", None)
    out = {"exported_at": now_iso(), "customer": c,
           "leads": await db.leads.find({"customer_id": cid}, {"_id": 0}).to_list(100),
           "leases": await db.leases.find({"customer_id": cid}, {"_id": 0, "schedule": 0}).to_list(100),
           "bookings": await db.bookings.find({"customer_id": cid}, {"_id": 0}).to_list(500),
           "documents": await db.documents.find({"entity_type": "customer", "entity_id": cid}, {"_id": 0, "stored_name": 0}).to_list(200)}
    await audit(user, "data_access_export", "customers", cid)
    return Response(json.dumps(out, default=str, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename={c['code']}-data.json"})


@router.post("/customers/{cid}/anonymise")
async def anonymise(cid: str, body: dict, user=Depends(require("customers", "a"))):
    """Erasure request: removes the person's identity and marketing data. Rent, booking and invoice records keep the
    name only while the law needs them (accounts are kept 8 years); that is listed in the response."""
    c = await get_customer_or_404(user, cid)
    if not body.get("confirm"):
        raise HTTPException(422, "Confirm that the customer asked for their data to be removed")
    kept = []
    if await db.leases.count_documents({"customer_id": cid, "status": "active"}):
        raise HTTPException(422, "This person has an active lease. End it first; lease records are kept for accounts.")
    if await db.leases.count_documents({"customer_id": cid}):
        kept.append("lease and rent records (accounting)")
    if await db.bookings.count_documents({"customer_id": cid, "settled": True}):
        kept.append("settled stays (accounting)")
    if await db.investors.count_documents({"customer_id": cid}):
        raise HTTPException(422, "Investors' records are kept while they hold investments")
    for ld in await db.leads.find({"customer_id": cid}, {"_id": 0}).to_list(100):
        await anonymise_lead_record(ld, user, body.get("reason"))
    await db.customers.update_one({"id": cid}, {"$set": {
        "name": "Anonymised customer", "phone": None, "alt_phone": None, "email": None, "organization": None, "address": None,
        "locality": None, "notes": None, "notes_log": [], "tags": [], "gstin": None, "anonymised": True, "anonymised_at": now_iso(),
        "consent": {"marketing": False, "whatsapp": False, "recorded_at": now_iso(), "method": "erasure request"},
        "consent_history": [], "kyc": {"status": "not_started"}, "updated_at": now_iso()}})
    await db.bookings.update_many({"customer_id": cid, "settled": {"$ne": True}}, {"$set": {"guest_name": "Anonymised guest", "guest_phone": None, "guest_email": None}})
    await audit(user, "customer_anonymised", "customers", cid, {"code": c["code"], "reason": body.get("reason"), "kept": kept})
    return {"ok": True, "kept": kept}
