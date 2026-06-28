"""
AnimeReelBot — Account manager.

CRUD operations for Instagram accounts with password encryption at rest.
"""

import hashlib
import json
import logging
import os
import platform
from typing import List, Optional

from cryptography.fernet import Fernet
from sqlalchemy.orm import Session

from src.models import Account, SchedulerState, AccountCreate, AccountUpdate

logger = logging.getLogger("animereelbot.account_manager")


# ═══════════════════════════════════════════════════════════════════════════
# Encryption (Fernet with machine-derived key)
# ═══════════════════════════════════════════════════════════════════════════

import base64


def _load_or_create_key() -> bytes:
    """
    Load (or generate once) the password-encryption key from data/secret.key.

    The key is stored alongside the database so it stays stable across every
    way the bot is launched — source, the PyInstaller exe, or after moving the
    folder. The previous scheme derived the key from this file's path, which
    silently broke under PyInstaller (the code runs from a randomized temp dir),
    making stored passwords undecryptable. A persistent key file avoids that.
    """
    from src.config import DATA_DIR

    key_path = DATA_DIR / "secret.key"
    if key_path.exists():
        return key_path.read_bytes()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    key_path.write_bytes(key)
    try:
        os.chmod(key_path, 0o600)  # owner-only where supported
    except OSError:
        pass
    logger.info(f"Generated new password-encryption key: {key_path}")
    return key


def _legacy_key() -> bytes:
    """
    Pre-1.0 key derivation (machine node + this file's path). Kept ONLY so that
    passwords encrypted by older *source* runs can still be decrypted and then
    re-encrypted with the persistent key (see migrate_password_encryption()).
    """
    machine_id = f"{platform.node()}-{os.path.abspath(__file__)}-animereelbot-salt"
    return base64.urlsafe_b64encode(hashlib.sha256(machine_id.encode()).digest())


_fernet = Fernet(_load_or_create_key())
_legacy_fernet = Fernet(_legacy_key())


def encrypt_password(password: str) -> str:
    """Encrypt a password for storage (persistent key)."""
    return _fernet.encrypt(password.encode()).decode()


def decrypt_password(encrypted: str) -> str:
    """Decrypt a stored password, trying the current key then the legacy key."""
    for fernet in (_fernet, _legacy_fernet):
        try:
            return fernet.decrypt(encrypted.encode()).decode()
        except Exception:
            continue
    logger.warning("Failed to decrypt password — re-enter it in the dashboard")
    return ""


def migrate_password_encryption(db: Session) -> int:
    """
    Re-encrypt any account passwords still using the legacy key with the current
    persistent key. Safe to run repeatedly. Returns the number migrated.

    Must be run from source (where the legacy key is reproducible) — that's why
    it's invoked at startup in main.py before the scheduler begins.
    """
    migrated = 0
    for account in db.query(Account).all():
        if not account.password:
            continue
        # Already on the current key?
        try:
            _fernet.decrypt(account.password.encode())
            continue
        except Exception:
            pass
        # Recover via legacy key and re-encrypt with the current key.
        try:
            plain = _legacy_fernet.decrypt(account.password.encode()).decode()
        except Exception:
            continue  # can't recover (e.g. running frozen) — needs manual re-entry
        account.password = encrypt_password(plain)
        migrated += 1
    if migrated:
        db.commit()
        logger.info(f"Migrated {migrated} account password(s) to the persistent key")
    return migrated


# ═══════════════════════════════════════════════════════════════════════════
# CRUD Operations
# ═══════════════════════════════════════════════════════════════════════════

def create_account(db: Session, data: AccountCreate) -> Account:
    """Create a new account with encrypted password."""
    account = Account(
        id=data.id,
        username=data.username,
        password=encrypt_password(data.password),
        totp_secret=data.totp_secret,
        anime_name=data.anime_name,
        watermark_text=data.watermark_text,
        hashtags=json.dumps(data.hashtags),
        interval_minutes=data.interval_minutes,
        cooldown_hours=data.cooldown_hours,
        clip_min_duration=data.clip_min_duration,
        clip_max_duration=data.clip_max_duration,
        skip_seconds_min=data.skip_seconds_min,
        skip_seconds_max=data.skip_seconds_max,
        default_title=data.default_title,
        pinned_comment=data.pinned_comment,
    )

    # Create associated scheduler state
    scheduler_state = SchedulerState(account_id=data.id)

    db.add(account)
    db.add(scheduler_state)
    db.commit()
    db.refresh(account)

    logger.info(f"Account created: {data.id} (@{data.username})")
    return account


def get_account(db: Session, account_id: str) -> Optional[Account]:
    """Get an account by ID."""
    return db.query(Account).filter(Account.id == account_id).first()


def get_account_password(account: Account) -> str:
    """Get the decrypted password for an account."""
    return decrypt_password(account.password) if account.password else ""


def list_accounts(db: Session) -> List[Account]:
    """List all accounts."""
    return db.query(Account).order_by(Account.created_at).all()


def update_account(db: Session, account_id: str, data: AccountUpdate) -> Optional[Account]:
    """Update account settings."""
    account = get_account(db, account_id)
    if not account:
        return None

    update_data = data.model_dump(exclude_unset=True)

    # Encrypt password if being updated
    if "password" in update_data and update_data["password"]:
        update_data["password"] = encrypt_password(update_data["password"])

    # Convert hashtags list to JSON
    if "hashtags" in update_data and update_data["hashtags"] is not None:
        update_data["hashtags"] = json.dumps(update_data["hashtags"])

    for key, value in update_data.items():
        setattr(account, key, value)

    db.commit()
    db.refresh(account)

    logger.info(f"Account updated: {account_id}")
    return account


def delete_account(db: Session, account_id: str) -> bool:
    """Delete an account and all associated data."""
    account = get_account(db, account_id)
    if not account:
        return False

    # Delete activity logs first to satisfy foreign key constraint
    from src.models import ActivityLog
    db.query(ActivityLog).filter(ActivityLog.account_id == account_id).delete()

    # Clear current_episode_id in SchedulerState to prevent cross-table foreign key errors
    if account.scheduler_state:
        account.scheduler_state.current_episode_id = None
        db.flush()

    db.delete(account)
    db.commit()

    logger.info(f"Account deleted: {account_id}")
    return True


def pause_account(db: Session, account_id: str) -> bool:
    """Pause an account."""
    account = get_account(db, account_id)
    if not account:
        return False

    account.status = "paused"
    db.commit()
    logger.info(f"Account paused: {account_id}")
    return True


def resume_account(db: Session, account_id: str) -> bool:
    """Resume a paused account."""
    account = get_account(db, account_id)
    if not account:
        return False

    account.status = "active"
    db.commit()
    logger.info(f"Account resumed: {account_id}")
    return True
