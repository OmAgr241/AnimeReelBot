"""
AnimeReelBot — Configuration module.

Handles paths, platform detection, and locating external binaries (FFmpeg, yt-dlp).
"""

import os
import sys
import shutil
from pathlib import Path


# ---------------------------------------------------------------------------
# Base directories
# ---------------------------------------------------------------------------

# Whether we're running from a PyInstaller-frozen build.
FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    # PyInstaller bundle. Two different roots:
    #   PROJECT_ROOT — the folder the .exe lives in. PERSISTENT, writable data
    #                  (database, sessions, logs, downloads) goes here so it
    #                  survives across runs instead of a temp extraction dir.
    #   BUNDLE_DIR   — sys._MEIPASS, the read-only bundle holding the packaged
    #                  templates/static/fonts/bin.
    PROJECT_ROOT = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT))
else:
    # Running from source — both roots are the project folder (where main.py lives).
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = PROJECT_ROOT

# Data directory — all runtime data goes here (always next to the exe / project)
DATA_DIR = PROJECT_ROOT / "data"
DOWNLOADS_DIR = DATA_DIR / "downloads"
CLIPS_DIR = DATA_DIR / "clips"
SESSIONS_DIR = DATA_DIR / "sessions"
LOGS_DIR = DATA_DIR / "logs"

# Static assets — bundled (read-only) when frozen
FONTS_DIR = BUNDLE_DIR / "fonts"
STATIC_DIR = BUNDLE_DIR / "static"
TEMPLATES_DIR = BUNDLE_DIR / "templates"

# Database
DB_PATH = DATA_DIR / "animereelbot.db"
DB_URL = f"sqlite:///{DB_PATH}"

# PID lockfile
PID_FILE = DATA_DIR / "animereelbot.pid"

# Config file (dashboard password, etc.)
CONFIG_FILE = DATA_DIR / "config.json"

# Integrations config (Google Drive + shortener + Telegram) — holds secrets,
# lives in data/ (gitignored), never bundled into the exe.
INTEGRATIONS_FILE = DATA_DIR / "integrations.json"


# ---------------------------------------------------------------------------
# Platform detection
# ---------------------------------------------------------------------------

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
PLATFORM = "windows" if IS_WINDOWS else "linux" if IS_LINUX else sys.platform


# ---------------------------------------------------------------------------
# Subprocess window suppression
# ---------------------------------------------------------------------------
# When the app runs as a windowed (no-console) PyInstaller exe — or via
# pythonw — there is no parent console, so every console child process we spawn
# (ffmpeg, ffprobe, rclone, yt-dlp) gets its OWN console window that flashes
# open/closed on screen. CREATE_NO_WINDOW suppresses that. It's harmless when
# run from a real terminal (we capture output anyway), and on non-Windows the
# value is 0 (the default), so passing it everywhere is safe.
SUBPROCESS_FLAGS = 0x08000000 if IS_WINDOWS else 0  # subprocess.CREATE_NO_WINDOW


# ---------------------------------------------------------------------------
# External binary discovery
# ---------------------------------------------------------------------------

def _find_binary(name: str) -> str:
    """
    Locate an external binary (ffmpeg, ffprobe, yt-dlp).

    Search order:
      1. Bundled bin/ inside the frozen app (BUNDLE_DIR/bin)
      2. A bin/ folder next to the exe / project root — lets users drop in
         binaries on machines without a system install, no rebuild needed
      3. System PATH
    """
    ext = ".exe" if IS_WINDOWS else ""
    for base in (BUNDLE_DIR, PROJECT_ROOT):
        candidate = base / "bin" / f"{name}{ext}"
        if candidate.is_file():
            return str(candidate)

    system_path = shutil.which(name)
    if system_path:
        return system_path

    # Windows fallback: winget installs under %LOCALAPPDATA%\...\WinGet\Packages\
    # and the PATH entry may not be picked up until the user re-logs in. Search
    # the install tree directly so we find ffmpeg/rclone/yt-dlp regardless.
    if IS_WINDOWS:
        import glob
        local = os.environ.get("LOCALAPPDATA", "")
        if local:
            pattern = os.path.join(local, "Microsoft", "WinGet", "Packages", "**", f"{name}.exe")
            matches = glob.glob(pattern, recursive=True)
            if matches:
                return matches[0]

    # Not found — return the bare name and let subprocess raise an error
    return name


FFMPEG_BIN = _find_binary("ffmpeg")
FFPROBE_BIN = _find_binary("ffprobe")
YTDLP_BIN = _find_binary("yt-dlp")
RCLONE_BIN = _find_binary("rclone")  # used by the Google Drive integration


# ---------------------------------------------------------------------------
# Server settings
# ---------------------------------------------------------------------------

DEFAULT_PORT = 8888
DEFAULT_HOST = "127.0.0.1"  # localhost only by default


# ---------------------------------------------------------------------------
# Auto-comment defaults
# ---------------------------------------------------------------------------
# After each Reel is posted, the bot drops an engagement-style comment and pins
# it to the top. Instead of a bare "check my bio" (which Instagram tends to
# deprioritize as an off-platform signal), each variant asks something that
# invites replies — comments/replies BOOST reach — while still nudging viewers
# to the bio for the full episode.
#
# The per-account `pinned_comment` field holds one variant PER LINE; the bot
# picks one at random for every Reel so the comment doesn't look automated.
# Empty string disables it for that account. Editable per account in the
# dashboard.
DEFAULT_PINNED_COMMENT = "\n".join([
    "Which part was your favorite? 👀 Full episode is in my bio 🔗",
    "Drop a ❤️ if you want the next part! Full episode in bio 🔗",
    "Who else is bingeing this? 🍿 Watch the full episode from my bio 🔗",
    "Tag someone who needs to see this 👇 Full episode link in bio 🔗",
    "How many parts have you watched so far? 😮 Full episode in my bio 🔗",
])

# Wait a random few seconds after the Reel goes live before commenting + pinning,
# so the comment doesn't fire the same instant as the post (looks less automated).
PINNED_COMMENT_DELAY_MIN = 5   # seconds
PINNED_COMMENT_DELAY_MAX = 10  # seconds


# ---------------------------------------------------------------------------
# Reel-to-reel linking ("Link a Reel")
# ---------------------------------------------------------------------------
# Instagram's "Link a Reel" feature puts a "watch next" button on a reel that
# sends the viewer to another reel. We use it for FORWARD navigation through a
# series: a viewer on Part N gets a button to Part N+1.
#
# Because Part N+1 doesn't exist yet when Part N is posted, the link is applied
# RETROACTIVELY: right after each part posts, we edit the PREVIOUS reel to point
# forward to the one just posted. That previous reel is the immediately-earlier
# posted clip — which is Part N-1 within an episode, or the last part of the
# previous episode (so episodes chain into each other too).
#
# Endpoint reverse-engineered in subzeroid/instagrapi#2708 and verified live:
#   POST media/{prev_id}/edit_media/  with linked_media_info={media_id,link_name}
# It's best-effort and never affects whether the post itself succeeds.
REEL_LINKING_ENABLED = True
# Instagram caps the button text at 15 characters and the ▶️ emoji counts as 2,
# so the number sits flush against the emoji (no space) to fit 2-digit parts:
#   "Watch Part 16▶️" = 15 chars (max). {n} = the part the button leads to.
REEL_LINK_LABEL_SAME_EPISODE = "Watch Part {n}▶️"
REEL_LINK_LABEL_NEXT_EPISODE = "Next Episode ▶️"  # crossing into the next episode


# ---------------------------------------------------------------------------
# FFmpeg encoding defaults
# ---------------------------------------------------------------------------

FFMPEG_VIDEO_CODEC = "libx264"
FFMPEG_AUDIO_CODEC = "aac"
FFMPEG_VIDEO_BITRATE = "8M"
FFMPEG_AUDIO_BITRATE = "128k"
FFMPEG_THREADS = 2  # avoid freezing user's PC
FFMPEG_PRESET = "faster"  # good speed/quality tradeoff


# ---------------------------------------------------------------------------
# Watermark defaults
# ---------------------------------------------------------------------------

WATERMARK_FONT = FONTS_DIR / "Montserrat-SemiBold.ttf"
WATERMARK_FONTSIZE_RATIO = 0.042  # ~4.2% of frame height (bottom-center)
WATERMARK_OPACITY = 0.45
WATERMARK_MARGIN_RATIO = 0.05  # 5% from edges


# ---------------------------------------------------------------------------
# Clipping defaults
# ---------------------------------------------------------------------------

DEFAULT_SKIP_MIN = 20  # seconds
DEFAULT_SKIP_MAX = 30
DEFAULT_CLIP_MIN_DURATION = 60  # seconds
DEFAULT_CLIP_MAX_DURATION = 120


# ---------------------------------------------------------------------------
# Scheduling defaults
# ---------------------------------------------------------------------------

DEFAULT_INTERVAL_MINUTES = 20
DEFAULT_COOLDOWN_HOURS = 12.0
DEFAULT_JITTER_MINUTES = 2
CATCHUP_GAP_SECONDS = 120  # 2 minutes between catch-up posts


# ---------------------------------------------------------------------------
# Retry settings
# ---------------------------------------------------------------------------

DOWNLOAD_MAX_RETRIES = 3
DOWNLOAD_RETRY_BACKOFF = [30, 120, 300]  # seconds: 30s, 2min, 5min

POST_MAX_RETRIES = 3
POST_RETRY_WAIT = 300  # 5 minutes


# ---------------------------------------------------------------------------
# Ensure data directories exist
# ---------------------------------------------------------------------------

def ensure_dirs():
    """Create all required data directories if they don't exist."""
    for d in [DATA_DIR, DOWNLOADS_DIR, CLIPS_DIR, SESSIONS_DIR, LOGS_DIR]:
        d.mkdir(parents=True, exist_ok=True)
