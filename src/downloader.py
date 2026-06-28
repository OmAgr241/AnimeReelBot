"""
AnimeReelBot — Episode downloader.

Handles downloading episodes via yt-dlp (URLs) and importing local files.
"""

import logging
import shutil
import subprocess
import time
from pathlib import Path

from src.config import (
    DOWNLOADS_DIR, YTDLP_BIN,
    DOWNLOAD_MAX_RETRIES, DOWNLOAD_RETRY_BACKOFF,
    SUBPROCESS_FLAGS,
)

logger = logging.getLogger("animereelbot.downloader")


# ---------------------------------------------------------------------------
# Supported video extensions for local file validation
# ---------------------------------------------------------------------------

SUPPORTED_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".ts", ".m4v"}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def download_episode(source: str, source_type: str, account_id: str, episode_id: int) -> Path:
    """
    Download or import an episode.

    Args:
        source: URL or local file path.
        source_type: 'url' or 'local'.
        account_id: Account identifier (for directory organization).
        episode_id: Episode DB id.

    Returns:
        Path to the downloaded/imported file in the working directory.

    Raises:
        DownloadError: If download fails after all retries.
        FileNotFoundError: If local file doesn't exist.
        ValueError: If local file has unsupported format.
    """
    dest_dir = DOWNLOADS_DIR / account_id
    dest_dir.mkdir(parents=True, exist_ok=True)

    if source_type == "local":
        return _import_local_file(source, dest_dir, episode_id)
    else:
        return _download_url(source, dest_dir, episode_id)


def cleanup_download(filepath: Path):
    """Delete the working copy of a downloaded/imported episode."""
    try:
        if filepath.exists():
            filepath.unlink()
            logger.info(f"Cleaned up download: {filepath.name}")
    except OSError as e:
        logger.warning(f"Failed to clean up {filepath}: {e}")


def cleanup_downloads_for_episode(account_id: str, episode_id: int):
    """Clean up any temporary download files matching ep_{episode_id}.* for an episode."""
    dest_dir = DOWNLOADS_DIR / account_id
    if dest_dir.exists():
        for f in dest_dir.iterdir():
            if f.is_file() and f.name.startswith(f"ep_{episode_id}."):
                try:
                    f.unlink()
                    logger.info(f"Cleaned up old download file: {f.name}")
                except OSError as e:
                    logger.warning(f"Failed to delete old download file {f}: {e}")



# ---------------------------------------------------------------------------
# Internal: local file import
# ---------------------------------------------------------------------------

def _import_local_file(source: str, dest_dir: Path, episode_id: int) -> Path:
    """Copy a local file to the working directory."""
    source_path = Path(source)

    if not source_path.exists():
        raise FileNotFoundError(f"Local file not found: {source}")

    if source_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported video format: {source_path.suffix}. "
            f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )

    dest_path = dest_dir / f"ep_{episode_id}{source_path.suffix}"
    logger.info(f"Importing local file: {source_path.name} -> {dest_path.name}")
    shutil.copy2(str(source_path), str(dest_path))
    logger.info(f"Import complete: {dest_path.name} ({dest_path.stat().st_size / 1_000_000:.1f} MB)")
    return dest_path


# ---------------------------------------------------------------------------
# Internal: URL download via yt-dlp
# ---------------------------------------------------------------------------

def _download_url(url: str, dest_dir: Path, episode_id: int) -> Path:
    """Download a video from URL using yt-dlp with retries."""
    output_template = str(dest_dir / f"ep_{episode_id}.%(ext)s")

    for attempt in range(1, DOWNLOAD_MAX_RETRIES + 1):
        try:
            logger.info(f"Download attempt {attempt}/{DOWNLOAD_MAX_RETRIES}: {url[:80]}...")

            cmd = [
                YTDLP_BIN,
                "--no-playlist",
                "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
                "--merge-output-format", "mp4",
                "-o", output_template,
                "--no-overwrites",
                "--retries", "3",
                "--fragment-retries", "3",
                url,
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=3600,  # 1 hour max
                creationflags=SUBPROCESS_FLAGS,
            )

            if result.returncode != 0:
                raise DownloadError(f"yt-dlp exited with code {result.returncode}: {result.stderr[-500:]}")

            # Find the downloaded file
            downloaded = _find_downloaded_file(dest_dir, episode_id)
            if downloaded is None:
                raise DownloadError("Download completed but file not found in output directory")

            logger.info(f"Download complete: {downloaded.name} ({downloaded.stat().st_size / 1_000_000:.1f} MB)")
            return downloaded

        except (DownloadError, subprocess.TimeoutExpired) as e:
            logger.warning(f"Download attempt {attempt} failed: {e}")
            if attempt < DOWNLOAD_MAX_RETRIES:
                wait = DOWNLOAD_RETRY_BACKOFF[attempt - 1]
                logger.info(f"Retrying in {wait}s...")
                time.sleep(wait)
            else:
                raise DownloadError(
                    f"Download failed after {DOWNLOAD_MAX_RETRIES} attempts: {e}"
                ) from e

    # Should never reach here, but just in case
    raise DownloadError("Download failed: exhausted all retries")


def _find_downloaded_file(dest_dir: Path, episode_id: int) -> Path | None:
    """Find the downloaded file matching the episode ID pattern."""
    for ext in [".mp4", ".mkv", ".webm", ".avi", ".mov", ".ts"]:
        candidate = dest_dir / f"ep_{episode_id}{ext}"
        if candidate.exists():
            return candidate
    return None


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class DownloadError(Exception):
    """Raised when episode download fails."""
    pass
