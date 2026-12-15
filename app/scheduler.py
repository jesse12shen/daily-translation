"""Daily sentence job, run by APScheduler inside the app at 00:05 UTC."""
import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlmodel import Session

from .config import get_settings
from .db import engine
from .game import run_daily_job
from .llm import get_llm

log = logging.getLogger(__name__)


def _job() -> None:
    settings = get_settings()
    with Session(engine) as session:
        n = run_daily_job(session, get_llm(settings), settings)
    log.info("Daily job done: %s sentences ready", n)


def start_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(_job, CronTrigger(hour=0, minute=5, timezone="UTC"), id="daily_sentences", replace_existing=True)
    scheduler.start()
    return scheduler
