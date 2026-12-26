"""Investor portfolios, payouts and statements."""
from fastapi import HTTPException

from app.core.audit import audit
from app.core.clock import now_iso, say_day, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.core.settings import get_settings
from app.documents.pdf import inr, make_pdf
from app.domain.money import r2, rupees
from app.domain.returns import fy_start, holding_values, month_ends, split_pro_rata, worth, xirr
from app.services.ledger import post_ledger, reverse_for

PROJECT = ("id", "code", "name", "kind", "city", "locality", "status", "target_irr_pct", "cover_image")
LIVE = {"reversed": {"$ne": True}}


async def books(project_ids=None):
    """{project: (project, investments, distributions)} read in three queries, for one investor or for everyone."""
    f = {"project_id": {"$in": list(project_ids)}} if project_ids is not None else {}
    projects = await db.inv_projects.find({"id": {"$in": list(project_ids)}} if project_ids is not None else {"deleted": {"$ne": True}}, {"_id": 0}).to_list(2000)
    out = {p["id"]: (p, [], []) for p in projects}
    async for i in db.investments.find({**f, **LIVE}, {"_id": 0}).sort("date", 1):
        if i["project_id"] in out:
            out[i["project_id"]][1].append(i)
    async for d in db.distributions.find({**f, **LIVE}, {"_id": 0, "created_by": 0}):
        if d["project_id"] in out:
            out[d["project_id"]][2].append(d)
    return out


async def project_book(pid):
    return (await books([pid])).get(pid)


async def _own_books(investor_id):
    return await books(await db.investments.distinct("project_id", {"investor_id": investor_id, **LIVE}))


def _totals(holdings, flows, paid_this_year):
    active = [h for h in holdings if h["status"] == "active"]
    add = lambda rows, k: r2(sum(h.get(k) or 0 for h in rows))  # noqa: E731
    t = {"invested": add(holdings, "amount"), "active_invested": add(active, "amount"), "current_value": add(active, "current_value"),
         "distributions": add(holdings, "distributions"), "net_distributions": add(holdings, "net_distributions"), "tds": add(holdings, "tds"),
         "realised": add(holdings, "exit_amount"), "xirr": xirr(flows), "holdings": len(active), "ytd_distributions": r2(paid_this_year)}
    t["gain"] = r2(t["current_value"] + t["distributions"] + t["realised"] - t["invested"])
    return t


def portfolio_from(all_books, investor_ids, on):
    """{investor: (holdings, totals)} on a day, valuing each project once."""
    year, held, flows, paid = fy_start(on), {i: [] for i in investor_ids}, {}, {}
    for p, invs, dists in all_books.values():
        if not any(i["investor_id"] in held for i in invs):
            continue
        values, _, _ = holding_values(p, invs, dists, on)
        for i in invs:
            if i["investor_id"] in held and i["id"] in values:
                v = dict(values[i["id"]])
                flows.setdefault(i["investor_id"], []).extend(v.pop("flows"))
                held[i["investor_id"]].append({**i, **v, "project": {k: p.get(k) for k in PROJECT}})
        for d in dists:
            if year <= d["date"] <= on:
                paid[d["investor_id"]] = paid.get(d["investor_id"], 0) + d["gross"]
    return {i: (sorted(rows, key=lambda h: h["date"]), _totals(rows, flows.get(i, []), paid.get(i, 0))) for i, rows in held.items()}


async def portfolio(investor_id, on=None):
    """(holdings, totals, books) of one investor as they stood on a day."""
    mine = await _own_books(investor_id)
    holdings, totals = portfolio_from(mine, [investor_id], on or today_str())[investor_id]
    return holdings, totals, mine


def value_series(investor_id, own_books):
    """Month by month: money put in, what it was worth, and payouts received."""
    starts = [i["date"] for _, invs, _ in own_books.values() for i in invs if i["investor_id"] == investor_id]
    if not starts:
        return []
    days = list(month_ends(min(starts), today_str()))
    out = [{"month": d[:7], "value": 0.0, "invested": 0.0, "distributions": 0.0} for d in days]
    for p, invs, dists in own_books.values():
        mine = [i for i in invs if i["investor_id"] == investor_id]
        got = [(d["date"], d["gross"]) for d in dists if d["investor_id"] == investor_id]
        for row, day, (values, _, _) in zip(out, days, worth(p, invs, dists, days), strict=True):
            row["value"] += sum(values.get(i["id"], 0) for i in mine)
            row["invested"] += sum(i["amount"] for i in mine if i["date"] <= day)
            row["distributions"] += sum(amount for paid_on, amount in got if paid_on <= day)
    return [{**r, **{k: r2(r[k]) for k in ("value", "invested", "distributions")}} for r in out]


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


# ---------------- Payouts ----------------
async def distribute(p, day, kind, amount, tds_pct, period, reference, user):
    """Pays an amount to everyone who holds the project on that day, by their share."""
    _, invs, dists = await project_book(p["id"])
    (_, shares, _), = worth(p, invs, dists, [day])
    parts = [(i, shares[i["id"]]) for i in invs if shares.get(i["id"])]
    if not parts:
        raise HTTPException(422, "No investors held this project on that date")
    batch, rows = new_id(), []
    for i, part in split_pro_rata(amount, parts):
        tds = r2(part * tds_pct / 100)
        rows.append({"id": new_id(), "code": await next_code("distribution", "SE-DS-", 5), "batch_id": batch, "project_id": p["id"],
                     "project_name": p["name"], "investor_id": i["investor_id"], "investor_name": i.get("investor_name"), "investment_id": i["id"], "date": day,
                     "kind": kind, "gross": part, "tds": tds, "net": r2(part - tds), "period": period, "reference": reference,
                     "created_by": user["id"], "created_at": now_iso()})
    await db.distributions.insert_many([dict(r) for r in rows])
    what = f"{kind.replace('_', ' ').title()} {period or day}"
    for d in rows:
        await post_ledger("investor_funds", "out", d["net"], "distribution", d["id"], f"{what} to {d['investor_name']} ({p['name']})",
                          user, d["investor_id"], f"investor_{kind}", p.get("branch_id"))
        await post_ledger("investor_funds", "out", d["tds"], "distribution", d["id"], f"TDS withheld {d['investor_name']} ({p['name']})",
                          user, d["investor_id"], "tds_payable", p.get("branch_id"))
    net = {}
    for d in rows:
        net[d["investor_id"]] = net.get(d["investor_id"], 0) + d["net"]
    async for u in db.users.find({"role": "investor", "investor_id": {"$in": list(net)}, "active": True}, {"_id": 0, "id": 1, "investor_id": 1}):
        await notify([u["id"]], f"Payout from {p['name']}", f"{rupees(net[u['investor_id']])} ({period or say_day(day)})", "/investor/payouts", dedupe=f"dist:{batch}")
    await audit(user, "distribution_posted", "investors", p["id"], {"amount": amount, "investors": len(net), "kind": kind})
    return batch, rows


async def undo_distribution(batch_id, reason, user):
    rows = await db.distributions.find({"batch_id": batch_id, **LIVE}, {"_id": 0}).to_list(5000)
    if not rows:
        raise HTTPException(404, "Payout not found, or already taken back")
    r = await db.distributions.update_many({"batch_id": batch_id, **LIVE}, {"$set": {"reversed": True, "reversed_at": now_iso(), "reversed_reason": reason}})
    if r.modified_count != len(rows):
        raise HTTPException(409, "Someone else changed this payout. Refresh and check.")
    for d in rows:
        await reverse_for("distribution", d["id"], reason, user)
    await audit(user, "distribution_reversed", "investors", rows[0]["project_id"], {"batch": batch_id, "amount": r2(sum(d["gross"] for d in rows)), "reason": reason})
    return len(rows)


async def undo_investment(m, reason, user):
    if m["status"] != "active":
        raise HTTPException(422, "This investment has exited")
    if await db.distributions.find_one({"investment_id": m["id"], **LIVE}, {"_id": 0, "id": 1}):
        raise HTTPException(422, "Payouts were made on this investment. Take those back first.")
    r = await db.investments.update_one({"id": m["id"], "status": "active", **LIVE}, {"$set": {"reversed": True, "reversed_at": now_iso(), "reversed_reason": reason}})
    if not r.modified_count:
        raise HTTPException(409, "This was already taken back")
    await reverse_for("investment", m["id"], reason, user)
    await audit(user, "investment_reversed", "investors", m["id"], {"amount": m["amount"], "reason": reason})


# ---------------- Statement ----------------
async def investor_statement_pdf(investor_id, frm, to):
    i = await get_investor_or_404(investor_id)
    holdings, totals, _ = await portfolio(investor_id, to)
    dist = await db.distributions.find({"investor_id": investor_id, "date": {"$gte": frm, "$lte": to}, **LIVE}, {"_id": 0}).sort("date", 1).to_list(5000)
    rows = [[h["project"]["name"], h["date"], inr(h["amount"]), f"{h['share_pct']:g}%",
             inr(h["current_value"]) if h["status"] == "active" else f"Exited {inr(h.get('exit_amount'))}",
             inr(h["distributions"]), f"{h['xirr']:g}%" if h["xirr"] is not None else "-"] for h in holdings]
    rows += [["", "", "", "", "", "", ""]] if dist else []
    rows += [[f"Payout · {d['project_name']}", d["date"], d["kind"].replace("_", " "), d.get("period") or "", f"TDS {inr(d['tds'])}",
              inr(d["gross"]), inr(d["net"])] for d in dist]
    meta = [("Investor", f"{i['name']} ({i['code']})"), ("Period", f"{frm} to {to}"), ("PAN (last 4)", i.get("pan_last4") or "-")]
    totals_rows = [("Total invested", inr(totals["invested"])), ("Current value of active holdings", inr(totals["current_value"])),
                   (f"Payouts up to {to} (before TDS)", inr(totals["distributions"])), ("Payouts in this period", inr(sum(d["gross"] for d in dist))),
                   ("TDS withheld in this period", inr(sum(d["tds"] for d in dist))),
                   (f"Annualised return (XIRR) up to {to}", f"{totals['xirr']:g}%" if totals["xirr"] is not None else "-"),
                   (f"Gain up to {to} (value + payouts − invested)", inr(totals["gain"]))]
    return make_pdf(f"Investor Statement {frm} to {to}", await get_settings(), meta,
                    ["Holding / payout", "Date", "Invested / type", "Share / period", "Value", "Payouts (gross)", "XIRR / net"],
                    rows, totals_rows,
                    "Values use the latest valuation recorded for each project by the end of the period and are estimates, not offers. "
                    "Past returns do not guarantee future returns. TDS certificates are issued separately.")
