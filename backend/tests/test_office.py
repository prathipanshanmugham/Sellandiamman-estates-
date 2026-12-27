"""Properties, branches, documents, agreements, tasks, calendar, settings, the vault and the team."""
import io
import uuid

import pytest
import requests
from helpers import (
    API,
    BASE,
    PASSWORD,
    admin,
    day,
    first_of,
    is_pdf,
    items,
    key,
    login,
    make_lease,
    make_owner,
    make_property,
    new_login,
    ok,
    pay_rent,
    phone,
    photo,
    publish,
    tag,
)
from PIL import Image


def get(pid):
    return ok(admin().get(f"{API}/properties/{pid}"))


class TestProperties:
    def test_from_draft_to_the_website(self):
        a, p = admin(), make_property("sale", 2500000)
        pid = p["id"]
        assert p["status"] == "draft" and get(pid)["next"]
        assert a.post(f"{API}/properties/{pid}/transition", json={"to": "published"}).status_code == 422
        assert publish(pid)["listing_id"].startswith("SEL-")
        assert requests.get(f"{API}/public/properties/{get(pid)['listing_id']}").status_code == 200

    def test_agents_cannot_publish(self):
        p = make_property("sale", 100000, assigned_agent=ok(login("sales.agent").get(f"{API}/auth/me"))["id"])
        ok(login("sales.agent").post(f"{API}/properties/{p['id']}/transition", json={"to": "verification_pending"}))
        r = login("sales.agent").post(f"{API}/properties/{p['id']}/verify", json={"ownership_verified": True, "authorization_signed": True, "marketing_authorized": True,
                                                                                  "authorization_expiry": day(90)})
        assert r.status_code == 403

    def test_expiring_authorisation_and_renewal(self):
        a, p = admin(), make_property("sale", 2600000)
        publish(p["id"], days=10)
        assert p["id"] in {x["id"] for x in items(a, "/properties", expiring=True)}
        assert a.post(f"{API}/properties/{p['id']}/renew-authorisation", json={"expiry": "2020-01-01"}).status_code == 422
        ok(a.post(f"{API}/properties/{p['id']}/renew-authorisation", json={"expiry": day(200)}))
        assert get(p["id"])["authorization"]["expiry"] == day(200) and p["id"] not in {x["id"] for x in items(a, "/properties", expiring=True)}

    def test_lists(self):
        a = admin()
        d = ok(a.get(f"{API}/properties", params={"limit": 3}))
        assert len(d["items"]) == 3 and sum(d["counts"].values()) >= d["total"]
        assert all(x["status"] in ("published", "under_offer") for x in items(a, "/properties", status="live"))
        assert all(x["status"] in ("draft", "verified") for x in items(a, "/properties", status="draft,verified"))
        mk = items(login("marketing"), "/properties")
        assert mk and all("internal_address" not in x and "owner_id" not in x for x in mk)
        assert "internal_address" not in ok(login("marketing").get(f"{API}/properties/{mk[0]['id']}"))

    def test_photos(self):
        a, p = admin(), make_property("sale", 2700000)
        pid = p["id"]
        exif = Image.Exif()
        exif[0x010F] = "SecretPhone"
        exif[0x0112] = 6  # turned by the phone
        r = ok(a.post(f"{API}/properties/{pid}/photos", files=[("files", ("a.jpg", photo((800, 600), fmt="JPEG", exif=exif), "image/jpeg")), ("files", ("b.png", photo(color=(1, 90, 9)), "image/png"))]))
        assert r["added"] == 2 and r["live"] and len(r["photos"]) == 2
        urls = [x["url"] for x in r["photos"]]
        big = requests.get(f"{BASE}{urls[0]}", params={"share": "true"})
        assert big.status_code == 200 and b"SecretPhone" not in big.content and Image.open(io.BytesIO(big.content)).size == (600, 800), "upright and without hidden data"
        small = requests.get(f"{BASE}{urls[0]}", params={"w": 480})
        assert Image.open(io.BytesIO(small.content)).width == 480
        ok(a.put(f"{API}/properties/{pid}/photos", json={"images": urls[::-1]}))
        assert get(pid)["images"] == urls[::-1]
        ok(a.put(f"{API}/properties/{pid}/photos", json={"images": urls[:1]}))
        assert requests.get(f"{BASE}{urls[1]}").status_code == 404, "a photo taken off is gone at once"
        assert a.put(f"{API}/properties/{pid}/photos", json={"images": ["/api/public/media/x"]}).status_code == 409
        assert a.post(f"{API}/properties/{pid}/photos", files=[("files", ("a.jpg", b"\xff\xd8\xffnonsense", "image/jpeg"))]).status_code == 422

    def test_photos_from_people_who_may_not_publish_wait(self):
        me = login("sales.agent")
        p = make_property("sale", 2800000, assigned_agent=ok(me.get(f"{API}/auth/me"))["id"])
        r = ok(me.post(f"{API}/properties/{p['id']}/photos", files=[("files", ("a.png", photo(), "image/png"))]))
        assert r["live"] is False
        did = r["photos"][0]["id"]
        assert requests.get(f"{API}/public/media/{did}").status_code == 404
        ok(login("marketing").post(f"{API}/documents/{did}/approve-public"))
        assert requests.get(f"{API}/public/media/{did}").status_code == 200, "live at once after approval"

    def test_changing_details(self):
        a, p = admin(), make_property("sale", 2900000, plot_area=2, area_unit="cents")
        assert a.patch(f"{API}/properties/{p['id']}", json={"price": -5}).status_code == 422
        assert a.patch(f"{API}/properties/{p['id']}", json={"category": "castle"}).status_code == 422
        ok(a.patch(f"{API}/properties/{p['id']}", json={"price": 3000000, "status": "published", "listing_id": "SEL-1"}))
        now = get(p["id"])
        assert now["price"] == 3000000 and now["status"] == "draft" and now["listing_id"] is None, "status and listing number are never set by hand"
        assert round(now["area_sqft"]) == 871


class TestBranches:
    def test_five_branches(self):
        rows = ok(admin().get(f"{API}/branches"))
        assert {"Perundurai", "Erode", "Kadambur", "Sathyamangalam", "Namakkal"} <= {b["name"] for b in rows}
        assert [b["name"] for b in rows if b.get("is_head_office")] == ["Perundurai"]
        assert "manager_id" not in ok(requests.get(f"{API}/public/branches"))[0]

    def test_staff_see_their_own_branch(self):
        bm = login("branch.manager")
        rows = items(bm, "/properties")
        assert rows and all(p["branch_id"] == "br-erode" for p in rows)
        other = make_property(branch="br-namakkal", city="Namakkal", locality="Mohanur Road")
        assert bm.get(f"{API}/properties/{other['id']}").status_code == 404
        assert bm.post(f"{API}/properties", json={"title": "TEST_x", "category": "residential", "transaction": "sale", "city": "Namakkal", "locality": "X Road",
                                                  "branch_id": "br-namakkal"}).status_code in (403, 422)

    def test_picker_narrows_lists_but_not_records(self):
        s = new_login("director@demo.sellandiamman.test")
        s.headers["X-Branch"] = "br-namakkal"
        rows = items(s, "/properties")
        assert rows and {p["branch_id"] for p in rows} == {"br-namakkal"}
        erode = make_property()
        assert s.get(f"{API}/properties/{erode['id']}").status_code == 200, "a link to a record of another branch still opens"
        assert s.get(f"{API}/reports/properties.csv", params={"_branch": "br-erode"}).status_code == 200

    def test_places(self):
        name, agent = f"Test Nagar {tag()}", login("sales.agent")
        ok(agent.post(f"{API}/locations", json={"kind": "locality", "name": name, "city": "Namakkal"}))
        assert agent.post(f"{API}/locations", json={"kind": "city", "name": f"Town {tag()}"}).status_code == 403
        town = next(t for t in ok(requests.get(f"{API}/public/locations")) if t["name"] == "Namakkal")
        assert any(x["name"] == name for x in town["localities"])


class TestDocuments:
    def test_versions_sharing_and_removing(self):
        a, ls = admin(), make_lease()
        up = lambda: ok(a.post(f"{API}/documents", data={"entity_type": "lease", "entity_id": ls["id"], "doc_type": "inventory", "expiry_date": day(20)},  # noqa: E731
                               files={"file": ("inventory.pdf", b"%PDF-1.4 x", "application/pdf")}))
        one, two = up(), up()
        assert one["version"] == 1 and two["version"] == 2 and "stored_name" not in two
        rows = items(a, "/documents", entity_type="lease", entity_id=ls["id"])
        assert [d["id"] for d in rows] == [two["id"]] and rows[0]["can_open"] and rows[0]["about"]
        assert two["id"] in {d["id"] for d in items(a, "/documents", expiring=True)}
        link = ok(a.post(f"{API}/documents/{two['id']}/link"))["url"]
        assert requests.get(f"{BASE}{link}").content == b"%PDF-1.4 x"
        assert a.patch(f"{API}/documents/{two['id']}/share", json={"with": "investor", "share": True}).status_code == 422
        ok(a.delete(f"{API}/documents/{two['id']}"))
        assert not items(a, "/documents", entity_type="lease", entity_id=ls["id"])

    def test_kyc_is_never_shared(self):
        a, ow = admin(), make_owner()
        d = ok(a.post(f"{API}/documents", data={"entity_type": "owner", "entity_id": ow["id"], "doc_type": "kyc"}, files={"file": ("id.pdf", b"%PDF-1.4 id", "application/pdf")}))
        assert a.patch(f"{API}/documents/{d['id']}/share", json={"with": "owner", "share": True}).status_code == 422
        assert login("sales.agent").post(f"{API}/documents/{d['id']}/link").status_code in (403, 404)

    def test_content_is_checked(self):
        r = admin().post(f"{API}/documents", data={"entity_type": "owner", "entity_id": make_owner()["id"], "doc_type": "other"},
                         files={"file": ("x.pdf", b"<script>alert(1)</script>", "application/pdf")})
        assert r.status_code == 422


class TestAgreements:
    def test_draft_final_and_files(self):
        a, ls = admin(), make_lease()
        pre = ok(a.get(f"{API}/agreements/prefill", params={"template": "rental_residential", "entity_type": "lease", "entity_id": ls["id"]}))
        assert pre["data"]["rent"] == ls["rent"]
        g = ok(a.post(f"{API}/agreements", json={"template": "rental_residential", "entity_type": "lease", "entity_id": ls["id"], "data": pre["data"], "paper": "a4"}))
        assert g["status"] == "draft" and is_pdf(a.get(f"{API}/agreements/{g['id']}/pdf"))
        w = a.get(f"{API}/agreements/{g['id']}/docx")
        assert w.status_code == 200 and w.content[:2] == b"PK"
        ok(a.post(f"{API}/agreements/{g['id']}/finalise", json={"share": True, "share_with": ["owner"]}))
        assert a.patch(f"{API}/agreements/{g['id']}", json={"title": "Changed"}).status_code == 422
        before = a.get(f"{API}/agreements/{g['id']}/pdf").content
        ok(a.patch(f"{API}/leases/{ls['id']}", json={"tenant_name": "TEST_Renamed"}))
        assert a.get(f"{API}/agreements/{g['id']}/pdf").content == before, "a final agreement never changes"

    def test_a_title_in_tamil(self):
        g = ok(admin().post(f"{API}/agreements", json={"template": "rental_residential", "title": "வாடகை ஒப்பந்தம் – TEST", "data": {"tenant_name": "குமார்"}}))
        assert is_pdf(admin().get(f"{API}/agreements/{g['id']}/pdf")) and admin().get(f"{API}/agreements/{g['id']}/docx").content[:2] == b"PK"

    def test_templates_and_rights(self):
        pm = login("property.manager")
        assert any(x["key"] == "rental_residential" for x in ok(pm.get(f"{API}/agreements/templates")))
        rows = items(pm, "/agreements")
        assert rows and login("marketing").get(f"{API}/agreements").status_code == 403


class TestTasksAndCalendar:
    def test_task_from_start_to_done(self):
        bm, ag = login("branch.manager"), login("sales.agent")
        me = ok(ag.get(f"{API}/auth/me"))["id"]
        t = ok(bm.post(f"{API}/tasks", json={"title": f"TEST_ Call {tag()}", "assigned_to": me, "due_date": day(-1)}))
        assert t["id"] in {x["id"] for x in items(ag, "/tasks", status="overdue")}
        n = ok(ag.get(f"{API}/notifications", params={"unread": True}))
        assert n["unread"] >= 1 and any(t["title"] in x["title"] for x in n["items"])
        ok(ag.patch(f"{API}/tasks/{t['id']}", json={"status": "done", "comment": "Spoke to them"}))
        assert ok(ag.get(f"{API}/tasks/{t['id']}"))["comments"][0]["text"] == "Spoke to them"
        assert ok(bm.get(f"{API}/notifications/unread"))["unread"] >= 1
        assert login("marketing").get(f"{API}/tasks/{t['id']}").status_code == 404

    def test_calendar(self):
        a, frm, to = admin(), first_of(), day(35)
        rows = ok(a.get(f"{API}/calendar", params={"frm": frm, "to": to}))
        assert {"rent", "visit"} <= {e["type"] for e in rows}
        assert all(e["type"] in ("visit", "task", "authorisation") for e in ok(login("sales.agent").get(f"{API}/calendar", params={"frm": frm, "to": to})))
        assert a.get(f"{API}/calendar", params={"frm": "bad", "to": "x"}).status_code == 422
        assert a.get(f"{API}/calendar", params={"frm": "2026-01-01", "to": "2026-12-31"}).status_code == 422

    def test_reminders_do_not_repeat(self):
        ls = make_lease(start=first_of(-2), end=day(29), rent=7000)
        first = ok(admin().post(f"{API}/automations/run"))
        assert "checked" in first
        about = lambda: sorted(n["id"] for n in items(admin(), "/notifications") if ls["id"] in (n.get("link") or ""))  # noqa: E731
        before = about()
        ok(admin().post(f"{API}/automations/run"))
        assert before and about() == before


class TestSettings:
    def test_checked_and_only_for_those_who_may(self):
        a = admin()
        assert a.put(f"{API}/settings", json={"pay_upi_id": "not an id"}).status_code == 422
        assert a.put(f"{API}/settings", json={"pay_ifsc": "BAD"}).status_code == 422
        ok(a.put(f"{API}/settings", json={"pay_upi_id": "rent.demo@example", "pay_ifsc": "demo0000001"}))
        assert ok(a.get(f"{API}/settings"))["pay_ifsc"] == "DEMO0000001"
        assert login("sales.agent").put(f"{API}/settings", json={"pay_upi_id": "thief@example"}).status_code == 403

    def test_audit_log(self):
        a = admin()
        d = ok(a.get(f"{API}/audit", params={"entity": "settings", "limit": 5}))
        assert d["items"] and all(x["entity"] == "settings" for x in d["items"]) and ok(a.get(f"{API}/audit/areas"))
        assert login("sales.agent").get(f"{API}/audit").status_code == 403

    def test_refusals_say_what_is_wrong(self):
        a = admin()
        said = lambda r: (r.status_code, {x["loc"][-1]: x["msg"] for x in r.json()["detail"]})  # noqa: E731
        assert said(a.get(f"{API}/audit", params={"frm": "last week"})) == (422, {"frm": "must be a day that exists, written like 2026-12-31"})
        assert ok(a.get(f"{API}/audit", params={"frm": "", "limit": 1}))["items"], "an empty day is no day"
        code, why = said(a.post(f"{API}/expenses", json={"category": "Fuel", "amount": -5, "date": "2027-02-29", "method": "gold"}))
        assert code == 422 and why["date"].startswith("must be a day that exists") and why["amount"] == "must be more than 0" and "gold" not in str(why)
        nobody = {"rm_id": "Karthik", "branch_id": "br-nowhere"}
        for field, value in nobody.items():
            r = a.post(f"{API}/customers", json={"name": "TEST_Lost", "phone": phone(), field: value})
            assert r.status_code == 422 and r.json()["detail"].startswith("Choose"), r.text
        assert a.post(f"{API}/invoices", json={"type": "other", "customer_name": "TEST", "customer_id": "none", "lines": [{"description": "Work", "rate": 5}]}).status_code == 422
        lead = ok(a.post(f"{API}/leads", json={"name": "TEST_Words", "phone": phone(), "source": "phone"}))
        assert "negotiation, won, lost" in said(a.patch(f"{API}/leads/{lead['id']}", json={"stage": "sold"}))[1]["stage"]

    def test_campaigns(self):
        mk = login("marketing")
        c = ok(mk.post(f"{API}/campaigns", json={"name": f"TEST_ {tag()}", "code": f"t{tag()}", "channel": "social", "budget": 100, "start_date": day()}))
        ok(mk.patch(f"{API}/campaigns/{c['id']}", json={"budget": 200}))
        ok(mk.delete(f"{API}/campaigns/{c['id']}"))


class TestVault:
    @pytest.fixture(autouse=True)
    def _configured(self):
        if not ok(login("director").get(f"{API}/vault/status"))["configured"]:
            pytest.skip("VAULT_KEY is not set")

    def test_locked_until_the_person_enters_their_own_password(self):
        d = new_login("director@demo.sellandiamman.test")
        assert not ok(d.get(f"{API}/vault/status"))["unlocked"]
        rows = ok(d.get(f"{API}/vault/items"))
        assert rows and all("secret" not in i and "password" not in i for i in rows)
        air = next(i for i in rows if i["preset"] == "airbnb")
        assert d.post(f"{API}/vault/items/{air['id']}/reveal", json={"field": "password"}).status_code == 423
        assert d.post(f"{API}/vault/unlock", json={"password": "wrong"}).status_code == 422
        ok(d.post(f"{API}/vault/unlock", json={"password": PASSWORD}))
        r = d.post(f"{API}/vault/items/{air['id']}/reveal", json={"field": "password", "purpose": "copy"})
        assert r.status_code == 200 and r.json()["value"] and r.headers.get("cache-control") == "no-store"
        code = ok(d.post(f"{API}/vault/items/{air['id']}/code"))
        assert len(code["code"]) == 6 and 0 < code["seconds_left"] <= 30
        assert {"vault_copy", "vault_code"} <= {x["action"] for x in ok(d.get(f"{API}/vault/activity", params={"item_id": air["id"]}))}

    def test_shared_by_role(self):
        titles = lambda who: {i["title"] for i in ok(login(who).get(f"{API}/vault/items"))}  # noqa: E731
        assert "GST portal" in titles("accountant") and not any("Airbnb" in x for x in titles("accountant"))
        assert any("Airbnb" in x for x in titles("shortstay.ops")) and "GST portal" not in titles("shortstay.ops")
        assert login("auditor").get(f"{API}/vault/items").status_code == 403 and login("tenant").get(f"{API}/vault/items").status_code == 403

    def test_add_change_history_and_delete(self):
        s, bm = new_login("marketing@demo.sellandiamman.test"), new_login("branch.manager@demo.sellandiamman.test")
        ok(s.post(f"{API}/vault/unlock", json={"password": PASSWORD}))
        it = ok(s.post(f"{API}/vault/items", json={"title": f"TEST_ Instagram {tag()}", "preset": "meta", "username": "sellandiamman", "password": "Old-Pass#1",
                                                   "fields": [{"label": "Backup code", "value": "1234-5678", "secret": True}, {"label": "Page", "value": "@se", "secret": False}],
                                                   "share_roles": ["auditor", "branch_manager"], "rotate_days": 90}))
        url = f"{API}/vault/items/{it['id']}"
        assert it["share_roles"] == ["branch_manager"], "roles without vault access are dropped"
        assert it["fields_public"] == [{"label": "Page", "value": "@se"}] and it["secret_labels"] == ["Backup code"]
        assert ok(s.post(f"{url}/reveal", json={"field": "field:Backup code"}))["value"] == "1234-5678"
        ok(s.patch(url, json={"password": "New-Pass#2"}))
        assert ok(s.post(f"{url}/reveal", json={"field": "password"}))["value"] == "New-Pass#2"
        h = ok(s.get(f"{url}/history"))
        assert len(h) == 1 and "secret" not in h[0] and ok(s.post(f"{url}/history/{h[0]['id']}/reveal"))["value"] == "Old-Pass#1"
        ok(bm.post(f"{API}/vault/unlock", json={"password": PASSWORD}))
        assert bm.patch(url, json={"title": "Hacked"}).status_code == 403 and bm.post(f"{url}/reveal", json={"field": "totp_secret"}).status_code == 403
        assert s.patch(url, json={"totp_secret": "not a key!"}).status_code == 422
        ok(s.delete(url))
        assert it["id"] not in {x["id"] for x in ok(s.get(f"{API}/vault/items"))}

    def test_unlocking_belongs_to_the_session(self):
        a, b = (new_login("director@demo.sellandiamman.test") for _ in range(2))
        ok(a.post(f"{API}/vault/unlock", json={"password": PASSWORD}))
        b.cookies.set("vault_token", a.cookies.get("vault_token"), path="/api/vault")
        item = ok(b.get(f"{API}/vault/items"))[0]
        assert b.post(f"{API}/vault/items/{item['id']}/reveal", json={"field": "password"}).status_code == 423


class TestTeam:
    def test_chart_and_contacts(self):
        a = login("sales.agent")
        people = ok(a.get(f"{API}/team/org"))["people"]
        assert any(p["designation"] == "Managing Director" for p in people) and all("password_hash" not in p for p in people)
        assert is_pdf(a.get(f"{API}/team/org.pdf"))
        mk = login("marketing")
        ok(mk.patch(f"{API}/team/me", json={"whatsapp": "+919876543210"}))
        mk.patch(f"{API}/team/me", json={"role": "super_admin"})
        assert ok(mk.get(f"{API}/auth/me"))["role"] == "marketing"
        assert all("works_on" in u for u in ok(a.get(f"{API}/users/lite")))


def test_people_are_found_however_they_are_typed():
    """Words in any order, from different columns; phone numbers in groups, with or without +91 or 0."""
    a, nr, t = admin(), phone()[-10:], tag()
    lead = ok(a.post(f"{API}/leads", json={"name": f"TEST_Meena {t} Sundaram", "phone": nr, "source": "phone", "interest": "buy", "preferred_locations": "Thindal"}))
    for q in (f"sundaram {t}", f"{t} thindal", nr, f"{nr[:5]} {nr[5:]}", f"+91 {nr[:5]} {nr[5:]}", f"0{nr[:5]}-{nr[5:]}"):
        assert [x["id"] for x in items(a, "/leads", q=q)] == [lead["id"]], q
    assert not items(a, "/leads", q=f"{t} nowhere")
    # every number is stored in one form, also on invoices and staff logins
    i = ok(login("accountant").post(f"{API}/invoices", json={"type": "management", "customer_name": "TEST_ Shop", "customer_phone": f"{nr[:5]} {nr[5:]}",
                                                              "lines": [{"description": "Fee", "qty": 1, "rate": 100}]}))
    assert i["customer_phone"] == f"+91{nr}"
    u = ok(a.post(f"{API}/users", json={"email": f"nr-{t}@example.com", "name": "TEST_ Number", "role": "auditor", "phone": nr}))
    assert u["phone"] == f"+91{nr}" and a.patch(f"{API}/users/{u['id']}", json={"phone": "12"}).status_code == 422
    ok(a.delete(f"{API}/users/{u['id']}"))


def test_every_list_survives_odd_questions():
    """Strange pages, searches and dates never crash a screen."""
    a = admin()
    for p in ("leads", "customers", "properties", "owners", "deals", "leases", "charges", "invoices", "expenses", "ledger", "bookings", "work-orders", "tickets", "documents",
              "tasks", "agreements", "investors", "approvals", "notifications", "posts", "users", "audit", "payment-notices", "owner-statements", "site-visits"):
        for params in ({"page": 99999}, {"limit": 1}, {"q": "$where:1"}, {"q": "\\"}, {"q": "😀"}):
            r = a.get(f"{API}/{p}", params=params)
            assert r.status_code == 200 and {"items", "total", "page", "limit"} <= set(r.json()), (p, params, r.text[:200])
        assert a.get(f"{API}/{p}", params={"limit": 100000}).status_code in (200, 422), p
    assert pay_rent(str(uuid.uuid4()), 5).status_code == 404 and key() and phone()
