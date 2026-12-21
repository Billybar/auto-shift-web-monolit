# app/services/auth_service.py

import logging
import secrets
import smtplib
import string
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from sqlalchemy.orm import Session

from app.core import models, config
from app.core.rate_limit import SlidingWindowLimiter
from app.core.security import create_access_token, get_password_hash, verify_password

logger = logging.getLogger(__name__)

# Configurable constants
OTP_LENGTH = 6
OTP_EXPIRE_MINUTES = 15
# Wrong guesses of one code before it is cleared (a new code must be requested)
OTP_MAX_ATTEMPTS = 5
# New codes one email can get per day
OTP_REQUESTS_PER_DAY = 5
# Failed sign-ins of one email inside the window before /login answers 429
LOGIN_MAX_FAILURES = 10
LOGIN_WINDOW_SECONDS = 15 * 60

# Kept in memory: the app runs as a single uvicorn process (see app/core/rate_limit.py)
_otp_requests = SlidingWindowLimiter(OTP_REQUESTS_PER_DAY, 24 * 3600)
_login_failures = SlidingWindowLimiter(LOGIN_MAX_FAILURES, LOGIN_WINDOW_SECONDS)


def reset_rate_limits() -> None:
    """Forgets every OTP request and failed sign-in count (tests)."""
    _otp_requests.clear()
    _login_failures.clear()


def issue_token(user: models.User) -> dict:
    """
    Builds the JWT claims from the current DB state of the user and returns the token response.
    """
    token_data = {
        "sub": user.email,
        "role": user.role.value if user.role else "employee",
        "employee_id": user.employee_id,
        "organization_id": user.organization_id,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "ver": user.token_version or 0,
    }
    return {"access_token": create_access_token(data=token_data), "token_type": "bearer"}


def login_blocked(email: str) -> bool:
    """True when `email` has had LOGIN_MAX_FAILURES failed sign-ins in the last LOGIN_WINDOW_SECONDS."""
    return _login_failures.blocked(email)


def record_login_failure(email: str) -> None:
    """Counts one failed sign-in of `email`."""
    _login_failures.hit(email)


def clear_login_failures(email: str) -> None:
    """Forgets the failed sign-ins of `email` (after a successful one)."""
    _login_failures.reset(email)


def allow_otp_request(email: str) -> bool:
    """Counts one reset-code request of `email`; False when it has used up OTP_REQUESTS_PER_DAY."""
    return _otp_requests.hit(email)


def generate_otp() -> str:
    """Generates a secure, random numeric OTP."""
    alphabet = string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(OTP_LENGTH))


def create_password_reset_otp(db: Session, user: models.User) -> str:
    """
    Generates an OTP, saves its hash and expiration on the user (flushed, not committed)
    and returns the plain OTP (to be sent via email). A new code starts with no wrong guesses.
    """
    plain_otp = generate_otp()

    # Hashed like a password, so a DB leak doesn't reveal live codes
    user.reset_otp = get_password_hash(plain_otp)
    user.reset_otp_expires_at = datetime.now(timezone.utc) + timedelta(minutes=OTP_EXPIRE_MINUTES)
    user.reset_otp_attempts = 0
    db.flush()

    return plain_otp


def send_password_reset_email(email: str, otp: str) -> None:
    """
    Sends the email with the OTP over SMTP with STARTTLS. Logs neither the address nor the code.
    """
    msg = EmailMessage()
    msg["Subject"] = "Password Reset Request - AutoShift"
    msg["From"] = config.SENDER_EMAIL
    msg["To"] = email

    body = (
        f"Hello,\n\n"
        f"We received a request to reset your password for your AutoShift account.\n"
        f"Your password reset code is: {otp}\n\n"
        f"This code is valid for {OTP_EXPIRE_MINUTES} minutes.\n"
        f"If you did not request this, please ignore this email.\n\n"
        f"Best regards,\nThe AutoShift Team"
    )
    msg.set_content(body)

    try:
        with smtplib.SMTP(config.SMTP_SERVER, config.SMTP_PORT) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info("Sent password reset email")
    except Exception:
        logger.exception("Failed to send password reset email")


def _clear_otp(user: models.User) -> None:
    user.reset_otp = None
    user.reset_otp_expires_at = None
    user.reset_otp_attempts = 0


def verify_and_clear_otp(db: Session, user: models.User, plain_otp: str) -> bool:
    """
    Checks `plain_otp` against the user's live code (flushed, not committed).
    A right code is cleared so it can't be used again. A wrong one counts as an attempt,
    and the OTP_MAX_ATTEMPTS-th wrong guess clears the code, so even the right one fails after it.
    The caller commits either way, so the attempt count is kept.
    """
    if not user.reset_otp or not user.reset_otp_expires_at:
        return False

    if datetime.now(timezone.utc) > user.reset_otp_expires_at:
        return False

    if not verify_password(plain_otp, user.reset_otp):
        user.reset_otp_attempts = (user.reset_otp_attempts or 0) + 1
        if user.reset_otp_attempts >= OTP_MAX_ATTEMPTS:
            logger.warning("Password reset code cleared after %s wrong guesses for user_id=%s",
                           OTP_MAX_ATTEMPTS, user.id)
            _clear_otp(user)
        db.flush()
        return False

    _clear_otp(user)
    db.flush()
    return True
