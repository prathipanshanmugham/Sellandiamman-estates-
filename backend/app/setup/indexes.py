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
           "vault_items", "vault_history", "ai_agents", "migrations", "rent_payments", "payments", "deposit_movements", "notifications")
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
    "verifications": ["property_id"], "agreements": [("entity_type", "entity_id"), ("branch_id", "-created_at")],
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


def _keys(spec):
    return [(f.lstrip("-"), DOWN if f.startswith("-") else UP) for f in ((spec,) if isinstance(spec, str) else spec)]


def _name(spec):
    return "_".join(f"{f}_{way}" for f, way in _keys(spec))


def _wanted():
    """{collection: {name: (fields, options)}}: every index the app needs, and no other."""
    out = {}

    def add(coll, spec, **options):
        out.setdefault(coll, {})[_name(spec)] = (_keys(spec), options)
    for c in WITH_ID:
        add(c, "id", unique=True)
    for c, specs in LOOKUPS.items():
        for spec in specs:
            add(c, spec)
    for c, specs in UNIQUE.items():
        for spec in specs:
            add(c, spec, unique=True)
    for c, (field, seconds) in EXPIRE.items():
        add(c, field, expireAfterSeconds=seconds)
    add("properties", "listing_id", sparse=True)
    add("invoices", "deal_id", unique=True, partialFilterExpression={"deal_id": {"$type": "string"}})
    return out


def _like(ix, options):
    return all(ix.get(k, "-") == options.get(k, "-") for k in ("unique", "sparse", "expireAfterSeconds", "partialFilterExpression"))


async def _bring_up_to_date(coll, want):
    """Makes what is missing; an index of an earlier version that is different, or no longer used, goes first."""
    for name, ix in (await db[coll].index_information()).items():
        if name != "_id_" and not (name in want and _like(ix, want[name][1])):
            await db[coll].drop_index(name)
    for name, (keys, options) in want.items():
        try:
            await db[coll].create_index(keys, name=name, **options)
        except OperationFailure as e:  # records that break a rule are reported, and the app still starts
            logger.error("Index %s on %s could not be made: %s", name, coll, e)


async def ensure_indexes():
    want, gate = _wanted(), asyncio.Semaphore(6)

    async def one(coll):
        async with gate:
            await _bring_up_to_date(coll, want[coll])
    await asyncio.gather(*(one(c) for c in want))
