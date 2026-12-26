"""CEO dashboard and its downloads."""
import csv
import io
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse

from app.core.access import REQ_BRANCH, require
from app.core.audit import audit
from app.core.clock import today_ist
from app.core.db import db
from app.core.settings import get_settings
from app.core.text import FOR_EXCEL, MaybeDay
from app.documents.ceo_report import report_pdf_bytes, show_value
from app.services.figures import ceo

router = APIRouter()


def _range(frm, to):
    t = today_ist()
    try:
        b = date.fromisoformat(to) if to else t
        a = date.fromisoformat(frm) if frm else t - timedelta(days=89)
    except ValueError:
        raise HTTPException(422, "Use dates as YYYY-MM-DD")
    if a > b:
        raise HTTPException(422, "The start date is after the end date")
    if (b - a).days > 731:
        raise HTTPException(422, "Choose at most two years")
    return a.isoformat(), b.isoformat()


@router.get("/ceo/dashboard")
async def dashboard(frm: MaybeDay = None, to: MaybeDay = None, branch: Optional[str] = None, city: Optional[str] = None,
                    locality: Optional[str] = None, user=Depends(require("ceo", "r"))):
    frm, to = _range(frm, to)
    return await ceo(user, frm, to, branch or REQ_BRANCH.get(), city, locality)


@router.get("/ceo/report.csv")
async def report_csv(frm: MaybeDay = None, to: MaybeDay = None, branch: Optional[str] = None, city: Optional[str] = None,
                     locality: Optional[str] = None, user=Depends(require("ceo", "e"))):
    frm, to = _range(frm, to)
    d = await ceo(user, frm, to, branch or REQ_BRANCH.get(), city, locality)
    buf = io.StringIO(newline="")
    buf.write(FOR_EXCEL)
    w = csv.writer(buf)
    w.writerow(["Section", "Item", "Value", "Score", "Status", "Target", "Detail"])
    w.writerow(["Overall", "Health score", d["score"], d["score"], d["status"], "", f"Grade {d['grade']}; previous period {d['prev_score']}"])
    for p in d["pillars"]:
        w.writerow(["Pillar", p["label"], "", p["score"], p["status"], f"weight {p['weight']}", ""])
        for m in p["metrics"]:
            w.writerow(["Measure", m["label"], show_value(m), m["score"], m["status"], m["target"], m.get("raw") or ""])
    for k, v in d["kpis"].items():
        if k != "prev" and not isinstance(v, dict):
            w.writerow(["Figure", k, v, "", "", "", ""])
    for r in d.get("league") or []:
        w.writerow(["Branch", r["branch"], r["revenue"], r["score"], r["grade"], "", f"leads {r['new_leads']}, deals {r['deals_won']}"])
    await audit(user, "export", "ceo", "report_csv", {"from": frm, "to": to})
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f"attachment; filename=ceo-report-{frm}-{to}.csv"})


@router.get("/ceo/report.pdf")
async def report_pdf(frm: MaybeDay = None, to: MaybeDay = None, branch: Optional[str] = None, city: Optional[str] = None,
                     locality: Optional[str] = None, user=Depends(require("ceo", "e"))):
    frm, to = _range(frm, to)
    br = branch or REQ_BRANCH.get()
    d = await ceo(user, frm, to, br, city, locality)
    bname = (await db.branches.find_one({"id": br}, {"_id": 0, "name": 1}) or {}).get("name") if br and br != "all" else None
    label = " · ".join(x for x in [f"Branch: {bname}" if bname else "All branches you can see", f"Town: {city}" if city else "",
                                   f"Locality: {locality}" if locality else "", f"Compared with {d['period']['prev_from']} to {d['period']['prev_to']}"] if x)
    await audit(user, "export", "ceo", "report_pdf", {"from": frm, "to": to, "branch": br, "city": city})
    return Response(report_pdf_bytes(d, await get_settings(), label), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=ceo-report-{frm}-{to}.pdf"})
