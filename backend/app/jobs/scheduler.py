"""Runs the background jobs inside the web process: reminders every hour, calendars and scheduled posts every
fifteen minutes. A failure is logged and the next run goes ahead as usual."""
import asyncio

from app.core.config import logger
from app.jobs.reminders import run_automations, run_frequent
from app.services.vault import rotation_reminders


async def _hourly():
    await run_automations()
    await rotation_reminders()


async def _loop(name, job, every, first):
    await asyncio.sleep(first)
    while True:
        try:
            await job()
        except Exception:
            logger.exception("%s failed", name)
        await asyncio.sleep(every)


def start():
    return [asyncio.create_task(_loop("Reminders", _hourly, 3600, 120)),
            asyncio.create_task(_loop("Calendar sync and scheduled posts", run_frequent, 900, 45))]
