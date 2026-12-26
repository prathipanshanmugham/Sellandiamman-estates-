"""The listings on the website, kept in memory: searches, town pages, the sitemap and the pages for search engines all
read from here, so a visitor never waits for the database. Any change to a property clears it at once."""
from app.core.cache import Cache
from app.core.db import db
from app.domain.listings import PROJ, is_public

_cache = Cache(60)
_watchers = []


def changed():
    """Call after any change to a property, a photo or a place name."""
    _cache.clear()
    for clear in _watchers:
        clear()


def also_clear(fn):
    """Other caches built from the listings (pages for search engines) are cleared together with them."""
    _watchers.append(fn)
    return fn


async def listings():
    """Every listing the website may show, newest first."""
    async def load():
        rows = await db.properties.find(is_public(), PROJ).to_list(20000)
        rows.sort(key=lambda p: (p.get("published_at") or "", p["listing_id"]), reverse=True)
        return rows
    return await _cache.fetch("all", load)


async def listing(listing_id):
    return next((p for p in await listings() if p["listing_id"] == listing_id), None)


def _words(p):
    if "_text" not in p:
        p["_text"] = " ".join(str(p.get(k) or "") for k in ("title", "locality", "city", "pincode", "listing_id", "category")).lower().replace("_", " ")
    return p["_text"]


def same(a, b):
    return (a or "").strip().lower() == (b or "").strip().lower()


def search(rows, transaction=None, category=None, city=None, locality=None, pincode=None, min_price=None, max_price=None, bedrooms=None,
           bathrooms=None, min_area=None, max_area=None, furnishing=None, feature=None, q=None, featured=None, ids=None, sort="latest"):
    """Filters and sorts. Prices compare like with like (see comparable). A home with its price on request fits any
    price, and is listed after the ones that show theirs."""
    wanted = {i.strip() for i in ids.split(",") if i.strip()} if ids else None
    kinds = {c for c in (category or "").split(",") if c}
    ways = {t for t in (transaction or "").split(",") if t}  # "rent,lease": both mean moving in without buying
    words = (q or "").lower().split()[:8]
    area_of = (locality or "").strip().lower()
    exact = any(same(p.get("locality"), area_of) for p in rows)  # a locality we know means that one; half a name finds all that fit

    def hidden(p):
        return bool(p.get("price_on_request") or not p.get("compare_price"))

    def fits(p):
        area, price = p.get("area_sqft") or 0, p.get("compare_price") or 0
        return ((wanted is None or p["listing_id"] in wanted)
                and (not ways or p.get("transaction") in ways)
                and (not kinds or p.get("category") in kinds)
                and (not city or same(p.get("city"), city))
                and (not area_of or (same(p.get("locality"), area_of) if exact else area_of in (p.get("locality") or "").lower()))
                and (not pincode or p.get("pincode") == pincode)
                and (hidden(p) or ((min_price is None or price >= min_price) and (max_price is None or price <= max_price)))
                and (not bedrooms or (p.get("bedrooms") or 0) >= bedrooms)
                and (not bathrooms or (p.get("bathrooms") or 0) >= bathrooms)
                and (min_area is None or area >= min_area) and (max_area is None or 0 < area <= max_area)
                and (not furnishing or p.get("furnishing") == furnishing)
                and (not feature or feature in (p.get("amenities") or []))
                and (featured is None or bool(p.get("featured")) == featured)
                and all(w in _words(p) for w in words))

    out = [p for p in rows if fits(p)]
    if sort == "price_asc":
        out.sort(key=lambda p: (hidden(p), p.get("compare_price") or 0))
    elif sort == "price_desc":
        out.sort(key=lambda p: (hidden(p), -(p.get("compare_price") or 0)))
    elif sort == "area_desc":
        out.sort(key=lambda p: -(p.get("area_sqft") or 0))
    elif min_price is not None or max_price is not None:
        out.sort(key=hidden)
    return out


def similar(rows, p, n=3):
    """Homes someone looking at this one may also like: same purpose, then same kind, same town and a close price."""
    def score(x):
        a, b = p.get("compare_price"), x.get("compare_price")
        near = 0 if p.get("price_on_request") or x.get("price_on_request") or not a or not b else max(0.0, 1 - abs(a - b) / max(a, b))
        return (3 * (x.get("category") == p.get("category")) + 2 * same(x.get("city"), p.get("city"))
                + 2 * same(x.get("locality"), p.get("locality")) + 2 * near)
    pool = [x for x in rows if x["listing_id"] != p["listing_id"] and x.get("transaction") == p.get("transaction")]
    return [x for x in sorted(pool, key=score, reverse=True)[:n] if score(x) >= 1]


async def counts():
    """{(town, None): n, (town, locality): n} in small letters."""
    out = {}
    for p in await listings():
        town, loc = (p.get("city") or "").strip().lower(), (p.get("locality") or "").strip().lower()
        for key in ((town, None), (town, loc)):
            out[key] = out.get(key, 0) + 1
    return out
