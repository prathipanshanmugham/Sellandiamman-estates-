"""Documents staff shared with a customer. One rule for each portal; KYC papers are never shown in any of them."""
from app.core.db import db
from app.services.buyers import buyer_records

FIELDS = {"_id": 0, "id": 1, "original_name": 1, "doc_type": 1, "entity_type": 1, "entity_id": 1, "expiry_date": 1, "created_at": 1,
          "version": 1, "content_type": 1, "size": 1}


async def _about(user):
    """The records whose shared documents this customer may open: [(type, ids)]."""
    role = user["role"]
    if role == "owner":
        oid = user["owner_id"]
        return [("owner", [oid]), ("property", await db.properties.distinct("id", {"owner_id": oid, "deleted": {"$ne": True}}))]
    if role == "tenant":
        cid = user["customer_id"]
        return [("customer", [cid]), ("lease", await db.leases.distinct("id", {"customer_id": cid}))]
    if role == "buyer":
        _, leads, deals = await buyer_records(user["customer_id"])
        return [("customer", [user["customer_id"]]), ("lead", [x["id"] for x in leads]), ("deal", [d["id"] for d in deals])]
    if role == "investor":
        iid = user["investor_id"]
        return [("investor", [iid]), ("inv_project", await db.investments.distinct("project_id", {"investor_id": iid}))]
    return []


async def my_documents(user):
    about = [{"entity_type": t, "entity_id": {"$in": ids}} for t, ids in await _about(user) if ids]
    if not about:
        return []
    f = {"is_latest": True, f"share_with_{user['role']}": True, "doc_type": {"$ne": "kyc"}, "$or": about}
    return await db.documents.find(f, FIELDS).sort("created_at", -1).to_list(500)
