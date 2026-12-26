"""Rent schedules, bills and the owner's monthly statement: the arithmetic only."""
from datetime import date

from fastapi import HTTPException

from app.domain.money import r2

LEDGERS = {
    "company": "Company income & expenses",
    "owner_funds": "Client / owner funds held",
    "deposits": "Tenant deposits (liability)",
    "commission_payable": "Commissions payable",
    "shortstay_owner": "Short-stay owner settlements",
    "investor_funds": "Investor capital & payouts",
}


def calc_owner_statement(rent_items, expense_items, charge_items=()):
    """Rent less our fee (on rent only) less repairs, plus bills we collected from tenants for the owner (EB, water…)."""
    rent = r2(sum(float(i["amount"]) for i in rent_items))
    fee = r2(sum(float(i["amount"]) * float(i.get("fee_pct") or 0) / 100 for i in rent_items))
    exp = r2(sum(float(e["amount"]) for e in expense_items))
    chg = r2(sum(float(c["amount"]) for c in charge_items))
    return {"rent_collected": rent, "management_fee": fee, "expenses": exp, "charges_collected": chg,
            "net_payable": r2(rent - fee - exp + chg)}


def month_add(y, m, n):
    m0 = m - 1 + n
    return y + m0 // 12, m0 % 12 + 1


def build_schedule(start, end, rent, due_day, esc_pct, esc_months):
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    out, i = [], 0
    y, m = s.year, s.month
    while date(y, m, 1) <= e:
        steps = i // esc_months if esc_months else 0
        amt = round(rent * ((1 + esc_pct / 100) ** steps), 2)
        out.append({"period": f"{y}-{m:02d}", "due_date": date(y, m, min(due_day, 28)).isoformat(), "amount": amt,
                    "paid": 0.0})
        y, m = month_add(y, m, 1)
        i += 1
    return out


BILL_KINDS = {"electricity": "Electricity (EB)", "water": "Water", "maintenance": "Maintenance / association",
         "gas": "Gas", "internet": "Internet / DTH", "parking": "Parking", "cleaning": "Cleaning service",
         "property_tax": "Property tax share", "repair": "Repair recovery", "other": "Other"}
PAY_METHODS = r"^(cash|upi|bank_transfer|cheque)$"


def period_text(a, b=None):
    """2026-09 → Sep 2026; 2026-09..2026-10 → Sep–Oct 2026; 2026-12..2027-01 → Dec 2026–Jan 2027."""
    import calendar
    ya, ma = int(a[:4]), int(a[5:7])
    if not b or b == a:
        return f"{calendar.month_abbr[ma]} {ya}"
    yb, mb = int(b[:4]), int(b[5:7])
    if ya == yb:
        return f"{calendar.month_abbr[ma]}–{calendar.month_abbr[mb]} {yb}"
    return f"{calendar.month_abbr[ma]} {ya}–{calendar.month_abbr[mb]} {yb}"


def compute_amount(body):
    """Meter bills: units × rate + fixed charges. Otherwise the amount entered."""
    if body.get("reading_curr") is not None:
        if body.get("reading_prev") is None or body.get("rate") is None:
            raise HTTPException(422, "Enter the previous reading and the rate per unit")
        if body["reading_curr"] < body["reading_prev"]:
            raise HTTPException(422, "The current reading cannot be lower than the previous one")
        units = round(body["reading_curr"] - body["reading_prev"], 2)
        return units, round(units * body["rate"] + float(body.get("fixed") or 0), 2)
    if not body.get("amount"):
        raise HTTPException(422, "Enter the bill amount, or the meter readings and rate")
    return None, round(float(body["amount"]), 2)
