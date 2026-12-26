"""Rent receipts and bill receipts."""

from app.core.db import db
from app.core.settings import get_settings
from app.documents.pdf import inr, make_pdf
from app.domain.rent import period_text


def _taken_back(p):
    return [("Status", f"TAKEN BACK on {p.get('reversed_on')}: {p.get('reversed_reason') or ''}")] if p.get("reversed") else []


def _method(p):
    return {"deposit": "From the deposit", "moved": "Moved between months"}.get(p["method"]) or p["method"].replace("_", " ").title()


async def rent_receipt_pdf_bytes(p):
    lease = await db.leases.find_one({"id": p["lease_id"]}, {"_id": 0, "schedule": 0}) or {}
    owner = await db.owners.find_one({"id": p.get("owner_id")}, {"_id": 0, "name": 1}) or {}
    back = p["amount"] < 0
    return make_pdf(f"{'Rent Given Back' if back else 'Rent Receipt'} {p['receipt_no']}", await get_settings(),
                    [("Paid to" if back else "Received from", lease.get("tenant_name", "-")), ("Property", lease.get("property_title", "-")),
                     ("Lease", p["lease_code"]), ("Rent for", period_text(p["period"])), ("Date paid" if back else "Date received", p["date"]),
                     ("Method", _method(p)), ("Reference", p.get("reference") or "-"),
                     ("On behalf of" if back else "Received on behalf of", owner.get("name", "the property owner")), *_taken_back(p)],
                    [], [], [("Amount given back" if back else "Amount received", inr(abs(p["amount"])))],
                    "Rent is collected on behalf of the property owner and held in the owner-funds account.")


async def bill_receipt_pdf_bytes(p):
    c = await db.lease_charges.find_one({"id": p["charge_id"]}, {"_id": 0}) or {}
    meta = [("Received from", c.get("tenant_name", "-")), ("Property", c.get("property_title", "-")), ("Lease", p["lease_code"]),
            ("Bill", f"{c.get('code', '')} · {p['label']}"), ("Date received", p["date"]),
            ("Method", _method(p)), ("Reference", p.get("reference") or "-")]
    if c.get("units") is not None:
        meta.insert(4, ("Meter", f"{c.get('reading_prev'):g} → {c.get('reading_curr'):g} = {c['units']:g} units × Rs. {c.get('rate'):g}"
                        + (f" + Rs. {c['fixed']:g} fixed" if c.get("fixed") else "")))
    if c.get("consumer_no"):
        meta.append(("Consumer / service no.", c["consumer_no"]))
    meta += _taken_back(p)
    note = ("Collected on behalf of the property owner and passed to them in full." if p["payee"] == "owner"
            else "Received by Sellandiamman Estates for the service named above.")
    return make_pdf(f"Bill Receipt {p['receipt_no']}", await get_settings(), meta, [], [],
                    [("Bill amount", inr(c.get("amount", 0))), ("Amount received", inr(p["amount"])),
                     ("Balance on this bill", inr(max(0, c.get("amount", 0) - c.get("paid", 0))))], note)
