"""Investor portfolios and statements."""
from fastapi import HTTPException

from app.core.clock import today_ist
from app.core.db import db
from app.core.settings import get_settings
from app.documents.pdf import inr, make_pdf
from app.domain.money import r2
from app.domain.returns import fy_start, holding_values, month_ends, xirr


async def project_book(pid):
    """Everything needed to value a project: investments, distributions, capital and the latest value."""
    p = await db.inv_projects.find_one({"id": pid}, {"_id": 0})
    inv = await db.investments.find({"project_id": pid}, {"_id": 0}).to_list(5000)
    dist = await db.distributions.find({"project_id": pid}, {"_id": 0}).to_list(20000)
    return p, inv, dist


async def portfolio(investor_id, on=None):
    on = on or today_ist().isoformat()
    invs = await db.investments.find({"investor_id": investor_id}, {"_id": 0}).sort("date", 1).to_list(500)
    holdings, flows = [], []
    books = {}
    for i in invs:
        if i["project_id"] not in books:
            books[i["project_id"]] = await project_book(i["project_id"])
        p, all_inv, all_dist = books[i["project_id"]]
        vals, capital, value = holding_values(p, all_inv, all_dist, on)
        v = vals[i["id"]]
        flows += v.pop("flows")
        holdings.append({**i, **v, "project": {k: p.get(k) for k in ("id", "code", "name", "kind", "city", "locality", "status",
                                                                     "target_irr_pct", "cover_image")}})
    active = [h for h in holdings if h["status"] == "active"]
    totals = {"invested": r2(sum(h["amount"] for h in holdings)), "active_invested": r2(sum(h["amount"] for h in active)),
              "current_value": r2(sum(h["current_value"] for h in active)), "distributions": r2(sum(h["distributions"] for h in holdings)),
              "net_distributions": r2(sum(h["net_distributions"] for h in holdings)), "tds": r2(sum(h["tds"] for h in holdings)),
              "realised": r2(sum(h.get("exit_amount") or 0 for h in holdings)), "xirr": xirr(flows), "holdings": len(active)}
    totals["gain"] = r2(totals["current_value"] + totals["distributions"] + totals["realised"] - totals["invested"])
    totals["ytd_distributions"] = r2(sum(d["gross"] for d in await db.distributions.find(
        {"investor_id": investor_id, "date": {"$gte": fy_start(on)}}, {"_id": 0, "gross": 1}).to_list(5000)))
    return holdings, totals, books


async def value_series(investor_id):
    invs = await db.investments.find({"investor_id": investor_id}, {"_id": 0}).to_list(500)
    if not invs:
        return []
    t = today_ist().isoformat()
    books = {pid: await project_book(pid) for pid in {i["project_id"] for i in invs}}
    out = []
    for me in month_ends(min(i["date"] for i in invs), t):
        value = invested = paid = 0.0
        for pid, (p, all_inv, all_dist) in books.items():
            vals, _, _ = holding_values(p, [x for x in all_inv if x["date"] <= me], all_dist, me)
            for i in invs:
                if i["project_id"] == pid and i["date"] <= me:
                    invested += i["amount"]
                    if i["status"] == "active" or (i.get("exit_date") or "9999") > me:
                        value += vals.get(i["id"], {}).get("current_value", 0)
            paid += sum(d["gross"] for d in all_dist if d["investor_id"] == investor_id and d["date"] <= me)
        out.append({"month": me[:7], "value": r2(value), "invested": r2(invested), "distributions": r2(paid)})
    return out


async def get_investor_or_404(iid):
    i = await db.investors.find_one({"id": iid, "deleted": {"$ne": True}}, {"_id": 0})
    if not i:
        raise HTTPException(404, "Investor not found")
    return i


async def get_project_or_404(pid):
    p = await db.inv_projects.find_one({"id": pid, "deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Project not found")
    return p


async def investor_statement_pdf(investor_id, frm, to):
    i = await get_investor_or_404(investor_id)
    holdings, totals, _ = await portfolio(investor_id, to)
    dist = await db.distributions.find({"investor_id": investor_id, "date": {"$gte": frm, "$lte": to}}, {"_id": 0}).sort("date", 1).to_list(5000)
    rows = [[h["project"]["name"], h["date"], inr(h["amount"]), f"{h['share_pct']:g}%",
             inr(h["current_value"]) if h["status"] == "active" else f"Exited {inr(h.get('exit_amount'))}",
             inr(h["distributions"]), f"{h['xirr']:g}%" if h["xirr"] is not None else "-"] for h in holdings]
    rows += [["", "", "", "", "", "", ""]] if dist else []
    rows += [[f"Payout · {d['project_name']}", d["date"], d["kind"].replace("_", " "), d.get("period") or "", f"TDS {inr(d['tds'])}",
              inr(d["gross"]), inr(d["net"])] for d in dist]
    meta = [("Investor", f"{i['name']} ({i['code']})"), ("Period", f"{frm} to {to}"), ("PAN (last 4)", i.get("pan_last4") or "-")]
    totals_rows = [("Total invested", inr(totals["invested"])), ("Current value of active holdings", inr(totals["current_value"])),
                   ("Payouts to date (before TDS)", inr(totals["distributions"])), ("Payouts in this period", inr(sum(d["gross"] for d in dist))),
                   ("TDS withheld in this period", inr(sum(d["tds"] for d in dist))),
                   ("Annualised return (XIRR) to date", f"{totals['xirr']:g}%" if totals["xirr"] is not None else "-"),
                   ("Gain to date (value + payouts − invested)", inr(totals["gain"]))]
    return make_pdf(f"Investor Statement {frm} to {to}", await get_settings(), meta,
                    ["Holding / payout", "Date", "Invested / type", "Share / period", "Value", "Payouts (gross)", "XIRR / net"],
                    rows, totals_rows,
                    "Current values use the latest valuation recorded for each project and are estimates, not offers. "
                    "Past returns do not guarantee future returns. TDS certificates are issued separately.")
