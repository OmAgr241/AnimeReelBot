"""
AnimeReelBot — Database engine, session management, and initialization.
"""

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, Session

from src.config import DB_PATH, ensure_dirs
from src.models import Base


# ---------------------------------------------------------------------------
# Engine & session factory
# ---------------------------------------------------------------------------

def _get_engine():
    """Create the SQLAlchemy engine with WAL mode for better concurrency."""
    ensure_dirs()
    engine = create_engine(
        f"sqlite:///{DB_PATH}",
        echo=False,
        connect_args={"check_same_thread": False},  # needed for multi-thread access
    )

    # Enable WAL mode for better concurrent read/write performance
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


_engine = _get_engine()
SessionLocal = sessionmaker(bind=_engine, autocommit=False, autoflush=False)


# ---------------------------------------------------------------------------
# Database initialization
# ---------------------------------------------------------------------------

def init_db():
    """Create all tables if they don't exist, then apply any pending migrations."""
    Base.metadata.create_all(bind=_engine)
    _migrate_db()


def _migrate_db():
    """Add columns that may be missing in existing databases (lightweight migration)."""
    import sqlite3
    conn = sqlite3.connect(str(DB_PATH))
    cursor = conn.cursor()

    # Get existing columns for episodes table
    cursor.execute("PRAGMA table_info(episodes)")
    episode_columns = {row[1] for row in cursor.fetchall()}

    # Get existing columns for accounts table
    cursor.execute("PRAGMA table_info(accounts)")
    account_columns = {row[1] for row in cursor.fetchall()}

    migrations = [
        ("episodes", "clipping_status", "TEXT DEFAULT 'pending'", episode_columns),
        ("episodes", "scheduled_start_at", "DATETIME", episode_columns),
        ("episodes", "estimated_end_at", "DATETIME", episode_columns),
        ("episodes", "drive_link", "TEXT", episode_columns),
        ("episodes", "short_link", "TEXT", episode_columns),
        ("episodes", "tg_published_at", "DATETIME", episode_columns),
        ("accounts", "default_title", "TEXT", account_columns),
        ("accounts", "pinned_comment", "TEXT DEFAULT 'Check my bio for full episodes 🔗'", account_columns),
    ]

    for table, column, col_type, existing in migrations:
        if column not in existing:
            try:
                cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
            except sqlite3.OperationalError:
                pass  # Column already exists

    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Session helpers
# ---------------------------------------------------------------------------

def get_db() -> Session:
    """
    Get a database session. Use as a context manager or manually close.

    Usage:
        db = get_db()
        try:
            ...
        finally:
            db.close()
    """
    return SessionLocal()


def get_db_dependency():
    """
    FastAPI dependency that yields a session and auto-closes it.

    Usage in FastAPI:
        @app.get("/items")
        def list_items(db: Session = Depends(get_db_dependency)):
            ...
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_engine():
    """Return the SQLAlchemy engine (for APScheduler job store, etc.)."""
    return _engine
