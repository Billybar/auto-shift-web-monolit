"""
Syncs a week of constraints straight from an external system, with the login the scheduler saved
(no exported file). Yalam only for now: its API gives the constraints as JSON (app/integrations).

The flow: the scheduler saves their Yalam login (checked by signing in), picks which Yalam unit the
location imports, then syncs a week. A sync signs in, reads the unit's constraints and absences, and
writes them like a file import (constraints_import_service.import_parsed_constraints).
Services flush; the endpoint commits. One exception: before calling Yalam, which can take a minute,
the read transaction is ended, so the request doesn't hold a pooled DB connection while it waits.
"""
import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Deque, Dict, Iterator, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.credentials_crypto import UnreadableSecret, decrypt_secret, encrypt_secret
from app.core.enums import ConstraintSource, ErrorCode
from app.core.errors import AppError
from app.core.models import ExternalAccount, Location, User
from app.integrations.yalam_client import YalamClient, YalamUnit, YalamUnitOption
from app.parsers.yalam_parser import parse_yalam_json
from app.services import constraints_import_service, default_constraints_service

logger = logging.getLogger(__name__)

# Every save, units listing and sync is a real Yalam sign-in. A cap per user keeps the server from being
# used to guess passwords or to lock out a Yalam account (and keeps Yalam from blocking our IP).
YALAM_SIGN_INS_PER_WINDOW = 10
YALAM_SIGN_IN_WINDOW_SECONDS = 15 * 60

# Sign-in times per user id. In memory: the app runs as a single process (like the demo's per-IP limit)
_sign_ins_by_user: Dict[int, Deque[float]] = defaultdict(deque)
_sign_ins_lock = threading.Lock()


def _take_sign_in_quota(user: User) -> None:
    """Records a Yalam sign-in by the user; refuses with 429 when they used up the window's quota."""
    now = time.monotonic()
    with _sign_ins_lock:
        recent = _sign_ins_by_user[user.id]
        while recent and now - recent[0] > YALAM_SIGN_IN_WINDOW_SECONDS:
            recent.popleft()
        if len(recent) >= YALAM_SIGN_INS_PER_WINDOW:
            logger.warning(f"User {user.id} reached the Yalam sign-in limit")
            raise AppError(
                ErrorCode.EXTERNAL_RATE_LIMITED,
                "Too many Yalam sign-ins; try again in a few minutes",
                status_code=429,
            )
        recent.append(now)


def _end_read_transaction(db: Session) -> None:
    """
    Ends the session's transaction before a slow call to Yalam, which returns its connection to the pool.
    Nothing has been written yet at this point (a commit, so rows a caller flushed aren't thrown away);
    loaded objects reload on their next access, and the writes after the call are one new transaction.
    """
    db.commit()


@contextmanager
def yalam_session(db: Session, user: User, username: str, password: str) -> Iterator[YalamClient]:
    """
    A Yalam client signed in with the login. Counts against the user's sign-in quota, failed or not.
    Ends the DB read transaction first (see _end_read_transaction).
    """
    _take_sign_in_quota(user)
    _end_read_transaction(db)
    with YalamClient() as yalam:
        yalam.login(username, password)
        yield yalam


def _require_supported(source: ConstraintSource) -> None:
    if source != ConstraintSource.YALAM:
        raise AppError(
            ErrorCode.IMPORT_SOURCE_NOT_SUPPORTED,
            f"Syncing from '{source.value}' is not supported yet",
        )


def get_account(db: Session, user: User, source: ConstraintSource) -> Optional[ExternalAccount]:
    """The user's saved login to the system, if any."""
    return db.execute(
        select(ExternalAccount).where(ExternalAccount.user_id == user.id, ExternalAccount.source == source)
    ).scalar_one_or_none()


def list_accounts(db: Session, user: User) -> List[ExternalAccount]:
    """The user's saved logins (only their own)."""
    return list(db.execute(
        select(ExternalAccount).where(ExternalAccount.user_id == user.id).order_by(ExternalAccount.source)
    ).scalars())


def save_account(db: Session, user: User, source: ConstraintSource, username: str, password: str) -> ExternalAccount:
    """
    Signs in to the system with the login, and saves it (encrypted) only if that works; replaces the
    user's earlier login to the system. Flushes.
    """
    _require_supported(source)
    username = username.strip()
    with yalam_session(db, user, username, password):
        pass  # Signing in is the check

    account = get_account(db, user, source)
    if account is None:
        account = ExternalAccount(user_id=user.id, source=source)
        db.add(account)
    account.username = username
    account.password_encrypted = encrypt_secret(password)
    db.flush()
    logger.info(f"User {user.id} connected a {source.value} account")
    return account


def delete_account(db: Session, user: User, source: ConstraintSource) -> None:
    """Forgets the user's login to the system (nothing happens when there is none). Flushes."""
    account = get_account(db, user, source)
    if account is not None:
        db.delete(account)
        db.flush()
        logger.info(f"User {user.id} disconnected their {source.value} account")


def require_account(db: Session, user: User, source: ConstraintSource) -> tuple:
    """The saved login and its decrypted password; refuses when there is none, or it can't be read."""
    account = get_account(db, user, source)
    if account is None:
        raise AppError(
            ErrorCode.EXTERNAL_ACCOUNT_MISSING,
            f"No saved {source.value} account; connect one first",
            status_code=409,
        )
    try:
        return account, decrypt_secret(account.password_encrypted)
    except UnreadableSecret:
        # The encryption key changed since it was saved
        logger.warning(f"The saved {source.value} password of user {user.id} can't be decrypted")
        raise AppError(
            ErrorCode.EXTERNAL_ACCOUNT_MISSING,
            f"The saved {source.value} account can't be read; connect it again",
            status_code=409,
        )


def list_yalam_units(db: Session, user: User) -> List[YalamUnitOption]:
    """The Yalam units the user's saved login can see."""
    account, password = require_account(db, user, ConstraintSource.YALAM)
    with yalam_session(db, user, account.username, password) as yalam:
        return yalam.list_units()


def yalam_unit_of(location: Location) -> Optional[YalamUnit]:
    """The Yalam unit the location imports, or None when it wasn't picked yet."""
    ids = (location.yalam_customer_id, location.yalam_branch_id, location.yalam_comp_id)
    return YalamUnit(*ids) if all(i is not None for i in ids) else None


def require_yalam_unit(location: Location) -> YalamUnit:
    """The location's Yalam unit; refuses with 409 when it wasn't picked yet."""
    unit = yalam_unit_of(location)
    if unit is None:
        raise AppError(
            ErrorCode.EXTERNAL_UNIT_NOT_SET,
            "Pick the Yalam unit of this location first",
            status_code=409,
        )
    return unit


def set_yalam_unit(db: Session, location: Location, unit: YalamUnit) -> None:
    """Sets the Yalam unit the location imports. Flushes."""
    location.yalam_customer_id = unit.customer_id
    location.yalam_branch_id = unit.branch_id
    location.yalam_comp_id = unit.comp_id
    db.flush()


def sync_week(
        db: Session, user: User, source: ConstraintSource, location: Location, start_of_week: date
) -> dict:
    """
    Imports the week (its Sunday is taken from start_of_week) from the system into the location, with
    the user's saved login. Returns the same result as a file import. Flushes; the caller commits.
    """
    _require_supported(source)
    start_of_week = default_constraints_service.week_start_of(start_of_week)

    unit = require_yalam_unit(location)
    account, password = require_account(db, user, source)
    location_id = location.id

    with yalam_session(db, user, account.username, password) as yalam:
        employees = yalam.fetch_constraints(unit, start_of_week)
        absences = yalam.fetch_absences(unit, start_of_week)

    try:
        parsed = parse_yalam_json(employees, absences, start_of_week)
    except Exception as e:
        # Yalam answered, but not in the shape we know
        logger.exception(f"Failed to read the Yalam constraints for location {location_id}")
        raise AppError(
            ErrorCode.EXTERNAL_FETCH_FAILED, "Yalam's constraints have an unexpected shape", status_code=502,
        ) from e

    logger.info(f"Syncing week {start_of_week} of location {location_id} from Yalam for user {user.id}")
    result = constraints_import_service.import_parsed_constraints(
        db, ConstraintSource.YALAM, parsed, None, start_of_week, location_id
    )
    # Read again: the account may have been disconnected while Yalam answered
    account = get_account(db, user, source)
    if account is not None:
        account.last_synced_at = datetime.now(timezone.utc)
    db.flush()
    return result
