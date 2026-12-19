"""Saved copies of a week's schedule: /api/schedule-copies."""
import datetime

import pytest
from sqlalchemy import select

from app.api.dependencies import get_current_user
from app.core.models import Assignment, ScheduleCopy, ScheduleWeek, User
from main import app
from tests.factories import (
    default_position, employee_user, login_as, make_employee, make_location, make_position, make_shift, scheduler_user,
)

SUNDAY = datetime.date(2026, 12, 13)
MONDAY = SUNDAY + datetime.timedelta(days=1)
URL = "/api/schedule-copies/"


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _scheduler(db, *locations, email="dana@test.com", first_name="דנה") -> User:
    """A stored scheduler: a copy references the user who saved it."""
    user = User(email=email, first_name=first_name, last_name="לוי", hashed_password="x", role="scheduler")
    user.locations = list(locations)
    db.add(user)
    db.flush()
    return user


@pytest.fixture
def setup(client, db_session):
    """A location with one shift and two employees, and its scheduler signed in."""
    class S:
        pass

    s = S()
    s.location = make_location(db_session, "Gate")
    s.role = default_position(s.location)
    s.shift = make_shift(db_session, s.location)
    s.dan = make_employee(db_session, s.location, [s.role], primary=s.role)
    s.noa = make_employee(db_session, s.location, [s.role], primary=s.role)
    s.user = _scheduler(db_session, s.location)
    db_session.commit()
    login_as(app, s.user)
    return s


def _card(s, employee=None, date=SUNDAY, shift=None, role=None, **extra) -> dict:
    return {
        "employee_id": (employee or s.dan).id,
        "shift_id": (shift or s.shift).id,
        "position_id": (role or s.role).id,
        "date": date.isoformat(),
        **extra,
    }


def _save(client, s, name="ראשון", cards=None, **extra):
    return client.post(URL, json={
        "location_id": s.location.id, "week_start_date": SUNDAY.isoformat(), "name": name,
        "assignments": cards if cards is not None else [_card(s)], **extra,
    })


def _list(client, s, week=SUNDAY) -> list:
    response = client.get(URL, params={"location_id": s.location.id, "week_start_date": week.isoformat()})
    assert response.status_code == 200
    return response.json()


def _keys(cards) -> set:
    return {(c["employee_id"], c["shift_id"], c["position_id"], c["date"]) for c in cards}


# --- Save, list, load, delete ---

def test_save_list_load_and_delete(client, setup):
    cards = [_card(setup, start_time="08:00", end_time="14:00"), _card(setup, setup.noa, MONDAY)]

    saved = _save(client, setup, name="  לפני שינוי  ", cards=cards)
    assert saved.status_code == 201
    body = saved.json()
    assert (body["slot"], body["name"], body["created_by_name"]) == (1, "לפני שינוי", "דנה לוי")
    assert body["created_at"]
    assert "cards" not in body

    assert _list(client, setup) == [body]
    assert _list(client, setup, SUNDAY + datetime.timedelta(days=7)) == []

    loaded = client.get(f"{URL}{body['id']}").json()
    assert loaded["skipped"] == []
    assert _keys(loaded["assignments"]) == _keys(cards)
    assert (loaded["assignments"][0]["start_time"], loaded["assignments"][0]["end_time"]) == ("08:00", "14:00")

    assert client.delete(f"{URL}{body['id']}").status_code == 204
    assert _list(client, setup) == []
    assert client.get(f"{URL}{body['id']}").status_code == 404


def test_the_real_schedule_never_changes(client, db_session, setup):
    """Saving and loading a copy leave the assignments and the publication of the week alone."""
    db_session.add(Assignment(
        location_id=setup.location.id, employee_id=setup.dan.id, shift_id=setup.shift.id, date=SUNDAY,
        position_id=setup.role.id,
    ))
    db_session.add(ScheduleWeek(location_id=setup.location.id, week_start_date=SUNDAY, is_published=True))
    db_session.commit()

    def week():
        db_session.expire_all()
        rows = db_session.execute(select(Assignment.id, Assignment.employee_id, Assignment.date)).all()
        return rows, db_session.execute(select(ScheduleWeek.is_published)).scalar_one()

    before = week()
    copy_id = _save(client, setup, cards=[_card(setup, setup.noa, MONDAY)]).json()["id"]
    assert client.get(f"{URL}{copy_id}").status_code == 200
    assert week() == before


def test_the_list_keeps_a_copy_whose_user_was_deleted(client, db_session, setup):
    _save(client, setup)
    db_session.delete(setup.user)
    db_session.commit()
    login_as(app, _scheduler(db_session, setup.location, email="other@test.com"))

    assert [c["created_by_name"] for c in _list(client, setup)] == [None]


# --- The limit ---

def test_a_third_copy_is_refused(client, setup):
    assert _save(client, setup, "א").json()["slot"] == 1
    assert _save(client, setup, "ב").json()["slot"] == 2

    response = _save(client, setup, "ג")
    assert response.status_code == 409
    assert response.json()["code"] == "schedule_copies_full"
    assert response.json()["params"] == {"limit": 2}
    assert [c["name"] for c in _list(client, setup)] == ["א", "ב"]


def test_a_deleted_copy_frees_its_place(client, setup):
    first = _save(client, setup, "א").json()
    _save(client, setup, "ב")
    client.delete(f"{URL}{first['id']}")

    assert _save(client, setup, "ג").json()["slot"] == 1


def test_replacing_keeps_the_place_and_gives_a_new_id(client, setup):
    first = _save(client, setup, "א").json()
    _save(client, setup, "ב")

    replaced = _save(client, setup, "ג", cards=[_card(setup, setup.noa)], replace_id=first["id"])
    assert replaced.status_code == 201
    assert replaced.json()["slot"] == 1
    assert replaced.json()["id"] != first["id"]
    assert [c["name"] for c in _list(client, setup)] == ["ג", "ב"]

    # The old id is gone, so a stale list can't overwrite the newer copy
    assert _save(client, setup, "ד", replace_id=first["id"]).status_code == 404
    assert [c["name"] for c in _list(client, setup)] == ["ג", "ב"]


def test_replace_id_of_another_week_is_404(client, db_session, setup):
    copy_id = _save(client, setup).json()["id"]
    response = client.post(URL, json={
        "location_id": setup.location.id, "week_start_date": (SUNDAY + datetime.timedelta(days=7)).isoformat(),
        "name": "א", "replace_id": copy_id,
        "assignments": [_card(setup, date=SUNDAY + datetime.timedelta(days=7))],
    })
    assert response.status_code == 404
    assert len(_list(client, setup)) == 1


def test_losing_the_race_for_a_slot_is_a_concurrent_edit(client, setup, monkeypatch):
    """Two schedulers saw the same free slot: the DB lets one in, and the other gets a clear 409."""
    from app.services import schedule_copy_service

    _save(client, setup, "א")
    monkeypatch.setattr(schedule_copy_service, "_first_free_slot", lambda *args: 1)

    response = _save(client, setup, "ב")
    assert response.status_code == 409
    assert response.json()["code"] == "schedule_concurrent_edit"
    assert [c["name"] for c in _list(client, setup)] == ["א"]


# --- Validation ---

@pytest.mark.parametrize("change", [
    {"week_start_date": MONDAY.isoformat()},
    {"name": "   "},
    {"name": "א" * 41},
    {"assignments": []},
])
def test_invalid_input_is_422(client, setup, change):
    body = {
        "location_id": setup.location.id, "week_start_date": SUNDAY.isoformat(), "name": "א",
        "assignments": [_card(setup, date=MONDAY)],
    }
    assert client.post(URL, json={**body, **change}).status_code == 422
    assert client.post(URL, json=body).status_code == 201


def test_a_board_smart_sync_would_reject_is_422(client, db_session, setup):
    other = make_location(db_session, "Other")
    stranger = make_employee(db_session, other)
    foreign_shift = make_shift(db_session, other)
    db_session.commit()

    for cards in (
        [_card(setup, stranger)],
        [_card(setup, shift=foreign_shift)],
        [_card(setup, role=default_position(other))],
        [_card(setup), _card(setup)],
        [_card(setup, date=SUNDAY + datetime.timedelta(days=7))],
    ):
        assert _save(client, setup, cards=cards).status_code == 422
    assert _list(client, setup) == []


# --- Stale cards ---

def test_loading_skips_cards_whose_shift_role_or_employee_is_gone(client, db_session, setup):
    """A shift and a role used only in a copy can still be deleted; their cards are then left out."""
    old_shift = make_shift(db_session, setup.location, "ישנה", "15:00", "23:00")
    old_role = make_position(db_session, setup.location, "ישן")
    db_session.commit()
    good = _card(setup)
    no_shift = _card(setup, shift=old_shift)
    no_role = _card(setup, date=MONDAY, role=old_role)
    no_employee = _card(setup, setup.noa)
    copy_id = _save(client, setup, cards=[good, no_shift, no_role, no_employee]).json()["id"]

    assert client.delete(f"/api/shift-definitions/{old_shift.id}").status_code == 204
    assert client.delete(f"/api/positions/{old_role.id}").status_code == 204
    setup.noa.is_active = False
    db_session.commit()

    loaded = client.get(f"{URL}{copy_id}").json()
    assert _keys(loaded["assignments"]) == _keys([good])
    assert {c["reason"]: _keys([c]) for c in loaded["skipped"]} == {
        "shift_gone": _keys([no_shift]), "position_gone": _keys([no_role]), "employee_gone": _keys([no_employee]),
    }

    # What is left is a board Smart Sync accepts
    response = client.post(
        "/api/assignments/",
        params={"location_id": setup.location.id, "start_date": SUNDAY.isoformat(),
                "end_date": (SUNDAY + datetime.timedelta(days=6)).isoformat()},
        json=loaded["assignments"],
    )
    assert response.status_code == 200


def test_loading_keeps_archived_roles_and_employees_of_the_saved_week(client, db_session, setup):
    db_session.add(Assignment(
        location_id=setup.location.id, employee_id=setup.noa.id, shift_id=setup.shift.id, date=SUNDAY,
        position_id=setup.role.id,
    ))
    db_session.commit()
    cards = [_card(setup, setup.noa, MONDAY)]
    copy_id = _save(client, setup, cards=cards).json()["id"]
    setup.noa.is_active = False
    setup.role.is_active = False
    db_session.commit()

    loaded = client.get(f"{URL}{copy_id}").json()
    assert loaded["skipped"] == []
    assert _keys(loaded["assignments"]) == _keys(cards)


# --- Access ---

def test_every_route_is_404_out_of_scope(client, db_session, setup):
    copy_id = _save(client, setup).json()["id"]
    login_as(app, scheduler_user([make_location(db_session, "Elsewhere")]))

    missing = client.get(f"{URL}999999")
    assert missing.status_code == 404
    for response in (client.get(f"{URL}{copy_id}"), client.delete(f"{URL}{copy_id}")):
        assert (response.status_code, response.json()) == (404, missing.json())
    assert client.get(URL, params={
        "location_id": setup.location.id, "week_start_date": SUNDAY.isoformat(),
    }).status_code == 404
    assert _save(client, setup).status_code == 404
    assert len(db_session.execute(select(ScheduleCopy.id)).all()) == 1


def test_employees_get_403(client, db_session, setup):
    copy_id = _save(client, setup).json()["id"]
    user = employee_user(db_session, setup.dan)
    db_session.commit()
    app.dependency_overrides = {
        guard: override for guard, override in app.dependency_overrides.items() if "current" not in guard.__name__
    }
    app.dependency_overrides[get_current_user] = lambda: user

    assert client.get(URL, params={
        "location_id": setup.location.id, "week_start_date": SUNDAY.isoformat(),
    }).status_code == 403
    assert _save(client, setup).status_code == 403
    assert client.get(f"{URL}{copy_id}").status_code == 403
    assert client.delete(f"{URL}{copy_id}").status_code == 403
