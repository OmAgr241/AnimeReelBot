"""
AnimeReelBot — Entry Point

Starts the FastAPI dashboard server and the background bot scheduler.
Usage:
    python main.py
    python -m animereelbot
"""

import logging
import os
import sys
import threading
import time

# Ensure src/ is importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def setup_logging():
    """Configure logging to console and file."""
    from src.config import LOGS_DIR, ensure_dirs
    ensure_dirs()

    log_format = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    date_format = "%Y-%m-%d %H:%M:%S"

    handlers = [
        logging.FileHandler(str(LOGS_DIR / "animereelbot.log"), encoding="utf-8"),
    ]
    # When launched with pythonw.exe (tray auto-start, no console) sys.stdout is
    # None — a StreamHandler on it would crash on first log write. Only attach
    # the console handler when there's actually a console to write to.
    if sys.stdout is not None:
        handlers.insert(0, logging.StreamHandler(sys.stdout))

    # Root logger
    logging.basicConfig(
        level=logging.INFO,
        format=log_format,
        datefmt=date_format,
        handlers=handlers,
    )

    # Quiet noisy libraries
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def check_pid_lock():
    """Prevent multiple instances from running."""
    from src.config import PID_FILE

    if PID_FILE.exists():
        try:
            old_pid = int(PID_FILE.read_text().strip())
            # Check if old process is still running
            try:
                os.kill(old_pid, 0)
                # Process exists — abort
                print(f"AnimeReelBot is already running (PID {old_pid})")
                print("If this is incorrect, delete the file: data/animereelbot.pid")
                sys.exit(1)
            except OSError:
                # Process not running — stale PID file
                pass
        except (ValueError, OSError):
            pass

    PID_FILE.write_text(str(os.getpid()))


def cleanup_pid():
    """Remove PID lockfile on exit."""
    from src.config import PID_FILE
    try:
        PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def parse_args():
    """Parse command-line flags."""
    import argparse

    parser = argparse.ArgumentParser(description="AnimeReelBot — local Instagram clip automation")
    parser.add_argument(
        "--headless", "--no-tray",
        dest="headless",
        action="store_true",
        help="Run without the system tray icon (console/server only). "
             "Use this on headless servers or for development.",
    )
    parser.add_argument(
        "--selfcheck",
        action="store_true",
        help="Validate the install (imports, bundled assets, dashboard serves) "
             "and exit. Does NOT start the scheduler — safe smoke test for builds.",
    )
    return parser.parse_args()


def run_selfcheck() -> int:
    """
    Validate the (possibly frozen) install without side effects.

    Checks bundled assets exist, heavy deps import, ffmpeg resolves, and the
    dashboard actually serves a request — all without starting the scheduler
    (so no clipping/posting). Writes a human-readable report to
    data/selfcheck_report.txt (the exe is windowed, so stdout may be None) and
    returns 0 on success, 1 on failure.
    """
    import importlib
    import urllib.request
    from pathlib import Path

    from src.config import (
        TEMPLATES_DIR, STATIC_DIR, FONTS_DIR, DATA_DIR,
        FFMPEG_BIN, FFPROBE_BIN, YTDLP_BIN, FROZEN, BUNDLE_DIR, DEFAULT_HOST,
    )

    logger = logging.getLogger("animereelbot.selfcheck")
    lines: list[str] = []
    ok = True

    def record(passed: bool, msg: str):
        nonlocal ok
        ok = ok and passed
        line = f"[{'OK' if passed else 'FAIL'}] {msg}"
        lines.append(line)
        logger.info(line)

    record(True, f"frozen={FROZEN}  bundle={BUNDLE_DIR}  data={DATA_DIR}")

    # Bundled assets
    record((TEMPLATES_DIR / "base.html").exists(), f"templates: {TEMPLATES_DIR}")
    record((STATIC_DIR / "js" / "app.js").exists(), f"static: {STATIC_DIR}")
    record(FONTS_DIR.exists(), f"fonts: {FONTS_DIR}")

    # Heavy / dynamically-imported deps
    for mod in ["uvicorn", "fastapi", "instagrapi", "apscheduler", "pystray", "PIL", "sqlalchemy"]:
        try:
            importlib.import_module(mod)
            record(True, f"import {mod}")
        except Exception as e:
            record(False, f"import {mod}: {e}")

    # External binaries (resolved path; ffmpeg/ffprobe are required)
    record(Path(FFMPEG_BIN).is_file() or FFMPEG_BIN == "ffmpeg" and bool(__import__("shutil").which("ffmpeg")),
           f"ffmpeg -> {FFMPEG_BIN}")
    record(Path(FFPROBE_BIN).is_file() or FFPROBE_BIN == "ffprobe" and bool(__import__("shutil").which("ffprobe")),
           f"ffprobe -> {FFPROBE_BIN}")
    lines.append(f"[..] yt-dlp -> {YTDLP_BIN}")

    # Auto-start command this build would register (frozen -> the exe itself)
    try:
        from src import autostart
        lines.append(f"[..] autostart cmd -> {autostart.autostart_command()}")
    except Exception as e:
        lines.append(f"[..] autostart cmd -> error: {e}")

    # Password decryption (validates the persistent-key fix against real data)
    try:
        from src.database import get_db, init_db
        from src.models import Account
        from src.account_manager import get_account_password
        init_db()
        _db = get_db()
        try:
            accounts = [a for a in _db.query(Account).all() if a.password]
            if accounts:
                record(all(get_account_password(a) for a in accounts),
                       f"decrypt {len(accounts)} account password(s)")
            else:
                lines.append("[..] no stored passwords to check")
        finally:
            _db.close()
    except Exception as e:
        record(False, f"password decrypt: {e}")

    # Dashboard actually serves (validates uvicorn runtime protocols), no scheduler
    try:
        from src.app import app
        server = _make_server(app, DEFAULT_HOST, 8771)
        t = threading.Thread(target=server.run, daemon=True)
        t.start()
        for _ in range(120):
            if getattr(server, "started", False):
                break
            time.sleep(0.05)
        code = urllib.request.urlopen(f"http://{DEFAULT_HOST}:8771/login", timeout=5).getcode()
        record(code == 200, f"dashboard /login -> HTTP {code}")
        server.should_exit = True
        t.join(timeout=10)
    except Exception as e:
        record(False, f"dashboard serve: {e}")

    lines.append(f"SELFCHECK {'PASS' if ok else 'FAIL'}")
    report = "\n".join(lines) + "\n"
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "selfcheck_report.txt").write_text(report, encoding="utf-8")
    except Exception:
        pass
    if sys.stdout is not None:
        print(report)
    return 0 if ok else 1


def _make_server(app, host: str, port: int):
    """
    Build a uvicorn server that can run in a background thread.

    uvicorn installs signal handlers on start, which only works on the main
    thread. Since the tray owns the main thread, we disable them here and stop
    the server explicitly via `should_exit` instead.
    """
    import uvicorn

    class _TrayServer(uvicorn.Server):
        def install_signal_handlers(self):
            pass

    # log_config=None: keep our own logging setup and skip uvicorn's dictConfig,
    # which fails inside a PyInstaller-frozen build ("Unable to configure
    # formatter 'default'").
    config = uvicorn.Config(app, host=host, port=port, log_level="warning", log_config=None)
    return _TrayServer(config)


def main():
    """Main entry point."""
    import atexit

    args = parse_args()

    setup_logging()
    logger = logging.getLogger("animereelbot")

    # Self-check mode: validate the build and exit (no scheduler, no PID lock).
    if args.selfcheck:
        logger.info("Running self-check...")
        sys.exit(run_selfcheck())

    logger.info("=" * 50)
    logger.info("AnimeReelBot starting...")
    logger.info("=" * 50)

    # Single-instance check
    check_pid_lock()
    atexit.register(cleanup_pid)

    # Initialize database
    from src.database import init_db
    init_db()
    logger.info("Database initialized")

    # One-time migration: move any legacy machine/path-keyed passwords onto the
    # persistent key file. No-op once migrated (and on frozen runs, where the
    # legacy key can't be reproduced — those rely on the already-migrated key).
    try:
        from src.database import get_db
        from src.account_manager import migrate_password_encryption
        _db = get_db()
        try:
            migrate_password_encryption(_db)
        finally:
            _db.close()
    except Exception as e:
        logger.warning(f"Password key migration skipped: {e}")

    # Start the scheduler
    from src.scheduler import bot_scheduler
    bot_scheduler.start()
    logger.info("Scheduler started")

    # Import the FastAPI app
    from src.app import app
    from src.config import DEFAULT_HOST, DEFAULT_PORT

    logger.info(f"Dashboard: http://{DEFAULT_HOST}:{DEFAULT_PORT}")
    logger.info("Default password: admin")

    # Decide whether to show the system tray. Default: yes. Falls back to
    # headless automatically if the tray backend can't start (e.g. a headless
    # Linux box with no display).
    use_tray = not args.headless
    if use_tray:
        try:
            from src.tray import run_tray
        except Exception as e:
            logger.warning(f"System tray unavailable, running headless: {e}")
            use_tray = False

    logger.info(f"Mode: {'system tray' if use_tray else 'headless'}")
    logger.info("=" * 50)

    if not use_tray:
        # Headless: run the server in the main thread (blocks, handles signals).
        import uvicorn
        try:
            uvicorn.run(app, host=DEFAULT_HOST, port=DEFAULT_PORT, log_level="warning", log_config=None)
        finally:
            bot_scheduler.stop()
            cleanup_pid()
            logger.info("AnimeReelBot stopped")
        return

    # Tray mode: server in a background thread, tray on the main thread.
    server = _make_server(app, DEFAULT_HOST, DEFAULT_PORT)
    server_thread = threading.Thread(target=server.run, name="uvicorn", daemon=True)
    server_thread.start()

    # Wait briefly for the server to come up before showing the tray.
    for _ in range(100):  # up to ~5s
        if getattr(server, "started", False):
            break
        time.sleep(0.05)

    try:
        run_tray()  # blocks until the user selects Quit
    except Exception as e:
        # Tray crashed at runtime — keep serving the dashboard headless so the
        # bot doesn't die just because the icon failed. Exit on Ctrl+C.
        logger.warning(f"System tray failed at runtime, continuing headless: {e}")
        try:
            while not server.should_exit:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    finally:
        logger.info("Shutting down...")
        server.should_exit = True
        server_thread.join(timeout=10)
        bot_scheduler.stop()
        cleanup_pid()
        logger.info("AnimeReelBot stopped")


if __name__ == "__main__":
    main()
