"""
AnimeReelBot — Scheduler.

Manages the posting lifecycle for all accounts using APScheduler:
  - Immediately clip episodes when added to queue (download → clip)
  - Post clips on a user-set schedule (per-episode start time + interval gaps)
  - Handle catch-up mode for missed posts after sleep/shutdown
  - No hardcoded cooldowns — users control timing per-episode
"""

import logging
import random
import threading
from datetime import datetime, timedelta
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session

from src.config import CATCHUP_GAP_SECONDS
from src.database import get_db
from src.models import Account, Episode, Clip, SchedulerState
from src.engine import process_episode, post_single_clip, _log_activity, _clean_title

logger = logging.getLogger("animereelbot.scheduler")

# Per-account locks to prevent concurrent operations
_account_locks: dict[str, threading.Lock] = {}


def _get_lock(account_id: str) -> threading.Lock:
    if account_id not in _account_locks:
        _account_locks[account_id] = threading.Lock()
    return _account_locks[account_id]


class BotScheduler:
    """
    The automation brain.

    New flow (no hardcoded cooldowns):
    1. Episode added → immediately start clipping (download + clip) in background
    2. When clipping finishes → calculate clip schedule times based on episode's
       scheduled_start_at + account interval gaps
    3. When scheduled_start_at arrives → start posting clips at interval gaps
    4. All clips posted → episode done. Next episode starts at its own scheduled_start_at

    Recovery on startup:
    - Episodes with clipping_status='clipping' → restart clipping
    - Episodes in 'posting' status → resume posting
    - Catch-up mode for missed posts
    """

    def __init__(self):
        self._scheduler = BackgroundScheduler(
            timezone="UTC",
            job_defaults={
                "coalesce": True,          # missed executions collapse into one
                "max_instances": 1,        # prevent concurrent runs of same job
                "misfire_grace_time": None, # always run missed jobs
            },
        )
        self._running = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self):
        """Start the scheduler and recover all accounts."""
        if self._running:
            return

        self._scheduler.start()
        self._running = True
        logger.info("Scheduler started")

        # Recover all active accounts
        db = get_db()
        try:
            accounts = db.query(Account).filter(Account.status == "active").all()
            for account in accounts:
                self._recover_account(db, account)
        finally:
            db.close()

    def stop(self):
        """Gracefully stop the scheduler."""
        if self._running:
            self._scheduler.shutdown(wait=True)
            self._running = False
            logger.info("Scheduler stopped")

    def kick_account(self, account_id: str):
        """
        Kick an account to start processing (called when a new episode is added
        or an account is resumed).
        """
        db = get_db()
        try:
            account = db.query(Account).filter(Account.id == account_id).first()
            if account and account.status == "active":
                self._recover_account(db, account)
        finally:
            db.close()

    def schedule_episode(self, account_id: str, episode_id: int):
        """
        Called when a user sets/updates scheduled_start_at on an episode.
        Recalculates clip times and schedules the posting job.
        """
        db = get_db()
        try:
            account = db.query(Account).filter(Account.id == account_id).first()
            episode = db.query(Episode).filter(Episode.id == episode_id).first()
            if not account or not episode:
                return

            if episode.clipping_status == "ready" and episode.scheduled_start_at:
                self._calculate_clip_schedule(db, account, episode)
                self._schedule_next_post(db, account)
        finally:
            db.close()

    # ------------------------------------------------------------------
    # Account recovery
    # ------------------------------------------------------------------

    def _recover_account(self, db: Session, account: Account):
        """Check an account's state and schedule the right next actions."""
        state = db.query(SchedulerState).filter(
            SchedulerState.account_id == account.id
        ).first()

        if not state:
            state = SchedulerState(account_id=account.id)
            db.add(state)
            db.commit()

        # Clear any stale cooldown state from the old scheduler flow
        if state.status == "cooldown" or state.cooldown_until is not None:
            logger.info(f"[{account.id}] Clearing stale cooldown state from old scheduler flow")
            state.status = "idle"
            state.cooldown_until = None
            db.commit()

        now = datetime.utcnow()

        # --- Resume any episodes that need clipping ---
        self._recover_clipping(db, account)

        # --- Resume any episodes that are mid-posting ---
        self._recover_posting(db, account, state, now)

        # --- Start clipping any pending episodes that haven't been clipped ---
        self._start_pending_clipping(db, account)

        # --- Schedule the next upcoming post ---
        self._schedule_next_post(db, account)

    def _recover_clipping(self, db: Session, account: Account):
        """Restart clipping/download for episodes interrupted mid-clip."""
        interrupted = db.query(Episode).filter(
            Episode.account_id == account.id,
            (Episode.clipping_status == "clipping") | (Episode.status.in_(["downloading", "clipping"])),
        ).all()

        for episode in interrupted:
            logger.info(f"[{account.id}] Recovering interrupted clipping/download: {episode.title}")
            episode.clipping_status = "pending"
            episode.status = "pending"
            # Clear any partial clips from DB
            db.query(Clip).filter(Clip.episode_id == episode.id).delete()
            db.commit()

            # Clean up leftover files on disk
            from src.clipper import cleanup_clips
            cleanup_clips(account.id, episode.id)

            from src.downloader import cleanup_downloads_for_episode
            cleanup_downloads_for_episode(account.id, episode.id)

    def _recover_posting(self, db: Session, account: Account, state: SchedulerState, now: datetime):
        """Resume posting for episodes that were mid-post."""
        posting_episode = db.query(Episode).filter(
            Episode.account_id == account.id,
            Episode.status == "posting",
            Episode.clipping_status == "ready",
        ).first()

        if not posting_episode:
            return

        next_clip = db.query(Clip).filter(
            Clip.episode_id == posting_episode.id,
            Clip.status == "pending",
        ).order_by(Clip.sequence).first()

        if not next_clip:
            # All clips posted — mark done
            posting_episode.status = "done"
            state.status = "idle"
            state.current_episode_id = None
            db.commit()
            return

        # Check if we need catch-up mode
        if next_clip.scheduled_at and next_clip.scheduled_at < now:
            logger.info(f"[{account.id}] Catch-up mode: missed posts for {posting_episode.title}")
            state.status = "catching_up"
            state.current_episode_id = posting_episode.id
            db.commit()
            self._schedule_job(account.id, "post_clip", now + timedelta(seconds=5))
        elif next_clip.scheduled_at:
            # Normal — schedule at the right time
            state.status = "posting"
            state.current_episode_id = posting_episode.id
            state.next_post_at = next_clip.scheduled_at
            db.commit()
            self._schedule_job(account.id, "post_clip", next_clip.scheduled_at)
        else:
            # No schedule yet — wait for user to set scheduled_start_at
            state.status = "idle"
            state.current_episode_id = posting_episode.id
            db.commit()

    def _start_pending_clipping(self, db: Session, account: Account):
        """Start clipping the first pending episode if nothing else is currently clipping/downloading."""
        # 1. Check if any episode for this account is actively downloading or clipping
        active_count = db.query(Episode).filter(
            Episode.account_id == account.id,
            (Episode.status.in_(["downloading", "clipping"])) | (Episode.clipping_status == "clipping")
        ).count()

        if active_count > 0:
            logger.info(f"[{account.id}] An episode is already downloading or clipping, skipping new start")
            return

        # 2. Find the first pending episode that needs clipping (ordered by position)
        next_episode = db.query(Episode).filter(
            Episode.account_id == account.id,
            Episode.status == "pending",
            Episode.clipping_status == "pending",
        ).order_by(Episode.position).first()

        if next_episode:
            self._start_clipping_job(account.id, next_episode.id)

    # ------------------------------------------------------------------
    # Clipping (immediate, on episode add)
    # ------------------------------------------------------------------

    def _start_clipping_job(self, account_id: str, episode_id: int):
        """Schedule a background job to clip an episode immediately."""
        job_id = f"{account_id}_clip_{episode_id}"
        self._scheduler.add_job(
            self._job_clip_episode,
            args=[account_id, episode_id],
            id=job_id,
            replace_existing=True,
            next_run_time=datetime.utcnow() + timedelta(seconds=2),
        )
        logger.info(f"[{account_id}] Scheduled clipping job for episode {episode_id}")

    def _job_clip_episode(self, account_id: str, episode_id: int):
        """Background job: download + clip an episode (does NOT start posting)."""
        lock = _get_lock(account_id)
        if not lock.acquire(blocking=True, timeout=300):
            logger.warning(f"[{account_id}] Could not acquire lock for clipping, skipping")
            return

        try:
            db = get_db()
            try:
                account = db.query(Account).filter(Account.id == account_id).first()
                episode = db.query(Episode).filter(Episode.id == episode_id).first()

                if not account or not episode:
                    return

                if account.status != "active":
                    logger.info(f"[{account_id}] Account not active, skipping clip")
                    return

                if episode.clipping_status not in ("pending",):
                    logger.info(f"[{account_id}] Episode {episode_id} clipping_status={episode.clipping_status}, skipping")
                    return

                # Mark as clipping
                episode.clipping_status = "clipping"
                db.commit()

                success = process_episode(db, account, episode)

                if success:
                    episode.clipping_status = "ready"
                    # Keep status as "pending" until posting actually starts
                    # (process_episode sets it to "posting", we override)
                    episode.status = "pending"
                    db.commit()

                    _log_activity(
                        db, account.id, "clip",
                        f"Clipping complete: {episode.clip_count} clips ready for '{_clean_title(episode.title)}'"
                    )

                    # If scheduled_start_at is already set, calculate clip schedule
                    if episode.scheduled_start_at:
                        self._calculate_clip_schedule(db, account, episode)
                        self._schedule_next_post(db, account)
                else:
                    episode.clipping_status = "failed"
                    db.commit()

                # Trigger the next pending episode to start clipping
                self._start_pending_clipping(db, account)

            finally:
                db.close()
        finally:
            lock.release()

    # ------------------------------------------------------------------
    # Clip schedule calculation
    # ------------------------------------------------------------------

    def _calculate_clip_schedule(self, db: Session, account: Account, episode: Episode):
        """
        Calculate scheduled_at for each clip based on episode's scheduled_start_at
        + account interval gaps. Also sets estimated_end_at on the episode.
        """
        if not episode.scheduled_start_at:
            return

        clips = db.query(Clip).filter(
            Clip.episode_id == episode.id,
            Clip.status == "pending",
        ).order_by(Clip.sequence).all()

        if not clips:
            return

        post_time = episode.scheduled_start_at
        for clip in clips:
            clip.scheduled_at = post_time
            jitter = random.randint(
                -account.interval_minutes * 60 // 10,
                account.interval_minutes * 60 // 10,
            )
            post_time = post_time + timedelta(
                minutes=account.interval_minutes,
                seconds=jitter,
            )

        # The last post_time after the loop is when the last clip is scheduled
        # estimated_end_at = last clip's scheduled_at
        episode.estimated_end_at = clips[-1].scheduled_at
        db.commit()

        logger.info(
            f"[{account.id}] Calculated schedule for '{episode.title}': "
            f"{episode.scheduled_start_at} -> {episode.estimated_end_at} "
            f"({len(clips)} clips)"
        )

    def calculate_estimated_times(self, account_id: str, episode_id: int,
                                   start_time: datetime) -> dict:
        """
        Preview-only: calculate what the schedule would look like without saving.
        Returns dict with clip_times list and estimated_end_at.
        """
        db = get_db()
        try:
            account = db.query(Account).filter(Account.id == account_id).first()
            episode = db.query(Episode).filter(Episode.id == episode_id).first()

            if not account or not episode:
                return {"clip_times": [], "estimated_end_at": None}

            clips = db.query(Clip).filter(
                Clip.episode_id == episode.id,
            ).order_by(Clip.sequence).all()

            if not clips:
                # If not clipped yet, estimate based on typical clip count
                return {"clip_times": [], "estimated_end_at": None, "message": "Episode not clipped yet"}

            clip_times = []
            post_time = start_time
            for clip in clips:
                clip_times.append({
                    "sequence": clip.sequence,
                    "scheduled_at": post_time.isoformat(),
                    "status": clip.status,
                })
                jitter = random.randint(
                    -account.interval_minutes * 60 // 10,
                    account.interval_minutes * 60 // 10,
                )
                post_time = post_time + timedelta(
                    minutes=account.interval_minutes,
                    seconds=jitter,
                )

            return {
                "clip_times": clip_times,
                "estimated_end_at": clip_times[-1]["scheduled_at"] if clip_times else None,
                "total_clips": len(clip_times),
            }
        finally:
            db.close()

    # ------------------------------------------------------------------
    # Episode posting scheduling
    # ------------------------------------------------------------------

    def _schedule_next_post(self, db: Session, account: Account):
        """
        Find the earliest next pending clip across all ready episodes for this account
        and schedule the post_clip job for it.
        """
        now = datetime.utcnow()

        # Find all episodes that are clipped and have a start time
        ready_episodes = db.query(Episode).filter(
            Episode.account_id == account.id,
            Episode.clipping_status == "ready",
            Episode.scheduled_start_at.isnot(None),
            Episode.status.in_(["pending", "posting"]),
        ).all()

        # Make sure their clip schedules are calculated
        for episode in ready_episodes:
            if episode.status == "pending":
                clips_count = db.query(Clip).filter(
                    Clip.episode_id == episode.id,
                    Clip.status == "pending",
                    Clip.scheduled_at.is_(None),
                ).count()
                if clips_count > 0:
                    self._calculate_clip_schedule(db, account, episode)

        # Now find the absolute earliest pending clip with a scheduled time across active episodes
        next_clip = db.query(Clip).join(Episode).filter(
            Clip.account_id == account.id,
            Clip.status == "pending",
            Clip.scheduled_at.isnot(None),
            Episode.status.in_(["pending", "posting"]),
        ).order_by(Clip.scheduled_at).first()

        state = db.query(SchedulerState).filter(
            SchedulerState.account_id == account.id
        ).first()

        if not next_clip:
            # No clips scheduled to post — cancel only the pending post job.
            # Do NOT use remove_account_jobs here: it matches jobs by account-id
            # prefix and would also kill an in-flight clipping job
            # ('{account}_clip_{episode}') that _start_pending_clipping just
            # queued, leaving newly-added episodes stuck in 'pending' forever.
            if state:
                state.next_post_at = None
                db.commit()
            self._remove_job(account.id, "post_clip")
            return

        # Determine when to run the job
        run_time = next_clip.scheduled_at
        if run_time < now:
            # Past — catch up immediately
            run_time = now + timedelta(seconds=5)

        if state:
            state.next_post_at = run_time
            db.commit()

        self._schedule_job(account.id, "post_clip", run_time)

    # ------------------------------------------------------------------
    # Posting job
    # ------------------------------------------------------------------

    def _job_post_clip(self, account_id: str):
        """Background job: post the next pending clip for an account."""
        lock = _get_lock(account_id)
        if not lock.acquire(blocking=False):
            return

        try:
            db = get_db()
            try:
                account = db.query(Account).filter(Account.id == account_id).first()
                if not account or account.status != "active":
                    return

                state = db.query(SchedulerState).filter(
                    SchedulerState.account_id == account_id
                ).first()

                if not state:
                    return

                # Find the current posting episode (or the next scheduled one)
                posting_episode = self._find_posting_episode(db, account, state)
                if not posting_episode:
                    state.status = "idle"
                    state.current_episode_id = None
                    state.next_post_at = None
                    db.commit()
                    return

                # Update state
                state.current_episode_id = posting_episode.id
                posting_episode.status = "posting"

                # Find next pending clip
                next_clip = db.query(Clip).filter(
                    Clip.episode_id == posting_episode.id,
                    Clip.status == "pending",
                ).order_by(Clip.sequence).first()

                if not next_clip:
                    # All clips posted — mark done
                    posting_episode.status = "done"
                    state.status = "idle"
                    state.current_episode_id = None
                    state.next_post_at = None
                    db.commit()

                    _log_activity(
                        db, account.id, "info",
                        f"All clips posted for '{_clean_title(posting_episode.title)}'"
                    )

                    # Check if there's another episode ready to go
                    self._schedule_next_post(db, account)
                    return

                # Post the clip
                if state.status != "catching_up":
                    state.status = "posting"
                db.commit()

                success = post_single_clip(db, account, next_clip)

                state.current_clip_seq = next_clip.sequence
                state.last_post_at = datetime.utcnow()

                # Schedule next clip
                remaining = db.query(Clip).filter(
                    Clip.episode_id == posting_episode.id,
                    Clip.status == "pending",
                ).count()

                if remaining > 0:
                    now = datetime.utcnow()

                    if state.status == "catching_up":
                        # Catch-up mode: 2-minute gaps
                        next_time = now + timedelta(seconds=CATCHUP_GAP_SECONDS)

                        # Check if we've caught up
                        next_pending = db.query(Clip).filter(
                            Clip.episode_id == posting_episode.id,
                            Clip.status == "pending",
                        ).order_by(Clip.sequence).first()

                        if next_pending and next_pending.scheduled_at and next_pending.scheduled_at > now:
                            # Caught up — switch to normal mode
                            state.status = "posting"
                            next_time = next_pending.scheduled_at
                            logger.info(f"[{account_id}] Caught up, resuming normal schedule")
                    else:
                        # Normal mode: use scheduled time or calculate new one
                        next_pending = db.query(Clip).filter(
                            Clip.episode_id == posting_episode.id,
                            Clip.status == "pending",
                        ).order_by(Clip.sequence).first()

                        next_time = (
                            next_pending.scheduled_at
                            if next_pending and next_pending.scheduled_at
                            else self._next_post_time(account, now)
                        )

                    state.next_post_at = next_time
                    db.commit()
                    self._schedule_job(account_id, "post_clip", next_time)
                else:
                    # Last clip posted — episode done
                    posting_episode.status = "done"
                    state.current_episode_id = None
                    state.current_clip_seq = None
                    state.next_post_at = None
                    state.status = "idle"
                    db.commit()

                    _log_activity(
                        db, account.id, "info",
                        f"All clips posted for '{_clean_title(posting_episode.title)}'"
                    )

                    # Check if there's another episode ready to go
                    self._schedule_next_post(db, account)

            finally:
                db.close()
        finally:
            lock.release()

    def _find_posting_episode(self, db: Session, account: Account, state: SchedulerState) -> Optional[Episode]:
        """Find the episode that should be posting right now."""
        # First check if there's a currently active posting episode
        if state.current_episode_id:
            current = db.query(Episode).filter(
                Episode.id == state.current_episode_id,
                Episode.status == "posting",
            ).first()
            if current:
                return current

        # Otherwise, find the episode of the absolute earliest pending clip with a scheduled time
        next_clip = db.query(Clip).join(Episode).filter(
            Clip.account_id == account.id,
            Clip.status == "pending",
            Clip.scheduled_at.isnot(None),
            Episode.status.in_(["pending", "posting"]),
        ).order_by(Clip.scheduled_at).first()

        if next_clip:
            return next_clip.episode

        return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _next_post_time(self, account: Account, from_time: datetime) -> datetime:
        """Calculate the next post time with jitter."""
        jitter = random.randint(-120, 120)  # ±2 minutes
        return from_time + timedelta(
            minutes=account.interval_minutes,
            seconds=jitter,
        )

    def _schedule_job(self, account_id: str, action: str, run_time: datetime):
        """Schedule a job for an account."""
        job_id = f"{account_id}_{action}"

        # Map action to handler
        handlers = {
            "post_clip": self._job_post_clip,
        }

        handler = handlers.get(action)
        if not handler:
            logger.error(f"Unknown action: {action}")
            return

        self._scheduler.add_job(
            handler,
            args=[account_id],
            id=job_id,
            replace_existing=True,
            next_run_time=run_time,
        )

        logger.info(f"[{account_id}] Scheduled '{action}' at {run_time}")

    def _remove_job(self, account_id: str, action: str):
        """Remove a single scheduled job for an account by action name."""
        job_id = f"{account_id}_{action}"
        try:
            self._scheduler.remove_job(job_id)
            logger.info(f"[{account_id}] Removed scheduled job '{job_id}'")
        except Exception:
            pass  # Job didn't exist — nothing to remove

    def remove_account_jobs(self, account_id: str):
        """Remove all scheduled jobs for an account."""
        for job in self._scheduler.get_jobs():
            if job.id.startswith(account_id):
                try:
                    self._scheduler.remove_job(job.id)
                    logger.info(f"[{account_id}] Removed scheduled job '{job.id}'")
                except Exception:
                    pass


# ═══════════════════════════════════════════════════════════════════════════
# Module-level singleton
# ═══════════════════════════════════════════════════════════════════════════

bot_scheduler = BotScheduler()
