from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.database import get_db
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.core.models import User
from app.core.schemas import (
    Token, ForgotPasswordRequest, ResetPasswordRequest, MessageResponse, normalize_email,
)
from app.core.security import verify_password, get_password_hash
from app.services import auth_service

import logging
logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/login", response_model=Token)
def login_for_access_token(
        db: Session = Depends(get_db),
        form_data: OAuth2PasswordRequestForm = Depends()
):
    """
    OAuth2 compatible token login, get an access token for future requests.
    """
    # 1. Find the user in the database by email (using SQLAlchemy 2.0 syntax)
    # The OAuth2 standard forces the field name 'username' from the client, but it contains the email.
    # It bypasses the Pydantic schemas, so normalize it here to match the stored lowercase form.
    email = normalize_email(form_data.username)

    # Too many failures on this account: refuse before checking, so guessing gets nowhere.
    # Counted per email (not per IP), so it holds whatever proxy is in front of the app.
    if auth_service.login_blocked(email):
        logger.warning("Login refused: too many failed sign-ins")
        raise AppError(
            ErrorCode.AUTH_RATE_LIMITED,
            "Too many failed sign-ins, try again later",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )

    stmt = select(User).where(User.email == email)
    user = db.execute(stmt).scalar_one_or_none()

    # 2. Verify user exists and password is correct (bcrypt is slow, so verify only once)
    if not user:
        logger.warning("Login failed: unknown email")
        password_ok = False
    else:
        password_ok = verify_password(form_data.password, str(user.hashed_password))
        if not password_ok:
            logger.warning("Login failed: wrong password for user_id=%s", user.id)

    if not password_ok:
        auth_service.record_login_failure(email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password", # Updated error message for accuracy
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 3. Generate the token
    auth_service.clear_login_failures(email)
    return auth_service.issue_token(user)


@router.post("/refresh", response_model=Token)
def refresh_access_token(current_user: User = Depends(get_current_user)):
    """
    Exchanges a still-valid token for a fresh one (sliding session).
    Claims are rebuilt from the DB, so name and role changes reach the client.
    """
    return auth_service.issue_token(current_user)


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    background_tasks: BackgroundTasks, # To send email asynchronously
    db: Session = Depends(get_db)
) -> MessageResponse:
    """
    Emails a 6-digit password-reset OTP in the background.
    Always returns the same message, so callers can't tell which emails are registered.
    """
    # Find user by email
    stmt = select(User).where(User.email == payload.email)
    user = db.execute(stmt).scalar_one_or_none()

    # If user exists, generate OTP and schedule email, up to OTP_REQUESTS_PER_DAY a day.
    # Over the limit the live code stays as it is and the answer is the same.
    if user:
        if auth_service.allow_otp_request(user.email):
            otp = auth_service.create_password_reset_otp(db, user)
            db.commit()
            background_tasks.add_task(auth_service.send_password_reset_email, user.email, otp)
        else:
            logger.warning("Password reset code not sent: daily limit reached for user_id=%s", user.id)

    # Always return the same response for security parity (prevent email enumeration)
    return MessageResponse(
        message="If that email address is in our database, we will send you an email to reset your password."
    )


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db)
) -> MessageResponse:
    """
    Verifies the OTP and sets the new password.
    Bumps token_version so every token issued before the reset stops working.
    """
    # Find user by email
    stmt = select(User).where(User.email == payload.email)
    user = db.execute(stmt).scalar_one_or_none()

    if not user:
        # Generic error to avoid exposing user existence
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid OTP or expired."
        )
    
    # Verify OTP using our service
    is_valid = auth_service.verify_and_clear_otp(db, user, payload.otp)
    
    if not is_valid:
        # Keep the wrong guess counted (or the code cleared) before refusing
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid OTP or expired."
        )
    
    # Update password and invalidate every token issued before the reset
    user.hashed_password = get_password_hash(payload.new_password)
    user.token_version = (user.token_version or 0) + 1
    db.commit()

    return MessageResponse(message="Password has been reset successfully.")