"""Notifications inside the app, and the same by email when a mail server is set up."""
import asyncio
import os
import smtplib
import ssl
from email.message import EmailMessage

from pymongo.errors import DuplicateKeyError

from app.core.access import allowed_branches
from app.core.cache import Cache
from app.core.clock import now_iso
from app.core.config import SITE_URL, logger
from app.core.db import db
from app.core.ids import new_id
from app.core.roles import PORTAL_ROLES
from app.core.settings import get_settings_cached

SMTP = {k: os.environ.get(f"SMTP_{k}", "") for k in ("HOST", "PORT", "USER", "PASSWORD", "FROM", "TLS")}


def email_configured() -> bool:
    return bool(SMTP["HOST"] and SMTP["FROM"])


def _send_email_sync(to, subject, text, html=None):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = SMTP["FROM"], to, subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    port = int(SMTP["PORT"] or 587)
    ctx = ssl.create_default_context()
    if port == 465 or SMTP["TLS"].lower() == "ssl":
        with smtplib.SMTP_SSL(SMTP["HOST"], port, context=ctx, timeout=20) as s:
            if SMTP["USER"]:
                s.login(SMTP["USER"], SMTP["PASSWORD"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(SMTP["HOST"], port, timeout=20) as s:
            if SMTP["TLS"].lower() != "none":
                s.starttls(context=ctx)
            if SMTP["USER"]:
                s.login(SMTP["USER"], SMTP["PASSWORD"])
            s.send_message(msg)


async def send_email(to, subject, text, html=None) -> str:
    """Sends through SMTP when SMTP_HOST/SMTP_FROM are set; otherwise only logs (development)."""
    if not to:
        return "skipped"
    if not email_configured():
        logger.info("[EMAIL-DEV] to=%s subject=%s\n%s", to, subject, text)
        return "dev_logged"
    try:
        await asyncio.to_thread(_send_email_sync, to, subject, text, html)
        return "sent"
    except Exception:
        logger.exception("Email to %s failed", to)
        return "failed"


def _email_body(title, body, link):
    url = f"{SITE_URL}{link}" if link and SITE_URL else ""
    text = f"{title}\n\n{body or ''}\n\n{('Open: ' + url) if url else ''}\n\n— Sellandiamman Estates"
    return text


async def _email_notifications(docs):
    """Sends the notifications by email too, one after the other so a mail server is not flooded."""
    people = {u["id"]: u["email"] async for u in db.users.find({"id": {"$in": [d["user_id"] for d in docs]}, "active": True},
                                                               {"_id": 0, "id": 1, "email": 1})}
    for d in docs:
        status = await send_email(people.get(d["user_id"]), d["title"], _email_body(d["title"], d["body"], d["link"]))
        await db.notifications.update_one({"id": d["id"]}, {"$set": {"email_status": status}})


_tasks = set()


def in_background(coro):
    """Runs something after the answer has been sent (the task is kept until it finishes)."""
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def notify(user_ids, title, body="", link="", dedupe=None, kind="info"):
    """Tells people inside the app. With `dedupe`, the same thing is told to each person only once."""
    docs = []
    for uid in dict.fromkeys(filter(None, user_ids)):
        docs.append({"id": new_id(), "user_id": uid, "title": title, "body": body, "link": link, "kind": kind,
                     "read": False, "created_at": now_iso(), "dedupe_key": f"{dedupe}:{uid}" if dedupe else new_id(),
                     "email_status": "off"})
    if dedupe and docs:
        told = {d["dedupe_key"] async for d in db.notifications.find({"dedupe_key": {"$in": [d["dedupe_key"] for d in docs]}},
                                                                     {"_id": 0, "dedupe_key": 1})}
        docs = [d for d in docs if d["dedupe_key"] not in told]
    new = []
    for d in docs:
        try:
            await db.notifications.insert_one(dict(d))
            new.append(d)
        except DuplicateKeyError:
            continue
    if new and (await get_settings_cached()).get("email_notifications"):
        in_background(_email_notifications(new))


_staff = Cache(20)


async def notify_roles(roles, title, body="", link="", dedupe=None, kind="info", branch_id=None):
    """Tells everyone with these roles. People with branches on their account hear only about their own branches."""
    async def load():
        return await db.users.find({"active": True, "role": {"$nin": PORTAL_ROLES}},
                                   {"_id": 0, "id": 1, "role": 1, "branch_ids": 1}).to_list(1000)
    ids = [u["id"] for u in await _staff.fetch("all", load) if u["role"] in roles
           and (not branch_id or allowed_branches(u) is None or branch_id in u["branch_ids"])]
    await notify(ids, title, body, link, dedupe, kind)
