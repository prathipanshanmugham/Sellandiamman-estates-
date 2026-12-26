"""Listings on the website."""
import os
import re
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from app.core.config import SITE_URL, UPLOAD_DIR
from app.core.db import db
from app.core.security import rate_limit
from app.core.settings import get_settings
from app.documents.pdf import inr, make_brochure
from app.domain.listings import PROJ, SORTS, base_filter, public_view

router = APIRouter()
# Website's /public folder, when it sits next to the backend (development); used for sample listing photos in brochures.
STATIC_DIR = Path(os.environ.get("STATIC_DIR") or (Path(__file__).resolve().parent.parent / "frontend" / "public"))


@router.get("/public/properties")
async def search(transaction: Optional[str] = None, category: Optional[str] = None, city: Optional[str] = None,
                 locality: Optional[str] = None, pincode: Optional[str] = None, min_price: Optional[float] = None,
                 max_price: Optional[float] = None, bedrooms: Optional[int] = None, bathrooms: Optional[int] = None,
                 min_area: Optional[float] = None, max_area: Optional[float] = None, furnishing: Optional[str] = None,
                 feature: Optional[str] = None, q: Optional[str] = None, featured: Optional[bool] = None,
                 ids: Optional[str] = None, sort: str = "latest", page: int = 1, limit: int = 12):
    f = base_filter()
    if ids:  # saved / compared listings
        f["listing_id"] = {"$in": [i.strip()[:30] for i in ids.split(",") if i.strip()][:50]}
    if transaction:
        f["transaction"] = transaction
    if category:
        f["category"] = {"$in": category.split(",")[:10]}
    if city:
        f["city"] = city
    if locality:
        f["locality"] = {"$regex": re.escape(locality[:60]), "$options": "i"}
    if pincode:
        f["pincode"] = pincode[:6]
    if min_price is not None or max_price is not None:
        f["price"] = {k: v for k, v in (("$gte", min_price), ("$lte", max_price)) if v is not None}
    if bedrooms:
        f["bedrooms"] = {"$gte": bedrooms}
    if bathrooms:
        f["bathrooms"] = {"$gte": bathrooms}
    if min_area is not None or max_area is not None:
        rng = {k: v for k, v in (("$gte", min_area), ("$lte", max_area)) if v is not None}
        f["$or"] = [{"built_area": rng}, {"plot_area": rng}]
    if furnishing:
        f["furnishing"] = furnishing
    if feature:
        f["amenities"] = feature
    if featured is not None:
        f["featured"] = featured
    if q:
        rx = {"$regex": re.escape(q[:60]), "$options": "i"}
        f.setdefault("$and", []).append({"$or": [{"title": rx}, {"locality": rx}, {"city": rx}, {"listing_id": rx}]})
    limit = max(1, min(limit, 200))
    page = max(1, page)
    total = await db.properties.count_documents(f)
    items = await db.properties.find(f, PROJ).sort(SORTS.get(sort, SORTS["latest"])).skip((page - 1) * limit) \
        .limit(limit).to_list(limit)
    return {"items": [public_view(i) for i in items], "total": total, "page": page, "limit": limit}


@router.get("/public/properties/{listing_id}")
async def detail(listing_id: str):
    p = await db.properties.find_one({**base_filter(), "listing_id": listing_id}, PROJ)
    if not p:
        raise HTTPException(404, "Listing not found")
    sim = await db.properties.find({**base_filter(), "listing_id": {"$ne": listing_id},
                                    "$or": [{"category": p.get("category")}, {"city": p.get("city")}],
                                    "transaction": p.get("transaction")}, PROJ).limit(3).to_list(3)
    return {"property": public_view(p), "similar": [public_view(s) for s in sim]}


@router.get("/public/localities")
async def localities():
    rows = await db.properties.aggregate([{"$match": base_filter()},
                                          {"$group": {"_id": {"city": "$city", "locality": "$locality"}}}]).to_list(500)
    return sorted([r["_id"] for r in rows], key=lambda x: (x.get("city") or "", x.get("locality") or ""))


@router.get("/public/properties/{listing_id}/brochure.pdf")
async def brochure(listing_id: str, request: Request):
    rate_limit(request, "brochure", 30, 300)
    p = await db.properties.find_one({**base_filter(), "listing_id": listing_id}, PROJ)
    if not p:
        raise HTTPException(404, "Listing not found")
    image_path = None
    for u in p.get("images") or []:
        m = re.match(r"^/api/public/media/([\w-]+)$", u or "")
        if m:
            d = await db.documents.find_one({"id": m.group(1), "public_approved": True}, {"_id": 0})
            if d and (UPLOAD_DIR / d["stored_name"]).exists():
                image_path = UPLOAD_DIR / d["stored_name"]
                break
        elif re.match(r"^/images/[\w.-]+\.(jpg|jpeg|png|webp)$", u or "") and (STATIC_DIR / u.lstrip("/")).exists():
            image_path = STATIC_DIR / u.lstrip("/")  # sample photos shipped with the website (development and preview)
            break
    unit = {"per_month": " / month", "per_night": " / night", "per_sqft": " / sq.ft", "per_acre": " / acre",
            "per_cent": " / cent"}.get(p.get("price_unit"), "")
    price = "Price on request" if p.get("price_on_request") or not p.get("price") else f"{inr(p['price']).removesuffix('.00')}{unit}"
    lab = lambda v: str(v).replace("_", " ").title() if v else None  # noqa: E731
    facts = [("Type", lab(p.get("category"))), ("For", lab(p.get("transaction"))),
             ("Built-up", p.get("built_area") and f"{p['built_area']:,.0f} {p.get('area_unit')}"),
             ("Plot / land", p.get("plot_area") and f"{p['plot_area']:,.2f}".rstrip("0").rstrip(".") + f" {p.get('area_unit')}"),
             ("Bedrooms", p.get("bedrooms")), ("Bathrooms", p.get("bathrooms")), ("Furnishing", lab(p.get("furnishing"))),
             ("Availability", p.get("availability")), ("Power", p.get("power_supply")),
             ("Loading", p.get("loading_access")), ("Parking", p.get("parking")), ("PIN code", p.get("pincode"))]
    base = SITE_URL or str(request.base_url).rstrip("/")
    pdf = make_brochure(p, await get_settings(), f"{base}/properties/{listing_id}", image_path, facts, price)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={listing_id}-brochure.pdf",
                             "Cache-Control": "public, max-age=600"})
