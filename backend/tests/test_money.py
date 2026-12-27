"""Invoices, expenses, the ledger, investors, dashboards and reports."""
import concurrent.futures as cf

from helpers import API, admin, day, first_of, is_pdf, items, key, login, make_owner, month, ok, phone, tag


def make_invoice(rate=1000, **extra):
    return ok(login("accountant").post(f"{API}/invoices", json={"type": "other", "customer_name": f"TEST_{tag()}", "lines": [{"description": "Work", "qty": 1, "rate": rate}], **extra}))


def pay(inv, amount, **extra):
    return login("accountant").post(f"{API}/invoices/{inv['id']}/payments", json={"amount": amount, "method": "upi", "date": day(), "idempotency_key": key(), **extra})


class TestInvoices:
    def test_overpaying_together_is_not_possible(self):
        inv = make_invoice(1000)
        with cf.ThreadPoolExecutor(8) as ex:
            codes = [r.status_code for r in ex.map(lambda _: pay(inv, 400), range(8))]
        now = ok(admin().get(f"{API}/invoices/{inv['id']}"))
        assert codes.count(200) == 2 and now["paid"] == 800 == sum(p["amount"] for p in now["payments"])

    def test_receipt_taken_back(self):
        inv = make_invoice(500)
        p = ok(pay(inv, 500))
        assert ok(admin().get(f"{API}/invoices/{inv['id']}"))["status"] == "paid"
        ok(admin().post(f"{API}/payments/{p['id']}/reverse", json={"reason": "Cheque returned"}))
        now = ok(admin().get(f"{API}/invoices/{inv['id']}"))
        assert now["status"] != "paid" and now["balance"] == 500
        assert admin().post(f"{API}/payments/{p['id']}/reverse", json={"reason": "Again"}).status_code in (409, 422)
        assert is_pdf(admin().get(f"{API}/payments/{p['id']}/receipt.pdf"))

    def test_totals_on_the_list(self):
        make_invoice(1234)
        d = ok(login("accountant").get(f"{API}/invoices", params={"limit": 1}))
        assert d["owed"] >= 1234 and "overdue" in d and len(d["items"]) == 1


class TestLedger:
    def test_reversal_needs_approval_and_balances(self):
        acc = login("accountant")
        e = ok(acc.post(f"{API}/expenses", json={"date": day(), "category": "misc", "description": f"TEST_ {tag()}", "amount": 100, "gst_amount": 18}))
        assert sum(x["amount"] for x in items(acc, "/ledger", ref_id=e["id"])) == 118
        r = ok(acc.post(f"{API}/expenses/{e['id']}/reverse", json={"reason": "Entered twice"}))
        assert r["approval_required"]
        assert login("director").post(f"{API}/approvals/{r['approval']['id']}/decide", json={"approve": True}).status_code == 200
        rows = items(acc, "/ledger", ref_id=e["id"])
        assert round(sum(x["amount"] * (1 if x["direction"] == "in" else -1) for x in rows), 2) == 0
        assert not any(x["id"] == e["id"] for x in items(acc, "/expenses")) or next(x for x in items(acc, "/expenses") if x["id"] == e["id"])["reversed"]

    def test_expense_from_an_owners_money(self):
        acc, ow = login("accountant"), make_owner()
        assert acc.post(f"{API}/expenses", json={"date": day(), "category": "tax", "description": "Property tax", "amount": 900, "paid_from": "owner_funds"}).status_code == 422
        ok(acc.post(f"{API}/expenses", json={"date": day(), "category": "tax", "description": "Property tax", "amount": 900, "paid_from": "owner_funds", "owner_id": ow["id"]}))
        st = ok(admin().get(f"{API}/owners/{ow['id']}/statement", params={"month": month()}))
        assert st["owner_paid"] == 900 and st["net_payable"] == -900

    def test_filters_and_sums(self):
        d = ok(admin().get(f"{API}/ledger", params={"ledger": "company", "limit": 5}))
        assert len(d["items"]) <= 5 and d["in"] > 0 and all(e["ledger"] == "company" for e in d["items"])
        e = ok(admin().get(f"{API}/expenses", params={"frm": first_of(-1), "to": day(), "limit": 3}))
        assert "amount" in e and "categories" in e

    def test_who_may_see_it(self):
        for p in ("invoices", "ledger", "users", "expenses"):
            assert login("sales.agent").get(f"{API}/{p}").status_code == 403, p


class TestInvestors:
    def project(self, **extra):
        return ok(admin().post(f"{API}/inv-projects", json={"name": f"TEST_Pool {tag()}", "kind": "commercial_lease", "city": "Erode", "target_raise": 1000000, "min_ticket": 1000,
                                                            "start_date": first_of(-12), "horizon_months": 36, "status": "open", **extra}))

    def investor(self):
        return ok(admin().post(f"{API}/investors", json={"name": f"TEST_Inv {tag()}", "phone": phone()}))

    def put(self, i, p, amount, when):
        return ok(admin().post(f"{API}/investments", json={"investor_id": i["id"], "project_id": p["id"], "amount": amount, "date": when, "reference": f"R-{key()[:8]}"}))

    def test_a_later_investor_pays_the_price_of_the_day(self):
        """When the project has doubled, new money buys half the share; the first investor's value does not move."""
        a, p = admin(), self.project()
        one, two = self.investor(), self.investor()
        self.put(one, p, 100000, first_of(-10))
        ok(a.post(f"{API}/inv-projects/{p['id']}/valuations", json={"date": first_of(-5), "value": 200000}))
        value = lambda i: ok(a.get(f"{API}/investors/{i['id']}"))["totals"]["current_value"]  # noqa: E731
        assert value(one) == 200000
        self.put(two, p, 100000, first_of(-4))
        assert round(value(one)) == 200000 and round(value(two)) == 100000

    def test_payout_splits_to_the_last_paisa_and_can_be_taken_back(self):
        a, p = admin(), self.project()
        people = [self.investor() for _ in range(3)]
        for i, amount in zip(people, (100000, 100000, 100000), strict=True):
            self.put(i, p, amount, first_of(-6))
        body = {"date": first_of(-1), "kind": "rental_income", "amount": 100, "tds_pct": 10, "period": "Q1", "reference": f"B-{tag()}", "idempotency_key": key()}
        r = ok(a.post(f"{API}/inv-projects/{p['id']}/distribute", json=body))
        assert round(sum(x["gross"] for x in r["rows"]), 2) == 100
        assert a.post(f"{API}/inv-projects/{p['id']}/distribute", json=body).status_code == 409
        ok(a.post(f"{API}/distributions/{r['batch_id']}/reverse", json={"reason": "Wrong month"}))
        assert ok(a.get(f"{API}/inv-projects/{p['id']}"))["distributions"] == []

    def test_same_reference_is_recorded_once(self):
        a, p, i = admin(), self.project(), self.investor()
        body = {"investor_id": i["id"], "project_id": p["id"], "amount": 5000, "date": first_of(-1), "reference": f"NEFT-{tag()}"}
        with cf.ThreadPoolExecutor(6) as ex:
            codes = sorted(r.status_code for r in ex.map(lambda _: a.post(f"{API}/investments", json=body), range(6)))
        assert codes == [200] + [409] * 5
        m = ok(a.get(f"{API}/investors/{i['id']}"))["holdings"][0]
        ok(a.post(f"{API}/investments/{m['id']}/reverse", json={"reason": "Wrong investor"}))
        ok(a.post(f"{API}/investments", json=body))

    def test_exit(self):
        a, p, i = admin(), self.project(), self.investor()
        m = self.put(i, p, 50000, first_of(-6))
        assert a.post(f"{API}/investments/{m['id']}/exit", json={"date": "2020-01-01", "amount": 1, "reference": "EXIT"}).status_code == 422
        ok(a.post(f"{API}/investments/{m['id']}/exit", json={"date": day(), "amount": 60000, "reference": "EXIT-1"}))
        assert a.post(f"{API}/investments/{m['id']}/exit", json={"date": day(), "amount": 60000, "reference": "EXIT-1"}).status_code == 409

    def test_investor_portal(self):
        inv = login("investor")
        o = ok(inv.get(f"{API}/investor/overview"))
        assert o["holdings"] and o["totals"]["invested"] > 0 and ok(inv.get(f"{API}/investor/payouts"))
        assert is_pdf(inv.get(f"{API}/investor/statement.pdf"))
        docs = ok(inv.get(f"{API}/my/documents"))
        assert docs and inv.post(f"{API}/my/documents/{docs[0]['id']}/link").status_code == 200
        mine = {h["id"] for h in o["holdings"]}
        others = [h for i in items(admin(), "/investors") for h in ok(admin().get(f"{API}/investors/{i['id']}"))["holdings"] if h["id"] not in mine]
        assert inv.get(f"{API}/investor/holdings/{others[0]['id']}").status_code == 404
        assert inv.get(f"{API}/investor/holdings/{next(iter(mine))}").status_code == 200

    def test_rights(self):
        assert login("sales.agent").get(f"{API}/investors").status_code == 403


class TestDashboards:
    def test_every_role_gets_its_own(self):
        for who in ("director", "branch.manager", "sales.agent", "property.manager", "accountant", "marketing", "shortstay.ops", "auditor"):
            assert login(who).get(f"{API}/dashboard").status_code == 200, who
        assert "finance" not in ok(login("sales.agent").get(f"{API}/dashboard"))

    def test_ceo_view(self):
        d = login("director")
        r = ok(d.get(f"{API}/ceo/dashboard", params={"frm": "2026-01-01", "to": "2026-12-31"}))
        assert 0 <= r["score"] <= 100 and len(r["pillars"]) == 6 and len(r["league"]) >= 5
        assert ok(d.get(f"{API}/ceo/dashboard", params={"branch": "br-namakkal"}))["filters"]["branch"] == "br-namakkal"
        assert ok(d.get(f"{API}/ceo/dashboard", params={"city": "Erode"}))["filters"]["city"] == "Erode"
        assert d.get(f"{API}/ceo/dashboard", params={"frm": "2026-05-01", "to": "2026-01-01"}).status_code == 422
        assert is_pdf(d.get(f"{API}/ceo/report.pdf", params={"frm": "2026-04-01", "to": "2026-09-30", "branch": "br-erode"}))
        assert "Health score" in d.get(f"{API}/ceo/report.csv").text
        assert login("sales.agent").get(f"{API}/ceo/dashboard").status_code == 403
        assert login("branch.manager").get(f"{API}/ceo/dashboard", params={"branch": "br-namakkal"}).status_code == 403
        assert login("branch.manager").get(f"{API}/ceo/dashboard").status_code == 200

    def test_both_dashboards_agree_on_revenue(self):
        d, frm, to = login("director"), first_of(-3), day()
        ceo = ok(d.get(f"{API}/ceo/dashboard", params={"frm": frm, "to": to}))
        dash = ok(d.get(f"{API}/dashboard", params={"frm": frm, "to": to}))
        assert dash["finance"]["revenue"] == ceo["kpis"]["revenue"], (dash["finance"], ceo["kpis"])

    def test_reports(self):
        d = login("director")
        names = [r["name"] for r in ok(d.get(f"{API}/reports"))]
        assert {"invoices", "ledger", "rent"} <= set(names)
        for n in names:
            r = d.get(f"{API}/reports/{n}.csv")
            assert r.status_code == 200 and "," in r.text, n
        seen = {r["name"] for r in ok(login("sales.agent").get(f"{API}/reports"))}
        assert "ledger" not in seen and login("sales.agent").get(f"{API}/reports/ledger.csv").status_code == 403
