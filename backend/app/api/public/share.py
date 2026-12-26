"""Link previews for WhatsApp and social apps."""
import html
import json

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.core.config import SITE_URL
from app.core.db import db
from app.documents.pdf import inr_short
from app.domain.listings import PROJ, base_filter

router = APIRouter()


def _preview_html(title, description, image, url):
    e = lambda v: html.escape(str(v or ""), quote=True)  # noqa: E731
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(title)}</title>'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<meta property="og:type" content="website"><meta property="og:site_name" content="Sellandiamman Estates">'
            f'<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(description)}">'
            f'<meta property="og:image" content="{e(image)}"><meta property="og:url" content="{e(url)}">'
            f'<meta name="twitter:card" content="summary_large_image"><link rel="canonical" href="{e(url)}">'
            f'<meta http-equiv="refresh" content="0;url={e(url)}"></head>'
            f'<body><p><a href="{e(url)}">{e(title)}</a></p><script>location.replace({json.dumps(url)})</script></body></html>')


def _abs(u, base):
    if not u:
        return f"{base}/og-image.jpg"
    return u if u.startswith("http") else f"{base}{u}"


@router.get("/share/p/{listing_id}")
async def share_property(listing_id: str, request: Request):
    base = SITE_URL or str(request.base_url).rstrip("/")
    p = await db.properties.find_one({**base_filter(), "listing_id": listing_id}, PROJ)
    if not p:
        return Response(_preview_html("Sellandiamman Estates", "Properties in Erode and Perundurai", f"{base}/og-image.jpg",
                                      f"{base}/properties"), media_type="text/html")
    unit = {"per_month": "/month", "per_night": "/night"}.get(p.get("price_unit"), "")
    price = "Price on request" if p.get("price_on_request") or not p.get("price") else f"{inr_short(p['price'])}{unit}"
    desc = f"{price} · {p.get('locality')}, {p.get('city')}. {(p.get('description_public') or '')[:150]}"
    return Response(_preview_html(f"{p['title']} – {price}", desc, _abs((p.get("images") or [None])[0], base),
                                  f"{base}/properties/{listing_id}"), media_type="text/html",
                    headers={"Cache-Control": "public, max-age=600"})


@router.get("/share/i/{slug}")
async def share_post(slug: str, request: Request):
    base = SITE_URL or str(request.base_url).rstrip("/")
    p = await db.posts.find_one({"slug": slug, "status": "published", "deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        return Response(_preview_html("Insights | Sellandiamman Estates", "Guides and market notes", f"{base}/og-image.jpg",
                                      f"{base}/insights"), media_type="text/html")
    return Response(_preview_html(p["title"], p.get("excerpt") or "", _abs(p.get("cover_image"), base), f"{base}/insights/{slug}"),
                    media_type="text/html", headers={"Cache-Control": "public, max-age=600"})
