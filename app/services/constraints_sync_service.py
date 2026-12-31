"""
Syncs a week of constraints straight from an external system, with the login the scheduler saved
(no exported file). Yalam only for now: its API gives the constraints as JSON (app/integrations).

The flow: the scheduler saves their Yalam login (checked by signing in), picks which Yalam unit the
location imports, then syncs a week. A sync signs in, reads the unit's constraints and absences, and
writes them like a file import (constraints_import_service.import_parsed_constraints).
Services flush; the endpoint commits. One exception: before calling Yalam, which can take a minute,
the read transaction is ended, so the request doesn't hold a pooled DB connection while it waits.

Yalam texts a code to the user's phone at every sign-in, so signing in takes two requests (start_sign_in,
finish_sign_in) and the signed-in session is reused by all the user's next calls until Yalam ends it
(yalam_session). A call that finds no session is refused with EXTERNAL_CODE_REQUIRED; it never sends a
text by itself, because the web reads the units whenever a dialog opens.
"""
import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Deque, Dict, Iterator, List, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.credentials_crypto import UnreadableSecret, decrypt_secret, encrypt_secret
from app.core.enums import ConstraintSource, ErrorCode
from app.core.errors import AppError
from app.core.models import ExternalAccount, Location, User
from app.integrations.yalam_client import YalamClient, YalamPendingSignIn, YalamUnit, YalamUnitOption
from app.parsers.yalam_parser import parse_yalam_json, yalam_json_long_shifts, yalam_json_names
from app.services import constraints_import_service, default_constraints_service

logger = logging.getLogger(__name__)

# A cap per user on real Yalam sign-ins (a reused session isn't one) keeps the server from being used to
# guess passwords or to lock out a Yalam account (and keeps Yalam from blocking our IP).
YALAM_SIGN_INS_PER_WINDOW = 10
YALAM_SIGN_IN_WINDOW_SECONDS = 15 * 60

# Sign-in times per user id. In memory: the app runs as a single process (like the demo's per-IP limit)
_sign_ins_by_user: Dict[int, Deque[float]] = defaultdict(deque)
_sign_ins_lock = threading.Lock()

# How long after its sign-in a Yalam session is reused. Yalam's own limit isn't known; when it ends one
# earlier, the next call finds out.
YALAM_SESSION_REUSE_SECONDS = 12 * 60 * 60

# How long a sign-in waits for its SMS code, and how many codes can be tried on it
YALAM_CODE_WAIT_SECONDS = 5 * 60
YALAM_MAX_CODE_TRIES = 5


@dataclass(frozen=True)
class _SavedSession:
    username: str
    cookies: httpx.Cookies = field(repr=False)  # As secret as the password
    signed_in_at: float


@dataclass
class _WaitingSignIn:
    """A sign-in that waits for its SMS code."""
    username: str
    # Only for a login that isn't saved yet: it is saved once the code works
    new_password: Optional[str] = field(repr=False)
    pending: YalamPendingSignIn
    cookies: httpx.Cookies = field(repr=False)
    started_at: float
    tries: int = 0


@dataclass(frozen=True)
class SignInResult:
    """What a sign-in led to: the connected account, or the phone (masked) that was sent a code."""
    account: Optional[ExternalAccount] = None
    code_sent_to: Optional[str] = None


# The last Yalam session, and the sign-in waiting for a code, per user id. In memory only, never in the DB
_sessions_by_user: Dict[int, _SavedSession] = {}
_waiting_by_user: Dict[int, _WaitingSignIn] = {}
_sessions_lock = threading.Lock()


def _is_reusable(saved: Optional[_SavedSession], username: str) -> bool:
    """Whether it is a recent session of this Yalam login."""
    return (
        saved is not None and saved.username == username
        and time.monotonic() - saved.signed_in_at < YALAM_SESSION_REUSE_SECONDS
    )


def _replace_session(user_id: int, expected: Optional[_SavedSession], new: Optional[_SavedSession]) -> None:
    """
    Stores the user's session (None forgets it), only if `expected` is still the stored one: a slow call
    must not overwrite the session of a sign-in, or bring one back after a disconnect, that came meanwhile.
    """
    with _sessions_lock:
        if _sessions_by_user.get(user_id) is not expected:
            return
        if new is None:
            _sessions_by_user.pop(user_id, None)
        else:
            _sessions_by_user[user_id] = new


def _take_sign_in_quota(user_id: int) -> None:
    """Records a Yalam sign-in by the user; refuses with 429 when they used up the window's quota."""
    now = time.monotonic()
    with _sign_ins_lock:
        recent = _sign_ins_by_user[user_id]
        while recent and now - recent[0] > YALAM_SIGN_IN_WINDOW_SECONDS:
            recent.popleft()
        if len(recent) >= YALAM_SIGN_INS_PER_WINDOW:
            logger.warning(f"User {user_id} reached the Yalam sign-in limit")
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


def _code_required() -> AppError:
    return AppError(
        ErrorCode.EXTERNAL_CODE_REQUIRED, "Yalam needs a new sign-in with an SMS code", status_code=409,
    )


@contextmanager
def yalam_session(db: Session, user: User, username: str, password: str) -> Iterator[YalamClient]:
    """
    A Yalam client signed in with the saved login. It goes on with the user's session of that login when
    there is one. Otherwise, or when Yalam has ended it, it signs in with the password, which counts
    against the user's sign-in quota; when Yalam wants a code too, it raises EXTERNAL_CODE_REQUIRED and no
    SMS is sent. Ends the DB read transaction first (see _end_read_transaction).

    The session outlives a failed call: only Yalam ending it costs the user another code.
    """
    user_id = user.id  # Read before the transaction ends: reading it later would open a new one
    stored = _sessions_by_user.get(user_id)
    reusable = _is_reusable(stored, username)
    # When the session this client is in was signed in; None while it isn't in one
    signed_in_at = stored.signed_in_at if reusable else None

    _end_read_transaction(db)
    with YalamClient() as yalam:
        def sign_in() -> None:
            nonlocal stored, signed_in_at
            signed_in_at = None
            _replace_session(user_id, stored, None)
            stored = None
            _take_sign_in_quota(user_id)
            if yalam.login(username, password) is not None:
                raise _code_required()
            signed_in_at = time.monotonic()

        try:
            if reusable:
                yalam.resume_session(stored.cookies, renew=sign_in)
            else:
                sign_in()
            yield yalam
        finally:
            if signed_in_at is not None:
                _replace_session(user_id, stored, _SavedSession(username, yalam.session_cookies(), signed_in_at))


def _start_sign_in(db: Session, user_id: int, username: str, password: str, is_new: bool) -> Optional[str]:
    """
    Signs in to Yalam, and has it text a code when it wants one. Returns the masked phone the code went to,
    or None when no code was needed and the session is ready. Replaces a sign-in that was still waiting.
    """
    _take_sign_in_quota(user_id)
    _end_read_transaction(db)
    with YalamClient() as yalam:
        pending = yalam.login(username, password)
        if pending is not None:
            yalam.send_sms_code(pending)
        cookies = yalam.session_cookies()

    now = time.monotonic()
    with _sessions_lock:
        _forget_old_waiting(now)
        if pending is None:
            _waiting_by_user.pop(user_id, None)
            _sessions_by_user[user_id] = _SavedSession(username, cookies, now)
            return None
        _waiting_by_user[user_id] = _WaitingSignIn(
            username=username, new_password=password if is_new else None, pending=pending, cookies=cookies,
            started_at=now,
        )
    return pending.masked_phone


def _forget_old_waiting(now: float) -> None:
    """Drops every user's expired sign-ins, so no password stays in memory. Call with _sessions_lock held."""
    for user_id in [u for u, w in _waiting_by_user.items() if now - w.started_at >= YALAM_CODE_WAIT_SECONDS]:
        del _waiting_by_user[user_id]


def _take_waiting_try(user_id: int) -> _WaitingSignIn:
    """The user's waiting sign-in, with one more try counted; refuses when there is none, or no tries are left."""
    with _sessions_lock:
        _forget_old_waiting(time.monotonic())
        waiting = _waiting_by_user.get(user_id)
        if waiting is not None and waiting.tries >= YALAM_MAX_CODE_TRIES:
            del _waiting_by_user[user_id]
            waiting = None
        if waiting is None:
            raise AppError(
                ErrorCode.EXTERNAL_CODE_EXPIRED, "No sign-in is waiting for this code; ask for a new one",
                status_code=409,
            )
        waiting.tries += 1
        return waiting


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


def save_account(db: Session, user: User, source: ConstraintSource, username: str, password: str) -> SignInResult:
    """
    Signs in to the system with the login, and saves it (encrypted) only once that works; replaces the
    user's earlier login to the system. When Yalam texts a code, nothing is saved until finish_sign_in.
    Flushes.
    """
    _require_supported(source)
    username = username.strip()
    code_sent_to = _start_sign_in(db, user.id, username, password, is_new=True)
    if code_sent_to is not None:
        return SignInResult(code_sent_to=code_sent_to)
    return SignInResult(account=_store_account(db, user, source, username, password))


def send_code(db: Session, user: User) -> SignInResult:
    """Signs in to Yalam again with the saved login, which texts a new code (unless Yalam wants none)."""
    account, password = require_account(db, user, ConstraintSource.YALAM)
    code_sent_to = _start_sign_in(db, user.id, account.username, password, is_new=False)
    if code_sent_to is not None:
        return SignInResult(code_sent_to=code_sent_to)
    return SignInResult(account=_connected_account(db, user))


def finish_sign_in(db: Session, user: User, code: str) -> ExternalAccount:
    """
    Completes the user's waiting sign-in with the code from the SMS: keeps its session, and saves the login
    when it is a new one. Flushes.
    """
    user_id = user.id
    waiting = _take_waiting_try(user_id)
    _end_read_transaction(db)
    with YalamClient() as yalam:
        yalam.resume_session(waiting.cookies)
        yalam.verify_sms_code(waiting.pending, code)
        session = _SavedSession(waiting.username, yalam.session_cookies(), time.monotonic())

    with _sessions_lock:
        if _waiting_by_user.get(user_id) is not waiting:
            # Disconnected, or another sign-in started, while Yalam checked the code
            raise AppError(
                ErrorCode.EXTERNAL_CODE_EXPIRED, "Another sign-in replaced this one", status_code=409,
            )
        del _waiting_by_user[user_id]
        _sessions_by_user[user_id] = session

    if waiting.new_password is None:
        return _connected_account(db, user)
    return _store_account(db, user, ConstraintSource.YALAM, waiting.username, waiting.new_password)


def _connected_account(db: Session, user: User) -> ExternalAccount:
    """The saved Yalam login after signing in with it; it may have been disconnected meanwhile."""
    account, _ = require_account(db, user, ConstraintSource.YALAM)
    return account


def _store_account(
        db: Session, user: User, source: ConstraintSource, username: str, password: str,
) -> ExternalAccount:
    """Saves a login that works, in place of the user's earlier one. Flushes."""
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
    """
    Forgets the user's login to the system, its session and a sign-in waiting for a code (nothing happens
    when there is none). Flushes.
    """
    if source == ConstraintSource.YALAM:
        with _sessions_lock:
            _sessions_by_user.pop(user.id, None)
            _waiting_by_user.pop(user.id, None)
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
        long_shifts = yalam_json_long_shifts(employees)
        names = yalam_json_names(employees)
    except Exception as e:
        # Yalam answered, but not in the shape we know
        logger.exception(f"Failed to read the Yalam constraints for location {location_id}")
        raise AppError(
            ErrorCode.EXTERNAL_FETCH_FAILED, "Yalam's constraints have an unexpected shape", status_code=502,
        ) from e

    logger.info(f"Syncing week {start_of_week} of location {location_id} from Yalam for user {user.id}")
    result = constraints_import_service.import_parsed_constraints(
        db, ConstraintSource.YALAM, parsed, None, start_of_week, location_id, names, long_shifts
    )
    # Read again: the account may have been disconnected while Yalam answered
    account = get_account(db, user, source)
    if account is not None:
        account.last_synced_at = datetime.now(timezone.utc)
    db.flush()
    return result
