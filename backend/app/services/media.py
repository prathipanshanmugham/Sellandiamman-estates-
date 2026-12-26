"""Which file belongs to a website photo. Remembered for a few minutes; forgotten at once when a photo is approved or taken off."""
import re

from app.core.cache import Cache
from app.core.config import UPLOAD_DIR
from app.core.db import db

MEDIA = "/api/public/media/"
_files = Cache(300, 5000)


def media_id(url):
    m = re.match(rf"^{MEDIA}([\w-]+)", url or "")
    return m.group(1) if m else None


async def public_file(doc_id):
    """The photo's record, or False when it is not (or no longer) on the website."""
    async def load():
        d = await db.documents.find_one({"id": doc_id, "public_approved": True}, {"_id": 0, "stored_name": 1, "content_type": 1})
        return d if d and (UPLOAD_DIR / d["stored_name"]).exists() else False
    return await _files.fetch(doc_id, load)


def forget(*doc_ids):
    for i in doc_ids:
        _files.drop(i)
