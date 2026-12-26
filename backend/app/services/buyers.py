"""What a buyer or client has with us: their enquiries and deals."""
from app.core.db import db


async def buyer_records(customer_id):
    """The customer, their enquiries, and the deals made for them (from an enquiry, or in their name or mobile number)."""
    c = await db.customers.find_one({"id": customer_id}, {"_id": 0, "id": 1, "code": 1, "name": 1, "phone": 1, "email": 1}) or {}
    leads = await db.leads.find({"customer_id": customer_id, "deleted": {"$ne": True}},
                                {"_id": 0, "id": 1, "code": 1, "interest": 1, "stage": 1, "budget_min": 1, "budget_max": 1,
                                 "preferred_locations": 1, "requirements": 1, "assigned_to": 1, "branch_id": 1, "created_at": 1}).sort("created_at", -1).to_list(50)
    who = [{"customer_id": customer_id}, {"lead_id": {"$in": [x["id"] for x in leads]}}]
    if c.get("phone"):
        who.append({"buyer_phone": c["phone"]})
    deals = await db.deals.find({"$or": who, "deleted": {"$ne": True}}, {"_id": 0}).sort("created_at", -1).to_list(50)
    return c, leads, deals
