"""One record per person or business across enquiries, owners, tenants, guests and investors."""
import asyncio
import re
from datetime import timedelta

from fastapi import HTTPException

from app.core.access import can, forget_everyone, home_branch, reach, scope
from app.core.clock import day_start, now, now_iso, today_str
from app.core.db import db
from app.core.errors import AlreadyThere
from app.core.ids import new_id, next_code
from app.core.text import normalize_phone, same_text, search
from app.domain.rent import period_text
from app.domain.stays import PLATFORMS
from app.services.places import head_office_id

TYPES = ["buyer", "seller", "tenant", "landlord", "owner", "guest", "investor", "business"]
LANGS = ["english", "tamil", "hindi", "malayalam", "telugu", "kannada", "other"]
CUSTOMER_LIST_FIELDS = {"_id": 0, "consent_history": 0, "notes_log": 0, "notes": 0, "address": 0}
ALIVE = {"deleted": {"$ne": True}, "merged_into": None}
# Records that belong to a customer and follow them when two customers are merged.
BELONGS = ("leads", "owners", "leases", "bookings", "investors", "invoices", "agreements", "tickets", "lease_charges", "payment_notices", "deals", "users")


def phone_or_none(p):
    try:
        return normalize_phone(p) if p else None
    except HTTPException:
        return None


def by_phone(phone):
    return {"$or": [{"phone": phone}, {"alt_phone": phone}], **ALIVE}


def new_customer(data, user=None):
    """A complete new record from whatever is known."""
    consent, at = bool(data.get("marketing_consent")), now_iso()
    method = data.get("consent_method") or data.get("source") or "form"
    types = [t for t in dict.fromkeys(data.get("types") or []) if t in TYPES]
    return {"id": new_id(), "code": data["code"], "name": (data.get("name") or "Customer").strip()[:120], "phone": data.get("phone"),
            "alt_phone": phone_or_none(data.get("alt_phone")), "email": (data.get("email") or "").strip().lower() or None,
            "kind": data.get("kind") or ("business" if "business" in types else "individual"), "organization": data.get("organization"), "types": types,
            "tags": clean_tags(data.get("tags")), "city": data.get("city"), "locality": data.get("locality"), "address": data.get("address"),
            "language": data.get("language") or "english", "preferred_contact": data.get("preferred_contact") or "phone",
            "source": data.get("source") or "direct", "branch_id": data.get("branch_id"), "rm_id": data.get("rm_id"),
            "consent": {"marketing": consent, "whatsapp": consent, "recorded_at": at, "method": method},
            "consent_history": [{"at": at, "marketing": consent, "whatsapp": consent, "by": user["name"] if user else "Website", "method": method}],
            "kyc": {"status": "not_started"}, "notes": data.get("notes"), "gstin": data.get("gstin"), "pan_last4": None, "created_at": at,
            "updated_at": at, "last_activity_at": at, "merged_into": None, "anonymised": False, "deleted": False,
            "created_by": user["id"] if user and user.get("id") else None}


async def upsert_customer(data, user=None):
    """Finds the customer by mobile (or email) and adds the new role; creates them when new. Returns the record.

    What a stranger types on the website is never written onto a customer we already know: only the enquiry keeps it,
    until staff have spoken to them. (Otherwise anyone could put their own email address on someone else's record.)"""
    phone, email = phone_or_none(data.get("phone")), (data.get("email") or "").strip().lower() or None
    if not phone and not email:
        return None
    types = [t for t in (data.get("types") or []) if t in TYPES]
    known_staff = bool(user and user.get("id"))
    c = await db.customers.find_one(by_phone(phone) if phone else {"email": email, **ALIVE}, {"_id": 0})
    if not c:
        c = new_customer({**data, "phone": phone, "code": await next_code("customer", "SE-C-", 5),
                          "branch_id": data.get("branch_id") or (home_branch(user) if known_staff else None) or await head_office_id(),
                          "rm_id": data.get("rm_id") or (user["id"] if known_staff and user.get("role") == "sales_agent" else None)}, user)
        await db.customers.insert_one(dict(c))
        return c
    upd, op = {"last_activity_at": now_iso(), "updated_at": now_iso()}, {}
    if known_staff:
        for k in ("email", "city", "locality", "organization", "address", "notes", "gstin", "alt_phone"):
            if data.get(k) and not c.get(k):
                upd[k] = email if k == "email" else phone_or_none(data[k]) if k == "alt_phone" else data[k]
    for k in ("branch_id", "rm_id"):
        if data.get(k) and not c.get(k):
            upd[k] = data[k]
    if data.get("marketing_consent") and not (c.get("consent") or {}).get("marketing"):
        rec = {"at": now_iso(), "marketing": True, "whatsapp": True, "by": user["name"] if known_staff else "Website", "method": data.get("source") or "form"}
        upd["consent"] = {"marketing": True, "whatsapp": True, "recorded_at": rec["at"], "method": rec["method"]}
        op["$push"] = {"consent_history": rec}
    if types:
        op["$addToSet"] = {"types": {"$each": types}}
    await db.customers.update_one({"id": c["id"]}, {"$set": upd, **op})
    return {**c, **upd, "types": sorted(set((c.get("types") or []) + types))}


async def customer_named(cid):
    """The customer a request points at; when two records were merged, the one that was kept."""
    for _ in range(5):
        c = await db.customers.find_one({"id": cid, "deleted": {"$ne": True}}, {"_id": 0, "id": 1, "merged_into": 1}) if cid else None
        if not cid or (c and not c.get("merged_into")):
            return cid or None
        cid = c and c["merged_into"]
        if not cid:
            break
    raise HTTPException(422, "Customer not found")


async def link_customer(coll, rid, data, user=None):
    """Upserts the customer and stores customer_id on the record (lead, owner, lease, booking, investor)."""
    c = await upsert_customer(data, user)
    if c:
        await db[coll].update_one({"id": rid}, {"$set": {"customer_id": c["id"]}})
    return c


def clean_tags(tags):
    return sorted({re.sub(r"\s+", " ", str(t)).strip().lower()[:30] for t in (tags or []) if str(t).strip()})[:15]


async def get_customer_or_404(user, cid):
    c = await db.customers.find_one({"id": cid, "deleted": {"$ne": True}, **reach(user, "customers")}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    return c


def customer_filter(user, q=None, type=None, tag=None, city=None, consent=None, kyc=None, inactive_days=None):
    f = {**ALIVE, **scope(user, "customers")}
    f = search(f, q, "name", "phone", "alt_phone", "email", "code", "organization")
    if type:
        f["types"] = type
    if tag:
        f["tags"] = tag.lower()
    if city:
        f["city"] = same_text(city)
    if consent == "marketing":
        f["consent.marketing"] = True
    elif consent == "whatsapp":
        f["consent.whatsapp"] = True
    elif consent == "none":
        f["consent.marketing"] = {"$ne": True}
    if kyc:
        f["kyc.status"] = kyc
    if inactive_days:
        f["last_activity_at"] = {"$lt": (now() - timedelta(days=int(inactive_days))).isoformat()}
    return f


async def change_phone(c, phone):
    """A corrected number follows the person to their open enquiries, owner record, leases and stays."""
    clash = await db.customers.find_one({**by_phone(phone), "id": {"$ne": c["id"]}}, {"_id": 0, "id": 1, "code": 1, "name": 1})
    if clash:
        raise AlreadyThere(f"{clash['name']} ({clash['code']}) already has this mobile number", "customer", clash["id"])
    mine, old = {"customer_id": c["id"]}, c.get("phone")
    await db.leads.update_many({**mine, "phone": old, "stage": {"$nin": ["won", "lost"]}}, {"$set": {"phone": phone}})
    await db.owners.update_many({**mine, "phone": old}, {"$set": {"phone": phone}})
    await db.investors.update_many({**mine, "phone": old}, {"$set": {"phone": phone}})
    await db.leases.update_many({**mine, "tenant_phone": old, "status": "active"}, {"$set": {"tenant_phone": phone}})
    await db.bookings.update_many({**mine, "guest_phone": old, "check_out": {"$gte": today_str()}}, {"$set": {"guest_phone": phone}})
    await db.deals.update_many({**mine, "buyer_phone": old, "stage": {"$nin": ["won", "lost"]}}, {"$set": {"buyer_phone": phone}})


async def merge(src, dst, user):
    """Moves everything from one customer onto the one kept, then retires the first (kept for the audit trail)."""
    for coll in BELONGS:
        await db[coll].update_many({"customer_id": src["id"]}, {"$set": {"customer_id": dst["id"]}})
    await db.documents.update_many({"entity_type": "customer", "entity_id": src["id"]}, {"$set": {"entity_id": dst["id"]}})
    upd = {"types": sorted(set((dst.get("types") or []) + (src.get("types") or []))),
           "tags": sorted(set((dst.get("tags") or []) + (src.get("tags") or []))), "updated_at": now_iso()}
    for k in ("email", "city", "locality", "address", "organization", "gstin", "rm_id"):
        if not dst.get(k) and src.get(k):
            upd[k] = src[k]
    if (dst.get("kyc") or {}).get("status") != "verified" and (src.get("kyc") or {}).get("status") == "verified":
        upd["kyc"] = src["kyc"]
    if src.get("phone") and src["phone"] != dst.get("phone") and not dst.get("alt_phone"):
        upd["alt_phone"] = src["phone"]
    log = [*(src.get("notes_log") or []), {"at": now_iso(), "by": user["name"], "text": f"Merged {src['code']} ({src['name']}) into this record"}]
    await db.customers.update_one({"id": dst["id"]}, {"$set": upd, "$push": {
        "notes_log": {"$each": log}, "consent_history": {"$each": src.get("consent_history") or []}}})
    await db.customers.update_one({"id": src["id"]}, {"$set": {"merged_into": dst["id"], "phone": None, "merged_phone": src.get("phone"), "updated_at": now_iso()}})
    forget_everyone()  # their logins belong to the record that was kept, from this moment on


# ---------------- Everything that happened with a customer ----------------
async def timeline(c, user, limit=300):
    """Newest first, and only from the areas this member of staff may open."""
    mine, see, ev = {"customer_id": c["id"]}, lambda m: can(user, m, "r"), []

    async def rows(module, coll, f, fields, n=300):
        return await db[coll].find(f, {"_id": 0, **dict.fromkeys(fields, 1)}).to_list(n) if see(module) else []

    leads, leases, bookings, owner, investor = await asyncio.gather(
        rows("leads", "leads", mine, ("id",)), rows("leases", "leases", mine, ("id", "code", "property_title", "created_at")),
        rows("shortstay", "bookings", mine, ("id", "code", "property_title", "check_in", "nights", "platform", "gross", "status")),
        db.owners.find_one(mine, {"_id": 0, "id": 1, "code": 1, "created_at": 1}) if see("owners") else asyncio.sleep(0),
        db.investors.find_one(mine, {"_id": 0, "id": 1}) if see("investors") else asyncio.sleep(0))
    of_leads, of_leases = {"lead_id": {"$in": [x["id"] for x in leads]}}, {"lease_id": {"$in": [x["id"] for x in leases]}}
    acts, visits, deals, rents, puts, tickets = await asyncio.gather(
        rows("leads", "lead_activities", of_leads, ("lead_id", "created_at", "kind", "notes", "user_name"), 1000),
        rows("leads", "site_visits", of_leads, ("lead_id", "scheduled_at", "status", "property_code", "property_title"), 300),
        rows("deals", "deals", {"$or": [mine, of_leads], "deleted": {"$ne": True}}, ("id", "code", "stage", "closed_at", "created_at"), 100),
        rows("leases", "rent_payments", {**of_leases, "reversed": {"$ne": True}}, ("date", "period", "receipt_no", "amount", "method"), 500),
        rows("investors", "investments", {"investor_id": (investor or {}).get("id")}, ("date", "project_name", "amount"), 100),
        rows("maintenance", "tickets", mine, ("id", "code", "title", "status", "created_at"), 100))
    ev += [{"at": a["created_at"], "kind": a["kind"], "title": a.get("notes") or a["kind"], "by": a.get("user_name"), "link": f"/erp/leads/{a['lead_id']}"} for a in acts]
    ev += [{"at": v.get("scheduled_at"), "kind": "site_visit", "title": f"Visit {v['status'].replace('_', ' ')} · {v.get('property_code')} {v.get('property_title')}",
            "link": f"/erp/leads/{v['lead_id']}"} for v in visits]
    ev += [{"at": d.get("closed_at") or d["created_at"], "kind": "deal", "title": f"Deal {d['code']} · {d['stage']}", "link": f"/erp/deals/{d['id']}"} for d in deals]
    ev += [{"at": x["created_at"], "kind": "lease", "title": f"Lease {x['code']} · {x['property_title']}", "link": f"/erp/leases/{x['id']}"} for x in leases]
    ev += [{"at": p["date"], "kind": "rent", "title": f"Rent for {period_text(p['period'])} {'paid' if p['amount'] > 0 else 'given back'} · {p['receipt_no']}", "amount": abs(p["amount"])}
           for p in rents if p["method"] != "moved"]
    ev += [{"at": b["check_in"], "kind": "stay", "title": f"Stay {b['code']} · {b['property_title']} ({b['nights']} nights, {PLATFORMS.get(b['platform'], (b['platform'],))[0]})",
            "amount": b.get("gross"), "link": f"/erp/short-stay?booking={b['id']}"} for b in bookings]
    ev += [{"at": m["date"], "kind": "investment", "title": f"Invested in {m.get('project_name')}", "amount": m["amount"],
            "link": f"/erp/investors/{investor['id']}"} for m in puts]
    ev += [{"at": t["created_at"], "kind": "request", "title": f"Request {t['code']} · {t['title']} ({t['status'].replace('_', ' ')})", "link": f"/erp/tickets/{t['id']}"}
           for t in tickets]
    if owner:
        ev.append({"at": owner["created_at"], "kind": "owner", "title": f"Owner record {owner['code']}", "link": f"/erp/owners/{owner['id']}"})
    ev += [{"at": n["at"], "kind": "note", "title": n["text"], "by": n.get("by")} for n in c.get("notes_log") or []]
    ev += [{"at": h["at"], "kind": "consent", "title": f"Consent: marketing {'yes' if h.get('marketing') else 'no'}, WhatsApp {'yes' if h.get('whatsapp') else 'no'} "
            f"({h.get('method')})", "by": h.get("by")} for h in c.get("consent_history") or []]
    return sorted((e for e in ev if e.get("at")), key=lambda e: e["at"], reverse=True)[:limit]


async def customer_counts(user):
    """For the dashboard."""
    f = customer_filter(user)
    total, new, agreed = await asyncio.gather(
        db.customers.count_documents(f), db.customers.count_documents({**f, "created_at": {"$gte": day_start(f"{today_str()[:7]}-01")}}),
        db.customers.count_documents({**f, "consent.marketing": True}))
    return {"total": total, "new_this_month": new, "with_consent": agreed}


LEAD_TYPE = {t: t for t in ("buyer", "seller", "tenant", "landlord", "investor", "business", "guest")}


async def backfill_customers():
    """Builds customer records for enquiries, owners, tenants and guests that have none yet (matched by mobile)."""
    n, system = 0, {"id": "system", "name": "System", "role": "system"}
    async for ld in db.leads.find({"customer_id": {"$exists": False}, "phone": {"$ne": None}}, {"_id": 0}):
        n += bool(await link_customer("leads", ld["id"], {
            "name": ld["name"], "phone": ld["phone"], "email": ld.get("email"), "types": [LEAD_TYPE.get(ld.get("customer_type"), "buyer")],
            "source": ld.get("source"), "branch_id": ld.get("branch_id"), "rm_id": ld.get("assigned_to"),
            "marketing_consent": (ld.get("consent") or {}).get("marketing")}, system))
    async for o in db.owners.find({"customer_id": {"$exists": False}}, {"_id": 0}):
        await link_customer("owners", o["id"], {"name": o["name"], "phone": o.get("phone"), "email": o.get("email"), "types": ["owner", "landlord"],
                                                "source": o.get("source") or "direct", "kind": "business" if o.get("kind") == "company" else "individual"}, system)
    async for ls in db.leases.find({"customer_id": {"$exists": False}}, {"_id": 0, "schedule": 0}):
        await link_customer("leases", ls["id"], {"name": ls["tenant_name"], "phone": ls.get("tenant_phone"), "email": ls.get("tenant_email"),
                                                 "types": ["tenant"], "source": "lease", "branch_id": ls.get("branch_id"),
                                                 "kind": "business" if ls.get("tenant_kind") == "business" else "individual"}, system)
    async for b in db.bookings.find({"customer_id": {"$exists": False}, "guest_phone": {"$ne": None}}, {"_id": 0}):
        await link_customer("bookings", b["id"], {"name": b["guest_name"], "phone": b.get("guest_phone"), "email": b.get("guest_email"),
                                                  "types": ["guest"], "source": b.get("platform") or "direct", "branch_id": b.get("branch_id")}, system)
    return n
