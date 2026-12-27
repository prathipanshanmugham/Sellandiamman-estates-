"""The company health score: how each figure turns into points, and six pillars into one score."""
from app.domain.money import rupees


def score_linear(value, bad, good):
    """0 at 'bad', 100 at 'good' (either direction), clipped. None stays None (no data)."""
    if value is None:
        return None
    if good == bad:
        return 100.0 if value >= good else 0.0
    s = (value - bad) / (good - bad) * 100
    return round(max(0.0, min(100.0, s)), 1)


def status_for(score):
    if score is None:
        return "no_data"
    return "healthy" if score >= 75 else "attention" if score >= 50 else "critical"


def grade_for(score):
    if score is None:
        return "-"
    return "A" if score >= 85 else "B" if score >= 70 else "C" if score >= 55 else "D"


def combine(pillars):
    """pillars: [{'weight': w, 'metrics': [{'score': s}, ...]}] -> (overall score, pillars with their score).
    Metrics without data are left out and their pillar's weight shared among pillars that have data."""
    out, total, wsum = [], 0.0, 0.0
    for p in pillars:
        scores = [m["score"] for m in p["metrics"] if m.get("score") is not None]
        ps = round(sum(scores) / len(scores), 1) if scores else None
        out.append({**p, "score": ps, "status": status_for(ps)})
        if ps is not None:
            total += ps * p["weight"]
            wsum += p["weight"]
    overall = round(total / wsum, 1) if wsum else None
    return overall, out


PILLARS = [("growth", "Growth", 15), ("profit", "Income and profit", 20), ("cash", "Money coming in", 20),
           ("sales", "Sales", 15), ("portfolio", "Homes and stays", 15), ("service", "Service and rules", 15)]


def pct(a, b):
    return round(a / b * 100, 1) if b else None


def growth(cur, prev):
    if prev in (None, 0):
        return 100.0 if cur else None
    return round(max(-100.0, min(999.0, (cur - prev) / prev * 100)), 1)


def metrics(cur, prev, comp, targets_month=None, days=30):
    M = []

    def add(key, pillar, label, value, unit, bad, good, target, fix, link, raw=None):
        s = score_linear(value, bad, good)
        M.append({"key": key, "pillar": pillar, "label": label, "value": value, "unit": unit, "score": s, "status": status_for(s),
                  "target": target, "fix": fix, "link": link, "raw": raw})
    add("revenue_growth", "growth", "Income, against the time before", growth(cur["revenue"], prev["revenue"]), "%", -20, 15, "15% more",
        "See below which service fell, and talk to the people who run it.", "/erp/business", f"{rupees(cur['revenue'])}, before {rupees(prev['revenue'])}")
    add("lead_growth", "growth", "New enquiries, against the time before", growth(cur["new_leads"], prev["new_leads"]), "%", -25, 20, "20% more",
        "Renew the photos and prices of old listings, write an Insight, advertise in the weakest town.", "/erp/leads", f"{cur['new_leads']}, before {prev['new_leads']}")
    margin = pct(cur["net"], cur["revenue"]) if cur["revenue"] else None
    add("margin", "profit", "Profit out of each ₹100 of income", margin, "%", 0, 40, "₹40 or more",
        "Look through the expenses, and stop what brings no enquiries or fees.", "/erp/expenses", f"{rupees(cur['net'])} left of {rupees(cur['revenue'])}")
    if targets_month:
        want = targets_month * days / 30
        add("target", "profit", "Income against the target", pct(cur["revenue"], want), "%", 50, 100, "100%",
            "Agree on weekly targets with every branch, and look at the open deals each Monday.", "/erp/deals", f"{rupees(cur['revenue'])} of {rupees(want)}")
    od = pct(cur["overdue"], cur["receivables"]) if cur["receivables"] else (0.0 if cur["receivables"] == 0 else None)
    add("overdue", "cash", "Late part of what customers owe us", od, "%", 50, 0, "Under 10%",
        "Call about the oldest late invoices first, and send the invoice on WhatsApp.", "/erp/finance?status=overdue",
        f"{rupees(cur['overdue'])} late of {rupees(cur['receivables'])}")
    add("rent_collection", "cash", "Rent that came in", pct(cur["rent_paid"], cur["rent_due"]), "%", 70, 98, "98% or more",
        "Remind the tenants who are late.", "/erp/collections?tab=rent&status=overdue", f"{rupees(cur['rent_paid'])} of {rupees(cur['rent_due'])}")
    add("conversion", "sales", "Enquiries won, of those finished", pct(cur["won_leads"], cur["closed_leads"]), "%", 5, 30, "30% or more",
        "Read why the others were lost, and work on the most common reason.", "/erp/leads?stage=lost", f"{cur['won_leads']} won of {cur['closed_leads']}")
    add("response", "sales", "Time to the first answer", cur["first_response_h"], "hours", 48, 2, "Within 2 hours",
        "Give website enquiries to an agent at once (Settings), and look at the late follow-ups every day.", "/erp/leads?overdue=1")
    add("visit_to_deal", "sales", "Visitors who went on to a deal", pct(cur["visitors_with_deal"], cur["visitors"]), "%", 5, 35, "35% or more",
        "Show homes that fit better: each enquiry has a list of them.", "/erp/visits", f"{cur['visitors_with_deal']} of {cur['visitors']} people")
    add("occupancy", "portfolio", "Managed homes with a tenant", pct(cur["occupied"], cur["managed"]), "%", 60, 95, "95% or more",
        "Put the empty ones first on the website, and check their rent.", "/erp/properties?transaction=rent", f"{cur['occupied']} of {cur['managed']}")
    add("ss_occupancy", "portfolio", "Short-stay nights sold", pct(cur["ss_nights"], cur["ss_available"]), "%", 20, 70, "70% or more",
        "Check each home's prices, and add the platforms it is missing on.", "/erp/short-stay?tab=homes", f"{cur['ss_nights']} of {cur['ss_available']} nights")
    add("fresh_listings", "portfolio", "Listings from the last 90 days", pct(cur["published"] - cur["stale"], cur["published"]), "%", 50, 90,
        "90% or more", "Check the price and photos of the old ones.", "/erp/properties?status=published", f"{cur['stale']} are older")
    add("maintenance", "service", "Repairs done in time", pct(cur["wo_on_time"], cur["wo_done"]), "%", 50, 95, "95% or more",
        "Give every repair a vendor and a date on the first day.", "/erp/maintenance", f"{cur['wo_on_time']} of {cur['wo_done']}; {cur['wo_open_overdue']} open and late")
    add("authorisations", "service", "Listings the owner allows us to offer", pct(cur["published"] - cur["auth_bad"], cur["published"]), "%",
        70, 100, "100%", "Renew the ones that end within 30 days.", "/erp/properties?expiring=1", f"{cur['auth_bad']} ending or ended")
    add("two_step", "service", "Directors and admins with 2-step sign-in", pct(comp["admins_2step"], comp["admins"]), "%", 0, 100, "100%",
        "Each of them switches it on under My account. Settings can make it a must.", "/erp/settings")
    if comp["investors"]:
        add("investor_kyc", "service", "Investors with KYC done", pct(comp["investors_kyc"], comp["investors"]), "%", 50, 100, "100%",
            "Collect PAN and proof of address from the others.", "/erp/investors")
    return M
