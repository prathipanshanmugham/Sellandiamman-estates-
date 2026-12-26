"""Short stays: platforms and their commission, price quotes and who gets what."""
from datetime import date, timedelta

from app.domain.money import r2

MAX_NIGHTS = 366  # one booking; a longer stay is a lease
BOOK_AHEAD_DAYS = 730


def calc_shortstay(check_in: date, check_out: date, nightly_rate, discount=0, cleaning_fee=0,
                   platform_fee=0, operating_costs=0, mgmt_fee_pct=0, room_total=None):
    """Who gets what from a stay. room_total is used when nights cost different amounts (weekends, seasons)."""
    nights = (check_out - check_in).days
    if nights <= 0:
        raise ValueError("Check-out must be after check-in")
    if nights > MAX_NIGHTS:
        raise ValueError(f"A stay can be up to {MAX_NIGHTS} nights. Make a lease for anything longer.")
    vals = [nightly_rate, discount, cleaning_fee, platform_fee, operating_costs, mgmt_fee_pct, room_total]
    if any(float(v or 0) < 0 for v in vals):
        raise ValueError("Amounts cannot be below zero")
    if float(mgmt_fee_pct or 0) > 100:
        raise ValueError("Our fee cannot be above 100%")
    room = r2(room_total) if room_total else r2(nights * float(nightly_rate))
    gross = r2(room - float(discount or 0) + float(cleaning_fee or 0))
    if gross < 0:
        raise ValueError("The discount is more than the stay costs")
    if float(platform_fee or 0) > gross:
        raise ValueError("The platform's fee is more than the stay costs")
    return {"nights": nights, "room_revenue": room, "adr": r2(room / nights), "gross": gross,
            **split_money(gross, platform_fee, operating_costs, mgmt_fee_pct)}


def split_money(gross, platform_fee=0, operating_costs=0, mgmt_fee_pct=0):
    """What is left of the guest's money after the platform, our fee and the running costs."""
    net = r2(gross - float(platform_fee or 0))
    fee = r2(net * float(mgmt_fee_pct or 0) / 100)
    return {"platform_fee": r2(platform_fee), "net_after_platform": net, "management_fee": fee, "operating_costs": r2(operating_costs),
            "owner_payout": r2(net - fee - float(operating_costs or 0))}


def ranges_overlap(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end


# key: (label, typical commission % charged to the host). Starting points only - set each channel's real rate.
PLATFORMS = {
    "direct": ("Direct (phone / walk-in)", 0),
    "website": ("Our website", 0),
    "airbnb": ("Airbnb", 15),
    "booking_com": ("Booking.com", 18),
    "agoda": ("Agoda", 18),
    "makemytrip": ("MakeMyTrip", 20),
    "goibibo": ("Goibibo", 20),
    "vrbo": ("Vrbo", 8),
    "expedia": ("Expedia", 18),
    "other": ("Other", 0),
}


def stay_quote(check_in: date, check_out: date, pricing: dict, guests=1):
    """Nightly price for each night from the property's pricing: seasons override weekends override the base rate;
    weekly (7+) and monthly (28+) discounts; extra-guest fee above the included guests."""
    nights = (check_out - check_in).days
    if nights <= 0:
        raise ValueError("Check-out must be after check-in")
    if nights > MAX_NIGHTS:
        raise ValueError(f"A stay can be up to {MAX_NIGHTS} nights")
    base = float(pricing.get("base_rate") or 0)
    if base <= 0:
        raise ValueError("Set a nightly rate for this property first")
    min_n = int(pricing.get("min_nights") or 1)
    if nights < min_n:
        raise ValueError(f"Minimum stay is {min_n} nights")
    weekend = float(pricing.get("weekend_rate") or 0) or base
    seasons = pricing.get("seasons") or []
    rows, d = [], check_in
    for _ in range(nights):
        iso = d.isoformat()
        rate, label = (weekend, "weekend") if d.weekday() in (4, 5) else (base, "base")
        for s in seasons:
            if s.get("start") and s.get("end") and s["start"] <= iso <= s["end"] and float(s.get("rate") or 0) > 0:
                rate, label = float(s["rate"]), s.get("name") or "season"
        rows.append({"night": iso, "rate": r2(rate), "label": label})
        d += timedelta(days=1)
    room = r2(sum(r["rate"] for r in rows))
    disc_pct = float(pricing.get("monthly_discount_pct") or 0) if nights >= 28 else (
        float(pricing.get("weekly_discount_pct") or 0) if nights >= 7 else 0)
    discount = r2(room * disc_pct / 100)
    included = int(pricing.get("included_guests") or 2)
    extra = r2(max(0, int(guests) - included) * float(pricing.get("extra_guest_fee") or 0) * nights)
    cleaning = r2(pricing.get("cleaning_fee") or 0)
    return {"nights": nights, "rows": rows, "room": room, "discount": discount, "discount_pct": disc_pct, "extra_guests": extra,
            "cleaning_fee": cleaning, "total": r2(room - discount + extra + cleaning),
            "avg_rate": r2((room - discount + extra) / nights)}


def each_night(check_in, check_out):
    d, end = date.fromisoformat(check_in), date.fromisoformat(check_out)
    while d < end:
        yield d.isoformat()
        d += timedelta(days=1)


LIVE = ["confirmed", "checked_in", "completed"]  # stays that hold their nights


def default_pricing(p):
    return {"base_rate": p.get("nightly_rate") or p.get("price") or 0, "weekend_rate": None, "cleaning_fee": 0, "min_nights": 1,
            "weekly_discount_pct": 0, "monthly_discount_pct": 0, "included_guests": 2, "extra_guest_fee": 0, "seasons": []}


def pricing_of(p):
    return {**default_pricing(p), **(p.get("stay_pricing") or {})}
