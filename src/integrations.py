"""
AnimeReelBot — Drive + shortener + Telegram orchestration.

When an episode is processed (before clipping), this optionally:
  1. uploads the full video to Google Drive (rclone) and makes a public link,
  2. shortens that link with a monetized shortener,
  3. posts an album of preview frames to a Telegram channel, then a message with
     two URL buttons ("Watch Now" / "Download") that both point at the link.

Everything is gated behind config (data/integrations.json). If disabled or not
configured, publish_episode() is a no-op so the pipeline is unaffected.
"""

import html
import json
import logging
from datetime import datetime
from pathlib import Path

from src.config import INTEGRATIONS_FILE

logger = logging.getLogger("animereelbot.integrations")

_DEFAULT_MESSAGE = (
    "📺 <b>{filename}</b> — {anime}\n\n"
    "✨ Full episode in HD! Tap a button below to watch or download 👇"
)

DEFAULT_CONFIG = {
    "enabled": False,
    "image_count": 8,                       # frames sampled across the episode (collage)
    "drive": {"remote": "gdrive", "folder": "Doratoon"},
    "shortener": {"api_base": "", "token": ""},
    "telegram": {
        "bot_token": "",
        "chat_id": "",
        "message_template": _DEFAULT_MESSAGE,      # caption under the collage
        "button_watch": "▶️ Watch Now",
        "button_download": "⬇️ Download",
    },
}


# ═══════════════════════════════════════════════════════════════════════════
# Config
# ═══════════════════════════════════════════════════════════════════════════

def load_config() -> dict:
    """Load integrations config, merged over defaults (missing keys filled in)."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if INTEGRATIONS_FILE.exists():
        try:
            user = json.loads(INTEGRATIONS_FILE.read_text(encoding="utf-8"))
            for key, val in user.items():
                if isinstance(val, dict) and isinstance(cfg.get(key), dict):
                    cfg[key].update(val)
                else:
                    cfg[key] = val
        except Exception as e:
            logger.warning(f"Could not read integrations config: {e}")
    return cfg


def save_config(cfg: dict):
    INTEGRATIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    INTEGRATIONS_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


# ═══════════════════════════════════════════════════════════════════════════
# Templating
# ═══════════════════════════════════════════════════════════════════════════

def _clean_title(title: str, max_len: int = 120) -> str:
    if not title:
        return ""
    first = " ".join(title.split("\n")[0].split()).strip()
    return (first[:max_len - 1] + "…") if len(first) > max_len else first


def _render(template: str, *, anime: str, title: str, filename: str,
            link: str, channel: str) -> str:
    """Fill placeholders. Dynamic text is HTML-escaped; the link is left as-is."""
    return (
        (template or "")
        .replace("{anime}", html.escape(anime or ""))
        .replace("{title}", html.escape(_clean_title(title)))
        .replace("{filename}", html.escape(filename or ""))
        .replace("{channel}", html.escape(str(channel or "")))
        .replace("{link}", link or "")
    )


# ═══════════════════════════════════════════════════════════════════════════
# Main entry point (called by the pipeline, before clipping)
# ═══════════════════════════════════════════════════════════════════════════

def publish_episode(db, account, episode, video_path: Path) -> bool:
    """
    Upload to Drive, shorten the link, post the album + button message.
    Best-effort: returns True on success, False if skipped/failed (never raises).
    """
    from src.drive import (
        upload_and_link, is_available as drive_available, remote_exists, DriveError,
    )
    from src.shortener import shorten, ShortenerError
    from src.telegram_publisher import (
        send_photo_with_buttons, send_message_with_buttons, TelegramError,
    )
    from src.clipper import extract_preview_frames, make_collage

    cfg = load_config()
    if not cfg.get("enabled"):
        return False

    if episode.tg_published_at:
        logger.info(f"Episode {episode.id} already published to Telegram, skipping")
        return False

    remote = cfg["drive"].get("remote", "")
    folder = cfg["drive"].get("folder", "")
    tg = cfg["telegram"]
    if not (remote and tg.get("bot_token") and tg.get("chat_id")):
        logger.info("Integrations enabled but Drive/Telegram not fully configured, skipping")
        return False

    if not drive_available():
        logger.warning("rclone not available — skipping Drive/Telegram publish")
        return False
    if not remote_exists(remote):
        logger.warning(f"rclone remote '{remote}' not configured — skipping publish")
        return False

    video_path = Path(video_path)
    frames = []
    try:
        # 1. Preview frames for the album
        frames = extract_preview_frames(video_path, count=int(cfg.get("image_count", 8)))

        # 2. Upload video + public link
        dest_name = f"{account.id}_ep{episode.id}_{video_path.stem}{video_path.suffix}"
        drive_link = upload_and_link(video_path, remote, folder, dest_name=dest_name)
        episode.drive_link = drive_link

        # 3. Shorten (optional — fall back to the raw Drive link)
        link = drive_link
        sh = cfg.get("shortener", {})
        if sh.get("api_base") and sh.get("token"):
            try:
                link = shorten(drive_link, sh["api_base"], sh["token"])
                episode.short_link = link
            except ShortenerError as e:
                logger.warning(f"Shortener failed, using raw Drive link: {e}")

        # 4. Telegram: ONE message = collage of all frames + caption + buttons.
        # (Albums can't carry inline buttons, and two separate messages would be
        # ambiguous about which photos go with which link, so we use a collage.)
        ctx = dict(
            anime=account.anime_name,
            title=episode.title,
            filename=Path(episode.source).stem,
            link=link,
            channel=tg.get("chat_id", ""),
        )
        caption = _render(tg.get("message_template") or _DEFAULT_MESSAGE, **ctx)
        buttons = [
            (tg.get("button_watch", "▶️ Watch Now"), link),
            (tg.get("button_download", "⬇️ Download"), link),
        ]
        collage = make_collage(frames) if frames else None
        if collage:
            send_photo_with_buttons(tg["bot_token"], tg["chat_id"], collage, caption, buttons)
        else:
            send_message_with_buttons(tg["bot_token"], tg["chat_id"], caption, buttons)

        episode.tg_published_at = datetime.utcnow()
        db.commit()
        logger.info(f"Published episode {episode.id} to Telegram")
        return True

    except (DriveError, TelegramError) as e:
        logger.error(f"Publish failed for episode {episode.id}: {e}")
        db.rollback()
        return False
    except Exception as e:
        logger.exception(f"Unexpected publish error for episode {episode.id}: {e}")
        db.rollback()
        return False
    finally:
        if frames:
            try:
                import shutil
                shutil.rmtree(Path(frames[0]).parent, ignore_errors=True)
            except Exception:
                pass


# ═══════════════════════════════════════════════════════════════════════════
# Test helpers (for dashboard "Test" buttons)
# ═══════════════════════════════════════════════════════════════════════════

def test_drive(cfg: dict) -> tuple[bool, str]:
    from src.drive import is_available, remote_exists
    if not is_available():
        return False, "rclone not found (install it and re-check)"
    remote = cfg["drive"].get("remote", "")
    if not remote:
        return False, "No rclone remote name set"
    if not remote_exists(remote):
        return False, f"rclone remote '{remote}' is not configured (run: rclone config)"
    return True, f"rclone OK, remote '{remote}' found"


def test_telegram(cfg: dict) -> tuple[bool, str]:
    from src.telegram_publisher import get_me, TelegramError
    tg = cfg["telegram"]
    if not tg.get("bot_token"):
        return False, "No bot token set"
    try:
        me = get_me(tg["bot_token"])
        return True, f"Bot @{me.get('username')} OK (must be admin of {tg.get('chat_id') or 'your channel'})"
    except TelegramError as e:
        return False, f"Bot token invalid: {e}"


def test_shortener(cfg: dict) -> tuple[bool, str]:
    from src.shortener import shorten, ShortenerError
    sh = cfg.get("shortener", {})
    if not (sh.get("api_base") and sh.get("token")):
        return False, "Shortener not configured (optional)"
    try:
        short = shorten("https://example.com/animereelbot-test", sh["api_base"], sh["token"])
        return True, f"Shortener OK -> {short}"
    except ShortenerError as e:
        return False, f"Shortener failed: {e}"
