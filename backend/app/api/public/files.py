"""Photos on the website and short-lived links to private files."""
import jwt
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.core.audit import audit
from app.core.config import JWT_ALG, JWT_SECRET, UPLOAD_DIR
from app.core.db import db

router = APIRouter()


@router.get("/public/media/{doc_id}")
async def media(doc_id: str):
    d = await db.documents.find_one({"id": doc_id, "public_approved": True}, {"_id": 0})
    if not d or not (UPLOAD_DIR / d["stored_name"]).exists():
        raise HTTPException(404, "Not found")
    return FileResponse(UPLOAD_DIR / d["stored_name"], media_type=d["content_type"],
                        headers={"Cache-Control": "public, max-age=86400"})


@router.get("/files/{token}")
async def serve_file(token: str):
    try:
        p = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        if p.get("typ") != "file":
            raise jwt.InvalidTokenError()
    except jwt.InvalidTokenError:
        raise HTTPException(403, "Link is invalid or expired")
    d = await db.documents.find_one({"id": p["doc"]}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Not found")
    await audit({"id": p["uid"], "name": "", "role": None}, "document_downloaded", "documents", d["id"])
    return FileResponse(UPLOAD_DIR / d["stored_name"], media_type=d["content_type"], filename=d["original_name"])
