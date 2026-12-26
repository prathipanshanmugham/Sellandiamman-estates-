"""Monthly owner statements."""

from app.core.db import db
from app.core.settings import get_settings
from app.documents.pdf import inr, make_pdf
from app.domain.rent import calc_owner_statement


async def statement_data(oid, month):
    rents = await db.rent_payments.find({"owner_id": oid, "period": month}, {"_id": 0}).to_list(1000)
    props = [p["id"] for p in await db.properties.find({"owner_id": oid}, {"_id": 0, "id": 1}).to_list(500)]
    wos = await db.work_orders.find({"property_id": {"$in": props}, "charge_to": "owner", "status": {"$in": ["completed", "closed"]},
                                     "completed_at": {"$regex": f"^{month}"}}, {"_id": 0}).to_list(500)
    exps = [{"amount": w.get("actual_cost") or 0, "description": f"{w['code']} {w['title']}", "property_id": w["property_id"]}
            for w in wos]
    chg = await owner_charge_items(oid, month)
    calc = calc_owner_statement([{"amount": r["amount"], "fee_pct": r.get("mgmt_fee_pct", 0)} for r in rents], exps, chg)
    return rents, exps, calc


async def owner_charge_items(oid, month):
    """Bills (EB, water…) collected from tenants in the month on the owner's behalf; they pass to the owner in full."""
    rows = await db.charge_payments.find({"owner_id": oid, "payee": "owner", "mode": "collect", "month": month},
                                         {"_id": 0}).sort("date", 1).to_list(1000)
    return [{"amount": r["amount"], "description": f"{r['label']} ({r['lease_code']})", "property_id": r["property_id"],
             "date": r["date"], "receipt_no": r.get("receipt_no"), "lease_code": r["lease_code"]} for r in rows]


async def by_branch(oid, rents, exps, charges=()):
    """Splits a statement by the branch of each property, so every branch's books balance."""
    pb = {p["id"]: p.get("branch_id") for p in await db.properties.find({"owner_id": oid}, {"_id": 0, "id": 1, "branch_id": 1}).to_list(500)}
    out = {}
    blank = lambda: {"rent": 0.0, "fee": 0.0, "exp": 0.0, "chg": 0.0}  # noqa: E731
    for r in rents:
        b = out.setdefault(pb.get(r["property_id"]) or "_none", blank())
        b["rent"] += r["amount"]
        b["fee"] += r["amount"] * float(r.get("mgmt_fee_pct") or 0) / 100
    for e in exps:
        b = out.setdefault(pb.get(e["property_id"]) or "_none", blank())
        b["exp"] += float(e["amount"] or 0)
    for c in charges:
        b = out.setdefault(pb.get(c["property_id"]) or "_none", blank())
        b["chg"] += float(c["amount"] or 0)
    for b in out.values():
        for k in ("rent", "fee", "exp", "chg"):
            b[k] = round(b[k], 2)
        b["net"] = round(b["rent"] - b["fee"] - b["exp"] + b["chg"], 2)
    return out


async def owner_statement_pdf(oid, month):
    owner = await db.owners.find_one({"id": oid}, {"_id": 0}) or {}
    rents, exps, calc = await statement_data(oid, month)
    settled = await db.owner_statements.find_one({"owner_id": oid, "month": month}, {"_id": 0}) or {}
    rows = [[r["date"], r["lease_code"], f"Rent {r['period']}", inr(r["amount"])] for r in rents]
    chg = await owner_charge_items(oid, month)
    rows += [[c["date"], c["lease_code"], f"Collected for you: {c['description'].rsplit(' (', 1)[0]}", inr(c["amount"])] for c in chg]
    rows += [["", "", f"Expense: {e['description']}", inr(-e["amount"])] for e in exps]
    meta = [("Owner", owner.get("name", "-")), ("Owner code", owner.get("code", "-")), ("Month", month)]
    if settled:
        meta += [("Statement", settled.get("code")), ("Payout", str(settled.get("payout_status", "")).replace("_", " ")),
                 ("Transfer reference", settled.get("payout_reference") or "-")]
    return make_pdf(f"Owner Statement {month}", await get_settings(), meta,
                    ["Date", "Lease", "Description", "Amount"], rows,
                    [("Rent collected", inr(calc["rent_collected"])), ("Management fee", inr(-calc["management_fee"])),
                     ("Expenses", inr(-calc["expenses"]))] +
                    ([("Bills collected for you (EB, water…)", inr(calc["charges_collected"]))] if calc["charges_collected"] else []) +
                    [("Net payable to owner", inr(calc["net_payable"]))],
                    "Funds are held on behalf of the owner and are not company revenue.")
