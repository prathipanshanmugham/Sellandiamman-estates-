"""Owner statements.

Everything received for an owner or spent for them waits until it is put in a statement. A statement for a month takes
all that is waiting up to the end of that month, whatever period the rent was for, so rent that arrives late is paid
out with the next statement instead of being forgotten. Settling a statement keeps its lines as they were and marks
each item with it; nothing can be paid twice or left out. When costs are more than the money received, the difference
is carried to the next statement. The owner's share of settled short stays is part of the same statement, so an owner
gets one payment a month for everything."""
import asyncio

from fastapi import HTTPException

from app.core.access import branch_filter
from app.core.audit import audit
from app.core.clock import add_month, month_end, now_iso, say_days, today_str
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.once import only_once
from app.core.settings import get_settings
from app.core.updates import careful
from app.documents.pdf import inr, make_pdf
from app.domain.money import r2
from app.domain.rent import calc_owner_statement, fee_on, period_text
from app.services.ledger import post_ledger

WAITING = {"statement_id": None}  # not in a statement yet (also matches older records without the field)
DONE_WORK = ("completed", "closed")
# line type: (collection, sign on the owner's money)
SOURCES = {"rent": ("rent_payments", 1), "bill": ("charge_payments", 1), "stay": ("bookings", 1), "repair": ("work_orders", -1), "expense": ("expenses", -1)}
PART = {"rent": "rent", "bill": "chg", "stay": "stay", "repair": "exp", "expense": "own"}  # its place in the branch split


def _line(kind, rec, day, text, amount, prop, fee=0.0, **extra):
    return {"id": f"{kind}:{rec['id']}", "kind": kind, "ref_id": rec["id"], "date": day, "text": text, "amount": r2(amount), "fee": r2(fee),
            "property_id": rec.get("property_id"), "property": (prop or {}).get("title"), "branch_id": (prop or {}).get("branch_id") or rec.get("branch_id"), **extra}


async def waiting_by_owner(oids, upto):
    """Everything not yet in a statement, up to a day, for each owner: rent, bills collected, repairs, costs, returns."""
    fields = {"_id": 0, "id": 1, "title": 1, "branch_id": 1, "owner_id": 1}
    props = {p["id"]: p for p in await db.properties.find({"owner_id": {"$in": oids}}, fields).to_list(20000)}
    mine, live = {"owner_id": {"$in": oids}}, {**WAITING, "reversed": {"$ne": True}, "date": {"$lte": upto}}
    back = {"reversed": True, "statement_id": {"$ne": None}, "reversal_statement_id": None, "reversed_on": {"$lte": upto}}
    owner_bills = {**mine, "payee": "owner", "mode": "collect"}
    rents, rent_back, bills, bill_back, work, costs, stays = await asyncio.gather(
        db.rent_payments.find({**mine, **live}, {"_id": 0}).to_list(20000),
        db.rent_payments.find({**mine, **back}, {"_id": 0}).to_list(5000),
        db.charge_payments.find({**owner_bills, **live}, {"_id": 0}).to_list(20000),
        db.charge_payments.find({**owner_bills, **back}, {"_id": 0}).to_list(5000),
        db.work_orders.find({"$or": [mine, {"owner_id": None, "property_id": {"$in": list(props)}}], "charge_to": "owner", "status": {"$in": DONE_WORK}, **WAITING,
                             "actual_cost": {"$gt": 0}, "completed_on": {"$lte": upto}}, {"_id": 0, "history": 0}).to_list(10000),
        db.expenses.find({**mine, "paid_from": "owner_funds", **live}, {"_id": 0}).to_list(10000),
        db.bookings.find({**mine, "settled": True, **WAITING, "owner_payout": {"$ne": 0}, "settled_on": {"$lte": upto}}, {"_id": 0, "issues": 0}).to_list(10000))
    # homes that have another owner by now
    sold = {r.get("property_id") for rows in (rents, rent_back, bills, bill_back, work, costs, stays) for r in rows} - {None, *props}
    props.update({p["id"]: p for p in await db.properties.find({"id": {"$in": list(sold)}}, fields).to_list(20000)} if sold else {})
    out = {oid: [] for oid in oids}

    def add(oid, line):
        if oid in out:
            out[oid].append(line)
    for p in rents + rent_back:
        gone, pct = bool(p.get("reversed")), p.get("mgmt_fee_pct") or 0
        sign, why = -1 if gone else 1, p.get("reversed_reason") or "reversed"
        what = "used for another month" if p["method"] == "moved" else "given back to the tenant"
        text = f"Rent {period_text(p['period'])}" + (f" {what if p['amount'] < 0 else ''}" if not gone else f" taken back: {why}" if p["amount"] > 0 else
                                                     f" not given back after all: {why}").rstrip()
        add(p["owner_id"], _line("rent", p, p["reversed_on"] if gone else p["date"], text, sign * p["amount"], props.get(p["property_id"]),
                                 sign * fee_on(p["amount"], pct), fee_pct=pct, period=p["period"], lease_code=p.get("lease_code"),
                                 lease_id=p.get("lease_id"), receipt_no=p.get("receipt_no"), **({"back": True} if gone else {})))
    for p in bills + bill_back:
        gone = bool(p.get("reversed"))
        add(p["owner_id"], _line("bill", p, p["reversed_on"] if gone else p["date"], p["label"] + (" taken back" if gone else ""),
                                 -p["amount"] if gone else p["amount"], props.get(p["property_id"]), lease_code=p.get("lease_code"),
                                 receipt_no=p.get("receipt_no"), charge_id=p.get("charge_id"), **({"back": True} if gone else {})))
    for w in work:
        prop = props.get(w["property_id"]) or {}
        add(w.get("owner_id") or prop.get("owner_id"), _line("repair", w, w["completed_on"], f"{w['code']} {w['title']}", w["actual_cost"], prop))
    for e in costs:
        add(e["owner_id"], _line("expense", e, e["date"], e.get("description") or e["category"],
                                 e["amount"] + (e.get("gst_amount") or 0), props.get(e.get("property_id"))))
    for b in stays:
        add(b["owner_id"], _line("stay", b, b["settled_on"], f"Stay {b['code']}, {say_days(b['check_in'], b['check_out'])}", b["owner_payout"], props.get(b["property_id"]),
                                 gross=b.get("gross"), platform=b.get("platform")))
    return {oid: sorted(rows, key=lambda x: (x["date"], x["kind"])) for oid, rows in out.items()}


async def waiting_lines(oid, upto):
    return (await waiting_by_owner([oid], upto))[oid]


def totals(lines, brought=0.0):
    rents = [{"amount": x["amount"], "fee_pct": x.get("fee_pct")} for x in lines if x["kind"] == "rent"]
    pick = lambda k: [x for x in lines if x["kind"] == k]  # noqa: E731
    return calc_owner_statement(rents, pick("repair"), pick("bill"), pick("expense"), pick("stay"), brought)


def by_branch(lines, brought=None):
    """The same totals for each branch, so every branch's books balance."""
    out, parts = {}, ("rent", "fee", "exp", "own", "chg", "stay", "brought")
    for x in lines:
        b = out.setdefault(x.get("branch_id") or "_none", dict.fromkeys(parts, 0.0))
        b[PART[x["kind"]]] += x["amount"]
        b["fee"] += x["fee"]
    for k, v in (brought or {}).items():
        out.setdefault(k, dict.fromkeys(parts, 0.0))["brought"] += v
    for b in out.values():
        for k in list(b):
            b[k] = r2(b[k])
        b["net"] = r2(b["brought"] + b["rent"] - b["fee"] - b["exp"] - b["own"] + b["chg"] + b["stay"])
    return out


async def carried_over(oid):
    """The last statement of an owner that ended below zero and has not been taken over yet."""
    return await db.owner_statements.find_one({"owner_id": oid, "payout_status": "carried_forward", "carried_to": None}, {"_id": 0},
                                              sort=[("month", -1)])


def view(st):
    """A settled statement as screens and PDFs show it, from the lines kept when it was settled."""
    lines = st.get("lines") or []
    return {**st, "rents": [x for x in lines if x["kind"] == "rent"], "charge_items": [x for x in lines if x["kind"] == "bill"],
            "expense_items": [x for x in lines if x["kind"] in ("repair", "expense")], "stay_items": [x for x in lines if x["kind"] == "stay"]}


async def statement_for(oid, month):
    """The settled statement of a month, or what it would be if it were settled now."""
    st = await db.owner_statements.find_one({"owner_id": oid, "month": month}, {"_id": 0})
    if st:
        return {**view(st), "settled": {k: v for k, v in st.items() if k not in ("lines", "by_branch")}}
    last = await db.owner_statements.find_one({"owner_id": oid}, {"_id": 0, "month": 1}, sort=[("month", -1)])
    lines = [] if last and last["month"] >= month else await waiting_lines(oid, min(month_end(month), today_str()))
    carry = await carried_over(oid) if lines or not last or last["month"] < month else None
    out = {"month": month, "owner_id": oid, "lines": lines, **totals(lines, carry["net_payable"] if carry else 0.0), "settled": None}
    return view(out)


async def settle(owner, month, user, leave_out=()):
    """Closes a month for an owner. Lines left out stay waiting for the next statement."""
    oid = owner["id"]
    if month > today_str()[:7]:
        raise HTTPException(422, "That month has not started yet")
    async with only_once(f"statement:{oid}:{month}", "This month is settled already"):
        last = await db.owner_statements.find_one({"owner_id": oid}, {"_id": 0, "month": 1}, sort=[("month", -1)])
        if last and last["month"] >= month:
            raise HTTPException(409, "This month is settled already" if last["month"] == month else
                                f"A later month ({period_text(last['month'])}) is already settled. Choose a month after it.")
        lines = [x for x in await waiting_lines(oid, min(month_end(month), today_str())) if x["id"] not in set(leave_out)]
        carry = await carried_over(oid)
        if not lines and not carry:
            raise HTTPException(422, "Nothing was received or spent for this owner up to the end of this month")
        calc = totals(lines, carry["net_payable"] if carry else 0.0)
        split = by_branch(lines, {k: v["net"] for k, v in (carry.get("by_branch") or {"_none": {"net": carry["net_payable"]}}).items()} if carry else None)
        net = calc["net_payable"]
        st = {"id": new_id(), "code": await next_code("statement", "OS-", 5), "owner_id": oid, "owner_name": owner["name"], "month": month,
              **calc, "lines": lines, "by_branch": split, "branch_ids": [k for k in split if k != "_none"], "carried_from": carry and carry["id"], "carried_to": None,
              "payout_status": "pending_manual_transfer" if net > 0 else "carried_forward" if net < 0 else "nothing_due",
              "by": user["id"], "by_name": user["name"], "created_at": now_iso()}
        await db.owner_statements.insert_one(dict(st))
        for kind, (coll, _) in SOURCES.items():
            new = [x["ref_id"] for x in lines if x["kind"] == kind and not x.get("back")]
            back = [x["ref_id"] for x in lines if x["kind"] == kind and x.get("back")]
            if new:
                await db[coll].update_many({"id": {"$in": new}}, {"$set": {"statement_id": st["id"], **({"payout_status": "in_statement"} if kind == "stay" else {})}})
            if back:
                await db[coll].update_many({"id": {"$in": back}}, {"$set": {"reversal_statement_id": st["id"]}})
        if carry:
            await db.owner_statements.update_one({"id": carry["id"]}, {"$set": {"carried_to": st["id"]}})
        await _post(st, owner, user)
    await audit(user, "owner_statement_settled", "owners", oid, {"month": month, **calc})
    return st


async def _post(st, owner, user, sign=1):
    """Our fee and repair costs move from the owner's money to the company, and their share of short stays joins their
    rent money, branch by branch (sign -1 undoes it)."""
    name, when, oid = owner["name"], period_text(st["month"]), st["owner_id"]
    undo = "" if sign > 0 else "Undone: "
    for key, v in st["by_branch"].items():
        b = None if key == "_none" else key
        moves = ((v["fee"], "owner_funds", "mgmt_fee", "company", "revenue:management", "Management fee"),
                 (v["exp"], "owner_funds", "expense_recovery", "company", "reimbursement", "Repair cost"),
                 (v.get("stay") or 0, "shortstay_owner", "to_statement", "owner_funds", "stay_income", "Short stays"))
        for amount, source, account, target, income, what in moves:
            amount *= sign
            out, into = ("out", "in") if amount > 0 else ("in", "out")
            await post_ledger(source, out, abs(amount), "owner_statement", st["id"], f"{undo}{what} {when} – {name}", user, oid, account, b)
            await post_ledger(target, into, abs(amount), "owner_statement", st["id"], f"{undo}{what} {when} – {name}", user, oid, income, b)


async def pay_out(st, reference, day, user):
    """Records the bank transfer to the owner."""
    r = await db.owner_statements.update_one({"id": st["id"], "payout_status": "pending_manual_transfer"}, {"$set": {
        "payout_status": "paid", "payout_reference": reference, "paid_on": day, "paid_at": now_iso(), "paid_by": user["name"]}})
    if not r.modified_count:
        raise HTTPException(409, "This was paid out already" if st["payout_status"] == "paid" else "There is nothing to pay out for this statement")
    for key, v in (st.get("by_branch") or {"_none": {"net": st["net_payable"]}}).items():
        await post_ledger("owner_funds", "out" if v["net"] > 0 else "in", abs(v["net"]), "owner_statement", st["id"],
                          f"Owner payout {period_text(st['month'])} – {st['owner_name']}, ref {reference}", user, st["owner_id"], "owner_payout",
                          None if key == "_none" else key)
    await db.bookings.update_many({"statement_id": st["id"]}, {"$set": {"payout_status": "paid"}})
    await audit(user, "owner_payout", "owners", st["owner_id"], {"reference": reference, "amount": st["net_payable"]})


async def cancel(st, reason, user):
    """Undoes the latest statement of an owner (before it is paid), so it can be corrected and settled again."""
    if st["payout_status"] == "paid":
        raise HTTPException(422, "This statement was already paid out")
    if st.get("carried_to") or await db.owner_statements.find_one({"owner_id": st["owner_id"], "month": {"$gt": st["month"]}}, {"_id": 0, "id": 1}):
        raise HTTPException(422, "Only the owner's latest statement can be undone")
    if not st.get("lines"):
        raise HTTPException(422, "This statement was made by an earlier version of the app and cannot be undone")
    r = await db.owner_statements.delete_one({"id": st["id"], "payout_status": st["payout_status"]})
    if not r.deleted_count:
        raise HTTPException(409, "Someone else changed this statement. Please try again.")
    await db.bookings.update_many({"statement_id": st["id"]}, {"$set": {"payout_status": "in_next_statement"}})
    for coll, _ in SOURCES.values():
        await db[coll].update_many({"statement_id": st["id"]}, {"$set": {"statement_id": None}})
        await db[coll].update_many({"reversal_statement_id": st["id"]}, {"$set": {"reversal_statement_id": None}})
    if st.get("carried_from"):
        await db.owner_statements.update_one({"id": st["carried_from"]}, {"$set": {"carried_to": None}})
    await _post(st, {"name": st["owner_name"]}, user, sign=-1)
    await db.request_keys.delete_one({"_id": f"statement:{st['owner_id']}:{st['month']}"})
    await audit(user, "owner_statement_undone", "owners", st["owner_id"], {"month": st["month"], "code": st["code"], "reason": reason})


def seen_by(user):
    """Statements that concern the person's branches (or the branch picked in the app)."""
    f = branch_filter(user, "branch_ids")
    return {"$or": [f, {"branch_ids": {"$exists": False}}]} if f else {}


async def owners_waiting(month, user=None):
    """Ids of the owners with money or costs waiting up to the end of a month, in the person's branches."""
    upto, mine = min(month_end(month), today_str()), branch_filter(user) if user else {}
    paid = {**WAITING, "reversed": {"$ne": True}, "date": {"$lte": upto}, **mine}
    repaired = {"charge_to": "owner", "status": {"$in": DONE_WORK}, **WAITING, "actual_cost": {"$gt": 0}, "completed_on": {"$lte": upto}, **mine}
    done, rent, bills, costs, stays, work, homes = await asyncio.gather(
        db.owner_statements.distinct("owner_id", {"month": {"$gte": month}}),
        db.rent_payments.distinct("owner_id", paid),
        db.charge_payments.distinct("owner_id", {**paid, "payee": "owner", "mode": "collect"}),
        db.expenses.distinct("owner_id", {**paid, "paid_from": "owner_funds"}),
        db.bookings.distinct("owner_id", {"settled": True, **WAITING, "owner_payout": {"$ne": 0}, "settled_on": {"$lte": upto}, **mine}),
        db.work_orders.distinct("owner_id", repaired), db.work_orders.distinct("property_id", {**repaired, "owner_id": None}))
    repairs = await db.properties.distinct("owner_id", {"id": {"$in": homes}}) if homes else []
    return list(({*rent, *bills, *costs, *stays, *work, *repairs} - {None}) - set(done))


async def owners_to_settle(month, user=None):
    """Every owner with money or costs waiting up to the end of a month, for closing a month in one go."""
    upto, want = min(month_end(month), today_str()), await owners_waiting(month, user)
    owners, lines, carry = await asyncio.gather(
        db.owners.find({"id": {"$in": want}}, {"_id": 0, "id": 1, "code": 1, "name": 1, "phone": 1}).to_list(20000),
        waiting_by_owner(want, upto),
        db.owner_statements.find({"owner_id": {"$in": want}, "payout_status": "carried_forward", "carried_to": None},
                                 {"_id": 0, "owner_id": 1, "net_payable": 1}).sort("month", 1).to_list(20000))
    brought = {c["owner_id"]: c["net_payable"] for c in carry}
    rows = [{**o, "items": len(lines[o["id"]]), **totals(lines[o["id"]], brought.get(o["id"], 0.0))} for o in owners if lines[o["id"]]]
    return sorted(rows, key=lambda r: -r["net_payable"])


async def months_for(oid):
    """Months an owner can look at: every settled one, and the running month (or the next one to settle)."""
    done = sorted(await db.owner_statements.distinct("month", {"owner_id": oid}), reverse=True)
    now_month = today_str()[:7]
    return done if done and done[0] >= now_month else [now_month, *done]


async def owner_statement_pdf(oid, month):
    owner = await db.owners.find_one({"id": oid}, {"_id": 0}) or {}
    s = await statement_for(oid, month)
    done = s.get("settled") or {}
    rows = [[x["date"], x.get("lease_code") or "", x["text"] + (f" ({x['property']})" if x.get("property") else ""),
             inr(x["amount"] * SOURCES[x["kind"]][1])] for x in s["lines"]]
    meta = [("Owner", owner.get("name", "-")), ("Owner code", owner.get("code", "-")), ("Month", period_text(month))]
    if done:
        meta += [("Statement", done.get("code")), ("Payout", {"paid": "Paid", "carried_forward": "Carried to the next statement",
                                                              "nothing_due": "Nothing due"}.get(done.get("payout_status"), "Being transferred")),
                 ("Transfer reference", done.get("payout_reference") or "-")]
    else:
        meta.append(("Status", "Not final: this month is still open"))
    sums = [("Rent collected", inr(s["rent_collected"])), ("Management fee", inr(-s["management_fee"]))]
    for key, text, sign in (("stay_income", "Short stays (your share)", 1), ("expenses", "Repairs", -1), ("owner_paid", "Costs paid from your money", -1),
                            ("charges_collected", "Bills collected for you (EB, water…)", 1), ("brought_forward", "Brought forward", 1)):
        if s.get(key):
            sums.append((text, inr(s[key] * sign)))
    net = s["net_payable"]
    sums.append(("Net payable to owner" if net >= 0 else "Carried to the next statement", inr(net)))
    return make_pdf(f"Owner Statement {period_text(month)}", await get_settings(), meta, ["Date", "Lease", "Description", "Amount"], rows, sums,
                    "Funds are held on behalf of the owner and are not company revenue.")


async def tag_settled_before():
    """One-time update: marks what the statements settled by earlier versions already covered. Those took rent by the
    month it was *for*, and repairs by the month they were finished; anything else is still waiting for the owner."""
    n = 0
    for st in await db.owner_statements.find({"lines": {"$exists": False}}, {"_id": 0}).to_list(100000):
        with careful("statement", st):
            oid, made, tag = st["owner_id"], st["created_at"], {"$set": {"statement_id": st["id"]}}
            open_ = {"created_at": {"$lte": made}, **WAITING}
            n += (await db.rent_payments.update_many({"owner_id": oid, "period": st["month"], **open_}, tag)).modified_count
            n += (await db.charge_payments.update_many({"owner_id": oid, "payee": "owner", "mode": "collect", "month": st["month"], **open_}, tag)).modified_count
            props = {p["id"]: p for p in await db.properties.find({"owner_id": oid}, {"_id": 0, "id": 1, "title": 1, "branch_id": 1}).to_list(5000)}
            n += (await db.work_orders.update_many({
                "property_id": {"$in": list(props)}, "charge_to": "owner", "status": {"$in": DONE_WORK}, **WAITING,
                "completed_at": {"$gte": f"{st['month']}-01", "$lt": min(f"{add_month(st['month'])}-01", made)}}, tag)).modified_count
            # keep the lines with the statement, the way it is done from now on
            mine, lines = {"statement_id": st["id"]}, []
            for p in await db.rent_payments.find(mine, {"_id": 0}).to_list(5000):
                pct = p.get("mgmt_fee_pct") or 0
                lines.append(_line("rent", p, p["date"], f"Rent {period_text(p['period'])}", p["amount"], props.get(p["property_id"]), fee_on(p["amount"], pct),
                                   fee_pct=pct, period=p["period"], lease_code=p.get("lease_code"), lease_id=p.get("lease_id"), receipt_no=p.get("receipt_no")))
            for p in await db.charge_payments.find(mine, {"_id": 0}).to_list(5000):
                lines.append(_line("bill", p, p["date"], p["label"], p["amount"], props.get(p["property_id"]), lease_code=p.get("lease_code"),
                                   receipt_no=p.get("receipt_no"), charge_id=p.get("charge_id")))
            for w in await db.work_orders.find(mine, {"_id": 0, "history": 0}).to_list(5000):
                lines.append(_line("repair", w, (w.get("completed_on") or w["completed_at"])[:10], f"{w['code']} {w['title']}", w.get("actual_cost") or 0,
                                   props.get(w["property_id"])))
            await db.owner_statements.update_one({"id": st["id"]}, {"$set": {
                "lines": sorted(lines, key=lambda x: x["date"]), "owner_paid": 0.0, "stay_income": 0.0, "brought_forward": 0.0, "carried_from": None, "carried_to": None}})
    return n
