"""The schedule export to Yalam: /api/locations/{id}/yalam-export/*."""
import datetime

import pytest
from sqlalchemy import delete

from app.core import config
from app.core.credentials_crypto import encrypt_secret
from app.core.models import Assignment, ExternalAccount, Location, User
from app.services import constraints_sync_service
from main import app
from tests.factories import default_position, login_as, make_employee, make_location, make_position, make_shift
from tests.fake_yalam import PASSWORD, USERNAME, FakeYalam, post_row, week_days

SUNDAY = datetime.date(2026, 12, 13)
POST = 122222


@pytest.fixture
def yalam(monkeypatch):
    """Every Yalam session talks to a fake Yalam with one 2-slot morning post."""
    fake = FakeYalam()
    fake.week_items = [post_row(POST, "מאבטח 1 בוקר", slot, week_days(SUNDAY), "06:45", "15:00") for slot in (0, 1)]
    monkeypatch.setattr(constraints_sync_service, "YalamClient", fake.client)
    return fake


@pytest.fixture(autouse=True)
def _clear_overrides():
    constraints_sync_service._sign_ins_by_user.clear()
    yield
    app.dependency_overrides.clear()
    constraints_sync_service._sign_ins_by_user.clear()


def _scheduler(db, locations=()) -> User:
    user = User(
        email="sched@test.com", first_name="S", last_name="C", hashed_password="x", role="scheduler",
        locations=list(locations),
    )
    db.add(user)
    db.flush()
    db.add(ExternalAccount(user_id=user.id, source="yalam", username=USERNAME, password_encrypted=encrypt_secret(PASSWORD)))
    db.flush()
    return user


def _with_unit(location: Location) -> Location:
    location.yalam_customer_id, location.yalam_branch_id, location.yalam_comp_id = 1021, 1276, 18496
    return location


def _url(location_id: int, path: str) -> str:
    return f"/api/locations/{location_id}/yalam-export/{path}"


ROUTES = [
    ("get", "posts?start_of_week=2026-12-13", None),
    ("get", "links", None),
    ("put", "links", {"links": []}),
    ("post", "preview", {"start_of_week": "2026-12-13"}),
    ("post", "apply", {"start_of_week": "2026-12-13"}),
]


@pytest.mark.parametrize("method, path, body", ROUTES)
def test_another_location_is_not_found(client, db_session, yalam, method, path, body):
    mine, other = make_location(db_session, "Mine"), _with_unit(make_location(db_session, "Other"))
    user = _scheduler(db_session, [mine])
    db_session.commit()
    login_as(app, user)

    response = client.request(method, _url(other.id, path), json=body)

    assert response.status_code == 404
    assert not yalam.requests


@pytest.mark.parametrize("method, path, body", ROUTES)
def test_the_demo_has_no_export(client, db_session, yalam, monkeypatch, method, path, body):
    monkeypatch.setattr(config, "DEMO_MODE", True)
    location = _with_unit(make_location(db_session))
    user = _scheduler(db_session, [location])
    db_session.commit()
    login_as(app, user)

    response = client.request(method, _url(location.id, path), json=body)

    assert response.status_code == 404
    assert not yalam.requests


def test_without_a_unit_or_an_account_it_asks_for_them(client, db_session, yalam):
    location = make_location(db_session)
    user = _scheduler(db_session, [location])
    db_session.commit()
    login_as(app, user)

    no_unit = client.post(_url(location.id, "preview"), json={"start_of_week": "2026-12-13"})
    _with_unit(location)
    db_session.execute(delete(ExternalAccount))
    db_session.commit()
    no_account = client.get(_url(location.id, "posts"), params={"start_of_week": "2026-12-13"})

    assert (no_unit.status_code, no_unit.json()["code"]) == (409, "external_unit_not_set")
    assert (no_account.status_code, no_account.json()["code"]) == (409, "external_account_missing")
    assert not yalam.requests


def test_posts_come_with_the_shift_whose_hours_match(client, db_session, yalam):
    location = _with_unit(make_location(db_session))
    morning = make_shift(db_session, location, start="06:45", end="15:00")
    make_shift(db_session, location, name="ערב", start="14:45", end="23:00")
    user = _scheduler(db_session, [location])
    db_session.commit()
    login_as(app, user)

    response = client.get(_url(location.id, "posts"), params={"start_of_week": "2026-12-16"})  # A Wednesday

    assert response.status_code == 200
    assert response.json() == [{
        "site_id": POST, "name": "מאבטח 1 בוקר", "standard_start": "06:45", "standard_end": "15:00", "slots": 2,
        "days": [d.isoformat() for d in week_days(SUNDAY)], "suggested_shift_id": morning.id,
    }]
    assert yalam.requests_to("/api/work-arrangement")[0].url.params["fromDate"] == "2026-12-13T00:00:00.000Z"


def test_links_round_trip(client, db_session, yalam):
    location = make_location(db_session)
    shift = make_shift(db_session, location)
    supervisor = make_position(db_session, location, "אחמ\"ש")
    user = _scheduler(db_session, [location])
    db_session.commit()
    login_as(app, user)
    links = [
        {"yalam_site_id": POST, "yalam_site_name": "מאבטח 1 בוקר", "shift_id": shift.id, "position_id": None},
        {"yalam_site_id": 130781, "yalam_site_name": "אחמ\"ש", "shift_id": shift.id, "position_id": supervisor.id},
    ]

    saved = client.put(_url(location.id, "links"), json={"links": links})
    read = client.get(_url(location.id, "links"))

    assert saved.status_code == 200 and saved.json() == links
    assert read.json() == links
    assert not yalam.requests  # Links never sign in to Yalam


def test_a_link_to_another_locations_shift_is_refused(client, db_session, yalam):
    location, other = make_location(db_session), make_location(db_session, "Other")
    foreign = make_shift(db_session, other)
    user = _scheduler(db_session, [location])
    db_session.commit()
    login_as(app, user)

    response = client.put(_url(location.id, "links"), json={"links": [
        {"yalam_site_id": POST, "yalam_site_name": "x", "shift_id": foreign.id},
    ]})

    assert response.status_code == 422


def test_preview_then_apply(client, db_session, yalam):
    location = _with_unit(make_location(db_session))
    shift = make_shift(db_session, location, start="06:45", end="15:00")
    employee = make_employee(db_session, location, [default_position(location)])
    employee.yalam_id = "90001"
    yalam.employees = [{"EmpUniqID": 501, "Code": "90001"}]
    user = _scheduler(db_session, [location])
    db_session.add(Assignment(
        location_id=location.id, employee_id=employee.id, shift_id=shift.id, date=SUNDAY,
        position_id=default_position(location).id,
    ))
    db_session.commit()
    login_as(app, user)
    client.put(_url(location.id, "links"), json={"links": [
        {"yalam_site_id": POST, "yalam_site_name": "מאבטח 1 בוקר", "shift_id": shift.id},
    ]})

    preview = client.post(_url(location.id, "preview"), json={"start_of_week": "2026-12-13"})
    assert preview.status_code == 200
    assert [(i["employee_id"], i["date"]) for i in preview.json()["added"]] == [(employee.id, "2026-12-13")]
    assert not yalam.requests_to("/UpdateShift")

    applied = client.post(_url(location.id, "apply"), json={"start_of_week": "2026-12-13"})
    assert applied.status_code == 200
    assert applied.json()["applied"] is True and len(applied.json()["added"]) == 1
    assert yalam.staffed() == [(POST, 0, "13-12-2026", 501, "06:45", "15:00")]
