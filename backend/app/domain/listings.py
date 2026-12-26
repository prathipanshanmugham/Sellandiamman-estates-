"""Property categories, the steps a listing goes through, and what the website may show of it."""
from fastapi import HTTPException

from app.core.clock import now_iso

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


def can_transition(current, target):
    return target in PROPERTY_FLOW.get(current, [])


CATEGORIES = ["residential", "apartment", "villa", "land", "agricultural", "commercial", "shop", "office",
              "industrial", "warehouse", "factory_shed", "other"]
EDITABLE = ["title", "category", "transaction", "ownership_type", "owner_id", "branch_id", "city", "locality",
            "pincode", "internal_address", "public_lat", "public_lng", "survey_no", "plot_area", "built_area",
            "area_unit", "bedrooms", "bathrooms", "furnishing", "amenities", "price", "price_unit", "price_on_request",
            "negotiated_terms", "description_public", "notes_internal", "images", "availability", "occupancy",
            "assigned_agent", "assigned_manager", "source", "service_type", "power_supply", "loading_access",
            "parking", "checkin_instructions", "video_url", "mgmt_fee_pct", "nightly_rate", "max_guests",
            "service_agreement", "geo", "location_public"]
RESTRICTED_FOR_MARKETING = ["internal_address", "notes_internal", "survey_no", "checkin_instructions",
                            "negotiated_terms", "service_agreement", "owner_id", "geo"]
# How precisely the website shows the pin: about 100 m away (default), exactly, or not at all.
PUBLIC_DECIMALS = {"approximate": 3, "exact": 5, "hidden": None}


def geo_fields(geo, mode, user=None, source="pin"):
    """Stores the captured point privately and derives the public pin from it."""
    if not geo or geo.get("lat") in (None, "") or geo.get("lng") in (None, ""):
        return {}
    try:
        lat, lng = float(geo["lat"]), float(geo["lng"])
    except (TypeError, ValueError):
        raise HTTPException(422, "Location must be a latitude and longitude")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise HTTPException(422, "Location is out of range")
    mode = mode if mode in PUBLIC_DECIMALS else "approximate"
    dec = PUBLIC_DECIMALS[mode]
    acc = geo.get("accuracy_m")
    rec = {"lat": round(lat, 6), "lng": round(lng, 6), "accuracy_m": round(float(acc)) if acc not in (None, "") else None,
           "source": geo.get("source") or source, "captured_at": geo.get("captured_at") or now_iso(),
           "captured_by": geo.get("captured_by") or (user["name"] if user else None)}
    return {"geo": rec, "location_public": mode, "public_lat": round(lat, dec) if dec else None,
            "public_lng": round(lng, dec) if dec else None}


PUBLIC_FIELDS = ["listing_id", "title", "description_public", "category", "transaction", "city", "locality", "pincode",
                 "public_lat", "public_lng", "price", "price_unit", "price_on_request", "plot_area", "built_area",
                 "area_unit", "bedrooms", "bathrooms", "furnishing", "amenities", "availability", "occupancy", "images",
                 "featured", "published_at", "power_supply", "loading_access", "parking", "video_url", "max_guests",
                 "status"]
PROJ = {"_id": 0, **{f: 1 for f in PUBLIC_FIELDS}}
SORTS = {"latest": [("published_at", -1)], "price_asc": [("price", 1)], "price_desc": [("price", -1)],
         "area_desc": [("built_area", -1), ("plot_area", -1)]}


def base_filter():
    return {"status": {"$in": ["published", "under_offer"]}, "deleted": {"$ne": True}}


def public_view(p):
    p = {k: p.get(k) for k in PUBLIC_FIELDS if k in p}
    p["status"] = "Under offer" if p.get("status") == "under_offer" else "Available"
    return p
