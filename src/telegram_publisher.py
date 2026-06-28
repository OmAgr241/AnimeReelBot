"""
AnimeReelBot — Telegram channel publisher (Bot API).

Posts a media-group album (up to 10 photos) with an HTML caption to a channel,
using a bot that is an admin of that channel. No userbot / personal account
involved.

Public API:
    post_album(bot_token, chat_id, image_paths, caption) -> int (message_id)
    get_me(bot_token) -> dict   # for the "test" button
"""

import json
import logging
from pathlib import Path
from typing import List

import requests

logger = logging.getLogger("animereelbot.telegram")

_API = "https://api.telegram.org/bot{token}/{method}"


class TelegramError(Exception):
    """Raised when a Telegram Bot API call fails."""


def _call(token: str, method: str, timeout: int = 60, **kwargs):
    url = _API.format(token=token, method=method)
    try:
        resp = requests.post(url, timeout=timeout, **kwargs)
    except requests.RequestException as e:
        raise TelegramError(f"request failed: {e}") from e
    data = resp.json() if resp.content else {}
    if not data.get("ok"):
        raise TelegramError(data.get("description", f"HTTP {resp.status_code}"))
    return data["result"]


def get_me(bot_token: str) -> dict:
    """Return the bot's own info (used to validate the token)."""
    return _call(bot_token, "getMe", timeout=20)


def send_message_with_buttons(bot_token: str, chat_id: str, text: str,
                              buttons: List[tuple], silent: bool = False) -> int:
    """
    Send a text message with stacked inline URL buttons.

    `buttons` is a list of (label, url) — each becomes a full-width button on its
    own row (Telegram albums can't carry buttons, so this goes right after one).
    """
    if not bot_token or not chat_id:
        raise TelegramError("Telegram bot_token/chat_id not configured")
    keyboard = {"inline_keyboard": [[{"text": label, "url": url}] for label, url in buttons]}
    data = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "reply_markup": json.dumps(keyboard),
        "disable_web_page_preview": "true",
    }
    if silent:
        data["disable_notification"] = "true"
    return _call(bot_token, "sendMessage", data=data)["message_id"]


def send_photo_with_buttons(bot_token: str, chat_id: str, photo_path: Path,
                            caption: str, buttons: List[tuple], silent: bool = False) -> int:
    """
    Send a single photo (e.g. the collage) with an HTML caption and stacked
    inline URL buttons. One message → photos + buttons together, no confusion.
    """
    if not bot_token or not chat_id:
        raise TelegramError("Telegram bot_token/chat_id not configured")
    keyboard = {"inline_keyboard": [[{"text": label, "url": url}] for label, url in buttons]}
    data = {
        "chat_id": chat_id,
        "caption": caption,
        "parse_mode": "HTML",
        "reply_markup": json.dumps(keyboard),
    }
    if silent:
        data["disable_notification"] = "true"
    with open(photo_path, "rb") as f:
        return _call(bot_token, "sendPhoto", data=data, files={"photo": f})["message_id"]


def delete_message(bot_token: str, chat_id: str, message_id: int) -> bool:
    """Best-effort delete (used to clean up test posts)."""
    try:
        _call(bot_token, "deleteMessage", data={"chat_id": chat_id, "message_id": message_id})
        return True
    except TelegramError:
        return False


def post_album(bot_token: str, chat_id: str, image_paths: List[Path], caption: str) -> int:
    """
    Post photos as an album with `caption` on the first photo.

    Returns the first message's id. Falls back to a single-photo or text-only
    post if fewer than 2 images are available.
    """
    if not bot_token or not chat_id:
        raise TelegramError("Telegram bot_token/chat_id not configured")

    paths = [Path(p) for p in image_paths if Path(p).exists()]

    # No images -> plain text message
    if not paths:
        result = _call(bot_token, "sendMessage", data={
            "chat_id": chat_id, "text": caption,
            "parse_mode": "HTML", "disable_web_page_preview": "false",
        })
        return result["message_id"]

    # Single image -> sendPhoto
    if len(paths) == 1:
        with open(paths[0], "rb") as f:
            result = _call(bot_token, "sendPhoto",
                           data={"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"},
                           files={"photo": f})
        return result["message_id"]

    # 2+ images -> sendMediaGroup (caption on the first item)
    media = []
    files = {}
    open_files = []
    try:
        for i, path in enumerate(paths[:10]):  # Telegram album max is 10
            fh = open(path, "rb")
            open_files.append(fh)
            field = f"photo{i}"
            files[field] = fh
            item = {"type": "photo", "media": f"attach://{field}"}
            if i == 0:
                item["caption"] = caption
                item["parse_mode"] = "HTML"
            media.append(item)

        result = _call(bot_token, "sendMediaGroup",
                       data={"chat_id": chat_id, "media": json.dumps(media)},
                       files=files)
        # sendMediaGroup returns a list of messages
        first = result[0] if isinstance(result, list) else result
        return first["message_id"]
    finally:
        for fh in open_files:
            try:
                fh.close()
            except Exception:
                pass
