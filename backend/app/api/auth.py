"""Signing in and out, 2-step sign-in, passwords."""
import secrets
from datetime import timedelta
from typing import Optional

import jwt
import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.core.access import current_user, forget_account, forget_session, mfa_required_for, public_user, session_hours
from app.core.audit import audit
from app.core.clock import now, now_iso
from app.core.config import COOKIE_SECURE, JWT_ALG, JWT_SECRET
from app.core.db import db
from app.core.roles import PORTAL_ROLES
from app.core.security import client_ip, hash_password, rate_limit, verify_password
from app.core.settings import get_settings_cached
from app.services.logins import EMAIL_RE, end_sessions, issue_link, set_password, use_link
from app.services.mfa import MFA_ISSUER, check_totp, hash_code, qr_svg

router = APIRouter()


class LoginIn(BaseModel):
    email: str = Field(pattern=EMAIL_RE, max_length=200)
    password: str = Field(min_length=1, max_length=200)
    portal: Optional[str] = Field(None, max_length=20)  # the customer sign-in page used, if any


class MfaLoginIn(BaseModel):
    mfa_token: str = Field(min_length=10, max_length=2000)
    code: str = Field(min_length=6, max_length=20)


class SwitchIn(BaseModel):
    role: str = Field(max_length=20)


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class DisableMfaIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=6, max_length=20)


class ForgotIn(BaseModel):
    email: str = Field(max_length=200)


class ResetIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=8, max_length=200)


class ChangeIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


# ---------------- Sessions ----------------
async def _profile(user):
    """The signed-in person, with the other customer portals their email address opens."""
    others = await db.users.find({"email": user["email"], "active": True, "id": {"$ne": user["id"]}, "role": {"$in": PORTAL_ROLES}},
                                 {"_id": 0, "role": 1}).to_list(5) if user["role"] in PORTAL_ROLES else []
    return {**public_user(user, await get_settings_cached()), "other_portals": [u["role"] for u in others]}


async def _start_session(user, request: Request, response: Response, mfa: bool = False):
    sid = secrets.token_urlsafe(24)
    idle, longest = session_hours(user["role"])
    await db.sessions.insert_one({"sid": sid, "user_id": user["id"], "created_at": now(), "revoked": False,
                                  "expires_at": now() + timedelta(hours=idle), "ip": client_ip(request),
                                  "mfa": mfa, "user_agent": (request.headers.get("user-agent") or "")[:200]})
    token = jwt.encode({"sub": user["id"], "sid": sid, "exp": now() + timedelta(hours=longest)}, JWT_SECRET, algorithm=JWT_ALG)
    response.set_cookie("access_token", token, httponly=True, secure=COOKIE_SECURE, samesite="lax",
                        max_age=longest * 3600, path="/")
    await db.users.update_one({"id": user["id"]}, {"$set": {"last_login": now_iso()}})
    forget_account(user["id"])
    await audit(user, "login", "auth", user["id"], {"mfa": mfa})
    return await _profile(user)


async def _check_attempts(keys):
    for key, limit in keys:
        att = await db.login_attempts.find_one({"identifier": key})
        if att and att["last"] < now() - timedelta(minutes=15):
            await db.login_attempts.delete_one({"identifier": key})
        elif att and att.get("count", 0) >= limit:
            raise HTTPException(429, "Too many wrong tries. Try again in 15 minutes.")


async def _fail(keys):
    for key, _ in keys:
        await db.login_attempts.update_one({"identifier": key}, {"$inc": {"count": 1}, "$set": {"last": now()}},
                                           upsert=True)


def _choose(accounts, portal):
    """Which login to open when an address has several: the page they came from, else the one used last."""
    wanted = [a for a in accounts if a["role"] == portal]
    return (wanted or sorted(accounts, key=lambda a: a.get("last_login") or "", reverse=True))[0]


@router.post("/auth/login")
async def login(body: LoginIn, request: Request, response: Response):
    rate_limit(request, "login", 60, 300)
    email = body.email.strip().lower()
    keys = ((f"{client_ip(request)}:{email}", 5), (f"email:{email}", 20))
    await _check_attempts(keys)
    accounts = await db.users.find({"email": email}).to_list(10)
    known = next((a["password_hash"] for a in accounts if a.get("password_hash")), None)
    if not await verify_password(body.password, known):
        await _fail(keys)
        raise HTTPException(401, "The email address or password is not right")
    accounts = [a for a in accounts if a.get("active")]
    if not accounts:
        raise HTTPException(403, "This login is switched off")
    await db.login_attempts.delete_many({"identifier": {"$in": [k for k, _ in keys]}})
    user = _choose(accounts, body.portal)
    if user.get("mfa_enabled"):
        tok = jwt.encode({"sub": user["id"], "typ": "mfa", "exp": now() + timedelta(minutes=5)}, JWT_SECRET, algorithm=JWT_ALG)
        return {"mfa_required": True, "mfa_token": tok}
    return await _start_session(user, request, response)


@router.post("/auth/mfa/login")
async def mfa_login(body: MfaLoginIn, request: Request, response: Response):
    rate_limit(request, "mfa", 20, 300)
    try:
        p = jwt.decode(body.mfa_token, JWT_SECRET, algorithms=[JWT_ALG])
        if p.get("typ") != "mfa":
            raise jwt.InvalidTokenError()
    except jwt.InvalidTokenError:
        raise HTTPException(401, "That took too long. Please sign in again.")
    keys = ((f"mfa:{p['sub']}", 6),)
    await _check_attempts(keys)
    user = await db.users.find_one({"id": p["sub"], "active": True})
    if not user or not user.get("mfa_enabled"):
        raise HTTPException(401, "Please sign in again.")
    if not check_totp(user.get("mfa_secret"), body.code):
        used = hash_code(body.code)
        r = await db.users.update_many({"email": user["email"], "mfa_recovery": used}, {"$pull": {"mfa_recovery": used}})
        if not r.modified_count:
            await _fail(keys)
            raise HTTPException(401, "That code is not correct. Check the time on your phone and try again.")
        await audit(user, "mfa_recovery_code_used", "auth", user["id"])
    await db.login_attempts.delete_many({"identifier": keys[0][0]})
    return await _start_session(user, request, response, mfa=True)


@router.post("/auth/switch")
async def switch(body: SwitchIn, request: Request, response: Response, user=Depends(current_user)):
    """Opens another customer portal of the same person (same email address) without signing in again."""
    if user["role"] not in PORTAL_ROLES or body.role not in PORTAL_ROLES:
        raise HTTPException(422, "Only customer portals can be switched")
    target = await db.users.find_one({"email": user["email"], "role": body.role, "active": True})
    if not target:
        raise HTTPException(404, "You have no login for that portal")
    sess = await db.sessions.find_one({"sid": user["sid"]}, {"_id": 0, "mfa": 1}) or {}
    if target.get("mfa_enabled") and not sess.get("mfa"):
        raise HTTPException(403, "Sign out and sign in again with your 2-step code to open that portal")
    await db.sessions.update_one({"sid": user["sid"]}, {"$set": {"revoked": True}})
    forget_session(user["sid"])
    return await _start_session(target, request, response, mfa=bool(sess.get("mfa")))


@router.post("/auth/logout")
async def logout(response: Response, user=Depends(current_user)):
    await db.sessions.update_one({"sid": user["sid"]}, {"$set": {"revoked": True}})
    forget_session(user["sid"])
    response.delete_cookie("access_token", path="/")
    await audit(user, "logout", "auth", user["id"])
    return {"ok": True}


@router.get("/auth/me")
async def me(user=Depends(current_user)):
    return await _profile(user)


@router.get("/auth/session")
async def session(request: Request):
    """Like /auth/me, but answers {"user": null} instead of 401 when nobody is signed in (used on page load)."""
    try:
        user = await current_user(request)
    except HTTPException as e:
        if e.detail == "mfa_setup_required":
            raise
        return {"user": None}
    return {"user": await _profile(user)}


@router.get("/auth/sessions")
async def my_sessions(user=Depends(current_user)):
    rows = await db.sessions.find({"user_id": user["id"], "revoked": False, "expires_at": {"$gt": now()}},
                                  {"_id": 0}).sort("created_at", -1).to_list(50)
    return [{"current": s["sid"] == user["sid"], "created_at": s["created_at"].isoformat(), "ip": s.get("ip"),
             "user_agent": s.get("user_agent"), "mfa": s.get("mfa", False)} for s in rows]


# ---------------- 2-step sign-in (codes from an authenticator app) ----------------
async def _secrets(user):
    return await db.users.find_one({"id": user["id"]}, {"_id": 0, "password_hash": 1, "mfa_secret": 1, "mfa_pending_secret": 1,
                                                        "role": 1, "email": 1})


@router.post("/auth/mfa/setup")
async def mfa_setup(user=Depends(current_user)):
    if user.get("mfa_enabled"):
        raise HTTPException(409, "2-step sign-in is already on. Turn it off first to set up a new phone.")
    secret = pyotp.random_base32()
    await db.users.update_one({"id": user["id"]}, {"$set": {"mfa_pending_secret": secret}})
    uri = pyotp.TOTP(secret).provisioning_uri(name=user["email"], issuer_name=MFA_ISSUER)
    return {"secret": secret, "otpauth_uri": uri, "qr_svg": qr_svg(uri)}


@router.post("/auth/mfa/enable")
async def mfa_enable(body: CodeIn, user=Depends(current_user)):
    full = await _secrets(user)
    if not check_totp(full.get("mfa_pending_secret"), body.code):
        raise HTTPException(422, "That code is not correct. Enter the 6-digit code shown in your authenticator app.")
    codes = ["-".join([secrets.token_hex(2).upper(), secrets.token_hex(2).upper()]) for _ in range(8)]
    await db.users.update_many({"email": user["email"]}, {"$set": {
        "mfa_enabled": True, "mfa_secret": full["mfa_pending_secret"], "mfa_enabled_at": now_iso(),
        "mfa_recovery": [hash_code(c) for c in codes]}, "$unset": {"mfa_pending_secret": ""}})
    await db.sessions.update_one({"sid": user["sid"]}, {"$set": {"mfa": True}})
    await end_sessions(user["id"], user["sid"])
    await audit(user, "mfa_enabled", "auth", user["id"])
    return {"ok": True, "recovery_codes": codes}


@router.post("/auth/mfa/disable")
async def mfa_disable(body: DisableMfaIn, user=Depends(current_user)):
    if mfa_required_for(user, await get_settings_cached()):
        raise HTTPException(422, "2-step sign-in is required for your role and cannot be turned off.")
    full = await _secrets(user)
    if not await verify_password(body.password, full.get("password_hash")):
        raise HTTPException(400, "That password is not right")
    if not check_totp(full.get("mfa_secret"), body.code):
        raise HTTPException(400, "That code is not correct")
    await db.users.update_many({"email": user["email"]}, {"$set": {"mfa_enabled": False},
                                                          "$unset": {"mfa_secret": "", "mfa_recovery": ""}})
    forget_account(user["id"])
    await audit(user, "mfa_disabled", "auth", user["id"])
    return {"ok": True}


# ---------------- Passwords ----------------
@router.post("/auth/forgot-password")
async def forgot(body: ForgotIn, request: Request):
    rate_limit(request, "forgot", 5, 900)
    user = await db.users.find_one({"email": body.email.strip().lower(), "active": True}, {"_id": 0})
    if user:
        await issue_link(user, "reset")
    return {"ok": True, "message": "If the account exists, a reset link has been sent."}


@router.post("/auth/reset-password")
async def reset(body: ResetIn, request: Request):
    rate_limit(request, "reset", 10, 900)
    user = await use_link(body.token, body.password)
    await audit({"id": user["id"], "name": "", "role": None}, "password_reset", "users", user["id"])
    return {"ok": True, "portal": user["role"] if user["role"] in PORTAL_ROLES else None}


@router.post("/auth/change-password")
async def change_password(body: ChangeIn, user=Depends(current_user)):
    full = await _secrets(user)
    if not await verify_password(body.current_password, full.get("password_hash")):
        raise HTTPException(400, "Your current password is not right")
    await set_password(user["email"], await hash_password(body.new_password), user["sid"])
    await audit(user, "password_changed", "users", user["id"])
    return {"ok": True}
