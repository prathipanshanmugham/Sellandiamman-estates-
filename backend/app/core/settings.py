"""Company settings (one record), read on almost every request and therefore cached for half a minute."""
from app.core.cache import Cache
from app.core.db import db

_cache = Cache(30)


async def get_settings_cached():
    async def load():
        return await db.settings.find_one({"id": "company"}, {"_id": 0}) or {"id": "company"}
    return await _cache.fetch("company", load)


async def get_settings():
    """A copy that is safe to change."""
    return dict(await get_settings_cached())


_after = []


def also_clear(fn):
    """Pages built from the settings are cleared together with them."""
    _after.append(fn)


def clear_settings_cache():
    _cache.clear()
    for fn in _after:
        fn()
