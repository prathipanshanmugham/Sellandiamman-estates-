"""Small text helpers used everywhere: days and months as text, phone numbers, safe searches, spreadsheet cells."""
import csv
import io
import re
from typing import Annotated, Optional

from fastapi import HTTPException
from pydantic import BeforeValidator, StringConstraints

# Only days that exist: 31 in the long months, 30 in the others, 29 February in leap years.
_CENTURY = r"(?:19|20|21)"
_DAY = (rf"(?:{_CENTURY}\d\d-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\d|30)|02-(?:0[1-9]|1\d|2[0-8]))"
        rf"|(?:{_CENTURY}(?:0[48]|[2468][048]|[13579][26])|2000)-02-29)")
_TIME = r"T(?:[01]\d|2[0-3]):[0-5]\d"
DATE, MOMENT, DATE_OR_MOMENT = f"^{_DAY}$", f"^{_DAY}{_TIME}$", f"^{_DAY}(?:{_TIME})?$"
MONTH = rf"^{_CENTURY}\d\d-(?:0[1-9]|1[0-2])$"
WRITTEN = {DATE: "a day that exists, written like 2026-12-31", MONTH: "a month, written like 2026-12",
           MOMENT: "a day and a time, written like 2026-12-31T16:30", DATE_OR_MOMENT: "a day, or a day and a time, written like 2026-12-31T16:30"}
# For what comes with the address of a request
Day, Month = Annotated[str, StringConstraints(pattern=DATE)], Annotated[str, StringConstraints(pattern=MONTH)]
MaybeDay, MaybeMonth = (Annotated[Optional[x], BeforeValidator(lambda v: v or None)] for x in (Day, Month))
PHONE_RE = re.compile(r"^(?:\+?91)?0?([6-9]\d{9})$")


def one_of(*choices):
    """The pattern of a field that takes one of these words. Refusals name them, and AI agents see them."""
    return f"^({'|'.join(choices)})$"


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


def csv_rows(data: bytes, columns, most=3_000_000):
    """The lines of a list saved as CSV by Excel, Google Sheets or a phone: [(line, {column: text})]. `columns`: the ones it
    must have, for the message when they are missing."""
    if len(data) > most:
        raise HTTPException(422, f"This file is too large. Send at most {most // 1_000_000} MB at a time")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", errors="ignore")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:  # Excel's older format
            text = data.decode("cp1252", errors="ignore")
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\n")
    head = text.split("\n", 1)[0]
    try:
        rows = [{(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in row.items() if isinstance(v, str)}
                for row in csv.DictReader(io.StringIO(text), delimiter=max(",;\t", key=head.count))]
    except csv.Error:
        rows = []
    if not rows or not all(c in rows[0] for c in columns):
        raise HTTPException(422, f"This list cannot be read. Save it as CSV; its first line names the columns, among them {' and '.join(columns)}")
    return list(enumerate(rows, start=2))


FOR_EXCEL = "\ufeff"  # first in every CSV file: tells Excel how it is written, so names in Tamil arrive as they are


def csv_cell(v):
    """A value for a CSV file; text that starts like a formula is kept as text so spreadsheet apps don't run it."""
    if isinstance(v, dict):
        v = v.get("expiry") or v.get("name") or ""
    elif isinstance(v, list):
        v = "; ".join(str(x.get("name") if isinstance(x, dict) else x) for x in v)
    v = "" if v is None else v
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t") else v
