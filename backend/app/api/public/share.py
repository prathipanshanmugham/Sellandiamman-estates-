"""Link previews for WhatsApp and social apps."""
import html
import json

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.services import catalogue
from app.services.posts import live_post
from app.services.seo import base_url, picture, price_text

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


def _answer(*args):
    return Response(_preview_html(*args), media_type="text/html", headers={"Cache-Control": "public, max-age=600"})


@router.get("/share/p/{listing_id}")
async def share_property(listing_id: str, request: Request):
    base, p = base_url(request), await catalogue.listing(listing_id)
    if not p:
        return _answer("Sellandiamman Estates", "Properties in Erode and Perundurai", f"{base}/og-image.jpg", f"{base}/properties")
    text = f"{price_text(p)} · {p.get('locality')}, {p.get('city')}. {(p.get('description_public') or '')[:150]}"
    return _answer(f"{p['title']} – {price_text(p)}", text, picture((p.get("images") or [None])[0], base), f"{base}/properties/{listing_id}")


@router.get("/share/i/{slug}")
async def share_post(slug: str, request: Request):
    base, p = base_url(request), await live_post(slug)
    if not p:
        return _answer("Insights | Sellandiamman Estates", "Guides and market notes", f"{base}/og-image.jpg", f"{base}/insights")
    return _answer(p["title"], p.get("excerpt") or "", picture(p.get("cover_image"), base), f"{base}/insights/{slug}")
