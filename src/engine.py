"""
AnimeReelBot — Pipeline engine.

Orchestrates the full episode processing pipeline:
  download → clip → create DB records → post → cleanup

Called by the scheduler for each account's work units.
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from src.clipper import generate_clips, generate_thumbnail, cleanup_single_clip, cleanup_clips, ClipperError
from src.captioner import generate_caption
from src.downloader import download_episode, cleanup_download, cleanup_downloads_for_episode, DownloadError
from src.poster import InstagramPoster
from src.account_manager import get_account_password
from src.models import Account, Episode, Clip, ActivityLog
from src.config import (
    REEL_LINKING_ENABLED, REEL_LINK_LABEL_SAME_EPISODE, REEL_LINK_LABEL_NEXT_EPISODE,
)

logger = logging.getLogger("animereelbot.engine")


def _clean_title(title: str, max_length: int = 60) -> str:
    """Helper to get a clean, single-line truncated title for logs."""
    if not title:
        return "Untitled"
    first_line = title.split('\n')[0].strip()
    first_line = " ".join(first_line.split())
    if len(first_line) > max_length:
        return first_line[:max_length-3] + "..."
    return first_line


# ═══════════════════════════════════════════════════════════════════════════
# Episode processing (download + clip)
# ═══════════════════════════════════════════════════════════════════════════

def process_episode(db: Session, account: Account, episode: Episode) -> bool:
    """
    Download and clip an episode, creating Clip records in the database.

    Returns True if successful, False if failed.
    """
    try:
        # --- Pre-processing cleanup to ensure fresh state ---
        cleanup_clips(account.id, episode.id)
        cleanup_downloads_for_episode(account.id, episode.id)
        db.query(Clip).filter(Clip.episode_id == episode.id).delete()
        db.commit()

        # --- Download / import ---
        episode.status = "downloading"
        db.commit()
        _log_activity(db, account.id, "download", f"Downloading: {_clean_title(episode.title)}")

        video_path = download_episode(
            source=episode.source,
            source_type=episode.source_type,
            account_id=account.id,
            episode_id=episode.id,
        )

        # --- Announce the episode on Telegram (optional, best-effort) ---
        # Posts screenshots + episode label + a link to watch on ToonStream.
        # Runs before clipping so the full video is still on disk. No-op unless
        # configured in data/integrations.json; never blocks the pipeline.
        # (The ToonStream episode catalog comes from the scraper now, not the bot.)
        try:
            from src.integrations import publish_episode
            if publish_episode(db, account, episode, video_path):
                _log_activity(
                    db, account.id, "info",
                    f"Announced episode on Telegram: {_clean_title(episode.title)}"
                )
        except Exception as e:
            logger.warning(f"Telegram announce skipped: {e}")

        # --- Clip ---
        episode.status = "clipping"
        db.commit()
        _log_activity(db, account.id, "clip", f"Clipping: {_clean_title(episode.title)}")

        clip_infos = generate_clips(
            video_path=video_path,
            account_id=account.id,
            episode_id=episode.id,
            watermark_text=account.effective_watermark,
            skip_min=account.skip_seconds_min,
            skip_max=account.skip_seconds_max,
            clip_min=account.clip_min_duration,
            clip_max=account.clip_max_duration,
        )

        # --- Generate thumbnails & create DB records ---
        for i, ci in enumerate(clip_infos):
            thumbnail = generate_thumbnail(ci.filepath)

            is_last = (i == len(clip_infos) - 1)

            caption = generate_caption(
                anime_name=account.anime_name,
                episode_title=episode.title,
                clip_sequence=ci.sequence,
                hashtags=account.hashtags_list,
                is_last_clip=is_last,
            )

            clip_record = Clip(
                episode_id=episode.id,
                account_id=account.id,
                filepath=str(ci.filepath),
                sequence=ci.sequence,
                duration=ci.duration,
                caption=caption,
                status="pending",
            )
            db.add(clip_record)

        episode.clip_count = len(clip_infos)
        episode.status = "posting"
        db.commit()

        # --- Cleanup source video ---
        cleanup_download(video_path)

        _log_activity(
            db, account.id, "clip",
            f"Clipping done: {len(clip_infos)} clips from '{_clean_title(episode.title)}'"
        )
        return True

    except (DownloadError, ClipperError) as e:
        logger.error(f"Episode processing failed: {e}")
        episode.status = "failed"
        episode.error_message = str(e)
        db.commit()
        _log_activity(db, account.id, "error", f"Failed: {_clean_title(episode.title)} — {e}")
        return False

    except Exception as e:
        logger.exception(f"Unexpected error processing episode {episode.id}")
        episode.status = "failed"
        episode.error_message = str(e)
        db.commit()
        _log_activity(db, account.id, "error", f"Unexpected error: {_clean_title(episode.title)} — {e}")
        return False


# ═══════════════════════════════════════════════════════════════════════════
# Single clip posting
# ═══════════════════════════════════════════════════════════════════════════

def post_single_clip(db: Session, account: Account, clip: Clip) -> bool:
    """
    Post a single clip to Instagram.

    Returns True if posted successfully, False otherwise.
    """
    try:
        poster = InstagramPoster(
            account_id=account.id,
            username=account.username,
            password=get_account_password(account),
            totp_secret=account.totp_secret,
        )

        if not poster.login():
            _log_activity(db, account.id, "error", "Instagram login failed")
            clip.status = "failed"
            clip.retry_count += 1
            db.commit()
            return False

        thumbnail_path = Path(clip.filepath).with_suffix(".jpg")
        thumb_str = str(thumbnail_path) if thumbnail_path.exists() else None

        media_id = poster.post_reel(
            clip_path=clip.filepath,
            caption=clip.caption,
            thumbnail_path=thumb_str,
            pin_comment=account.pinned_comment,
        )

        if media_id:
            clip.status = "posted"
            clip.posted_at = datetime.utcnow()
            clip.ig_media_id = media_id
            db.commit()

            _log_activity(
                db, account.id, "post",
                f"Posted: {account.anime_name.upper()} PART {clip.sequence}"
            )

            # Cleanup clip file after successful post
            cleanup_single_clip(Path(clip.filepath))

            # Forward-link the previous reel to this one ("watch next"), so the
            # series chains together. Best-effort — never affects the post.
            _link_previous_reel(db, account, poster, clip)

            poster.logout()
            return True
        else:
            clip.status = "failed"
            clip.retry_count += 1
            db.commit()
            _log_activity(
                db, account.id, "error",
                f"Post failed: PART {clip.sequence} (attempt {clip.retry_count})"
            )
            poster.logout()
            return False

    except Exception as e:
        logger.exception(f"Error posting clip {clip.id}")
        clip.status = "failed"
        clip.retry_count += 1
        db.commit()
        _log_activity(db, account.id, "error", f"Post error: PART {clip.sequence} — {e}")
        return False


# ═══════════════════════════════════════════════════════════════════════════
# Reel-to-reel forward linking
# ═══════════════════════════════════════════════════════════════════════════

def _link_previous_reel(db: Session, account: Account, poster: InstagramPoster, clip: Clip):
    """
    After `clip` is posted, put a "watch next" button on the PREVIOUS reel that
    points forward to `clip`. The previous reel is the immediately-earlier
    posted clip for this account — i.e. the prior part of the same episode, or
    the last part of the previous episode (so episodes chain together).

    Best-effort: any failure is logged and swallowed (the reel is already live).
    """
    if not REEL_LINKING_ENABLED:
        return
    try:
        prev = (
            db.query(Clip)
            .filter(
                Clip.account_id == account.id,
                Clip.status == "posted",
                Clip.ig_media_id.isnot(None),
                Clip.id != clip.id,
                Clip.posted_at < clip.posted_at,
            )
            .order_by(Clip.posted_at.desc())
            .first()
        )
        if not prev or not prev.ig_media_id or not clip.ig_media_id:
            return  # nothing earlier to link from (e.g. very first reel)

        if prev.episode_id == clip.episode_id:
            link_name = REEL_LINK_LABEL_SAME_EPISODE.format(n=clip.sequence)
        else:
            link_name = REEL_LINK_LABEL_NEXT_EPISODE

        if poster.link_reel(prev.ig_media_id, clip.ig_media_id, link_name):
            _log_activity(
                db, account.id, "info",
                f"Linked PART {prev.sequence} → '{link_name}'"
            )
    except Exception as e:
        logger.warning(f"Could not link previous reel to clip {clip.id}: {e}")


# ═══════════════════════════════════════════════════════════════════════════
# Activity log helper
# ═══════════════════════════════════════════════════════════════════════════

def _log_activity(db: Session, account_id: str, event_type: str, message: str):
    """Write an event to the activity log (shown in the dashboard)."""
    try:
        log = ActivityLog(
            account_id=account_id,
            event_type=event_type,
            message=message,
        )
        db.add(log)
        db.commit()
    except Exception:
        # Don't let logging failures break the pipeline
        pass
