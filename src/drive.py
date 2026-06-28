"""
AnimeReelBot — Google Drive upload via rclone.

Uploads the full episode to a Drive folder and returns an "anyone with the
link" shareable URL. Uses the rclone binary (configured once with
`rclone config`) so we don't have to handle OAuth ourselves; the rclone remote
holds the Google credentials.

Public API:
    upload_and_link(local_path, remote, folder, dest_name=None) -> str (URL)
"""

import logging
import subprocess
from pathlib import Path
from typing import Optional

from src.config import RCLONE_BIN, SUBPROCESS_FLAGS

logger = logging.getLogger("animereelbot.drive")


class DriveError(Exception):
    """Raised when a Drive/rclone operation fails."""


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        [RCLONE_BIN, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=SUBPROCESS_FLAGS,
    )


def is_available() -> bool:
    """True if the rclone binary can be found and run."""
    try:
        return _run(["version"], timeout=20).returncode == 0
    except Exception:
        return False


def remote_exists(remote: str) -> bool:
    """Check that an rclone remote with this name is configured."""
    try:
        res = _run(["listremotes"], timeout=20)
        names = {line.strip().rstrip(":") for line in res.stdout.splitlines()}
        return remote.strip().rstrip(":") in names
    except Exception:
        return False


def upload_and_link(local_path: Path, remote: str, folder: str,
                    dest_name: Optional[str] = None) -> str:
    """
    Upload `local_path` to `remote:folder/` and return a public shareable link.

    Args:
        local_path: the episode file on disk.
        remote: rclone remote name (e.g. 'gdrive').
        folder: destination folder in Drive (e.g. 'Doratoon').
        dest_name: filename to use in Drive (defaults to the source filename).

    Raises:
        DriveError on any failure.
    """
    local_path = Path(local_path)
    if not local_path.exists():
        raise DriveError(f"File not found: {local_path}")

    remote = remote.strip().rstrip(":")
    folder = folder.strip().strip("/")
    dest_name = dest_name or local_path.name
    dest = f"{remote}:{folder}/{dest_name}" if folder else f"{remote}:{dest_name}"

    logger.info(f"Uploading to Drive: {local_path.name} -> {dest}")
    up = _run(
        ["copyto", str(local_path), dest, "--drive-chunk-size", "64M", "--retries", "3"],
        timeout=3 * 3600,  # large files over a home connection
    )
    if up.returncode != 0:
        raise DriveError(f"rclone upload failed: {up.stderr[-400:].strip()}")

    logger.info("Upload complete, creating public link")
    link = _run(["link", dest], timeout=120)
    if link.returncode != 0 or not link.stdout.strip():
        raise DriveError(f"rclone link failed: {link.stderr[-400:].strip()}")

    url = link.stdout.strip().splitlines()[-1].strip()
    logger.info(f"Drive link: {url}")
    return url


def upload_dir_and_link(local_dir: Path, remote: str, folder: str, dest_subfolder: str) -> str:
    """
    Upload every file in `local_dir` to `remote:folder/dest_subfolder/` and
    return a public link to that Drive folder. Used for the episode's
    screenshots album.
    """
    local_dir = Path(local_dir)
    if not local_dir.is_dir():
        raise DriveError(f"Folder not found: {local_dir}")

    remote = remote.strip().rstrip(":")
    folder = folder.strip().strip("/")
    dest_subfolder = dest_subfolder.strip().strip("/")
    base = f"{folder}/{dest_subfolder}" if folder else dest_subfolder
    dest = f"{remote}:{base}"

    logger.info(f"Uploading {len(list(local_dir.iterdir()))} photo(s) to Drive: {dest}")
    up = _run(["copy", str(local_dir), dest, "--retries", "3"], timeout=1800)
    if up.returncode != 0:
        raise DriveError(f"rclone photo upload failed: {up.stderr[-400:].strip()}")

    link = _run(["link", dest], timeout=120)
    if link.returncode != 0 or not link.stdout.strip():
        raise DriveError(f"rclone link (folder) failed: {link.stderr[-400:].strip()}")

    url = link.stdout.strip().splitlines()[-1].strip()
    logger.info(f"Drive photos link: {url}")
    return url


def delete(remote: str, folder: str, name: str) -> bool:
    """Best-effort delete of an uploaded file (for storage cleanup)."""
    remote = remote.strip().rstrip(":")
    folder = folder.strip().strip("/")
    dest = f"{remote}:{folder}/{name}" if folder else f"{remote}:{name}"
    try:
        return _run(["delete", dest], timeout=120).returncode == 0
    except Exception:
        return False
