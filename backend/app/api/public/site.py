"""Website text, branches, places and articles."""
from typing import Optional

from fastapi import APIRouter, HTTPException

from app.domain.site_defaults import LEGAL
from app.services import website
from app.services.site import published

router = APIRouter()


@router.get("/public/settings")
async def public_settings():
    return await website.settings()


@router.get("/public/site")
async def public_site():
    return await website.site()


@router.get("/public/legal/{page}")
async def legal(page: str):
    if page not in LEGAL:
        raise HTTPException(404, "Page not found")
    return {"page": page, "title": LEGAL[page][0], "body": (await published())["legal"][page]}


@router.get("/public/branches")
async def public_branches():
    return await website.branches()


@router.get("/public/locations")
async def public_locations():
    return await website.places()


@router.get("/public/places/{town}")
async def public_town(town: str):
    p = await website.place(town)
    if not p:
        raise HTTPException(404, "Place not found")
    return p


@router.get("/public/places/{town}/{locality}")
async def public_locality(town: str, locality: str):
    p = await website.place(town, locality)
    if not p:
        raise HTTPException(404, "Place not found")
    return p


@router.get("/public/posts")
async def public_posts(category: Optional[str] = None, page: int = 1, limit: int = 9):
    return await website.posts(category, page, limit)


@router.get("/public/posts/{slug}")
async def public_post(slug: str):
    p = await website.post(slug)
    if not p:
        raise HTTPException(404, "Article not found")
    return p
