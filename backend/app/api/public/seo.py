"""Pages for search engines, sitemap, robots and llms.txt."""
from urllib.parse import unquote, urlparse

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from app.services.seo import base_url, llms_text, page_html, robots_txt, sitemap_xml

router = APIRouter()
HOUR = {"Cache-Control": "public, max-age=3600"}


@router.api_route("/seo/page", methods=["GET", "HEAD"])
async def seo_page(request: Request, path: str = "/"):
    u = urlparse(request.headers.get("x-original-uri") or path)
    wanted = unquote(u.path or "/")
    if len(wanted) > 300:
        return Response("Not found", status_code=404)
    out = await page_html(wanted, u.query[:300], base_url(request))
    if not out:
        return Response("Website files not found", status_code=503)
    return HTMLResponse(out[1], status_code=out[0], headers={"Cache-Control": "no-cache"})


@router.api_route("/sitemap.xml", methods=["GET", "HEAD"])
async def sitemap(request: Request):
    return Response(await sitemap_xml(base_url(request)), media_type="application/xml", headers=HOUR)


@router.api_route("/robots.txt", methods=["GET", "HEAD"])
async def robots(request: Request):
    return Response(robots_txt(base_url(request)), media_type="text/plain", headers=HOUR)


@router.api_route("/llms.txt", methods=["GET", "HEAD"])
async def llms(request: Request):
    return Response(await llms_text(base_url(request)), media_type="text/plain; charset=utf-8", headers=HOUR)


@router.api_route("/llms-full.txt", methods=["GET", "HEAD"])
async def llms_full(request: Request):
    return Response(await llms_text(base_url(request), True), media_type="text/plain; charset=utf-8", headers=HOUR)
