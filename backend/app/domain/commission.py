"""Brokerage commission: percent, fixed or months of rent, less co-broker shares."""

from app.domain.money import r2

COMMISSION_TYPES = ("percent", "fixed", "months_rent")


def calc_commission(base_value, rule, splits=None):
    rule = rule or {}
    t = rule.get("type")
    v = float(rule.get("value") or 0)
    base = float(base_value or 0)
    if t not in COMMISSION_TYPES:
        raise ValueError("Commission type must be percent, fixed or months_rent")
    if v < 0 or base < 0:
        raise ValueError("The commission cannot be below zero")
    if t == "percent":
        if v > 100:
            raise ValueError("The percentage cannot be above 100")
        gross = base * v / 100
    elif t == "fixed":
        gross = v
    else:
        gross = base * v
    gross = r2(gross)
    rows, total = [], 0.0
    for s in splits or []:
        pct = float(s.get("percent") or 0)
        if pct < 0 or pct > 100:
            raise ValueError("Each share is between 0 and 100 percent")
        amt = r2(gross * pct / 100)
        rows.append({"party": str(s.get("party", ""))[:120], "kind": s.get("kind", "co_broker"), "percent": pct, "amount": amt})
        total += amt
    if r2(total) > gross:
        raise ValueError("The shares add up to more than the commission")
    return {"gross": gross, "splits": rows, "splits_total": r2(total), "company_net": r2(gross - total)}


STAGES = ["negotiation", "agreement", "closing", "won", "cancelled", "disputed"]


def default_checklist(kind):
    base = ["Commission agreement signed", "Identity verified (parties)", "Title / ownership documents reviewed"]
    extra = {"sale": ["Sale agreement drafted", "Registration date fixed"],
             "rent": ["Rental agreement executed", "Deposit received", "Move-in checklist"],
             "lease": ["Lease deed executed", "Security deposit received", "Handover completed"]}
    return [{"item": i, "done": False} for i in base + extra.get(kind, [])]
