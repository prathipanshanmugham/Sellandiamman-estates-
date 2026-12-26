"""Enquiry stages and sources, and how well a listing fits what someone asked for."""
import re

LEAD_STAGES = ["new", "contacted", "qualified", "requirements", "matched", "site_visit", "negotiation", "won", "lost"]
OPEN_STAGES = LEAD_STAGES[:-2]
CLOSED = ["won", "lost"]
SOURCES = ["website", "whatsapp", "phone", "referral", "walk_in", "portal", "social", "broker", "existing_customer",
           "campaign"]
CUSTOMER_TYPES = ["buyer", "seller", "tenant", "landlord", "guest", "investor", "business"]
INTERESTS = ["buy", "rent", "lease", "short_stay", "sell", "management", "commercial", "other"]
# What someone who asks about a listing wants, from the listing itself: (interest, customer type)
FROM_LISTING = {"sale": ("buy", "buyer"), "rent": ("rent", "tenant"), "lease": ("lease", "tenant"), "short_stay": ("short_stay", "guest")}
FROM_INTEREST = {"buy": "buyer", "rent": "tenant", "lease": "tenant", "short_stay": "guest", "sell": "seller", "management": "landlord",
                 "commercial": "business", "other": "buyer"}
WANTS = {"buy": ["sale"], "rent": ["rent"], "lease": ["lease"], "short_stay": ["short_stay"], "commercial": ["lease", "rent", "sale"]}
COMMERCIAL = ["commercial", "shop", "office", "industrial", "warehouse", "factory_shed"]


def places_wanted(lead):
    return [x.strip().lower() for x in re.split(r"[,/;]", lead.get("preferred_locations") or "") if len(x.strip()) > 2]


def match_query(lead):
    """Listings on (or ready for) the market for what the person wants, up to 10% above their budget."""
    f = {"status": {"$in": ["published", "ready_to_market", "under_offer"]}, "deleted": {"$ne": True}}
    if lead.get("interest") in WANTS:
        f["transaction"] = {"$in": WANTS[lead["interest"]]}
    if lead.get("interest") == "commercial":
        f["category"] = {"$in": COMMERCIAL}
    if lead.get("budget_max"):
        f["$or"] = [{"compare_price": {"$lte": float(lead["budget_max"]) * 1.1}}, {"compare_price": None}, {"price_on_request": True}]
    return f


def match_score(lead, p):
    """(score, reasons in plain words). Prices compare as whole prices, or rents per month."""
    score, why = 0, []
    hay = f"{p.get('locality', '')} {p.get('city', '')} {p.get('pincode', '')}".lower()
    if any(x in hay for x in places_wanted(lead)):
        score += 3
        why.append("preferred location")
    price = p.get("compare_price")
    low, high = lead.get("budget_min") or 0, lead.get("budget_max")
    if price and high and low <= price <= high:
        score += 3
        why.append("within budget")
    elif price and high and high < price <= high * 1.1:
        score += 1
        why.append("just above budget")
    words = (lead.get("requirements") or "").lower()
    if p.get("bedrooms") and re.search(rf"\b{p['bedrooms']}\s*(bhk|bed)", words):
        score += 2
        why.append(f"{p['bedrooms']} BHK")
    kind = (p.get("category") or "").replace("_", " ")
    if kind and kind in words:
        score += 1
        why.append(kind)
    if p.get("status") == "published":
        score += 1
    return score, why
