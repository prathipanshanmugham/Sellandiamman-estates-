"""Bringing older data up to date must never keep the site from starting. A record that does not fit is written in the log
and left as it is; it is counted here, /api/health shows it, and it is tried again at the next start."""
from collections import Counter
from contextlib import contextmanager

from app.core.config import logger

LEFT = Counter()  # {what: how many records are still in the old form}


@contextmanager
def careful(what, record):
    try:
        yield
    except Exception:
        LEFT[what] += 1
        logger.exception("Not brought up to date: %s %s", what, record.get("code") or record.get("id"))
