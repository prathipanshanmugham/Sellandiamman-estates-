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


# ---------------- What a holding is worth ----------------
# Money joins a project at the price of the day, like units of a fund: a later investor neither gains nor loses from
# what happened before, and an exit takes only its own units out. A valuation covers everything received up to its day.
def _events(project, investments, distributions):
    ev = [(i["date"], 0, "in", i["id"], float(i["amount"])) for i in investments]
    ev += [(i["exit_date"], 1, "out", i["id"], float(i.get("exit_amount") or 0)) for i in investments if i.get("status") == "exited" and i.get("exit_date")]
    returned = {}
    for d in distributions:
        if d["kind"] == "capital_return":
            returned[d["date"]] = returned.get(d["date"], 0) + float(d["gross"])
    ev += [(day, 2, "returned", None, amount) for day, amount in returned.items()]
    ev += [(v["date"], 3, "value", None, float(v["value"])) for v in project.get("valuations") or []]
    return sorted(ev, key=lambda e: e[:2])


def worth(project, investments, distributions, days):
    """For each day (oldest first): ({investment: value}, {investment: share %}, value of the project)."""
    events, k, units, value, out = _events(project, investments, distributions), 0, {}, 0.0, []
    for day in days:
        while k < len(events) and events[k][0] <= day:
            _, _, what, iid, amount = events[k]
            total = sum(units.values())
            if what == "in":
                units[iid] = amount * total / value if total and value > 0 else amount
                value += amount
            elif what == "out":
                units.pop(iid, None)
                value = max(0.0, value - amount) if units else 0.0
            elif what == "returned":
                value = max(0.0, value - amount)
            else:
                value = amount if units else 0.0
            k += 1
        total = sum(units.values())
        out.append(({i: r2(value * u / total) for i, u in units.items()} if total else {},
                    {i: r2(u / total * 100) for i, u in units.items()} if total else {}, r2(value)))
    return out


def holding_values(project, investments, distributions, on=None):
    """Every investment made by a day, as it stood on that day: share, value, payouts, gain and yearly return.
    -> ({investment: {...}}, capital still invested, value of the project)"""
    on = on or today_ist().isoformat()
    (values, shares, value), = worth(project, investments, distributions, [on])
    paid, out, capital = {}, {}, 0.0
    for d in distributions:
        if d["date"] <= on:
            paid.setdefault(d["investment_id"], []).append(d)
    for i in investments:
        if i["date"] > on:
            continue
        exited = i.get("status") == "exited" and (i.get("exit_date") or "9999") <= on
        ds, got = paid.get(i["id"], []), float(i.get("exit_amount") or 0) if exited else 0.0
        gross, cur = r2(sum(d["gross"] for d in ds)), 0.0 if exited else values.get(i["id"], 0.0)
        flows = [(date.fromisoformat(i["date"]), -i["amount"])] + [(date.fromisoformat(d["date"]), d["gross"]) for d in ds]
        if exited:
            flows.append((date.fromisoformat(i["exit_date"]), got))
        elif cur:
            flows.append((date.fromisoformat(on), cur))
        capital += 0 if exited else i["amount"]
        out[i["id"]] = {"status": "exited" if exited else "active", "share_pct": 0 if exited else shares.get(i["id"], 0), "current_value": cur,
                        "exit_date": i.get("exit_date") if exited else None, "exit_amount": got or None, "distributions": gross,
                        "net_distributions": r2(sum(d["net"] for d in ds)), "tds": r2(sum(d.get("tds") or 0 for d in ds)),
                        "gain": r2(cur + gross + got - i["amount"]), "xirr": xirr(flows), "flows": flows}
    return out, r2(capital), value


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


def split_pro_rata(total, parts):
    """Splits a payout by share: [(investment, share)] -> [(investment, amount)]. The last one takes the rounding difference."""
    whole = sum(share for _, share in parts)
    out, given = [], 0.0
    for k, (i, share) in enumerate(parts):
        part = r2(total - given) if k == len(parts) - 1 else r2(total * share / whole)
        given = r2(given + part)
        out.append((i, part))
    return out
