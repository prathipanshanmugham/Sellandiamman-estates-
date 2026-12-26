"""Reports as CSV files."""
import csv
import io
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.core.access import branch_filter, can, scope, staff_user
from app.core.audit import audit
from app.core.db import db

router = APIRouter()
REPORTS = {
    "leads": ("leads", "leads", ["code", "name", "phone", "source", "interest", "stage", "lost_reason", "created_at"]),
    "deals": ("deals", "deals", ["code", "title", "deal_type", "stage", "agreed_value", "expected_commission",
                                 "final_commission", "closed_at"]),
    "invoices": ("invoices", "finance", ["number", "type", "customer_name", "issue_date", "due_date", "total", "paid",
                                         "credited", "status"]),
    "ledger": ("ledger_entries", "finance", ["code", "ledger", "direction", "amount", "account", "description",
                                             "posted_at", "reversed", "reversal_of"]),
    "leases": ("leases", "leases", ["code", "property_title", "tenant_name", "start_date", "end_date", "rent",
                                    "mgmt_fee_pct", "deposit_held", "status"]),
    "bookings": ("bookings", "shortstay", ["code", "property_title", "check_in", "check_out", "nights", "gross",
                                           "platform_fee", "management_fee", "owner_payout", "status", "settled"]),
    "work_orders": ("work_orders", "maintenance", ["code", "property_title", "title", "priority", "status",
                                                   "quote_amount", "actual_cost", "charge_to", "created_at"]),
    "properties": ("properties", "properties", ["code", "listing_id", "title", "category", "transaction", "city",
                                                "locality", "status", "authorization", "created_at"]),
    "owner_statements": ("owner_statements", "finance", ["code", "owner_name", "month", "rent_collected",
                                                         "management_fee", "expenses", "net_payable", "payout_status"]),
    "site_visits": ("site_visits", "leads", ["lead_name", "property_code", "property_title", "scheduled_at", "status",
                                             "feedback", "source", "created_at"]),
    "expenses": ("expenses", "finance", ["code", "date", "category", "description", "vendor", "amount", "gst_amount",
                                         "paid_from", "created_at"]),
    "customers": ("customers", "customers", ["code", "name", "phone", "email", "types", "city", "locality", "tags", "source",
                                             "created_at"]),
    "agreements": ("agreements", "agreements", ["code", "title", "template", "status", "party_names", "stamp_value", "estamp_no",
                                                "created_by_name", "created_at"]),
    "investments": ("investments", "investors", ["code", "investor_name", "project_name", "amount", "date", "method", "reference",
                                                 "status", "exit_date", "exit_amount"]),
}
DATE_COL = {"deals": "closed_at", "invoices": "issue_date", "ledger": "posted_at", "leases": "start_date", "bookings": "check_in",
            "owner_statements": "month", "site_visits": "scheduled_at", "expenses": "date", "investments": "date"}
BRANCH_COLLS = ("leads", "deals", "properties", "leases", "bookings", "work_orders", "invoices", "ledger_entries",
                "site_visits", "expenses", "customers", "agreements")


def _cell(v):
    if isinstance(v, dict):
        return v.get("expiry") or v.get("name") or ""
    if isinstance(v, list):
        return "; ".join(str(x.get("name") if isinstance(x, dict) else x) for x in v)
    v = "" if v is None else v
    # stop spreadsheet apps from running text that starts like a formula
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v


@router.get("/reports/{name}.csv")
async def report_csv(name: str, frm: Optional[str] = None, to: Optional[str] = None, user=Depends(staff_user)):
    if name not in REPORTS:
        raise HTTPException(404, "Unknown report")
    coll, module, cols = REPORTS[name]
    if not (can(user, module, "r") and (can(user, module, "e") or can(user, "reports", "e"))):
        await audit(user, "permission_denied", "reports", name)
        raise HTTPException(403, "You do not have permission to export this report")
    f = {"deleted": {"$ne": True}} if coll in ("leads", "deals", "properties") else {}
    if module in ("leads", "deals", "properties", "leases", "customers"):
        f.update(scope(user, module))
    if coll in BRANCH_COLLS:
        f.update(branch_filter(user))
    if coll in ("customers", "investments"):
        f["deleted"] = {"$ne": True}
    rows = await db[coll].find(f, {"_id": 0}).to_list(20000)
    if frm or to:
        dc = DATE_COL.get(name, "created_at")
        rows = [r for r in rows if (frm or "") <= str(r.get(dc) or r.get("created_at") or "")[:10] <= (to or "9999")]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow([_cell(r.get(c)) for c in cols])
    await audit(user, "export", "reports", name, {"rows": len(rows)})
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={name}.csv"})
