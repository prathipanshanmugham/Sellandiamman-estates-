"""Record ids and running numbers (SE-LD-00012, RR-00031 ...)."""
import uuid

from pymongo import ReturnDocument

from app.core.db import db


def new_id():
    return str(uuid.uuid4())


async def next_code(name, prefix, width=4):
    doc = await db.counters.find_one_and_update({"_id": name}, {"$inc": {"seq": 1}}, upsert=True,
                                                return_document=ReturnDocument.AFTER)
    return f"{prefix}{doc['seq']:0{width}d}"
