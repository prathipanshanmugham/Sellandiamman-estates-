"""Uploads (checked by content, not just by name; photos lose their hidden data) and short-lived links to private files."""
import asyncio
import re
from datetime import timedelta

import jwt
from fastapi import HTTPException, UploadFile

from app.core.clock import now
from app.core.config import JWT_ALG, JWT_SECRET, UPLOAD_DIR
from app.core.ids import new_id
from app.core.images import clean_photo

LINK_MINUTES = 5

MAGIC = {
    "application/pdf": [b"%PDF"],
    "image/jpeg": [b"\xff\xd8\xff"],
    "image/png": [b"\x89PNG"],
    "image/webp": [b"RIFF"],
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [b"PK"],
}
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
DOC_TYPES = tuple(MAGIC.keys())


async def save_upload(file: UploadFile, allowed=DOC_TYPES, max_bytes=10 * 1024 * 1024):
    data = await file.read()
    ctype = file.content_type or ""
    if ctype not in allowed:
        raise HTTPException(422, f"This kind of file cannot be added ({ctype or 'unknown'}). Use a PDF or a photo (JPG, PNG).")
    if len(data) > max_bytes:
        raise HTTPException(422, f"This file is too big. The limit is {max_bytes // (1024 * 1024)} MB.")
    if not data or not any(data.startswith(m) for m in MAGIC[ctype]):
        raise HTTPException(422, "This file is not what its name says. Save it again as a PDF or a photo.")
    if ctype in IMAGE_TYPES:
        data = await clean_photo(data, ctype)
    stored = new_id()
    await asyncio.to_thread((UPLOAD_DIR / stored).write_bytes, data)
    return {"stored_name": stored, "size": len(data), "content_type": ctype,
            "original_name": re.sub(r"[^\w.\- ]", "_", file.filename or "file")[:120]}


def _link(doc_id, user_id, kind, minutes):
    token = jwt.encode({"doc": doc_id, "uid": user_id, "typ": kind, "exp": now() + timedelta(minutes=minutes)}, JWT_SECRET, algorithm=JWT_ALG)
    return f"/api/files/{token}"


def file_link(doc_id, user_id):
    """A link that opens one document for five minutes."""
    return {"url": _link(doc_id, user_id, "file", LINK_MINUTES), "expires_in": LINK_MINUTES * 60}


def preview_link(doc_id, user_id):
    """A small picture of a photo that is not on the website, for the page the person has open."""
    return _link(doc_id, user_id, "preview", 60)
