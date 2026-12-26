"""The company health score: how each figure turns into points, and six pillars into one score."""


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


PILLARS = [("growth", "Growth", 15), ("profit", "Revenue & profit", 20), ("cash", "Cash & collections", 20),
           ("sales", "Sales effectiveness", 15), ("portfolio", "Portfolio & occupancy", 15), ("service", "Service & compliance", 15)]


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
    add("revenue_growth", "growth", "Revenue vs previous period", growth(cur["revenue"], prev["revenue"]), "%", -20, 15, "+15% or more",
        "Look at which service fell (brokerage, management, short stays) in the revenue split and push that team.", "/erp/ceo",
        f"₹{cur['revenue']:,.0f} vs ₹{prev['revenue']:,.0f}")
    add("lead_growth", "growth", "New enquiries vs previous period", growth(cur["new_leads"], prev["new_leads"]), "%", -25, 20, "+20% or more",
        "Refresh listings, post an Insight, run a campaign for the weakest town.", "/erp/leads", f"{cur['new_leads']} vs {prev['new_leads']}")
    margin = pct(cur["net"], cur["revenue"]) if cur["revenue"] else None
    add("margin", "profit", "Operating margin", margin, "%", 0, 40, "40% or more",
        "Check expenses by category in Finance; cut spend that does not bring leads or fees.", "/erp/finance",
        f"₹{cur['net']:,.0f} left from ₹{cur['revenue']:,.0f}")
    if targets_month:
        want = targets_month * days / 30
        add("target", "profit", "Revenue against target", pct(cur["revenue"], want), "%", 50, 100, "100%",
            "Agree weekly targets per agent and per branch; review pipeline value each Monday.", "/erp/deals",
            f"₹{cur['revenue']:,.0f} of ₹{want:,.0f}")
    od = pct(cur["overdue"], cur["receivables"]) if cur["receivables"] else (0.0 if cur["receivables"] == 0 else None)
    add("overdue", "cash", "Invoices overdue (share of money owed)", od, "%", 50, 0, "Under 10%",
        "Call the oldest overdue invoices first; send the invoice PDF on WhatsApp.", "/erp/finance",
        f"₹{cur['overdue']:,.0f} overdue of ₹{cur['receivables']:,.0f}")
    add("rent_collection", "cash", "Rent collected on time", pct(cur["rent_paid"], cur["rent_due"]), "%", 70, 98, "98% or more",
        "Follow up arrears from Leases & Rent; the reminders list shows who is late.", "/erp/leases",
        f"₹{cur['rent_paid']:,.0f} of ₹{cur['rent_due']:,.0f} due")
    add("conversion", "sales", "Leads won (of leads closed)", pct(cur["won_leads"], cur["closed_leads"]), "%", 5, 30, "30% or more",
        "Read the lost reasons in CRM; train on the most common one.", "/erp/leads", f"{cur['won_leads']} won of {cur['closed_leads']}")
    add("response", "sales", "First response to a new lead (median)", cur["first_response_h"], "hours", 48, 2, "Within 2 hours",
        "Assign website leads automatically to the branch agent and check overdue follow-ups daily.", "/erp/leads")
    add("visit_to_deal", "sales", "Site visits turning into deals", pct(cur["deals_new"], cur["visits_done"]), "%", 5, 35, "35% or more",
        "Shortlist better before visits: use 'Matching listings' on each lead.", "/erp/leads",
        f"{cur['deals_new']} deals from {cur['visits_done']} visits")
    add("occupancy", "portfolio", "Managed rentals occupied", pct(cur["occupied"], cur["managed"]), "%", 60, 95, "95% or more",
        "List vacant managed homes first on the website and portals; review their rent.", "/erp/properties", f"{cur['occupied']} of {cur['managed']}")
    add("ss_occupancy", "portfolio", "Short-stay nights booked", pct(cur["ss_nights"], cur["ss_available"]), "%", 20, 70, "70% or more",
        "Check each home's platforms and prices in Short stays → Homes & platforms; add missing platforms.", "/erp/short-stay",
        f"{cur['ss_nights']} of {cur['ss_available']} nights")
    add("fresh_listings", "portfolio", "Listings fresher than 90 days", pct(cur["published"] - cur["stale"], cur["published"]), "%", 50, 90,
        "90% or more", "Re-price or re-shoot listings older than 90 days.", "/erp/properties", f"{cur['stale']} older than 90 days")
    add("maintenance", "service", "Repairs finished on time", pct(cur["wo_on_time"], cur["wo_done"]), "%", 50, 95, "95% or more",
        "Give every work order a due date and a vendor on day one.", "/erp/maintenance",
        f"{cur['wo_on_time']} of {cur['wo_done']}; {cur['wo_open_overdue']} open and late")
    add("authorisations", "service", "Listings with valid owner authorisation", pct(cur["published"] - cur["auth_bad"], cur["published"]), "%",
        70, 100, "100%", "Renew authorisations ending within 30 days (Calendar shows them).", "/erp/calendar",
        f"{cur['auth_bad']} ending or ended")
    add("two_step", "service", "Directors and admins with 2-step sign-in", pct(comp["admins_2step"], comp["admins"]), "%", 0, 100, "100%",
        "Turn on 2-step sign-in in Security and require it for these roles in Settings.", "/erp/security")
    if comp["investors"]:
        add("investor_kyc", "service", "Investors with KYC verified", pct(comp["investors_kyc"], comp["investors"]), "%", 50, 100, "100%",
            "Collect PAN and address proof for investors marked pending.", "/erp/investors")
    return M
