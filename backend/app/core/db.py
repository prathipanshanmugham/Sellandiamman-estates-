"""The MongoDB connection."""
from app.core.config import DB_NAME, MONGO_URL

IN_MEMORY = MONGO_URL.startswith("mongomock://")
if IN_MEMORY:
    # In-memory database for automated tests and for building the preview (requirements-dev.txt). Never in production.
    from mongomock_motor import AsyncMongoMockClient
    client = AsyncMongoMockClient(tz_aware=True)
else:
    from motor.motor_asyncio import AsyncIOMotorClient
    client = AsyncIOMotorClient(MONGO_URL, tz_aware=True, maxPoolSize=50, serverSelectionTimeoutMS=8000)

db = client[DB_NAME]
