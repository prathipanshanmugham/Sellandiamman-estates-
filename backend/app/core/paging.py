"""Lists are sent a page at a time: {items, total, page, limit}."""
from typing import NamedTuple

from fastapi import Query

from app.core.db import db


class Page(NamedTuple):
    page: int
    limit: int


def paging(page: int = Query(1, ge=1, le=100000), limit: int = Query(50, ge=1, le=500)):
    return Page(page, limit)


async def find_page(coll, f, page: Page, fields=None, sort=(("created_at", -1),)):
    """One page from the database, with the total for the same filter."""
    total = await db[coll].count_documents(f)
    skip = (page.page - 1) * page.limit
    items = await db[coll].find(f, {"_id": 0, **(fields or {})}).sort(list(sort)).skip(skip).limit(page.limit).to_list(page.limit) \
        if skip < total else []
    return {"items": items, "total": total, "page": page.page, "limit": page.limit}


def page_of(rows, page: Page):
    """One page of a list already in memory."""
    a = (page.page - 1) * page.limit
    return {"items": rows[a:a + page.limit], "total": len(rows), "page": page.page, "limit": page.limit}
