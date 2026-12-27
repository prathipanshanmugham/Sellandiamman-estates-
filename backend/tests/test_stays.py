"""Short stays: bookings, nights, prices, platform calendars, settling with the owner."""
import concurrent.futures as cf
from datetime import date, timedelta

import requests
from helpers import API, add_months, admin, book, day, first_of, items, key, login, make_stay_home, month, ok, phone, tag, visitor


def plus(iso, n):
    return (date.fromisoformat(iso) + timedelta(days=n)).isoformat()


def ics(*events):
    out = ["BEGIN:VCALENDAR", "VERSION:2.0"]
    for uid, start, end, summary in events:
        out += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTART;VALUE=DATE:{start.replace('-', '')}", f"DTEND;VALUE=DATE:{end.replace('-', '')}", f"SUMMARY:{summary}", "END:VEVENT"]
    return "\r\n".join([*out, "END:VCALENDAR", ""])


def channel(home, platform="airbnb", **extra):
    return ok(admin().post(f"{API}/short-stay/channels", json={"property_id": home["id"], "platform": platform, **extra}))


def bring(c, *events):
    return ok(admin().post(f"{API}/short-stay/channels/{c['id']}/import-text", json={"text": ics(*events)}))


def get(bid):
    return ok(admin().get(f"{API}/bookings/{bid}"))


def move(bid, status, **extra):
    return admin().patch(f"{API}/bookings/{bid}/status", json={"status": status, **extra})


class TestBookings:
    def test_amounts_overlap_and_check_out_day(self):
        home, ci = make_stay_home(mgmt_fee_pct=20), day(40)
        b = ok(book(home, ci, 2, nightly_rate=3000, cleaning_fee=500, platform="airbnb", platform_fee=600, operating_costs=400))
        assert b["gross"] == 6500 and b["net_after_platform"] == 5900 and b["management_fee"] == 1180 and b["owner_payout"] == 4320
        assert book(home, plus(ci, 1), 2).status_code == 409
        assert book(home, plus(ci, 2), 2).status_code == 200, "the check-out day is free for the next guest"

    def test_twelve_people_book_the_same_nights(self):
        home, ci = make_stay_home(), day(60)
        with cf.ThreadPoolExecutor(12) as ex:
            codes = sorted(r.status_code for r in ex.map(lambda i: book(home, plus(ci, i % 3), 3), range(12)))
        assert codes.count(200) == 1 and set(codes) == {200, 409}, codes

    def test_changing_dates_moves_the_nights(self):
        home, ci = make_stay_home(), day(80)
        b = ok(book(home, ci, 3))
        other = ok(book(home, plus(ci, 5), 2))
        assert admin().patch(f"{API}/bookings/{b['id']}", json={"check_out": plus(ci, 6)}).status_code == 409
        assert get(b["id"])["check_out"] == plus(ci, 3), "nothing changes when the new dates are taken"
        ok(admin().patch(f"{API}/bookings/{b['id']}", json={"check_in": plus(ci, 1), "check_out": plus(ci, 5)}))
        now = get(b["id"])
        assert now["nights"] == 4 and now["gross"] == 8000
        assert book(home, ci, 1).status_code == 200, "the night given up can be sold again"
        assert get(other["id"])["status"] == "confirmed"

    def test_cancel_frees_nights_and_keeps_what_was_kept(self):
        home, ci = make_stay_home(mgmt_fee_pct=10), day(100)
        b = ok(book(home, ci, 3))
        ok(admin().post(f"{API}/bookings/{b['id']}/cancel", json={"reason": "TEST cancel", "refund_amount": 4000, "kept_amount": 2000}))
        now = get(b["id"])
        assert now["status"] == "cancelled" and now["gross"] == 2000 and now["owner_payout"] == 1800 and now["can_settle"]
        assert book(home, ci, 3).status_code == 200
        ok(admin().post(f"{API}/bookings/{b['id']}/settle"))

    def test_refund_needs_approval_from_staff_without_the_right(self):
        home, ops = make_stay_home(), login("shortstay.ops")
        b = ok(book(home, day(120), 2))
        r = ok(ops.post(f"{API}/bookings/{b['id']}/cancel", json={"reason": "Guest ill", "refund_amount": 1000}))
        assert r["approval_required"] and get(b["id"])["status"] == "confirmed"
        ok(login("director").post(f"{API}/approvals/{r['approval']['id']}/decide", json={"approve": True}))
        assert get(b["id"])["status"] == "cancelled"

    def test_steps_of_a_stay(self):
        home = make_stay_home()
        b = ok(book(home, day(-1), 3))
        future = ok(book(home, day(30), 2))
        assert admin().post(f"{API}/bookings/{b['id']}/settle").status_code == 422
        assert move(future["id"], "checked_in").status_code == 422, "not before the arrival day"
        assert move(b["id"], "completed").status_code == 422
        ok(move(b["id"], "checked_in"))
        done = ok(move(b["id"], "completed"))
        assert done["check_out"] == day(), "left early: the rest of the nights can be sold again"
        assert book(home, day(), 2).status_code == 200
        ok(admin().post(f"{API}/bookings/{b['id']}/settle"))
        assert admin().post(f"{API}/bookings/{b['id']}/settle").status_code == 409

    def test_cleaning_is_planned_for_the_day_of_leaving(self):
        home, ci = make_stay_home(), day(44)
        b = ok(book(home, ci, 2))
        t = next(x for x in items(admin(), "/tasks", related_id=b["id"]))
        assert t["due_date"] == plus(ci, 2) and t["kind"] == "cleaning"
        ok(admin().post(f"{API}/bookings/{b['id']}/cancel", json={"reason": "TEST"}))
        assert not items(admin(), "/tasks", related_id=b["id"])

    def test_groups_and_counts(self):
        ok(book(make_stay_home(), day(3), 1))
        d = ok(admin().get(f"{API}/bookings", params={"status": "upcoming"}))
        assert d["counts"]["upcoming"] == d["total"] and all(b["status"] == "confirmed" for b in d["items"])

    def test_who_sees_guests_phones(self):
        rows = items(login("auditor"), "/bookings")
        assert rows and all("guest_phone" not in b for b in rows)
        assert login("sales.agent").get(f"{API}/bookings").status_code == 403


class TestPrices:
    def test_weekend_season_week_and_extra_guests(self):
        home = make_stay_home(2000)
        ok(admin().put(f"{API}/short-stay/units/{home['id']}/pricing", json={
            "base_rate": 2000, "weekend_rate": 2500, "cleaning_fee": 300, "min_nights": 2, "weekly_discount_pct": 10, "included_guests": 2, "extra_guest_fee": 100,
            "seasons": [{"name": "Festival", "start": "2028-01-13", "end": "2028-01-15", "rate": 4000}]}))
        quote = lambda a, b, g=2: admin().post(f"{API}/short-stay/quote", json={"property_id": home["id"], "check_in": a, "check_out": b, "guests": g})  # noqa: E731
        q = ok(quote("2028-02-03", "2028-02-06"))  # Thu, Fri, Sat
        assert q["room"] == 2000 + 2500 + 2500 and q["total"] == 7300
        assert ok(quote("2028-01-13", "2028-01-15"))["room"] == 8000
        week = ok(quote("2028-02-07", "2028-02-14", 4))
        assert week["discount"] == round(week["room"] * 0.1, 2) and week["extra_guests"] == 2 * 100 * 7
        assert quote("2028-02-03", "2028-02-04").status_code == 422, "below the minimum stay"
        assert ok(admin().get(f"{API}/properties/{home['id']}"))["price"] == 2000

    def test_the_price_asked_is_the_price_booked(self):
        """The website used to show one total and book another when nights cost different amounts."""
        home = make_stay_home(2000)
        ok(admin().put(f"{API}/short-stay/units/{home['id']}/pricing", json={"base_rate": 2000, "weekend_rate": 2999, "cleaning_fee": 250, "included_guests": 1, "extra_guest_fee": 333}))
        lid = ok(admin().get(f"{API}/properties/{home['id']}"))["listing_id"]
        a, b = day(20), day(25)
        q = ok(requests.get(f"{API}/public/properties/{lid}/quote", params={"check_in": a, "check_out": b, "guests": 3}))
        body = {"listing_id": lid, "check_in": a, "check_out": b, "guests": 3, "name": "TEST_Guest", "phone": phone(), "consent": True}
        r = ok(visitor().post(f"{API}/public/stay-request", json=body))
        assert r["estimate"] == q["total"] and ok(visitor().post(f"{API}/public/stay-request", json=body))["reference"] == r["reference"]
        bk = next(x for x in items(admin(), "/bookings", status="requested") if x["code"] == r["reference"])
        assert bk["gross"] == q["total"]
        ok(move(bk["id"], "confirmed"))
        assert visitor().post(f"{API}/public/stay-request", json={**body, "phone": phone()}).status_code == 409
        assert ok(requests.get(f"{API}/public/properties/{lid}/quote", params={"check_in": a, "check_out": b, "guests": 3}))["available"] is False


class TestCalendars:
    def test_reservation_comes_moves_and_goes(self):
        home, a = make_stay_home(), day(50)
        c, uid = channel(home), f"{tag()}@airbnb.com"
        assert bring(c, (uid, a, plus(a, 3), "Reserved"))["created"] == 1
        bk = next(b for b in items(admin(), "/bookings", property_id=home["id"]))
        assert bk["needs_details"] and bk["status"] == "confirmed" and bk["guest_name"] == "Guest via Airbnb"
        assert book(home, plus(a, 1), 1).status_code == 409
        assert bring(c, (uid, a, plus(a, 3), "Reserved"))["created"] == 0
        assert bring(c, (uid, plus(a, 1), plus(a, 5), "Reserved"))["updated"] == 1
        assert get(bk["id"])["check_out"] == plus(a, 5) and book(home, a, 1).status_code == 200
        assert bring(c)["cancelled"] == 1
        assert get(bk["id"])["status"] == "cancelled" and book(home, plus(a, 2), 1).status_code == 200

    def test_clash_is_flagged_and_clears_by_itself(self):
        home, a = make_stay_home(), day(70)
        direct = ok(book(home, a, 2))
        c, uid = channel(home, "booking_com"), f"{tag()}@booking.com"
        assert bring(c, (uid, a, plus(a, 2), "Reserved"))["conflicts"] == 1
        bk = next(b for b in items(admin(), "/bookings", property_id=home["id"], status="conflict"))
        ok(admin().post(f"{API}/bookings/{direct['id']}/cancel", json={"reason": "Moved guest"}))
        bring(c, (uid, a, plus(a, 2), "Reserved"))
        assert get(bk["id"])["status"] == "confirmed"

    def test_our_own_dates_do_not_come_back_as_closed(self):
        """Platforms repeat what they read from our calendar; two platforms used to keep dates closed for ever that way."""
        home, a = make_stay_home(), day(90)
        air, bdc = channel(home), channel(home, "booking_com")
        ok(book(home, a, 2))
        url = lambda c: f"{API}/public/ical/{c['export_token']}.ics"  # noqa: E731
        assert a.replace("-", "") in requests.get(url(air)).text
        assert bring(air, ("echo-1", a, plus(a, 2), "Airbnb (Not available)"))["blocks"] == 0
        # what came from Airbnb is not sent back to Airbnb, but it is sent to the others
        uid = f"{tag()}@airbnb.com"
        bring(air, (uid, plus(a, 10), plus(a, 12), "Reserved"))
        assert plus(a, 10).replace("-", "") not in requests.get(url(air)).text and plus(a, 10).replace("-", "") in requests.get(url(bdc)).text
        assert "Guest via" not in requests.get(url(bdc)).text

    def test_closed_dates(self):
        home, a = make_stay_home(), day(110)
        c = channel(home)
        assert bring(c, ("b1", a, plus(a, 2), "Airbnb (Not available)"))["blocks"] == 1
        assert book(home, a, 1).status_code == 409
        k = ok(admin().post(f"{API}/short-stay/blocks", json={"property_id": home["id"], "start": plus(a, 5), "end": plus(a, 7), "reason": "maintenance"}))
        assert book(home, plus(a, 6), 1).status_code == 409
        taken = lambda d: ok(admin().post(f"{API}/short-stay/quote", json={"property_id": home["id"], "check_in": d, "check_out": plus(d, 1)}))["taken"]  # noqa: E731
        assert "closed" in taken(plus(a, 6)) and taken(plus(a, 7)) is None, "the price tells at once that the home is not free"
        ok(admin().delete(f"{API}/short-stay/blocks/{k['id']}"))
        assert book(home, plus(a, 6), 1).status_code == 200

    def test_links_must_be_on_the_public_internet(self):
        c = channel(make_stay_home())
        for bad in ("http://127.0.0.1/x.ics", "http://169.254.169.254/latest", "file:///etc/passwd", "http://[::1]/", "http://localhost:27017/", "ftp://x.example/a.ics"):
            assert admin().patch(f"{API}/short-stay/channels/{c['id']}", json={"ical_import_url": bad}).status_code == 422, bad
        assert requests.get(f"{API}/public/ical/not-a-real-token.ics").status_code == 404

    def test_dates_with_times_and_lengths(self):
        home, a = make_stay_home(), day(130)
        c, d = channel(home), a.replace("-", "")
        text = (f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:t1{tag()}\r\nDTSTART:{d}T083000Z\r\nDURATION:P2D\r\nSUMMARY:Reserved\r\nEND:VEVENT\r\n"
                f"BEGIN:VEVENT\r\nUID:bad\r\nDTSTART:nonsense\r\nSUMMARY:x\r\nEND:VEVENT\r\nEND:VCALENDAR")
        r = ok(admin().post(f"{API}/short-stay/channels/{c['id']}/import-text", json={"text": text}))
        assert r["created"] == 1
        bk = items(admin(), "/bookings", property_id=home["id"])[0]
        assert bk["check_in"] == a and bk["check_out"] == plus(a, 2)


class TestOwnersShare:
    def test_settled_stay_is_paid_with_the_monthly_statement(self):
        """Stays settled by the old app stayed at 'pending transfer' for ever, with no way to pay the owner."""
        a, home = admin(), make_stay_home(mgmt_fee_pct=20)
        b = ok(book(home, day(-4), 2, nightly_rate=5000, operating_costs=500))
        ok(move(b["id"], "checked_in"))
        ok(move(b["id"], "completed"))
        ok(a.post(f"{API}/bookings/{b['id']}/settle"))
        oid = home["owner_id"]
        st = ok(a.get(f"{API}/owners/{oid}/statement", params={"month": month()}))
        assert st["stay_income"] == 7500 and st["net_payable"] == 7500 and st["stay_items"][0]["ref_id"] == b["id"]
        done = ok(a.post(f"{API}/owners/{oid}/statement/settle", json={"month": month()}))
        assert get(b["id"])["payout_status"] == "in_statement"
        assert a.post(f"{API}/bookings/{b['id']}/undo-settlement", json={"reason": "x x x"}).status_code == 422
        ok(a.post(f"{API}/owner-statements/{done['id']}/mark-paid", json={"reference": "NEFT-9"}))
        assert get(b["id"])["payout_status"] == "paid"
        rows = [e for led in ("shortstay_owner", "owner_funds") for e in items(a, "/ledger", ledger=led) if e["ref_id"] in (b["id"], done["id"])]
        assert round(sum(e["amount"] * (1 if e["direction"] == "in" else -1) for e in rows), 2) == 0, "nothing is left hanging"

    def test_undo_a_settlement(self):
        a, home = admin(), make_stay_home()
        b = ok(book(home, day(-3), 1))
        ok(move(b["id"], "checked_in"))
        ok(move(b["id"], "completed"))
        ok(a.post(f"{API}/bookings/{b['id']}/settle"))
        ok(a.post(f"{API}/bookings/{b['id']}/undo-settlement", json={"reason": "Wrong amount"}))
        assert not get(b["id"])["settled"]
        ok(a.patch(f"{API}/bookings/{b['id']}", json={"nightly_rate": 2500}))
        ok(a.post(f"{API}/bookings/{b['id']}/settle"))
        assert get(b["id"])["gross"] == 2500


class TestPerformance:
    def test_a_stay_over_two_months_counts_in_both(self):
        home = make_stay_home()
        start = plus(first_of(5), -2)
        ok(book(home, start, 4))
        per = lambda a, b: next(u for u in ok(admin().get(f"{API}/short-stay/performance", params={"frm": a, "to": b}))["units"] if u["id"] == home["id"])  # noqa: E731
        one = per(first_of(4), plus(first_of(5), -1))
        two = per(first_of(5), plus(add_months(first_of(5), 1), -1))
        assert one["nights"] == 2 and two["nights"] == 2 and one["gross"] + two["gross"] == 8000

    def test_calendar_and_units(self):
        d = ok(admin().get(f"{API}/short-stay/calendar", params={"frm": day(-5), "to": day(25)}))
        assert d["units"] and "bookings" in d and "blocks" in d
        assert ok(admin().get(f"{API}/short-stay/units"))
        assert admin().get(f"{API}/short-stay/calendar", params={"frm": "x", "to": "y"}).status_code == 422
        assert key()
