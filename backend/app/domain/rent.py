"""Rent schedules, bills and the owner's monthly statement: the arithmetic only.

A lease keeps one line per calendar month: {period: "2026-11", due_date, amount, paid}. A month the tenant is there for
only part of is charged by the day, so a lease from the 15th to the 14th costs exactly its number of months."""
from calendar import month_abbr, monthrange
from datetime import date

from fastapi import HTTPException

from app.core.clock import add_month, month_end
from app.domain.money import r2

LEDGERS = {
    "company": "Our own money",
    "owner_funds": "Owners' money",
    "deposits": "Tenants' deposits",
    "commission_payable": "Commission we owe",
    "shortstay_owner": "Owners' part of stays",
    "investor_funds": "Investors' money",
}
BILL_KINDS = {"electricity": "Electricity (EB)", "water": "Water", "maintenance": "Maintenance / association",
              "gas": "Gas", "internet": "Internet / DTH", "parking": "Parking", "cleaning": "Cleaning service",
              "property_tax": "Property tax share", "repair": "Repair recovery", "other": "Other"}
# "deposit" takes the money from the tenant's deposit that we hold
PAY_METHODS = r"^(cash|upi|bank_transfer|cheque|deposit)$"


# ---------------- Rent schedule ----------------
def _months_since(start, day):
    """Whole months from one date to another."""
    return (day.year - start.year) * 12 + day.month - start.month - (1 if day.day < start.day else 0)


def build_schedule(start, end, rent, due_day, esc_pct=0, esc_months=0):
    """One line per calendar month from start to end. Part months are charged by the day, in whole rupees; so is a month
    in which the rent goes up (from the same day of the month as the lease began)."""
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    out, month = [], start[:7]

    def rate(day):
        steps = max(0, _months_since(first, day)) // esc_months if esc_months and esc_pct else 0
        return round(rent * (1 + esc_pct / 100) ** steps) if steps else rent
    while month <= end[:7]:
        y, m = int(month[:4]), int(month[5:7])
        days = monthrange(y, m)[1]
        frm, to = max(first, date(y, m, 1)), min(last, date(y, m, days))
        daily = [rate(date(y, m, d)) for d in range(frm.day, to.day + 1)]
        amount = daily[0] if len(daily) == days and daily[0] == daily[-1] else round(sum(daily) / days)
        due = max(date(y, m, min(due_day, days)), frm)
        out.append({"period": month, "due_date": due.isoformat(), "amount": r2(amount), "paid": 0.0})
        month = add_month(month)
    return out


def join_schedules(old, new):
    """Adds the months of a renewal. A month shared by both terms becomes one line with the two parts added up."""
    out = {s["period"]: dict(s) for s in old}
    for s in new:
        if s["period"] in out:
            out[s["period"]]["amount"] = r2(out[s["period"]]["amount"] + s["amount"])
        else:
            out[s["period"]] = dict(s)
    return [out[k] for k in sorted(out)]


def cut_schedule(schedule, start, old_end, end):
    """The schedule of a lease that ends early, on `end`: later months go, the last one is charged by the day.
    Money already paid for a dropped month stays visible as an advance to give back."""
    out = []
    for s in schedule:
        if s["period"] > end[:7]:
            if s["paid"] > 0:
                out.append({**s, "amount": 0.0})
            continue
        if s["period"] == end[:7] and end < month_end(s["period"]):
            last = int(old_end[8:]) if old_end[:7] == s["period"] else int(month_end(s["period"])[8:])
            began = int(start[8:]) if start[:7] == s["period"] else 1
            stayed, was = int(end[8:]) - began + 1, last - began + 1
            s = {**s, "amount": r2(round(s["amount"] * stayed / was)) if stayed > 0 else 0.0}
        out.append(s)
    return out


def balance_of(s):
    return r2(s["amount"] - s["paid"])


def rent_position(schedule, today):
    """Where a tenant stands: overdue rent, months late, the next payment, advance paid."""
    late = [s for s in schedule if s["due_date"] < today and balance_of(s) > 0]
    coming = [s for s in schedule if s["due_date"] >= today and balance_of(s) > 0]
    over = r2(sum(-balance_of(s) for s in schedule if balance_of(s) < 0))
    return {"arrears": r2(sum(balance_of(s) for s in late)), "months_late": len(late),
            "oldest_due": late[0]["due_date"] if late else None, "oldest_period": late[0]["period"] if late else None,
            "next_due": {"period": coming[0]["period"], "due_date": coming[0]["due_date"], "amount": balance_of(coming[0])}
            if coming else None, "to_refund": over}


def unpaid_from(schedule):
    """Due date of the oldest month that is not fully paid. Kept on the lease, so late rent is found without going
    through every month of every lease."""
    return min((s["due_date"] for s in schedule if balance_of(s) > 0), default=None)


def months_of(schedule):
    """What is saved on a lease whenever its months change."""
    return {"schedule": schedule, "unpaid_from": unpaid_from(schedule), "overpaid": r2(sum(max(0.0, -balance_of(s)) for s in schedule))}


def even_out(schedule):
    """Rent paid too much, after a lease ended early: it first covers months that are still open, the rest goes back to
    the tenant. Two lists of (month, amount): what moves between months, and what is given back (below zero)."""
    extra, moves = {s["period"]: r2(-balance_of(s)) for s in schedule if balance_of(s) < 0}, []
    for s in schedule:
        need = balance_of(s)
        for month, left in extra.items():
            part = r2(min(need, left))
            if part > 0:
                moves += [(month, -part), (s["period"], part)]
                extra[month], need = r2(left - part), r2(need - part)
    return moves, [(month, -left) for month, left in extra.items() if left > 0]


def allocate(schedule, amount, period=None):
    """Spreads a payment over unpaid months: the chosen month first, then the oldest. Returns [(period, amount)]."""
    open_ = [s for s in schedule if balance_of(s) > 0]
    if period:
        chosen = [s for s in schedule if s["period"] == period]
        if not chosen:
            raise ValueError("That month is not part of the lease")
        if balance_of(chosen[0]) <= 0:
            raise ValueError(f"Rent for {period_text(period)} is already paid")
        open_ = chosen + [s for s in open_ if s["period"] > period] + [s for s in open_ if s["period"] < period]
    left, parts = r2(amount), []
    for s in open_:
        if left <= 0:
            break
        part = min(left, balance_of(s))
        parts.append((s["period"], r2(part)))
        left = r2(left - part)
    if left > 0:
        total = r2(sum(balance_of(s) for s in open_))
        raise ValueError(f"That is more than all the rent left on this lease ({total:,.0f})" if total else "All rent on this lease is paid")
    return parts


def add_paid(schedule, parts, sign=1):
    """The schedule after a payment (or, with sign -1, after taking one back). A month goes below zero when its payment
    is taken back after part of it was given back to the tenant: then that part is owed as well."""
    by = {}
    for period, amount in parts:
        by[period] = by.get(period, 0) + amount * sign
    return [{**s, "paid": r2(s["paid"] + by[s["period"]])} if s["period"] in by else s for s in schedule]


# ---------------- Bills ----------------
def period_text(a, b=None):
    """2026-09 → Sep 2026; 2026-09..2026-10 → Sep–Oct 2026; 2026-12..2027-01 → Dec 2026–Jan 2027."""
    ya, ma = int(a[:4]), int(a[5:7])
    if not b or b == a:
        return f"{month_abbr[ma]} {ya}"
    yb, mb = int(b[:4]), int(b[5:7])
    if ya == yb:
        return f"{month_abbr[ma]}–{month_abbr[mb]} {yb}"
    return f"{month_abbr[ma]} {ya}–{month_abbr[mb]} {yb}"


def compute_amount(body):
    """Meter bills: units × rate + fixed charges. Otherwise the amount entered."""
    if body.get("reading_curr") is not None:
        if body.get("reading_prev") is None or body.get("rate") is None:
            raise HTTPException(422, "Enter the reading before and the rate for a unit")
        if body["reading_curr"] < body["reading_prev"]:
            raise HTTPException(422, "The reading now cannot be lower than the one before")
        units = r2(body["reading_curr"] - body["reading_prev"])
        amount = r2(units * body["rate"] + float(body.get("fixed") or 0))
        if amount <= 0:
            raise HTTPException(422, "These readings make a bill of zero")
        return units, amount
    if not body.get("amount"):
        raise HTTPException(422, "Enter the bill amount, or the meter readings and rate")
    return None, r2(float(body["amount"]))


# ---------------- Owner statement ----------------
def calc_owner_statement(rent_items, expense_items, charge_items=(), owner_paid=(), stay_items=(), brought_forward=0.0):
    """Rent, less our fee (on rent only), less repairs, less costs already paid out of the owner's money, plus bills
    collected from tenants for the owner (EB, water…), plus their share of short stays (our fee already taken off),
    plus or minus what the last statement carried over."""
    rent = r2(sum(float(i["amount"]) for i in rent_items))
    fee = r2(sum(fee_on(i["amount"], i.get("fee_pct")) for i in rent_items))
    exp = r2(sum(float(e["amount"]) for e in expense_items))
    chg = r2(sum(float(c["amount"]) for c in charge_items))
    own = r2(sum(float(e["amount"]) for e in owner_paid))
    stays = r2(sum(float(x["amount"]) for x in stay_items))
    return {"rent_collected": rent, "management_fee": fee, "expenses": exp, "charges_collected": chg, "owner_paid": own, "stay_income": stays,
            "brought_forward": r2(brought_forward), "net_payable": r2(brought_forward + rent - fee - exp - own + chg + stays)}


def fee_on(amount, pct):
    return r2(float(amount) * float(pct or 0) / 100)
