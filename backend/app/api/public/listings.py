"""Listings on the website."""
import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from app.core.config import ROOT, SITE_URL, UPLOAD_DIR
from app.core.db import db
from app.core.images import SHARE, sized
from app.core.security import rate_limit
from app.core.settings import get_settings
from app.documents.pdf import inr, make_brochure
from app.domain.listings import price_suffix, public_view
from app.services import catalogue, website
from app.services.properties import media_id

router = APIRouter()
# Website's /public folder, when it sits next to the backend (development); used for sample listing photos in brochures.
STATIC_DIR = Path(os.environ.get("STATIC_DIR") or (ROOT.parent / "frontend" / "public"))


@router.get("/public/properties")
async def search(transaction: Optional[str] = None, category: Optional[str] = None, city: Optional[str] = None, locality: Optional[str] = None,
                 pincode: Optional[str] = None, min_price: Optional[float] = None, max_price: Optional[float] = None, bedrooms: Optional[int] = None,
                 bathrooms: Optional[int] = None, min_area: Optional[float] = None, max_area: Optional[float] = None, furnishing: Optional[str] = None,
                 feature: Optional[str] = None, q: Optional[str] = Query(None, max_length=100), featured: Optional[bool] = None,
                 ids: Optional[str] = Query(None, max_length=2000), sort: str = "latest", page: int = 1, limit: int = 12):
    return await website.search(page, limit, transaction=transaction, category=category, city=city, locality=locality, pincode=pincode, min_price=min_price,
                                max_price=max_price, bedrooms=bedrooms, bathrooms=bathrooms, min_area=min_area, max_area=max_area, furnishing=furnishing,
                                feature=feature, q=q, featured=featured, ids=ids, sort=sort)


@router.get("/public/properties/{listing_id}")
async def detail(listing_id: str):
    p = await website.listing(listing_id)
    if not p:
        raise HTTPException(404, "Listing not found")
    return p


async def _photo_path(p):
    for u in p.get("images") or []:
        if media_id(u):
            d = await db.documents.find_one({"id": media_id(u), "public_approved": True}, {"_id": 0, "stored_name": 1})
            if d and (UPLOAD_DIR / d["stored_name"]).exists():
                return (await sized(d["stored_name"], SHARE))[0]
        elif u.startswith("/images/") and ".." not in u and (STATIC_DIR / u.lstrip("/")).exists():
            return STATIC_DIR / u.lstrip("/")  # sample photos shipped with the website
    return None


def _label(v):
    return str(v).replace("_", " ").title() if v else None


@router.get("/public/properties/{listing_id}/brochure.pdf")
async def brochure(listing_id: str, request: Request):
    rate_limit(request, "brochure", 30, 300)
    p = public_view(await catalogue.listing(listing_id) or {})
    if not p.get("listing_id"):
        raise HTTPException(404, "Listing not found")
    price = f"{inr(p['price']).removesuffix('.00')}{price_suffix(p)}" if p["price"] else "Price on request"
    area = lambda v, d: f"{v:,.{d}f}".rstrip("0").rstrip(".") + f" {p.get('area_unit')}" if v else None  # noqa: E731
    facts = [("Type", _label(p.get("category"))), ("For", _label(p.get("transaction"))), ("Built-up", area(p.get("built_area"), 2)),
             ("Plot / land", area(p.get("plot_area"), 2)), ("Bedrooms", p.get("bedrooms")), ("Bathrooms", p.get("bathrooms")),
             ("Furnishing", _label(p.get("furnishing"))), ("Availability", p.get("availability")), ("Power", p.get("power_supply")),
             ("Loading", p.get("loading_access")), ("Parking", p.get("parking")), ("PIN code", p.get("pincode"))]
    base = SITE_URL or str(request.base_url).rstrip("/")
    pdf = make_brochure(p, await get_settings(), f"{base}/properties/{listing_id}", await _photo_path(p), facts, price)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={listing_id}-brochure.pdf", "Cache-Control": "public, max-age=600"})
