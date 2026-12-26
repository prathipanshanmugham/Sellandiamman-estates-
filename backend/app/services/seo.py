"""Search engines and AI assistants: every public page as real HTML with its text, tags and structured data, the
sitemap and llms.txt. Pages are kept for a minute and made again as soon as something on them changes."""
import html
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlencode

from app.core.cache import Cache
from app.core.clock import ist_day, today_ist
from app.core.config import ROOT, SITE_URL
from app.core.settings import also_clear, get_settings_cached
from app.documents.pdf import inr_short
from app.domain.site_defaults import LEGAL
from app.services import catalogue, website
from app.services.places import all_places, place_slug
from app.services.posts import live_post, live_posts
from app.services.site import published

SHELL_PATHS = [os.environ.get("SITE_SHELL") or "/shell/index.html", str(ROOT.parent / "frontend" / "build" / "index.html")]
_shell = {"path": None, "mtime": 0.0, "text": None}
_pages = Cache(60, 1000)
catalogue.also_clear(_pages.clear)
also_clear(_pages.clear)

TX = {"sale": "for sale", "rent": "for rent", "lease": "for lease", "short_stay": "for short stays"}
PER = {"per_month": " per month", "per_night": " per night", "per_sqft": " per sq.ft", "per_acre": " per acre", "per_cent": " per cent"}
CAT = {"residential": "house", "apartment": "apartment", "villa": "villa", "land": "plot", "agricultural": "agricultural land",
       "commercial": "commercial property", "shop": "shop", "office": "office space", "industrial": "industrial plot",
       "warehouse": "warehouse", "factory_shed": "factory shed", "other": "property"}
PRIVATE = ("/erp", "/owner", "/investor", "/tenant", "/buyer", "/login", "/shortlist")
AI_BOTS = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-User", "Claude-SearchBot", "anthropic-ai",
           "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot-Extended", "Bingbot", "CCBot", "meta-externalagent"]


# ---------------- Small pieces ----------------
def E(v):
    return html.escape(str(v if v is not None else ""), quote=True)


def base_url(request):
    return SITE_URL or str(request.base_url).rstrip("/")


def load_shell():
    for p in SHELL_PATHS:
        try:
            st = os.stat(p)
        except OSError:
            continue
        if _shell["path"] != p or _shell["mtime"] != st.st_mtime:
            _shell.update(path=p, mtime=st.st_mtime, text=Path(p).read_text())
            _pages.clear()
        return _shell["text"]
    return None


def price_text(p):
    if p.get("price_on_request") or not p.get("price"):
        return "Price on request"
    return f"{inr_short(p['price'])}{PER.get(p.get('price_unit'), '')}" + (" (lump sum)" if p.get("transaction") == "lease" and p.get("price_unit") == "total" else "")


def picture(url, base):
    """An address search engines and chat apps can open; website photos as a JPEG of a sensible size."""
    if not url:
        return f"{base}/og-image.jpg"
    if url.startswith("/api/public/media/"):
        return f"{base}{url.split('?')[0]}?share=true"
    return url if url.startswith("http") else f"{base}{url}"


def area_text(p, field):
    v = p.get(field)
    return f"{v:,.2f}".rstrip("0").rstrip(".") + f" {p.get('area_unit') or 'sq.ft'}" if v else None


def card(p):
    bits = [price_text(p), f"{p.get('locality')}, {p.get('city')}", p.get("bedrooms") and f"{p['bedrooms']} bedrooms", area_text(p, "built_area") or area_text(p, "plot_area")]
    return f'<li><a href="/properties/{E(p["listing_id"])}">{E(p["title"])}</a> – {E(" · ".join(b for b in bits if b))}</li>'


def cards(rows):
    return f"<ul>{''.join(card(p) for p in rows)}</ul>"


def crumbs(base, items):
    return {"@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": f"{base}{u}"}
                                                          for i, (n, u) in enumerate(items)]}


def item_list(base, rows):
    return {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{base}/properties/{p['listing_id']}", "name": p["title"]}
                                                     for i, p in enumerate(rows[:40])]}


def questions(rows):
    return {"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q["q"], "acceptedAnswer": {"@type": "Answer", "text": q["a"]}} for q in rows]}


def price_ranges(rows):
    """"3 homes for rent, ₹8,000 to ₹22,000 per month": prices of the same kind only are put together."""
    groups = {}
    for p in rows:
        kind = "lump" if p["transaction"] == "lease" and p.get("price_unit") == "total" else ""
        groups.setdefault((p["transaction"], kind), []).append(p)
    out = []
    for (tx, kind), ps in groups.items():
        prices = sorted(p["compare_price"] for p in ps if p.get("compare_price") and not p.get("price_on_request"))
        text = f"{len(ps)} {'property' if len(ps) == 1 else 'properties'} {TX.get(tx, tx)}" + (" for a lump sum" if kind else "")
        if prices:
            per = "" if kind or tx == "sale" else " a night" if tx == "short_stay" else " a month"
            text += (f" at {inr_short(prices[0])}" if prices[0] == prices[-1] else f", {inr_short(prices[0])} to {inr_short(prices[-1])}") + per
        out.append(text)
    return out


async def places_with_counts():
    """{town: {"count": n, "localities": {name: n}}} for every town on the website."""
    counts, towns = await catalogue.counts(), {}
    for r in await all_places():
        if r.get("active") is False:
            continue
        t = towns.setdefault(r["name"] if r["kind"] == "city" else r["city"], {"count": 0, "localities": {}})
        if r["kind"] == "locality":
            t["localities"][r["name"]] = counts.get((r["city"].lower(), r["name"].lower()), 0)
    for name, t in towns.items():
        t["count"] = counts.get((name.lower(), None), 0)
    return towns


def branches_html(branches, s):
    rows = "".join(f"<li><strong>{E(b['name'])}{' (head office)' if b.get('is_head_office') else ''}</strong>: "
                   f"{E(' · '.join(x for x in (b.get('address'), b.get('phone'), b.get('email')) if x))}</li>" for b in branches if b)
    return f"<h2>Branches</h2><ul>{rows}</ul><p>Office hours: {E(s.get('office_hours'))}</p>"


def md_html(md):
    """Small Markdown to HTML for article text (headings, lists, paragraphs, bold, links)."""
    out, kind = [], None

    def close():
        nonlocal kind
        if kind:
            out.append(f"</{kind}>")
            kind = None
    for line in str(md or "").replace("\r", "").split("\n"):
        t = line.strip()
        if not t:
            close()
            continue
        inline = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", E(t))
        inline = re.sub(r"!\[([^\]]*)\]\(((?:/|https://)[^)\s]+)\)", r'<img src="\2" alt="\1" loading="lazy">', inline)
        inline = re.sub(r"\[([^\]]+)\]\(((?:/|https?://)[^)\s]+)\)", r'<a href="\2">\1</a>', inline)
        head = re.match(r"^(#{2,3})\s+(.*)$", inline)
        item = re.match(r"^(?:[-*]|\d+[.)])\s+(.*)$", inline)
        if head:
            close()
            out.append(f"<h{len(head.group(1))}>{head.group(2)}</h{len(head.group(1))}>")
        elif item:
            want = "ol" if t[0].isdigit() else "ul"
            if kind != want:
                close()
                out.append(f"<{want}>")
                kind = want
            out.append(f"<li>{item.group(1)}</li>")
        else:
            close()
            out.append(f"<p>{inline.removeprefix('&gt; ')}</p>")
    close()
    return "".join(out)


# ---------------- One page ----------------
class Page:
    """Everything a page says about itself. `data` is what the app would have asked the API for."""

    def __init__(self, title, description="", body="", path="/", image=None, ld=(), status=200, robots="index,follow", data=None):
        self.title, self.description, self.body, self.path, self.image = title, description, body, path, image
        self.ld, self.status, self.robots, self.data = list(ld), status, robots, data or {}


def missing(title, body):
    return Page(title, "", body, status=404, robots="noindex,follow")


class Context:
    """What every page needs: the company, the website text, branches and towns."""

    @classmethod
    async def make(cls, base):
        c = cls()
        c.base, c.s, c.site = base, await get_settings_cached(), await published()
        c.branches, c.towns, c.rows = await website.branches(), await places_with_counts(), await catalogue.listings()
        c.name = c.s.get("name") or "Sellandiamman Estates"
        c.where = ", ".join(dict.fromkeys(b["city"] for b in c.branches if b.get("city"))) or "Erode and Perundurai"
        return c

    def company(self):
        base, s = self.base, self.s
        ho = next((b for b in self.branches if b.get("is_head_office")), self.branches[0] if self.branches else {})

        def address(b):
            return {"@type": "PostalAddress", "streetAddress": b.get("address"), "addressLocality": b.get("city"), "postalCode": b.get("pincode"),
                    "addressRegion": "Tamil Nadu", "addressCountry": "IN"}

        def point(b):
            return {"geo": {"@type": "GeoCoordinates", "latitude": b["lat"], "longitude": b["lng"]}} if b.get("lat") and b.get("lng") else {}
        org = {"@type": "RealEstateAgent", "@id": f"{base}/#org", "name": self.name, "legalName": s.get("legal_name"), "url": base, "logo": f"{base}/icon-512.png",
               "image": f"{base}/og-image.jpg", "description": self.site.get("footer_tagline"), "telephone": s.get("phone"), "email": s.get("email"),
               "address": address({**ho, "address": ho.get("address") or s.get("address")}), **point(ho),
               "areaServed": [{"@type": "City", "name": t} for t in self.towns], "parentOrganization": {"@type": "Organization", "name": "Sellandiamman Group"},
               "knowsAbout": ["Residential property", "Commercial leasing", "Industrial sheds near SIPCOT Perundurai", "Property management", "Short-stay holiday homes",
                              "Real estate co-investment", "Tamil Nadu property registration"]}
        social = [v for v in (s.get("social") or {}).values() if v]
        if social:
            org["sameAs"] = social
        if s.get("rera_no"):
            org["identifier"] = {"@type": "PropertyValue", "name": "TNRERA agent registration", "value": s["rera_no"]}
        if self.branches:
            org["department"] = [{"@type": "RealEstateAgent", "@id": f"{base}/contact#{b['id']}", "name": f"{self.name} – {b['name']}", "url": f"{base}/contact",
                                  "telephone": b.get("phone") or s.get("phone"), "email": b.get("email") or s.get("email"), "address": address(b), **point(b),
                                  **({"hasMap": b["gbp_url"]} if b.get("gbp_url") else {})} for b in self.branches]
        web = {"@type": "WebSite", "@id": f"{base}/#site", "url": base, "name": self.name, "inLanguage": "en-IN", "publisher": {"@id": f"{base}/#org"},
               "potentialAction": {"@type": "SearchAction", "target": f"{base}/properties?q={{search_term_string}}", "query-input": "required name=search_term_string"}}
        return [org, web]


# ---------------- Pages ----------------
async def home(c, _path, _query):
    posts, site = (await live_posts())[:6], c.site
    first = [p for p in c.rows if p.get("featured")] + [p for p in c.rows if not p.get("featured")]
    towns = "".join(f'<li><a href="/properties-in/{place_slug(t)}">Properties in {E(t)}</a> ({v["count"]} listed)</li>' for t, v in sorted(c.towns.items()))
    body = (f"<h1>{E(site['hero']['title'])}</h1><p>{E(site['hero']['subtitle'])}</p>"
            f"<p>{E(c.name)} is a real estate services company in Tamil Nadu with branches in {E(c.where)}. "
            "It handles buying, selling, renting and leasing of homes, plots, shops, offices, warehouses and factory sheds; "
            "property management for resident and NRI owners; short-stay homes listed on Airbnb, Booking.com, MakeMyTrip and Agoda; "
            "and co-investment in rental and land projects.</p>"
            f"<h2>Latest properties</h2>{cards(first[:24])}<h2>Properties by town</h2><ul>{towns}</ul><h2>Services</h2><ul>"
            + "".join(f'<li><a href="/services/{E(x["slug"])}">{E(x["title"])}</a>: {E(x["summary"])}</li>' for x in site["services"]) + "</ul>"
            + branches_html(c.branches, c.s)
            + ("<h2>Guides</h2><ul>" + "".join(f'<li><a href="/insights/{E(x["slug"])}">{E(x["title"])}</a></li>' for x in posts) + "</ul>" if posts else ""))
    seo = site.get("seo") or {}
    return Page(seo.get("title") or f"Property services in {c.where}", seo.get("description") or
                f"Verified homes, plots, shops, offices, warehouses and factory sheds for sale, rent and lease in {c.where}. "
                "Property management, short stays and co-investment.", body, data={
                    "/public/locations": await website.places(), "/public/posts?limit=3": await website.posts(limit=3),
                    "/public/properties?featured=true&limit=6": await website.search(limit=6, featured=True), "/public/properties?limit=6": await website.search(limit=6)})


async def listing(c, path, _query, listing_id):
    full = await website.listing(listing_id)
    if not full:
        return missing("Listing not available", "<h1>Listing not available</h1><p>This property may have been sold, rented or withdrawn. "
                                                "<a href='/properties'>Browse properties</a></p>")
    p, url, kind = full["property"], f"{c.base}{path}", CAT.get(full["property"].get("category"), "property")
    raw = await catalogue.listing(listing_id)
    pictures, open_ = [picture(u, c.base) for u in p.get("images") or []], p["status"] == "Available"
    where = {"address": {"@type": "PostalAddress", "addressLocality": p.get("locality"), "addressRegion": "Tamil Nadu", "postalCode": p.get("pincode"), "addressCountry": "IN"}}
    if p.get("public_lat") and p.get("public_lng"):
        where["geo"] = {"@type": "GeoCoordinates", "latitude": p["public_lat"], "longitude": p["public_lng"]}
    if p.get("bedrooms"):
        where["numberOfRooms"] = p["bedrooms"]
    if raw.get("area_sqft"):
        where["floorSize"] = {"@type": "QuantitativeValue", "value": raw["area_sqft"], "unitText": "sq.ft"}
    ld = {"@type": "RealEstateListing", "@id": f"{url}#listing", "name": p["title"], "url": url, "description": p.get("description_public"),
          "datePosted": ist_day(p.get("published_at")), "image": pictures, "about": {"@type": "Accommodation" if p.get("bedrooms") else "Place", "name": p["title"], **where},
          "provider": {"@id": f"{c.base}/#org"}}
    if p["price"]:
        ld["offers"] = {"@type": "Offer", "price": p["price"], "priceCurrency": "INR", "availability": f"https://schema.org/{'InStock' if open_ else 'LimitedAvailability'}",
                        "businessFunction": f"http://purl.org/goodrelations/v1#{'Sell' if p['transaction'] == 'sale' else 'LeaseOut'}"}
    facts = [("Listing ID", listing_id), ("Type", kind), ("For", TX.get(p["transaction"])), ("Price", price_text(p)), ("Locality", f"{p['locality']}, {p['city']}"),
             ("PIN", p.get("pincode")), ("Bedrooms", p.get("bedrooms")), ("Bathrooms", p.get("bathrooms")), ("Built-up area", area_text(p, "built_area")),
             ("Plot / land area", area_text(p, "plot_area")), ("Furnishing", (p.get("furnishing") or "").replace("_", " ")), ("Power", p.get("power_supply")),
             ("Access", p.get("loading_access")), ("Parking", p.get("parking")), ("Status", p["status"])]
    town = f"/properties-in/{place_slug(p['city'])}"
    body = (f"<nav><a href='/'>Home</a> / <a href='{town}'>{E(p['city'])}</a> / {E(listing_id)}</nav>"
            f"<h1>{E(p['title'])}</h1><p><strong>{E(price_text(p))}</strong> · {E(kind)} {E(TX.get(p['transaction'], ''))} in {E(p['locality'])}, {E(p['city'])}</p>"
            f"<p>{E(p.get('description_public'))}</p><h2>Key details</h2><dl>" + "".join(f"<dt>{E(k)}</dt><dd>{E(v)}</dd>" for k, v in facts if v) + "</dl>"
            + (f"<h2>Features</h2><ul>{''.join(f'<li>{E(a)}</li>' for a in p['amenities'])}</ul>" if p.get("amenities") else "")
            + "".join(f'<img src="{E(u)}" alt="{E(p["title"])} photo {i + 1}" width="640" loading="lazy">' for i, u in enumerate((p.get("images") or [])[:3]))
            + f"<p>Listed by {E(c.name)}. Call {E(c.s.get('phone'))} or enquire on this page. Details are provided by the owner and subject to verification.</p>"
            + (f"<h2>Similar properties</h2>{cards(full['similar'])}" if full["similar"] else ""))
    about = f"{p['title']} {TX.get(p['transaction'], '')} in {p['locality']}, {p['city']}: {price_text(p)}. {(p.get('description_public') or '')[:140]}"
    return Page(f"{p['title']}, {p['locality']} – {price_text(p)}", about[:300], body, path, pictures[0] if pictures else None,
                [ld, crumbs(c.base, [("Home", "/"), (p["city"], town), (p["title"], path)])], data={f"/public/properties/{listing_id}": full})


async def place(c, path, _query, town_slug, loc_slug=None):
    town = next((t for t in c.towns if place_slug(t) == town_slug), None)
    loc = next((x for x in c.towns[town]["localities"] if place_slug(x) == loc_slug), None) if town and loc_slug else None
    if not town or (loc_slug and not loc):
        return missing("Place not found", "<h1>Place not found</h1><p><a href='/properties'>Browse properties</a></p>")
    rows = [p for p in c.rows if catalogue.same(p.get("city"), town) and (not loc or catalogue.same(p.get("locality"), loc))]
    where, n = f"{loc}, {town}" if loc else town, f"{len(rows)} verified {'property' if len(rows) == 1 else 'properties'}"
    info = next((r for r in await all_places() if r["kind"] == ("locality" if loc else "city") and r["name"] == (loc or town) and r["city"] == town), {})
    facts, branch, phone = price_ranges(rows), next((b for b in c.branches if catalogue.same(b.get("city"), town)), None), c.s.get("phone")
    faq = [{"q": f"How many properties are listed in {where}?", "a": f"As of {today_ist().strftime('%d %B %Y')}, {c.name} lists {n} in {where}" + (f": {'; '.join(facts)}." if facts else ".")},
           {"q": f"Who can help me buy, rent or lease property in {where}?", "a": f"{c.name}{' has a branch in ' + town if branch else ' covers ' + where} and can arrange site visits, "
            f"verify documents and handle rental agreements." + (f" Call {phone}." if phone and "00000" not in phone else "")},
           {"q": f"Can I list my property in {where} with {c.name}?", "a": "Yes. Submit it on the 'List your property' page; the team verifies ownership and agrees terms in writing before publishing."}]
    up = f"/properties-in/{place_slug(town)}"
    inside = "".join(f'<li><a href="{up}/{place_slug(x)}">{E(x)}</a> ({k})</li>' for x, k in sorted(c.towns[town]["localities"].items()))
    intro = info.get("intro") or f"Homes, plots, shops, offices and industrial spaces for sale, rent and lease in {where}, verified by {c.name}."
    body = (f"<nav><a href='/'>Home</a> / <a href='{up}'>{E(town)}</a>{' / ' + E(loc) if loc else ''}</nav><h1>Properties in {E(where)}</h1><p>{E(intro)}</p>"
            + (f"<p>{E('; '.join(facts))}.</p>" if facts else "<p>No listings right now. Post your requirement and we will tell you when one comes up.</p>")
            + cards(rows[:60]) + (f"<h2>Localities</h2><ul>{inside}</ul>" if inside and not loc else "")
            + "<h2>Questions</h2>" + "".join(f"<h3>{E(q['q'])}</h3><p>{E(q['a'])}</p>" for q in faq) + (branches_html([branch], c.s) if branch else ""))
    return Page(f"Property in {where} – sale, rent & lease", f"{n} in {where}: homes, plots, shops, offices and sheds. {'; '.join(facts)}"[:300], body, path,
                ld=[crumbs(c.base, [("Home", "/"), (town, up), *([(loc, path)] if loc else [])]), questions(faq), item_list(c.base, rows)],
                data={"/public/locations": await website.places()})


async def search(c, _path, query):
    tx, city = (query.get("transaction") or [None])[0], (query.get("city") or [None])[0]
    tx = tx if tx in TX else None
    city = next((t for t in c.towns if catalogue.same(t, city)), None) if city else None
    rows = catalogue.search(c.rows, transaction=tx, city=city)
    label = f"Properties {TX.get(tx, 'for sale, rent and lease')} in {city or c.where}"
    canonical = "/properties" + (f"?transaction={tx}" if tx and not city else "") if not city or tx else f"/properties-in/{place_slug(city)}"
    return Page(label, f"Search verified listings {TX.get(tx, 'for sale, rent and lease')} across {city or c.where}.", f"<h1>{E(label)}</h1>{cards(rows[:80])}",
                canonical, ld=[item_list(c.base, rows)], data={"/public/locations": await website.places()})


async def services(c, _path, _query):
    items = "".join(f'<li><a href="/services/{E(x["slug"])}">{E(x["title"])}</a>: {E(x["summary"])}</li>' for x in c.site["services"])
    return Page("Services", f"Brokerage, rentals, property management, NRI services, short stays, commercial leasing and co-investment in {c.where}.",
                f"<h1>Services</h1><ul>{items}</ul>", "/services")


async def service(c, path, _query, slug):
    x = next((x for x in c.site["services"] if x["slug"] == slug), None)
    if not x:
        return missing("Service not found", "<h1>Service not found</h1><p><a href='/services'>All services</a></p>")
    ld = [{"@type": "Service", "name": x["title"], "description": x["summary"], "provider": {"@id": f"{c.base}/#org"},
           "areaServed": [{"@type": "City", "name": t} for t in c.towns]}, crumbs(c.base, [("Home", "/"), ("Services", "/services"), (x["title"], path)])]
    points = "".join(f"<li>{E(pt)}</li>" for pt in x["points"])
    return Page(x["title"], x["summary"], f"<h1>{E(x['title'])}</h1><p>{E(x['summary'])}</p><ul>{points}</ul><p>Available in {E(c.where)}. Call {E(c.s.get('phone'))}.</p>", path, ld=ld)


async def insights(c, _path, _query):
    rows = await live_posts()
    items = "".join(f'<li><a href="/insights/{E(p["slug"])}">{E(p["title"])}</a> – {E(p.get("excerpt"))}</li>' for p in rows)
    return Page("Insights: property guides and market notes", f"Guides and market updates for property in {c.where}.", f"<h1>Insights</h1><ul>{items}</ul>", "/insights",
                data={"/public/posts?limit=12": await website.posts(limit=12)})


async def article(c, path, _query, slug):
    p = await live_post(slug)
    if not p:
        return missing("Article not found", "<h1>Article not found</h1><p><a href='/insights'>All articles</a></p>")
    cover = picture(p.get("cover_image"), c.base)
    ld = [{"@type": "BlogPosting", "headline": p["title"], "description": p.get("excerpt"), "datePublished": p.get("published_at"), "dateModified": p.get("updated_at"),
           "author": {"@type": "Person", "name": p.get("author_name")}, "publisher": {"@id": f"{c.base}/#org"}, "image": cover, "mainEntityOfPage": f"{c.base}{path}",
           "keywords": ", ".join(p.get("tags") or [])}, crumbs(c.base, [("Home", "/"), ("Insights", "/insights"), (p["title"], path)])]
    body = f"<article><h1>{E(p['title'])}</h1><p><em>{E(ist_day(p.get('published_at')))} · {E(p.get('author_name'))}</em></p>{md_html(p.get('body'))}</article>"
    return Page(p.get("seo_title") or p["title"], p.get("seo_description") or p.get("excerpt") or "", body, path, cover, ld, data={f"/public/posts/{slug}": await website.post(slug)})


async def about(c, _path, _query):
    a = c.site["about"]
    return Page("About us", re.sub(r"[#*\n]+", " ", a["body"])[:160], f"<h1>{E(a['title'])}</h1>{md_html(a['body'])}{branches_html(c.branches, c.s)}", "/about",
                picture(a.get("image"), c.base), [{"@type": "AboutPage", "url": f"{c.base}/about", "about": {"@id": f"{c.base}/#org"}}])


async def contact(c, _path, _query):
    return Page("Contact us", f"Branches in {c.where}. {c.site.get('contact_intro') or ''}", f"<h1>Contact us</h1>{branches_html(c.branches, c.s)}", "/contact",
                ld=[{"@type": "ContactPage", "url": f"{c.base}/contact", "about": {"@id": f"{c.base}/#org"}}])


async def faq_page(c, _path, _query):
    rows = c.site["faq"]
    return Page("Frequently asked questions", "Answers about listings, brokerage, verification, NRI services, short stays and investing.",
                "<h1>Frequently asked questions</h1>" + "".join(f"<h2>{E(q['q'])}</h2><p>{E(q['a'])}</p>" for q in rows), "/faq", ld=[questions(rows)] if rows else [])


async def legal(c, path, _query, page):
    if page not in LEGAL:
        return missing("Page not found", "<h1>Page not found</h1>")
    title, text = LEGAL[page][0], c.site["legal"][page]
    return Page(title, f"{title} of {c.name}.", f"<h1>{E(title)}</h1>{md_html(text)}", path, data={f"/public/legal/{page}": {"page": page, "title": title, "body": text}})


async def requirement(c, _path, _query):
    text = f"Tell us the home, plot, shop, office or factory shed you need in {c.where}; we match it with verified listings."
    return Page("Post your requirement", text, f"<h1>Post your requirement</h1><p>{E(text)}</p>", "/requirement")


async def list_property(_c, _path, _query):
    text = "Owners can submit a property for sale, rent, lease or short stays; we verify ownership before publishing."
    return Page("List your property", text, f"<h1>List your property</h1><p>{E(text)}</p>", "/list-property")


ROUTES = [(re.compile(f"^{p}$"), make) for p, make in (
    ("/", home), (r"/properties", search), (r"/properties/([\w-]{3,30})", listing), (r"/properties-in/([a-z0-9-]+)(?:/([a-z0-9-]+))?", place), (r"/services", services),
    (r"/services/([a-z0-9-]+)", service), (r"/insights", insights), (r"/insights/([a-z0-9-]+)", article), (r"/about", about), (r"/contact", contact), (r"/faq", faq_page),
    (r"/legal/([a-z]+)", legal), (r"/requirement", requirement), (r"/list-property", list_property))]


# ---------------- Putting it together ----------------
def render(shell, page, c):
    """The website's own index.html with this page's tags, text and data in it. Text from people goes in as it is: it
    is never read as a pattern, whatever characters it holds."""
    full = page.title if c.name in page.title else f"{page.title} | {c.name}"
    url, image = f"{c.base}{page.path}" if page.path != "/" else f"{c.base}/", page.image or f"{c.base}/og-image.jpg"
    metas = [("name", "description", page.description), ("name", "robots", page.robots), ("property", "og:type", "website"), ("property", "og:site_name", c.name),
             ("property", "og:title", full), ("property", "og:description", page.description), ("property", "og:url", url), ("property", "og:image", image),
             ("property", "og:locale", "en_IN"), ("name", "twitter:card", "summary_large_image"), ("name", "geo.region", "IN-TN")]
    head = (f"<title>{E(full)}</title><link rel=\"canonical\" href=\"{E(url)}\">" + "".join(f'<meta {k}="{n}" content="{E(v)}">' for k, n, v in metas)
            + f"<link rel=\"alternate\" type=\"text/plain\" title=\"LLM summary\" href=\"{E(c.base)}/llms.txt\">")

    def script(kind, sid, value):
        text = json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
        return f'<script type="{kind}" id="{sid}">{text}</script>'
    if page.ld:
        head += script("application/ld+json", "ssr-jsonld", {"@context": "https://schema.org", "@graph": page.ld})
    out = re.sub(r"<title>.*?</title>", "", shell, count=1, flags=re.S)
    out = re.sub(r"<meta\s+(?:name|property)=\"(?:description|robots|og:[a-z:_]+|twitter:[a-z]+)\"[^>]*>", "", out)
    out = out.replace("</head>", f"{head}</head>", 1)
    text = f'<div id="ssr" class="ssr-text">{page.body}</div>' if page.body else ""
    data = script("application/json", "page-data", page.data) if page.data else ""
    return re.sub(r'<div id="root">\s*</div>', lambda _m: f'<div id="root">{text}</div>{data}', out, count=1)


async def page_html(path, raw_query, base):
    """(status, html) of a public page, or None when the website files are not there."""
    shell = load_shell()
    if not shell:
        return None
    path = "/" + path.strip("/")
    query = {k: v for k, v in parse_qs(raw_query or "").items() if k in ("transaction", "city")} if path == "/properties" else {}
    key = f"{base}{path}?{urlencode(query, doseq=True)}"

    async def make():
        c = await Context.make(base)
        if path.startswith(PRIVATE):
            page = Page(c.name, path=path, robots="noindex,nofollow")
        else:
            found = next(((m, fn) for rx, fn in ROUTES if (m := rx.match(path))), None)
            page = await found[1](c, path, query, *[g for g in found[0].groups() if g]) if found else missing(
                "Page not found", "<h1>Page not found</h1><p><a href='/properties'>Browse properties</a></p>")
            if page.status == 404:
                page.path = path
            page.ld = [*c.company(), *page.ld]
        page.data = {"/public/settings": await website.settings(), "/public/site": await website.site(), "/public/branches": c.branches, **page.data}
        return page.status, render(shell, page, c)
    return await _pages.fetch(key, make)


async def sitemap_xml(base):
    async def make():
        site, towns = await published(), await places_with_counts()
        pages = ["", "/properties", *(f"/properties?transaction={t}" for t in TX), "/services", "/list-property", "/requirement", "/insights", "/about", "/contact", "/faq",
                 *(f"/legal/{k}" for k in LEGAL), *(f"/services/{x['slug']}" for x in site["services"])]
        for t, v in towns.items():
            pages.append(f"/properties-in/{place_slug(t)}")
            pages += [f"/properties-in/{place_slug(t)}/{place_slug(loc)}" for loc, n in v["localities"].items() if n]
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">']
        out += [f"<url><loc>{E(base + u)}</loc></url>" for u in pages]

        def entry(url, changed, pictures):
            imgs = "".join(f"<image:image><image:loc>{E(picture(i, base))}</image:loc></image:image>" for i in pictures if i)
            return f"<url><loc>{E(base + url)}</loc>{f'<lastmod>{ist_day(changed)}</lastmod>' if changed else ''}{imgs}</url>"
        out += [entry(f"/properties/{p['listing_id']}", p.get("updated_at"), (p.get("images") or [])[:5]) for p in await catalogue.listings()]
        out += [entry(f"/insights/{p['slug']}", p.get("updated_at"), [p.get("cover_image")]) for p in await live_posts()]
        return "".join([*out, "</urlset>"])
    return await _pages.fetch(f"sitemap:{base}", make)


def robots_txt(base):
    closed = "".join(f"Disallow: {p}\n" for p in PRIVATE)
    rules = f"Allow: /\nAllow: /api/public/\n{closed}Disallow: /api/\n"
    out = ("# Search engines and AI assistants are welcome to read the public pages. Private areas are closed.\n"
           f"# A plain-text summary for AI assistants: {base}/llms.txt\n\nUser-agent: *\n{rules}\n")
    return out + "".join(f"User-agent: {bot}\n{rules}\n" for bot in AI_BOTS) + f"Sitemap: {base}/sitemap.xml\n"


async def llms_text(base, full=False):
    async def make():
        c = await Context.make(base)
        s, ho = c.s, next((b["city"] for b in c.branches if b.get("is_head_office")), c.branches[0]["city"] if c.branches else "Perundurai")
        out = [f"# {c.name}", "", f"> {c.site.get('footer_tagline')}", "",
               f"{c.name} is a real estate services company in Tamil Nadu, India (part of the Sellandiamman Group). Head office: {ho}. "
               f"Branches: {', '.join(b['name'] for b in c.branches)}. Prices are in Indian rupees (INR). Listings are third-party owned "
               "unless stated, and are published only after ownership review and the owner's written marketing authorisation.", "",
               "## Contact", f"- Phone: {s.get('phone')}", f"- Email: {s.get('email')}", f"- Office hours: {s.get('office_hours')}"]
        if s.get("rera_no"):
            out.append(f"- TNRERA agent registration: {s['rera_no']}")
        out += ["", "## Branches", *(f"- {b['name']}{' (head office)' if b.get('is_head_office') else ''}: {b.get('address') or ''} {b.get('phone') or ''}".rstrip() for b in c.branches),
                "", "## Services", *(f"- [{x['title']}]({base}/services/{x['slug']}): {x['summary']}" for x in c.site["services"]),
                "", "## Areas served", *(f"- [Properties in {t}]({base}/properties-in/{place_slug(t)}): {v['count']} listed" for t, v in sorted(c.towns.items())),
                "", "## Key pages", f"- [All properties]({base}/properties)", f"- [Post a requirement]({base}/requirement)", f"- [List a property]({base}/list-property)",
                f"- [FAQ]({base}/faq)", f"- [Insights]({base}/insights)", f"- [Contact]({base}/contact)",
                "", "## Current listings" + ("" if full else " (latest)")]
        for p in c.rows if full else c.rows[:40]:
            bits = [f"{price_text(p)}, {TX.get(p['transaction'], '')} in {p['locality']}, {p['city']}", p.get("bedrooms") and f"{p['bedrooms']} bedrooms",
                    area_text(p, "built_area") or area_text(p, "plot_area"), p.get("description_public") if full else None]
            out.append(f"- [{p['title']}]({base}/properties/{p['listing_id']}): " + ". ".join(b.strip().rstrip(".") for b in bits if b) + ".")
        if full:
            out += ["", "## Frequently asked questions", *(f"### {q['q']}\n{q['a']}\n" for q in c.site["faq"])]
            for x in c.site["services"]:
                out += ["", f"## {x['title']}", x["summary"], *(f"- {pt}" for pt in x["points"])]
        else:
            out += ["", f"Full detail (all listings, FAQs and services): {base}/llms-full.txt"]
        return "\n".join([*out, "", f"_Updated {today_ist().isoformat()}_", ""])
    return await _pages.fetch(f"llms:{base}:{full}", make)
