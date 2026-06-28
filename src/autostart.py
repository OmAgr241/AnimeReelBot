"""
AnimeReelBot — OS auto-start management.

Lets the bot start automatically when the user logs in, toggled from the
dashboard settings. Implementation is platform-specific but the public API is
the same on every OS:

    is_supported()  -> bool   # can we manage auto-start on this platform?
    is_enabled()    -> bool   # is auto-start currently configured?
    set_enabled(b)  -> bool   # enable (b=True) or disable (b=False); returns is_enabled()

Windows: a value under the HKCU "...\\CurrentVersion\\Run" registry key that
launches the bot with pythonw.exe (no console window). We deliberately use the
Run key rather than a .lnk shortcut — it needs no COM/PowerShell, is pure
stdlib (winreg), and the bot resolves all its paths from __file__ so the
working directory the OS gives us at login is irrelevant.

Linux: an XDG autostart .desktop entry in ~/.config/autostart/.
"""

import logging
import os
import sys
from pathlib import Path

from src.config import PROJECT_ROOT, IS_WINDOWS, IS_LINUX, FROZEN

logger = logging.getLogger("animereelbot.autostart")

APP_NAME = "AnimeReelBot"
_MAIN_PY = PROJECT_ROOT / "main.py"

# Windows registry location for per-user startup programs
_WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

# Linux XDG autostart entry
_XDG_AUTOSTART = Path.home() / ".config" / "autostart" / "animereelbot.desktop"


# ═══════════════════════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════════════════════

def is_supported() -> bool:
    """True if we know how to manage auto-start on the current platform."""
    return IS_WINDOWS or IS_LINUX


def is_enabled() -> bool:
    """Return True if auto-start is currently configured."""
    try:
        if IS_WINDOWS:
            return _win_is_enabled()
        if IS_LINUX:
            return _XDG_AUTOSTART.exists()
    except Exception as e:
        logger.warning(f"Could not read auto-start state: {e}")
    return False


def set_enabled(enabled: bool) -> bool:
    """
    Enable or disable auto-start. Returns the resulting state (is_enabled()).

    Never raises — logs and returns the current state on failure so the caller
    (dashboard/tray) can reflect reality instead of crashing.
    """
    try:
        if IS_WINDOWS:
            _win_set_enabled(enabled)
        elif IS_LINUX:
            _linux_set_enabled(enabled)
        else:
            logger.info("Auto-start not supported on this platform")
    except Exception as e:
        logger.error(f"Failed to {'enable' if enabled else 'disable'} auto-start: {e}")
    return is_enabled()


# ═══════════════════════════════════════════════════════════════════════════
# Launch command
# ═══════════════════════════════════════════════════════════════════════════

def _launch_command_parts() -> list[str]:
    """
    The executable (plus any args) used to relaunch the bot at login.

    Frozen build  -> just the .exe, which starts straight to the system tray.
    From source   -> pythonw.exe main.py on Windows (no console window), falling
                     back to the plain interpreter if pythonw isn't available.
    """
    if FROZEN:
        return [sys.executable]  # the packaged .exe IS the app

    exe = Path(sys.executable)
    if IS_WINDOWS:
        pythonw = exe.with_name("pythonw.exe")
        if pythonw.exists():
            exe = pythonw
    return [str(exe), str(_MAIN_PY)]


def autostart_command() -> str:
    """The full, quoted command string registered for auto-start."""
    return " ".join(f'"{p}"' for p in _launch_command_parts())


def _identity_token() -> str:
    """A substring that identifies THIS install inside a stored auto-start entry."""
    return sys.executable if FROZEN else str(_MAIN_PY)


# ═══════════════════════════════════════════════════════════════════════════
# Windows (registry Run key)
# ═══════════════════════════════════════════════════════════════════════════

def _win_is_enabled() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, APP_NAME)
            # Consider it enabled only if it still points at this install.
            return _identity_token() in value
    except FileNotFoundError:
        return False


def _win_set_enabled(enabled: bool):
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
    ) as key:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, autostart_command())
            logger.info(f"Auto-start enabled (registry Run): {autostart_command()}")
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
                logger.info("Auto-start disabled (registry Run value removed)")
            except FileNotFoundError:
                pass  # already absent


# ═══════════════════════════════════════════════════════════════════════════
# Linux (XDG autostart)
# ═══════════════════════════════════════════════════════════════════════════

def _linux_set_enabled(enabled: bool):
    if enabled:
        _XDG_AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
        exec_cmd = autostart_command()
        _XDG_AUTOSTART.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            f"Name={APP_NAME}\n"
            "Comment=Local Instagram anime clip automation\n"
            f"Exec={exec_cmd}\n"
            f"Path={PROJECT_ROOT}\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
        logger.info(f"Auto-start enabled (XDG): {_XDG_AUTOSTART}")
    else:
        if _XDG_AUTOSTART.exists():
            _XDG_AUTOSTART.unlink()
            logger.info("Auto-start disabled (XDG entry removed)")
