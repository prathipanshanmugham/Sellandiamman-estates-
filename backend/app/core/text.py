"""Small text helpers used everywhere: phone numbers, safe searches, spreadsheet cells."""
import re

from fastapi import HTTPException

DATE = r"^\d{4}-\d{2}-\d{2}$"
MONTH = r"^\d{4}-\d{2}$"
PHONE_RE = re.compile(r"^(?:\+?91)?0?([6-9]\d{9})$")


def pick(data: dict, allowed):
    return {k: data[k] for k in allowed if k in data}


def given(**filters):
    """Only the filters that were filled in."""
    return {k: v for k, v in filters.items() if v not in (None, "")}


def normalize_phone(raw: str) -> str:
    """Indian mobiles in any common form become +91XXXXXXXXXX; numbers abroad keep their own country code."""
    digits = re.sub(r"[\s\-().]", "", raw or "")
    m = PHONE_RE.match(digits)
    if m:
        return "+91" + m.group(1)
    abroad = re.sub(r"^00", "+", digits)
    if re.fullmatch(r"\+[1-9]\d{7,14}", abroad) and not abroad.startswith("+91"):
        return abroad
    raise HTTPException(422, "Enter a valid 10-digit Indian mobile number, or + and the country code for a number abroad")


def tidy_phones(data, *keys):
    """The phone numbers that were sent, in the stored form; an emptied one becomes None."""
    for k in keys:
        if k in data:
            data[k] = normalize_phone(data[k]) if data[k] else None
    return data


def contains(q, length=60):
    """Case-insensitive 'contains' search on what someone typed (never read as a pattern)."""
    return {"$regex": re.escape(str(q).strip()[:length]), "$options": "i"}


def search(f, q, *fields):
    """Narrows a filter to records in which every word typed is found in one of these fields, in any order.
    A phone number is found however it is written: 98765 43210 or +91 98765-43210."""
    q = str(q or "").strip()[:80]
    number = re.fullmatch(r"(?:\+?91|0)?(\d{4,12})", re.sub(r"[\s\-().]", "", q))
    words = [q] if number else [w for w in q.split() if re.search(r"\w", w)][:6]
    every = [{"$or": [{k: {"$regex": number.group(1)} if number and k.endswith("phone") else contains(w)} for k in fields]} for w in words]
    return {**f, "$and": [*f.get("$and", []), *every]} if every else f


def same_text(value):
    """Matches a name whatever its capitals or outer spaces."""
    return {"$regex": f"^{re.escape((value or '').strip())}$", "$options": "i"}


def csv_cell(v):
    """A value for a CSV file; text that starts like a formula is kept as text so spreadsheet apps don't run it."""
    if isinstance(v, dict):
        v = v.get("expiry") or v.get("name") or ""
    elif isinstance(v, list):
        v = "; ".join(str(x.get("name") if isinstance(x, dict) else x) for x in v)
    v = "" if v is None else v
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t") else v
