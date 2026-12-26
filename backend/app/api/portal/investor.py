"""Investor portal."""
from datetime import timedelta
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app.core.access import investor_user
from app.core.audit import audit
from app.core.clock import now, today_ist
from app.core.config import JWT_ALG, JWT_SECRET
from app.core.db import db
from app.domain.returns import fy_start
from app.services.investors import get_investor_or_404, investor_statement_pdf, portfolio, value_series

router = APIRouter()


@router.get("/investor/overview")
async def portal_overview(user=Depends(investor_user)):
    iid = user["investor_id"]
    i = await get_investor_or_404(iid)
    holdings, totals, books = await portfolio(iid)
    updates = []
    for pid, (p, _, _) in books.items():
        for u in p.get("updates") or []:
            updates.append({**u, "project_name": p["name"], "project_id": pid})
    rm = await db.users.find_one({"id": i.get("rm_id")}, {"_id": 0, "name": 1, "phone": 1, "email": 1, "whatsapp": 1}) if i.get("rm_id") else None
    return {"investor": {k: i.get(k) for k in ("code", "name", "kind", "kyc_status")}, "totals": totals,
            "holdings": [{k: v for k, v in h.items() if k not in ("created_by", "reference", "notes")} for h in holdings],
            "series": await value_series(iid), "updates": sorted(updates, key=lambda u: u["at"], reverse=True)[:10],
            "recent_payouts": await db.distributions.find({"investor_id": iid}, {"_id": 0, "created_by": 0}).sort("date", -1).limit(6).to_list(6),
            "rm": rm}


@router.get("/investor/payouts")
async def portal_payouts(user=Depends(investor_user)):
    return await db.distributions.find({"investor_id": user["investor_id"]}, {"_id": 0, "created_by": 0}).sort("date", -1).to_list(5000)


@router.get("/investor/holdings/{mid}")
async def portal_holding(mid: str, user=Depends(investor_user)):
    holdings, _, books = await portfolio(user["investor_id"])
    h = next((x for x in holdings if x["id"] == mid), None)
    if not h:
        raise HTTPException(404, "Holding not found")
    p, _, _ = books[h["project_id"]]
    return {**{k: v for k, v in h.items() if k not in ("created_by",)},
            "project": {k: p.get(k) for k in ("id", "code", "name", "kind", "city", "locality", "description", "status", "start_date",
                                              "horizon_months", "target_irr_pct", "expected_yield_pct", "cover_image", "valuations", "updates")},
            "payouts": await db.distributions.find({"investment_id": mid}, {"_id": 0, "created_by": 0}).sort("date", -1).to_list(2000)}


@router.get("/investor/updates")
async def portal_updates(user=Depends(investor_user)):
    _, _, books = await portfolio(user["investor_id"])
    out = []
    for pid, (p, _, _) in books.items():
        out += [{**u, "project_name": p["name"]} for u in p.get("updates") or []]
    posts = await db.posts.find({"audience": "investors", "status": "published", "deleted": {"$ne": True}},
                                {"_id": 0, "id": 1, "title": 1, "excerpt": 1, "body": 1, "published_at": 1, "cover_image": 1}).to_list(50)
    out += [{"id": x["id"], "title": x["title"], "body": x.get("body"), "at": x.get("published_at"), "project_name": "Company news", "by": "Sellandiamman Estates"} for x in posts]
    return sorted(out, key=lambda u: u.get("at") or "", reverse=True)


@router.get("/investor/statement.pdf")
async def portal_statement(frm: Optional[str] = None, to: Optional[str] = None, user=Depends(investor_user)):
    to = to or today_ist().isoformat()
    frm = frm or fy_start(to)
    await audit(user, "portal_statement_download", "investors", user["investor_id"], {"from": frm, "to": to})
    return Response(await investor_statement_pdf(user["investor_id"], frm, to), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=statement-{frm}-{to}.pdf"})


async def _portal_docs(user):
    iid = user["investor_id"]
    pids = list({i["project_id"] for i in await db.investments.find({"investor_id": iid}, {"_id": 0, "project_id": 1}).to_list(500)})
    return await db.documents.find({"is_latest": True, "share_with_investor": True,
                                    "$or": [{"entity_type": "investor", "entity_id": iid}, {"entity_type": "inv_project", "entity_id": {"$in": pids}}]},
                                   {"_id": 0, "id": 1, "original_name": 1, "doc_type": 1, "entity_type": 1, "created_at": 1}).sort("created_at", -1).to_list(500)


@router.get("/investor/documents")
async def portal_documents(user=Depends(investor_user)):
    return await _portal_docs(user)


@router.post("/investor/documents/{did}/link")
async def portal_doc_link(did: str, user=Depends(investor_user)):
    if did not in {d["id"] for d in await _portal_docs(user)}:
        raise HTTPException(404, "Not found")
    tok = jwt.encode({"doc": did, "uid": user["id"], "typ": "file", "exp": now() + timedelta(minutes=5)}, JWT_SECRET, algorithm=JWT_ALG)
    await audit(user, "document_link", "documents", did, {"portal": "investor"})
    return {"url": f"/api/files/{tok}", "expires_in": 300}
