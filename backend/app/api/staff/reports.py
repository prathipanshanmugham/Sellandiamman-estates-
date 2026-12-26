"""Reports as CSV files, filtered in the database and sent as they are read."""
import csv
import io

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.core.access import branch_filter, can, scope, staff_user
from app.core.audit import audit
from app.core.clock import days_between, ist_day, moments_between
from app.core.db import db
from app.core.text import FOR_EXCEL, MaybeDay, csv_cell

router = APIRouter()
# name: (collection, area, field the dates apply to, columns). Moments are stored in UTC and shown as days in India.
REPORTS = {
    "leads": ("leads", "leads", "created_at", ["code", "name", "phone", "source", "interest", "stage", "lost_reason", "created_at", "closed_at"]),
    "deals": ("deals", "deals", "closed_at", ["code", "title", "deal_type", "stage", "agreed_value", "expected_commission", "final_commission",
                                              "company_net_commission", "closed_at"]),
    "invoices": ("invoices", "finance", "issue_date", ["number", "type", "customer_name", "issue_date", "due_date", "subtotal", "tax", "total", "paid",
                                                       "credited", "status"]),
    "ledger": ("ledger_entries", "finance", "day", ["code", "day", "ledger", "direction", "amount", "account", "description", "reversed", "reversal_of"]),
    "rent": ("rent_payments", "leases", "date", ["receipt_no", "date", "lease_code", "tenant_name", "period", "amount", "method", "reference", "reversed"]),
    "leases": ("leases", "leases", "start_date", ["code", "property_title", "tenant_name", "start_date", "end_date", "rent", "mgmt_fee_pct", "deposit_held",
                                                  "status", "unpaid_from"]),
    "bookings": ("bookings", "shortstay", "check_in", ["code", "property_title", "platform", "check_in", "check_out", "nights", "gross", "platform_fee",
                                                       "management_fee", "owner_payout", "status", "settled"]),
    "work_orders": ("work_orders", "maintenance", "created_at", ["code", "property_title", "title", "vendor_name", "priority", "status", "quote_amount",
                                                                 "actual_cost", "charge_to", "created_at", "completed_on"]),
    "properties": ("properties", "properties", "created_at", ["code", "listing_id", "title", "category", "transaction", "city", "locality", "status",
                                                              "authorization", "created_at"]),
    "owner_statements": ("owner_statements", "finance", "month", ["code", "owner_name", "month", "rent_collected", "management_fee", "expenses",
                                                                  "charges_collected", "stay_income", "owner_paid", "brought_forward", "net_payable", "payout_status",
                                                                  "payout_reference", "paid_on"]),
    "site_visits": ("site_visits", "leads", "scheduled_at", ["lead_name", "property_code", "property_title", "scheduled_at", "status", "feedback", "source",
                                                             "created_at"]),
    "expenses": ("expenses", "finance", "date", ["code", "date", "category", "description", "vendor", "amount", "gst_amount", "paid_from", "reversed"]),
    "customers": ("customers", "customers", "created_at", ["code", "name", "phone", "email", "types", "city", "locality", "tags", "source", "created_at"]),
    "agreements": ("agreements", "agreements", "created_at", ["code", "title", "template", "status", "party_names", "stamp_value", "estamp_no",
                                                              "created_by_name", "created_at"]),
    "investments": ("investments", "investors", "date", ["code", "investor_name", "project_name", "amount", "date", "method", "reference", "status",
                                                         "exit_date", "exit_amount"]),
    "investor_payouts": ("distributions", "investors", "date", ["code", "date", "investor_name", "project_name", "kind", "period", "gross", "tds", "net", "reference"]),
}
MOMENTS = ("created_at", "closed_at")
WITHOUT_BRANCH = ("owner_statements", "investments", "distributions")
SOFT_DELETED = ("leads", "deals", "properties", "customers", "agreements")


def may_download(user, name):
    _, module, _, _ = REPORTS[name]
    return can(user, module, "r") and (can(user, module, "e") or can(user, "reports", "e"))


@router.get("/reports")
async def list_reports(user=Depends(staff_user)):
    """The reports this person may download."""
    return [{"name": k, "columns": v[3], "date_field": v[2]} for k, v in REPORTS.items() if may_download(user, k)]


def _filter(user, name, frm, to):
    coll, module, field, _ = REPORTS[name]
    f = {"deleted": {"$ne": True}} if coll in SOFT_DELETED else {"reversed": {"$ne": True}} if coll in ("investments", "distributions") else {}
    if coll not in WITHOUT_BRANCH:
        f.update(scope(user, module) if coll in (module, "leads", "customers", "deals", "leases", "properties") else branch_filter(user))
    if frm or to:
        if field in MOMENTS:
            f[field] = moments_between(frm, to)
        elif field == "month":
            f[field] = days_between(frm and frm[:7], to and to[:7])
        elif field == "scheduled_at":
            f[field] = days_between(frm, to and f"{to}T23:59")
        else:
            f[field] = days_between(frm, to)
    return f


@router.get("/reports/{name}.csv")
async def report_csv(name: str, frm: MaybeDay = None, to: MaybeDay = None, user=Depends(staff_user)):
    if name not in REPORTS:
        raise HTTPException(404, "Report not found")
    if not may_download(user, name):
        await audit(user, "permission_denied", "reports", name)
        raise HTTPException(403, "Your role may not export this report")
    coll, _, field, cols = REPORTS[name]
    f = _filter(user, name, frm, to)
    await audit(user, "export", "reports", name, {"rows": await db[coll].count_documents(f), "from": frm, "to": to})

    async def lines():
        buf = io.StringIO(newline="")
        buf.write(FOR_EXCEL)
        w = csv.writer(buf)
        w.writerow(cols)
        async for r in db[coll].find(f, {"_id": 0, **dict.fromkeys(cols, 1)}).sort(field, -1):
            w.writerow([csv_cell(ist_day(r.get(c)) if c in MOMENTS else r.get(c)) for c in cols])
            if buf.tell() > 32_000:
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate()
        yield buf.getvalue()

    return StreamingResponse(lines(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f"attachment; filename={name}.csv"})
