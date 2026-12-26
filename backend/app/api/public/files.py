"""Photos on the website and short-lived links to private files."""
import jwt
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.core.audit import audit
from app.core.cache import Cache
from app.core.config import JWT_ALG, JWT_SECRET, UPLOAD_DIR
from app.core.db import db
from app.core.images import SHARE, pick_width, sized

router = APIRouter()
_media = Cache(300, 5000)
SAFE = {"X-Content-Type-Options": "nosniff"}


async def _public_file(doc_id):
    async def load():
        d = await db.documents.find_one({"id": doc_id, "public_approved": True}, {"_id": 0, "stored_name": 1, "content_type": 1})
        return d if d and (UPLOAD_DIR / d["stored_name"]).exists() else False
    return await _media.fetch(doc_id, load)


def forget_media(doc_id):
    _media.drop(doc_id)


@router.get("/public/media/{doc_id}")
async def media(doc_id: str, w: int = 1600, share: bool = False):
    """A website photo, no wider than needed (?w=480). The uploaded original is never sent."""
    d = await _public_file(doc_id)
    if not d:
        raise HTTPException(404, "Not found")
    path, ctype = await sized(d["stored_name"], SHARE if share else pick_width(w))
    return FileResponse(path, media_type=ctype or d["content_type"], headers={**SAFE, "Cache-Control": "public, max-age=2592000"})


@router.get("/files/{token}")
async def serve_file(token: str):
    try:
        p = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        if p.get("typ") != "file":
            raise jwt.InvalidTokenError()
    except jwt.InvalidTokenError:
        raise HTTPException(403, "This link has expired. Open the document again from the app.")
    d = await db.documents.find_one({"id": p["doc"]}, {"_id": 0})
    if not d or not (UPLOAD_DIR / d["stored_name"]).exists():
        raise HTTPException(404, "Not found")
    await audit({"id": p["uid"], "name": "", "role": None}, "document_downloaded", "documents", d["id"])
    return FileResponse(UPLOAD_DIR / d["stored_name"], media_type=d["content_type"], filename=d["original_name"],
                        content_disposition_type="inline", headers={**SAFE, "Cache-Control": "private, no-store"})
