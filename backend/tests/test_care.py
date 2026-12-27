"""Repairs, vendors and customers' service requests."""
from helpers import API, admin, day, items, login, make_lease, make_property, ok, phone, photo, tag, tenant_of


def make_vendor():
    return ok(admin().post(f"{API}/vendors", json={"name": f"TEST_Vendor {tag()}", "phone": phone(), "trade": "plumbing"}))


def make_job(**extra):
    prop = extra.pop("prop", None) or make_property()
    return ok(admin().post(f"{API}/work-orders", json={"property_id": prop["id"], "title": "TEST_ Leak fix", **extra}))


def patch(wid, who=None, **body):
    return (who or admin()).patch(f"{API}/work-orders/{wid}", json=body)


class TestWorkOrders:
    def test_steps(self):
        v, wo = make_vendor(), make_job()
        assert wo["status"] == "open"
        ok(patch(wo["id"], vendor_id=v["id"], status="assigned"))
        assert patch(wo["id"], status="completed").status_code == 422, "work must begin first"
        ok(patch(wo["id"], status="in_progress"))
        assert patch(wo["id"], status="completed").status_code == 422, "the cost is needed"
        ok(patch(wo["id"], status="completed", actual_cost=1500))
        assert ok(patch(wo["id"], status="closed"))["status"] == "closed"
        row = next(x for x in ok(admin().get(f"{API}/vendors")) if x["id"] == v["id"])
        assert row["done"] == 1 and row["paid"] == 1500

    def test_finishing_twice_books_the_cost_once(self):
        wo = make_job(charge_to="company")
        ok(patch(wo["id"], status="in_progress"))
        ok(patch(wo["id"], status="completed", actual_cost=700))
        assert patch(wo["id"], status="completed", actual_cost=700).status_code == 200, "the same form again changes nothing"
        assert patch(wo["id"], status="completed", actual_cost=900).status_code == 422, "a finished job is reopened first"
        rows = items(admin(), "/ledger", ref_id=wo["id"])
        assert sum(e["amount"] for e in rows if e["ledger"] == "company" and e["direction"] == "out") == 700

    def test_tenant_pays_for_damage(self):
        ls = make_lease()
        wo = make_job(prop={"id": ls["property_id"]}, charge_to="tenant")
        ok(patch(wo["id"], status="in_progress"))
        ok(patch(wo["id"], status="completed", actual_cost=900))
        bills = ok(admin().get(f"{API}/leases/{ls['id']}"))["charges"]
        assert any(b["amount"] == 900 for b in bills)

    def test_lists(self):
        wo = make_job(due_date=day(-2))
        d = ok(admin().get(f"{API}/work-orders", params={"status": "late", "limit": 200}))
        assert any(x["id"] == wo["id"] for x in d["items"]) and d["counts"]["late"] == d["total"] and "history" not in d["items"][0]
        assert login("marketing").get(f"{API}/work-orders").status_code == 403

    def test_vendor_numbers_are_unique(self):
        v = make_vendor()
        assert admin().post(f"{API}/vendors", json={"name": "Same number", "phone": v["phone"], "trade": "Other"}).status_code == 409
        ok(admin().patch(f"{API}/vendors/{v['id']}", json={"active": False}))
        assert v["id"] not in {x["id"] for x in ok(admin().get(f"{API}/vendors"))}
        assert v["id"] in {x["id"] for x in ok(admin().get(f"{API}/vendors", params={"all": True}))}


class TestRequests:
    def test_from_the_tenant_to_the_rating(self):
        ls = make_lease(manager_id=ok(login("property.manager").get(f"{API}/auth/me"))["id"])
        t, pm = tenant_of(ls), login("property.manager")
        opts = {c["key"] for c in ok(t.get(f"{API}/my/ticket-options"))["categories"]}
        assert {"plumbing", "cleaning", "move_out"} <= opts and "home_loan" not in opts
        assert t.post(f"{API}/my/tickets", json={"category": "home_loan", "title": "Loan"}).status_code == 422
        tk = ok(t.post(f"{API}/my/tickets", json={"category": "plumbing", "title": "TEST_ Shower leaking", "description": "Since Monday", "priority": "high",
                                                  "preferred_time": "After 6 pm", "permission_to_enter": True}))
        assert tk["code"].startswith("TK-") and tk["property_id"] == ls["property_id"] and tk["status"] == "open"
        tid = tk["id"]
        assert any(x["id"] == tid and x["unread_staff"] for x in items(admin(), "/tickets", status="active"))
        ok(admin().post(f"{API}/tickets/{tid}/messages", json={"text": "Internal: vendor is Velu", "internal": True}))
        ok(admin().post(f"{API}/tickets/{tid}/messages", json={"text": "Plumber comes tomorrow", "internal": False}))
        mine = ok(t.get(f"{API}/my/tickets/{tid}"))
        texts = [x["text"] for x in mine["messages"]]
        assert "Plumber comes tomorrow" in texts and not any("Internal" in x for x in texts) and mine["status"] == "acknowledged"
        wo = ok(admin().post(f"{API}/tickets/{tid}/work-order", json={"vendor_id": make_vendor()["id"], "quote_amount": 900, "charge_to": "owner"}))["work_order"]
        assert admin().post(f"{API}/tickets/{tid}/work-order", json={}).status_code == 409
        assert t.post(f"{API}/my/tickets/{tid}/rate", json={"stars": 5}).status_code == 422
        ok(patch(wo["id"], status="in_progress"))
        ok(patch(wo["id"], status="completed", actual_cost=850))
        assert ok(t.get(f"{API}/my/tickets/{tid}"))["status"] == "resolved"
        ok(t.post(f"{API}/my/tickets/{tid}/rate", json={"stars": 4, "comment": "Good"}))
        assert ok(t.get(f"{API}/my/tickets/{tid}"))["status"] == "closed"
        ok(t.post(f"{API}/my/tickets/{tid}/reopen", json={"text": "Dripping again"}))
        assert ok(pm.get(f"{API}/tickets/{tid}"))["status"] == "in_progress"

    def test_cancelled_job_lets_a_new_one_be_made(self):
        t = tenant_of(make_lease())
        tk = ok(t.post(f"{API}/my/tickets", json={"category": "electrical", "title": "TEST_ Socket"}))
        wo = ok(admin().post(f"{API}/tickets/{tk['id']}/work-order", json={}))["work_order"]
        ok(patch(wo["id"], status="cancelled", note="Vendor away"))
        assert admin().post(f"{API}/tickets/{tk['id']}/work-order", json={}).status_code == 200

    def test_owner_follows_repairs_but_not_private_requests(self):
        t, o = login("tenant"), login("owner")
        fan = ok(t.post(f"{API}/my/tickets", json={"category": "electrical", "title": f"TEST_ Fan {tag()}"}))
        clean = ok(t.post(f"{API}/my/tickets", json={"category": "deep_cleaning", "title": f"TEST_ Deep clean {tag()}"}))
        seen = {x["id"]: x for x in ok(o.get(f"{API}/my/tickets"))}
        assert seen[fan["id"]]["can_reply"] is False and clean["id"] not in seen
        assert o.post(f"{API}/my/tickets/{fan['id']}/messages", json={"text": "hi"}).status_code == 403
        assert o.get(f"{API}/my/tickets/{clean['id']}").status_code == 404

    def test_photo_and_cancel(self):
        t = tenant_of(make_lease())
        tk = ok(t.post(f"{API}/my/tickets", json={"category": "pest_control", "title": "TEST_ Ants in kitchen"}))
        up = ok(t.post(f"{API}/my/tickets/{tk['id']}/files", files={"file": ("ants.png", photo(), "image/png")}))
        assert "stored_name" not in up
        assert ok(t.post(f"{API}/my/tickets/{tk['id']}/files/{up['id']}/link"))["url"].startswith("/api/files/")
        assert t.post(f"{API}/my/tickets/{tk['id']}/files", files={"file": ("x.exe", b"MZ" + b"0" * 50, "application/x-msdownload")}).status_code == 422
        quote = ok(admin().post(f"{API}/tickets/{tk['id']}/files", files={"file": ("quote.pdf", b"%PDF-1.4 quote", "application/pdf")}, data={"internal": "true"}))
        assert quote["id"] not in str(ok(t.get(f"{API}/my/tickets/{tk['id']}"))) and t.post(f"{API}/my/tickets/{tk['id']}/files/{quote['id']}/link").status_code == 404
        ok(t.post(f"{API}/my/tickets/{tk['id']}/cancel", json={"reason": "Sorted"}))
        assert t.post(f"{API}/my/tickets/{tk['id']}/messages", json={"text": "x"}).status_code == 422

    def test_buyer_and_investor(self):
        b, i = login("buyer"), login("investor")
        ov = ok(b.get(f"{API}/buyer/overview"))
        assert all("commission" not in c["item"].lower() for d in ov["deals"] for c in d["checklist"]), "what we earn is between us and the seller"
        assert ov["deals"] and ov["deals"][0]["steps"] and ov["shortlist"]
        prop = ov["shortlist"][0]["id"]
        assert ok(b.post(f"{API}/my/tickets", json={"category": "home_loan", "title": f"TEST_ Loan {tag()}", "property_id": prop}))["property_id"] == prop
        assert b.post(f"{API}/my/tickets", json={"category": "plumbing", "title": "x x x"}).status_code == 422
        r = ok(i.post(f"{API}/my/tickets", json={"category": "payout", "title": f"TEST_ TDS {tag()}"}))
        assert any(x["id"] == r["id"] for x in items(admin(), "/tickets"))

    def test_staff_log_a_request_for_a_tenant(self):
        a, ls = admin(), make_lease()
        r = ok(a.post(f"{API}/tickets", json={"lease_id": ls["id"], "category": "water_supply", "title": "TEST_ No water", "priority": "urgent", "channel": "phone"}))
        assert r["customer_id"] and r["first_response_at"]
        assert a.patch(f"{API}/tickets/{r['id']}", json={"status": "closed"}).status_code == 422, "closing needs a word for the customer"
        assert ok(a.get(f"{API}/tickets/stats"))["active"] >= 1

    def test_buyer_asks_for_a_visit(self):
        b = login("buyer")
        home = next(h for h in ok(b.get(f"{API}/buyer/overview"))["shortlist"] if h.get("live"))
        r = b.post(f"{API}/buyer/visits", json={"property_id": home["id"], "date": day(6), "slot": "morning", "note": "TEST"})
        assert r.status_code in (200, 409), r.text
        assert b.post(f"{API}/buyer/visits", json={"property_id": home["id"], "date": "2020-01-01", "slot": "morning"}).status_code == 422
        assert any(v["property_id"] == home["id"] for v in ok(b.get(f"{API}/buyer/overview"))["visits"])
