"""
AnimeReelBot — Telegram announcement orchestration.

When an episode is processed (before clipping), this optionally posts to a
Telegram channel: an album of preview screenshots + a caption with the episode
label (e.g. "S0E33"), a short message, and a link to watch it on the ToonStream
website. No Google Drive upload — episodes stream on the site now.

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
    "🎬 <b>{episode_label}</b> · {anime}\n\n"
    "✨ New full episode — now streaming in HD on ToonStream 👇"
)

DEFAULT_CONFIG = {
    "enabled": False,
    "image_count": 8,                       # preview screenshots sampled across the episode
    # Where the "watch" link points. link_path supports {season}/{episode}
    # placeholders (e.g. "/show/doraemon/{season}/{episode}" for a deep link).
    "site": {
        "url": "",                          # your site's base URL (set in data/integrations.json)
        "season": 0,
        "link_path": "/show/doraemon",       # supports {season}/{episode} for deep links
        "button_text": "▶️ Watch on ToonStream",
    },
    "telegram": {
        "bot_token": "",
        "chat_id": "",
        "message_template": _DEFAULT_MESSAGE,      # caption under the screenshots
    },
    # kept for the dashboard's optional tools; no longer used by publish_episode
    "drive": {"remote": "gdrive", "folder": "Doratoon"},
    "shortener": {"api_base": "", "token": ""},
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
            link: str, channel: str, episode_label: str = "", season: str = "") -> str:
    """Fill placeholders. Dynamic text is HTML-escaped; the link is left as-is."""
    return (
        (template or "")
        .replace("{anime}", html.escape(anime or ""))
        .replace("{title}", html.escape(_clean_title(title)))
        .replace("{filename}", html.escape(filename or ""))
        .replace("{channel}", html.escape(str(channel or "")))
        .replace("{episode_label}", html.escape(episode_label or ""))
        .replace("{season}", html.escape(str(season or "")))
        .replace("{link}", link or "")
    )


# ═══════════════════════════════════════════════════════════════════════════
# Main entry point (called by the pipeline, before clipping)
# ═══════════════════════════════════════════════════════════════════════════

def publish_episode(db, account, episode, video_path: Path) -> bool:
    """
    Post an album of episode screenshots to Telegram with a caption that carries
    the episode label (e.g. "S0E33"), a short message, and a link to watch it on
    the ToonStream website. No Google Drive upload.
    Best-effort: returns True on success, False if skipped/failed (never raises).
    """
    from src.telegram_publisher import (
        post_album, send_photo_with_buttons, send_message_with_buttons, TelegramError,
    )
    from src.clipper import extract_preview_frames, make_collage

    cfg = load_config()
    if not cfg.get("enabled"):
        return False

    if episode.tg_published_at:
        logger.info(f"Episode {episode.id} already published to Telegram, skipping")
        return False

    tg = cfg["telegram"]
    if not (tg.get("bot_token") and tg.get("chat_id")):
        logger.info("Integrations enabled but Telegram not configured, skipping")
        return False

    # Build the episode label (S{season}E{episode}) and the watch link.
    site = cfg.get("site", {})
    season = site.get("season", 0)
    episode_label = f"S{season}E{episode.position}"
    base = str(site.get("url", "")).rstrip("/")
    link_path = str(site.get("link_path", "/show/doraemon"))
    link_path = link_path.replace("{season}", str(season)).replace("{episode}", str(episode.position))
    site_link = (base + link_path) if base else ""
    button_text = site.get("button_text", "▶️ Watch on ToonStream")

    video_path = Path(video_path)
    frames = []
    try:
        frames = extract_preview_frames(video_path, count=int(cfg.get("image_count", 8)))

        ctx = dict(
            anime=account.anime_name,
            title=episode.title,
            filename=Path(episode.source).stem,
            link=site_link,
            channel=tg.get("chat_id", ""),
            episode_label=episode_label,
            season=season,
        )
        caption = _render(tg.get("message_template") or _DEFAULT_MESSAGE, **ctx)
        buttons = [(button_text, site_link)] if site_link else []

        # A collage of the screenshots as ONE image lets us attach the "Watch"
        # button (Telegram albums can't carry inline buttons).
        collage = make_collage(frames) if frames else None
        if collage and buttons:
            send_photo_with_buttons(tg["bot_token"], tg["chat_id"], collage, caption, buttons)
        elif buttons:
            send_message_with_buttons(tg["bot_token"], tg["chat_id"], caption, buttons)
        elif collage:
            post_album(tg["bot_token"], tg["chat_id"], [collage], caption)
        else:
            post_album(tg["bot_token"], tg["chat_id"], [], caption)  # text-only fallback

        episode.tg_published_at = datetime.utcnow()
        db.commit()
        logger.info(f"Announced episode {episode.id} ({episode_label}) to Telegram")
        return True

    except TelegramError as e:
        logger.error(f"Telegram announce failed for episode {episode.id}: {e}")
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
