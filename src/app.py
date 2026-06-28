"""
AnimeReelBot — FastAPI web dashboard and API.

Provides:
  - REST API for all CRUD operations (/api/*)
  - HTML dashboard pages (/, /dashboard, /login)
  - Session-based authentication
"""

import json
import logging
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Depends, HTTPException, Request, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from src.config import STATIC_DIR, TEMPLATES_DIR, CONFIG_FILE, DATA_DIR
from src.database import get_db_dependency, init_db
from src.models import (
    Account, Episode, Clip, SchedulerState, ActivityLog,
    AccountCreate, AccountUpdate, AccountResponse,
    EpisodeCreate, EpisodeScheduleUpdate, BulkEpisodeCreate, BulkEpisodeCreateV2,
    DefaultTitleUpdate, PinnedCommentUpdate, EpisodeResponse,
    ClipResponse, StatusResponse, GlobalStatusResponse,
    ActivityLogResponse,
)
from src.account_manager import (
    create_account, get_account, list_accounts,
    update_account, delete_account,
    pause_account, resume_account, get_account_password,
)

logger = logging.getLogger("animereelbot.app")


# ═══════════════════════════════════════════════════════════════════════════
# App setup
# ═══════════════════════════════════════════════════════════════════════════

app = FastAPI(title="AnimeReelBot", version="0.8.0")

# Session middleware for auth
app.add_middleware(SessionMiddleware, secret_key=secrets.token_hex(32))

# Static files
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Templates
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


# ═══════════════════════════════════════════════════════════════════════════
# Config / Auth helpers
# ═══════════════════════════════════════════════════════════════════════════

def _load_config() -> dict:
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text())
    return {}


def _save_config(config: dict):
    CONFIG_FILE.write_text(json.dumps(config, indent=2))


def _get_dashboard_password() -> str:
    config = _load_config()
    return config.get("dashboard_password", "admin")


def _set_dashboard_password(password: str):
    config = _load_config()
    config["dashboard_password"] = password
    _save_config(config)


def _is_authenticated(request: Request) -> bool:
    return request.session.get("authenticated", False)


def _require_auth(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")


# ═══════════════════════════════════════════════════════════════════════════
# Page routes (HTML)
# ═══════════════════════════════════════════════════════════════════════════

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    if not _is_authenticated(request):
        return RedirectResponse(url="/login", status_code=302)
    return RedirectResponse(url="/dashboard", status_code=302)


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", context={"error": None})


@app.post("/login")
async def login_submit(request: Request, password: str = Form(...)):
    if password == _get_dashboard_password():
        request.session["authenticated"] = True
        return RedirectResponse(url="/dashboard", status_code=302)
    return templates.TemplateResponse(
        request, "login.html", context={"error": "Invalid password"}
    )


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=302)


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request, db: Session = Depends(get_db_dependency)):
    if not _is_authenticated(request):
        return RedirectResponse(url="/login", status_code=302)

    accounts = db.query(Account).order_by(Account.created_at).all()
    return templates.TemplateResponse(request, "dashboard.html", context={
        "accounts": accounts,
    })


@app.get("/account/{account_id}", response_class=HTMLResponse)
async def account_page(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    if not _is_authenticated(request):
        return RedirectResponse(url="/login", status_code=302)

    account = db.query(Account).filter(Account.id == account_id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    episodes = db.query(Episode).filter(
        Episode.account_id == account_id
    ).order_by(Episode.position).all()

    return templates.TemplateResponse(request, "account.html", context={
        "account": account,
        "episodes": episodes,
        "accounts": db.query(Account).order_by(Account.created_at).all(),
        "basename": os.path.basename,
    })


# ═══════════════════════════════════════════════════════════════════════════
# API: Accounts
# ═══════════════════════════════════════════════════════════════════════════

def _account_to_response(a: Account) -> AccountResponse:
    """Convert an Account ORM object to an AccountResponse."""
    return AccountResponse(
        id=a.id, username=a.username, anime_name=a.anime_name,
        watermark_text=a.watermark_text, hashtags=a.hashtags_list,
        interval_minutes=a.interval_minutes, cooldown_hours=a.cooldown_hours,
        clip_min_duration=a.clip_min_duration, clip_max_duration=a.clip_max_duration,
        skip_seconds_min=a.skip_seconds_min, skip_seconds_max=a.skip_seconds_max,
        status=a.status, default_title=a.default_title,
        pinned_comment=a.pinned_comment, created_at=a.created_at,
    )


@app.get("/api/accounts", response_model=list[AccountResponse])
async def api_list_accounts(request: Request, db: Session = Depends(get_db_dependency)):
    _require_auth(request)
    accounts = list_accounts(db)
    return [_account_to_response(a) for a in accounts]


@app.post("/api/accounts", response_model=AccountResponse)
async def api_create_account(
    request: Request,
    data: AccountCreate,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    existing = get_account(db, data.id)
    if existing:
        raise HTTPException(status_code=409, detail=f"Account '{data.id}' already exists")

    account = create_account(db, data)
    return _account_to_response(account)


@app.get("/api/accounts/{account_id}", response_model=AccountResponse)
async def api_get_account(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    account = get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return _account_to_response(account)


@app.put("/api/accounts/{account_id}", response_model=AccountResponse)
async def api_update_account(
    request: Request,
    account_id: str,
    data: AccountUpdate,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    account = update_account(db, account_id, data)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return _account_to_response(account)


@app.delete("/api/accounts/{account_id}")
async def api_delete_account(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    from src.scheduler import bot_scheduler
    bot_scheduler.remove_account_jobs(account_id)

    if not delete_account(db, account_id):
        raise HTTPException(status_code=404, detail="Account not found")
    return {"detail": "Account deleted"}


@app.post("/api/accounts/{account_id}/pause")
async def api_pause_account(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    if not pause_account(db, account_id):
        raise HTTPException(status_code=404, detail="Account not found")

    from src.scheduler import bot_scheduler
    bot_scheduler.remove_account_jobs(account_id)

    return {"detail": "Account paused"}


@app.post("/api/accounts/{account_id}/resume")
async def api_resume_account(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    if not resume_account(db, account_id):
        raise HTTPException(status_code=404, detail="Account not found")

    # Kick the scheduler to pick up this account
    from src.scheduler import bot_scheduler
    bot_scheduler.kick_account(account_id)

    return {"detail": "Account resumed"}


@app.post("/api/accounts/{account_id}/test-login")
async def api_test_login(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    account = get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    from src.poster import InstagramPoster

    poster = InstagramPoster(
        account_id=account.id,
        username=account.username,
        password=get_account_password(account),
        totp_secret=account.totp_secret,
    )

    success = poster.login()
    if success:
        return {"status": "success", "message": "Instagram login successful!"}
    else:
        raise HTTPException(
            status_code=400,
            detail="Instagram login failed. Please check your username/password and server logs for details."
        )


@app.put("/api/accounts/{account_id}/default-title")
async def api_set_default_title(
    request: Request,
    account_id: str,
    data: DefaultTitleUpdate,
    db: Session = Depends(get_db_dependency),
):
    """Save or update the default title for an account."""
    _require_auth(request)
    account = get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    account.default_title = data.default_title
    db.commit()
    return {"detail": "Default title saved", "default_title": account.default_title}


@app.put("/api/accounts/{account_id}/pinned-comment")
async def api_set_pinned_comment(
    request: Request,
    account_id: str,
    data: PinnedCommentUpdate,
    db: Session = Depends(get_db_dependency),
):
    """Save the auto-posted+pinned comment for an account (empty disables it)."""
    _require_auth(request)
    account = get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    account.pinned_comment = data.pinned_comment.strip()
    db.commit()
    return {"detail": "Pinned comment saved", "pinned_comment": account.pinned_comment}


# ═══════════════════════════════════════════════════════════════════════════
# API: Episodes
# ═══════════════════════════════════════════════════════════════════════════

@app.get("/api/accounts/{account_id}/episodes", response_model=list[EpisodeResponse])
async def api_list_episodes(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    episodes = db.query(Episode).filter(
        Episode.account_id == account_id
    ).order_by(Episode.position).all()
    return episodes


@app.post("/api/accounts/{account_id}/episodes", response_model=EpisodeResponse)
async def api_add_episode(
    request: Request,
    account_id: str,
    data: EpisodeCreate,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    account = get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    # Get next position
    max_pos = db.query(Episode.position).filter(
        Episode.account_id == account_id
    ).order_by(Episode.position.desc()).first()
    next_pos = (max_pos[0] + 1) if max_pos else 1

    # Parse scheduled_start_at if provided
    scheduled_start = None
    if data.scheduled_start_at:
        try:
            scheduled_start = datetime.fromisoformat(data.scheduled_start_at.replace('Z', '+00:00'))
            # Store as UTC (strip tzinfo for naive comparison with utcnow)
            if scheduled_start.tzinfo:
                scheduled_start = scheduled_start.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid datetime format for scheduled_start_at")

    episode = Episode(
        account_id=account_id,
        source=data.source,
        source_type=data.source_type,
        title=data.title,
        position=next_pos,
        scheduled_start_at=scheduled_start,
    )
    db.add(episode)
    db.commit()
    db.refresh(episode)

    # Kick the scheduler — this will start clipping immediately
    from src.scheduler import bot_scheduler
    bot_scheduler.kick_account(account_id)

    return episode


@app.post("/api/accounts/{account_id}/episodes/bulk")
async def api_bulk_add_episodes(
    request: Request,
    account_id: str,
    data: BulkEpisodeCreate,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    account = get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    max_pos = db.query(Episode.position).filter(
        Episode.account_id == account_id
    ).order_by(Episode.position.desc()).first()
    next_pos = (max_pos[0] + 1) if max_pos else 1

    added = 0
    for line in data.entries.strip().split("\n"):
        line = line.strip()
        if not line or "|" not in line:
            continue

        parts = line.split("|", 1)
        source = parts[0].strip()
        title = parts[1].strip() if len(parts) > 1 else "Untitled"

        # Auto-detect source type
        source_type = "local" if os.path.exists(source) else "url"

        episode = Episode(
            account_id=account_id,
            source=source,
            source_type=source_type,
            title=title,
            position=next_pos,
        )
        db.add(episode)
        next_pos += 1
        added += 1

    db.commit()

    from src.scheduler import bot_scheduler
    bot_scheduler.kick_account(account_id)

    return {"detail": f"{added} episodes added"}


@app.post("/api/accounts/{account_id}/episodes/bulk-v2")
async def api_bulk_add_episodes_v2(
    request: Request,
    account_id: str,
    data: BulkEpisodeCreateV2,
    db: Session = Depends(get_db_dependency),
):
    """Bulk add episodes from structured JSON (drag-and-drop UI)."""
    _require_auth(request)
    account = get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    max_pos = db.query(Episode.position).filter(
        Episode.account_id == account_id
    ).order_by(Episode.position.desc()).first()
    next_pos = (max_pos[0] + 1) if max_pos else 1

    added = 0
    for item in data.episodes:
        scheduled_start = None
        if item.scheduled_start_at:
            try:
                scheduled_start = datetime.fromisoformat(
                    item.scheduled_start_at.replace('Z', '+00:00')
                )
                if scheduled_start.tzinfo:
                    scheduled_start = scheduled_start.astimezone(
                        timezone.utc
                    ).replace(tzinfo=None)
            except ValueError:
                pass  # Skip invalid dates

        episode = Episode(
            account_id=account_id,
            source=item.source,
            source_type=item.source_type,
            title=item.title,
            position=next_pos,
            scheduled_start_at=scheduled_start,
        )
        db.add(episode)
        next_pos += 1
        added += 1

    db.commit()

    from src.scheduler import bot_scheduler
    bot_scheduler.kick_account(account_id)

    return {"detail": f"{added} episodes added"}


@app.delete("/api/accounts/{account_id}/episodes/{episode_id}")
async def api_delete_episode(
    request: Request,
    account_id: str,
    episode_id: int,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    episode = db.query(Episode).filter(
        Episode.id == episode_id,
        Episode.account_id == account_id,
    ).first()

    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    # Clear current_episode_id reference in SchedulerState if it points to this episode
    state = db.query(SchedulerState).filter(SchedulerState.current_episode_id == episode_id).first()
    if state:
        state.current_episode_id = None
        state.current_clip_seq = None
        if state.status in ("posting", "catching_up"):
            state.status = "idle"
        db.flush()

    # Reorder positions of remaining episodes in the queue
    deleted_position = episode.position
    remaining_episodes = db.query(Episode).filter(
        Episode.account_id == account_id,
        Episode.position > deleted_position
    ).order_by(Episode.position).all()
    for ep in remaining_episodes:
        ep.position -= 1

    db.delete(episode)
    db.commit()

    # Clean up files on disk
    from src.clipper import cleanup_clips
    cleanup_clips(account_id, episode_id)
    from src.downloader import cleanup_downloads_for_episode
    cleanup_downloads_for_episode(account_id, episode_id)

    return {"detail": "Episode deleted"}


@app.delete("/api/accounts/{account_id}/logs")
async def api_clear_account_logs(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    db.query(ActivityLog).filter(ActivityLog.account_id == account_id).delete()
    db.commit()
    return {"detail": "Logs cleared"}


@app.post("/api/accounts/{account_id}/episodes/{episode_id}/retry")
async def api_retry_episode(
    request: Request,
    account_id: str,
    episode_id: int,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    episode = db.query(Episode).filter(
        Episode.id == episode_id,
        Episode.account_id == account_id,
        (Episode.status == "failed") | (Episode.clipping_status == "failed"),
    ).first()

    if not episode:
        raise HTTPException(status_code=404, detail="Failed episode not found")

    episode.status = "pending"
    episode.clipping_status = "pending"
    episode.error_message = None
    db.commit()

    from src.scheduler import bot_scheduler
    bot_scheduler.kick_account(account_id)

    return {"detail": "Episode queued for retry"}


@app.post("/api/accounts/{account_id}/episodes/{episode_id}/skip")
async def api_skip_episode(
    request: Request,
    account_id: str,
    episode_id: int,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    episode = db.query(Episode).filter(
        Episode.id == episode_id,
        Episode.account_id == account_id,
    ).first()

    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    episode.status = "done"
    db.commit()

    # Clean up files on disk to free up space
    from src.clipper import cleanup_clips
    cleanup_clips(account_id, episode_id)
    from src.downloader import cleanup_downloads_for_episode
    cleanup_downloads_for_episode(account_id, episode_id)

    return {"detail": "Episode skipped"}


@app.put("/api/accounts/{account_id}/episodes/{episode_id}/schedule")
async def api_schedule_episode(
    request: Request,
    account_id: str,
    episode_id: int,
    data: EpisodeScheduleUpdate,
    db: Session = Depends(get_db_dependency),
):
    """Set or update the upload start time for an episode."""
    _require_auth(request)
    episode = db.query(Episode).filter(
        Episode.id == episode_id,
        Episode.account_id == account_id,
    ).first()

    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    try:
        scheduled_start = datetime.fromisoformat(data.scheduled_start_at.replace('Z', '+00:00'))
        if scheduled_start.tzinfo:
            scheduled_start = scheduled_start.astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid datetime format")

    episode.scheduled_start_at = scheduled_start
    db.commit()

    # Check for overlap with other episodes
    overlap_warning = _check_schedule_overlap(db, account_id, episode)

    # Tell the scheduler to recalculate
    from src.scheduler import bot_scheduler
    bot_scheduler.schedule_episode(account_id, episode_id)

    # Reload to get updated estimated_end_at
    db.refresh(episode)

    result = {
        "detail": "Schedule updated",
        "scheduled_start_at": episode.scheduled_start_at.isoformat() if episode.scheduled_start_at else None,
        "estimated_end_at": episode.estimated_end_at.isoformat() if episode.estimated_end_at else None,
    }
    if overlap_warning:
        result["warning"] = overlap_warning

    return result


@app.get("/api/accounts/{account_id}/episodes/{episode_id}/timeline")
async def api_episode_timeline(
    request: Request,
    account_id: str,
    episode_id: int,
    start_time: Optional[str] = None,
    db: Session = Depends(get_db_dependency),
):
    """Preview the clip upload timeline for an episode."""
    _require_auth(request)
    episode = db.query(Episode).filter(
        Episode.id == episode_id,
        Episode.account_id == account_id,
    ).first()

    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    # Use provided start_time or episode's scheduled_start_at
    if start_time:
        try:
            preview_time = datetime.fromisoformat(start_time.replace('Z', '+00:00'))
            if preview_time.tzinfo:
                preview_time = preview_time.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid datetime format")
    elif episode.scheduled_start_at:
        preview_time = episode.scheduled_start_at
    else:
        preview_time = datetime.utcnow()

    from src.scheduler import bot_scheduler
    timeline = bot_scheduler.calculate_estimated_times(account_id, episode_id, preview_time)
    return timeline


@app.put("/api/accounts/{account_id}/episodes/{episode_id}/reorder")
async def api_reorder_episode(
    request: Request,
    account_id: str,
    episode_id: int,
    new_position: int,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    episode = db.query(Episode).filter(
        Episode.id == episode_id,
        Episode.account_id == account_id,
    ).first()

    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    old_position = episode.position
    if old_position == new_position:
        return {"detail": "No change"}

    # Shift other episodes to make room
    if new_position < old_position:
        # Moving up: shift episodes in [new_position, old_position) down by 1
        affected = db.query(Episode).filter(
            Episode.account_id == account_id,
            Episode.position >= new_position,
            Episode.position < old_position,
            Episode.id != episode_id,
        ).all()
        for ep in affected:
            ep.position += 1
    else:
        # Moving down: shift episodes in (old_position, new_position] up by 1
        affected = db.query(Episode).filter(
            Episode.account_id == account_id,
            Episode.position > old_position,
            Episode.position <= new_position,
            Episode.id != episode_id,
        ).all()
        for ep in affected:
            ep.position -= 1

    episode.position = new_position
    db.commit()
    return {"detail": "Episode reordered"}


# ═══════════════════════════════════════════════════════════════════════════
# API: File upload
# ═══════════════════════════════════════════════════════════════════════════

@app.post("/api/upload")
async def api_upload_file(
    request: Request,
    file: UploadFile = File(...),
):
    _require_auth(request)

    uploads_dir = DATA_DIR / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)

    filepath = uploads_dir / file.filename
    with open(filepath, "wb") as f:
        content = await file.read()
        f.write(content)

    return {"filepath": str(filepath), "filename": file.filename}


# ═══════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════

def _check_schedule_overlap(db: Session, account_id: str, episode: Episode) -> Optional[str]:
    """Check if an episode's schedule overlaps with other episodes. Returns warning string or None."""
    if not episode.scheduled_start_at:
        return None

    # Get all other scheduled episodes for this account
    others = db.query(Episode).filter(
        Episode.account_id == account_id,
        Episode.id != episode.id,
        Episode.scheduled_start_at.isnot(None),
        Episode.status.in_(["pending", "posting"]),
    ).all()

    for other in others:
        if not other.estimated_end_at:
            continue
        # Check if this episode's start falls within another's range
        if other.scheduled_start_at <= episode.scheduled_start_at < other.estimated_end_at:
            return f"Schedule overlaps with Episode #{other.position} '{other.title[:30]}' (ends {other.estimated_end_at.strftime('%I:%M %p')})"
        # Check if this episode's estimated end overlaps with another's start
        if episode.estimated_end_at and other.scheduled_start_at < episode.estimated_end_at:
            if episode.scheduled_start_at < other.scheduled_start_at:
                return f"Schedule overlaps with Episode #{other.position} '{other.title[:30]}' (starts {other.scheduled_start_at.strftime('%I:%M %p')})"

    return None


# ═══════════════════════════════════════════════════════════════════════════
# API: Status
# ═══════════════════════════════════════════════════════════════════════════

@app.get("/api/status", response_model=GlobalStatusResponse)
async def api_global_status(request: Request, db: Session = Depends(get_db_dependency)):
    _require_auth(request)
    accounts = db.query(Account).order_by(Account.created_at).all()
    statuses = []
    for account in accounts:
        statuses.append(_build_account_status(db, account))
    return GlobalStatusResponse(accounts=statuses)


@app.get("/api/accounts/{account_id}/status", response_model=StatusResponse)
async def api_account_status(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    account = get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return _build_account_status(db, account)


def _build_account_status(db: Session, account: Account) -> StatusResponse:
    """Build a status response for an account."""
    state = db.query(SchedulerState).filter(
        SchedulerState.account_id == account.id
    ).first()

    current_episode_title = None
    episode_status = None
    current_clip = None
    total_clips = None

    active_episode = None
    if state and state.current_episode_id:
        active_episode = db.query(Episode).filter(Episode.id == state.current_episode_id).first()

    # Also check for episodes currently being downloaded or clipped
    processing_episode = db.query(Episode).filter(
        Episode.account_id == account.id,
        (Episode.status.in_(["downloading", "clipping"])) | (Episode.clipping_status == "clipping"),
    ).first()

    if active_episode and active_episode.status in ("posting",):
        # Currently posting clips
        source_filename = os.path.basename(active_episode.source) if active_episode.source else ""
        if not source_filename and active_episode.title:
            source_filename = active_episode.title[:30] + "..." if len(active_episode.title) > 30 else active_episode.title
        current_episode_title = f"Episode #{active_episode.position} ({source_filename})" if source_filename else f"Episode #{active_episode.position}"
        episode_status = active_episode.status
        total_clips = active_episode.clip_count
        current_clip = state.current_clip_seq
    elif processing_episode:
        # Currently downloading or clipping an episode
        source_filename = os.path.basename(processing_episode.source) if processing_episode.source else ""
        if not source_filename and processing_episode.title:
            source_filename = processing_episode.title[:30] + "..." if len(processing_episode.title) > 30 else processing_episode.title
        action_verb = "Downloading" if processing_episode.status == "downloading" else "Clipping"
        current_episode_title = f"{action_verb}: Episode #{processing_episode.position} ({source_filename})" if source_filename else f"{action_verb}: Episode #{processing_episode.position}"
        episode_status = processing_episode.status
        total_clips = None
        current_clip = None
    else:
        # Look for the next pending episode
        next_episode = db.query(Episode).filter(
            Episode.account_id == account.id,
            Episode.status == "pending"
        ).order_by(Episode.position).first()
        
        if next_episode:
            source_filename = os.path.basename(next_episode.source) if next_episode.source else ""
            if not source_filename and next_episode.title:
                source_filename = next_episode.title[:30] + "..." if len(next_episode.title) > 30 else next_episode.title
            clip_info = ""
            if next_episode.clipping_status == "ready":
                clip_info = f" ✅ {next_episode.clip_count} clips ready"
            elif next_episode.clipping_status == "clipping":
                clip_info = " ⏳ clipping..."
            elif next_episode.clipping_status == "failed":
                clip_info = " ❌ clipping failed"
            current_episode_title = f"Next: Episode #{next_episode.position} ({source_filename}){clip_info}" if source_filename else f"Next: Episode #{next_episode.position}{clip_info}"
            episode_status = next_episode.clipping_status if next_episode.clipping_status != "pending" else next_episode.status
            total_clips = next_episode.clip_count
            current_clip = 0
        else:
            current_episode_title = "Queue Empty — Waiting for episodes"
            episode_status = "—"
            total_clips = None
            current_clip = None

    pending = db.query(Episode).filter(
        Episode.account_id == account.id,
        Episode.status == "pending",
    ).count()

    completed = db.query(Episode).filter(
        Episode.account_id == account.id,
        Episode.status == "done",
    ).count()

    next_post_time = None
    if state and state.next_post_at:
        next_post_time = state.next_post_at.replace(tzinfo=timezone.utc)

    cooldown_time = None
    if state and state.cooldown_until:
        cooldown_time = state.cooldown_until.replace(tzinfo=timezone.utc)

    return StatusResponse(
        account_id=account.id,
        account_status=account.status,
        scheduler_status=state.status if state else "idle",
        current_episode_title=current_episode_title,
        episode_status=episode_status,
        current_clip=current_clip,
        total_clips=total_clips,
        next_post_at=next_post_time,
        cooldown_until=cooldown_time,
        pending_episodes=pending,
        completed_episodes=completed,
    )


# ═══════════════════════════════════════════════════════════════════════════
# API: Global controls (pause/resume all + settings)
# ═══════════════════════════════════════════════════════════════════════════

@app.post("/api/pause-all")
async def api_pause_all(request: Request):
    """Pause every active account (also used by the system tray)."""
    _require_auth(request)
    from src.controls import pause_all
    count = pause_all()
    return {"detail": f"Paused {count} account(s)", "count": count}


@app.post("/api/resume-all")
async def api_resume_all(request: Request):
    """Resume every paused account (also used by the system tray)."""
    _require_auth(request)
    from src.controls import resume_all
    count = resume_all()
    return {"detail": f"Resumed {count} account(s)", "count": count}


@app.get("/api/logs/system")
async def api_system_logs(request: Request, lines: int = 400):
    """
    Return the tail of the global log file for the in-dashboard log viewer.

    Reads only the last chunk of the file so it stays cheap no matter how big
    the log grows.
    """
    _require_auth(request)
    from src.config import LOGS_DIR

    log_path = LOGS_DIR / "animereelbot.log"
    if not log_path.exists():
        return {"lines": [], "size": 0}

    lines = max(10, min(lines, 2000))
    max_bytes = 512 * 1024  # cap how much of the tail we read
    size = log_path.stat().st_size
    with open(log_path, "rb") as f:
        if size > max_bytes:
            f.seek(size - max_bytes)
            f.readline()  # drop the partial first line
        data = f.read().decode("utf-8", errors="replace")

    return {"lines": data.splitlines()[-lines:], "size": size}


@app.get("/api/integrations")
async def api_get_integrations(request: Request):
    """Return the Drive/shortener/Telegram integration config."""
    _require_auth(request)
    from src.integrations import load_config
    return load_config()


@app.post("/api/integrations")
async def api_save_integrations(request: Request):
    """Save the integration config (merged over existing)."""
    _require_auth(request)
    from src.integrations import load_config, save_config

    body = await request.json()
    cfg = load_config()
    for key, val in body.items():
        if isinstance(val, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(val)
        else:
            cfg[key] = val
    save_config(cfg)
    return {"detail": "Integration settings saved", "enabled": cfg.get("enabled", False)}


@app.post("/api/integrations/test/{service}")
async def api_test_integration(request: Request, service: str):
    """Test one integration (drive | telegram | shortener) using saved config."""
    _require_auth(request)
    from src.integrations import load_config, test_drive, test_telegram, test_shortener

    tests = {"drive": test_drive, "telegram": test_telegram, "shortener": test_shortener}
    fn = tests.get(service)
    if not fn:
        raise HTTPException(status_code=404, detail=f"Unknown test: {service}")
    ok, message = fn(load_config())
    return {"ok": ok, "message": message}


@app.get("/api/settings")
async def api_get_settings(request: Request):
    """Return app-level settings (auto-start state)."""
    _require_auth(request)
    from src import autostart
    return {
        "autostart_supported": autostart.is_supported(),
        "autostart_enabled": autostart.is_enabled(),
    }


@app.post("/api/settings/autostart")
async def api_set_autostart(request: Request):
    """Enable or disable launching the bot when the user logs in."""
    _require_auth(request)
    from src import autostart

    body = await request.json()
    enabled = bool(body.get("enabled", False))

    if not autostart.is_supported():
        raise HTTPException(status_code=400, detail="Auto-start is not supported on this platform")

    result = autostart.set_enabled(enabled)
    if result != enabled:
        raise HTTPException(
            status_code=500,
            detail=f"Could not {'enable' if enabled else 'disable'} auto-start (check logs)",
        )
    return {"detail": "Auto-start updated", "autostart_enabled": result}


# ═══════════════════════════════════════════════════════════════════════════
# API: Activity log
# ═══════════════════════════════════════════════════════════════════════════

@app.get("/api/accounts/{account_id}/logs", response_model=list[ActivityLogResponse])
async def api_account_logs(
    request: Request,
    account_id: str,
    db: Session = Depends(get_db_dependency),
):
    _require_auth(request)
    logs = db.query(ActivityLog).filter(
        ActivityLog.account_id == account_id
    ).order_by(ActivityLog.created_at.desc()).limit(20).all()
    return logs
