# tests/test_endpoints_assignments.py

import datetime
from app.api.dependencies import get_current_user, get_current_admin_user, get_current_scheduler_user
from app.core.models import User, Organization, Client, Location, Employee, ShiftDefinition, Assignment, ScheduleWeek 
from main import app
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.core.enums import ConstraintType
from app.core.models import ShiftDemand, WeeklyConstraint, WeeklyLongShift
from app.engine.solver import ShiftOptimizer
from tests.factories import admin_user, default_position, login_as, make_employee, make_location, make_position, make_shift, scheduler_user, employee_user 


# --- Fixtures and helpers ---

@pytest.fixture
def site(db_session):
    """One location with one shift and one employee who holds the default role."""
    location = make_location(db_session)
    role = default_position(location)
    shift = make_shift(db_session, location)
    employee = make_employee(db_session, location, [role], primary=role)
    db_session.commit()
    return location, employee, shift, role


# --- Tests ---

def test_read_assignments_unauthorized(client):
    """No token, no schedule."""
    response = client.get("/api/assignments/?location_id=1&start_date=2023-01-01&end_date=2023-01-07")
    assert response.status_code == 401


def test_read_assignments_as_employee(client, db_session, site):
    """An employee sees the assignments of their own location in a published week."""
    location, employee, shift, role = site
    sunday = datetime.date(2023, 10, 1)
    db_session.add(Assignment(
        location_id=location.id, employee_id=employee.id, shift_id=shift.id, date=sunday, position_id=role.id,
    ))
    db_session.add(ScheduleWeek(location_id=location.id, week_start_date=sunday, is_published=True))
    db_session.commit()
    user = employee_user(db_session, employee)
    app.dependency_overrides[get_current_user] = lambda: user

    response = client.get(
        "/api/assignments/", params={"location_id": location.id, "start_date": "2023-10-01", "end_date": "2023-10-07"},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["employee_id"] == employee.id
    assert data[0]["date"] == str(sunday)


def test_employee_does_not_see_draft_weeks(client, db_session, site):
    """The same assignment in a week that was never published is hidden from employees."""
    location, employee, shift, role = site
    db_session.add(Assignment(
        location_id=location.id, employee_id=employee.id, shift_id=shift.id,
        date=datetime.date(2023, 10, 1), position_id=role.id,
    ))
    db_session.commit()
    user = employee_user(db_session, employee)
    app.dependency_overrides[get_current_user] = lambda: user

    response = client.get(
        "/api/assignments/", params={"location_id": location.id, "start_date": "2023-10-01", "end_date": "2023-10-07"},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == []


def test_sync_assignments_forbidden_for_employee(client, db_session, site):
    """Employees cannot save the schedule (scheduler and above only)."""
    location, employee, shift, role = site
    user = employee_user(db_session, employee)
    app.dependency_overrides[get_current_user] = lambda: user

    response = client.post(
        "/api/assignments/",
        params={"location_id": location.id, "start_date": "2023-10-01", "end_date": "2023-10-07"},
        json=[],
    )
    app.dependency_overrides.clear()

    assert response.status_code == 403


def test_sync_weekly_assignments_smart_sync_logic(client, db_session, site):
    """Smart Sync: keep what is in the payload, add what is new, delete what the payload omits."""
    location, employee, shift, role = site
    sunday = datetime.date(2023, 10, 1)
    monday = datetime.date(2023, 10, 2)
    tuesday = datetime.date(2023, 10, 3)
    db_session.add_all([
        Assignment(location_id=location.id, employee_id=employee.id, shift_id=shift.id, date=day, position_id=role.id)
        for day in (sunday, monday)
    ])
    db_session.commit()
    login_as(app, admin_user())

    # Keep Sunday, drop Monday (by omitting it), add Tuesday
    response = client.post(
        "/api/assignments/",
        params={"location_id": location.id, "start_date": "2023-10-01", "end_date": "2023-10-07"},
        json=[
            {"employee_id": employee.id, "shift_id": shift.id, "date": str(sunday)},
            {"employee_id": employee.id, "shift_id": shift.id, "date": str(tuesday)},
        ],
    )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"added": 1, "updated": 0, "removed": 1, "unchanged": 1}
    dates_in_db = {a.date for a in db_session.query(Assignment).filter_by(location_id=location.id)}
    assert dates_in_db == {sunday, tuesday}


def override_get_current_scheduler_admin():
    """Simulates a logged-in admin passing the scheduler guard (admins skip the location scope check)."""
    return User(id=3, email="engine_admin@test.com", role="admin", employee_id=None)


def test_auto_generate_without_active_employees_returns_error_code(client, db_session):
    """
    Running the engine for a location with no active employees fails with a machine-readable code
    (instead of an unhandled ValueError / 500), and `detail` stays a plain string.
    """
    app.dependency_overrides[get_current_scheduler_user] = override_get_current_scheduler_admin

    org = Organization(name="Engine Org")
    db_session.add(org)
    db_session.flush()
    client_db = Client(name="Engine Client", organization_id=org.id)
    db_session.add(client_db)
    db_session.flush()
    location = Location(name="Engine Loc", client_id=client_db.id)
    db_session.add(location)
    db_session.flush()
    db_session.add(Employee(location_id=location.id, is_active=False))
    db_session.commit()

    response = client.post(
        f"/api/assignments/auto-generate/{location.id}",
        params={"start_date": "2026-10-25"},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "schedule_no_active_employees"
    assert isinstance(body["detail"], str)


# ==========================================
# Roles (positions) in Smart Sync
# ==========================================


SUNDAY = datetime.date(2026, 10, 25)
WEEK = {"start_date": "2026-10-25", "end_date": "2026-10-31"}


@pytest.fixture
def role_site(db_session):
    """A site needing 1 supervisor + 1 guard on Sunday morning; employee 'both' holds both roles."""
    location = make_location(db_session)
    supervisor = default_position(location)
    guard = make_position(db_session, location, "מאבטח")
    morning = make_shift(db_session, location)
    for position in (supervisor, guard):
        db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=0, position_id=position.id, required_employees=1))
    only_guard = make_employee(db_session, location, [guard], primary=guard)
    both = make_employee(db_session, location, [supervisor, guard], primary=guard)
    db_session.commit()
    return location, supervisor, guard, morning, only_guard, both


def _sync(client, location_id, rows):
    return client.post("/api/assignments/", params={"location_id": location_id, **WEEK}, json=rows)


def test_omitted_role_is_kept_for_existing_rows(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    row = Assignment(location_id=location.id, employee_id=both.id, shift_id=morning.id, date=SUNDAY, position_id=supervisor.id)
    db_session.add(row)
    db_session.commit()
    login_as(app, admin_user())

    # An installed mobile build re-sends the row without a role
    response = _sync(client, location.id, [{"employee_id": both.id, "shift_id": morning.id, "date": str(SUNDAY)}])
    app.dependency_overrides.clear()

    assert response.json() == {"added": 0, "updated": 0, "removed": 0, "unchanged": 1}
    db_session.refresh(row)
    assert row.position_id == supervisor.id


def test_omitted_role_is_inferred_from_the_open_gap(client, db_session, role_site):
    """
    Old mobile build replaces the supervisor: the guard slot is taken, so the replacement (who holds
    both roles, primary guard) fills the open supervisor slot rather than their primary role.
    """
    location, supervisor, guard, morning, only_guard, both = role_site
    db_session.add(Assignment(location_id=location.id, employee_id=only_guard.id, shift_id=morning.id, date=SUNDAY, position_id=guard.id))
    db_session.commit()
    login_as(app, admin_user())

    response = _sync(client, location.id, [
        {"employee_id": only_guard.id, "shift_id": morning.id, "date": str(SUNDAY)},
        {"employee_id": both.id, "shift_id": morning.id, "date": str(SUNDAY)},
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    rows = {a.employee_id: a.position_id for a in db_session.query(Assignment).filter_by(location_id=location.id)}
    assert rows == {only_guard.id: guard.id, both.id: supervisor.id}


def test_inference_falls_back_to_primary(client, db_session, role_site):
    """No open slot on Monday (no demand): the primary role is used."""
    location, supervisor, guard, morning, only_guard, both = role_site
    login_as(app, admin_user())

    response = _sync(client, location.id, [{"employee_id": both.id, "shift_id": morning.id, "date": "2026-10-26"}])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert db_session.query(Assignment).filter_by(employee_id=both.id).one().position_id == guard.id


def test_inferred_role_tie_goes_by_rank(client, db_session, role_site):
    """
    Both slots are open (an equal gap): the employee's secondary role (guard) wins over the role
    they ranked other (supervisor), though the supervisor comes first by sort order.
    """
    location, supervisor, guard, morning, only_guard, both = role_site
    controller = make_position(db_session, location, "בקר", sort_order=3)
    ranked = make_employee(db_session, location, [supervisor, guard, controller], primary=controller, other=[supervisor])
    db_session.commit()
    login_as(app, admin_user())

    response = _sync(client, location.id, [{"employee_id": ranked.id, "shift_id": morning.id, "date": str(SUNDAY)}])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert db_session.query(Assignment).filter_by(employee_id=ranked.id).one().position_id == guard.id


def test_employee_without_roles_cannot_get_an_inferred_role(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    no_roles = make_employee(db_session, location)
    db_session.commit()
    login_as(app, admin_user())

    response = _sync(client, location.id, [{"employee_id": no_roles.id, "shift_id": morning.id, "date": str(SUNDAY)}])
    app.dependency_overrides.clear()

    assert response.status_code == 400
    assert response.json()["code"] == "employee_has_no_positions"


def test_role_change_keeps_the_row_id(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    row = Assignment(location_id=location.id, employee_id=both.id, shift_id=morning.id, date=SUNDAY, position_id=guard.id)
    db_session.add(row)
    db_session.commit()
    row_id = row.id
    login_as(app, admin_user())

    response = _sync(client, location.id, [
        {"employee_id": both.id, "shift_id": morning.id, "date": str(SUNDAY), "position_id": supervisor.id},
    ])
    app.dependency_overrides.clear()

    assert response.json() == {"added": 0, "updated": 1, "removed": 0, "unchanged": 0}
    stored = db_session.query(Assignment).filter_by(employee_id=both.id).one()
    assert (stored.id, stored.position_id) == (row_id, supervisor.id)


def test_manual_role_the_employee_does_not_hold_is_allowed(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    login_as(app, admin_user())

    response = _sync(client, location.id, [
        {"employee_id": only_guard.id, "shift_id": morning.id, "date": str(SUNDAY), "position_id": supervisor.id},
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert db_session.query(Assignment).filter_by(employee_id=only_guard.id).one().position_id == supervisor.id


def test_duplicate_and_out_of_range_rows_return_422(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    login_as(app, admin_user())

    row = {"employee_id": both.id, "shift_id": morning.id, "date": str(SUNDAY), "position_id": guard.id}
    duplicate = _sync(client, location.id, [row, {**row, "position_id": supervisor.id}])
    out_of_range = _sync(client, location.id, [{**row, "date": "2026-11-01"}])
    app.dependency_overrides.clear()

    assert duplicate.status_code == 422
    assert out_of_range.status_code == 422
    assert db_session.query(Assignment).count() == 0


def test_rows_of_another_location_are_rejected(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    other = make_location(db_session, "Other")
    other_shift = make_shift(db_session, other)
    stranger = make_employee(db_session, other, [default_position(other)], default_position(other))
    db_session.commit()
    login_as(app, admin_user())

    base = {"employee_id": both.id, "shift_id": morning.id, "date": str(SUNDAY), "position_id": guard.id}
    responses = [
        _sync(client, location.id, [{**base, "employee_id": stranger.id}]),
        _sync(client, location.id, [{**base, "shift_id": other_shift.id}]),
        _sync(client, location.id, [{**base, "position_id": default_position(other).id}]),
    ]
    app.dependency_overrides.clear()

    assert [r.status_code for r in responses] == [422, 422, 422]


def test_concurrent_edit_returns_409(client, db_session, role_site, monkeypatch):
    location, supervisor, guard, morning, only_guard, both = role_site
    login_as(app, admin_user())

    def conflicting_commit():
        raise IntegrityError("INSERT INTO assignments", {}, Exception("duplicate key"))

    monkeypatch.setattr(db_session, "commit", conflicting_commit)
    response = _sync(client, location.id, [
        {"employee_id": both.id, "shift_id": morning.id, "date": str(SUNDAY), "position_id": guard.id},
    ])
    monkeypatch.undo()
    app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["code"] == "schedule_concurrent_edit"


def test_auto_generate_returns_roles_and_unfilled_slots(client, db_session, role_site):
    """Two people, but only 'both' can supervise: both slots are filled with the right roles."""
    location, supervisor, guard, morning, only_guard, both = role_site
    login_as(app, admin_user())

    response = client.post(f"/api/assignments/auto-generate/{location.id}", params={"start_date": str(SUNDAY)})
    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["status"] in ("OPTIMAL", "FEASIBLE")
    assert {(a["employee_id"], a["position_id"]) for a in body["draft_assignments"]} == {
        (only_guard.id, guard.id), (both.id, supervisor.id),
    }
    assert body["unfilled_slots"] == []
    assert body["warnings"] == []


def test_auto_generate_reports_a_lowered_minimum(client, db_session, role_site):
    """The week has one shift for 'only_guard', whose minimum is 3: a schedule, with the minimum lowered to 1."""
    location, supervisor, guard, morning, only_guard, both = role_site
    only_guard.settings.min_shifts_per_week = 3
    db_session.commit()
    login_as(app, admin_user())

    response = _auto_generate(client, location.id)
    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["status"] in ("OPTIMAL", "FEASIBLE")
    assert body["warnings"] == [
        {"code": "min_shifts_lowered", "employee_id": only_guard.id, "requested": 3, "applied": 1},
    ]


def test_auto_generate_says_when_the_cut_is_not_proven(client, db_session, role_site, monkeypatch):
    location, supervisor, guard, morning, only_guard, both = role_site
    only_guard.settings.min_shifts_per_week = 3
    db_session.commit()
    original = ShiftOptimizer.solve

    def unproven(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        result.min_shifts_cut_proven = False
        return result

    monkeypatch.setattr(ShiftOptimizer, "solve", unproven)
    login_as(app, admin_user())

    response = _auto_generate(client, location.id)
    app.dependency_overrides.clear()

    assert [w["code"] for w in response.json()["warnings"]] == ["min_shifts_lowered", "min_shifts_cut_unproven"]


def _must_work(db_session, employee, shift, day):
    db_session.add(WeeklyConstraint(
        employee_id=employee.id, group_id=shift.constraint_group_id, date=day, constraint_type=ConstraintType.MUST_WORK,
    ))


def test_auto_generate_keeps_clashing_must_work_marks_and_reports_the_break(client, db_session, role_site):
    """A marked Sunday night, then a marked Monday morning: no rest between them, but both are kept."""
    location, supervisor, guard, morning, only_guard, both = role_site
    night = make_shift(db_session, location, "לילה", "23:00", "07:00")
    db_session.add(ShiftDemand(shift_definition_id=night.id, day_of_week=0, position_id=guard.id, required_employees=1))
    db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=1, position_id=guard.id, required_employees=1))
    _must_work(db_session, only_guard, night, SUNDAY)
    _must_work(db_session, only_guard, morning, SUNDAY + datetime.timedelta(days=1))
    db_session.commit()
    login_as(app, admin_user())

    response = _auto_generate(client, location.id)
    body = response.json()
    rows = [
        {k: a[k] for k in ("employee_id", "shift_id", "date", "position_id")} for a in body["draft_assignments"]
    ]
    checked = _check(client, location.id, rows)
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert body["status"] in ("OPTIMAL", "FEASIBLE")
    assert {(a["shift_id"], a["date"]) for a in body["draft_assignments"] if a["employee_id"] == only_guard.id} == {
        (night.id, "2026-10-25"), (morning.id, "2026-10-26"),
    }
    assert [(v["code"], v["employee_id"], v["by_must_work"]) for v in body["rule_breaks"]] == [
        ("short_rest", only_guard.id, True),
    ]
    assert body["rule_breaks"][0]["cells"] == [
        {"shift_id": night.id, "date": "2026-10-25"}, {"shift_id": morning.id, "date": "2026-10-26"},
    ]
    # The check of the same draft flags the break, tagged the same way
    assert [(v["code"], v["by_must_work"]) for v in checked.json()["violations"]] == [("short_rest", True)]


def test_auto_generate_staffs_above_the_demand_for_must_work_marks(client, db_session, role_site):
    """Three guards marked on a slot of one guard: all of them are placed, and the result says so."""
    location, supervisor, guard, morning, only_guard, both = role_site
    third = make_employee(db_session, location, [guard], primary=guard)
    for employee in (only_guard, both, third):
        _must_work(db_session, employee, morning, SUNDAY)
    db_session.commit()
    login_as(app, admin_user())

    response = _auto_generate(client, location.id)
    app.dependency_overrides.clear()

    body = response.json()
    assert {(a["employee_id"], a["position_id"]) for a in body["draft_assignments"]} == {
        (only_guard.id, guard.id), (third.id, guard.id), (both.id, supervisor.id),
    }
    assert body["warnings"] == [{
        "code": "must_work_over_demand", "shift_id": morning.id, "position_id": guard.id, "date": str(SUNDAY),
        "extra": 1,
    }]
    assert body["rule_breaks"] == []


def test_auto_generate_with_nobody_staffable_returns_error_code(client, db_session):
    location = make_location(db_session)
    make_position(db_session, location, "מאבטח")
    make_employee(db_session, location)  # active, but holds no role
    db_session.commit()
    login_as(app, admin_user())

    response = client.post(f"/api/assignments/auto-generate/{location.id}", params={"start_date": str(SUNDAY)})
    app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["code"] == "schedule_no_staffable_employees"


# ==========================================
# Auto-assign with frozen parts
# ==========================================


def _auto_generate(client, location_id, body=None):
    return client.post(f"/api/assignments/auto-generate/{location_id}", params={"start_date": str(SUNDAY)}, json=body)


def test_auto_generate_returns_the_frozen_cards_as_sent(client, db_session, role_site):
    """
    The engine alone would put 'both' as the supervisor and 'only_guard' as the guard. With 'both'
    frozen as the guard, the guard slot is taken and nobody is left to supervise.
    """
    location, supervisor, guard, morning, only_guard, both = role_site
    frozen_card = {
        "employee_id": both.id, "shift_id": morning.id, "position_id": guard.id, "date": str(SUNDAY),
        "start_time": "08:30", "end_time": "14:00",
    }
    open_card = {"employee_id": only_guard.id, "shift_id": morning.id, "position_id": guard.id, "date": "2026-10-26"}
    login_as(app, admin_user())

    response = _auto_generate(client, location.id, {
        "assignments": [frozen_card, open_card], "rows": [{"shift_id": morning.id, "position_id": guard.id}],
        "dates": [], "employee_ids": [],
    })
    kept_by_employee = _auto_generate(client, location.id, {"assignments": [frozen_card], "employee_ids": [both.id]})
    kept_by_date = _auto_generate(client, location.id, {"assignments": [frozen_card], "dates": [str(SUNDAY)]})
    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    # Both cards are in the frozen row; the one without its own hours has none in the draft either
    assert body["draft_assignments"] == [
        {"location_id": location.id, **frozen_card},
        {"location_id": location.id, **open_card, "start_time": None, "end_time": None},
    ]
    empty_supervisor = {"shift_id": morning.id, "position_id": supervisor.id, "date": str(SUNDAY), "missing": 1}
    assert body["unfilled_slots"] == [empty_supervisor]
    for kept in (kept_by_employee, kept_by_date):
        assert kept.json()["draft_assignments"] == [{"location_id": location.id, **frozen_card}]
        assert kept.json()["unfilled_slots"] == [empty_supervisor]
    # Nothing is saved
    assert db_session.execute(select(Assignment)).scalars().all() == []


def test_auto_generate_keeps_a_single_frozen_card_and_schedules_the_rest(client, db_session, role_site):
    """
    'both' is kept as the guard, with their own hours, and the cell's second guard slot is still filled.
    A card that isn't on the board is ignored.
    """
    location, supervisor, guard, morning, only_guard, both = role_site
    db_session.execute(select(ShiftDemand).where(ShiftDemand.position_id == guard.id)).scalar_one().required_employees = 2
    db_session.commit()
    frozen_card = {
        "employee_id": both.id, "shift_id": morning.id, "position_id": guard.id, "date": str(SUNDAY),
        "start_time": "08:30", "end_time": "14:00",
    }
    open_card = {"employee_id": only_guard.id, "shift_id": morning.id, "position_id": guard.id, "date": "2026-10-26"}
    login_as(app, admin_user())

    response = _auto_generate(client, location.id, {"assignments": [frozen_card, open_card], "cards": [
        {"employee_id": both.id, "shift_id": morning.id, "date": str(SUNDAY)},
        {"employee_id": both.id, "shift_id": morning.id, "date": "2026-10-27"},
    ]})
    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    drafts = sorted(body["draft_assignments"], key=lambda a: a["employee_id"] != both.id)
    assert drafts == [
        {"location_id": location.id, **frozen_card},
        {"location_id": location.id, **open_card, "date": str(SUNDAY), "start_time": None, "end_time": None},
    ]
    assert [(u["position_id"], u["missing"]) for u in body["unfilled_slots"]] == [(supervisor.id, 1)]


def test_auto_generate_plans_the_open_cards_again(client, db_session, role_site):
    """Open cards are only a suggestion to replace, and a placement of the engine carries no hours."""
    location, supervisor, guard, morning, only_guard, both = role_site
    login_as(app, admin_user())

    response = _auto_generate(client, location.id, {
        "assignments": [{
            "employee_id": both.id, "shift_id": morning.id, "position_id": supervisor.id, "date": str(SUNDAY),
            "start_time": "08:30", "end_time": "14:00",
        }],
        "rows": [{"shift_id": morning.id, "position_id": guard.id}],
    })
    app.dependency_overrides.clear()

    body = response.json()
    assert [(a["employee_id"], a["position_id"], a["start_time"], a["end_time"]) for a in body["draft_assignments"]] == [
        (both.id, supervisor.id, None, None),
    ]
    # The frozen row was empty, so it stays empty
    assert [(u["position_id"], u["missing"]) for u in body["unfilled_slots"]] == [(guard.id, 1)]


def test_auto_generate_with_an_empty_freeze_schedules_everything(client, db_session, role_site):
    """The web client sends a JSON null when nothing is frozen; a body that freezes nothing is the same."""
    location, supervisor, guard, morning, only_guard, both = role_site
    card = {"employee_id": both.id, "shift_id": morning.id, "position_id": guard.id, "date": str(SUNDAY)}
    login_as(app, admin_user())

    responses = [
        client.post(
            f"/api/assignments/auto-generate/{location.id}", params={"start_date": str(SUNDAY)},
            content="null", headers={"Content-Type": "application/json"},
        ),
        _auto_generate(client, location.id, {"assignments": [card]}),
    ]
    app.dependency_overrides.clear()

    for response in responses:
        assert response.status_code == 200
        body = response.json()
        assert {(a["employee_id"], a["position_id"]) for a in body["draft_assignments"]} == {
            (only_guard.id, guard.id), (both.id, supervisor.id),
        }
        assert body["unfilled_slots"] == []


def test_auto_generate_reports_a_must_work_the_freeze_prevents(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    db_session.add(WeeklyConstraint(
        employee_id=only_guard.id, group_id=morning.constraint_group_id, date=SUNDAY, constraint_type=ConstraintType.MUST_WORK,
    ))
    db_session.commit()
    login_as(app, admin_user())

    response = _auto_generate(client, location.id, {"assignments": [], "dates": [str(SUNDAY)]})
    app.dependency_overrides.clear()

    body = response.json()
    assert body["draft_assignments"] == []
    assert body["warnings"] == [
        {"code": "must_work_frozen", "employee_id": only_guard.id, "shift_id": morning.id, "date": str(SUNDAY)},
    ]


def test_auto_generate_rejects_a_board_smart_sync_would_reject(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    elsewhere = make_location(db_session, "Elsewhere")
    stranger = make_employee(db_session, elsewhere, [default_position(elsewhere)])
    db_session.commit()
    login_as(app, admin_user())
    card = {"employee_id": both.id, "shift_id": morning.id, "position_id": guard.id, "date": str(SUNDAY)}

    boards = {
        "an employee of another location": [{**card, "employee_id": stranger.id}],
        "a date outside the week": [{**card, "date": "2026-11-01"}],
        "the same card twice": [card, card],
        "no role": [{k: v for k, v in card.items() if k != "position_id"}],
    }
    statuses = {
        name: _auto_generate(client, location.id, {"assignments": board, "dates": [str(SUNDAY)]}).status_code
        for name, board in boards.items()
    }
    app.dependency_overrides.clear()

    assert statuses == dict.fromkeys(boards, 422)


def test_auto_generate_with_a_freeze_out_of_scope_returns_404(client, db_session, role_site):
    location = role_site[0]
    login_as(app, scheduler_user([]))

    response = _auto_generate(client, location.id, {"assignments": [], "dates": [str(SUNDAY)]})
    app.dependency_overrides.clear()

    assert response.status_code == 404


# ==========================================
# Schedule check
# ==========================================


def _check(client, location_id, rows):
    return client.post(f"/api/assignments/check/{location_id}", params={"start_date": str(SUNDAY)}, json=rows)


def test_check_returns_the_broken_rules(client, db_session, role_site):
    """A night, then the next morning, in a role the employee doesn't hold."""
    location, supervisor, guard, morning, only_guard, both = role_site
    night = make_shift(db_session, location, "לילה", "23:00", "07:00")
    db_session.commit()
    login_as(app, admin_user())

    response = _check(client, location.id, [
        {"employee_id": only_guard.id, "shift_id": night.id, "date": "2026-10-25", "position_id": guard.id},
        {"employee_id": only_guard.id, "shift_id": morning.id, "date": "2026-10-26", "position_id": supervisor.id},
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    by_code = {v["code"]: v for v in body["violations"]}
    assert set(by_code) == {"short_rest", "position_not_held"}
    assert by_code["short_rest"]["rest_minutes"] == 0
    assert by_code["short_rest"]["cells"] == [
        {"shift_id": night.id, "date": "2026-10-25"}, {"shift_id": morning.id, "date": "2026-10-26"},
    ]
    assert by_code["position_not_held"]["position_id"] == supervisor.id
    assert by_code["position_not_held"]["date"] == "2026-10-26"
    # Nothing is saved
    assert db_session.query(Assignment).count() == 0


def test_check_uses_the_edited_hours(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    night = make_shift(db_session, location, "לילה", "23:00", "07:00")
    db_session.commit()
    login_as(app, admin_user())

    response = _check(client, location.id, [
        # Moved to 22:00-23:00: 8 hours before the next morning
        {"employee_id": only_guard.id, "shift_id": night.id, "date": "2026-10-25", "position_id": guard.id,
         "start_time": "22:00", "end_time": "23:00"},
        {"employee_id": only_guard.id, "shift_id": morning.id, "date": "2026-10-26", "position_id": guard.id},
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["violations"] == []


def test_check_counts_the_previous_week(client, db_session, role_site):
    """Saturday night of last week ends Sunday 07:00, when the Sunday morning starts."""
    location, supervisor, guard, morning, only_guard, both = role_site
    night = make_shift(db_session, location, "לילה", "23:00", "07:00")
    db_session.add(Assignment(
        location_id=location.id, employee_id=only_guard.id, shift_id=night.id,
        date=SUNDAY - datetime.timedelta(days=1), position_id=guard.id,
    ))
    db_session.commit()
    login_as(app, admin_user())

    response = _check(client, location.id, [
        {"employee_id": only_guard.id, "shift_id": morning.id, "date": str(SUNDAY), "position_id": guard.id},
    ])
    app.dependency_overrides.clear()

    violations = response.json()["violations"]
    assert [v["code"] for v in violations] == ["short_rest"]
    assert violations[0]["from_previous_week"] is True


def test_check_clean_board(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    login_as(app, admin_user())

    response = _check(client, location.id, [
        {"employee_id": only_guard.id, "shift_id": morning.id, "date": str(SUNDAY), "position_id": guard.id},
        {"employee_id": both.id, "shift_id": morning.id, "date": str(SUNDAY), "position_id": supervisor.id},
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"violations": [], "warnings": []}


def test_check_reports_a_short_minimum_as_a_warning(client, db_session, role_site):
    """One shift against a minimum of 3: a warning with the requested minimum, not a violation."""
    location, supervisor, guard, morning, only_guard, both = role_site
    only_guard.settings.min_shifts_per_week = 3
    db_session.commit()
    login_as(app, admin_user())

    response = _check(client, location.id, [
        {"employee_id": only_guard.id, "shift_id": morning.id, "date": str(SUNDAY), "position_id": guard.id},
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["violations"] == []
    assert body["warnings"] == [
        {"code": "min_shifts", "employee_id": only_guard.id, "cells": [], "count": 1, "limit": 3},
    ]


def test_check_rejects_rows_outside_the_week(client, db_session, role_site):
    location, supervisor, guard, morning, only_guard, both = role_site
    login_as(app, admin_user())

    response = _check(client, location.id, [
        {"employee_id": both.id, "shift_id": morning.id, "date": "2026-11-01", "position_id": guard.id},
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 422


def test_check_is_forbidden_for_employees(client, db_session, role_site):
    location = role_site[0]
    app.dependency_overrides[get_current_user] = lambda: User(id=902, email="employee@test.com", role="employee")

    response = _check(client, location.id, [])
    app.dependency_overrides.clear()

    assert response.status_code == 403


def test_check_of_a_location_out_of_scope_returns_404(client, db_session, role_site):
    location = role_site[0]
    login_as(app, scheduler_user([]))

    response = _check(client, location.id, [])
    app.dependency_overrides.clear()

    assert response.status_code == 404


def test_publishing_freezes_the_employees_default_constraints(client, db_session, role_site):
    """A published week keeps the marks it showed, even when the defaults change afterwards."""
    from app.core.enums import ConstraintType
    from app.core.models import EmployeeDefaultConstraint, WeeklyConstraint, WeeklyNote
    from sqlalchemy import select

    location, supervisor, guard, morning, only_guard, both = role_site
    today = datetime.date.today()
    week = today + datetime.timedelta(days=7 - (today.weekday() + 1) % 7)
    db_session.add(EmployeeDefaultConstraint(
        employee_id=only_guard.id, group_id=morning.constraint_group_id, day_of_week=0,
        constraint_type=ConstraintType.CANNOT_WORK,
    ))
    # The week records who published it, so the admin must be a stored user
    publisher = User(email="publisher@test.com", first_name="P", last_name="U", hashed_password="x", role="admin")
    db_session.add(publisher)
    db_session.commit()
    login_as(app, publisher)

    response = client.put("/api/assignments/publication", json={
        "location_id": location.id, "week_start_date": str(week), "is_published": True,
    })
    app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    db_session.expire_all()
    rows = db_session.execute(select(WeeklyConstraint)).scalars().all()
    assert [(r.employee_id, r.group_id, r.date, r.constraint_type) for r in rows] == [
        (only_guard.id, morning.constraint_group_id, week, ConstraintType.CANNOT_WORK),
    ]
    submitted = {
        n.employee_id for n in db_session.execute(select(WeeklyNote)).scalars() if n.submitted_at is not None
    }
    assert submitted == {only_guard.id, both.id}


# --- Publication status (GET / PUT /publication) ---

PUBLICATION_SUNDAY = datetime.date(2023, 10, 1)


def _get_publication(client, location_id: int):
    return client.get(
        "/api/assignments/publication",
        params={"location_id": location_id, "week_start_date": str(PUBLICATION_SUNDAY)},
    )


def test_get_publication_unauthorized(client):
    """No token, no publish status."""
    assert _get_publication(client, 1).status_code == 401


def test_get_publication_of_a_week_without_a_row_is_a_draft(client, db_session, site):
    """A week nobody has published yet comes back as an unpublished draft."""
    location = site[0]
    login_as(app, scheduler_user([location]))

    response = _get_publication(client, location.id)
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "location_id": location.id,
        "week_start_date": str(PUBLICATION_SUNDAY),
        "is_published": False,
        "published_at": None,
        "published_by_user_id": None,
    }


def test_employee_reads_the_publication_of_their_own_location(client, db_session, site):
    """Employees see whether their own location's week is published (the mobile schedule tab reads it)."""
    location, employee, shift, role = site
    db_session.add(ScheduleWeek(location_id=location.id, week_start_date=PUBLICATION_SUNDAY, is_published=True))
    db_session.commit()
    login_as(app, employee_user(db_session, employee))

    response = _get_publication(client, location.id)
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["is_published"] is True


def test_get_publication_of_a_location_out_of_scope_returns_404(client, db_session, site):
    location = site[0]
    login_as(app, scheduler_user([]))

    response = _get_publication(client, location.id)
    app.dependency_overrides.clear()

    assert response.status_code == 404


def test_employee_cannot_read_the_publication_of_another_location(client, db_session, site):
    """An employee's read scope is their own location only."""
    location = site[0]
    other = make_location(db_session, name="Other")
    other_employee = make_employee(db_session, other, [default_position(other)], primary=default_position(other))
    db_session.commit()
    login_as(app, employee_user(db_session, other_employee))

    response = _get_publication(client, location.id)
    app.dependency_overrides.clear()

    assert response.status_code == 404


def test_set_publication_of_a_location_out_of_scope_returns_404(client, db_session, site):
    location = site[0]
    login_as(app, scheduler_user([]))

    response = client.put("/api/assignments/publication", json={
        "location_id": location.id, "week_start_date": str(PUBLICATION_SUNDAY), "is_published": True,
    })
    app.dependency_overrides.clear()

    assert response.status_code == 404
    assert db_session.execute(select(ScheduleWeek)).first() is None


# ==========================================
# Auto-assign with long shifts
# ==========================================


@pytest.fixture
def short_site(db_session):
    """Two people who agreed to long shifts on Sunday, for its morning, evening and night."""
    location = make_location(db_session)
    general = default_position(location)
    morning = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    evening = make_shift(db_session, location, "ערב", "15:00", "23:00")
    night = make_shift(db_session, location, "לילה", "23:00", "07:00")
    for shift in (morning, evening, night):
        db_session.add(ShiftDemand(
            shift_definition_id=shift.id, day_of_week=0, position_id=general.id, required_employees=1,
        ))
    employees = [make_employee(db_session, location, [general], general) for _ in range(2)]
    for employee, shift in zip(employees, (morning, night)):
        db_session.add(WeeklyLongShift(employee_id=employee.id, group_id=shift.constraint_group_id, date=SUNDAY))
    db_session.commit()
    return location, general, evening, employees


def test_auto_generate_uses_long_shifts_only_when_asked(client, db_session, short_site):
    location, general, evening, (first, second) = short_site
    login_as(app, admin_user())
    url, week = f"/api/assignments/auto-generate/{location.id}", {"start_date": str(SUNDAY)}

    off = client.post(url, params=week)
    on = client.post(url, params={**week, "use_long_shifts": "true"})
    app.dependency_overrides.clear()

    assert off.status_code == on.status_code == 200
    assert off.json()["long_covers"] == []
    assert sum(slot["missing"] for slot in off.json()["unfilled_slots"]) == 1
    body = on.json()
    assert body["unfilled_slots"] == []
    assert body["long_covers"] == [{
        "shift_id": evening.id, "position_id": general.id, "date": str(SUNDAY), "employee_ids": [first.id, second.id],
    }]
    assert {(a["employee_id"], a["start_time"], a["end_time"]) for a in body["draft_assignments"]} == {
        (first.id, "07:00", "19:00"), (second.id, "19:00", "07:00"),
    }
    assert db_session.execute(select(Assignment)).scalars().all() == [], "Nothing is saved"


def test_auto_generate_keeps_a_frozen_long_pair_covering(client, db_session, short_site):
    """Freezing the pair and running again, with the option off, leaves the evening covered."""
    location, general, evening, _ = short_site
    login_as(app, admin_user())
    url, week = f"/api/assignments/auto-generate/{location.id}", {"start_date": str(SUNDAY)}
    pair = client.post(url, params={**week, "use_long_shifts": "true"}).json()["draft_assignments"]
    cards = [{key: value for key, value in card.items() if key != "location_id"} for card in pair]

    response = client.post(url, params=week, json={
        "assignments": cards,
        "cards": [{key: card[key] for key in ("employee_id", "shift_id", "date")} for card in cards],
    })
    app.dependency_overrides.clear()

    body = response.json()
    assert body["draft_assignments"] == pair
    assert body["unfilled_slots"] == [] and body["long_covers"] == []
