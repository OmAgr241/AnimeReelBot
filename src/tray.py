"""
AnimeReelBot — System tray integration (pystray).

Runs a notification-area icon whose colour reflects the bot's status and whose
menu gives quick controls:

    Open Dashboard   — open the local dashboard in the default browser
    Pause All        — pause every account
    Resume All       — resume every account
    View Logs        — open the log file
    Quit             — gracefully shut the bot down

run_tray() blocks the calling thread (pystray requires its loop on the main
thread on some platforms), so main.py runs the web server in a background
thread and the tray here. When the user picks Quit the icon stops and
run_tray() returns, letting main.py shut the server and scheduler down.

If pystray has no usable backend (e.g. a headless Linux server), importing or
running the tray raises; main.py catches that and falls back to headless mode.
"""

import logging
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from src.config import DEFAULT_HOST, DEFAULT_PORT, LOGS_DIR, IS_WINDOWS

logger = logging.getLogger("animereelbot.tray")

DASHBOARD_URL = f"http://{DEFAULT_HOST}:{DEFAULT_PORT}"
_LOG_FILE = LOGS_DIR / "animereelbot.log"

# Status -> RGB colour for the icon dot
_STATUS_COLORS = {
    "active": (46, 204, 113),   # green
    "paused": (241, 196, 15),   # amber
    "idle": (241, 196, 15),     # amber
    "error": (231, 76, 60),     # red
}


# ═══════════════════════════════════════════════════════════════════════════
# Icon image
# ═══════════════════════════════════════════════════════════════════════════

def _make_image(status: str):
    """Render a simple round status icon."""
    from PIL import Image, ImageDraw

    size = 64
    color = _STATUS_COLORS.get(status, _STATUS_COLORS["idle"])

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Dark rounded backdrop so the dot reads on light *and* dark taskbars
    draw.ellipse((4, 4, size - 4, size - 4), fill=(30, 30, 40, 255))
    draw.ellipse((16, 16, size - 16, size - 16), fill=color)
    return img


# ═══════════════════════════════════════════════════════════════════════════
# Menu actions
# ═══════════════════════════════════════════════════════════════════════════

def _open_dashboard(icon=None, item=None):
    logger.info("Tray: opening dashboard")
    webbrowser.open(DASHBOARD_URL)


def _open_path(path: Path):
    """Open a file/folder with the OS default handler."""
    try:
        if IS_WINDOWS:
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as e:
        logger.warning(f"Could not open {path}: {e}")


def _view_logs(icon=None, item=None):
    """
    Open a SEPARATE terminal that live-tails the log file. It only reads the
    log, so closing that window never stops the bot (and the bot quitting
    doesn't close the window).
    """
    logger.info("Tray: opening live log terminal")
    if not _LOG_FILE.exists():
        _LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        _LOG_FILE.touch()

    try:
        if IS_WINDOWS:
            subprocess.Popen(
                ["powershell", "-NoProfile", "-NoExit", "-Command",
                 "$Host.UI.RawUI.WindowTitle='AnimeReelBot Logs'; "
                 f"Get-Content -LiteralPath '{_LOG_FILE}' -Wait -Tail 50"],
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
            return
        # Linux: try a terminal emulator running tail -f; fall back to opening the file.
        for term in (["x-terminal-emulator", "-e"], ["gnome-terminal", "--"],
                     ["konsole", "-e"], ["xterm", "-e"]):
            try:
                subprocess.Popen(term + ["tail", "-f", "-n", "50", str(_LOG_FILE)])
                return
            except FileNotFoundError:
                continue
        _open_path(_LOG_FILE)
    except Exception as e:
        logger.warning(f"Could not open live log terminal: {e}")
        _open_path(_LOG_FILE)


def _pause_all(icon=None, item=None):
    from src.controls import pause_all
    n = pause_all()
    _notify(icon, "AnimeReelBot", f"Paused {n} account(s)")


def _resume_all(icon=None, item=None):
    from src.controls import resume_all
    n = resume_all()
    _notify(icon, "AnimeReelBot", f"Resumed {n} account(s)")


def _notify(icon, title, message):
    """Best-effort balloon notification (not every backend supports it)."""
    try:
        if icon is not None:
            icon.notify(message, title)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════
# Tray lifecycle
# ═══════════════════════════════════════════════════════════════════════════

def run_tray(poll_interval: int = 5):
    """
    Show the tray icon and block until the user selects Quit.

    Raises if pystray cannot start (no display/backend) — caller handles
    the headless fallback.
    """
    import pystray
    from pystray import Menu, MenuItem

    from src.controls import get_status

    stop_event = threading.Event()

    def _quit(icon, item):
        logger.info("Tray: quit requested")
        stop_event.set()
        icon.stop()

    menu = Menu(
        MenuItem("Open Dashboard", _open_dashboard, default=True),
        Menu.SEPARATOR,
        MenuItem("Pause All", _pause_all),
        MenuItem("Resume All", _resume_all),
        Menu.SEPARATOR,
        MenuItem("View Logs (terminal)", _view_logs),
        Menu.SEPARATOR,
        MenuItem("Quit", _quit),
    )

    initial_status = _safe_status(get_status)
    icon = pystray.Icon(
        "animereelbot",
        icon=_make_image(initial_status),
        title=f"AnimeReelBot — {initial_status}",
        menu=menu,
    )

    def _status_loop():
        """Refresh the icon colour/tooltip to match the live bot status."""
        last = initial_status
        # Wait until the icon is actually running before touching it.
        while not stop_event.is_set() and not getattr(icon, "visible", False):
            time.sleep(0.1)
        while not stop_event.wait(poll_interval):
            status = _safe_status(get_status)
            if status != last:
                try:
                    icon.icon = _make_image(status)
                    icon.title = f"AnimeReelBot — {status}"
                except Exception as e:
                    logger.debug(f"Tray status update failed: {e}")
                last = status

    updater = threading.Thread(target=_status_loop, name="tray-status", daemon=True)
    updater.start()

    logger.info("System tray started")
    icon.run()  # blocks until _quit() calls icon.stop()
    stop_event.set()
    logger.info("System tray stopped")


def _safe_status(get_status) -> str:
    try:
        return get_status()
    except Exception as e:
        logger.debug(f"Status check failed: {e}")
        return "error"
