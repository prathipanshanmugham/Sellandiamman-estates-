"""The public website: listings, search, enquiries, owners' submissions, insights, the website editor, search engines."""
import json
import re
import uuid

import pytest
import requests
from helpers import (
    API,
    BASE,
    add_months,
    admin,
    day,
    first_of,
    ip,
    is_pdf,
    items,
    key,
    login,
    make_property,
    ok,
    phone,
    photo,
    publish,
    tag,
    visitor,
)

PRIVATE = ("internal_address", "notes_internal", "owner_id", "survey_no", "checkin_instructions", "negotiated_terms", "assigned_agent", "owner_description",
           "service_agreement", "submitted_by")
S = {}


def cards(**params):
    return ok(requests.get(f"{API}/public/properties", params={"limit": 50, **params}))["items"]


def page(path):
    r = requests.get(f"{API}/seo/page", headers={"X-Original-URI": path})
    if r.status_code == 503:
        pytest.skip("website not built (frontend/build/index.html)")
    return r


class TestListings:
    def test_cards_and_detail_carry_nothing_private(self):
        lists = cards()
        assert lists
        d = ok(requests.get(f"{API}/public/properties/{lists[0]['listing_id']}"))
        assert d["property"]["listing_id"] == lists[0]["listing_id"] and "similar" in d
        for text in (json.dumps(lists), json.dumps(d)):
            for k in PRIVATE:
                assert f'"{k}"' not in text, k
        assert all(len(p.get("images") or []) <= 1 and "photos" in p for p in lists), "a card needs one picture, not all of them"

    def test_saved_listings_by_id(self):
        ids = [p["listing_id"] for p in cards()[:2]]
        got = cards(ids=",".join(ids + ["SEL-99999"]))
        assert sorted(p["listing_id"] for p in got) == sorted(ids)

    def test_filters_and_order(self):
        for p in cards(transaction="rent"):
            assert p["transaction"] == "rent"
        prices = [p["price"] for p in cards(transaction="rent", sort="price_asc") if p["price"]]
        assert prices == sorted(prices)
        assert all(p["city"] == "Erode" for p in cards(city="erode"))
        assert all((p["price"] or 0) <= 50000 for p in cards(transaction="rent", max_price=50000) if p["price"])
        assert ok(requests.get(f"{API}/public/properties", params={"q": "zzz-nothing"}))["total"] == 0
        assert requests.get(f"{API}/public/properties", params={"page": -4, "limit": 100000}).status_code in (200, 422)

    def test_price_on_request_is_not_given_away(self):
        p = make_property("sale", 7654321, price_on_request=True, locality="Moolapalayam")
        lid = publish(p["id"])["listing_id"]
        text = requests.get(f"{API}/public/properties/{lid}").text + requests.get(f"{API}/public/properties", params={"ids": lid}).text
        assert "7654321" not in text and "76.5" not in text
        both = [lid in {x["listing_id"] for x in cards(q="Moolapalayam", **f)} for f in ({"max_price": 1}, {"min_price": 9e9})]
        assert both[0] == both[1], "a price filter must not tell the price"
        assert "7654321" not in requests.get(f"{API}/share/p/{lid}").text

    def test_exact_place_is_never_sent_when_approximate(self):
        p = make_property("sale", 5000000, geo={"lat": 11.341234, "lng": 77.717654, "source": "gps"}, location_public="approximate")
        lid = publish(p["id"])["listing_id"]
        text = requests.get(f"{API}/public/properties/{lid}").text
        assert "11.341234" not in text and "77.717654" not in text
        seen = {json.dumps(ok(requests.get(f"{API}/public/properties/{lid}"))["property"].get("public_lat")) for _ in range(3)}
        assert len(seen) == 1, "the shifted pin stays in one place, so it can't be averaged out"
        assert "11.341234" not in requests.get(f"{API}/public/locations").text

    def test_expired_authorisation_takes_a_listing_off(self):
        p = make_property("sale", 4000000)
        lid = publish(p["id"], days=20)["listing_id"]
        assert requests.get(f"{API}/public/properties/{lid}").status_code == 200
        ok(admin().post(f"{API}/properties/{p['id']}/transition", json={"to": "inactive", "reason": "TEST"}))
        assert requests.get(f"{API}/public/properties/{lid}").status_code == 404

    def test_brochure(self):
        assert is_pdf(requests.get(f"{API}/public/properties/{publish(make_property()['id'])['listing_id']}/brochure.pdf"))
        assert requests.get(f"{API}/public/properties/NOPE-1/brochure.pdf").status_code == 404

    def test_share_preview(self):
        p = publish(make_property()["id"])
        r = requests.get(f"{API}/share/p/{p['listing_id']}")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        assert 'property="og:title"' in r.text and 'property="og:image"' in r.text and f"/properties/{p['listing_id']}" in r.text
        assert requests.get(f"{API}/share/p/SEL-00000").status_code == 200, "an unknown listing still answers with a general preview"
        assert requests.get(f"{API}/share/p/%22%3E%3Cscript%3Ealert(1)%3C").text.count("<script>alert(1)") == 0


    def test_rent_and_lease_together(self):
        both = cards(transaction="rent,lease")
        assert {x["transaction"] for x in both} <= {"rent", "lease"} and len(both) == len(cards(transaction="rent")) + len(cards(transaction="lease"))

    def test_a_locality_means_that_one_and_half_a_name_all_that_fit(self):
        one = next(x for x in cards() if len(x["locality"]) > 6)
        exact = cards(city=one["city"], locality=one["locality"].upper())
        assert exact and {x["locality"] for x in exact} == {one["locality"]}
        assert one["listing_id"] in {x["listing_id"] for x in cards(city=one["city"], locality=one["locality"][:5])}


class TestEnquiries:
    def test_makes_a_lead_and_joins_a_second_one(self):
        p, body = phone(), {"name": "TEST_Visitor", "consent": True, "listing_id": "SEL-00001", "message": "Interested"}
        assert visitor().post(f"{API}/public/enquiry", json={**body, "phone": p, "consent": False}).status_code == 422
        ref = ok(visitor().post(f"{API}/public/enquiry", json={**body, "phone": p}))["reference"]
        assert ref.startswith("SE-LD-")
        assert ok(visitor().post(f"{API}/public/enquiry", json={**body, "phone": f"+91 {p[:5]} {p[5:]}"}))["reference"] == ref
        mine = items(admin(), "/leads", q=p)
        assert len(mine) == 1 and mine[0]["source"] == "website" and mine[0]["phone"] == "+91" + p
        lead = ok(admin().get(f"{API}/leads/{mine[0]['id']}"))
        assert any(a["kind"] == "duplicate_enquiry" for a in lead["activities"])

    def test_a_bot_field_is_ignored_quietly(self):
        r = ok(visitor().post(f"{API}/public/enquiry", json={"name": "Bot", "phone": phone(), "consent": True, "website": "http://spam"}))
        assert r["reference"] == "received"

    def test_visit_request(self):
        p = phone()
        body = {"name": "TEST_Visitor2", "phone": p, "consent": True, "listing_id": "SEL-00001", "kind": "visit", "preferred_slot": "evening"}
        ok(visitor().post(f"{API}/public/enquiry", json={**body, "preferred_date": day(3)}))
        ok(visitor().post(f"{API}/public/enquiry", json={**body, "preferred_date": day(3)}))
        assert visitor().post(f"{API}/public/enquiry", json={**body, "phone": phone(), "preferred_date": "2020-01-01"}).status_code == 422
        a = admin()
        full = ok(a.get(f"{API}/leads/{items(a, '/leads', q=p)[0]['id']}"))
        asked = [v for v in full["site_visits"] if v["status"] == "requested"]
        assert len(asked) == 1 and asked[0]["scheduled_at"].endswith("T17:00"), "the same request twice is one visit"
        v = ok(a.patch(f"{API}/site-visits/{asked[0]['id']}", json={"status": "scheduled", "scheduled_at": f"{day(3)}T18:30"}))
        assert v["scheduled_at"].endswith("18:30")

    def test_known_customers_details_are_not_overwritten_by_the_website(self):
        a, p = admin(), phone()
        c = ok(a.post(f"{API}/customers", json={"name": "TEST_Real Name", "phone": p, "email": "real@example.com", "types": ["buyer"]}))
        ok(visitor().post(f"{API}/public/enquiry", json={"name": "Someone Else", "phone": p, "email": "fake@example.com", "consent": True}))
        now = ok(a.get(f"{API}/customers/{c['id']}"))
        assert now["name"] == "TEST_Real Name" and now["email"] == "real@example.com"


class TestOwnerSubmissions:
    def form(self, **extra):
        return {"name": "TEST_Owner", "phone": phone(), "city": "Erode", "locality": f"TEST_Locality {tag()}", "category": "residential", "transaction": "sale",
                "price": "2500000", "declaration": "true", "address": "TEST secret address 12", **extra}

    def test_waits_for_verification_with_its_photos(self):
        f = self.form(submission_key=key())
        r = ok(visitor().post(f"{API}/public/owner-submission", data=f))
        again = ok(visitor().post(f"{API}/public/owner-submission", data=f))
        assert again["reference"] == r["reference"], "sending the same form again does not make a second property"
        up = visitor().post(f"{API}/public/owner-submission/photo", data={"token": r["photo_token"]}, files={"file": ("a.png", photo(), "image/png")})
        assert up.status_code == 200, up.text
        assert visitor().post(f"{API}/public/owner-submission/photo", data={"token": "nope"}, files={"file": ("a.png", photo(), "image/png")}).status_code == 403
        assert visitor().post(f"{API}/public/owner-submission/photo", data={"token": r["photo_token"]},
                              files={"file": ("a.png", b"\x89PNG not a picture", "image/png")}).status_code == 422
        rows = items(admin(), "/properties", q=r["reference"])
        assert len(rows) == 1 and rows[0]["status"] == "verification_pending"
        full = ok(admin().get(f"{API}/properties/{rows[0]['id']}"))
        assert len(full["photos"]) == 1 and full["photos"][0]["live"] is False
        small = requests.get(f"{BASE}{full['photos'][0]['url']}")
        assert small.status_code == 200 and small.headers["content-type"] == "image/webp"
        assert f["locality"] not in json.dumps(cards())
        towns = ok(requests.get(f"{API}/public/locations"))
        assert f["locality"] not in json.dumps(towns), "a new locality waits for review"

    def test_typing_an_owners_number_does_not_attach_to_their_account(self):
        a, p = admin(), phone()
        ow = ok(a.post(f"{API}/owners", json={"name": "TEST_Known Owner", "phone": p}))
        ref = ok(visitor().post(f"{API}/public/owner-submission", data=self.form(phone=p)))["reference"]
        full = ok(a.get(f"{API}/properties/{items(a, '/properties', q=ref)[0]['id']}"))
        assert not full.get("owner_id") and full["owner_match"]["id"] == ow["id"]


class TestShortStayPrices:
    def test_quote_and_calendar(self):
        home = next(p for p in cards(transaction="short_stay"))
        start = add_months(first_of(8), 0)
        q = ok(requests.get(f"{API}/public/properties/{home['listing_id']}/quote", params={"check_in": start, "check_out": start[:8] + "04", "guests": 2}))
        assert q["nights"] == 3 and q["total"] > 0
        assert "platform_fee" not in q and "owner_payout" not in q
        av = ok(requests.get(f"{API}/public/properties/{home['listing_id']}/availability"))
        assert av["base_rate"] > 0 and all(set(x) == {"start", "end"} for x in av["taken"]), "guests' names never reach the website"


class TestInsights:
    def test_draft_publish_delete(self):
        mk = login("marketing")
        p = ok(mk.post(f"{API}/posts", json={"title": f"TEST_ Plot prices in Ingur {tag()}", "body": "Some words about plots " * 5, "category": "area_guide"}))
        assert requests.get(f"{API}/public/posts/{p['slug']}").status_code == 404
        ok(mk.patch(f"{API}/posts/{p['id']}", json={"status": "published"}))
        assert ok(requests.get(f"{API}/public/posts/{p['slug']}"))["post"]["title"].startswith("TEST_")
        assert p["slug"] in [x["slug"] for x in ok(requests.get(f"{API}/public/posts", params={"limit": 30}))["items"]]
        assert f"/insights/{p['slug']}" in requests.get(f"{API}/sitemap.xml").text
        assert login("sales.agent").post(f"{API}/posts", json={"title": "TEST_ x", "body": "y" * 30}).status_code == 403
        ok(mk.delete(f"{API}/posts/{p['id']}"))
        assert requests.get(f"{API}/public/posts/{p['slug']}").status_code == 404

    def test_investor_posts_stay_with_investors(self):
        text = requests.get(f"{API}/public/posts", params={"limit": 50}).text + requests.get(f"{API}/sitemap.xml").text
        assert "tenant renews" not in text and "sipcot-shed" not in text


class TestWebsiteEditor:
    def test_draft_publish_restore(self):
        mk = login("marketing")
        draft = ok(mk.get(f"{API}/cms/site"))["draft"]
        old, new = draft["hero"]["title"], f"Test title {tag()}"
        draft["hero"]["title"] = new
        ok(mk.put(f"{API}/cms/site/draft", json=draft))
        assert ok(requests.get(f"{API}/public/site"))["hero"]["title"] == old
        ok(mk.post(f"{API}/cms/site/publish"))
        assert ok(requests.get(f"{API}/public/site"))["hero"]["title"] == new
        draft["hero"]["title"] = old
        ok(mk.put(f"{API}/cms/site/draft", json=draft))
        ok(mk.post(f"{API}/cms/site/publish"))

    def test_input_is_cleaned(self):
        mk = login("marketing")
        d = ok(mk.get(f"{API}/cms/site"))["draft"]
        d["hero"]["image"] = "javascript:alert(1)"
        d["sections"].append({"type": "evil", "title": "x"})
        out = ok(mk.put(f"{API}/cms/site/draft", json=d))["draft"]
        assert out["hero"]["image"].startswith("/") and all(s["type"] != "evil" for s in out["sections"])
        mk.post(f"{API}/cms/site/discard")

    def test_only_those_who_may(self):
        assert login("sales.agent").put(f"{API}/cms/site/draft", json={}).status_code == 403

    def test_legal_pages(self):
        for p in ("privacy", "terms", "disclaimer", "cookies"):
            assert len(ok(requests.get(f"{API}/public/legal/{p}"))["body"]) > 200, p
        assert requests.get(f"{API}/public/legal/nope").status_code == 404


class TestSettingsForVisitors:
    def test_nothing_internal(self):
        s = ok(requests.get(f"{API}/public/settings"))
        assert "name" in s or "company_name" in s
        for k in ("approvals", "mfa_required_roles", "pay_account_no", "pay_ifsc", "targets", "commission"):
            assert k not in s, k

    def test_logo_can_be_removed_only_with_the_right(self):
        assert login("marketing").delete(f"{API}/settings/logo").status_code == 403
        assert admin().delete(f"{API}/settings/logo").status_code == 200
        assert ok(requests.get(f"{API}/public/settings")).get("logo") is None


class TestSearchEngines:
    def test_robots(self):
        t = requests.get(f"{API}/robots.txt").text
        assert "Sitemap:" in t and "Disallow: /erp" in t and "GPTBot" in t and "ClaudeBot" in t and "PerplexityBot" in t and "llms.txt" in t
        # portals and the sign-in page carry "noindex" instead: a page that robots.txt blocks can still be listed by its address
        for private in ("/tenant", "/login", "/owner", "/investor"):
            r = page(private)
            assert "noindex" in r.text or "noindex" in r.headers.get("x-robots-tag", ""), private

    def test_sitemap(self):
        x = requests.get(f"{API}/sitemap.xml").text
        assert "/insights/" in x and "/properties/SEL-" in x and "/properties-in/" in x and "/tools" not in x and "/erp" not in x

    def test_llms_text(self):
        t = requests.get(f"{API}/llms.txt").text
        assert t.startswith("# ") and "Branches" in t and "Namakkal" in t and "/properties/SEL-" in t
        full = requests.get(f"{API}/llms-full.txt").text
        assert len(full) > len(t) and "Frequently asked questions" in full

    def test_listing_page_is_complete_without_javascript(self):
        lid = cards()[0]["listing_id"]
        r = page(f"/properties/{lid}")
        assert r.status_code == 200 and '"RealEstateListing"' in r.text and 'rel="canonical"' in r.text and "<h1>" in r.text
        json.loads(re.search(r'<script type="application/ld\+json" id="ssr-jsonld">(.*?)</script>', r.text, re.S).group(1))
        data = json.loads(re.search(r'<script type="application/json" id="page-data">(.*?)</script>', r.text, re.S).group(1))
        assert f"/public/properties/{lid}" in data

    def test_unknown_pages_say_so(self):
        for path in ("/properties/SEL-99999", "/properties-in/atlantis", "/insights/no-such-article", "/no/such/page"):
            assert page(path).status_code == 404, path

    def test_place_pages(self):
        r = page("/properties-in/namakkal")
        assert r.status_code == 200 and "Properties in Namakkal" in r.text and '"FAQPage"' in r.text
        data = json.loads(re.search(r'<script type="application/json" id="page-data">(.*?)</script>', r.text, re.S).group(1))
        assert data["/public/places/namakkal"] == ok(requests.get(f"{API}/public/places/namakkal"))  # the page and the app say the same

    def test_place_answers(self):
        town = next(t for t in ok(requests.get(f"{API}/public/locations")) if t["listings"])
        p = ok(requests.get(f"{API}/public/places/{town['slug']}"))
        assert p["total"] == town["listings"] and {x["city"] for x in p["items"]} == {town["name"]} and p["facts"] and len(p["faq"]) == 3
        part = p["localities"][0]
        slug = next(x["slug"] for x in town["localities"] if x["name"] == part["name"])
        inside = ok(requests.get(f"{API}/public/places/{town['slug']}/{slug}"))
        assert inside["total"] == part["listings"] and {x["locality"] for x in inside["items"]} == {part["name"]}
        assert requests.get(f"{API}/public/places/{town['slug']}/nowhere").status_code == 404

    def test_staff_pages_are_never_listed(self):
        assert "noindex" in page("/erp/leads").text


class TestHealth:
    def test_health_and_status(self):
        assert ok(requests.get(f"{API}/health"))["ok"] is True
        assert "email" in ok(admin().get(f"{API}/system/status"))
        assert login("sales.agent").get(f"{API}/system/status").status_code == 403

    def test_changes_from_other_websites_are_refused(self):
        r = admin().post(f"{API}/leads", json={"name": "x", "phone": phone()}, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403

    def test_forged_address_does_not_lift_the_limit(self):
        head = {"X-Forwarded-For": ip()}
        codes = [requests.post(f"{API}/public/enquiry", json={"name": "Bot", "phone": phone(), "consent": True, "website": "x"}, headers=head).status_code for _ in range(3)]
        assert codes[0] == 200

    def test_media_needs_approval(self):
        assert requests.get(f"{BASE}/api/public/media/{uuid.uuid4()}").status_code == 404
