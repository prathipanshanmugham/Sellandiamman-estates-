import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ai.answers import MAX_TEXT, ToolError, pack  # noqa: E402
from app.core.clock import ist_day, moments_between, say_day, say_days, say_time  # noqa: E402
from app.core.text import DATE, DATE_OR_MOMENT, MOMENT, MONTH, csv_cell, normalize_phone  # noqa: E402
from app.core.updates import LEFT, careful  # noqa: E402
from app.domain import ical  # noqa: E402
from app.domain.commission import calc_commission  # noqa: E402
from app.domain.listings import can_transition, comparable, geo_fields  # noqa: E402
from app.domain.money import calc_invoice  # noqa: E402
from app.domain.rent import add_paid, allocate, build_schedule, calc_owner_statement, rent_position, unpaid_from  # noqa: E402
from app.domain.returns import split_pro_rata  # noqa: E402
from app.domain.stays import calc_shortstay, ranges_overlap  # noqa: E402


def test_percent_commission_is_commission_not_sale_value():
    r = calc_commission(8500000, {"type": "percent", "value": 2})
    assert r["gross"] == 170000.0 and r["company_net"] == 170000.0


def test_fixed_and_months_rent():
    assert calc_commission(0, {"type": "fixed", "value": 25000})["gross"] == 25000
    assert calc_commission(16000, {"type": "months_rent", "value": 1})["gross"] == 16000


def test_splits():
    r = calc_commission(1000000, {"type": "percent", "value": 2},
                        [{"party": "Co-broker", "percent": 25}, {"party": "Referrer", "kind": "referral", "percent": 10}])
    assert r["gross"] == 20000 and r["splits_total"] == 7000 and r["company_net"] == 13000


def test_invalid_commission():
    with pytest.raises(ValueError):
        calc_commission(100, {"type": "bogus", "value": 1})
    with pytest.raises(ValueError):
        calc_commission(100, {"type": "percent", "value": 150})
    with pytest.raises(ValueError):
        calc_commission(100, {"type": "percent", "value": 10}, [{"percent": 70}, {"percent": 40}])


def test_invoice_gst_configurable():
    r = calc_invoice([{"description": "Fee", "qty": 1, "rate": 10000}], 18, True)
    assert r["tax"] == 1800 and r["total"] == 11800
    r = calc_invoice([{"description": "Fee", "qty": 2, "rate": 5000}], 18, False)
    assert r["tax"] == 0 and r["total"] == 10000
    with pytest.raises(ValueError):
        calc_invoice([], 0, False)


def test_shortstay_separation():
    r = calc_shortstay(date(2026, 1, 1), date(2026, 1, 4), 3000, discount=500, cleaning_fee=800, platform_fee=1000,
                       operating_costs=700, mgmt_fee_pct=20)
    assert r["nights"] == 3 and r["room_revenue"] == 9000 and r["gross"] == 9300
    assert r["net_after_platform"] == 8300 and r["management_fee"] == 1660 and r["owner_payout"] == 5940
    assert r["management_fee"] + r["owner_payout"] + r["operating_costs"] + r["platform_fee"] == r["gross"]
    with pytest.raises(ValueError):
        calc_shortstay(date(2026, 1, 4), date(2026, 1, 4), 3000)


def test_owner_statement():
    r = calc_owner_statement([{"amount": 16000, "fee_pct": 8}], [{"amount": 1200}])
    assert r == {"rent_collected": 16000, "management_fee": 1280, "expenses": 1200, "charges_collected": 0, "owner_paid": 0, "stay_income": 0,
                 "brought_forward": 0, "net_payable": 13520}
    # bills collected from the tenant for the owner (EB, water) are passed on in full; no fee is taken on them
    r = calc_owner_statement([{"amount": 16000, "fee_pct": 8}], [{"amount": 1200}], [{"amount": 1850.5}])
    assert r["charges_collected"] == 1850.5 and r["management_fee"] == 1280 and r["net_payable"] == 15370.5


def test_property_workflow():
    assert can_transition("draft", "verification_pending")
    assert not can_transition("draft", "published")
    assert not can_transition("verification_pending", "published")
    assert can_transition("ready_to_market", "published")


def test_overlap():
    assert ranges_overlap("2026-01-01", "2026-01-05", "2026-01-04", "2026-01-06")
    assert not ranges_overlap("2026-01-01", "2026-01-05", "2026-01-05", "2026-01-06")


# ---------------- Rent ----------------
def test_rent_schedule_and_what_is_owed():
    s = build_schedule("2026-04-16", "2027-04-15", 30000, 5, 10, 12)
    assert [x["period"] for x in s][:2] == ["2026-04", "2026-05"] and s[0]["amount"] == 15000 and len(s) == 13
    assert sum(x["amount"] for x in s) == 12 * 30000, "from the 16th to the 15th is exactly twelve months"
    two = {x["period"]: x["amount"] for x in build_schedule("2026-04-16", "2028-04-15", 30000, 5, 10, 12)}
    assert two["2027-04"] == 31500 and two["2027-05"] == 33000 and sum(two.values()) == 12 * 30000 + 12 * 33000
    pos = rent_position(s, "2026-05-20")
    assert pos["arrears"] == 45000 and pos["next_due"]["period"] == "2026-06"


def test_rent_goes_to_the_oldest_month_first():
    s = build_schedule("2026-01-01", "2026-12-31", 1000, 5)
    assert allocate(s, 2500) == [("2026-01", 1000), ("2026-02", 1000), ("2026-03", 500)]
    assert allocate(s, 500, "2026-06") == [("2026-06", 500)]
    s = add_paid(s, [("2026-01", 1000)])
    assert unpaid_from(s) == s[1]["due_date"]
    with pytest.raises(ValueError):
        allocate(s, 1_000_000)


def test_every_rupee_is_kept_when_shared():
    parts = split_pro_rata(100, [({"id": i}, w) for i, w in enumerate((1, 1, 1))])
    assert round(sum(a for _, a in parts), 2) == 100
    parts = split_pro_rata(255000.01, [({"id": i}, w) for i, w in enumerate((4e6, 5e6, 3e6))])
    assert round(sum(a for _, a in parts), 2) == 255000.01


# ---------------- Prices, places, calendars ----------------
def test_prices_compare_like_with_like():
    a = comparable({"price": 2000, "price_unit": "per_sqft", "category": "land", "transaction": "sale", "plot_area": 2, "area_unit": "cents"})
    b = comparable({"price": 40, "price_unit": "per_sqft", "category": "shop", "transaction": "rent", "built_area": 500, "area_unit": "sq.ft"})
    assert round(a["compare_price"]) == round(2000 * 871.2) and b["compare_price"] == 20000


def test_approximate_pin_is_near_but_never_exact_and_always_the_same():
    geo = {"lat": 11.341, "lng": 77.7171}
    one, two = geo_fields("p1", geo, "approximate"), geo_fields("p1", geo, "approximate")
    assert (one["public_lat"], one["public_lng"]) == (two["public_lat"], two["public_lng"])
    away = (((one["public_lat"] - 11.341) * 111000) ** 2 + ((one["public_lng"] - 77.7171) * 111000 * 0.98) ** 2) ** 0.5
    assert 120 < away < 400
    assert geo_fields("p1", geo, "exact")["public_lat"] == 11.341 and geo_fields("p1", geo, "hidden")["public_lat"] is None


def test_calendar_text():
    text = ical.build("Home", [{"uid": "a", "start": "2026-05-01", "end": "2026-05-03", "summary": "Reserved; ₹, 100%"}])
    e = ical.parse(text)[0]
    assert (e["start"], e["end"], e["summary"]) == ("2026-05-01", "2026-05-03", "Reserved; ₹, 100%") and ical.is_ours(e["uid"])
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    assert ical.parse("BEGIN:VEVENT\nDTSTART:20260501T220000Z\nDURATION:P1W\nEND:VEVENT")[0]["start"] == "2026-05-02", "the day in India"


def test_days_are_indian_days():
    assert ist_day("2026-03-31T20:00:00+00:00") == "2026-04-01"
    assert moments_between("2026-04-01", "2026-04-30")["$gte"].startswith("2026-03-31T18:30")


def test_phone_numbers():
    assert normalize_phone("098765 43210") == normalize_phone("+91-98765-43210") == "+919876543210"
    assert normalize_phone("+65 6123 4567") == "+6561234567"
    for bad in ("12345", "abcdefghij", "+91 12345"):
        with pytest.raises(HTTPException):
            normalize_phone(bad)


def test_only_days_that_exist():
    real = [(date(2026, 1, 1).toordinal() + n) for n in range(0, 365 * 4 + 1)]
    assert all(re.match(DATE, date.fromordinal(n).isoformat()) for n in real) and re.match(DATE, "2000-02-29") and re.match(DATE, "2125-11-30")
    assert not any(re.match(DATE, d) for d in ("2026-02-29", "2100-02-29", "2026-02-30", "2026-04-31", "2026-13-01", "2026-00-10", "2026-1-5", "26-01-05", "2026-01-05 ", ""))
    assert re.match(MONTH, "2026-12") and not re.match(MONTH, "2026-13")
    assert re.match(MOMENT, "2026-12-31T23:59") and not re.match(MOMENT, "2026-12-31T24:00") and re.match(DATE_OR_MOMENT, "2026-12-31") and not re.match(DATE_OR_MOMENT, "2026-02-30T10:00")


def test_days_in_words():
    assert (say_day("2027-01-05"), say_time("2027-01-05T16:00"), say_time("2027-01-05T00:30")) == ("5 Jan 2027", "5 Jan 2027, 4:00 pm", "5 Jan 2027, 12:30 am")
    assert say_days("2026-12-30", "2027-01-02") == "30 Dec 2026 to 2 Jan 2027" and say_time("2027-01-05") == "5 Jan 2027"
    assert say_time("tomorrow, after lunch") == "tomorrow, after lunch", "typed in an earlier version: said as it is, never an error"


def test_one_odd_record_does_not_stop_the_update():
    done = []
    for x in ({"id": 1, "n": 2}, {"id": 2}, {"id": 3, "n": 4}):
        with careful("test", x):
            done.append(x["n"])
    assert done == [2, 4] and LEFT.pop("test") == 1


def test_formulas_in_exports_are_harmless():
    assert csv_cell("=1+1").startswith("'") and csv_cell("+919876543210") in ("'+919876543210", "+919876543210") and csv_cell("Plain") == "Plain"


def test_long_answers_for_agents_lose_rows_not_their_end():
    """The text used to be cut at 60,000 letters, in the middle of a record."""
    rows = [{"id": i, "about": "x" * 900} for i in range(100)]
    out = json.loads(pack({"type": "leads", "total": 100, "items": rows}))
    assert len(json.dumps(out)) <= MAX_TEXT + 2000 and 50 <= len(out["items"]) < 100 and out["items"][-1] == rows[len(out["items"]) - 1]
    assert "page_size of 60 or less" in out["cut_short"]
    assert json.loads(pack({"a": {"b": rows}, "c": [1, 2]}))["c"] == [1, 2]
    assert "cut_short" not in pack({"items": rows[:5]})
    with pytest.raises(ToolError):
        pack({"text": "x" * (MAX_TEXT + 1)})
