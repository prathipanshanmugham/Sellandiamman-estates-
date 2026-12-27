"""Leases, rent, deposits, tenants' bills, what the owner gets each month, and the tenant's and owner's portals."""
import concurrent.futures as cf
from datetime import date, timedelta

import requests
from helpers import (
    API,
    BASE,
    add_months,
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
    month,
    ok,
    pay_rent,
    phone,
    publish,
    tenant_of,
)

LAST = month(-1)


def balances():
    return ok(admin().get(f"{API}/ledger/balances"))


def statement(oid, m=None):
    return ok(admin().get(f"{API}/owners/{oid}/statement", params={"month": m or month()}))


def settle(oid, m=None, **extra):
    return admin().post(f"{API}/owners/{oid}/statement/settle", json={"month": m or month(), **extra})


def lease(lid):
    return ok(admin().get(f"{API}/leases/{lid}"))


class TestSchedules:
    def test_months_and_part_months(self):
        ls = make_lease(rent=30000, start="2026-04-16", end="2027-03-15")
        s = {x["period"]: x["amount"] for x in lease(ls["id"])["schedule"]}
        assert list(s)[0] == "2026-04" and list(s)[-1] == "2027-03" and len(s) == 12
        assert s["2026-04"] == 15000, "15 of 30 days"
        assert s["2026-05"] == 30000 and s["2027-03"] == round(30000 * 15 / 31), "part months are whole rupees"

    def test_yearly_increase(self):
        ls = make_lease(rent=10000, start="2026-01-01", end="2027-12-31", escalation_pct=10, escalation_every_months=12)
        s = {x["period"]: x["amount"] for x in lease(ls["id"])["schedule"]}
        assert s["2026-12"] == 10000 and s["2027-01"] == 11000

    def test_one_lease_at_a_time_for_a_home(self):
        prop = make_property()
        body = {"property_id": prop["id"], "tenant_name": "TEST_T", "start_date": first_of(), "end_date": day(300), "rent": 9000}
        with cf.ThreadPoolExecutor(6) as ex:
            codes = sorted(r.status_code for r in ex.map(lambda _: admin().post(f"{API}/leases", json={**body, "tenant_phone": phone()}), range(6)))
        assert codes == [200] + [409] * 5

    def test_a_let_home_leaves_the_website(self):
        prop = make_property()
        publish(prop["id"])
        make_lease(prop)
        got = ok(admin().get(f"{API}/properties/{prop['id']}"))
        assert got["status"] == "closed" and got["occupancy"] == "occupied"


class TestRent:
    def test_paid_once_and_shown_in_the_ledger(self):
        ls, k = make_lease(), key()
        before = balances()["owner_funds"]["balance"]
        body = {"period": month(), "amount": 15000, "method": "upi", "date": day(), "idempotency_key": k}
        r = ok(admin().post(f"{API}/leases/{ls['id']}/rent", json=body))
        assert r["receipt_no"].startswith("RR-") and admin().post(f"{API}/leases/{ls['id']}/rent", json=body).status_code == 409
        assert round(balances()["owner_funds"]["balance"] - before, 2) >= 15000
        assert is_pdf(admin().get(f"{API}/rent-payments/{r['id']}/receipt.pdf"))

    def test_a_large_sum_covers_several_months(self):
        ls = make_lease(start=first_of(-2), end=day(200), rent=10000)
        r = ok(pay_rent(ls["id"], 25000))
        assert [(x["period"], x["amount"]) for x in r["receipts"]] == [(month(-2), 10000), (month(-1), 10000), (month(), 5000)]
        now = lease(ls["id"])
        assert [x["paid"] for x in now["schedule"][:3]] == [10000, 10000, 5000]
        assert pay_rent(ls["id"], 10_000_000).status_code == 422, "more than the whole lease"

    def test_ten_payments_at_the_same_moment(self):
        ls = make_lease(start=first_of(), end=day(330), rent=10000)
        with cf.ThreadPoolExecutor(10) as ex:
            codes = [r.status_code for r in ex.map(lambda _: pay_rent(ls["id"], 1000, period=month()), range(10))]
        now, taken = lease(ls["id"]), codes.count(200)
        assert taken >= 5 and now["schedule"][0]["paid"] == taken * 1000 == sum(p["amount"] for p in now["payments"]), codes

    def test_no_money_from_the_future(self):
        ls = make_lease()
        assert pay_rent(ls["id"], 1000, day_=day(1)).status_code == 422
        assert pay_rent(ls["id"], -5).status_code == 422

    def test_taking_a_receipt_back(self):
        ls = make_lease()
        r = ok(pay_rent(ls["id"], 15000))
        acc = login("accountant")
        out = acc.post(f"{API}/rent-payments/{r['id']}/reverse", json={"reason": "Cheque returned"})
        assert out.status_code == 200, out.text
        if out.json().get("approval_required"):
            assert lease(ls["id"])["schedule"][0]["paid"] == 15000, "nothing moves before the approval"
            ok(login("director").post(f"{API}/approvals/{out.json()['approval']['id']}/decide", json={"approve": True}))
        now = lease(ls["id"])
        assert now["schedule"][0]["paid"] == 0 and now["payments"][0]["reversed"]
        assert acc.post(f"{API}/rent-payments/{r['id']}/reverse", json={"reason": "Again"}).status_code in (409, 422)

    def test_concession_for_a_month(self):
        ls = make_lease()
        ok(admin().patch(f"{API}/leases/{ls['id']}/months/{month()}", json={"amount": 12000, "reason": "Painting done by tenant"}))
        ok(pay_rent(ls["id"], 12000, period=month()))
        assert lease(ls["id"])["arrears"] == 0
        assert admin().patch(f"{API}/leases/{ls['id']}/months/{month()}", json={"amount": 100, "reason": "Below paid"}).status_code == 422


class TestDeposits:
    def test_received_used_and_returned(self):
        ls = make_lease()
        dep = lambda amount, way, **x: admin().post(f"{API}/leases/{ls['id']}/deposit", json={"amount": amount, "direction": way, "reason": "TEST", "idempotency_key": key(), **x})  # noqa: E731
        assert ok(dep(30000, "in"))["deposit_held"] == 30000
        ok(pay_rent(ls["id"], 5000, method="deposit"))
        assert lease(ls["id"])["deposit_held"] == 25000
        assert dep(26000, "out").status_code == 422
        assert ok(dep(25000, "out"))["deposit_held"] == 0
        moves = len(lease(ls["id"])["deposit_moves"])
        assert pay_rent(ls["id"], 100, method="deposit").status_code == 422
        now = lease(ls["id"])
        assert len(now["deposit_moves"]) == moves and now["schedule"][0]["paid"] == 5000, "a refusal leaves no traces"
        assert all(m["by_name"] for m in now["deposit_moves"])

    def test_only_what_is_held_when_pressed_together(self):
        ls = make_lease()
        ok(admin().post(f"{API}/leases/{ls['id']}/deposit", json={"amount": 10000, "direction": "in", "reason": "TEST", "idempotency_key": key()}))
        with cf.ThreadPoolExecutor(8) as ex:
            codes = [r.status_code for r in ex.map(lambda _: admin().post(f"{API}/leases/{ls['id']}/deposit", json={
                "amount": 4000, "direction": "out", "reason": "TEST", "idempotency_key": key()}), range(8))]
        assert codes.count(200) == 2 and lease(ls["id"])["deposit_held"] == 2000


class TestRenewAndEnd:
    def test_renewal_continues_the_same_lease(self):
        ls = make_lease(start=first_of(-10), end=(date.fromisoformat(first_of(1)) - timedelta(days=1)).isoformat(), rent=10000)
        new_end = (date.fromisoformat(add_months(first_of(1), 11)) - timedelta(days=1)).isoformat()
        r = ok(admin().post(f"{API}/leases/{ls['id']}/renew", json={"end_date": new_end, "rent": 11000}))
        s = {x["period"]: x["amount"] for x in lease(ls["id"])["schedule"]}
        assert r["end_date"] == new_end and s[month()] == 10000 and s[month(1)] == 11000 and len(s) == len(set(s))
        assert admin().post(f"{API}/leases/{ls['id']}/renew", json={"end_date": day(-400), "rent": 11000}).status_code == 422

    def test_ending_early_charges_up_to_that_day(self):
        ls = make_lease(start=first_of(-1), end=day(300), rent=31000)
        end = f"{LAST}-10"
        ok(admin().post(f"{API}/leases/{ls['id']}/terminate", json={"end_date": end, "reason": "TEST"}))
        now = lease(ls["id"])
        days = (date.fromisoformat(first_of()) - date.fromisoformat(first_of(-1))).days
        assert now["status"] == "ended" and len(now["schedule"]) == 1 and now["schedule"][0]["amount"] == round(31000 * 10 / days)
        assert admin().post(f"{API}/leases/{ls['id']}/terminate", json={"reason": "Again"}).status_code == 422
        assert ok(admin().get(f"{API}/properties/{ls['property_id']}"))["occupancy"] == "vacant"
        home = make_property("rent", 9000)
        publish(home["id"])
        let = make_lease(prop=home, rent=9000)
        state = lambda: [ok(admin().get(f"{API}/properties/{home['id']}"))[k] for k in ("status", "occupancy", "closed_as")]  # noqa: E731
        assert state() == ["closed", "occupied", "rented"]
        ok(admin().post(f"{API}/leases/{let['id']}/terminate", json={"reason": "TEST"}))
        assert state() == ["ready_to_market", "vacant", None], "an empty home waits to be published again"
        assert pay_rent(ls["id"], 1000).status_code == 200, "what is owed can still be collected"

    def test_rent_paid_for_days_after_the_end_goes_back(self):
        a, ls = admin(), make_lease(start=first_of(-2), end=day(300), rent=30000)
        oid, two = ls["owner_id"], month(-2)
        for period in (LAST, month()):  # the oldest month stays open
            ok(pay_rent(ls["id"], 30000, period=period))
        back = lambda k=None, **x: a.post(f"{API}/leases/{ls['id']}/rent-back", json={"method": "upi", "date": day(0), "idempotency_key": k or key(), **x})  # noqa: E731
        assert back().status_code == 422, "nothing was paid too much yet"
        ok(a.post(f"{API}/leases/{ls['id']}/terminate", json={"end_date": f"{LAST}-10", "reason": "TEST"}))
        now = lease(ls["id"])
        kept = now["schedule"][1]["amount"]
        assert now["to_refund"] == 60000 - kept and now["arrears"] == 30000
        assert any(x["id"] == ls["id"] for x in items(a, "/leases", status="deposit")), "on the list of money to give back"
        assert back(date=day(2)).status_code == 422
        once = key()
        out = ok(back(once))
        assert out["given_back"] == 30000 - kept and back(once).status_code in (409, 422)
        now = lease(ls["id"])
        assert (now["to_refund"], now["arrears"]) == (0, 0) and {s["period"]: s["paid"] for s in now["schedule"]} == {two: 30000, LAST: kept, month(): 0}
        assert round(sum(p["amount"] for p in now["payments"]), 2) == 30000 + kept
        assert not any(x["id"] == ls["id"] for x in items(a, "/leases", status="deposit"))
        st = statement(oid)
        assert st["rent_collected"] == 30000 + kept and any("given back to the tenant" in x["text"] for x in st["lines"])
        gone, moved = next(p for p in now["payments"] if p["amount"] < 0 and p["method"] == "upi"), next(p for p in now["payments"] if p["method"] == "moved")
        assert is_pdf(a.get(f"{API}/rent-payments/{gone['id']}/receipt.pdf"))
        assert login("director").post(f"{API}/rent-payments/{moved['id']}/reverse", json={"reason": "TEST"}).status_code == 422
        ok(login("director").post(f"{API}/rent-payments/{gone['id']}/reverse", json={"reason": "Transfer came back"}))
        assert lease(ls["id"])["to_refund"] == 30000 - kept, "it is to be given back again"

    def test_a_cheque_that_bounces_after_rent_went_back(self):
        ls = make_lease(start=first_of(-1), end=day(300), rent=30000)
        r = ok(pay_rent(ls["id"], 30000, period=LAST))
        ok(admin().post(f"{API}/leases/{ls['id']}/terminate", json={"end_date": f"{LAST}-10", "reason": "TEST"}))
        kept = lease(ls["id"])["schedule"][0]["amount"]
        ok(admin().post(f"{API}/leases/{ls['id']}/rent-back", json={"date": day(0), "idempotency_key": key()}))
        ok(login("director").post(f"{API}/rent-payments/{r['id']}/reverse", json={"reason": "Cheque returned"}))
        assert lease(ls["id"])["arrears"] == 30000, "the rent, and what was given back"
        assert kept < 30000 and pay_rent(ls["id"], 30000).status_code == 200

    def test_lists_tell_what_needs_attention(self):
        ls = make_lease(start=first_of(-3), end=day(30), rent=5000)
        rows = ok(admin().get(f"{API}/leases", params={"status": "ending", "limit": 200}))
        assert any(x["id"] == ls["id"] for x in rows["items"]) and {"arrears", "ending", "expired", "deposit"} <= set(rows["counts"])
        late = next(x for x in items(admin(), "/leases", status="arrears") if x["id"] == ls["id"])
        assert late["arrears"] >= 15000 and "schedule" not in late


class TestOwnerStatements:
    def test_a_repair_is_paid_by_who_owned_the_home_then(self):
        a, home, new = admin(), make_property(), make_owner()
        was = home["owner_id"]
        wo = ok(a.post(f"{API}/work-orders", json={"property_id": home["id"], "title": "TEST_ Roof", "charge_to": "owner"}))
        ok(a.patch(f"{API}/work-orders/{wo['id']}", json={"status": "completed", "actual_cost": 4000, "completed_on": day(-1)}))
        ok(a.patch(f"{API}/properties/{home['id']}", json={"owner_id": new["id"]}))
        assert (statement(was)["expenses"], statement(new["id"])["expenses"]) == (4000, 0)

    def test_month_of_rent_fee_repair_and_bill(self):
        a, ls = admin(), make_lease(start=first_of(-1), end=day(300))
        oid = ls["owner_id"]
        ok(pay_rent(ls["id"], 15000, day_=f"{LAST}-05", period=LAST))
        wo = ok(a.post(f"{API}/work-orders", json={"property_id": ls["property_id"], "title": "TEST_ Tap", "charge_to": "owner"}))
        ok(a.patch(f"{API}/work-orders/{wo['id']}", json={"status": "in_progress"}))
        ok(a.patch(f"{API}/work-orders/{wo['id']}", json={"status": "completed", "actual_cost": 1000, "completed_on": f"{LAST}-20"}))
        c = ok(a.post(f"{API}/leases/{ls['id']}/charges", json={"kind": "water", "period": LAST, "amount": 300, "due_date": f"{LAST}-10", "mode": "collect", "payee": "owner"}))
        ok(a.post(f"{API}/charges/{c['id']}/pay", json={"amount": 300, "date": f"{LAST}-09", "method": "upi", "idempotency_key": key()}))
        st = statement(oid, LAST)
        assert (st["rent_collected"], st["management_fee"], st["expenses"], st["charges_collected"], st["net_payable"]) == (15000, 1200, 1000, 300, 13100)
        assert any(o["id"] == oid for o in ok(a.get(f"{API}/owner-statements/waiting", params={"month": LAST}))["owners"])
        done = ok(settle(oid, LAST))
        assert done["net_payable"] == 13100 and settle(oid, LAST).status_code == 409
        assert statement(oid)["rent_collected"] == 0, "nothing is paid twice"
        ok(login("accountant").post(f"{API}/owner-statements/{done['id']}/mark-paid", json={"reference": "NEFT-1"}))
        assert login("accountant").post(f"{API}/owner-statements/{done['id']}/mark-paid", json={"reference": "NEFT-1"}).status_code == 409
        assert is_pdf(a.get(f"{API}/owners/{oid}/statement.pdf", params={"month": LAST}))

    def test_rent_that_comes_after_settling_is_not_forgotten(self):
        """The old app only counted rent by its month: late rent for a settled month was never paid to the owner."""
        ls = make_lease(start=first_of(-2), end=day(300), rent=10000, mgmt_fee_pct=0)
        oid = ls["owner_id"]
        ok(pay_rent(ls["id"], 10000, day_=f"{LAST}-05", period=month(-2)))
        ok(settle(oid, LAST))
        ok(pay_rent(ls["id"], 10000, period=LAST))
        assert statement(oid)["net_payable"] == 10000

    def test_costs_above_the_rent_are_carried_forward(self):
        a, ls = admin(), make_lease(start=first_of(-1), end=day(300), rent=5000, mgmt_fee_pct=0)
        oid = ls["owner_id"]
        wo = ok(a.post(f"{API}/work-orders", json={"property_id": ls["property_id"], "title": "TEST_ Roof", "charge_to": "owner"}))
        ok(a.patch(f"{API}/work-orders/{wo['id']}", json={"status": "in_progress"}))
        ok(a.patch(f"{API}/work-orders/{wo['id']}", json={"status": "completed", "actual_cost": 8000, "completed_on": f"{LAST}-15"}))
        ok(pay_rent(ls["id"], 5000, day_=f"{LAST}-05", period=LAST))
        st = ok(settle(oid, LAST))
        assert st["net_payable"] == -3000 and st["payout_status"] == "carried_forward"
        ok(pay_rent(ls["id"], 5000, period=month()))
        now = statement(oid)
        assert now["brought_forward"] == -3000 and now["net_payable"] == 2000

    def test_leaving_a_line_out_and_undoing(self):
        ls = make_lease(start=first_of(-1), end=day(300), rent=10000, mgmt_fee_pct=0)
        oid = ls["owner_id"]
        ok(pay_rent(ls["id"], 10000, day_=f"{LAST}-05", period=LAST))
        ok(pay_rent(ls["id"], 4000, day_=f"{LAST}-25"))
        lines = statement(oid, LAST)["lines"]
        assert len(lines) == 2
        st = ok(settle(oid, LAST, leave_out=[next(x["id"] for x in lines if x["amount"] == 4000)]))
        assert st["net_payable"] == 10000 and statement(oid)["net_payable"] == 4000
        ok(login("accountant").post(f"{API}/owner-statements/{st['id']}/undo", json={"reason": "Wrong month"}))
        assert statement(oid, LAST)["net_payable"] == 14000
        ok(settle(oid, LAST))

    def test_a_receipt_taken_back_after_the_payout_is_taken_off_the_next_one(self):
        ls = make_lease(start=first_of(-1), end=day(300), rent=10000, mgmt_fee_pct=10)
        oid = ls["owner_id"]
        r = ok(pay_rent(ls["id"], 10000, day_=f"{LAST}-05", period=LAST))
        st = ok(settle(oid, LAST))
        ok(login("accountant").post(f"{API}/owner-statements/{st['id']}/mark-paid", json={"reference": "NEFT-2"}))
        ok(admin().post(f"{API}/rent-payments/{r['id']}/reverse", json={"reason": "Bounced"}))
        ok(pay_rent(ls["id"], 10000, period=month()))
        now = statement(oid)
        assert now["net_payable"] == 0 and now["rent_collected"] == 0, now

    def test_settled_together_only_once(self):
        ls = make_lease(start=first_of(-1), end=day(300))
        ok(pay_rent(ls["id"], 15000, day_=f"{LAST}-05", period=LAST))
        with cf.ThreadPoolExecutor(8) as ex:
            codes = sorted(r.status_code for r in ex.map(lambda _: settle(ls["owner_id"], LAST), range(8)))
        assert codes == [200] + [409] * 7

    def test_many_owners_in_one_go(self):
        leases = [make_lease(start=first_of(-1), end=day(300)) for _ in range(3)]
        for ls in leases:
            ok(pay_rent(ls["id"], 15000, day_=f"{LAST}-05", period=LAST))
        r = ok(admin().post(f"{API}/owner-statements/settle", json={"month": LAST, "owner_ids": [x["owner_id"] for x in leases] + ["nobody"]}))
        assert len(r["settled"]) == 3 and len(r["failed"]) == 1

    def test_ledgers_balance_for_an_owner(self):
        """Everything received for an owner either went out to them, to our fee, to repairs, or is still held."""
        ls = make_lease(start=first_of(-1), end=day(300))
        ok(pay_rent(ls["id"], 15000, day_=f"{LAST}-05", period=LAST))
        st = ok(settle(ls["owner_id"], LAST))
        ok(login("accountant").post(f"{API}/owner-statements/{st['id']}/mark-paid", json={"reference": "NEFT-3"}))
        rows = [e for e in items(admin(), "/ledger", ledger="owner_funds") if e["ref_id"] in (st["id"], *[p["id"] for p in lease(ls["id"])["payments"]])]
        assert round(sum(e["amount"] * (1 if e["direction"] == "in" else -1) for e in rows), 2) == 0


class TestTenantBills:
    def test_meter_bill_is_units_times_rate_plus_fixed(self):
        a, ls = admin(), make_lease()
        url = f"{API}/leases/{ls['id']}/charges"
        c = ok(a.post(url, json={"kind": "electricity", "period": "2026-11", "period_to": "2026-12", "reading_prev": 100, "reading_curr": 350.5, "rate": 6,
                                 "fixed": 50, "due_date": "2026-12-20", "mode": "collect", "payee": "owner"}))
        assert c["units"] == 250.5 and c["amount"] == 1553.0 and c["label"] == "Electricity (EB) Nov–Dec 2026"
        assert a.post(url, json={"kind": "electricity", "period": "2026-11", "reading_prev": 400, "reading_curr": 300, "rate": 6, "due_date": "2026-12-20"}).status_code == 422
        ok(a.delete(f"{API}/charges/{c['id']}"))

    def test_collected_bill_shows_to_tenant_and_owner(self):
        a, t, o = admin(), login("tenant"), login("owner")
        ls = ok(t.get(f"{API}/tenant/overview"))["leases"][0]
        c = ok(a.post(f"{API}/leases/{ls['id']}/charges", json={"kind": "water", "period": month(), "amount": 450, "due_date": day(5), "mode": "collect", "payee": "owner"}))
        p = ok(a.post(f"{API}/charges/{c['id']}/pay", json={"amount": 450, "date": day(), "method": "upi", "reference": "T1", "idempotency_key": key()}))
        assert p["receipt_no"].startswith("BR-") and p["bill_status"] == "paid"
        assert a.post(f"{API}/charges/{c['id']}/pay", json={"amount": 1, "date": day(), "method": "upi", "idempotency_key": key()}).status_code == 422
        mine = next(b for b in ok(t.get(f"{API}/tenant/bills")) if b["id"] == c["id"])
        assert mine["status"] == "paid" and mine["payments"][0]["receipt_no"] == p["receipt_no"] and "payee" not in mine and "owner_id" not in mine
        assert is_pdf(t.get(f"{API}/tenant/bill-receipts/{p['id']}/pdf"))
        st = ok(o.get(f"{API}/portal/statements/{month()}"))
        assert any(x["receipt_no"] == p["receipt_no"] for x in st["charge_items"])
        assert any(b["id"] == c["id"] for b in ok(o.get(f"{API}/portal/bills")))

    def test_bill_the_tenant_pays_direct_makes_no_money_move(self):
        a, ls = admin(), make_lease()
        c = ok(a.post(f"{API}/leases/{ls['id']}/charges", json={"kind": "maintenance", "period": "2026-11", "amount": 1200, "due_date": "2026-11-10", "mode": "direct"}))
        p = ok(a.post(f"{API}/charges/{c['id']}/pay", json={"amount": 1200, "date": "2026-11-05", "method": "upi", "idempotency_key": key()}))
        assert p["receipt_no"] is None and p["bill_status"] == "paid"
        assert not items(a, "/ledger", ref_id=p["id"])

    def test_waive_and_delete(self):
        a, ls = admin(), make_lease()
        new = lambda: ok(a.post(f"{API}/leases/{ls['id']}/charges", json={"kind": "parking", "period": "2026-11", "amount": 500, "due_date": "2026-11-10"}))  # noqa: E731
        c, d = new(), new()
        ok(a.post(f"{API}/charges/{c['id']}/waive", json={"reason": "Goodwill"}))
        ok(a.post(f"{API}/charges/{d['id']}/pay", json={"amount": 200, "date": "2026-12-01", "method": "cash", "idempotency_key": key()}))
        assert a.delete(f"{API}/charges/{d['id']}").status_code == 422
        ok(a.post(f"{API}/charges/{d['id']}/waive", json={"reason": "Rest let go"}))
        assert a.post(f"{API}/charges/{d['id']}/pay", json={"amount": 100, "date": day(), "method": "cash", "idempotency_key": key()}).status_code == 422

    def test_company_bill_is_company_income(self):
        a, ls = admin(), make_lease()
        c = ok(a.post(f"{API}/leases/{ls['id']}/charges", json={"kind": "cleaning", "period": "2026-11", "amount": 700, "due_date": "2026-11-10", "payee": "company"}))
        p = ok(a.post(f"{API}/charges/{c['id']}/pay", json={"amount": 700, "date": day(), "method": "upi", "idempotency_key": key()}))
        rows = items(a, "/ledger", ref_id=p["id"])
        assert rows and all(e["ledger"] == "company" for e in rows)


class TestTenantPays:
    def test_tells_us_and_staff_confirm(self):
        pm = login("property.manager")
        ls = make_lease(manager_id=ok(pm.get(f"{API}/auth/me"))["id"])
        t = tenant_of(ls)
        full = ok(t.get(f"{API}/tenant/leases/{ls['id']}"))
        due = next(s for s in full["schedule"] if s["paid"] < s["amount"])
        pay = ok(t.get(f"{API}/tenant/pay", params={"lease_id": ls["id"], "kind": "rent", "period": due["period"]}))
        assert pay["amount"] == due["amount"] - due["paid"] and pay["upi_uri"].startswith("upi://pay?") and "<svg" in pay["qr_svg"]
        body = {"kind": "rent", "period": due["period"], "amount": pay["amount"], "date": day(), "method": "upi", "reference": "UTR123", "idempotency_key": key()}
        url = f"{API}/tenant/leases/{ls['id']}/payment-notices"
        n = ok(t.post(url, json=body))
        assert t.post(url, json=body).status_code == 409 and t.post(url, json={**body, "idempotency_key": key()}).status_code == 409
        assert any(x["id"] == n["id"] for x in items(pm, "/payment-notices"))
        r = ok(pm.post(f"{API}/payment-notices/{n['id']}/confirm", json={}))
        assert r["receipt_no"].startswith("RR-") and pm.post(f"{API}/payment-notices/{n['id']}/confirm", json={}).status_code == 409
        after = ok(t.get(f"{API}/tenant/leases/{ls['id']}"))
        assert any(p["receipt_no"] == r["receipt_no"] for p in after["payments"]) and next(x for x in after["notices"] if x["id"] == n["id"])["status"] == "confirmed"

    def test_everything_due_at_once(self):
        """A tenant can pay rent and bills together; confirming gives a receipt for each part."""
        a, ls = admin(), make_lease(start=first_of(-1), end=day(300), rent=8000)
        ok(a.post(f"{API}/leases/{ls['id']}/charges", json={"kind": "water", "period": LAST, "amount": 250, "due_date": day(-3)}))
        t = tenant_of(ls)
        pay = ok(t.get(f"{API}/tenant/pay", params={"lease_id": ls["id"], "kind": "all"}))
        assert pay["amount"] == sum(p["amount"] for p in pay["parts"]) and {p["kind"] for p in pay["parts"]} == {"rent", "charge"}
        mine = next(x for x in ok(t.get(f"{API}/tenant/overview"))["leases"] if x["id"] == ls["id"])
        assert mine["due_now"]["total"] == pay["amount"] and mine["due_now"]["bills"] == 250, "the home page and the payment window say the same"
        n = ok(t.post(f"{API}/tenant/leases/{ls['id']}/payment-notices", json={"kind": "all", "amount": pay["amount"], "date": day(), "method": "upi", "idempotency_key": key()}))
        ok(a.post(f"{API}/payment-notices/{n['id']}/confirm", json={}))
        now = lease(ls["id"])
        assert now["arrears"] == 0 and all(c["status"] == "paid" for c in now["charges"])

    def test_rejected_with_a_reason(self):
        a, t = admin(), login("tenant")
        ls = ok(t.get(f"{API}/tenant/overview"))["leases"][0]
        c = ok(a.post(f"{API}/leases/{ls['id']}/charges", json={"kind": "parking", "period": month(), "amount": 222, "due_date": day(9)}))
        n = ok(t.post(f"{API}/tenant/leases/{ls['id']}/payment-notices", json={"kind": "charge", "charge_id": c["id"], "amount": 222, "date": day(), "method": "upi",
                                                                               "idempotency_key": key()}))
        assert a.post(f"{API}/payment-notices/{n['id']}/reject", json={"reason": "x"}).status_code == 422
        ok(a.post(f"{API}/payment-notices/{n['id']}/reject", json={"reason": "Not in our account"}))

    def test_other_peoples_leases_stay_hidden(self):
        t, other = login("tenant"), make_lease()
        assert t.get(f"{API}/tenant/leases/{other['id']}").status_code == 404
        assert t.get(f"{API}/tenant/pay", params={"lease_id": other["id"]}).status_code == 404
        r = ok(pay_rent(other["id"], 1000))
        assert t.get(f"{API}/tenant/rent-receipts/{r['id']}/pdf").status_code == 404
        assert login("owner").get(f"{API}/portal/rent-receipts/{r['id']}/pdf").status_code == 404


class TestOwnerPortal:
    def test_what_an_owner_sees(self):
        o = login("owner")
        ov = ok(o.get(f"{API}/portal/overview"))
        assert ov["properties"] and all("internal_address" not in p and "notes_internal" not in p for p in ov["properties"])
        leases = ok(o.get(f"{API}/portal/leases"))
        assert leases and all("tenant_phone" not in x for x in leases)
        st = ok(o.get(f"{API}/portal/statements"))
        assert st["months"] and is_pdf(o.get(f"{API}/portal/statements/{st['months'][0]}/pdf"))
        one = ok(o.get(f"{API}/portal/statements/{st['settled'][0]['month']}"))
        assert isinstance(one["expenses"], (int, float)) and round(sum(e["amount"] for e in one["expense_items"]), 2) == round(one["expenses"] + one.get("owner_paid", 0), 2)
        pay = next(p for x in leases for p in x["payments"])
        assert is_pdf(o.get(f"{API}/portal/rent-receipts/{pay['id']}/pdf"))

    def test_shared_documents(self):
        a, o = admin(), login("owner")
        pid = ok(o.get(f"{API}/portal/overview"))["properties"][0]["id"]
        d = ok(a.post(f"{API}/documents", data={"entity_type": "property", "entity_id": pid, "doc_type": "management_agreement"},
                      files={"file": (f"auth {key()[:6]}.pdf", b"%PDF-1.4 test", "application/pdf")}))
        seen = lambda: {x["id"] for x in ok(o.get(f"{API}/my/documents"))}  # noqa: E731
        assert d["id"] not in seen() and o.post(f"{API}/my/documents/{d['id']}/link").status_code == 404
        ok(a.patch(f"{API}/documents/{d['id']}/share", json={"with": "owner", "share": True}))
        assert d["id"] in seen()
        link = ok(o.post(f"{API}/my/documents/{d['id']}/link"))["url"]
        f = requests.get(BASE + link)
        assert f.status_code == 200 and f.content.startswith(b"%PDF")


def test_rights_on_rent():
    ls = make_lease()
    assert login("marketing").get(f"{API}/leases").status_code == 403
    assert login("auditor").get(f"{API}/leases").status_code == 200
    assert pay_rent(ls["id"], 100, who=login("auditor")).status_code == 403
    assert pay_rent(ls["id"], 100, who=login("accountant")).status_code == 200, "accountants record rent"
    assert make_owner()["id"]
