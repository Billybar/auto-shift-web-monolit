# tests/api/test_endpoints_auth.py
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import get_current_scheduler_user
from app.core.enums import RoleEnum
from app.core.models import User, Organization, Client, Location
from app.core.config import ACCESS_TOKEN_EXPIRE_DAYS, ALGORITHM, SECRET_KEY
from app.core.security import create_access_token, get_password_hash
from app.services import auth_service
from main import app


def _create_user(db_session, email: str = "john@example.com", password: str = "secret123") -> User:
    user = User(
        email=email,
        first_name="John",
        last_name="Doe",
        hashed_password=get_password_hash(password),
        role=RoleEnum.EMPLOYEE,
    )
    db_session.add(user)
    db_session.commit()
    return user


def test_login_is_case_insensitive(client, db_session):
    """
    Login must find the user regardless of the casing or surrounding whitespace of the typed email.
    """
    _create_user(db_session)

    response = client.post(
        "/api/auth/login",
        data={"username": "  John@Example.COM ", "password": "secret123"},
    )

    assert response.status_code == 200
    assert "access_token" in response.json()


def test_forgot_password_is_case_insensitive(client, db_session, monkeypatch):
    """
    A mixed-case email in the forgot-password request must still match the stored user.
    """
    sent_to = []
    monkeypatch.setattr(auth_service, "send_password_reset_email", lambda email, otp: sent_to.append(email))
    user = _create_user(db_session)

    response = client.post("/api/auth/forgot-password", json={"email": "JOHN@example.com"})

    assert response.status_code == 200
    db_session.refresh(user)
    assert user.reset_otp is not None
    assert sent_to == ["john@example.com"]


def test_create_employee_lowercases_email_and_rejects_case_duplicates(client, db_session):
    """
    Employee creation stores the email lowercase, and a second email differing only by case is a duplicate.
    """
    app.dependency_overrides[get_current_scheduler_user] = lambda: User(
        id=999, email="admin@example.com", role=RoleEnum.ADMIN
    )

    org = Organization(name="Auth Org")
    db_session.add(org)
    db_session.flush()
    client_db = Client(name="Auth Client", organization_id=org.id)
    db_session.add(client_db)
    db_session.flush()
    location = Location(name="Auth Loc", client_id=client_db.id)
    db_session.add(location)
    db_session.commit()

    payload = {
        "location_id": location.id,
        "first_name": "John",
        "last_name": "Doe",
        "email": "John@Example.com",
        "password": "secret123",
    }
    first = client.post("/api/employees/", json=payload)
    second = client.post("/api/employees/", json={**payload, "email": "JOHN@example.com"})

    app.dependency_overrides.pop(get_current_scheduler_user, None)

    assert first.status_code == 201
    assert first.json()["user"]["email"] == "john@example.com"
    stored = db_session.execute(select(User.email)).scalars().all()
    assert stored == ["john@example.com"]

    assert second.status_code == 409
    assert second.json()["detail"] == "Email already registered"


def test_update_employee_rejects_email_of_another_user(client, db_session):
    """
    Changing an employee's email to one owned by another user (in any casing) is rejected with 409.
    """
    app.dependency_overrides[get_current_scheduler_user] = lambda: User(
        id=999, email="admin@example.com", role=RoleEnum.ADMIN
    )

    org = Organization(name="Auth Org")
    db_session.add(org)
    db_session.flush()
    client_db = Client(name="Auth Client", organization_id=org.id)
    db_session.add(client_db)
    db_session.flush()
    location = Location(name="Auth Loc", client_id=client_db.id)
    db_session.add(location)
    db_session.commit()

    payload = {
        "location_id": location.id,
        "first_name": "John",
        "last_name": "Doe",
        "email": "john@example.com",
        "password": "secret123",
    }
    first = client.post("/api/employees/", json=payload)
    second = client.post("/api/employees/", json={**payload, "email": "jane@example.com"})
    response = client.put(
        f"/api/employees/{second.json()['id']}",
        json={"location_id": location.id, "email": "JOHN@example.com"},
    )

    app.dependency_overrides.pop(get_current_scheduler_user, None)

    assert first.status_code == 201
    assert second.status_code == 201
    assert response.status_code == 409
    assert response.json()["detail"] == "Email already in use by another user"


def test_db_rejects_mixed_case_email(db_session):
    """
    The ck_users_email_lowercase constraint blocks writes that bypass the schemas.
    """
    with pytest.raises(IntegrityError):
        _create_user(db_session, email="Mixed@Example.com")
    db_session.rollback()


def _login(client, email: str = "john@example.com", password: str = "secret123") -> str:
    response = client.post("/api/auth/login", data={"username": email, "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]


def _refresh(client, token: str):
    return client.post("/api/auth/refresh", headers={"Authorization": f"Bearer {token}"})


def test_refresh_returns_new_token_with_fresh_claims(client, db_session):
    """
    Refresh issues a full-length token whose claims are rebuilt from the current DB state.
    """
    user = _create_user(db_session)
    token = _login(client)

    user.first_name = "Johnny"
    db_session.commit()

    response = _refresh(client, token)

    assert response.status_code == 200
    claims = jwt.decode(response.json()["access_token"], SECRET_KEY, algorithms=[ALGORITHM])
    assert claims["first_name"] == "Johnny"
    assert claims["ver"] == 0
    assert "iat" in claims
    expected_exp = (datetime.now(timezone.utc) + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)).timestamp()
    assert abs(claims["exp"] - expected_exp) < 60


def test_refresh_rejects_expired_token(client, db_session):
    """
    An expired token cannot be exchanged for a new one.
    """
    _create_user(db_session)
    token = create_access_token({"sub": "john@example.com", "ver": 0}, expires_delta=timedelta(seconds=-1))

    assert _refresh(client, token).status_code == 401


def test_token_without_ver_is_rejected(client, db_session):
    """
    Tokens issued before versioning (no 'ver' claim) are rejected, so those users log in once more.
    """
    _create_user(db_session)
    token = create_access_token({"sub": "john@example.com"})

    assert _refresh(client, token).status_code == 401


def test_password_reset_revokes_existing_tokens(client, db_session, monkeypatch):
    """
    Resetting the password bumps token_version, so tokens issued before the reset are rejected.
    """
    monkeypatch.setattr(auth_service, "send_password_reset_email", lambda email, otp: None)
    user = _create_user(db_session)
    old_token = _login(client)

    otp = auth_service.create_password_reset_otp(db_session, user)
    db_session.commit()
    response = client.post(
        "/api/auth/reset-password",
        json={"email": "john@example.com", "otp": otp, "new_password": "newsecret456"},
    )
    assert response.status_code == 200

    assert _refresh(client, old_token).status_code == 401
    new_token = _login(client, password="newsecret456")
    assert _refresh(client, new_token).status_code == 200


# --- Password-reset codes: wrong guesses, expiry, reuse, daily limit ---

@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """The OTP and login limiters live in memory for the whole process, so each test starts clean."""
    auth_service.reset_rate_limits()
    yield
    auth_service.reset_rate_limits()


def _wrong(otp: str) -> str:
    """A 6-digit code that is surely not `otp`."""
    return str((int(otp) + 1) % 10**6).zfill(6)


def _reset(client, otp: str, email: str = "john@example.com", new_password: str = "newsecret456"):
    return client.post(
        "/api/auth/reset-password",
        json={"email": email, "otp": otp, "new_password": new_password},
    )


def _issue_otp(db_session, user: User) -> str:
    otp = auth_service.create_password_reset_otp(db_session, user)
    db_session.commit()
    return otp


def test_wrong_otp_counts_an_attempt_and_the_right_one_still_works(client, db_session):
    """
    A wrong code is refused and counted, but leaves the code alive while under the limit.
    """
    user = _create_user(db_session)
    otp = _issue_otp(db_session, user)

    response = _reset(client, _wrong(otp))

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid OTP or expired."
    db_session.refresh(user)
    assert user.reset_otp_attempts == 1
    assert user.reset_otp is not None

    assert _reset(client, otp).status_code == 200
    db_session.refresh(user)
    assert user.reset_otp is None
    assert user.reset_otp_attempts == 0
    _login(client, password="newsecret456")


def test_otp_is_cleared_after_max_wrong_guesses(client, db_session):
    """
    After OTP_MAX_ATTEMPTS wrong guesses the code is gone, so even the right code fails.
    """
    user = _create_user(db_session)
    otp = _issue_otp(db_session, user)

    for _ in range(auth_service.OTP_MAX_ATTEMPTS):
        assert _reset(client, _wrong(otp)).status_code == 400

    db_session.refresh(user)
    assert user.reset_otp is None
    assert user.reset_otp_expires_at is None
    assert user.reset_otp_attempts == 0

    assert _reset(client, otp).status_code == 400
    # The password didn't change
    _login(client)


def test_expired_otp_is_refused(client, db_session):
    """A code past its expiry is refused, even when it is the right one."""
    user = _create_user(db_session)
    otp = _issue_otp(db_session, user)
    user.reset_otp_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    assert _reset(client, otp).status_code == 400
    _login(client)


def test_used_otp_cannot_be_used_again(client, db_session):
    """A code that reset the password once is refused the second time."""
    user = _create_user(db_session)
    otp = _issue_otp(db_session, user)

    assert _reset(client, otp).status_code == 200
    response = _reset(client, otp, new_password="another789")

    assert response.status_code == 400
    _login(client, password="newsecret456")


def test_new_otp_starts_with_no_wrong_guesses(client, db_session):
    """Requesting a new code sets the wrong-guess count back to 0."""
    user = _create_user(db_session)
    otp = _issue_otp(db_session, user)
    for _ in range(auth_service.OTP_MAX_ATTEMPTS - 1):
        _reset(client, _wrong(otp))
    db_session.refresh(user)
    assert user.reset_otp_attempts == auth_service.OTP_MAX_ATTEMPTS - 1

    new_otp = _issue_otp(db_session, user)

    assert user.reset_otp_attempts == 0
    assert _reset(client, _wrong(new_otp)).status_code == 400
    assert _reset(client, new_otp).status_code == 200


def test_reset_with_unknown_email_looks_like_a_wrong_code(client, db_session):
    """An unknown email gets the same 400 and detail as a wrong code, so it reveals nothing."""
    user = _create_user(db_session)
    otp = _issue_otp(db_session, user)

    unknown = _reset(client, otp, email="nobody@example.com")
    wrong = _reset(client, _wrong(otp))

    assert unknown.status_code == wrong.status_code == 400
    assert unknown.json() == wrong.json()


def test_forgot_password_with_unknown_email_sends_nothing(client, db_session, monkeypatch):
    """An unknown email gets the same message as a known one, and no email goes out."""
    sent_to = []
    monkeypatch.setattr(auth_service, "send_password_reset_email", lambda email, otp: sent_to.append(email))
    _create_user(db_session)

    known = client.post("/api/auth/forgot-password", json={"email": "john@example.com"})
    unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})

    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert sent_to == ["john@example.com"]


def test_forgot_password_stops_sending_after_daily_limit(client, db_session, monkeypatch):
    """
    Past OTP_REQUESTS_PER_DAY requests the answer is the same, but no code is made or sent
    and the live code stays valid.
    """
    sent = []
    monkeypatch.setattr(auth_service, "send_password_reset_email", lambda email, otp: sent.append(otp))
    user = _create_user(db_session)

    for _ in range(auth_service.OTP_REQUESTS_PER_DAY):
        assert client.post("/api/auth/forgot-password", json={"email": "john@example.com"}).status_code == 200
    db_session.refresh(user)
    live_hash = user.reset_otp
    first_answer = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"}).json()

    response = client.post("/api/auth/forgot-password", json={"email": "john@example.com"})

    assert response.status_code == 200
    assert response.json() == first_answer
    assert len(sent) == auth_service.OTP_REQUESTS_PER_DAY
    db_session.refresh(user)
    assert user.reset_otp == live_hash
    assert _reset(client, sent[-1]).status_code == 200


# --- Failed sign-ins ---

def _login_response(client, email: str = "john@example.com", password: str = "secret123"):
    return client.post("/api/auth/login", data={"username": email, "password": password})


def test_wrong_password_gets_401(client, db_session):
    """A wrong password under the limit gets the usual 401."""
    _create_user(db_session)

    response = _login_response(client, password="wrong-pass")

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"


def test_login_is_blocked_after_max_failures(client, db_session):
    """
    After LOGIN_MAX_FAILURES wrong passwords the account answers 429, even to the right password.
    """
    _create_user(db_session)
    for _ in range(auth_service.LOGIN_MAX_FAILURES):
        assert _login_response(client, password="wrong-pass").status_code == 401

    response = _login_response(client)

    assert response.status_code == 429
    assert response.json()["code"] == "auth_rate_limited"
    # The block is per account, whatever the casing the email is typed in
    assert _login_response(client, email="JOHN@example.com").status_code == 429


def test_successful_login_clears_the_failure_count(client, db_session):
    """A successful sign-in forgets the earlier failures, so they don't add up toward a block."""
    _create_user(db_session)
    for _ in range(auth_service.LOGIN_MAX_FAILURES - 1):
        _login_response(client, password="wrong-pass")
    _login(client)

    for _ in range(auth_service.LOGIN_MAX_FAILURES - 1):
        assert _login_response(client, password="wrong-pass").status_code == 401
    assert _login_response(client).status_code == 200


def test_blocked_account_does_not_block_others(client, db_session):
    """One account's failures don't block another account."""
    _create_user(db_session)
    _create_user(db_session, email="jane@example.com")
    for _ in range(auth_service.LOGIN_MAX_FAILURES):
        _login_response(client, password="wrong-pass")

    assert _login_response(client).status_code == 429
    assert _login_response(client, email="jane@example.com").status_code == 200
