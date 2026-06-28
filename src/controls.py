"""
AnimeReelBot — Global controls.

Small, side-effecting helpers shared by the web dashboard (app.py) and the
system tray (tray.py): pause/resume every account at once and summarise the
bot's overall status for the tray icon. Each function manages its own DB
session so it can be called from any thread (the tray runs off the main loop).
"""

import logging

from src.database import get_db
from src.models import Account
from src.account_manager import pause_account, resume_account

logger = logging.getLogger("animereelbot.controls")


def pause_all() -> int:
    """Pause every active account and cancel its scheduled jobs. Returns count paused."""
    from src.scheduler import bot_scheduler

    db = get_db()
    try:
        accounts = db.query(Account).filter(Account.status == "active").all()
        for account in accounts:
            pause_account(db, account.id)
            bot_scheduler.remove_account_jobs(account.id)
        logger.info(f"Paused all accounts ({len(accounts)})")
        return len(accounts)
    finally:
        db.close()


def resume_all() -> int:
    """Resume every paused account and kick the scheduler. Returns count resumed."""
    from src.scheduler import bot_scheduler

    db = get_db()
    try:
        accounts = db.query(Account).filter(Account.status == "paused").all()
        ids = [a.id for a in accounts]
        for account in accounts:
            resume_account(db, account.id)
        logger.info(f"Resumed all accounts ({len(ids)})")
    finally:
        db.close()

    # Kick after the session is closed; kick_account opens its own session.
    for account_id in ids:
        bot_scheduler.kick_account(account_id)
    return len(ids)


def get_status() -> str:
    """
    Coarse overall status for the tray icon.

      'active'  — at least one account is active (green)
      'paused'  — accounts exist but all are paused (yellow)
      'idle'    — no accounts configured yet (yellow)
    """
    db = get_db()
    try:
        total = db.query(Account).count()
        if total == 0:
            return "idle"
        active = db.query(Account).filter(Account.status == "active").count()
        return "active" if active > 0 else "paused"
    finally:
        db.close()
