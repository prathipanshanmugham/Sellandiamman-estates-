"""Server settings, read once from the environment (and backend/.env during development)."""
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]  # the backend folder
load_dotenv(ROOT / ".env")

logger = logging.getLogger("sellandiamman")

MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
JWT_SECRET = os.environ["JWT_SECRET"]
if len(JWT_SECRET) < 32:
    logger.warning("JWT_SECRET is shorter than 32 characters; use a long random value")
JWT_ALG = "HS256"
BCRYPT_ROUNDS = int(os.environ.get("BCRYPT_ROUNDS", "12"))
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "true").lower() != "false"
SITE_URL = os.environ.get("SITE_URL", "").rstrip("/")
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR") or (ROOT / "uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# How long a sign-in lasts without use, and at most, in hours. Customers stay signed in on their own phone; staff
# are asked again after half a day without use, and at least once a week.
STAFF_IDLE_HOURS, STAFF_MAX_HOURS = 12, 24 * 7
PORTAL_IDLE_HOURS, PORTAL_MAX_HOURS = 24 * 30, 24 * 90
