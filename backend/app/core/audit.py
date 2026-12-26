"""The activity log."""
from app.core.clock import now_iso
from app.core.db import db
from app.core.ids import new_id


async def audit(user, action, entity, entity_id, details=None):
    entry = {"id": new_id(), "user_id": user["id"] if user else None, "user_name": user.get("name") if user else "public",
             "role": user.get("role") if user else None, "action": action, "entity": entity, "entity_id": entity_id,
             "details": details or {}, "at": now_iso()}
    ag = (user or {}).get("_agent")
    if ag:  # done by an AI agent working as this person
        entry["agent_id"], entry["agent_name"] = ag["id"], ag["name"]
        entry["user_name"] = f"{entry['user_name']} (AI agent: {ag['name']})"
    await db.audit_logs.insert_one(entry)
