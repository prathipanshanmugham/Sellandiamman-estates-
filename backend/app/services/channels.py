"""Two-way calendar sync with booking platforms: reads each platform's calendar (iCal), keeps our bookings and closed
dates in step with it, and flags anything that clashes."""
import asyncio
import ipaddress
import re
import socket
from datetime import date
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import HTTPException

from app.core.clock import now_iso, say_days, today_str
from app.core.config import logger
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify_roles
from app.domain import ical
from app.domain.money import r2
from app.domain.stays import LIVE, PLATFORMS, calc_shortstay, each_night, pricing_of, stay_quote
from app.services.stays import (
    BookingIn,
    check_not_blocked,
    cleaning_task,
    drop_cleaning,
    make_booking,
    move_dates,
    release_nights,
    reserve_nights,
)

SYSTEM = {"id": None, "name": "Calendar sync", "role": "system"}
MAX_BYTES = 3_000_000
# How many syncs in a row a reservation must be missing before it counts as cancelled: calendars drop out for a moment
GONE_AFTER, GONE_AFTER_EMPTY = 2, 4
FAILING_AFTER = 8  # about two hours
ROLES = ["shortstay_ops", "branch_manager"]


def platform_label(key):
    return PLATFORMS.get(key, (key,))[0]


# ---------------- Reading a calendar link ----------------
async def safe_url(url):
    """Calendar links must be public https/http addresses (no internal network addresses)."""
    url = re.sub(r"^webcals?://", "https://", (url or "").strip(), flags=re.I)
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise HTTPException(422, "Paste the full calendar link starting with https://")
    try:
        found = await asyncio.get_running_loop().getaddrinfo(u.hostname, u.port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise HTTPException(422, "That calendar address could not be found")
    for info in found:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise HTTPException(422, "That calendar address is not reachable from the internet")
    return url


async def download(url):
    """The calendar's text. Every address on the way is checked, including the ones a link redirects to."""
    async with httpx.AsyncClient(timeout=20, follow_redirects=False, headers={"User-Agent": "SellandiammanEstates-CalendarSync/1.0"}) as h:
        for _ in range(5):
            url = await safe_url(url)
            async with h.stream("GET", url) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                r.raise_for_status()
                body = bytearray()
                async for part in r.aiter_bytes():
                    body += part
                    if len(body) > MAX_BYTES:
                        raise ValueError("That calendar is too large")
                return body.decode("utf-8", "replace")
    raise ValueError("That link redirects too many times")


# ---------------- Bringing it into ours ----------------
def _reference(e):
    """The platform's reservation number when the calendar has one (Airbnb puts it in a link)."""
    m = re.search(r"/details/([A-Z0-9]{6,20})\b", e["description"])
    return m.group(1) if m else e["uid"][:120]


def _estimate(prop, start, end):
    """What our own prices say the stay is worth, until staff enter the platform's figures."""
    pricing = {**pricing_of(prop), "min_nights": 1}
    try:
        q = stay_quote(date.fromisoformat(start), date.fromisoformat(end), pricing, pricing.get("included_guests") or 1)
        return {"nightly_rate": q["avg_rate"], "room_total": r2(q["room"] - q["discount"])}
    except ValueError:
        return {"nightly_rate": 1.0}


def _money_after_move(b, start, end, commission):
    """A different number of nights is a different price: an estimate again until staff enter the platform's figures."""
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    nights = (e - s).days
    if nights == b["nights"]:
        return {}
    room = r2(b["nightly_rate"] * nights)
    discount, cleaning = min(float(b.get("discount") or 0), room), float(b.get("cleaning_fee") or 0)
    fee = r2((room - discount + cleaning) * commission / 100)
    return {**calc_shortstay(s, e, b["nightly_rate"], discount, cleaning, fee, b.get("operating_costs") or 0, b.get("mgmt_fee_pct") or 0),
            "discount": discount, "room_total": None, "amounts_estimated": True, "needs_details": True}


class Sync:
    """One platform's calendar for one home."""

    def __init__(self, channel, prop, by_hand):
        self.c, self.prop, self.by_hand = channel, prop, by_hand
        self.label, self.today = platform_label(channel["platform"]), today_str()
        self.out = dict.fromkeys(("created", "updated", "cancelled", "blocks", "conflicts", "missing", "skipped"), 0)

    async def tell(self, title, body, dedupe, roles=ROLES):
        await notify_roles(roles, title, body, "/erp/short-stay", dedupe=dedupe, kind="warning", branch_id=self.prop.get("branch_id"))

    async def run(self, events):
        events = [e for e in events if not ical.is_ours(e["uid"]) and e["status"] != "CANCELLED" and e["end"] > self.today]
        uids = [e["uid"] for e in events]
        mine = {"channel_id": self.c["id"]}
        bookings = {b["channel_uid"]: b async for b in db.bookings.find({**mine, "channel_uid": {"$in": uids}}, {"_id": 0})}
        blocks = {k["uid"]: k async for k in db.stay_blocks.find({**mine, "uid": {"$in": uids}}, {"_id": 0})}
        for e in events:
            try:
                if e["uid"] in bookings:
                    await self.known(bookings[e["uid"]], e)
                elif ical.is_block(e["summary"]):
                    await self.closed(blocks.get(e["uid"]), e)
                else:
                    await self.new(e)
            except Exception as ex:  # one odd entry must not stop the rest of the calendar
                self.out["skipped"] += 1
                logger.warning("Calendar entry skipped (%s, %s): %s", self.c["id"], e["uid"][:80], getattr(ex, "detail", None) or ex)
        await self.vanished(uids)
        return self.out

    async def closed(self, block, e):
        if block:
            if (block["start"], block["end"]) != (e["start"], e["end"]):
                await db.stay_blocks.update_one({"id": block["id"]}, {"$set": {"start": e["start"], "end": e["end"]}})
            return
        others = await db.bookings.find({"property_id": self.prop["id"], "status": {"$in": LIVE + ["conflict"]}, "channel_id": {"$ne": self.c["id"]},
                                         "check_in": {"$lt": e["end"]}, "check_out": {"$gt": e["start"]}},
                                        {"_id": 0, "code": 1, "check_in": 1, "check_out": 1, "created_at": 1}).to_list(500)
        if await self.is_echo(e, others):
            return
        await db.stay_blocks.insert_one({"id": new_id(), "property_id": self.prop["id"], "start": e["start"], "end": e["end"],
                                         "reason": "closed_on_platform", "note": f"Closed on {self.label}", "channel_id": self.c["id"], "uid": e["uid"],
                                         "branch_id": self.prop.get("branch_id"), "created_at": now_iso(), "created_by": None})
        self.out["blocks"] += 1
        if others:  # Booking.com, for one, shows its own reservations as closed dates
            self.out["conflicts"] += 1
            await self.tell(f"Check {self.label}: {self.prop['title']}",
                            f"{self.label} shows {e['start']} to {e['end']} as taken, but {others[0]['code']} is booked here. "
                            f"If {self.label} sold these nights, one booking has to move.", f"blkclash:{self.c['id']}:{e['uid']}")

    async def is_echo(self, e, bookings):
        """Platforms repeat the dates they read from our calendar as closed. Keeping those would close the dates for
        ever: each platform would go on repeating the other. An entry is an echo when every night of it was already in
        the calendar this platform last read from us."""
        read_at = self.c.get("last_export_at")
        if not read_at:
            return False
        sent = {n for b in bookings if b["created_at"] < read_at for n in each_night(b["check_in"], b["check_out"])}
        async for k in db.stay_blocks.find({"property_id": self.prop["id"], "channel_id": {"$ne": self.c["id"]}, "start": {"$lt": e["end"]},
                                            "end": {"$gt": e["start"]}, "created_at": {"$lt": read_at}}, {"_id": 0, "start": 1, "end": 1}):
            sent.update(each_night(max(k["start"], e["start"]), min(k["end"], e["end"])))
        return bool(sent) and all(n in sent for n in each_night(max(e["start"], self.today), e["end"]))

    async def new(self, e):
        name = e["summary"].strip()
        generic = len(name) < 2 or name.lower() in ("reserved", "booked", "reservation", "airbnb", self.label.lower())
        body = BookingIn(property_id=self.prop["id"], guest_name=f"Guest via {self.label}" if generic else name[:120], guests=1,
                         check_in=e["start"], check_out=e["end"], platform=self.c["platform"], source_ref=_reference(e),
                         notes=e["description"][:500] or None, **_estimate(self.prop, e["start"], e["end"]))
        extra = {"channel_id": self.c["id"], "channel_uid": e["uid"], "needs_details": True, "amounts_estimated": True}
        try:
            await make_booking(body, SYSTEM, "confirmed", "ical", extra)
            self.out["created"] += 1
        except HTTPException as ex:
            if ex.status_code != 409:
                raise
            bk = await make_booking(body, SYSTEM, "conflict", "ical", extra)
            self.out["conflicts"] += 1
            await self.tell(f"Double booking: {self.prop['title']}", f"{self.label} has {e['start']} to {e['end']} ({bk['code']}), which clashes: {ex.detail}",
                            f"conflict:{bk['id']}", ROLES + ["director"])

    async def known(self, b, e):
        same = (b["check_in"], b["check_out"]) == (e["start"], e["end"])
        if b.get("missing_syncs"):
            await db.bookings.update_one({"id": b["id"]}, {"$set": {"missing_syncs": 0}})
        returned = b["status"] == "cancelled" and b.get("cancelled_by") == "calendar"
        if b["status"] == "conflict" or returned:
            await self.try_again(b, e, same, returned)
        elif b["status"] in ("confirmed", "checked_in") and not same:
            await self.moved(b, e)

    def _dates(self, b, e):
        upd = {"check_in": e["start"], "check_out": e["end"], **_money_after_move(b, e["start"], e["end"], float(self.c.get("commission_pct") or 0))}
        note = f"Dates changed on {self.label}: {say_days(b['check_in'], b['check_out'])} is now {say_days(e['start'], e['end'])}"
        return upd, {"$push": {"issues": {"at": now_iso(), "by": SYSTEM["name"], "note": note}}}

    async def moved(self, b, e):
        upd, note = self._dates(b, e)
        try:
            for night in await move_dates(b, e["start"], e["end"]):
                await db.booking_nights.delete_one({"booking_id": b["id"], "night": night})
        except HTTPException as ex:
            self.out["conflicts"] += 1
            await self.tell(f"Double booking: {self.prop['title']}", f"{b['code']} moved to {e['start']} – {e['end']} on {self.label}, which clashes: {ex.detail}",
                            f"moveclash:{b['id']}:{e['start']}:{e['end']}", ROLES + ["director"])
            if b["status"] == "checked_in":  # the guest is in the home: staff sort it out, nothing changes by itself
                return
            await release_nights(b["id"])
            upd["status"] = "conflict"
        await db.bookings.update_one({"id": b["id"]}, {"$set": upd, **note})
        await db.tasks.update_many({"related_id": b["id"], "kind": "cleaning", "status": {"$ne": "done"}}, {"$set": {"due_date": e["end"]}})
        self.out["updated"] += 1

    async def try_again(self, b, e, same, returned):
        """A clash that has cleared, or a reservation that is back in the platform's calendar."""
        upd, note = ({}, {}) if same else self._dates(b, e)
        if returned:  # put back what the cancellation cleared
            upd = {**_estimate(self.prop, e["start"], e["end"]), **upd}
            money = calc_shortstay(date.fromisoformat(e["start"]), date.fromisoformat(e["end"]), b["nightly_rate"], 0, 0, 0, 0, b.get("mgmt_fee_pct") or 0)
            fee = r2(money["gross"] * float(self.c.get("commission_pct") or 0) / 100)
            upd.update({**calc_shortstay(date.fromisoformat(e["start"]), date.fromisoformat(e["end"]), b["nightly_rate"], 0, 0, fee, 0, b.get("mgmt_fee_pct") or 0),
                        "nightly_rate": b["nightly_rate"], "room_total": None, "amounts_estimated": True, "needs_details": True, "cancelled_by": None,
                        "cancel_reason": None, "cancelled_at": None, "kept_amount": None})
        now = {**b, **upd, "check_in": e["start"], "check_out": e["end"]}
        try:
            await check_not_blocked(b["property_id"], e["start"], e["end"])
            await reserve_nights(now)
            upd["status"] = "confirmed"
        except HTTPException:
            upd["status"] = "conflict"
        if upd == {"status": b["status"]}:
            return
        await db.bookings.update_one({"id": b["id"]}, {"$set": upd, **note})
        self.out["updated"] += 1
        if upd["status"] == "confirmed":
            await cleaning_task(now, SYSTEM)

    async def vanished(self, uids):
        """Reservations no longer in the platform's calendar were cancelled there."""
        empty = 0 if uids else (self.c.get("empty_syncs") or 0) + 1
        self.out["empty_syncs"] = empty
        need = 1 if self.by_hand else GONE_AFTER if uids else GONE_AFTER_EMPTY
        gone = {"channel_id": self.c["id"], "source": "ical", "status": {"$in": ["confirmed", "conflict"]}, "check_in": {"$gt": self.today},
                "channel_uid": {"$nin": uids}}
        for b in await db.bookings.find(gone, {"_id": 0, "issues": 0}).to_list(2000):
            times = (b.get("missing_syncs") or 0) + 1
            if times < need:
                await db.bookings.update_one({"id": b["id"]}, {"$set": {"missing_syncs": times}})
                self.out["missing"] += 1
                continue
            r = await db.bookings.update_one({"id": b["id"], "status": b["status"]}, {"$set": {
                "status": "cancelled", "cancelled_at": now_iso(), "cancelled_by": "calendar", "missing_syncs": 0,
                "cancel_reason": f"Removed from the {self.label} calendar"}})
            if r.modified_count:
                await release_nights(b["id"])
                await drop_cleaning(b["id"])
                self.out["cancelled"] += 1
                await notify_roles(ROLES[:1], f"Cancelled on {self.label}: {b['code']}", f"{self.prop['title']}, {say_days(b['check_in'], b['check_out'])}", "/erp/short-stay",
                                   dedupe=f"ical-cancel:{b['id']}:{now_iso()[:10]}", branch_id=self.prop.get("branch_id"))
        if uids or self.by_hand or empty >= GONE_AFTER_EMPTY:
            await db.stay_blocks.delete_many({"channel_id": self.c["id"], "uid": {"$nin": uids}, "end": {"$gte": self.today}})


async def reconcile(channel, events, by_hand=False):
    prop = await db.properties.find_one({"id": channel["property_id"], "deleted": {"$ne": True}}, {"_id": 0})
    return await Sync(channel, prop, by_hand).run(events) if prop else {}


async def sync_channel(c, text=None):
    """Reads the platform's calendar now (or takes the text of one a person uploaded) and records how it went."""
    by_hand = text is not None
    try:
        if text is None:
            text = await download(c.get("ical_import_url"))
        if "BEGIN:VCALENDAR" not in text:
            raise ValueError("That link did not return a calendar (.ics)")
        events = ical.parse(text)
        res = await reconcile(c, events, by_hand)
        await db.stay_channels.update_one({"id": c["id"]}, {"$set": {
            "last_sync_at": now_iso(), "last_sync_status": "ok", "last_sync_error": None, "last_sync_events": len(events), "last_sync_result": res,
            "empty_syncs": res.get("empty_syncs", 0), "failed_syncs": 0}})
        return {"ok": True, "events": len(events), **res}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, HTTPException) as e:
        msg = str(getattr(e, "detail", None) or e or e.__class__.__name__)[:300]
        failed = (c.get("failed_syncs") or 0) + 1
        await db.stay_channels.update_one({"id": c["id"]}, {"$set": {"last_sync_at": now_iso(), "last_sync_status": "failed", "last_sync_error": msg,
                                                                    "failed_syncs": failed}})
        if failed == FAILING_AFTER:
            await notify_roles(ROLES, f"{platform_label(c['platform'])} calendar has stopped working", f"{c.get('property_title') or ''}: {msg}",
                               "/erp/short-stay", dedupe=f"calfail:{c['id']}:{today_str()}", kind="warning", branch_id=c.get("branch_id"))
        return {"ok": False, "error": msg}


async def sync_all():
    """Every platform's calendar, five at a time."""
    rows = await db.stay_channels.find({"active": {"$ne": False}, "ical_import_url": {"$nin": [None, ""]}}, {"_id": 0}).to_list(5000)
    gate = asyncio.Semaphore(5)

    async def one(c):
        async with gate:
            try:
                res = await sync_channel(c)
                if not res.get("ok"):
                    logger.warning("Calendar sync failed for %s: %s", c["id"], res.get("error"))
            except Exception:
                logger.exception("Calendar sync failed for %s", c["id"])

    await asyncio.gather(*(one(c) for c in rows))
    return len(rows)
