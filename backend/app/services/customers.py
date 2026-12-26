"""One record per person or business across enquiries, owners, tenants, guests and investors."""
import re

from fastapi import HTTPException

from app.core.access import home_branch, scope
from app.core.clock import now_iso, today_ist
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.text import normalize_phone
from app.services.places import head_office_id

TYPES = ["buyer", "seller", "tenant", "landlord", "owner", "guest", "investor", "business"]
LANGS = ["english", "tamil", "hindi", "malayalam", "telugu", "kannada", "other"]
CUSTOMER_LIST_FIELDS = {"_id": 0, "consent_history": 0, "notes_log": 0}
LEAD_TYPE = {"buyer": "buyer", "seller": "seller", "tenant": "tenant", "landlord": "landlord", "investor": "investor",
             "business": "business"}


def phone_or_none(p):
    try:
        return normalize_phone(p) if p else None
    except HTTPException:
        return None


async def upsert_customer(data, user=None):
    """Finds the customer by mobile (or email) and adds the new role; creates them when new. Returns the record."""
    phone = phone_or_none(data.get("phone"))
    email = (data.get("email") or "").strip().lower() or None
    types = [t for t in (data.get("types") or []) if t in TYPES]
    q = None
    if phone:
        q = {"$or": [{"phone": phone}, {"alt_phone": phone}]}
    elif email:
        q = {"email": email}
    c = await db.customers.find_one({**q, "merged_into": None, "deleted": {"$ne": True}}, {"_id": 0}) if q else None
    if c:
        upd = {"last_activity_at": now_iso(), "updated_at": now_iso()}
        for k in ("email", "city", "locality", "organization", "branch_id", "rm_id"):
            if data.get(k) and not c.get(k):
                upd[k] = data[k] if k != "email" else email
        op = {"$set": upd}
        if types:
            op["$addToSet"] = {"types": {"$each": types}}
        await db.customers.update_one({"id": c["id"]}, op)
        return {**c, **upd, "types": sorted(set((c.get("types") or []) + types))}
    if not phone and not email:
        return None
    consent = bool(data.get("marketing_consent"))
    c = {"id": new_id(), "code": await next_code("customer", "SE-C-", 5), "name": (data.get("name") or "Customer").strip()[:120],
         "phone": phone, "alt_phone": None, "email": email, "kind": data.get("kind") or ("business" if "business" in types else "individual"),
         "organization": data.get("organization"), "types": types, "tags": data.get("tags") or [], "city": data.get("city"),
         "locality": data.get("locality"), "address": data.get("address"), "language": data.get("language") or "english",
         "preferred_contact": data.get("preferred_contact") or "phone", "source": data.get("source") or "direct",
         "branch_id": data.get("branch_id") or (home_branch(user) if user else None) or await head_office_id(),
         "rm_id": data.get("rm_id") or (user["id"] if user and user.get("role") == "sales_agent" else None),
         "consent": {"marketing": consent, "whatsapp": consent, "recorded_at": now_iso(), "method": data.get("consent_method") or data.get("source") or "form"},
         "consent_history": [{"at": now_iso(), "marketing": consent, "whatsapp": consent, "by": user["name"] if user else "Website", "method": data.get("source") or "form"}],
         "kyc": {"status": "not_started"}, "notes": data.get("notes"), "gstin": data.get("gstin"), "pan_last4": None,
         "created_at": now_iso(), "updated_at": now_iso(), "last_activity_at": now_iso(), "merged_into": None,
         "anonymised": False, "deleted": False, "created_by": user["id"] if user else None}
    await db.customers.insert_one(dict(c))
    return c


async def link_customer(coll, rid, data, user=None):
    """Upserts the customer and stores customer_id on the record (lead, owner, lease, booking, investor)."""
    c = await upsert_customer(data, user)
    if c:
        await db[coll].update_one({"id": rid}, {"$set": {"customer_id": c["id"]}})
    return c


def clean_tags(tags):
    return sorted({re.sub(r"\s+", " ", str(t)).strip().lower()[:30] for t in (tags or []) if str(t).strip()})[:15]


async def get_customer_or_404(user, cid):
    c = await db.customers.find_one({"id": cid, "deleted": {"$ne": True}, **scope(user, "customers")}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    return c


def customer_filter(user, q=None, type=None, tag=None, city=None, consent=None, kyc=None, inactive_days=None):
    f = {"deleted": {"$ne": True}, "merged_into": None, **scope(user, "customers")}
    if q:
        rx = {"$regex": re.escape(q[:60]), "$options": "i"}
        f["$or"] = [{"name": rx}, {"phone": rx}, {"email": rx}, {"code": rx}, {"organization": rx}]
    if type:
        f["types"] = type
    if tag:
        f["tags"] = tag.lower()
    if city:
        f["city"] = {"$regex": f"^{re.escape(city)}$", "$options": "i"}
    if consent == "marketing":
        f["consent.marketing"] = True
    elif consent == "whatsapp":
        f["consent.whatsapp"] = True
    elif consent == "none":
        f["consent.marketing"] = {"$ne": True}
    if kyc:
        f["kyc.status"] = kyc
    if inactive_days:
        from datetime import datetime, timedelta, timezone
        f["last_activity_at"] = {"$lt": (datetime.now(timezone.utc) - timedelta(days=int(inactive_days))).isoformat()}
    return f


async def timeline(c):
    ev = []
    cid = c["id"]
    leads = await db.leads.find({"customer_id": cid}, {"_id": 0}).to_list(100)
    lead_ids = [x["id"] for x in leads]
    for a in await db.lead_activities.find({"lead_id": {"$in": lead_ids}}, {"_id": 0}).to_list(2000):
        ev.append({"at": a["created_at"], "kind": a["kind"], "title": a.get("notes") or a["kind"], "by": a.get("user_name"),
                   "link": f"/erp/leads/{a['lead_id']}"})
    for v in await db.site_visits.find({"lead_id": {"$in": lead_ids}}, {"_id": 0}).to_list(500):
        ev.append({"at": v.get("scheduled_at"), "kind": "site_visit", "title": f"Visit {v['status']} · {v['property_code']} {v['property_title']}",
                   "link": f"/erp/leads/{v['lead_id']}"})
    for d in await db.deals.find({"lead_id": {"$in": lead_ids}}, {"_id": 0, "history": 0}).to_list(100):
        ev.append({"at": d.get("closed_at") or d["created_at"], "kind": "deal", "title": f"Deal {d['code']} · {d['stage']}",
                   "link": f"/erp/deals/{d['id']}"})
    for ls in await db.leases.find({"customer_id": cid}, {"_id": 0, "schedule": 0}).to_list(100):
        ev.append({"at": ls["created_at"], "kind": "lease", "title": f"Lease {ls['code']} · {ls['property_title']}", "link": "/erp/leases"})
        for p in await db.rent_payments.find({"lease_id": ls["id"]}, {"_id": 0}).to_list(500):
            ev.append({"at": p["date"], "kind": "rent", "title": f"Rent {p['period']} paid · {p['receipt_no']}", "amount": p["amount"]})
    for b in await db.bookings.find({"customer_id": cid}, {"_id": 0}).to_list(200):
        ev.append({"at": b["check_in"], "kind": "stay", "title": f"Stay {b['code']} · {b['property_title']} ({b['nights']} nights, {b['platform']})",
                   "amount": b.get("gross"), "link": "/erp/short-stay"})
    o = await db.owners.find_one({"customer_id": cid}, {"_id": 0})
    if o:
        ev.append({"at": o["created_at"], "kind": "owner", "title": f"Owner record {o['code']}", "link": "/erp/owners"})
    inv = await db.investors.find_one({"customer_id": cid}, {"_id": 0})
    if inv:
        for m in await db.investments.find({"investor_id": inv["id"]}, {"_id": 0}).to_list(100):
            ev.append({"at": m["date"], "kind": "investment", "title": f"Invested in {m.get('project_name')}", "amount": m["amount"],
                       "link": f"/erp/investors/{inv['id']}"})
    for n in c.get("notes_log") or []:
        ev.append({"at": n["at"], "kind": "note", "title": n["text"], "by": n.get("by")})
    for h in c.get("consent_history") or []:
        ev.append({"at": h["at"], "kind": "consent", "title": f"Consent: marketing {'yes' if h.get('marketing') else 'no'}, WhatsApp {'yes' if h.get('whatsapp') else 'no'} ({h.get('method')})", "by": h.get("by")})
    return sorted([e for e in ev if e.get("at")], key=lambda e: e["at"], reverse=True)


async def backfill_customers():
    """One-time: build customer records from existing leads, owners, tenants and guests (matched by mobile)."""
    n = 0
    for ld in await db.leads.find({"customer_id": {"$exists": False}, "phone": {"$ne": None}}, {"_id": 0}).to_list(50000):
        c = await link_customer("leads", ld["id"], {"name": ld["name"], "phone": ld["phone"], "email": ld.get("email"),
                                                    "types": [LEAD_TYPE.get(ld.get("customer_type"), "buyer")], "source": ld.get("source"),
                                                    "branch_id": ld.get("branch_id"), "rm_id": ld.get("assigned_to"),
                                                    "marketing_consent": (ld.get("consent") or {}).get("marketing")})
        n += bool(c)
    for o in await db.owners.find({"customer_id": {"$exists": False}}, {"_id": 0}).to_list(50000):
        await link_customer("owners", o["id"], {"name": o["name"], "phone": o.get("phone"), "email": o.get("email"),
                                                "types": ["owner", "landlord"], "source": o.get("source") or "direct",
                                                "kind": "business" if o.get("kind") == "company" else "individual"})
    for ls in await db.leases.find({"customer_id": {"$exists": False}}, {"_id": 0, "schedule": 0}).to_list(50000):
        await link_customer("leases", ls["id"], {"name": ls["tenant_name"], "phone": ls.get("tenant_phone"), "email": ls.get("tenant_email"),
                                                 "types": ["tenant"], "source": "lease", "branch_id": ls.get("branch_id"),
                                                 "kind": "business" if ls.get("tenant_kind") == "business" else "individual"})
    for b in await db.bookings.find({"customer_id": {"$exists": False}, "guest_phone": {"$ne": None}}, {"_id": 0}).to_list(50000):
        await link_customer("bookings", b["id"], {"name": b["guest_name"], "phone": b.get("guest_phone"), "email": b.get("guest_email"),
                                                  "types": ["guest"], "source": b.get("platform") or "direct", "branch_id": b.get("branch_id")})
    return n


async def customer_counts_for_dashboard(user):
    t = today_ist().isoformat()
    f = customer_filter(user)
    return {"total": await db.customers.count_documents(f),
            "new_this_month": await db.customers.count_documents({**f, "created_at": {"$gte": t[:7]}}),
            "with_consent": await db.customers.count_documents({**f, "consent.marketing": True})}
