"""Properties: categories, the steps a listing goes through, prices and areas that can be compared, the public pin,
and what the website may show."""
import hashlib
import hmac
import math

from fastapi import HTTPException

from app.core.clock import now_iso, today_str
from app.core.config import JWT_SECRET

# ---------------- Steps ----------------
PROPERTY_FLOW = {
    "draft": ["verification_pending", "inactive"],
    "verification_pending": ["verified", "draft", "inactive"],
    "verified": ["ready_to_market", "inactive"],
    "ready_to_market": ["published", "inactive"],
    "published": ["under_offer", "ready_to_market", "inactive"],
    "under_offer": ["published", "closed", "inactive"],
    "closed": ["archived", "ready_to_market"],
    "inactive": ["draft", "archived"],
    "archived": [],
}
STATUSES = list(PROPERTY_FLOW)


def can_transition(current, target):
    return target in PROPERTY_FLOW.get(current, [])


CATEGORIES = ["residential", "apartment", "villa", "land", "agricultural", "commercial", "shop", "office",
              "industrial", "warehouse", "factory_shed", "other"]
LAND = ("land", "agricultural")
TRANSACTIONS = ["sale", "rent", "lease", "short_stay"]
RESTRICTED_FOR_MARKETING = ["internal_address", "notes_internal", "survey_no", "checkin_instructions",
                            "negotiated_terms", "service_agreement", "owner_id", "geo", "submitted_by", "submitted_name", "owner_match"]

# ---------------- Prices and areas ----------------
AREA_UNITS = {"sq.ft": 1.0, "sq.m": 10.7639, "cents": 435.6, "grounds": 2400.0, "acres": 43560.0}
PRICE_UNITS = {"total": "", "per_month": " / month", "per_night": " / night", "per_sqft": " / sq.ft", "per_acre": " / acre", "per_cent": " / cent"}
PER_AREA = {"per_sqft": 1.0, "per_cent": 435.6, "per_acre": 43560.0}
USUAL_UNIT = {"sale": "total", "rent": "per_month", "lease": "per_month", "short_stay": "per_night"}


def sqft(value, unit):
    return round(float(value) * AREA_UNITS.get(unit or "sq.ft", 1.0), 2) if value else None


def comparable(p):
    """Figures that can be compared between listings: the whole price for a sale, a month's rent (a night for stays),
    and the area in square feet, whatever units were typed."""
    built, plot = sqft(p.get("built_area"), p.get("area_unit")), sqft(p.get("plot_area"), p.get("area_unit"))
    area = (plot or built) if p.get("category") in LAND else (built or plot)
    price, unit = p.get("price"), p.get("price_unit") or "total"
    if price and unit in PER_AREA:
        base = area if unit == "per_sqft" else (plot or area)
        price = round(float(price) / PER_AREA[unit] * base) if base else None
    return {"compare_price": float(price) if price else None, "area_sqft": area}


def price_suffix(p):
    return PRICE_UNITS.get(p.get("price_unit"), "")


# ---------------- The public pin ----------------
PIN_MODES = ("approximate", "exact", "hidden")


def _shift(pid, lat, lng):
    """Moves the pin 150 to 350 m in a direction that stays the same for this property and cannot be worked back."""
    h = hmac.new(JWT_SECRET.encode(), f"pin:{pid}".encode(), hashlib.sha256).digest()
    metres, angle = 150 + h[0] / 255 * 200, int.from_bytes(h[1:3], "big") / 65535 * 2 * math.pi
    return lat + metres * math.cos(angle) / 111320, lng + metres * math.sin(angle) / (111320 * max(0.2, math.cos(math.radians(lat))))


def geo_fields(pid, geo, mode, user=None, source="pin"):
    """Stores the captured point privately and derives the public pin from it."""
    mode = mode if mode in PIN_MODES else "approximate"
    hidden = {"location_public": mode, "public_lat": None, "public_lng": None}
    if not geo or geo.get("lat") in (None, "") or geo.get("lng") in (None, ""):
        return hidden
    try:
        lat, lng = float(geo["lat"]), float(geo["lng"])
    except (TypeError, ValueError):
        raise HTTPException(422, "Location must be a latitude and longitude")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise HTTPException(422, "Location is out of range")
    acc = geo.get("accuracy_m")
    rec = {"lat": round(lat, 6), "lng": round(lng, 6), "accuracy_m": round(float(acc)) if acc not in (None, "") else None,
           "source": geo.get("source") or source, "captured_at": geo.get("captured_at") or now_iso(),
           "captured_by": geo.get("captured_by") or (user["name"] if user else None)}
    if mode == "hidden":
        return {"geo": rec, **hidden}
    plat, plng = (lat, lng) if mode == "exact" else _shift(pid, lat, lng)
    digits = 5 if mode == "exact" else 4
    return {"geo": rec, "location_public": mode, "public_lat": round(plat, digits), "public_lng": round(plng, digits)}


# ---------------- What the website shows ----------------
CARD_FIELDS = ["listing_id", "title", "category", "transaction", "city", "locality", "pincode", "public_lat", "public_lng", "price",
               "price_unit", "price_on_request", "plot_area", "built_area", "area_unit", "bedrooms", "bathrooms", "furnishing", "amenities",
               "availability", "occupancy", "featured", "published_at", "max_guests"]
DETAIL_FIELDS = [*CARD_FIELDS, "description_public", "images", "power_supply", "loading_access", "parking", "video_url"]
PROJ = {"_id": 0, "status": 1, "updated_at": 1, "compare_price": 1, "area_sqft": 1, **{f: 1 for f in DETAIL_FIELDS}}


def is_public():
    """The one rule for what the website shows: published, not withdrawn, checked, with an authorisation still in date."""
    return {"status": {"$in": ["published", "under_offer"]}, "deleted": {"$ne": True}, "listing_id": {"$ne": None},
            "verification.status": {"$ne": "rejected"}, "authorization.expiry": {"$gte": today_str()}}


def _shown(p, fields):
    out = {k: p.get(k) for k in fields if k in p}
    if p.get("price_on_request") or not p.get("price"):
        out.update({"price": None, "price_on_request": True})
    out["status"] = "Under offer" if p.get("status") == "under_offer" else "Available"
    return out


def public_card(p):
    images = p.get("images") or []
    return {**_shown(p, CARD_FIELDS), "images": images[:1], "photos": len(images)}


def public_view(p):
    return _shown(p, DETAIL_FIELDS)
