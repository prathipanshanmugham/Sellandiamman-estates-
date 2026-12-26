"""Investor returns: XIRR, holdings, payouts split by share."""
from datetime import date, timedelta

from app.core.clock import today_ist
from app.domain.money import r2


def xirr(flows, guess=0.1):
    """Annualised return for dated cash flows [(date, amount)], money paid in negative, received positive.
    Returns a percentage, or None when it cannot be worked out (no sign change / no convergence)."""
    flows = sorted([(d, float(a)) for d, a in flows if a], key=lambda x: x[0])
    if len(flows) < 2 or not (any(a < 0 for _, a in flows) and any(a > 0 for _, a in flows)):
        return None
    t0 = flows[0][0]
    yrs = [((d - t0).days / 365.0, a) for d, a in flows]
    if max(t for t, _ in yrs) < 1 / 365:
        return None

    def npv(r):
        return sum(a / (1 + r) ** t for t, a in yrs)

    def dnpv(r):
        return sum(-t * a / (1 + r) ** (t + 1) for t, a in yrs)
    r = guess
    for _ in range(100):
        try:
            f, df = npv(r), dnpv(r)
        except (OverflowError, ZeroDivisionError):
            break
        if abs(df) < 1e-12:
            break
        nr = r - f / df
        if nr <= -0.9999:
            nr = (r - 0.9999) / 2
        if abs(nr - r) < 1e-9:
            return round(nr * 100, 2)
        r = nr
    lo, hi = -0.99, 10.0  # bisection fallback
    try:
        if npv(lo) * npv(hi) > 0:
            return None
        for _ in range(200):
            mid = (lo + hi) / 2
            if npv(lo) * npv(mid) <= 0:
                hi = mid
            else:
                lo = mid
        return round((lo + hi) / 2 * 100, 2)
    except (OverflowError, ZeroDivisionError):
        return None


KINDS = ["rental_income", "land_bank", "development", "short_stay", "commercial_lease"]
DIST_KINDS = ["rental_income", "profit_share", "interest", "capital_return"]


def valuation_at(project, on):
    vals = sorted([v for v in project.get("valuations") or [] if v["date"] <= on], key=lambda v: v["date"])
    return vals[-1]["value"] if vals else None


def holding_values(project, investments, distributions, on=None):
    """Per active/exited investment: share of the project, current value, payouts and XIRR."""
    on = on or today_ist().isoformat()
    active = [i for i in investments if i["status"] == "active" and i["date"] <= on]
    capital = sum(i["amount"] for i in active)
    val = valuation_at(project, on)
    value = val if val is not None else capital
    out = {}
    for i in investments:
        share = (i["amount"] / capital) if i["status"] == "active" and capital else 0
        cur = r2(value * share) if i["status"] == "active" else 0.0
        ds = [d for d in distributions if d["investment_id"] == i["id"]]
        paid = r2(sum(d["gross"] for d in ds))
        flows = [(date.fromisoformat(i["date"]), -i["amount"])] + [(date.fromisoformat(d["date"]), d["gross"]) for d in ds]
        if i["status"] == "exited" and i.get("exit_date"):
            flows.append((date.fromisoformat(i["exit_date"]), i.get("exit_amount") or 0))
        elif cur:
            flows.append((date.fromisoformat(on), cur))
        gain = r2(cur + paid + (i.get("exit_amount") or 0) - i["amount"])
        out[i["id"]] = {"share_pct": r2(share * 100), "current_value": cur, "distributions": paid,
                        "net_distributions": r2(sum(d["net"] for d in ds)), "tds": r2(sum(d.get("tds") or 0 for d in ds)),
                        "gain": gain, "xirr": xirr(flows), "flows": flows}
    return out, capital, value


def fy_start(on):
    d = date.fromisoformat(on)
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-04-01"


def month_ends(start, end):
    d = date.fromisoformat(start).replace(day=1)
    stop = date.fromisoformat(end)
    while d <= stop:
        nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
        yield min(nxt - timedelta(days=1), stop).isoformat()
        d = nxt


def split_pro_rata(total, active):
    """Splits a payout across active investments by amount; the last one takes the rounding difference."""
    cap = sum(i["amount"] for i in active)
    out, given = [], 0.0
    for k, i in enumerate(active):
        part = r2(total - given) if k == len(active) - 1 else r2(total * i["amount"] / cap)
        given = r2(given + part)
        out.append((i, part))
    return out
