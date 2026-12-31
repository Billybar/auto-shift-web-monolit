"""The constraints sync from Yalam: saved logins, the location's Yalam unit, and the sync itself."""
import datetime

import pytest
from sqlalchemy import select

from app.core import config
from app.core.credentials_crypto import decrypt_secret, encrypt_secret
from app.core.enums import ConstraintSource, ErrorCode
from app.core.errors import AppError
from app.core.models import (
    EmployeeDefaultLongShift, ExternalAccount, Location, User, WeeklyConstraint, WeeklyLongShift, WeeklyNote,
)
from app.services import constraints_sync_service, default_constraints_service
from main import app
from tests.factories import employee_user, login_as, make_employee, make_location, make_shift
from tests.fake_yalam import MASKED_PHONE, PASSWORD, SMS_CODE, USERNAME, FakeYalam, reset_yalam_sessions

WEEK = datetime.date(2026, 11, 29)  # A Sunday
UNIT = {"customer_id": 1021, "branch_id": 1276, "comp_id": 18496}


@pytest.fixture
def yalam(monkeypatch):
    """Every Yalam session of the sync service talks to a fake Yalam."""
    fake = FakeYalam()
    monkeypatch.setattr(constraints_sync_service, "YalamClient", fake.client)
    return fake


@pytest.fixture(autouse=True)
def _clear_overrides():
    reset_yalam_sessions()
    yield
    app.dependency_overrides.clear()
    reset_yalam_sessions()


def _scheduler(db, locations=(), email="sched@test.com") -> User:
    """A stored scheduler (saved logins reference the user row)."""
    user = User(
        email=email, first_name="S", last_name="C", hashed_password="x", role="scheduler", locations=list(locations),
    )
    db.add(user)
    db.flush()
    return user


def _account(db, user, username=USERNAME, password=PASSWORD) -> ExternalAccount:
    account = ExternalAccount(
        user_id=user.id, source="yalam", username=username, password_encrypted=encrypt_secret(password),
    )
    db.add(account)
    db.flush()
    return account


def _with_unit(location: Location) -> Location:
    location.yalam_customer_id, location.yalam_branch_id, location.yalam_comp_id = 1021, 1276, 18496
    return location


def _employee_row(code, emp_id, requests=(), fixed=()):
    return {
        "EmpUniqID": emp_id, "Name": "עובד", "Code": code,
        "requests": [{"dayIndex": d, "timeZone": z, "requestType": t, "requestNote": None} for d, z, t in requests],
        "fixed": [{"dayType": d, "timeZone": z, "note": None} for d, z in fixed],
        "params": {},
    }


# --- Saved logins ---

def test_saving_a_login_checks_it_and_stores_the_password_encrypted(client, db_session, yalam):
    user = _scheduler(db_session)
    db_session.commit()
    login_as(app, user)

    response = client.put("/api/external-accounts/yalam", json={"username": f" {USERNAME} ", "password": PASSWORD})

    assert response.status_code == 200
    assert response.json() == {
        "account": {"source": "yalam", "username": USERNAME, "last_synced_at": None}, "code_sent_to": None,
    }
    assert PASSWORD not in response.text
    account = db_session.execute(select(ExternalAccount)).scalar_one()
    assert account.password_encrypted != PASSWORD
    assert decrypt_secret(account.password_encrypted) == PASSWORD
    assert len(yalam.requests_to("/login")) == 1


def test_a_wrong_login_is_refused_and_not_saved(client, db_session, yalam):
    user = _scheduler(db_session)
    db_session.commit()
    login_as(app, user)

    response = client.put("/api/external-accounts/yalam", json={"username": USERNAME, "password": "wrong"})

    assert response.status_code == 400
    assert response.json()["code"] == "external_login_failed"
    assert db_session.execute(select(ExternalAccount)).first() is None


def test_a_login_that_cannot_get_an_sms_is_refused(client, db_session, yalam):
    yalam.two_factor = True
    user = _scheduler(db_session)
    db_session.commit()
    login_as(app, user)

    response = client.put("/api/external-accounts/yalam", json={"username": USERNAME, "password": PASSWORD})

    assert response.json()["code"] == "external_two_factor"


def test_saving_again_replaces_the_login(client, db_session, yalam):
    user = _scheduler(db_session)
    _account(db_session, user, username="old", password="old-password")
    db_session.commit()
    login_as(app, user)

    client.put("/api/external-accounts/yalam", json={"username": USERNAME, "password": PASSWORD})

    account = db_session.execute(select(ExternalAccount)).scalar_one()
    db_session.refresh(account)
    assert (account.username, decrypt_secret(account.password_encrypted)) == (USERNAME, PASSWORD)


def test_users_list_and_delete_only_their_own_login(client, db_session, yalam):
    user = _scheduler(db_session)
    other = _scheduler(db_session, email="other@test.com")
    _account(db_session, user)
    _account(db_session, other, username="someone-else")
    db_session.commit()
    login_as(app, user)

    listed = client.get("/api/external-accounts/")
    deleted = client.delete("/api/external-accounts/yalam")

    assert listed.status_code == 200
    assert listed.json() == [{"source": "yalam", "username": USERNAME, "last_synced_at": None}]
    assert "password" not in listed.text
    assert deleted.status_code == 204
    remaining = db_session.execute(select(ExternalAccount.user_id)).scalars().all()
    assert remaining == [other.id]


def test_mishmarot_logins_are_not_supported_yet(client, db_session, yalam):
    user = _scheduler(db_session)
    db_session.commit()
    login_as(app, user)

    response = client.put("/api/external-accounts/mishmarot", json={"username": "u", "password": "p"})

    assert response.json()["code"] == "import_source_not_supported"
    assert yalam.requests == []


# --- Yalam units ---

def test_units_lists_what_the_saved_login_sees(client, db_session, yalam):
    user = _scheduler(db_session)
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)

    response = client.get("/api/external-accounts/yalam/units")

    assert response.status_code == 200
    assert response.json()[0] == {
        **UNIT, "customer_name": "לקוח", "branch_name": "סניף", "comp_name": "יחידה א",
    }
    assert len(response.json()) == 2


def test_units_without_a_saved_login_is_refused(client, db_session, yalam):
    user = _scheduler(db_session)
    db_session.commit()
    login_as(app, user)

    response = client.get("/api/external-accounts/yalam/units")

    assert response.status_code == 409
    assert response.json()["code"] == "external_account_missing"


def test_setting_the_yalam_unit_of_a_location(client, db_session):
    location = make_location(db_session)
    user = _scheduler(db_session, [location])
    db_session.commit()
    login_as(app, user)

    response = client.put(f"/api/locations/{location.id}/yalam-unit", json=UNIT)

    assert response.status_code == 200
    body = response.json()
    assert (body["yalam_customer_id"], body["yalam_branch_id"], body["yalam_comp_id"]) == (1021, 1276, 18496)


def test_setting_the_yalam_unit_of_a_location_out_of_scope_is_404(client, db_session):
    mine, theirs = make_location(db_session, "Mine"), make_location(db_session, "Theirs")
    user = _scheduler(db_session, [mine])
    db_session.commit()
    login_as(app, user)

    response = client.put(f"/api/locations/{theirs.id}/yalam-unit", json=UNIT)

    assert response.status_code == 404
    db_session.refresh(theirs)
    assert theirs.yalam_comp_id is None


# --- The sync ---

def test_sync_imports_the_week_with_absences_and_reports_unlinked_codes(client, db_session, yalam):
    location = _with_unit(make_location(db_session))
    morning = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    evening = make_shift(db_session, location, "ערב", "15:00", "23:00")
    night = make_shift(db_session, location, "לילה", "23:00", "07:00")
    employee = make_employee(db_session, location)
    employee.yalam_id = "90001"
    # Linked, with a login, and nothing marked in Yalam
    idle = make_employee(db_session, location)
    idle.yalam_id = "90003"
    employee_user(db_session, idle)
    user = _scheduler(db_session, [location])
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)

    yalam.employees = [
        # Sunday morning cannot, Sunday noon wants, Monday evening fixed
        _employee_row("90001", 1001, requests=[(1, 1, 2), (1, 2, 1)], fixed=[(2, 3)]),
        _employee_row("90002", 1002, requests=[(1, 1, 2)]),
        _employee_row("90003", 1003),
    ]
    # Away on Wednesday
    yalam.absences = [{"EmpUniqID": 1001, "StartDate": "2026-12-02T00:00:00.000Z",
                       "EndDate": "2026-12-02T00:00:00.000Z", "Kind": "ח", "Caption": ""}]

    # Any date of the week syncs that week
    response = client.post("/api/constraints/import-sync", json={
        "source": "yalam", "location_id": location.id, "start_of_week": "2026-12-01",
    })

    assert response.status_code == 200
    assert response.json() == {
        "status": "success", "source": "yalam", "processed_employees_count": 2,
        "imported_notes_count": 0, "missing_employees": [{"external_id": "90002", "name": "עובד"}],
        # Named as in AutoShift (their login), not as in Yalam
        "no_constraints_employees": [{"employee_id": idle.id, "name": "W K"}],
        "department": None,
        "unrecognized_cells": 0,
    }
    stored = {
        (row.group_id, row.date, row.constraint_type.value)
        for row in db_session.execute(select(WeeklyConstraint)).scalars()
    }
    wednesday = WEEK + datetime.timedelta(days=3)
    m, e, n = morning.constraint_group_id, evening.constraint_group_id, night.constraint_group_id
    assert stored == {
        (m, WEEK, "cannot_work"), (e, WEEK, "prefer_to"),
        (n, WEEK + datetime.timedelta(days=1), "cannot_work"),
        (m, wednesday, "cannot_work"), (e, wednesday, "cannot_work"), (n, wednesday, "cannot_work"),
    }
    # The week counts as submitted, like a file import
    assert db_session.execute(select(WeeklyNote.week_start_date)).scalars().all() == [WEEK, WEEK]
    assert yalam.requests_to("/constraints-overview")[0].url.params["fromDate"] == "2026-11-29T00:00:00.000Z"
    account = db_session.execute(select(ExternalAccount)).scalar_one()
    db_session.refresh(account)
    assert account.last_synced_at is not None


def test_sync_replaces_the_long_shifts_of_the_week(client, db_session, yalam):
    """
    Yalam's "can work long" marks replace the week's saved and default ones, on every row of the slot's
    category. A cell that a fixed constraint or an absence blocks gets none, and other weeks stay.
    """
    location = _with_unit(make_location(db_session))
    morning = make_shift(db_session, location, "בוקר", "07:00", "15:00").constraint_group_id
    second_morning = make_shift(db_session, location, "בוקר 2", "08:00", "16:00").constraint_group_id
    night = make_shift(db_session, location, "לילה", "23:00", "07:00").constraint_group_id
    marked, cleared, on_defaults = (make_employee(db_session, location) for _ in range(3))
    marked.yalam_id, cleared.yalam_id, on_defaults.yalam_id = "90001", "90002", "90003"
    week = default_constraints_service.week_start_of(datetime.date.today()) + datetime.timedelta(days=7)
    next_week = week + datetime.timedelta(days=7)
    db_session.add_all([
        WeeklyLongShift(employee_id=marked.id, group_id=night, date=week + datetime.timedelta(days=5)),
        WeeklyLongShift(employee_id=cleared.id, group_id=night, date=week),
        WeeklyLongShift(employee_id=cleared.id, group_id=night, date=next_week),
        EmployeeDefaultLongShift(employee_id=on_defaults.id, group_id=morning, day_of_week=1),
    ])
    user = _scheduler(db_session, [location])
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)

    yalam.employees = [
        # Long: Sunday morning, Monday night (fixed), Tuesday night (absent)
        _employee_row("90001", 1001, requests=[(1, 1, 3), (2, 3, 3), (3, 3, 3)], fixed=[(2, 3)]),
        _employee_row("90002", 1002, requests=[(1, 1, 2)]),
        _employee_row("90003", 1003, requests=[(4, 3, 3)]),  # Only a long mark: they did submit
    ]
    tuesday = f"{week + datetime.timedelta(days=2)}T00:00:00.000Z"
    yalam.absences = [{"EmpUniqID": 1001, "StartDate": tuesday, "EndDate": tuesday, "Kind": "ח", "Caption": ""}]

    response = client.post("/api/constraints/import-sync", json={
        "source": "yalam", "location_id": location.id, "start_of_week": str(week),
    })

    assert response.status_code == 200
    assert response.json()["no_constraints_employees"] == []
    stored = {
        (row.employee_id, row.group_id, row.date)
        for row in db_session.execute(select(WeeklyLongShift)).scalars()
    }
    assert stored == {
        (marked.id, morning, week), (marked.id, second_morning, week),
        (cleared.id, night, next_week),
        (on_defaults.id, night, week + datetime.timedelta(days=3)),
    }


def test_no_db_transaction_is_open_while_yalam_answers(client, db_session, yalam):
    """A save, a units listing and a sync end their read transaction before calling Yalam, and still write."""
    location = _with_unit(make_location(db_session))
    make_shift(db_session, location, "בוקר", "07:00", "15:00")
    employee = make_employee(db_session, location)
    employee.yalam_id = "90001"
    user = _scheduler(db_session, [location])
    db_session.commit()
    login_as(app, user)
    yalam.employees = [_employee_row("90001", 1001, requests=[(1, 1, 2)])]
    seen = []
    yalam.on_request = lambda: seen.append(db_session.in_transaction())

    assert client.put("/api/external-accounts/yalam", json={"username": USERNAME, "password": PASSWORD}).status_code == 200
    assert client.get("/api/external-accounts/yalam/units").status_code == 200
    response = client.post("/api/constraints/import-sync", json={
        "source": "yalam", "location_id": location.id, "start_of_week": str(WEEK),
    })

    assert response.status_code == 200
    assert seen and not any(seen)
    assert len(db_session.execute(select(WeeklyConstraint)).scalars().all()) == 1
    account = db_session.execute(select(ExternalAccount)).scalar_one()
    db_session.refresh(account)
    assert account.last_synced_at is not None


def test_sync_without_a_unit_or_a_login_is_refused(client, db_session, yalam):
    location = make_location(db_session)
    make_shift(db_session, location)
    user = _scheduler(db_session, [location])
    db_session.commit()
    login_as(app, user)
    payload = {"source": "yalam", "location_id": location.id, "start_of_week": str(WEEK)}

    no_unit = client.post("/api/constraints/import-sync", json=payload)
    _with_unit(location)
    db_session.commit()
    no_login = client.post("/api/constraints/import-sync", json=payload)

    assert (no_unit.status_code, no_unit.json()["code"]) == (409, "external_unit_not_set")
    assert (no_login.status_code, no_login.json()["code"]) == (409, "external_account_missing")
    assert yalam.requests == []


def test_sync_with_a_password_changed_in_yalam_asks_to_reconnect(client, db_session, yalam):
    location = _with_unit(make_location(db_session))
    make_shift(db_session, location)
    user = _scheduler(db_session, [location])
    _account(db_session, user, password="an-old-password")
    db_session.commit()
    login_as(app, user)

    response = client.post("/api/constraints/import-sync", json={
        "source": "yalam", "location_id": location.id, "start_of_week": str(WEEK),
    })

    assert (response.status_code, response.json()["code"]) == (400, "external_login_failed")


def test_sync_of_a_location_out_of_scope_is_404(client, db_session, yalam):
    mine, theirs = make_location(db_session, "Mine"), _with_unit(make_location(db_session, "Theirs"))
    user = _scheduler(db_session, [mine])
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)

    response = client.post("/api/constraints/import-sync", json={
        "source": "yalam", "location_id": theirs.id, "start_of_week": str(WEEK),
    })

    assert response.status_code == 404
    assert yalam.requests == []


def test_sync_when_yalam_is_down_reports_a_fetch_failure(client, db_session, yalam):
    location = _with_unit(make_location(db_session))
    make_shift(db_session, location)
    user = _scheduler(db_session, [location])
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)
    yalam.employees = {"error": "maintenance"}

    response = client.post("/api/constraints/import-sync", json={
        "source": "yalam", "location_id": location.id, "start_of_week": str(WEEK),
    })

    assert (response.status_code, response.json()["code"]) == (502, "external_fetch_failed")
    assert db_session.execute(select(WeeklyConstraint)).first() is None


# --- Sign-in limit ---

def test_yalam_sign_ins_are_limited_per_user(client, db_session, yalam, monkeypatch):
    """Saves (even refused ones), units listings and syncs share one quota; past it Yalam isn't contacted."""
    monkeypatch.setattr(constraints_sync_service, "YALAM_SESSION_REUSE_SECONDS", 0)  # Every call signs in
    monkeypatch.setattr(constraints_sync_service, "YALAM_SIGN_INS_PER_WINDOW", 3)
    location = _with_unit(make_location(db_session))
    make_shift(db_session, location)
    user = _scheduler(db_session, [location])
    other = _scheduler(db_session, [location], email="other@test.com")
    _account(db_session, other)
    db_session.commit()
    login_as(app, user)
    sync = {"source": "yalam", "location_id": location.id, "start_of_week": str(WEEK)}

    assert client.put("/api/external-accounts/yalam", json={"username": USERNAME, "password": "wrong"}).status_code == 400
    assert client.put("/api/external-accounts/yalam", json={"username": USERNAME, "password": PASSWORD}).status_code == 200
    assert client.get("/api/external-accounts/yalam/units").status_code == 200
    logins = len(yalam.requests_to("/login"))

    refused = [client.get("/api/external-accounts/yalam/units"), client.post("/api/constraints/import-sync", json=sync)]

    assert [(r.status_code, r.json()["code"]) for r in refused] == [(429, "external_rate_limited")] * 2
    assert len(yalam.requests_to("/login")) == logins

    # Another user has their own quota
    login_as(app, other)
    assert client.get("/api/external-accounts/yalam/units").status_code == 200


def test_the_sign_in_quota_frees_up_after_the_window(db_session, yalam, monkeypatch):
    monkeypatch.setattr(constraints_sync_service, "YALAM_SIGN_INS_PER_WINDOW", 1)
    user = _scheduler(db_session)

    constraints_sync_service.save_account(db_session, user, ConstraintSource.YALAM, USERNAME, PASSWORD)
    with pytest.raises(AppError) as refused:
        constraints_sync_service.save_account(db_session, user, ConstraintSource.YALAM, USERNAME, PASSWORD)
    assert refused.value.code == ErrorCode.EXTERNAL_RATE_LIMITED

    # The window passes: the recorded sign-in is now older than it
    constraints_sync_service._sign_ins_by_user[user.id][0] -= constraints_sync_service.YALAM_SIGN_IN_WINDOW_SECONDS + 1
    constraints_sync_service.save_account(db_session, user, ConstraintSource.YALAM, USERNAME, PASSWORD)


# --- Session reuse ---

def test_calls_in_a_row_share_one_yalam_sign_in(client, db_session, yalam):
    user = _scheduler(db_session)
    db_session.commit()
    login_as(app, user)

    client.put("/api/external-accounts/yalam", json={"username": USERNAME, "password": PASSWORD})
    listings = [client.get("/api/external-accounts/yalam/units") for _ in range(3)]

    assert [r.status_code for r in listings] == [200] * 3
    assert len(yalam.requests_to("/login")) == 1


def test_an_old_session_is_not_reused(client, db_session, yalam, monkeypatch):
    user = _scheduler(db_session)
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)

    client.get("/api/external-accounts/yalam/units")
    monkeypatch.setattr(constraints_sync_service, "YALAM_SESSION_REUSE_SECONDS", 0)
    client.get("/api/external-accounts/yalam/units")

    assert len(yalam.requests_to("/login")) == 2


def test_a_session_yalam_ended_is_renewed_once(client, db_session, yalam):
    user = _scheduler(db_session)
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)
    client.get("/api/external-accounts/yalam/units")
    seen = []
    yalam.on_request = lambda: seen.append(db_session.in_transaction())

    yalam.end_sessions()
    renewed = client.get("/api/external-accounts/yalam/units")
    again = client.get("/api/external-accounts/yalam/units")

    assert (renewed.status_code, again.status_code) == (200, 200)
    assert len(yalam.requests_to("/login")) == 2
    assert not any(seen)  # The renewal doesn't open a DB transaction either


def test_renewing_a_session_counts_against_the_quota(client, db_session, yalam, monkeypatch):
    monkeypatch.setattr(constraints_sync_service, "YALAM_SIGN_INS_PER_WINDOW", 1)
    user = _scheduler(db_session)
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)
    client.get("/api/external-accounts/yalam/units")

    yalam.end_sessions()
    response = client.get("/api/external-accounts/yalam/units")

    assert (response.status_code, response.json()["code"]) == (429, "external_rate_limited")
    assert len(yalam.requests_to("/login")) == 1


def test_users_never_share_a_session(client, db_session, yalam):
    user, other = _scheduler(db_session), _scheduler(db_session, email="other@test.com")
    _account(db_session, user)
    _account(db_session, other, password="wrong")
    db_session.commit()

    login_as(app, user)
    assert client.get("/api/external-accounts/yalam/units").status_code == 200
    # Same Yalam username, but this user's password is wrong: the first user's session must not let them in
    login_as(app, other)
    assert client.get("/api/external-accounts/yalam/units").json()["code"] == "external_login_failed"


def test_saving_a_login_always_checks_the_password(client, db_session, yalam):
    user = _scheduler(db_session)
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)
    client.get("/api/external-accounts/yalam/units")

    refused = client.put("/api/external-accounts/yalam", json={"username": USERNAME, "password": "wrong"})

    assert refused.json()["code"] == "external_login_failed"
    # The saved login is still the good one, and so is its session
    assert client.get("/api/external-accounts/yalam/units").status_code == 200
    assert len(yalam.requests_to("/login")) == 2


def test_disconnecting_forgets_the_session(client, db_session, yalam):
    user = _scheduler(db_session)
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)
    client.get("/api/external-accounts/yalam/units")
    assert constraints_sync_service._sessions_by_user

    client.delete("/api/external-accounts/yalam")

    assert not constraints_sync_service._sessions_by_user


def test_a_failed_call_keeps_the_session(client, db_session, yalam):
    """A new sign-in costs an SMS code, so only Yalam ending the session forgets it."""
    user = _scheduler(db_session)
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)
    client.get("/api/external-accounts/yalam/units")
    customers, yalam.customers = yalam.customers, {"error": "maintenance"}

    assert client.get("/api/external-accounts/yalam/units").status_code == 502
    yalam.customers = customers

    assert client.get("/api/external-accounts/yalam/units").status_code == 200
    assert len(yalam.requests_to("/login")) == 1


# --- Signing in with an SMS code ---

UNITS_URL = "/api/external-accounts/yalam/units"
SEND_URL = "/api/external-accounts/yalam/send-code"
VERIFY_URL = "/api/external-accounts/yalam/verify-code"
LOGIN = {"username": USERNAME, "password": PASSWORD}


def _verify(client, code=SMS_CODE):
    return client.post(VERIFY_URL, json={"code": code})


@pytest.fixture
def sms_user(client, db_session, yalam):
    """A signed-in scheduler without a saved login, whose Yalam asks for a code at every sign-in."""
    yalam.sms = True
    user = _scheduler(db_session)
    db_session.commit()
    login_as(app, user)
    return user


@pytest.fixture
def connected_user(db_session, sms_user):
    """The same, with the login already saved."""
    _account(db_session, sms_user)
    db_session.commit()
    return sms_user


def test_connecting_with_a_code_saves_the_login_only_after_the_code(client, db_session, yalam, sms_user):
    asked = client.put("/api/external-accounts/yalam", json=LOGIN)

    assert (asked.status_code, asked.json()) == (200, {"account": None, "code_sent_to": MASKED_PHONE})
    assert yalam.sms_sent == 1
    assert db_session.execute(select(ExternalAccount)).first() is None

    connected = _verify(client)

    assert (connected.status_code, connected.json()) == (
        200, {"source": "yalam", "username": USERNAME, "last_synced_at": None},
    )
    account = db_session.execute(select(ExternalAccount)).scalar_one()
    assert decrypt_secret(account.password_encrypted) == PASSWORD
    # The session of the code serves the next calls: no other sign-in and no other text
    assert client.get(UNITS_URL).status_code == 200
    assert (len(yalam.requests_to("/login")), yalam.sms_sent) == (1, 1)


def test_a_call_without_a_session_asks_for_a_code_and_texts_nobody(client, yalam, connected_user):
    response = client.get(UNITS_URL)

    assert (response.status_code, response.json()["code"]) == (409, "external_code_required")
    assert yalam.sms_sent == 0


def test_a_code_for_the_saved_login_opens_a_session(client, yalam, connected_user):
    sent = client.post(SEND_URL)

    assert (sent.status_code, sent.json()) == (200, {"account": None, "code_sent_to": MASKED_PHONE})
    assert _verify(client).json()["username"] == USERNAME
    assert client.get(UNITS_URL).status_code == 200
    assert yalam.sms_sent == 1


def test_send_code_when_yalam_wants_none_signs_in(client, yalam, connected_user):
    yalam.sms = False

    sent = client.post(SEND_URL)

    assert sent.json() == {
        "account": {"source": "yalam", "username": USERNAME, "last_synced_at": None}, "code_sent_to": None,
    }
    assert client.get(UNITS_URL).status_code == 200
    assert len(yalam.requests_to("/login")) == 1


def test_send_code_without_a_saved_login_is_refused(client, yalam, sms_user):
    response = client.post(SEND_URL)

    assert (response.status_code, response.json()["code"]) == (409, "external_account_missing")
    assert yalam.requests == []


def test_a_wrong_code_can_be_corrected(client, yalam, connected_user):
    client.post(SEND_URL)

    wrong = _verify(client, "000000")

    assert (wrong.status_code, wrong.json()["code"]) == (400, "external_code_invalid")
    assert _verify(client).status_code == 200


def test_a_sign_in_takes_only_so_many_codes(client, yalam, connected_user, monkeypatch):
    monkeypatch.setattr(constraints_sync_service, "YALAM_MAX_CODE_TRIES", 2)
    client.post(SEND_URL)

    codes = [_verify(client, "000000").json()["code"] for _ in range(2)]
    used_up = _verify(client)  # Even the right one

    assert codes == ["external_code_invalid"] * 2
    assert (used_up.status_code, used_up.json()["code"]) == (409, "external_code_expired")
    assert len(yalam.requests_to("/2fa/verify")) == 2


def test_a_code_expires_and_the_password_is_forgotten(client, db_session, yalam, sms_user, monkeypatch):
    client.put("/api/external-accounts/yalam", json=LOGIN)
    monkeypatch.setattr(constraints_sync_service, "YALAM_CODE_WAIT_SECONDS", 0)

    response = _verify(client)

    assert (response.status_code, response.json()["code"]) == (409, "external_code_expired")
    assert not constraints_sync_service._waiting_by_user
    assert db_session.execute(select(ExternalAccount)).first() is None


@pytest.mark.parametrize("code", ["", "12345", "1234567", "12345a", "١٢٣٤٥٦"])
def test_a_code_that_is_not_6_digits_is_refused_without_a_try(client, yalam, connected_user, code):
    client.post(SEND_URL)

    assert _verify(client, code).status_code == 422
    assert yalam.requests_to("/2fa/verify") == []


def test_a_login_to_finish_on_yalams_site_is_not_saved(client, db_session, yalam, sms_user):
    yalam.needs_contact = True
    client.put("/api/external-accounts/yalam", json=LOGIN)

    assert _verify(client).json()["code"] == "external_two_factor"
    assert db_session.execute(select(ExternalAccount)).first() is None


def test_users_never_share_a_waiting_sign_in(client, db_session, yalam, connected_user):
    other = _scheduler(db_session, email="other@test.com")
    _account(db_session, other)
    db_session.commit()
    client.post(SEND_URL)

    login_as(app, other)
    assert _verify(client).json()["code"] == "external_code_expired"
    login_as(app, connected_user)
    assert _verify(client).status_code == 200


def test_disconnecting_forgets_a_waiting_sign_in(client, db_session, yalam, sms_user):
    client.put("/api/external-accounts/yalam", json=LOGIN)
    client.delete("/api/external-accounts/yalam")

    assert _verify(client).json()["code"] == "external_code_expired"
    assert db_session.execute(select(ExternalAccount)).first() is None


def test_disconnecting_while_yalam_checks_the_code_wins(client, db_session, yalam, sms_user):
    client.put("/api/external-accounts/yalam", json=LOGIN)
    yalam.on_request = lambda: constraints_sync_service._waiting_by_user.clear()  # What a disconnect does

    assert _verify(client).json()["code"] == "external_code_expired"
    assert not constraints_sync_service._sessions_by_user
    assert db_session.execute(select(ExternalAccount)).first() is None


def test_a_session_yalam_ended_asks_for_a_code(client, yalam, connected_user):
    client.post(SEND_URL)
    _verify(client)

    yalam.end_sessions()
    response = client.get(UNITS_URL)

    assert (response.status_code, response.json()["code"]) == (409, "external_code_required")
    assert yalam.sms_sent == 1
    assert not constraints_sync_service._sessions_by_user


def test_a_slow_call_does_not_overwrite_a_newer_session(client, db_session, yalam, connected_user):
    client.post(SEND_URL)
    _verify(client)
    newer = constraints_sync_service._SavedSession(USERNAME, constraints_sync_service.httpx.Cookies(), 0.0)

    def sign_in_meanwhile():
        yalam.on_request = None
        constraints_sync_service._sessions_by_user[connected_user.id] = newer

    yalam.on_request = sign_in_meanwhile
    assert client.get(UNITS_URL).status_code == 200
    assert constraints_sync_service._sessions_by_user[connected_user.id] is newer

    # Nor drop it, when the older session turns out to be over
    constraints_sync_service._sessions_by_user.clear()
    client.post(SEND_URL)
    _verify(client)
    yalam.end_sessions()
    yalam.on_request = sign_in_meanwhile
    assert client.get(UNITS_URL).json()["code"] == "external_code_required"
    assert constraints_sync_service._sessions_by_user[connected_user.id] is newer


def test_codes_count_against_the_sign_in_quota(client, yalam, connected_user, monkeypatch):
    monkeypatch.setattr(constraints_sync_service, "YALAM_SIGN_INS_PER_WINDOW", 2)

    answers = [client.post(SEND_URL) for _ in range(3)]

    assert [r.status_code for r in answers] == [200, 200, 429]
    assert yalam.sms_sent == 2


def test_no_db_transaction_is_open_during_a_sign_in_with_a_code(client, db_session, yalam, sms_user):
    seen = []
    yalam.on_request = lambda: seen.append(db_session.in_transaction())

    client.put("/api/external-accounts/yalam", json=LOGIN)
    _verify(client)
    client.post(SEND_URL)

    assert len(seen) == 5 and not any(seen)


def test_the_sms_flow_logs_no_secrets(client, yalam, sms_user, caplog):
    caplog.set_level("DEBUG")

    client.put("/api/external-accounts/yalam", json=LOGIN)
    waiting = constraints_sync_service._waiting_by_user[sms_user.id]
    _verify(client)

    for secret in (PASSWORD, SMS_CODE, waiting.pending.token):
        assert secret not in caplog.text and secret not in repr(waiting)


# --- The public demo has no constraints import ---

def test_the_demo_has_no_constraints_import(client, db_session, yalam, monkeypatch):
    """Every import route answers 404 on the demo, and nothing signs in to Yalam."""
    monkeypatch.setattr(config, "DEMO_MODE", True)
    location = _with_unit(make_location(db_session))
    make_shift(db_session, location)
    user = _scheduler(db_session, [location])
    _account(db_session, user)
    db_session.commit()
    login_as(app, user)

    responses = [
        client.put("/api/external-accounts/yalam", json={"username": USERNAME, "password": PASSWORD}),
        client.get("/api/external-accounts/"),
        client.get("/api/external-accounts/yalam/units"),
        client.delete("/api/external-accounts/yalam"),
        client.post("/api/external-accounts/yalam/send-code"),
        client.post("/api/external-accounts/yalam/verify-code", json={"code": SMS_CODE}),
        client.put(f"/api/locations/{location.id}/yalam-unit", json=UNIT),
        client.post("/api/constraints/import-sync", json={
            "source": "yalam", "location_id": location.id, "start_of_week": str(WEEK),
        }),
        client.post(
            "/api/constraints/import-html",
            data={"source": "yalam", "start_of_week": str(WEEK), "location_id": str(location.id)},
            files={"file": ("export.html", b"<html></html>", "text/html")},
        ),
    ]

    assert [r.status_code for r in responses] == [404] * len(responses)
    assert yalam.requests == []
    assert db_session.execute(select(ExternalAccount)).scalar_one() is not None  # The DELETE didn't run
