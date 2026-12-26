"""Time. Moments are stored as UTC text; days and months always mean the calendar in India (IST)."""
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def now():
    return datetime.now(timezone.utc)


def now_iso():
    return now().isoformat()


def today_ist():
    return datetime.now(IST).date()


def today_str():
    return today_ist().isoformat()


def ist_now_str():
    """Now in India as YYYY-MM-DDTHH:MM, the form follow-ups and visits are stored in."""
    return datetime.now(IST).strftime("%Y-%m-%dT%H:%M")


def ist_day(moment):
    """The day in India of a stored UTC moment. Plain dates are returned as they are."""
    if not moment:
        return None
    text = str(moment)
    if len(text) <= 16:  # a date, or an India-time "YYYY-MM-DDTHH:MM"
        return text[:10]
    return datetime.fromisoformat(text).astimezone(IST).date().isoformat()


def _read(text):
    """A stored day or moment; None for what earlier versions let people type there."""
    try:
        return datetime.fromisoformat(str(text))
    except ValueError:
        return None


def say_day(day):
    """2027-01-05 -> 5 Jan 2027, for messages people read."""
    d = _read(str(day)[:10])
    return f"{d.day} {d:%b} {d.year}" if d else str(day)


def say_days(first, last):
    """5 to 8 Jan 2027, or 30 Dec 2026 to 2 Jan 2027."""
    a, b = str(first)[:10], str(last)[:10]
    start = say_day(a)
    cut = start.split(" ")[0] if a[:7] == b[:7] else start.rsplit(" ", 1)[0] if a[:4] == b[:4] else start
    return f"{cut} to {say_day(b)}"


def say_time(moment):
    """2027-01-05T16:00 (India time) -> 5 Jan 2027, 4:00 pm. A day without a time stays a day."""
    d = _read(str(moment)[:16])
    return f"{say_day(moment)}, {d.hour % 12 or 12}:{d:%M} {'am' if d.hour < 12 else 'pm'}" if d and len(str(moment)) > 10 else say_day(moment)


def day_start(day):
    """The UTC moment at which a day starts in India, in the stored form."""
    return datetime.combine(date.fromisoformat(day), datetime.min.time(), IST).astimezone(timezone.utc).isoformat()


def moments_between(frm, to):
    """Mongo condition for stored UTC moments from the start of one day to the end of another (India). None = open."""
    out = {}
    if frm:
        out["$gte"] = day_start(frm)
    if to:
        out["$lt"] = day_start((date.fromisoformat(to) + timedelta(days=1)).isoformat())
    return out or {"$gte": "0000"}


def days_between(frm, to):
    """The same for fields that hold plain dates."""
    out = {}
    if frm:
        out["$gte"] = frm
    if to:
        out["$lte"] = to
    return out or {"$gte": "0000"}


def month_end(month):
    """Last day of YYYY-MM."""
    y, m = int(month[:4]), int(month[5:7])
    return f"{y:04d}-{m:02d}-{monthrange(y, m)[1]:02d}"


def add_month(month, n=1):
    """YYYY-MM moved by n months."""
    k = int(month[:4]) * 12 + int(month[5:7]) - 1 + n
    return f"{k // 12:04d}-{k % 12 + 1:02d}"
