"""Customers."""
import asyncio
import csv
import io
import itertools
import json
import re
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.core.access import can, home_branch, is_scoped, require, scope
from app.core.audit import audit
from app.core.clock import ist_day, now_iso, today_str
from app.core.db import db
from app.core.errors import AlreadyThere
from app.core.ids import next_code
from app.core.paging import Page, find_page, paging
from app.core.text import FOR_EXCEL, csv_cell, csv_rows, normalize_phone
from app.services import customers as C
from app.services.leads import anonymise_lead_record
from app.services.logins import (
    cancel_invitation,
    create_customer_login,
    customer_login_or_404,
    customer_logins,
    issue_link,
    login_types,
    may_manage_login,
    set_active,
)
from app.services.people import check_assignee, check_our_branch
from app.services.places import head_office_id

router = APIRouter()

Language = Literal["english", "tamil", "hindi", "malayalam", "telugu", "kannada", "other"]
Contact = Literal["phone", "whatsapp", "email"]


class CustomerPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    phone: Optional[str] = Field(None, max_length=20)
    alt_phone: Optional[str] = Field(None, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    kind: Optional[Literal["individual", "business"]] = None
    organization: Optional[str] = Field(None, max_length=120)
    types: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    city: Optional[str] = Field(None, max_length=60)
    locality: Optional[str] = Field(None, max_length=80)
    address: Optional[str] = Field(None, max_length=400)
    language: Optional[Language] = None
    preferred_contact: Optional[Contact] = None
    gstin: Optional[str] = Field(None, max_length=15)
    notes: Optional[str] = Field(None, max_length=3000)
    rm_id: Optional[str] = None
    branch_id: Optional[str] = None


class CustomerIn(CustomerPatch):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(max_length=20)
    source: str = Field("direct", max_length=40)
    marketing_consent: bool = False
    force: bool = False


@router.get("/customers")
async def list_customers(q: Optional[str] = None, type: Optional[str] = None, tag: Optional[str] = None,
                         city: Optional[str] = None, consent: Optional[str] = None, kyc: Optional[str] = None,
                         inactive_days: Optional[int] = Query(None, ge=1, le=36500), sort: str = "recent", page: Page = Depends(paging),
                         user=Depends(require("customers", "r"))):
    order = {"name": [("name", 1)], "activity": [("last_activity_at", -1)]}.get(sort, [("created_at", -1)])
    mine = C.customer_filter(user)
    out, tags, groups = await asyncio.gather(
        find_page("customers", C.customer_filter(user, q, type, tag, city, consent, kyc, inactive_days), page, C.CUSTOMER_LIST_FIELDS, order),
        db.customers.distinct("tags", mine),
        db.customers.aggregate([{"$match": mine}, {"$unwind": "$types"}, {"$group": {"_id": "$types", "n": {"$sum": 1}}}]).to_list(50))
    n = {g["_id"]: g["n"] for g in groups}
    return {**out, "tags": sorted(t for t in tags if t), "type_counts": {t: n.get(t, 0) for t in C.TYPES}}


@router.post("/customers")
async def new_customer(body: CustomerIn, user=Depends(require("customers", "w"))):
    phone = normalize_phone(body.phone)
    dup = await db.customers.find_one(C.by_phone(phone), {"_id": 0, "id": 1, "code": 1, "name": 1})
    if dup and not body.force:
        raise AlreadyThere(f"{dup['name']} ({dup['code']}) already has this mobile number", "customer", dup["id"])
    await check_our_branch(user, body.branch_id)
    await check_assignee(body.rm_id)
    alt = normalize_phone(body.alt_phone) if body.alt_phone else None
    c = C.new_customer({**body.model_dump(), "code": await next_code("customer", "SE-C-", 5), "consent_method": "staff",
                        # a forced second record keeps the shared number as its alternate, so look-ups by mobile still find the first
                        "phone": None if dup else phone, "alt_phone": phone if dup else alt,
                        "branch_id": body.branch_id or home_branch(user) or await head_office_id(),
                        "rm_id": user["id"] if is_scoped(user, "customers") else body.rm_id}, user)
    await db.customers.insert_one(dict(c))
    await audit(user, "customer_created", "customers", c["id"])
    return c


@router.get("/customers/duplicates")
async def duplicates(user=Depends(require("customers", "w"))):
    """Pairs that look like the same person: same mobile, same email, or same name unless the towns differ."""
    rows = await db.customers.find({**C.ALIVE, "anonymised": {"$ne": True}, **scope(user, "customers")}, {
        "_id": 0, "id": 1, "code": 1, "name": 1, "phone": 1, "alt_phone": 1, "email": 1, "city": 1, "types": 1}).to_list(50000)
    groups, town = {}, lambda c: (c.get("city") or "").strip().lower()
    for c in rows:
        name = re.sub(r"[^a-z\u0b80-\u0bff]", "", (c.get("name") or "").lower())
        keys = {("Same mobile number", p) for p in (c.get("phone"), c.get("alt_phone")) if p}
        if c.get("email"):
            keys.add(("Same email", c["email"]))
        if len(name) > 5:
            keys.add(("Same name", name))
        for k in keys:
            groups.setdefault(k, []).append(c)
    pairs, seen = [], set()
    for (reason, _), group in sorted(groups.items(), key=lambda g: g[0][0], reverse=True):
        for a, b in itertools.combinations(group[:20], 2):
            pair = frozenset((a["id"], b["id"]))
            elsewhere = reason == "Same name" and town(a) and town(b) and town(a) != town(b)
            if pair not in seen and not elsewhere:
                seen.add(pair)
                pairs.append({"a": a, "b": b, "reason": reason})
    return pairs[:300]


@router.get("/customers/export.csv")
async def export_csv(q: Optional[str] = None, type: Optional[str] = None, tag: Optional[str] = None, city: Optional[str] = None,
                     consent: Optional[str] = None, kyc: Optional[str] = None, inactive_days: Optional[int] = Query(None, ge=1, le=36500),
                     user=Depends(require("customers", "e"))):
    """The list as filtered on the screen."""
    cols = ["code", "name", "phone", "email", "kind", "organization", "types", "tags", "city", "locality", "language",
            "preferred_contact", "marketing_consent", "whatsapp_consent", "kyc_status", "source", "created_on", "last_activity_on"]
    buf, n = io.StringIO(newline=""), 0
    buf.write(FOR_EXCEL)
    w = csv.writer(buf)
    w.writerow(cols)
    async for c in db.customers.find(C.customer_filter(user, q, type, tag, city, consent, kyc, inactive_days), C.CUSTOMER_LIST_FIELDS).sort("created_at", -1):
        agreed = c.get("consent") or {}
        w.writerow([csv_cell(v) for v in (
            c.get("code"), c.get("name"), c.get("phone") and f" {c['phone']}", c.get("email"), c.get("kind"), c.get("organization"), "|".join(c.get("types") or []),
            "|".join(c.get("tags") or []), c.get("city"), c.get("locality"), c.get("language"), c.get("preferred_contact"), agreed.get("marketing"),
            agreed.get("whatsapp"), (c.get("kyc") or {}).get("status"), c.get("source"), ist_day(c.get("created_at")), ist_day(c.get("last_activity_at")))])
        n += 1
    await audit(user, "export", "customers", None, {"rows": n, "consent": consent})
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": "attachment; filename=customers.csv"})


# What a list may bring besides the name, the phone, the kind of customer and tags: {ours: other names of the column}
IMPORTED = {"email": (), "city": ("town",), "locality": (), "address": (), "organization": ("organisation", "company"), "notes": (), "language": (),
            "alt_phone": ("second_number",), "gstin": ()}


@router.post("/customers/import")
async def import_csv(file: UploadFile = File(...), user=Depends(require("customers", "e"))):
    if not can(user, "customers", "w"):
        raise HTTPException(403, "You do not have permission for this action")
    created, updated, errors = 0, 0, []
    for i, row in csv_rows(await file.read(), ("name",)):
        try:
            if not row.get("name") or not (row.get("phone") or row.get("email")):
                raise ValueError("Name and phone (or email) are needed")
            phone = normalize_phone(row["phone"]) if row.get("phone") else None
            existed = await db.customers.find_one(C.by_phone(phone) if phone else {"email": row["email"].lower(), **C.ALIVE}, {"_id": 0, "id": 1})
            types = [t.strip().lower() for t in re.split(r"[|,;]", row.get("types") or row.get("type") or "")]
            wrong = [t for t in types if t and t not in C.TYPES]
            if wrong:
                raise ValueError(f"unknown type '{wrong[0]}'. Use {', '.join(C.TYPES)}")
            said = {k: next((row[x] for x in (k, *also) if row.get(x)), None) for k, also in IMPORTED.items()}
            language = (said.pop("language") or "").lower()
            c = await C.upsert_customer({**said, "name": row["name"], "phone": phone, "types": types, "source": "import",
                                         "language": language if language in Language.__args__ else None,
                                         "marketing_consent": (row.get("marketing_consent") or "").lower() in ("yes", "true", "1", "y")}, user)
            if row.get("tags"):
                await db.customers.update_one({"id": c["id"]}, {"$addToSet": {"tags": {"$each": C.clean_tags(re.split(r"[|,;]", row["tags"]))}}})
            updated += bool(existed)
            created += not existed
        except (ValueError, HTTPException) as e:
            errors.append(f"Row {i}: {getattr(e, 'detail', None) or e}")
    await audit(user, "import", "customers", None, {"created": created, "updated": updated})
    return {"created": created, "updated": updated, "errors": errors[:50]}


# ---------------- One customer ----------------
@router.get("/customers/{cid}")
async def get_customer(cid: str, user=Depends(require("customers", "r"))):
    c, mine = await C.get_customer_or_404(user, cid), {"customer_id": cid}

    async def rows(module, coll, fields, sort="created_at", n=100, extra=None):
        return await db[coll].find({**mine, **(extra or {})}, {"_id": 0, **dict.fromkeys(fields, 1)}).sort(sort, -1).to_list(n) if can(user, module, "r") else []

    async def one(coll):
        return await db[coll].find_one({**mine, "deleted": {"$ne": True}}, {"_id": 0, "id": 1, "code": 1, "name": 1})

    (c["timeline"], c["leads"], c["owner"], c["investor"], c["leases"], c["bookings"], c["tickets"], c["deals"], rm, c["kyc_documents"]) = await asyncio.gather(
        C.timeline(c, user), rows("leads", "leads", ("id", "code", "stage", "interest", "created_at")), one("owners"), one("investors"),
        rows("leases", "leases", ("id", "code", "property_title", "status", "rent")),
        rows("shortstay", "bookings", ("id", "code", "property_title", "check_in", "nights", "status"), "check_in"),
        rows("maintenance", "tickets", ("id", "code", "title", "status", "created_at"), n=50),
        rows("deals", "deals", ("id", "code", "title", "stage", "created_at"), n=50, extra={"deleted": {"$ne": True}}),
        db.users.find_one({"id": c.get("rm_id")}, {"_id": 0, "name": 1}),
        db.documents.count_documents({"entity_type": "customer", "entity_id": cid, "doc_type": "kyc", "is_latest": True}))
    c["rm_name"] = rm and rm["name"]
    c["logins"] = [{**x, "can_manage": may_manage_login(user, x["role"])} for x in await customer_logins(c)]
    c["login_types"] = await login_types(c, user)
    c["can_verify_kyc"] = can(user, "customers", "a")
    return c


@router.patch("/customers/{cid}")
async def edit_customer(cid: str, body: CustomerPatch, user=Depends(require("customers", "w"))):
    c = await C.get_customer_or_404(user, cid)
    if c.get("anonymised"):
        raise HTTPException(422, "This customer's personal data was removed on request")
    if c.get("merged_into"):
        raise HTTPException(422, "This record was merged into another one. Change that one instead.")
    upd = body.model_dump(exclude_unset=True)
    if is_scoped(user, "customers"):
        upd.pop("rm_id", None)
        upd.pop("branch_id", None)
    for k in ("name", "kind", "language", "preferred_contact", "branch_id"):
        if k in upd and not upd[k]:
            del upd[k]
    if "phone" in upd:
        upd["phone"] = normalize_phone(upd["phone"]) if upd["phone"] else c.get("phone")
        if upd["phone"] != c.get("phone"):
            await C.change_phone(c, upd["phone"])
    if "types" in upd:
        upd["types"] = [t for t in upd["types"] or [] if t in C.TYPES]
    if "tags" in upd:
        upd["tags"] = C.clean_tags(upd["tags"])
    if upd.get("alt_phone"):
        upd["alt_phone"] = normalize_phone(upd["alt_phone"])
    if upd.get("email"):
        upd["email"] = upd["email"].strip().lower()
    if upd.get("branch_id") != c.get("branch_id"):
        await check_our_branch(user, upd.get("branch_id"))
    if upd.get("rm_id") != c.get("rm_id"):
        await check_assignee(upd.get("rm_id"))
    upd["updated_at"] = now_iso()
    await db.customers.update_one({"id": cid}, {"$set": upd})
    await audit(user, "customer_updated", "customers", cid, {k: v for k, v in upd.items() if k != "updated_at" and v != c.get(k)})
    return {**c, **upd}


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/customers/{cid}/notes")
async def add_note(cid: str, body: NoteIn, user=Depends(require("customers", "w"))):
    await C.get_customer_or_404(user, cid)
    if not body.text.strip():
        raise HTTPException(422, "Write a note")
    await db.customers.update_one({"id": cid}, {"$push": {"notes_log": {"at": now_iso(), "by": user["name"], "text": body.text.strip()}},
                                                "$set": {"last_activity_at": now_iso()}})
    return {"ok": True}


class ConsentIn(BaseModel):
    marketing: bool
    whatsapp: bool
    method: str = Field("phone call", max_length=60)


@router.patch("/customers/{cid}/consent")
async def set_consent(cid: str, body: ConsentIn, user=Depends(require("customers", "w"))):
    await C.get_customer_or_404(user, cid)
    at = now_iso()
    rec = {"at": at, **body.model_dump(), "by": user["name"]}
    await db.customers.update_one({"id": cid}, {"$set": {"consent": {**body.model_dump(), "recorded_at": at}}, "$push": {"consent_history": rec}})
    await db.leads.update_many({"customer_id": cid}, {"$set": {"consent": {"marketing": body.marketing, "recorded_at": at}}})
    await audit(user, "consent_changed", "customers", cid, rec)
    return {"ok": True}


class KycIn(BaseModel):
    status: Literal["not_started", "pending", "verified", "rejected"]
    id_type: Optional[Literal["aadhaar", "pan", "passport", "voter_id", "driving_licence", "gst", "other"]] = None
    id_last4: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9]{4}$")
    note: Optional[str] = Field(None, max_length=300)


@router.patch("/customers/{cid}/kyc")
async def set_kyc(cid: str, body: KycIn, user=Depends(require("customers", "w"))):
    """Only the ID type and its last 4 characters are stored here; the document itself goes in KYC documents."""
    await C.get_customer_or_404(user, cid)
    if body.status == "verified" and not can(user, "customers", "a"):
        raise HTTPException(403, "A manager marks KYC as verified")
    kyc = {**body.model_dump(), "id_last4": (body.id_last4 or "").upper() or None, "by": user["name"], "at": now_iso()}
    await db.customers.update_one({"id": cid}, {"$set": {"kyc": kyc}})
    await audit(user, "kyc_updated", "customers", cid, {"status": body.status, "id_type": body.id_type})
    return kyc


class MergeIn(BaseModel):
    into_id: str


@router.post("/customers/{cid}/merge")
async def merge_customers(cid: str, body: MergeIn, user=Depends(require("customers", "a"))):
    """Moves everything from this customer onto the one kept."""
    src, dst = await C.get_customer_or_404(user, cid), await C.get_customer_or_404(user, body.into_id)
    if src["id"] == dst["id"] or src.get("merged_into") or dst.get("merged_into"):
        raise HTTPException(422, "Choose a different customer to keep")
    await C.merge(src, dst, user)
    await audit(user, "customer_merged", "customers", dst["id"], {"from": src["code"], "into": dst["code"]})
    return {"ok": True, "kept": dst["id"]}


# ---------------- Logins ----------------
class LoginIn(BaseModel):
    type: str = Field(max_length=20)
    email: Optional[str] = Field(None, max_length=200)


class LoginPatch(BaseModel):
    active: bool


@router.post("/customers/{cid}/logins")
async def new_customer_login(cid: str, body: LoginIn, user=Depends(require("customers", "r"))):
    """Opens a login for a customer: tenant, owner, investor or buyer (each by the staff who look after them)."""
    await C.get_customer_or_404(user, cid)
    return await create_customer_login(body.type, cid, body.email, user)


@router.post("/customers/{cid}/logins/{uid}/link")
async def send_login_link(cid: str, uid: str, user=Depends(require("customers", "r"))):
    """A new link to set the password: the first one was lost, or the password was forgotten."""
    account = await customer_login_or_404(await C.get_customer_or_404(user, cid), uid, user)
    if not account.get("active") and not account.get("invited"):
        raise HTTPException(422, "This login is switched off. Switch it on first.")
    link, status = await issue_link(account, "activation" if account.get("invited") else "reset")
    await audit(user, "login_link_sent", "users", uid)
    return {"activation_link": link, "email_status": status}


@router.patch("/customers/{cid}/logins/{uid}")
async def switch_login(cid: str, uid: str, body: LoginPatch, user=Depends(require("customers", "r"))):
    account = await customer_login_or_404(await C.get_customer_or_404(user, cid), uid, user)
    await set_active(account, body.active, user)
    return {"ok": True, "active": body.active}


@router.delete("/customers/{cid}/logins/{uid}")
async def cancel_login(cid: str, uid: str, user=Depends(require("customers", "r"))):
    """Only for an invitation that was not used yet."""
    return await cancel_invitation(await customer_login_or_404(await C.get_customer_or_404(user, cid), uid, user), user)


# ---------------- Data protection ----------------
@router.get("/customers/{cid}/data.json")
async def data_access(cid: str, user=Depends(require("customers", "e"))):
    """Everything held about the person, for a data access request."""
    c, mine = await C.get_customer_or_404(user, cid), {"customer_id": cid}
    out = {"exported_at": now_iso(), "customer": c}
    for coll in ("leads", "leases", "bookings", "deals", "invoices", "tickets", "lease_charges"):
        out[coll] = await db[coll].find(mine, {"_id": 0, "schedule": 0, "history": 0}).to_list(1000)
    lead_ids, lease_ids = [x["id"] for x in out["leads"]], [x["id"] for x in out["leases"]]
    out["enquiry_history"] = await db.lead_activities.find({"lead_id": {"$in": lead_ids}}, {"_id": 0}).to_list(5000)
    out["site_visits"] = await db.site_visits.find({"lead_id": {"$in": lead_ids}}, {"_id": 0}).to_list(1000)
    out["rent_payments"] = await db.rent_payments.find({"lease_id": {"$in": lease_ids}}, {"_id": 0}).to_list(5000)
    out["documents"] = await db.documents.find({"$or": [{"entity_type": "customer", "entity_id": cid}, {"entity_type": "lease", "entity_id": {"$in": lease_ids}}]},
                                               {"_id": 0, "stored_name": 0}).to_list(500)
    await audit(user, "data_access_export", "customers", cid)
    return Response(json.dumps(out, default=str, ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename={c['code']}-data.json"})


class AnonymiseIn(BaseModel):
    confirm: bool = False
    reason: Optional[str] = Field(None, max_length=300)


@router.post("/customers/{cid}/anonymise")
async def anonymise(cid: str, body: AnonymiseIn, user=Depends(require("customers", "a"))):
    """Removes the person's details on their request. Rent, stay and invoice records keep the name only while the law
    needs them (accounts are kept 8 years); that is listed in the reply."""
    c, mine = await C.get_customer_or_404(user, cid), {"customer_id": cid}
    if not body.confirm:
        raise HTTPException(422, "Confirm that the customer asked for their data to be removed")
    active = await db.leases.find_one({**mine, "status": "active"}, {"_id": 0, "code": 1})
    if active:
        raise HTTPException(422, f"This customer has an active lease ({active['code']}); remove their data after it ends")
    due = await db.bookings.find_one({**mine, "status": {"$in": ["confirmed", "checked_in"]}, "check_out": {"$gte": today_str()}}, {"_id": 0, "code": 1})
    if due:
        raise HTTPException(422, f"This customer has a stay coming up ({due['code']}); remove their data after it")
    if await db.investors.find_one({**mine, "deleted": {"$ne": True}}, {"_id": 0, "id": 1}):
        raise HTTPException(422, "Investors' records are kept while they hold investments")
    kept = [text for text, n in (("lease and rent records (accounting)", await db.leases.count_documents(mine)),
                                 ("settled stays (accounting)", await db.bookings.count_documents({**mine, "settled": True})),
                                 ("invoices (accounting)", await db.invoices.count_documents(mine)),
                                 ("owner record", await db.owners.count_documents({**mine, "deleted": {"$ne": True}}))) if n]
    async for ld in db.leads.find({**mine, "deleted": {"$ne": True}}, {"_id": 0}):
        await anonymise_lead_record(ld, user, body.reason)
    await db.bookings.update_many({**mine, "settled": {"$ne": True}}, {"$set": {"guest_name": "Anonymised guest", "guest_phone": None, "guest_email": None, "notes": None}})
    await db.tickets.update_many({**mine, "status": {"$in": ["closed", "cancelled", "resolved"]}}, {"$set": {"contact_name": None, "contact_phone": None}})
    async for login in db.users.find({**mine, "role": {"$in": ["buyer", "tenant"]}, "active": True}, {"_id": 0, "id": 1}):
        await set_active(login, False, user)
    await db.customers.update_one({"id": cid}, {"$set": {
        "name": "Anonymised customer", "phone": None, "alt_phone": None, "email": None, "organization": None, "address": None,
        "locality": None, "notes": None, "notes_log": [], "tags": [], "gstin": None, "pan_last4": None, "kyc": {"status": "removed"},
        "consent": {"marketing": False, "whatsapp": False, "recorded_at": now_iso(), "method": "data removal request"},
        "consent_history": [], "anonymised": True, "anonymised_at": now_iso(), "updated_at": now_iso()}})
    await audit(user, "customer_anonymised", "customers", cid, {"code": c["code"], "reason": body.reason, "kept": kept})
    return {"ok": True, "kept": kept}
