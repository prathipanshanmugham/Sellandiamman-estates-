"""Enquiries, visits, customers, deals, commission and approvals."""
import concurrent.futures as cf
import uuid

from helpers import API, admin, day, is_pdf, items, key, login, make_owner, make_property, month, ok, phone, photo, publish, tag

S = {}


def make_lead(**extra):
    return ok(admin().post(f"{API}/leads", json={"name": f"TEST_Lead {tag()}", "phone": phone(), "source": "phone", "interest": "buy", "branch_id": "br-erode", **extra}))


def make_deal(price=2400000, commission=2.0, lead=None, prop=None, signed=True, splits=()):
    """A deal with an accepted offer and its commission."""
    a, lead, prop = admin(), lead or make_lead(), prop or make_property("sale", price)
    d = ok(a.post(f"{API}/leads/{lead['id']}/convert", json={"property_id": prop["id"], "deal_type": "sale"}))
    o = ok(a.post(f"{API}/deals/{d['id']}/offers", json={"amount": price, "party": lead["name"]}))
    ok(a.patch(f"{API}/deals/{d['id']}/offers/{o['id']}", json={"status": "accepted"}))
    ok(a.post(f"{API}/deals/{d['id']}/commission", json={"type": "percent", "value": commission, "payer": lead["name"], "agreement_signed": signed, "splits": list(splits)}))
    return d, lead, prop


class TestEnquiries:
    def test_lists_are_paged_and_counted(self):
        a = admin()
        first = ok(a.get(f"{API}/leads", params={"limit": 2}))
        assert len(first["items"]) == 2 and first["total"] > 2 and sum(first["counts"].values()) == first["total"]
        assert "assigned_name" in first["items"][0]
        board = ok(a.get(f"{API}/leads/board"))
        assert {c["stage"]: c["total"] for c in board} == {s: n for s, n in ok(a.get(f"{API}/leads"))["counts"].items() if s not in ("won", "lost")}

    def test_agents_see_only_their_own(self):
        a, agent = admin(), login("sales.agent")
        me = ok(agent.get(f"{API}/auth/me"))["id"]
        lead = make_lead(assigned_to=me)
        mine = items(agent, "/leads")
        assert mine and all(x["assigned_to"] == me for x in mine) and any(x["id"] == lead["id"] for x in mine)
        other = next(x for x in items(a, "/leads") if x.get("assigned_to") != me)
        assert agent.get(f"{API}/leads/{other['id']}").status_code == 404
        assert agent.patch(f"{API}/leads/{lead['id']}", json={"assigned_to": None}).status_code == 403
        S.update(lead=lead, me=me)

    def test_call_visit_and_stages(self):
        agent, lid = login("sales.agent"), S["lead"]["id"]
        ok(agent.patch(f"{API}/leads/{lid}", json={"next_follow_up": f"{day(4)}T10:00"}))
        ok(agent.post(f"{API}/leads/{lid}/activities", json={"kind": "call", "notes": "TEST call"}))
        now = ok(agent.get(f"{API}/leads/{lid}"))
        assert now["stage"] == "contacted" and now["next_follow_up"] == f"{day(4)}T10:00", "logging a call does not wipe the follow-up"
        prop = make_property("sale", 2500000)
        ok(agent.post(f"{API}/leads/{lid}/site-visits", json={"property_id": prop["id"], "scheduled_at": f"{day(2)}T10:00"}))
        assert agent.post(f"{API}/leads/{lid}/site-visits", json={"property_id": prop["id"], "scheduled_at": "2020-01-01T10:00"}).status_code == 422
        assert ok(agent.get(f"{API}/leads/{lid}"))["stage"] == "site_visit"
        assert any(v["lead_id"] == lid for v in items(agent, "/site-visits", status="upcoming"))

    def test_lost_needs_a_reason_and_can_be_reopened(self):
        a, lead = admin(), make_lead()
        assert a.patch(f"{API}/leads/{lead['id']}", json={"stage": "lost"}).status_code == 422
        ok(a.patch(f"{API}/leads/{lead['id']}", json={"stage": "lost", "lost_reason": "Bought elsewhere"}))
        got = ok(a.get(f"{API}/leads/{lead['id']}"))
        assert got["lost_reason"] == "Bought elsewhere" and got["closed_at"] and not got["next_follow_up"]
        ok(a.patch(f"{API}/leads/{lead['id']}", json={"stage": "qualified"}))
        got = ok(a.get(f"{API}/leads/{lead['id']}"))
        assert got["closed_at"] is None and got["lost_reason"] is None
        assert a.patch(f"{API}/leads/{lead['id']}", json={"stage": "won"}).status_code == 422, "an enquiry is won by closing a deal"

    def test_duplicate_points_to_the_open_one(self):
        lead = make_lead()
        r = admin().post(f"{API}/leads", json={"name": "Again", "phone": lead["phone"], "source": "phone"})
        assert r.status_code == 409 and r.json()["existing"] == {"kind": "lead", "id": lead["id"]}
        assert admin().post(f"{API}/leads", json={"name": "Again", "phone": lead["phone"], "source": "phone", "force": True}).status_code == 200

    def test_matches_and_sharing(self):
        a = admin()
        prop = make_property("sale", 8000000, category="villa", locality="Thindal")
        publish(prop["id"])
        lead = make_lead(budget_max=9000000, preferred_locations="Thindal", requirements="Villa")
        m = ok(a.get(f"{API}/leads/{lead['id']}/matches"))
        assert m and "Thindal" in m[0]["locality"] and m[0]["price"] <= 9900000 and m[0]["reasons"]
        assert ok(a.post(f"{API}/leads/{lead['id']}/share-listings", json={"property_ids": [m[0]["id"]]}))["shared"] == 1
        assert ok(a.get(f"{API}/leads/{lead['id']}"))["stage"] == "matched"

    def test_import_and_export(self):
        csv = f"name,phone,interest,budget\nTEST_Import,{phone()},rent,\"15,000\"\nNo Phone,,buy,\nBad,{phone()},castle,\n=cmd(),{phone()},buy,\n"
        r = ok(admin().post(f"{API}/leads/import", files={"file": ("leads.csv", csv.encode(), "text/csv")}))
        assert r["created"] == 2 and len(r["errors"]) == 2
        out = admin().get(f"{API}/leads/export.csv")
        assert out.status_code == 200 and "\n=cmd" not in out.text and ",=cmd" not in out.text, "text that starts like a formula is made harmless"

    def test_removing_a_persons_data(self):
        a, lead = admin(), make_lead(assigned_to=S["me"])
        assert login("sales.agent").post(f"{API}/leads/{lead['id']}/anonymise", json={"confirm": True}).status_code in (403, 404)
        assert a.post(f"{API}/leads/{lead['id']}/anonymise", json={}).status_code == 422
        ok(a.post(f"{API}/leads/{lead['id']}/anonymise", json={"confirm": True, "reason": "TEST request"}))
        got = ok(a.get(f"{API}/leads/{lead['id']}"))
        assert got["name"] == "Anonymised contact" and got["phone"] is None and all(x["notes"] == "[removed on request]" for x in got["activities"])


class TestCustomers:
    def test_add_find_and_timeline(self):
        a, ph = admin(), phone()
        assert ok(a.get(f"{API}/customers"))["total"] > 10
        c = ok(a.post(f"{API}/customers", json={"name": "TEST_Customer", "phone": ph, "types": ["buyer"], "city": "Erode"}))
        r = a.post(f"{API}/customers", json={"name": "Someone Else", "phone": f"0{ph}"})
        assert r.status_code == 409 and r.json()["existing"]["id"] == c["id"]
        d = ok(a.get(f"{API}/customers/{c['id']}"))
        assert d["name"] == "TEST_Customer" and "timeline" in d
        new = phone()
        ok(a.patch(f"{API}/customers/{c['id']}", json={"phone": new}))
        assert ok(a.get(f"{API}/customers/{c['id']}"))["phone"] == f"+91{new}"

    def test_rights(self):
        assert login("auditor").get(f"{API}/customers").status_code == 200
        assert login("auditor").post(f"{API}/customers", json={"name": "No Way", "phone": phone()}).status_code == 403

    def test_changing_a_number_follows_everywhere(self):
        a, lead = admin(), make_lead()
        new = phone()
        ok(a.patch(f"{API}/customers/{lead['customer_id']}", json={"phone": new}))
        assert ok(a.get(f"{API}/leads/{lead['id']}"))["phone"] == f"+91{new}"

    def test_merging_two_records_of_one_person(self):
        a = admin()
        one, two = make_lead(), make_lead()
        r = a.post(f"{API}/customers/{one['customer_id']}/merge", json={"into_id": two["customer_id"]})
        assert r.status_code == 200, r.text
        assert ok(a.get(f"{API}/leads/{one['id']}"))["customer_id"] == two["customer_id"]
        assert [c["id"] for c in items(a, "/customers", q=one["phone"])] == [two["customer_id"]], "one record is left, found by either number"

    def test_lists_from_excel_in_every_form(self):
        a, one, two = admin(), phone(), phone()
        send = lambda data: a.post(f"{API}/customers/import", files={"file": ("list.csv", data, "text/csv")})  # noqa: E731
        semicolons = f"Name;Phone;Town;Company;Notes;Second number\r\nகுமார் TEST;{one};Erode;Kumar & Co;Calls at night;{phone()}\r\n;;;;;\r\n"
        assert ok(send(semicolons.encode("utf-8-sig")))["created"] == 1
        assert ok(send(f"Name\tPhone\tType\tMarketing consent\rTEST_Mac\t{two}\tbuyer, investor\tyes\r".encode("utf-16")))["created"] == 1
        got = ok(a.get(f"{API}/customers/{items(a, '/customers', q=one)[0]['id']}"))
        assert (got["name"], got["city"], got["organization"], got["notes"]) == ("குமார் TEST", "Erode", "Kumar & Co", "Calls at night") and got["alt_phone"]
        mac = items(a, "/customers", q=two)[0]
        assert set(mac["types"]) == {"buyer", "investor"} and mac["consent"]["marketing"]
        for wrong in (photo(), b"", b"just some text", b"a,b\n1,2\n"):
            r = send(wrong)
            assert r.status_code == 422 and "CSV" in r.json()["detail"], r.text
        out = a.get(f"{API}/customers/export.csv", params={"q": one}).content
        assert out.startswith(b"\xef\xbb\xbf") and "குமார்" in out.decode(), "Excel shows Tamil names as they are"


class TestDeals:
    def test_offer_commission_close_invoice_payment(self):
        a, acc = admin(), login("accountant")
        d, lead, prop = make_deal(signed=False, splits=[{"party": "TEST_CoBroker", "kind": "co_broker", "percent": 25}])
        did = d["id"]
        assert ok(a.get(f"{API}/leads/{lead['id']}"))["stage"] == "negotiation"
        pv = ok(a.post(f"{API}/deals/commission-preview", json={"base_value": 2400000, "rule": {"type": "percent", "value": 2},
                                                                "splits": [{"party": "TEST_CoBroker", "kind": "co_broker", "percent": 25}]}))
        assert pv["gross"] == 48000 and pv["company_net"] == 36000
        assert a.post(f"{API}/deals/{did}/close").status_code == 422, "no signed agreement"
        ok(a.post(f"{API}/deals/{did}/commission", json={"type": "percent", "value": 2, "payer": lead["name"], "agreement_signed": True,
                                                         "splits": [{"party": "TEST_CoBroker", "kind": "co_broker", "percent": 25}]}))
        assert ok(a.post(f"{API}/deals/{did}/close"))["final_commission"] == 48000
        assert a.post(f"{API}/deals/{did}/close").status_code == 409
        assert ok(a.get(f"{API}/leads/{lead['id']}"))["stage"] == "won"
        assert ok(a.get(f"{API}/properties/{prop['id']}"))["status"] == "closed"
        inv = ok(a.post(f"{API}/deals/{did}/invoice"))
        assert inv["subtotal"] == 48000 and a.post(f"{API}/deals/{did}/invoice").status_code == 409
        # the co-broker is paid once
        ok(acc.post(f"{API}/deals/{did}/splits/0/pay", json={"reference": "UTR-CB-1"}))
        assert acc.post(f"{API}/deals/{did}/splits/0/pay", json={"reference": "UTR-CB-1"}).status_code == 409
        body = {"amount": 10000, "method": "upi", "date": day(), "idempotency_key": key()}
        ok(acc.post(f"{API}/invoices/{inv['id']}/payments", json=body))
        assert acc.post(f"{API}/invoices/{inv['id']}/payments", json=body).status_code == 409
        full = ok(acc.get(f"{API}/invoices/{inv['id']}"))
        assert len(full["payments"]) == 1 and full["paid"] == 10000 and full["balance"] == full["total"] - 10000
        assert acc.post(f"{API}/invoices/{inv['id']}/payments", json={**body, "amount": inv["total"] * 2, "idempotency_key": key()}).status_code == 422
        assert is_pdf(a.get(f"{API}/deals/{did}/summary.pdf")) and is_pdf(acc.get(f"{API}/invoices/{inv['id']}/pdf"))

    def test_listing_follows_the_deal(self):
        a, prop = admin(), make_property("sale", 3000000)
        publish(prop["id"])
        d, lead, _ = make_deal(3000000, prop=prop)
        assert ok(a.get(f"{API}/properties/{prop['id']}"))["status"] == "under_offer"
        ok(a.post(f"{API}/deals/{d['id']}/cancel", json={"reason": "Buyer withdrew"}))
        assert ok(a.get(f"{API}/properties/{prop['id']}"))["status"] == "published"
        assert ok(a.get(f"{API}/leads/{lead['id']}"))["stage"] == "matched", "the enquiry goes on"

    def test_other_deals_end_when_one_closes(self):
        a, prop = admin(), make_property("sale", 3100000)
        publish(prop["id"])
        first, _, _ = make_deal(3100000, prop=prop)
        second = ok(a.post(f"{API}/leads/{make_lead()['id']}/convert", json={"property_id": prop["id"], "deal_type": "sale"}))
        ok(a.post(f"{API}/deals/{first['id']}/close"))
        assert ok(a.get(f"{API}/deals/{second['id']}"))["stage"] == "cancelled"
        assert a.post(f"{API}/leads/{make_lead()['id']}/convert", json={"property_id": prop["id"], "deal_type": "sale"}).status_code == 422

    def test_closed_once_when_pressed_ten_times(self):
        d, _, _ = make_deal(1000000)
        with cf.ThreadPoolExecutor(10) as ex:
            codes = sorted(r.status_code for r in ex.map(lambda _: admin().post(f"{API}/deals/{d['id']}/close"), range(10)))
        assert codes == [200] + [409] * 9

    def test_one_open_deal_for_the_same_enquiry_and_property(self):
        d, lead, prop = make_deal(1200000)
        r = admin().post(f"{API}/leads/{lead['id']}/convert", json={"property_id": prop["id"], "deal_type": "sale"})
        assert r.status_code == 409


class TestApprovals:
    def test_commission_change_needs_a_second_person(self):
        a, bm, di = admin(), login("branch.manager"), login("director")
        d, lead, _ = make_deal(1500000, commission=2)
        r = ok(bm.post(f"{API}/deals/{d['id']}/commission", json={"type": "percent", "value": 3, "payer": lead["name"], "reason": "TEST change"}))
        assert r["approval_required"] is True
        aid = r["approval"]["id"]
        assert bm.post(f"{API}/deals/{d['id']}/commission", json={"type": "percent", "value": 4, "payer": lead["name"]}).status_code == 409, "already waiting"
        assert bm.post(f"{API}/approvals/{aid}/decide", json={"approve": True}).status_code == 403
        mine = next(x for x in items(bm, "/approvals") if x["id"] == aid)
        assert mine["can_decide"] is False
        assert next(x for x in items(di, "/approvals", status="pending") if x["id"] == aid)["can_decide"] is True
        ok(di.post(f"{API}/approvals/{aid}/decide", json={"approve": True}))
        assert ok(a.get(f"{API}/deals/{d['id']}"))["commission"]["gross"] == 45000
        assert di.post(f"{API}/approvals/{aid}/decide", json={"approve": True}).status_code == 409

    def test_credit_note(self):
        acc, di = login("accountant"), login("director")
        inv = ok(acc.post(f"{API}/invoices", json={"type": "other", "customer_name": "TEST_Credit", "lines": [{"description": "Work", "qty": 1, "rate": 5000}]}))
        r = ok(acc.post(f"{API}/invoices/{inv['id']}/credit-note", json={"amount": 1000, "reason": "Discount agreed"}))
        assert r["approval_required"] is True
        before = ok(acc.get(f"{API}/invoices/{inv['id']}"))
        assert not before["credit_notes"]
        ok(di.post(f"{API}/approvals/{r['approval']['id']}/decide", json={"approve": True}))
        after = ok(acc.get(f"{API}/invoices/{inv['id']}"))
        assert after["credit_notes"] and after["balance"] == before["balance"] - 1000


class TestToday:
    def test_to_do_and_counts(self):
        for who in ("director", "sales.agent", "property.manager", "accountant", "shortstay.ops", "marketing", "branch.manager", "auditor"):
            s = login(who)
            rows = ok(s.get(f"{API}/today"))
            assert all({"key", "title", "count", "link"} <= set(r) for r in rows), who
            n = ok(s.get(f"{API}/today/counts"))
            assert "counts" in n and "unread" in n, who

    def test_overdue_follow_up_shows_and_goes_away(self):
        a, agent = admin(), login("sales.agent")
        me = ok(agent.get(f"{API}/auth/me"))["id"]
        lead = make_lead(assigned_to=me, next_follow_up="2026-01-05T10:00")
        assert any(x["id"] == lead["id"] for x in items(agent, "/leads", overdue=True))
        ok(a.patch(f"{API}/leads/{lead['id']}", json={"next_follow_up": f"{day(5)}T10:00"}))
        assert not any(x["id"] == lead["id"] for x in items(agent, "/leads", overdue=True))


def test_unknown_records_are_404_not_errors():
    a, nope = admin(), str(uuid.uuid4())
    for p in ("leads", "customers", "deals", "properties", "owners", "leases", "bookings", "invoices", "agreements", "investors", "tickets", "work-orders", "tasks"):
        assert a.get(f"{API}/{p}/{nope}").status_code == 404, p


def test_months_helper():
    assert len(month()) == 7 and make_owner()["code"].startswith("SE-O-")
