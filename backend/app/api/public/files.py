"""Photos on the website and short-lived links to private files."""
import jwt
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.core.audit import audit
from app.core.config import JWT_ALG, JWT_SECRET, UPLOAD_DIR
from app.core.db import db
from app.core.files import IMAGE_TYPES
from app.core.images import SHARE, WIDTHS, pick_width, sized
from app.services.media import public_file

router = APIRouter()
SAFE = {"X-Content-Type-Options": "nosniff"}


@router.get("/public/media/{doc_id}")
async def media(doc_id: str, w: int = 1600, share: bool = False):
    """A website photo, no wider than needed (?w=480). The uploaded original is never sent."""
    d = await public_file(doc_id)
    if not d:
        raise HTTPException(404, "Not found")
    path, ctype = await sized(d["stored_name"], SHARE if share else pick_width(w))
    return FileResponse(path, media_type=ctype or d["content_type"], headers={**SAFE, "Cache-Control": "public, max-age=2592000"})


@router.get("/files/{token}")
async def serve_file(token: str):
    """A private file for someone who was given the link by the app; "preview" links show a small picture only."""
    try:
        p = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        if p.get("typ") not in ("file", "preview"):
            raise jwt.InvalidTokenError()
    except jwt.InvalidTokenError:
        raise HTTPException(403, "This link has expired. Open the document again from the app.")
    d = await db.documents.find_one({"id": p["doc"]}, {"_id": 0})
    if not d or not (UPLOAD_DIR / d["stored_name"]).exists():
        raise HTTPException(404, "Not found")
    if p["typ"] == "preview":
        if d["content_type"] not in IMAGE_TYPES:
            raise HTTPException(404, "Not found")
        path, ctype = await sized(d["stored_name"], WIDTHS[0])
        return FileResponse(path, media_type=ctype or d["content_type"], headers={**SAFE, "Cache-Control": "private, max-age=3600"})
    await audit({"id": p["uid"], "name": "", "role": None}, "document_downloaded", "documents", d["id"])
    return FileResponse(UPLOAD_DIR / d["stored_name"], media_type=d["content_type"], filename=d["original_name"],
                        content_disposition_type="inline", headers={**SAFE, "Cache-Control": "private, no-store"})
