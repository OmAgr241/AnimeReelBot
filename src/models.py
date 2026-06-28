"""
AnimeReelBot — SQLAlchemy ORM models and Pydantic schemas.

Defines the 4 core tables (accounts, episodes, clips, scheduler_state)
and the API request/response schemas.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Optional, List

from sqlalchemy import (
    Column, String, Integer, Text, Float, DateTime, ForeignKey,
    func,
)
from sqlalchemy.orm import DeclarativeBase, relationship

from pydantic import BaseModel, Field

from src.config import DEFAULT_PINNED_COMMENT


# ═══════════════════════════════════════════════════════════════════════════
# SQLAlchemy ORM Models
# ═══════════════════════════════════════════════════════════════════════════

class Base(DeclarativeBase):
    """Base class for all ORM models."""
    pass


class Account(Base):
    __tablename__ = "accounts"

    id = Column(String, primary_key=True)                # e.g. 'naruto_clips'
    username = Column(String, nullable=False)
    password = Column(String)                             # encrypted at rest
    totp_secret = Column(String)                          # for 2FA
    anime_name = Column(String, nullable=False)           # e.g. 'Naruto Shippuden'
    watermark_text = Column(String)                       # default: @{username}
    hashtags = Column(Text, default="[]")                 # JSON array
    interval_minutes = Column(Integer, default=20)
    cooldown_hours = Column(Float, default=12.0)
    clip_min_duration = Column(Integer, default=60)       # seconds
    clip_max_duration = Column(Integer, default=120)      # seconds
    skip_seconds_min = Column(Integer, default=20)        # randomized skip range
    skip_seconds_max = Column(Integer, default=30)
    status = Column(String, default="active")             # active | paused | error
    default_title = Column(Text)                           # reusable caption template
    pinned_comment = Column(Text, default=DEFAULT_PINNED_COMMENT)  # newline-separated variants, rotated+pinned on each reel ('' disables)
    session_data = Column(Text)                           # cached instagrapi session JSON
    created_at = Column(DateTime, default=func.now())

    # Relationships
    episodes = relationship("Episode", back_populates="account", cascade="all, delete-orphan")
    scheduler_state = relationship("SchedulerState", back_populates="account", uselist=False,
                                   cascade="all, delete-orphan")

    @property
    def hashtags_list(self) -> List[str]:
        """Parse hashtags JSON into a Python list."""
        try:
            return json.loads(self.hashtags) if self.hashtags else []
        except (json.JSONDecodeError, TypeError):
            return []

    @hashtags_list.setter
    def hashtags_list(self, value: List[str]):
        self.hashtags = json.dumps(value)

    @property
    def effective_watermark(self) -> str:
        return self.watermark_text or f"@{self.username}"


class Episode(Base):
    __tablename__ = "episodes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String, ForeignKey("accounts.id"), nullable=False)
    source = Column(Text, nullable=False)                 # URL or local file path
    source_type = Column(String, default="url")           # 'url' | 'local'
    title = Column(Text, nullable=False)                  # caption line for clips
    position = Column(Integer, nullable=False)             # queue order
    status = Column(String, default="pending")            # pending|downloading|clipping|posting|done|failed
    clipping_status = Column(String, default="pending")   # pending|clipping|ready|failed
    clip_count = Column(Integer)                          # total clips generated
    scheduled_start_at = Column(DateTime)                 # user-set: when to start uploading clips
    estimated_end_at = Column(DateTime)                   # auto-calculated: when last clip will finish
    error_message = Column(Text)                          # last error if failed
    drive_link = Column(Text)                             # Google Drive shareable link (full episode)
    short_link = Column(Text)                             # monetized shortened link
    tg_published_at = Column(DateTime)                    # when the Telegram post went out (guards re-posts)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    # Relationships
    account = relationship("Account", back_populates="episodes")
    clips = relationship("Clip", back_populates="episode", cascade="all, delete-orphan")


class Clip(Base):
    __tablename__ = "clips"

    id = Column(Integer, primary_key=True, autoincrement=True)
    episode_id = Column(Integer, ForeignKey("episodes.id"), nullable=False)
    account_id = Column(String, nullable=False)
    filepath = Column(Text, nullable=False)
    sequence = Column(Integer, nullable=False)            # 1, 2, 3... (PART N)
    duration = Column(Float, nullable=False)              # actual duration in seconds
    caption = Column(Text, nullable=False)                # pre-generated full caption
    status = Column(String, default="pending")            # pending | posted | failed
    posted_at = Column(DateTime)
    ig_media_id = Column(String)                          # returned by IG on success
    retry_count = Column(Integer, default=0)
    scheduled_at = Column(DateTime)                       # absolute timestamp for posting

    # Relationships
    episode = relationship("Episode", back_populates="clips")


class SchedulerState(Base):
    __tablename__ = "scheduler_state"

    account_id = Column(String, ForeignKey("accounts.id"), primary_key=True)
    current_episode_id = Column(Integer, ForeignKey("episodes.id"))
    current_clip_seq = Column(Integer)                    # last posted clip sequence
    cooldown_until = Column(DateTime)                     # NULL if not in cooldown
    last_post_at = Column(DateTime)
    next_post_at = Column(DateTime)                       # absolute timestamp
    status = Column(String, default="idle")               # idle | posting | cooldown | error | catching_up

    # Relationships
    account = relationship("Account", back_populates="scheduler_state")


# ═══════════════════════════════════════════════════════════════════════════
# Activity Log (for dashboard)
# ═══════════════════════════════════════════════════════════════════════════

class ActivityLog(Base):
    __tablename__ = "activity_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String, ForeignKey("accounts.id"))
    event_type = Column(String, nullable=False)           # download|clip|post|error|info
    message = Column(Text, nullable=False)
    created_at = Column(DateTime, default=func.now())


# ═══════════════════════════════════════════════════════════════════════════
# Pydantic Schemas (API request/response)
# ═══════════════════════════════════════════════════════════════════════════

class AccountCreate(BaseModel):
    id: str = Field(..., description="Unique account identifier, e.g. 'naruto_clips'")
    username: str
    password: str
    totp_secret: Optional[str] = None
    anime_name: str
    watermark_text: Optional[str] = None
    hashtags: List[str] = Field(default_factory=list)
    interval_minutes: int = 20
    cooldown_hours: float = 12.0
    clip_min_duration: int = 60
    clip_max_duration: int = 120
    skip_seconds_min: int = 20
    skip_seconds_max: int = 30
    default_title: Optional[str] = None
    pinned_comment: Optional[str] = DEFAULT_PINNED_COMMENT


class AccountUpdate(BaseModel):
    anime_name: Optional[str] = None
    watermark_text: Optional[str] = None
    hashtags: Optional[List[str]] = None
    interval_minutes: Optional[int] = None
    cooldown_hours: Optional[float] = None
    clip_min_duration: Optional[int] = None
    clip_max_duration: Optional[int] = None
    skip_seconds_min: Optional[int] = None
    skip_seconds_max: Optional[int] = None
    password: Optional[str] = None
    totp_secret: Optional[str] = None
    default_title: Optional[str] = None
    pinned_comment: Optional[str] = None


class AccountResponse(BaseModel):
    id: str
    username: str
    anime_name: str
    watermark_text: Optional[str]
    hashtags: List[str]
    interval_minutes: int
    cooldown_hours: float
    clip_min_duration: int
    clip_max_duration: int
    skip_seconds_min: int
    skip_seconds_max: int
    status: str
    default_title: Optional[str] = None
    pinned_comment: Optional[str] = None
    created_at: Optional[datetime]

    class Config:
        from_attributes = True


class EpisodeCreate(BaseModel):
    source: str = Field(..., description="URL or local file path")
    source_type: str = Field(default="url", description="'url' or 'local'")
    title: str
    scheduled_start_at: Optional[str] = Field(default=None, description="ISO datetime for when to start uploading clips")


class EpisodeScheduleUpdate(BaseModel):
    """For setting/updating the upload start time of an episode."""
    scheduled_start_at: str = Field(..., description="ISO datetime for when to start uploading clips")


class BulkEpisodeCreate(BaseModel):
    """For bulk import: list of 'source | title' lines."""
    entries: str = Field(..., description="Newline-separated 'URL_OR_PATH | Title' lines")


class BulkEpisodeItem(BaseModel):
    """Single episode in a bulk add v2 request."""
    source: str
    source_type: str = "local"
    title: str
    scheduled_start_at: Optional[str] = None


class BulkEpisodeCreateV2(BaseModel):
    """For drag-and-drop bulk import: structured JSON array of episodes."""
    episodes: List[BulkEpisodeItem]


class DefaultTitleUpdate(BaseModel):
    """For saving/updating the default title for an account."""
    default_title: str


class PinnedCommentUpdate(BaseModel):
    """For saving/updating the auto-pinned comment for an account (empty disables)."""
    pinned_comment: str


class EpisodeResponse(BaseModel):
    id: int
    account_id: str
    source: str
    source_type: str
    title: str
    position: int
    status: str
    clipping_status: Optional[str] = None
    clip_count: Optional[int]
    scheduled_start_at: Optional[datetime] = None
    estimated_end_at: Optional[datetime] = None
    error_message: Optional[str]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class ClipResponse(BaseModel):
    id: int
    episode_id: int
    sequence: int
    duration: float
    caption: str
    status: str
    posted_at: Optional[datetime]
    ig_media_id: Optional[str]
    retry_count: int
    scheduled_at: Optional[datetime]

    class Config:
        from_attributes = True


class StatusResponse(BaseModel):
    """Per-account live status."""
    account_id: str
    account_status: str
    scheduler_status: str
    current_episode_title: Optional[str]
    episode_status: Optional[str] = None
    current_clip: Optional[int]
    total_clips: Optional[int]
    next_post_at: Optional[datetime]
    cooldown_until: Optional[datetime]
    pending_episodes: int
    completed_episodes: int


class GlobalStatusResponse(BaseModel):
    """Overview of all accounts."""
    accounts: List[StatusResponse]


class ActivityLogResponse(BaseModel):
    event_type: str
    message: str
    created_at: Optional[datetime]

    class Config:
        from_attributes = True
