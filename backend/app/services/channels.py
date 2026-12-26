"""Two-way calendar sync with booking platforms."""
import ipaddress
import socket
from datetime import date
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException

from app.core.clock import now_iso, today_ist
from app.core.config import logger
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify_roles
from app.domain import ical
from app.domain.money import r2
from app.domain.stays import PLATFORMS, calc_shortstay, each_night, pricing_of
from app.services.stays import BookingIn, make_booking, release_nights, reserve_nights

SYSTEM = {"id": None, "name": "Calendar sync", "role": "system"}


def safe_url(url):
    """Calendar links must be public https/http addresses (no internal network addresses)."""
    u = urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise HTTPException(422, "Paste the full calendar link starting with https://")
    try:
        for info in socket.getaddrinfo(u.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise HTTPException(422, "That calendar address is not reachable from the internet")
    except socket.gaierror:
        raise HTTPException(422, "That calendar address could not be found")
    return url


async def reconcile(c, events):
    """Brings a platform's calendar into ours: new reservations become bookings needing guest details, closed dates
    become blocks, dates that moved are moved, reservations that disappeared are cancelled, clashes are flagged."""
    prop = await db.properties.find_one({"id": c["property_id"]}, {"_id": 0})
    if not prop:
        return {"created": 0, "updated": 0, "cancelled": 0, "blocks": 0, "conflicts": 0}
    label = PLATFORMS.get(c["platform"], (c["platform"],))[0]
    today = today_ist().isoformat()
    seen, out = set(), {"created": 0, "updated": 0, "cancelled": 0, "blocks": 0, "conflicts": 0}
    rate = pricing_of(prop)["base_rate"] or prop.get("nightly_rate") or 1
    for e in events:
        if ical.is_ours(e["uid"]) or e["status"] == "CANCELLED" or e["end"] < today:
            continue
        seen.add(e["uid"])
        if ical.is_block(e["summary"]):
            blk = await db.stay_blocks.find_one({"channel_id": c["id"], "uid": e["uid"]}, {"_id": 0})
            if not blk:
                await db.stay_blocks.insert_one({"id": new_id(), "property_id": prop["id"], "start": e["start"], "end": e["end"],
                                                 "reason": "closed_on_platform", "note": f"Closed on {label}", "channel_id": c["id"],
                                                 "uid": e["uid"], "branch_id": prop.get("branch_id"), "created_at": now_iso(),
                                                 "created_by": None})
                out["blocks"] += 1
                # some platforms (e.g. Booking.com) show their own reservations as closed dates: warn if one clashes with ours
                clash = await db.bookings.find_one({"property_id": prop["id"], "status": {"$in": ["confirmed", "checked_in"]},
                                                    "channel_id": {"$ne": c["id"]}, "check_in": {"$lt": e["end"]},
                                                    "check_out": {"$gt": e["start"]}}, {"_id": 0, "id": 1, "code": 1})
                if clash:
                    out["conflicts"] += 1
                    await notify_roles(["shortstay_ops", "branch_manager"], f"Check {label}: {prop['title']}",
                                       f"{label} shows {e['start']} to {e['end']} as taken, but {clash['code']} is booked here. "
                                       f"If {label} sold these nights, one booking has to move.", "/erp/short-stay",
                                       dedupe=f"blkclash:{c['id']}:{e['uid']}", kind="warning", branch_id=prop.get("branch_id"))
            elif (blk["start"], blk["end"]) != (e["start"], e["end"]):
                await db.stay_blocks.update_one({"id": blk["id"]}, {"$set": {"start": e["start"], "end": e["end"]}})
            continue
        b = await db.bookings.find_one({"channel_id": c["id"], "channel_uid": e["uid"]}, {"_id": 0})
        if b:
            if (b["check_in"], b["check_out"]) != (e["start"], e["end"]) and b["status"] in ("confirmed", "conflict"):
                await release_nights(b["id"])
                moved = {**b, "check_in": e["start"], "check_out": e["end"]}
                nights = len(list(each_night(e["start"], e["end"])))
                calc = calc_shortstay(date.fromisoformat(e["start"]), date.fromisoformat(e["end"]), b["nightly_rate"], b.get("discount", 0),
                                      b.get("cleaning_fee", 0), b.get("platform_fee", 0) if nights == b["nights"] else
                                      r2(b["nightly_rate"] * nights * (c.get("commission_pct") or 0) / 100),
                                      b.get("operating_costs", 0), b.get("mgmt_fee_pct", 0))
                status = "confirmed"
                try:
                    await reserve_nights(moved)
                except HTTPException:
                    status = "conflict"
                    out["conflicts"] += 1
                await db.bookings.update_one({"id": b["id"]}, {"$set": {"check_in": e["start"], "check_out": e["end"], **calc,
                                                                         "status": status}, "$push": {"issues": {
                    "at": now_iso(), "by": "Calendar sync", "note": f"Dates changed on {label}: {b['check_in']}–{b['check_out']} → {e['start']}–{e['end']}"}}})
                out["updated"] += 1
            continue
        nights = len(list(each_night(e["start"], e["end"])))
        guest = e["summary"].strip()
        generic = not guest or guest.lower() in ("reserved", "booked", "reservation", "airbnb", label.lower())
        body = BookingIn(property_id=prop["id"], guest_name=f"Guest via {label}" if generic else guest[:120], guest_phone=None,
                         guests=1, check_in=e["start"], check_out=e["end"], nightly_rate=float(rate), platform=c["platform"],
                         platform_fee=r2(float(rate) * nights * float(c.get("commission_pct") or 0) / 100), source_ref=e["uid"][:120],
                         notes=(e["description"] or "")[:500] or None)
        extra = {"channel_id": c["id"], "channel_uid": e["uid"], "needs_details": True, "amounts_estimated": True}
        try:
            await make_booking(body, SYSTEM, "confirmed", "ical", extra)
            out["created"] += 1
        except HTTPException as ex:
            if ex.status_code != 409:
                raise
            bk = await make_booking(body, SYSTEM, "conflict", "ical", extra, check_overlap=False)
            out["conflicts"] += 1
            await notify_roles(["shortstay_ops", "branch_manager", "director"], f"Double booking: {prop['title']}",
                               f"{label} has {e['start']} to {e['end']} ({bk['code']}), which clashes: {ex.detail}",
                               "/erp/short-stay", dedupe=f"conflict:{bk['id']}", kind="warning", branch_id=prop.get("branch_id"))
    # reservations that vanished from the platform's calendar were cancelled there
    async for b in db.bookings.find({"channel_id": c["id"], "source": "ical", "status": {"$in": ["confirmed", "conflict"]},
                                     "check_in": {"$gte": today}}, {"_id": 0}):
        if b.get("channel_uid") not in seen:
            await db.bookings.update_one({"id": b["id"]}, {"$set": {"status": "cancelled", "cancelled_at": now_iso(),
                                                                     "cancel_reason": f"Removed from the {label} calendar"}})
            await release_nights(b["id"])
            out["cancelled"] += 1
            await notify_roles(["shortstay_ops"], f"Cancelled on {label}: {b['code']}", f"{prop['title']} {b['check_in']}",
                               "/erp/short-stay", dedupe=f"ical-cancel:{b['id']}", branch_id=prop.get("branch_id"))
    await db.stay_blocks.delete_many({"channel_id": c["id"], "uid": {"$nin": list(seen)}, "end": {"$gte": today}})
    return out


async def sync_channel(c, text=None):
    try:
        if text is None:
            url = safe_url(c.get("ical_import_url"))
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as h:
                r = await h.get(url, headers={"User-Agent": "SellandiammanEstates-CalendarSync/1.0"})
                r.raise_for_status()
                text = r.text[:3_000_000]
        events = ical.parse(text)
        if "BEGIN:VCALENDAR" not in (text or ""):
            raise ValueError("That link did not return a calendar (.ics)")
        res = await reconcile(c, events)
        await db.stay_channels.update_one({"id": c["id"]}, {"$set": {"last_sync_at": now_iso(), "last_sync_status": "ok",
                                                                    "last_sync_error": None, "last_sync_events": len(events),
                                                                    "last_sync_result": res}})
        return {"ok": True, "events": len(events), **res}
    except (httpx.HTTPError, ValueError, HTTPException) as e:
        msg = getattr(e, "detail", None) or str(e) or e.__class__.__name__
        await db.stay_channels.update_one({"id": c["id"]}, {"$set": {"last_sync_at": now_iso(), "last_sync_status": "failed",
                                                                    "last_sync_error": str(msg)[:300]}})
        return {"ok": False, "error": str(msg)[:300]}


async def sync_all():
    n = 0
    async for c in db.stay_channels.find({"active": {"$ne": False}, "ical_import_url": {"$nin": [None, ""]}}, {"_id": 0}):
        res = await sync_channel(c)
        n += 1
        if not res.get("ok"):
            logger.warning("Calendar sync failed for %s: %s", c.get("id"), res.get("error"))
    return n
