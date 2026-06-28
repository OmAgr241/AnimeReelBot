"""
AnimeReelBot — monetized link shortener.

Calls a shortener service's HTTP API (GPLinks, Shrinkme, ShrinkEarn, AdLinkFly-
based sites, etc.). Almost all of them share the same convention:

    GET {api_base}?api={token}&url={long_url}[&format=text]
    -> JSON {"status":"success","shortenedUrl":"https://..."}  (or plain text)

Public API:
    shorten(long_url, api_base, token) -> str (short URL)
"""

import logging
from urllib.parse import urlencode

import requests

logger = logging.getLogger("animereelbot.shortener")


class ShortenerError(Exception):
    """Raised when shortening fails."""


def shorten(long_url: str, api_base: str, token: str, timeout: int = 30) -> str:
    """
    Shorten `long_url`. Returns the short URL, or raises ShortenerError.

    `api_base` is the service's API endpoint, e.g. 'https://gplinks.in/api'
    (no query string). `token` is your API key from the dashboard.
    """
    if not api_base or not token:
        raise ShortenerError("Shortener api_base/token not configured")

    query = urlencode({"api": token, "url": long_url, "format": "text"})
    url = f"{api_base.rstrip('?')}?{query}"

    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": "AnimeReelBot/1.0"})
    except requests.RequestException as e:
        raise ShortenerError(f"request failed: {e}") from e

    if resp.status_code != 200:
        raise ShortenerError(f"HTTP {resp.status_code}: {resp.text[:200]}")

    short = _parse_response(resp)
    if not short or not short.startswith("http"):
        raise ShortenerError(f"could not parse short URL from response: {resp.text[:200]}")

    logger.info(f"Shortened link: {short}")
    return short


def _parse_response(resp: requests.Response) -> str:
    """Pull the short URL out of a JSON or plain-text response."""
    # Try JSON first (most AdLinkFly-style APIs)
    try:
        data = resp.json()
        if isinstance(data, dict):
            for key in ("shortenedUrl", "shortenedurl", "short", "shortlink", "url"):
                if data.get(key):
                    return str(data[key]).strip()
    except ValueError:
        pass
    # Fall back to plain text (format=text)
    text = resp.text.strip()
    return text.splitlines()[-1].strip() if text else ""
