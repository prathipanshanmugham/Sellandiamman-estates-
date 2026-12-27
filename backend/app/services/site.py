"""Website content: cleaning, the published version, first set-up."""
import copy
import re

from app.core.cache import Cache
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id
from app.domain.site_defaults import DEFAULT_SITE, SECTION_TYPES
from app.services import catalogue

KEEP_VERSIONS = 15


def clean_text(v, n=300):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v or ""))[:n]


def clean_image(v):
    """Our own pictures only: the website tells browsers not to load any from elsewhere."""
    v = clean_text(v, 300)
    return v if v.startswith(("/images/", "/api/public/media/")) else ""


def clean(c):
    """Validates and trims everything the editor sends, so the website can trust it. A list that was emptied on
    purpose stays empty; only one that was never edited shows the text we started with."""
    d = copy.deepcopy(DEFAULT_SITE)
    c = c or {}

    def rows(key):
        return [x for x in c[key] if isinstance(x, dict)] if isinstance(c.get(key), list) else DEFAULT_SITE[key]
    h = c.get("hero") or {}
    d["hero"] = {"eyebrow": clean_text(h.get("eyebrow"), 120), "title": clean_text(h.get("title"), 140) or DEFAULT_SITE["hero"]["title"],
                 "subtitle": clean_text(h.get("subtitle"), 300), "image": clean_image(h.get("image")) or DEFAULT_SITE["hero"]["image"],
                 "show_search": bool(h.get("show_search", True))}
    d["announcement"] = clean_text(c.get("announcement"), 200)
    secs, seen = [], set()
    for s in (c.get("sections") or DEFAULT_SITE["sections"])[:30]:
        t = s.get("type")
        if t not in SECTION_TYPES:
            continue
        sid = clean_text(s.get("id") or f"{t}-{new_id()[:6]}", 40)
        if sid in seen:
            sid = f"{sid}-{new_id()[:4]}"
        seen.add(sid)
        out = {"id": sid, "type": t, "visible": bool(s.get("visible", True)), "title": clean_text(s.get("title"), 160),
               "eyebrow": clean_text(s.get("eyebrow"), 60), "subtitle": clean_text(s.get("subtitle"), 300)}
        if t == "text":
            out["body"] = clean_text(s.get("body"), 6000)
        if t == "why":
            out["image"] = clean_image(s.get("image"))
        if t == "stats":
            out["items"] = [{"value": clean_text(i.get("value"), 12), "label": clean_text(i.get("label"), 40)} for i in (s.get("items") or [])[:6] if i.get("value")]
        secs.append(out)
    d["sections"] = secs
    d["services"] = [{"slug": re.sub(r"[^a-z0-9-]", "", clean_text(x.get("slug"), 60).lower()) or f"service-{i}", "title": clean_text(x.get("title"), 80),
                      "summary": clean_text(x.get("summary"), 300), "points": [clean_text(p, 200) for p in (x.get("points") or [])[:10] if str(p).strip()]}
                     for i, x in enumerate(rows("services")[:16]) if x.get("title")]
    d["why"] = [{"title": clean_text(x.get("title"), 80), "body": clean_text(x.get("body"), 300)} for x in rows("why")[:8] if x.get("title")]
    d["faq"] = [{"q": clean_text(x.get("q"), 200), "a": clean_text(x.get("a"), 1200)} for x in rows("faq")[:30] if x.get("q") and x.get("a")]
    a = c.get("about") or {}
    d["about"] = {"title": clean_text(a.get("title"), 120) or DEFAULT_SITE["about"]["title"], "body": clean_text(a.get("body"), 6000) or DEFAULT_SITE["about"]["body"],
                  "image": clean_image(a.get("image")) or DEFAULT_SITE["about"]["image"]}
    d["footer_tagline"] = clean_text(c.get("footer_tagline"), 300) or DEFAULT_SITE["footer_tagline"]
    d["contact_intro"] = clean_text(c.get("contact_intro"), 300)
    d["testimonials"] = [{"quote": clean_text(t.get("quote"), 400), "name": clean_text(t.get("name"), 80)} for t in (c.get("testimonials") or [])[:9] if t.get("quote")]
    seo = c.get("seo") or {}
    d["seo"] = {"title": clean_text(seo.get("title"), 70), "description": clean_text(seo.get("description"), 170)}
    texts = c.get("legal") if isinstance(c.get("legal"), dict) else {}
    d["legal"] = {k: clean_text(texts.get(k), 20000).strip() or DEFAULT_SITE["legal"][k] for k in DEFAULT_SITE["legal"]}
    return d


_cache = Cache(60)
catalogue.also_clear(_cache.clear)


async def published():
    """The website text visitors see."""
    async def load():
        p = await db.site_content.find_one({"id": "published"}, {"_id": 0})
        return clean((p or {}).get("content") or DEFAULT_SITE)
    return await _cache.fetch("published", load)


async def seed_site():
    if not await db.site_content.find_one({"id": "published"}):
        s = await db.settings.find_one({"id": "company"}, {"_id": 0}) or {}
        c = copy.deepcopy(DEFAULT_SITE)
        # carry over what was edited in Settings before the website editor existed
        if s.get("hero_title") and s["hero_title"] != "Property services for Erode & Perundurai":
            c["hero"]["title"] = s["hero_title"]
        if s.get("hero_subtitle"):
            c["hero"]["subtitle"] = s["hero_subtitle"]
        c["announcement"] = s.get("announcement") or ""
        c["testimonials"] = s.get("testimonials") or []
        c["seo"] = {"title": s.get("seo_title") or "", "description": s.get("seo_description") or ""}
        c = clean(c)
        await db.site_content.update_one({"id": "published"}, {"$set": {"content": c, "updated_at": now_iso(), "updated_by": "Setup"}}, upsert=True)
        await db.site_content.update_one({"id": "draft"}, {"$set": {"content": c, "updated_at": now_iso(), "updated_by": "Setup"}}, upsert=True)
