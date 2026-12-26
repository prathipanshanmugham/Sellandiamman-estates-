"""Pages for search engines, sitemap, robots and llms.txt."""
import html
from urllib.parse import parse_qs, unquote, urlparse

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from app.core.db import db
from app.core.settings import get_settings
from app.services.seo import AI_BOTS, LIVE, abs_url, base_url, llms_text, load_shell, places_with_counts, render, resolve, slug
from app.services.site import published

router = APIRouter()


@router.api_route("/seo/page", methods=["GET", "HEAD"])
async def seo_page(request: Request, path: str = "/"):
    shell = load_shell()
    if not shell:
        return Response("Website files not found", status_code=503)
    raw = request.headers.get("x-original-uri") or path
    u = urlparse(raw)
    p = unquote(u.path or "/")
    if len(p) > 300:
        return Response("Not found", status_code=404)
    base = base_url(request)
    s = await get_settings()
    status, title, desc, canon, image, ld, body, robots = await resolve(p, parse_qs(u.query), base)
    page = render(shell, status, title, desc, canon, image, ld, body, robots, base, s.get("name") or "Sellandiamman Estates")
    return HTMLResponse(page, status_code=status, headers={"Cache-Control": "no-cache"})


@router.api_route("/sitemap.xml", methods=["GET", "HEAD"])
async def sitemap(request: Request):
    base = base_url(request)
    site = await published()
    pages = ["", "/properties", "/properties?transaction=sale", "/properties?transaction=rent", "/properties?transaction=lease",
             "/properties?transaction=short_stay", "/services", "/list-property", "/requirement", "/insights", "/about", "/contact", "/faq",
             "/legal/privacy", "/legal/terms", "/legal/disclaimer", "/legal/cookies"]
    pages += [f"/services/{x['slug']}" for x in site["services"]]
    towns = await places_with_counts()
    for t, v in towns.items():
        pages.append(f"/properties-in/{slug(t)}")
        pages += [f"/properties-in/{slug(t)}/{slug(loc)}" for loc, c in v["localities"].items() if loc and c]
    props = await db.properties.find(LIVE, {"_id": 0, "listing_id": 1, "updated_at": 1, "images": 1, "title": 1}).to_list(10000)
    posts = await db.posts.find({"status": "published", "deleted": {"$ne": True}, "audience": {"$ne": "investors"}},
                                {"_id": 0, "slug": 1, "updated_at": 1, "cover_image": 1}).to_list(5000)
    E2 = lambda v: html.escape(str(v), quote=True)  # noqa: E731
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">']
    for u in pages:
        out.append(f"<url><loc>{E2(base + u)}</loc></url>")
    for p in props:
        if not p.get("listing_id"):
            continue
        imgs = "".join(f"<image:image><image:loc>{E2(abs_url(i, base))}</image:loc></image:image>" for i in (p.get("images") or [])[:5])
        lm = f"<lastmod>{(p.get('updated_at') or '')[:10]}</lastmod>" if p.get("updated_at") else ""
        out.append(f"<url><loc>{E2(base)}/properties/{E2(p['listing_id'])}</loc>{lm}{imgs}</url>")
    for p in posts:
        img = f"<image:image><image:loc>{E2(abs_url(p['cover_image'], base))}</image:loc></image:image>" if p.get("cover_image") else ""
        out.append(f"<url><loc>{E2(base)}/insights/{E2(p['slug'])}</loc><lastmod>{(p.get('updated_at') or '')[:10]}</lastmod>{img}</url>")
    out.append("</urlset>")
    return Response("".join(out), media_type="application/xml", headers={"Cache-Control": "public, max-age=3600"})


@router.api_route("/robots.txt", methods=["GET", "HEAD"])
async def robots(request: Request):
    base = base_url(request)
    rules = "Allow: /\nAllow: /s/\nAllow: /api/public/media/\nDisallow: /erp\nDisallow: /owner\nDisallow: /investor\nDisallow: /tenant\nDisallow: /buyer\nDisallow: /login\nDisallow: /shortlist\nDisallow: /api/\n"
    txt = "# Search engines and AI assistants are welcome to read the public pages. Private areas are closed.\n"
    txt += f"# A plain-text summary for AI assistants: {base}/llms.txt\n\nUser-agent: *\n{rules}\n"
    for bot in AI_BOTS:
        txt += f"User-agent: {bot}\n{rules}\n"
    txt += f"Sitemap: {base}/sitemap.xml\n"
    return Response(txt, media_type="text/plain", headers={"Cache-Control": "public, max-age=3600"})


@router.api_route("/llms.txt", methods=["GET", "HEAD"])
async def llms(request: Request):
    return Response(await llms_text(request), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "public, max-age=3600"})


@router.api_route("/llms-full.txt", methods=["GET", "HEAD"])
async def llms_full(request: Request):
    return Response(await llms_text(request, True), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "public, max-age=3600"})
