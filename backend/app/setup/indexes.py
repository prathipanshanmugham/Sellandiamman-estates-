"""Database indexes: one for every way the app looks things up."""
import asyncio

from pymongo.errors import OperationFailure

from app.core.config import logger
from app.core.db import db

UP, DOWN = 1, -1
DAY = 86400
# Every record has an id that is unique in its collection.
WITH_ID = ("users", "branches", "locations", "properties", "owners", "customers", "leads", "deals", "site_visits", "agreements", "documents", "leases", "lease_charges",
           "charge_payments", "payment_notices", "owner_statements", "work_orders", "vendors", "tickets", "bookings", "stay_channels", "stay_blocks", "invoices", "expenses",
           "ledger_entries", "approvals", "tasks", "investors", "inv_projects", "investments", "distributions", "posts", "site_content", "site_versions", "campaigns",
           "vault_items", "vault_history", "ai_agents", "migrations")
# {collection: [fields]}: a name, or a tuple of names; "-" in front means newest first.
LOOKUPS = {
    "users": ["owner_id", "customer_id", "investor_id", ("role", "active"), "branch_ids"],
    "sessions": ["user_id"], "login_attempts": ["identifier"], "password_reset_tokens": ["token_hash", "user_id"],
    "locations": [("kind", "city", "name")],
    "properties": [("status", "city", "transaction"), ("branch_id", "-created_at"), "owner_id", "assigned_agent", "assigned_manager", "submission_key"],
    "owners": ["phone", "customer_id", "-created_at"],
    "customers": ["phone", "alt_phone", "email", ("branch_id", "-created_at"), "-created_at", "rm_id", "tags"],
    "leads": ["phone", ("stage", "assigned_to"), ("assigned_to", "stage"), ("branch_id", "-last_enquiry_at"), "-last_enquiry_at", "customer_id", "-created_at", "-closed_at",
              "campaign_id"],
    "lead_activities": [("lead_id", "-created_at"), "-created_at"],
    "deals": [("stage", "assigned_to"), ("branch_id", "-created_at"), "lead_id", "property_id", "customer_id", "buyer_phone", "-closed_at", "-created_at"],
    "site_visits": [("status", "scheduled_at"), ("agent_id", "scheduled_at"), "lead_id", "property_id"],
    "agreements": [("entity_type", "entity_id"), ("branch_id", "-created_at")],
    "documents": [("entity_type", "entity_id", "is_latest"), ("is_latest", "-created_at"), ("is_latest", "expiry_date"), "uploaded_by"],
    "leases": [("status", "end_date"), ("branch_id", "status"), "unpaid_from", "property_id", "owner_id", "customer_id", "manager_id"],
    "rent_payments": [("owner_id", "date"), ("lease_id", "-date"), "statement_id", "batch_id", ("branch_id", "date"), "date"],
    "deposit_movements": ["lease_id"],
    "lease_charges": [("lease_id", "-due_date"), ("status", "due_date"), "owner_id", "customer_id", "branch_id"],
    "charge_payments": [("owner_id", "date"), "lease_id", "charge_id", "statement_id"],
    "payment_notices": [("status", "created_at"), ("lease_id", "status")],
    "owner_statements": [("payout_status", "-month"), "-month"],
    "work_orders": [("status", "due_date"), ("branch_id", "status"), "property_id", "vendor_id", "ticket_id", "completed_on", "statement_id", "-created_at"],
    "tickets": [("branch_id", "status", "-last_message_at"), ("status", "due_at"), "customer_id", "owner_id", "investor_id", "raised_by.user_id", "property_id", "lease_id"],
    "bookings": [("property_id", "check_in"), ("status", "check_in"), ("branch_id", "check_in"), ("channel_id", "channel_uid"), "customer_id", "check_out", "statement_id",
                 ("owner_id", "settled")],
    "booking_nights": ["booking_id"], "stay_channels": ["property_id"], "stay_blocks": [("property_id", "start"), "channel_id"],
    "invoices": [("status", "due_date"), ("branch_id", "-issue_date"), "customer_id", "-issue_date"], "payments": ["invoice_id", "date"], "credit_notes": ["invoice_id"],
    "expenses": [("branch_id", "-date"), "-date", ("owner_id", "date"), "statement_id"],
    "ledger_entries": [("ledger", "-day"), ("branch_id", "-day"), ("ref_type", "ref_id"), "-day", "account"],
    "approvals": [("status", "-created_at"), "entity_id"], "tasks": [("assigned_to", "status", "due_date"), ("status", "due_date"), "related_id", "branch_id"],
    "notifications": [("user_id", "-created_at"), ("user_id", "read")],
    "investments": [("investor_id", "project_id"), "project_id"], "distributions": [("investor_id", "-date"), "project_id", "investment_id", "batch_id"],
    "investors": ["phone", "customer_id"], "posts": ["slug", ("status", "-published_at")], "campaigns": ["code"],
    "audit_logs": [("entity", "-at"), "entity_id", "-at", ("user_id", "-at")],
    "vault_history": [("item_id", "-at")], "ai_agent_calls": [("agent_id", "-at"), "at"],
}
UNIQUE = {
    "users": [("email", "role")], "sessions": ["sid"], "notifications": ["dedupe_key"], "payments": ["idempotency_key"], "rent_payments": ["idempotency_key"],
    "deposit_movements": ["idempotency_key"], "charge_payments": ["idempotency_key"], "payment_notices": ["idempotency_key"], "owner_statements": [("owner_id", "month")],
    "booking_nights": [("property_id", "night")], "tickets": ["code"], "stay_channels": ["export_token"], "ai_agents": ["key_hash"],
}
# Kept for a while, then removed by the database: {collection: (field, seconds)}
EXPIRE = {"sessions": ("expires_at", 0), "password_reset_tokens": ("expires_at", 0), "request_keys": ("at", 400 * DAY), "form_keys": ("at", 2 * DAY)}
# Rules of earlier versions that would now be in the way.
OUTDATED = {"users": ["email_1"]}


def _keys(spec):
    return [(f.lstrip("-"), DOWN if f.startswith("-") else UP) for f in ((spec,) if isinstance(spec, str) else spec)]


async def _make(coll, spec, **options):
    try:
        await db[coll].create_index(_keys(spec), **options)
    except OperationFailure as e:  # an index of the same fields with other settings is already there
        logger.warning("Index %s on %s: %s", spec, coll, e)


async def ensure_indexes():
    for coll, names in OUTDATED.items():
        have = await db[coll].index_information()
        for name in names:
            if have.get(name, {}).get("unique"):  # one address may now open several portals
                await db[coll].drop_index(name)
    jobs = [_make(c, "id", unique=True) for c in WITH_ID]
    jobs += [_make(c, spec, unique=True) for c, specs in UNIQUE.items() for spec in specs]
    jobs += [_make(c, spec) for c, specs in LOOKUPS.items() for spec in specs]
    jobs += [_make(c, field, expireAfterSeconds=seconds) for c, (field, seconds) in EXPIRE.items()]
    jobs += [_make("properties", "listing_id", sparse=True), _make("invoices", "deal_id", unique=True, partialFilterExpression={"deal_id": {"$type": "string"}})]
    for i in range(0, len(jobs), 20):
        await asyncio.gather(*jobs[i:i + 20])
