"""
AnimeReelBot — Instagram poster.

Wraps instagrapi to upload clips as Reels with session caching and retry logic.
"""

import json
import logging
import random
import time
from pathlib import Path
from typing import Optional

from src.config import (
    SESSIONS_DIR, POST_MAX_RETRIES, POST_RETRY_WAIT,
    PINNED_COMMENT_DELAY_MIN, PINNED_COMMENT_DELAY_MAX,
)

logger = logging.getLogger("animereelbot.poster")


class InstagramPoster:
    """
    Manages Instagram login, session caching, and Reel uploading for a single account.
    """

    def __init__(self, account_id: str, username: str, password: str, totp_secret: str = None):
        self.account_id = account_id
        self.username = username
        self.password = password
        self.totp_secret = totp_secret
        self._client = None

    @property
    def client(self):
        """Lazily initialize the instagrapi Client."""
        if self._client is None:
            from instagrapi import Client
            self._client = Client()
        return self._client

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def _session_path(self) -> Path:
        return SESSIONS_DIR / f"{self.account_id}.json"

    def login(self) -> bool:
        """
        Log in to Instagram.

        Tries cached session first. Falls back to username/password login.
        Returns True if login succeeded.
        """
        session_file = self._session_path()

        # Try loading cached session
        if session_file.exists():
            try:
                logger.info(f"Loading cached session for @{self.username}")
                self.client.load_settings(str(session_file))
                self.client.login(self.username, self.password)
                self.client.get_timeline_feed()  # test the session
                logger.info(f"Session restored for @{self.username}")
                return True
            except Exception as e:
                logger.warning(f"Cached session invalid for @{self.username}: {e}")
                # Fall through to fresh login

        # Fresh login
        try:
            logger.info(f"Logging in as @{self.username}")

            if self.totp_secret:
                from instagrapi.mixins.totp import TOTPMixin
                self.client.totp_secret = self.totp_secret

            self.client.login(self.username, self.password)

            # Save session for next time
            self.client.dump_settings(str(session_file))
            logger.info(f"Login successful for @{self.username}, session cached")
            return True

        except Exception as e:
            logger.error(f"Login failed for @{self.username}: {e}")
            return False

    def _ensure_logged_in(self):
        """Re-authenticate if the session has expired."""
        try:
            self.client.get_timeline_feed()
        except Exception:
            logger.info(f"Session expired for @{self.username}, re-authenticating...")
            self.login()

    # ------------------------------------------------------------------
    # Posting
    # ------------------------------------------------------------------

    def post_reel(
        self,
        clip_path: str,
        caption: str,
        thumbnail_path: Optional[str] = None,
        pin_comment: Optional[str] = None,
    ) -> Optional[str]:
        """
        Upload a clip as an Instagram Reel.

        Args:
            clip_path: Path to the MP4 clip.
            caption: Full caption text.
            thumbnail_path: Optional path to thumbnail JPEG.
            pin_comment: If set, post this comment on the new reel and pin it to
                the top (best-effort; never affects the post's success/failure).

        Returns:
            Instagram media ID string on success, None on failure.

        Retries up to POST_MAX_RETRIES times with POST_RETRY_WAIT between attempts.
        """
        clip_path = Path(clip_path)
        if not clip_path.exists():
            logger.error(f"Clip file not found: {clip_path}")
            return None

        for attempt in range(1, POST_MAX_RETRIES + 1):
            try:
                self._ensure_logged_in()

                logger.info(f"Posting reel (attempt {attempt}/{POST_MAX_RETRIES}): {clip_path.name}")

                kwargs = {
                    "path": str(clip_path),
                    "caption": caption,
                    "extra_data": {
                        "like_and_view_counts_disabled": 1,
                    },
                }

                if thumbnail_path and Path(thumbnail_path).exists():
                    kwargs["thumbnail"] = str(thumbnail_path)

                media = self.client.clip_upload(**kwargs)

                media_id = media.pk if hasattr(media, "pk") else str(media.id)
                logger.info(f"Reel posted successfully: media_id={media_id}")

                # Post + pin the engagement comment (best-effort). Pass the full
                # text through — it may hold several variants (one per line) that
                # _comment_and_pin rotates between.
                if pin_comment and pin_comment.strip():
                    self._comment_and_pin(str(media_id), pin_comment)

                # Re-save session after successful post
                self.client.dump_settings(str(self._session_path()))

                return str(media_id)

            except Exception as e:
                logger.warning(f"Post attempt {attempt} failed: {e}")

                if attempt < POST_MAX_RETRIES:
                    logger.info(f"Retrying in {POST_RETRY_WAIT}s...")
                    time.sleep(POST_RETRY_WAIT)
                else:
                    logger.error(f"Post failed after {POST_MAX_RETRIES} attempts: {e}")
                    return None

    def _comment_and_pin(self, media_id: str, text: str):
        """
        Pick one engagement comment at random, wait a few seconds so it doesn't
        fire the instant the reel publishes, then post it and pin it to the top.
        Best-effort: any failure here is logged but never propagates (the reel
        is already live).

        `text` may hold several variants, one per line — rotating between them
        keeps the comment from looking automated.
        """
        variants = [line.strip() for line in text.splitlines() if line.strip()]
        if not variants:
            return
        chosen = random.choice(variants)

        # Small randomized delay so the comment doesn't post the same second as
        # the reel (looks less botty, and lets the reel settle first).
        delay = random.uniform(PINNED_COMMENT_DELAY_MIN, PINNED_COMMENT_DELAY_MAX)
        logger.info(f"Waiting {delay:.1f}s before commenting on {media_id}")
        time.sleep(delay)

        # comment_pin() expects the FULL media id ("pk_userid") and, unlike
        # media_comment(), does NOT normalize it. The reel is ours, so build the
        # full id from the logged-in user id (no extra API call).
        full_id = str(media_id)
        if "_" not in full_id and getattr(self.client, "user_id", None):
            full_id = f"{full_id}_{self.client.user_id}"

        try:
            comment = self.client.media_comment(full_id, chosen)
            logger.info(f"Posted comment on {full_id}: {chosen!r}")
        except Exception as e:
            logger.warning(f"Could not post comment on {full_id}: {e}")
            return

        try:
            comment_pk = int(getattr(comment, "pk", 0) or 0)
            if comment_pk:
                self.client.comment_pin(full_id, comment_pk)
                logger.info(f"Pinned comment {comment_pk} on {full_id}")
        except Exception as e:
            logger.warning(f"Comment posted but pin failed on {full_id}: {e}")

    # ------------------------------------------------------------------
    # Reel-to-reel linking ("Link a Reel")
    # ------------------------------------------------------------------

    def link_reel(self, origin_media_id: str, target_media_id: str,
                  link_name: str = "Watch Next ▶️") -> bool:
        """
        Put a forward "watch next" button on `origin_media_id` that sends the
        viewer to `target_media_id`.

        Implemented via the private `edit_media` endpoint with a
        `linked_media_info` field (reverse-engineered in instagrapi#2708,
        verified live). Best-effort: returns True on success, False on any
        failure, and never raises (the reel is already live).
        """
        try:
            origin = self.client.media_id(str(origin_media_id))
            target = self.client.media_id(str(target_media_id))
            data = {
                "linked_media_info": json.dumps({
                    "media_id": str(target),
                    "link_name": str(link_name),
                })
            }
            res = self.client.private_request(
                f"media/{origin}/edit_media/",
                data=self.client.with_action_data(data),
            )
            if res.get("status") == "ok":
                logger.info(f"Linked reel {origin} -> {target} ({link_name!r})")
                return True
            logger.warning(f"Reel link returned non-ok for {origin}: {res}")
            return False
        except Exception as e:
            logger.warning(
                f"Reel link failed ({origin_media_id} -> {target_media_id}): {e}"
            )
            return False

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def logout(self):
        """Clean up the client session."""
        try:
            if self._client:
                self._client = None
        except Exception:
            pass
