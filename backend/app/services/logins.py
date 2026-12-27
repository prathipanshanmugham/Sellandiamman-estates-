"""Sign-ins for staff and customers: making them, the set-password link, ending sessions.

One email address is one person with one password. A customer can hold several logins on it (say owner and tenant);
after signing in they move between those portals without signing in again. Staff addresses are never shared."""
import hashlib
import re
import secrets
from datetime import timedelta
from typing import List, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from app.core.access import can, forget_account, public_user
from app.core.audit import audit
from app.core.clock import now, now_iso
from app.core.config import SITE_URL
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import send_email
from app.core.roles import PORTAL_ROLES, ROLES
from app.core.security import hash_password
from app.core.text import DATE, tidy_phones

EMAIL_RE = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
LOGIN_LABEL = {"tenant": "tenant", "owner": "owner / lessor", "investor": "investor", "buyer": "buyer"}
# What each customer finds after signing in, for the invitation email.
PORTAL_SHOWS = {"owner": "your properties, rent collected, monthly statements, bills and repair requests",
                "investor": "your holdings, payouts, statements and project updates",
                "tenant": "your rent, receipts, electricity and other bills, deposit, documents and service requests",
                "buyer": "the progress of your purchase, site visits, documents and service requests"}
# The staff who look after each kind of customer may open and manage that kind of login (any one of these rights).
MAY_MANAGE = {"tenant": ("customers", "leases"), "owner": ("customers", "owners"), "buyer": ("customers", "deals"),
              "investor": ("investors",)}


class UserIn(BaseModel):
    email: str = Field(pattern=EMAIL_RE, max_length=200)
    name: str = Field(min_length=2, max_length=100)
    role: str
    phone: Optional[str] = None
    branch_ids: List[str] = []
    owner_id: Optional[str] = None
    investor_id: Optional[str] = None
    customer_id: Optional[str] = None
    password: Optional[str] = Field(None, min_length=8, max_length=200)
    designation: Optional[str] = Field(None, max_length=80)
    department: Optional[str] = Field(None, max_length=60)
    reports_to: Optional[str] = None
    whatsapp: Optional[str] = Field(None, max_length=20)
    joined_on: Optional[str] = Field(None, pattern=DATE)


# ---------------- Checks ----------------
async def check_branches(ids):
    ids = [i for i in (ids or []) if i]
    if ids and await db.branches.count_documents({"id": {"$in": ids}}) != len(set(ids)):
        raise HTTPException(422, "Choose a branch from the list")
    return list(dict.fromkeys(ids))


async def check_manager(uid, reports_to):
    """reports_to must be another active staff member, and must not make a loop."""
    if not reports_to:
        return None
    seen, cur = {uid}, reports_to
    while cur:
        if cur in seen:
            raise HTTPException(422, "That reporting line would make a loop")
        seen.add(cur)
        m = await db.users.find_one({"id": cur}, {"_id": 0, "reports_to": 1, "role": 1})
        if not m or m["role"] in PORTAL_ROLES:
            raise HTTPException(422, "Choose a staff member as the manager")
        cur = m.get("reports_to")
    return reports_to


def check_grant(actor, role):
    if role not in ROLES:
        raise HTTPException(422, "Choose a role")
    if role == "super_admin" and actor["role"] != "super_admin":
        raise HTTPException(403, "Only a super administrator can give this role")


async def _portal_link(body):
    """The record a customer login opens: the owner, the investor or the customer."""
    coll, field, what = {"owner": ("owners", "owner_id", "owner"), "investor": ("investors", "investor_id", "investor")}.get(
        body.role, ("customers", "customer_id", "customer"))
    rid = getattr(body, field)
    if not rid or not await db[coll].find_one({"id": rid, "deleted": {"$ne": True}, "merged_into": None}, {"_id": 0, "id": 1}):
        raise HTTPException(422, f"Choose the {what} this login belongs to")
    return {"owner_id": None, "investor_id": None, "customer_id": None, field: rid}


# ---------------- Making accounts ----------------
async def create_account(body: UserIn, actor):
    """Adds a login. Without a password the person sets one from the link that is emailed (and returned to staff)."""
    check_grant(actor, body.role)
    email = body.email.strip().lower()
    portal = body.role in PORTAL_ROLES
    others = await db.users.find({"email": email}, {"_id": 0}).to_list(10)
    if any(u["role"] == body.role or not portal or u["role"] not in PORTAL_ROLES for u in others):
        raise HTTPException(409, "This email address already has a login")
    known = next((u for u in others if u.get("active") and u.get("password_hash")), None)
    uid, numbers = new_id(), tidy_phones({"phone": body.phone, "whatsapp": body.whatsapp}, "phone", "whatsapp")
    doc = {"id": uid, "email": email, "name": body.name.strip(), "role": body.role, "phone": numbers["phone"],
           "branch_ids": [] if portal else await check_branches(body.branch_ids),
           "active": bool(body.password or known), "invited": not (body.password or known), "created_at": now_iso(),
           "owner_id": None, "investor_id": None, "customer_id": None,
           "password_hash": await hash_password(body.password) if body.password else known and known["password_hash"]}
    if portal:
        doc.update(await _portal_link(body))
        if known:  # the same person: their 2-step sign-in covers this login as well
            doc.update({k: known[k] for k in ("mfa_enabled", "mfa_secret", "mfa_recovery", "mfa_enabled_at") if k in known})
    else:
        doc.update({"designation": body.designation, "department": body.department, "whatsapp": numbers["whatsapp"],
                    "joined_on": body.joined_on, "reports_to": await check_manager(uid, body.reports_to),
                    "show_in_directory": True})
    try:
        await db.users.insert_one(dict(doc))
    except DuplicateKeyError:
        raise HTTPException(409, "This email address already has a login")
    link = status = None
    if known:
        status = await send_email(email, "A new part of your Sellandiamman Estates login",
                                  f"Hello {doc['name']},\n\nYour login now also shows {PORTAL_SHOWS[body.role]}.\n\n"
                                  f"Sign in as usual at {SITE_URL}/login/{body.role} with your existing password.")
    elif not body.password:
        link, status = await issue_link(doc, "activation")
    await audit(actor, "user_created", "users", uid, {"role": body.role})
    return {**public_user(doc), "activation_link": link, "email_status": status, "uses_existing_password": bool(known)}


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


async def issue_link(user, purpose):
    """Makes and emails a one-time link to set a password. Only its fingerprint is stored."""
    token = secrets.token_urlsafe(32)
    portal = user.get("role") in PORTAL_ROLES
    hours = (24 * 7 if portal else 24) if purpose == "activation" else 1
    await db.password_reset_tokens.insert_one({"token_hash": _digest(token), "user_id": user["id"], "purpose": purpose,
                                               "used": False, "expires_at": now() + timedelta(hours=hours)})
    link = f"{SITE_URL}/erp/reset-password?token={token}"
    hello = f"Hello {user.get('name') or ''},\n\n"
    if purpose == "activation" and portal:
        role = user["role"]
        subject = f"Your Sellandiamman Estates {LOGIN_LABEL[role]} login"
        text = (f"{hello}We have opened a {LOGIN_LABEL[role]} login for you. In it you can see {PORTAL_SHOWS[role]}, "
                f"and raise requests with us at any time.\n\nSet your password within 7 days using this link:\n{link}\n\n"
                f"After that, sign in at {SITE_URL}/login/{role} with this email address.\n\n"
                "If you were not expecting this, ignore this email.")
    elif purpose == "activation":
        subject = "Your Sellandiamman Estates account"
        text = (f"{hello}An account has been created for you. Set your password within 24 hours using this link:\n{link}\n\n"
                "If you were not expecting this, ignore this email.")
    else:
        subject = "Reset your Sellandiamman Estates password"
        text = (f"{hello}Use this link within 1 hour to set a new password:\n{link}\n\n"
                "If you did not ask for this, you can ignore this email.")
    return link, await send_email(user["email"], subject, text)


async def use_link(token, password):
    """Sets the password from a one-time link, for every login on that email address."""
    t = await db.password_reset_tokens.find_one_and_update(
        {"$or": [{"token_hash": _digest(token)}, {"token": token}], "used": False, "expires_at": {"$gt": now()}},
        {"$set": {"used": True}})
    user = t and await db.users.find_one({"id": t["user_id"]}, {"_id": 0, "id": 1, "email": 1, "role": 1, "active": 1})
    if not user or (t["purpose"] != "activation" and not user.get("active")):
        raise HTTPException(400, "This link was used already or is too old. Ask for a new one.")
    if t["purpose"] == "activation":  # also opens other logins this person was invited to on the same address
        await db.users.update_many({"email": user["email"], "$or": [{"id": user["id"]}, {"invited": True}]},
                                   {"$set": {"active": True, "invited": False}})
    await set_password(user["email"], await hash_password(password))
    await db.login_attempts.delete_many({"identifier": {"$regex": f"{re.escape(user['email'])}$"}})
    return user


async def set_password(email, hashed, keep_sid=None):
    """One password per email address. Other devices are signed out, and links sent earlier stop working."""
    await db.users.update_many({"email": email}, {"$set": {"password_hash": hashed}})
    ids = [u["id"] for u in await db.users.find({"email": email}, {"_id": 0, "id": 1}).to_list(10)]
    await db.password_reset_tokens.delete_many({"user_id": {"$in": ids}, "used": False})
    for uid in ids:
        await end_sessions(uid, keep_sid)


async def end_sessions(uid, keep_sid=None):
    r = await db.sessions.update_many({"user_id": uid, "revoked": False, "sid": {"$ne": keep_sid}}, {"$set": {"revoked": True}})
    forget_account(uid)
    return r.modified_count


async def set_active(user, active, actor):
    """Switches a login on or off. Switching off ends its sessions and cancels links that were sent."""
    await db.users.update_one({"id": user["id"]}, {"$set": {"active": active, "invited": False}})
    if not active:
        await end_sessions(user["id"])
        await db.password_reset_tokens.delete_many({"user_id": user["id"]})
    forget_account(user["id"])
    await audit(actor, "user_updated", "users", user["id"], {"active": active})


async def cancel_invitation(user, actor):
    """Takes back a login that was never used, for example one sent to a wrong address: its link stops working."""
    if not (await db.users.delete_one({"id": user["id"], "invited": True})).deleted_count:
        raise HTTPException(409, "This login was used already. Switch it off instead.")
    await db.password_reset_tokens.delete_many({"user_id": user["id"]})
    forget_account(user["id"])
    await audit(actor, "invitation_cancelled", "users", user["id"], {"email": user["email"], "role": user["role"]})
    return {"ok": True}


# ---------------- Customer logins ----------------
LOGIN_FIELDS = {"_id": 0, "id": 1, "email": 1, "role": 1, "active": 1, "invited": 1, "last_login": 1, "created_at": 1}


async def logins_for(kind, **record):
    """The logins of one kind that open this record, as the staff pages show them."""
    return await db.users.find({"role": kind, **record}, LOGIN_FIELDS).to_list(20)


def may_manage_login(user, kind):
    return can(user, "users", "w") or any(can(user, m, "w") for m in MAY_MANAGE.get(kind, ()))


async def customer_logins(c):
    q = [{"customer_id": c["id"]}]
    if c.get("owner"):
        q.append({"owner_id": c["owner"]["id"]})
    if c.get("investor"):
        q.append({"investor_id": c["investor"]["id"]})
    return await db.users.find({"$or": q, "role": {"$in": list(LOGIN_LABEL)}}, LOGIN_FIELDS).to_list(20)


async def login_types(c, user=None):
    """Which customer sign-ins make sense for this person, and why one cannot be made yet."""
    owner = c.get("owner") or await db.owners.find_one({"customer_id": c["id"], "deleted": {"$ne": True}}, {"_id": 0, "id": 1})
    inv = c.get("investor") or await db.investors.find_one({"customer_id": c["id"], "deleted": {"$ne": True}}, {"_id": 0, "id": 1})
    lease = await db.leases.find_one({"customer_id": c["id"]}, {"_id": 0, "id": 1})
    rows = [("tenant", lease, "No lease with us yet"), ("owner", owner, "Not added as an owner yet"),
            ("investor", inv, "Not added as an investor yet"), ("buyer", True, None)]
    return [{"type": k, "ok": bool(ok), "why": None if ok else why} for k, ok, why in rows
            if user is None or may_manage_login(user, k)]


async def create_customer_login(kind, cid, email, user):
    if kind not in LOGIN_LABEL:
        raise HTTPException(422, "Choose the type of login")
    if not may_manage_login(user, kind):
        raise HTTPException(403, f"Your role does not open {LOGIN_LABEL[kind]} logins")
    c = await db.customers.find_one({"id": cid, "deleted": {"$ne": True}, "merged_into": None}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    email = (email or c.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(422, "Add the customer's email address first")
    if not re.match(EMAIL_RE, email):
        raise HTTPException(422, "Enter a valid email address")
    kinds = {t["type"]: t for t in await login_types(c)}
    if not kinds[kind]["ok"]:
        raise HTTPException(422, f"Cannot make a {LOGIN_LABEL[kind]} login: {kinds[kind]['why'].lower()}")
    link = {"customer_id": cid}
    if kind in ("owner", "investor"):
        rec = await db[f"{kind}s"].find_one({"customer_id": cid, "deleted": {"$ne": True}}, {"_id": 0, "id": 1})
        link = {f"{kind}_id": rec["id"]}
    out = await create_account(UserIn(email=email, name=c["name"][:100], role=kind, phone=c.get("phone"), **link), user)
    upd = {"updated_at": now_iso(), **({} if c.get("email") else {"email": email})}
    await db.customers.update_one({"id": cid}, {"$set": upd, "$addToSet": {"types": kind}})
    await audit(user, "customer_login_created", "customers", cid, {"type": kind, "email": email})
    return out


async def customer_login_or_404(c, uid, user):
    """One of this customer's logins, if the member of staff may manage that kind."""
    if not any(x["id"] == uid for x in await customer_logins(c)):
        raise HTTPException(404, "Login not found")
    acc = await db.users.find_one({"id": uid}, {"_id": 0})
    if not may_manage_login(user, acc["role"]):
        raise HTTPException(403, f"Your role does not manage {LOGIN_LABEL[acc['role']]} logins")
    return acc


async def tenant_user_ids(lease):
    if not lease.get("customer_id"):
        return []
    return [u["id"] for u in await db.users.find({"role": "tenant", "customer_id": lease["customer_id"], "active": True},
                                                 {"_id": 0, "id": 1}).to_list(10)]
