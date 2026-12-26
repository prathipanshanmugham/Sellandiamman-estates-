"""Deals: offers, commission, closing."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.access import can, get_scoped, is_scoped, require, scope
from app.core.audit import audit
from app.core.clock import ist_day, now_iso
from app.core.db import db
from app.core.ids import new_id
from app.core.notify import notify
from app.core.paging import Page, find_page, paging
from app.core.settings import get_settings
from app.core.text import DATE, given, normalize_phone, search
from app.documents.pdf import inr, make_pdf
from app.domain.commission import calc_commission
from app.domain.money import r2, rupees
from app.services import deals as D
from app.services.approvals import ask_approval
from app.services.invoices import create_invoice_doc
from app.services.leads import add_activity
from app.services.people import check_assignee

router = APIRouter()
TYPE = r"^(sale|rent|lease)$"


class DealIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    deal_type: str = Field(pattern=TYPE)
    property_id: str
    lead_id: Optional[str] = None
    buyer_name: str = Field(min_length=2, max_length=120)
    buyer_phone: Optional[str] = None
    seller_name: Optional[str] = Field(None, max_length=120)
    expected_close: Optional[str] = Field(None, pattern=DATE)
    assigned_to: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=3000)


class CheckIn(BaseModel):
    item: str = Field(min_length=1, max_length=200)
    done: bool = False


class DealPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=3, max_length=200)
    buyer_name: Optional[str] = Field(None, min_length=2, max_length=120)
    buyer_phone: Optional[str] = None
    seller_name: Optional[str] = Field(None, max_length=120)
    expected_close: Optional[str] = Field(None, pattern=DATE)
    notes: Optional[str] = Field(None, max_length=3000)
    checklist: Optional[List[CheckIn]] = Field(None, max_length=40)
    stage: Optional[str] = Field(None, pattern=r"^(negotiation|agreement|closing|disputed)$")
    assigned_to: Optional[str] = None


class OfferIn(BaseModel):
    amount: float = Field(gt=0)
    party: str = Field(min_length=2, max_length=120)
    terms: Optional[str] = Field(None, max_length=1000)


class OfferStatus(BaseModel):
    status: str = Field(pattern=r"^(accepted|rejected|countered)$")


class SplitIn(BaseModel):
    party: str = Field(min_length=2, max_length=120)
    kind: str = Field("co_broker", pattern=r"^(co_broker|referral|agent)$")
    percent: float = Field(ge=0, le=100)


class CommissionIn(BaseModel):
    type: str = Field(pattern=r"^(percent|fixed|months_rent)$")
    value: float = Field(ge=0)
    payer: str = Field(min_length=2, max_length=120)
    agreement_signed: bool = False
    splits: List[SplitIn] = []
    reason: Optional[str] = Field(None, max_length=500)


class PreviewIn(BaseModel):
    base_value: float = Field(0, ge=0)
    rule: dict = {}
    splits: List[dict] = []


class CancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    status: str = Field("cancelled", pattern=r"^(cancelled|disputed)$")


class PayShareIn(BaseModel):
    reference: str = Field(min_length=3, max_length=80)
    date: Optional[str] = Field(None, pattern=DATE)


async def _deal(did, user):
    return await get_scoped("deals", "deals", user, did)


def _open(d):
    if d["stage"] in ("won", "cancelled"):
        raise HTTPException(422, "Closed deals cannot be changed")
    return d


@router.get("/deals")
async def list_deals(stage: Optional[str] = None, q: Optional[str] = None, property_id: Optional[str] = None, lead_id: Optional[str] = None,
                     page: Page = Depends(paging), user=Depends(require("deals", "r"))):
    """stage: open, or one exact stage."""
    base = {"deleted": {"$ne": True}, **scope(user, "deals")}
    f = dict(base)
    if stage:
        f["stage"] = {"$in": list(D.OPEN)} if stage == "open" else stage
    f.update(given(property_id=property_id, lead_id=lead_id))
    f = search(f, q, "title", "code", "buyer_name", "buyer_phone", "property_title")
    out = await find_page("deals", f, page, {"history": 0, "offers": 0, "checklist": 0})
    rows = await db.deals.aggregate([{"$match": base}, {"$group": {"_id": "$stage", "n": {"$sum": 1}, "value": {"$sum": {"$ifNull": ["$agreed_value", 0]}},
                                                                   "commission": {"$sum": {"$ifNull": ["$expected_commission", 0]}}}}]).to_list(20)
    return {**out, "stages": {r["_id"]: {"n": r["n"], "value": r2(r["value"]), "commission": r2(r["commission"])} for r in rows}}


@router.post("/deals")
async def create_deal(body: DealIn, user=Depends(require("deals", "w"))):
    data = body.model_dump()
    lead = await get_scoped("leads", "leads", user, body.lead_id) if body.lead_id else None
    if is_scoped(user, "deals"):
        data["assigned_to"] = user["id"]
    else:
        await check_assignee(data.get("assigned_to"), "deals", "deals")
    return await D.create_deal(data, user, lead)


@router.post("/deals/commission-preview")
async def preview(body: PreviewIn, user=Depends(require("deals", "r"))):
    try:
        return calc_commission(body.base_value, body.rule, body.splits)
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))


@router.get("/deals/{did}")
async def get_deal(did: str, user=Depends(require("deals", "r"))):
    d = await _deal(did, user)
    d["invoice"] = await db.invoices.find_one({"deal_id": did}, {"_id": 0})
    d["approvals"] = await db.approvals.find({"entity_id": did}, {"_id": 0}).sort("created_at", -1).to_list(50)
    d["lease"] = await db.leases.find_one({"deal_id": did}, {"_id": 0, "id": 1, "code": 1, "status": 1})
    d["property"] = await db.properties.find_one({"id": d["property_id"]}, {"_id": 0, "id": 1, "code": 1, "title": 1, "status": 1, "price": 1,
                                                                           "price_unit": 1, "transaction": 1, "locality": 1, "city": 1})
    return d


@router.patch("/deals/{did}")
async def update_deal(did: str, body: DealPatch, user=Depends(require("deals", "w"))):
    d = _open(await _deal(did, user))
    clear = ("seller_name", "expected_close", "notes", "buyer_phone")
    upd = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k in clear}
    if body.checklist is not None:
        upd["checklist"] = [c.model_dump() for c in body.checklist]
    if is_scoped(user, "deals"):
        upd.pop("assigned_to", None)
    elif upd.get("assigned_to") and upd["assigned_to"] != d.get("assigned_to"):
        await check_assignee(upd["assigned_to"], "deals", "deals")
    if upd.get("buyer_phone"):
        upd["buyer_phone"] = normalize_phone(upd["buyer_phone"])
    if upd.get("stage") in ("agreement", "closing") and not d.get("agreed_value"):
        raise HTTPException(422, "Accept an offer first: it sets the agreed value")
    if not upd:
        return d
    said = {"closing": "Paperwork and registration under way", "agreement": "Agreement being prepared"}.get(upd.get("stage"))
    text = f"Moved to {upd['stage']}" if "stage" in upd else f"Changed: {', '.join(k.replace('_', ' ') for k in upd)}"
    await db.deals.update_one({"id": did}, {"$set": {**upd, "updated_at": now_iso()}, "$push": {"history": D.event(user, text, said)}})
    if upd.get("stage") == "negotiation" and d["stage"] in ("agreement", "closing"):
        await D.release_listing(d)
    if upd.get("assigned_to") and upd["assigned_to"] != d.get("assigned_to"):
        await notify([upd["assigned_to"]], f"A deal for you: {d['code']}", d["title"], f"/erp/deals/{did}", dedupe=f"deal:{did}:{upd['assigned_to']}")
    return {**d, **upd}


@router.post("/deals/{did}/offers")
async def add_offer(did: str, body: OfferIn, user=Depends(require("deals", "w"))):
    d = _open(await _deal(did, user))
    o = {"id": new_id(), **body.model_dump(), "amount": r2(body.amount), "status": "pending", "by": user["name"], "at": now_iso()}
    await db.deals.update_one({"id": did}, {"$push": {"offers": o, "history": D.event(user, f"Offer {rupees(o['amount'])} by {body.party}")}})
    if d.get("lead_id"):
        await add_activity(d["lead_id"], "offer", f"Offer of {rupees(o['amount'])} recorded on {d['code']}", user)
    return o


@router.patch("/deals/{did}/offers/{oid}")
async def offer_status(did: str, oid: str, body: OfferStatus, user=Depends(require("deals", "w"))):
    d = _open(await _deal(did, user))
    offer = next((o for o in d["offers"] if o["id"] == oid), None)
    if not offer:
        raise HTTPException(404, "Offer not found")
    if body.status == "accepted":
        await D.accept_offer(d, offer, user)
        return {"ok": True}
    if offer["status"] == "accepted":
        raise HTTPException(422, "This offer is accepted. Accept another one, or put the deal back to negotiation first.")
    await db.deals.update_one({"id": did, "offers.id": oid}, {
        "$set": {"offers.$.status": body.status}, "$push": {"history": D.event(user, f"Offer of {rupees(offer['amount'])} by {offer['party']} {body.status}")}})
    return {"ok": True}


@router.post("/deals/{did}/commission")
async def set_commission(did: str, body: CommissionIn, user=Depends(require("deals", "w"))):
    d = await _deal(did, user)
    if d["stage"] in ("won", "cancelled"):
        raise HTTPException(422, "The deal is closed, so its commission can no longer change")
    if not d.get("agreed_value"):
        raise HTTPException(422, "Accept an offer to set the agreed value first")
    payload = body.model_dump()
    try:
        calc = calc_commission(d["agreed_value"], {"type": body.type, "value": body.value}, payload["splits"])
    except ValueError as e:
        raise HTTPException(422, str(e))
    needs = d.get("commission") and ((await get_settings()).get("approvals") or {}).get("commission_change", True)
    if needs and not can(user, "deals", "a"):
        return await ask_approval("commission_change", "deal", did, f"Deal {d['code']}: change the commission to {rupees(calc['gross'])}", payload, user, body.reason)
    return {"approval_required": False, "commission": await D.apply_commission(d, payload, user)}


@router.post("/deals/{did}/splits/{index}/pay")
async def pay_split(did: str, index: int, body: PayShareIn, user=Depends(require("finance", "w"))):
    await D.pay_split(await _deal(did, user), index, body.reference.strip(), body.date, user)
    return {"ok": True}


@router.post("/deals/{did}/close")
async def close_deal(did: str, user=Depends(require("deals", "w"))):
    return {"ok": True, "final_commission": await D.close_deal(await _deal(did, user), user)}


@router.post("/deals/{did}/cancel")
async def cancel_deal(did: str, body: CancelIn, user=Depends(require("deals", "w"))):
    await D.call_off(await _deal(did, user), body.status, body.reason, user)
    return {"ok": True}


@router.post("/deals/{did}/invoice")
async def deal_invoice(did: str, user=Depends(require("deals", "r"))):
    if not (can(user, "deals", "w") or can(user, "finance", "w")):
        raise HTTPException(403, "You do not have permission for this action")
    d = await _deal(did, user)
    if d["stage"] != "won":
        raise HTTPException(422, "Only closed deals can be invoiced")
    c = d["commission"]
    return await create_invoice_doc({"type": "brokerage", "customer_name": c["payer"], "deal_id": did, "branch_id": d.get("branch_id"),
                                     "customer_id": d.get("customer_id") if c["payer"] == d["buyer_name"] else None,
                                     "lines": [{"description": f"Brokerage commission – {d['property_title']} ({d['code']})", "qty": 1, "rate": c["gross"]}]}, user)


@router.get("/deals/{did}/summary.pdf")
async def deal_pdf(did: str, user=Depends(require("deals", "r"))):
    d = await _deal(did, user)
    c = d.get("commission") or {}
    rule = c.get("rule") or {}
    how = {"percent": f"{rule.get('value', 0):g}% of the agreed value", "fixed": "Fixed amount", "months_rent": f"{rule.get('value', 0):g} month(s) rent"}
    pdf = make_pdf(f"Deal Summary {d['code']}", await get_settings(),
                   [("Deal", d["title"]), ("Type", d["deal_type"]), ("Stage", d["stage"]), ("Commission payer", c.get("payer", "-")),
                    ("Commission", how.get(rule.get("type"), "-"))],
                   ["Date", "Party", "Offer", "Status"], [[ist_day(o["at"]), o["party"], inr(o["amount"]), o["status"]] for o in d.get("offers", [])],
                   [("Agreed value", inr(d.get("agreed_value"))), ("Gross commission", inr(c.get("gross"))),
                    ("Shares payable", inr(c.get("splits_total"))), ("Company net commission", inr(c.get("company_net")))],
                   "Property value is shown for reference only; company revenue is the commission.")
    await audit(user, "deal_summary", "deals", did)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f"inline; filename={d['code']}.pdf"})
