"""Enquiry stages and sources, and how well a listing fits what someone asked for."""
import re

LEAD_STAGES = ["new", "contacted", "qualified", "requirements", "matched", "site_visit", "negotiation", "won", "lost"]
SOURCES = ["website", "whatsapp", "phone", "referral", "walk_in", "portal", "social", "broker", "existing_customer",
           "campaign"]
CUSTOMER_TYPES = ["buyer", "seller", "tenant", "landlord", "investor", "business"]


def match_query(lead):
    tx = {"buy": "sale", "rent": "rent", "lease": "lease", "short_stay": "short_stay", "commercial": "lease"}.get(
        lead.get("interest"))
    f = {"status": {"$in": ["published", "ready_to_market", "under_offer"]}, "deleted": {"$ne": True}}
    if tx:
        f["transaction"] = tx
    if lead.get("budget_max"):
        f["$or"] = [{"price": {"$lte": float(lead["budget_max"]) * 1.1}}, {"price_on_request": True},
                    {"price": None}]
    return f


def match_score(lead, p):
    score, why = 0, []
    locs = [x.strip().lower() for x in re.split(r"[,/;]", lead.get("preferred_locations") or "") if x.strip()]
    hay = f"{p.get('locality', '')} {p.get('city', '')} {p.get('pincode', '')}".lower()
    if locs and any(x in hay for x in locs):
        score += 3
        why.append("preferred location")
    price = p.get("price")
    bmin, bmax = lead.get("budget_min"), lead.get("budget_max")
    if price and bmax and price <= bmax and (not bmin or price >= bmin):
        score += 3
        why.append("within budget")
    elif price and bmax and price <= bmax * 1.1:
        score += 1
        why.append("just above budget")
    req = (lead.get("requirements") or "").lower()
    if p.get("bedrooms") and f"{p['bedrooms']} bhk" in req:
        score += 2
        why.append(f"{p['bedrooms']} BHK")
    if p.get("category") and p["category"].replace("_", " ") in req:
        score += 1
        why.append(p["category"].replace("_", " "))
    if p.get("status") == "published":
        score += 1
    return score, why
