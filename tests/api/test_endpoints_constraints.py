import datetime

import pytest
from sqlalchemy import select
from app.api.dependencies import get_current_user, get_current_admin_user, get_current_scheduler_user
from app.core.models import (
    User, Location, Organization, Client, ConstraintGroup, Employee, EmployeeDefaultLongShift, ShiftDefinition,
    WeeklyConstraint, WeeklyLongShift, WeeklyNote,
)
from app.core.enums import ConstraintSource
from app.services import constraints_import_service, default_constraints_service
from app.services.constraint_group_service import create_group_for
from main import app
from tests.factories import admin_user, login_as, make_employee, make_location, make_shift, scheduler_user
from tests.parsers.mishmarot_page import CANT, PREFER, cell, constraints_page, employee_row



def override_get_current_scheduler_admin():
    """Simulates a logged-in admin passing the scheduler guard (admins skip the location scope check)."""
    return User(id=4, email="import_admin@test.com", role="admin", employee_id=None)


def test_import_mishmarot_html_mirrors_weekly_notes(client, db_session):
    """
    Importing a Mishmarot export replaces the week's notes of every mapped employee:
    a real comment overwrites the old note, a cyclic-marker-only comment clears it.
    """
    app.dependency_overrides[get_current_scheduler_user] = override_get_current_scheduler_admin

    org = Organization(name="Import Org")
    db_session.add(org)
    db_session.flush()
    client_db = Client(name="Import Client", organization_id=org.id)
    db_session.add(client_db)
    db_session.flush()
    location = Location(name="Import Loc", client_id=client_db.id)
    db_session.add(location)
    db_session.flush()

    morning = ShiftDefinition(location_id=location.id, name="Morning", start_time="07:00", end_time="15:00")
    create_group_for(morning)
    db_session.add(morning)
    emp_with_comment = Employee(location_id=location.id, mishmarot_id="323868125")
    emp_cycle_only = Employee(location_id=location.id, mishmarot_id="105737")
    db_session.add_all([emp_with_comment, emp_cycle_only])
    db_session.flush()

    week = datetime.date(2026, 10, 18)
    db_session.add_all([
        WeeklyNote(employee_id=emp_with_comment.id, week_start_date=week, note="old note"),
        WeeklyNote(employee_id=emp_cycle_only.id, week_start_date=week, note="typed in AutoShift"),
    ])
    db_session.commit()

    html_content = (
        "<script>var ovedData = new Array(3);"
        "ovedData[1]={ovedId:'105737', ovedName:'א', constrainsIsCycle:true,comments: '*מחזורי', remark:''};"
        "ovedData[2]={ovedId:'323868125', ovedName:'ב', constrainsIsCycle:false,"
        "comments: 'רוצה לפחות 3 משמרות &#128591;<br>', remark:''};"
        "ovedData[3]={ovedId:'999', ovedName:'ג', constrainsIsCycle:false,comments: 'לא ממופה', remark:''};"
        'ovedpotentialnotokR[1][2] =",1,";'
        "</script>"
    )

    response = client.post(
        "/api/constraints/import-html",
        data={"source": "mishmarot", "start_of_week": str(week), "location_id": str(location.id)},
        # Real exports are Windows-1255; the endpoint falls back to it after UTF-8 fails
        files={"file": ("weekly_constrains.html", html_content.encode("windows-1255"), "text/html")},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["imported_notes_count"] == 1
    assert body["missing_employees"] == [{"external_id": "999", "name": "ג"}]
    # Nothing marked for 105737 (only a cyclic marker); without a login it's named as in Mishmarot
    assert body["no_constraints_employees"] == [{"employee_id": emp_cycle_only.id, "name": "א"}]

    db_session.expire_all()
    week_rows = db_session.execute(select(WeeklyNote)).scalars().all()
    notes = {n.employee_id: n.note for n in week_rows if n.note is not None}
    assert notes == {emp_with_comment.id: "רוצה לפחות 3 משמרות 🙏"}
    # The import submits the week of every employee in the file, so it stops using their defaults
    assert {n.employee_id for n in week_rows if n.submitted_at} == {emp_with_comment.id, emp_cycle_only.id}

    constraints = db_session.execute(select(WeeklyConstraint)).scalars().all()
    assert [(c.employee_id, c.date) for c in constraints] == [(emp_with_comment.id, week)]


def test_import_without_shift_definitions_returns_error_code(client, db_session):
    """
    Importing into a location that has no shift definitions fails with a machine-readable code,
    and `detail` stays a plain string for clients that only read `detail`.
    """
    app.dependency_overrides[get_current_scheduler_user] = override_get_current_scheduler_admin

    org = Organization(name="No Shifts Org")
    db_session.add(org)
    db_session.flush()
    client_db = Client(name="No Shifts Client", organization_id=org.id)
    db_session.add(client_db)
    db_session.flush()
    location = Location(name="No Shifts Loc", client_id=client_db.id)
    db_session.add(location)
    db_session.flush()
    # A linked employee, so the import has something to write and reaches the shift lookup
    db_session.add(Employee(location_id=location.id, mishmarot_id="105737"))
    db_session.commit()

    html_content = (
        "<script>var ovedData = new Array(1);"
        "ovedData[1]={ovedId:'105737', ovedName:'א', constrainsIsCycle:false,comments: '', remark:''};"
        "</script>"
    )

    response = client.post(
        "/api/constraints/import-html",
        data={"source": "mishmarot", "start_of_week": "2026-10-25", "location_id": str(location.id)},
        files={"file": ("weekly_constrains.html", html_content.encode("utf-8"), "text/html")},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "import_no_shift_definitions"
    assert isinstance(body["detail"], str)
    assert db_session.execute(select(WeeklyConstraint)).scalars().all() == []


def test_import_rejects_non_html_file_with_error_code(client, db_session):
    """A non-HTML upload is rejected before parsing, with the import_invalid_file_type code."""
    location = make_location(db_session)
    db_session.commit()
    app.dependency_overrides[get_current_scheduler_user] = override_get_current_scheduler_admin

    response = client.post(
        "/api/constraints/import-html",
        data={"source": "yalam", "start_of_week": "2026-10-25", "location_id": str(location.id)},
        files={"file": ("constraints.txt", b"not html", "text/plain")},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 400
    assert response.json()["code"] == "import_invalid_file_type"


def test_import_maps_each_slot_to_every_shift_of_its_category(client, db_session):
    """
    A site with two morning shifts and no night shift: a Mishmarot morning block (tiv 1) blocks both
    mornings, and a night block (tiv 4) has no shift to land on, so it is skipped.
    """
    app.dependency_overrides[get_current_scheduler_user] = override_get_current_scheduler_admin

    org = Organization(name="Categories Org")
    db_session.add(org)
    db_session.flush()
    client_db = Client(name="Categories Client", organization_id=org.id)
    db_session.add(client_db)
    db_session.flush()
    location = Location(name="Categories Loc", client_id=client_db.id)
    db_session.add(location)
    db_session.flush()

    early = ShiftDefinition(location_id=location.id, name="בוקר א", start_time="06:00", end_time="14:00")
    late = ShiftDefinition(location_id=location.id, name="בוקר ב", start_time="07:00", end_time="15:00")
    evening = ShiftDefinition(location_id=location.id, name="ערב", start_time="15:00", end_time="23:00")
    employee = Employee(location_id=location.id, mishmarot_id="555")
    for shift in (early, late, evening):
        create_group_for(shift)
    db_session.add_all([early, late, evening, employee])
    db_session.commit()

    week = datetime.date(2026, 10, 25)
    html_content = (
        "<script>var ovedData = new Array(1);"
        "ovedData[1]={ovedId:'555', ovedName:'א', constrainsIsCycle:false,comments: '', remark:''};"
        'ovedpotentialnotokR[1][1] =",1,4,";'
        "</script>"
    )

    response = client.post(
        "/api/constraints/import-html",
        data={"source": "mishmarot", "start_of_week": str(week), "location_id": str(location.id)},
        files={"file": ("weekly_constrains.html", html_content.encode("utf-8"), "text/html")},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    constraints = db_session.execute(select(WeeklyConstraint)).scalars().all()
    assert {(c.employee_id, c.group_id, c.date) for c in constraints} == {
        (employee.id, early.constraint_group_id, week), (employee.id, late.constraint_group_id, week),
    }


def _yalam_day(morning: str = "", noon: str = "", evening: str = "") -> str:
    """One day cell of the Yalam table; each state is 'cant', 'want' or ''."""
    cells = "".join(
        f'<span class="wac-cell {state}" title="{name}">{name[0]}</span>'
        for name, state in (("בוקר", morning), ("צהריים", noon), ("ערב", evening))
    )
    return f'<td title=""><div class="wac-cells">{cells}</div></td>'


def test_yalam_import_stores_cannot_work_and_prefer_to(client, db_session):
    """
    Yalam 'cant' cells become cannot_work and 'want' cells prefer_to. On a row that holds a morning and
    an evening shift, a 'want' morning and a 'cant' noon on the same day store cannot_work.
    """
    location = make_location(db_session)
    morning = make_shift(db_session, location, "בוקר", "06:45", "15:00")
    evening = make_shift(db_session, location, "ערב", "14:45", "23:00")
    single = make_shift(db_session, location, "בוקר נפרד", "08:00", "16:00")
    old_evening_group = evening.constraint_group
    evening.constraint_group = morning.constraint_group
    db_session.delete(old_evening_group)
    employee = make_employee(db_session, location)
    employee.yalam_id = "108520"
    db_session.commit()
    login_as(app, admin_user())

    days = [_yalam_day() for _ in range(7)]
    days[0] = _yalam_day(morning="want", noon="cant")
    days[1] = _yalam_day(noon="want")
    days[2] = _yalam_day(morning="cant")
    html_content = (
        '<table class="wac-table"><tbody><tr><td class="wac-emp-col">'
        '<span class="wac-name">בילי</span><span class="wac-code">108520</span></td>'
        + "".join(days) + "</tr></tbody></table>"
    )

    response = client.post(
        "/api/constraints/import-html",
        data={"source": "yalam", "start_of_week": str(WEEK), "location_id": str(location.id)},
        files={"file": ("constraints.html", html_content.encode("utf-8"), "text/html")},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    mixed, alone = morning.constraint_group_id, single.constraint_group_id
    monday, tuesday = WEEK + datetime.timedelta(days=1), WEEK + datetime.timedelta(days=2)
    assert _stored(db_session) == {
        (mixed, WEEK, "cannot_work"), (alone, WEEK, "prefer_to"),
        (mixed, monday, "prefer_to"),
        (mixed, tuesday, "cannot_work"), (alone, tuesday, "cannot_work"),
    }
    assert response.json()["source"] == "yalam"


def test_import_without_a_source_detects_it_from_the_file(client, db_session):
    """Leaving the source out imports a Mishmarot export as Mishmarot, and the result names it."""
    location = make_location(db_session)
    make_shift(db_session, location, "בוקר", "07:00", "15:00")
    employee = make_employee(db_session, location)
    employee.mishmarot_id = "105737"
    db_session.commit()
    login_as(app, admin_user())

    html_content = (
        "<script>ovedData[1]={ovedId:'105737', ovedName:'א', constrainsIsCycle:false,comments: '', remark:''};"
        'ovedpotentialnotokR[1][1] =",1,";</script>'
    )
    response = client.post(
        "/api/constraints/import-html",
        data={"start_of_week": str(WEEK), "location_id": str(location.id)},
        files={"file": ("week.html", html_content.encode("windows-1255"), "text/html")},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["source"] == "mishmarot"
    assert response.json()["processed_employees_count"] == 1
    assert len(_stored(db_session)) == 1


def test_import_of_an_unknown_page_without_a_source_returns_error_code(client, db_session):
    """A page that is neither export can't be guessed: the user is asked to pick the source."""
    location = make_location(db_session)
    db_session.commit()
    login_as(app, admin_user())

    response = client.post(
        "/api/constraints/import-html",
        data={"start_of_week": str(WEEK), "location_id": str(location.id)},
        files={"file": ("page.html", b"<html><body>hello</body></html>", "text/html")},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 400
    assert response.json()["code"] == "import_source_not_detected"


def _import_constraints_page(client, location, start_of_week):
    """Uploads a synthetic Mishmarot constraints page of the week of 1 November 2026."""
    page = constraints_page(
        employee_row("0101", cell("2026-11-1", 1, CANT), cell("2026-11-3", 1, PREFER), cell("2026-11-4", 1, "new"),
                     note='<span class="color-blue-over">הערה</span>'),
        employee_row("999", cell("2026-11-1", 1, CANT), name="עובד ב"),
    )
    return client.post(
        "/api/constraints/import-html",
        data={"start_of_week": start_of_week, "location_id": str(location.id)},
        files={"file": ("week.html", page.encode("utf-8"), "text/html")},
    )


def _linked_location(db_session):
    location = make_location(db_session)
    make_shift(db_session, location, "בוקר", "07:00", "15:00")
    employee = make_employee(db_session, location)
    employee.mishmarot_id = "0101"
    db_session.commit()
    return location, employee


@pytest.mark.parametrize("start_of_week", ["2026-11-01", "2026-11-04"])
def test_import_of_the_mishmarot_constraints_page(client, db_session, start_of_week):
    """Marks land on the dates of the page's cells, whichever day of its week was chosen."""
    location, employee = _linked_location(db_session)
    login_as(app, admin_user())

    response = _import_constraints_page(client, location, start_of_week)
    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert (body["source"], body["department"], body["unrecognized_cells"]) == ("mishmarot", "מחלקה", 1)
    assert (body["processed_employees_count"], body["imported_notes_count"]) == (1, 1)
    assert body["missing_employees"] == [{"external_id": "999", "name": "עובד ב"}]
    rows = db_session.execute(select(WeeklyConstraint).order_by(WeeklyConstraint.date)).scalars().all()
    assert [(r.employee_id, r.date, r.constraint_type.value) for r in rows] == [
        (employee.id, datetime.date(2026, 11, 1), "cannot_work"),
        (employee.id, datetime.date(2026, 11, 3), "prefer_to"),
    ]


def test_import_of_another_weeks_constraints_page_writes_nothing(client, db_session):
    location, _ = _linked_location(db_session)
    login_as(app, admin_user())

    response = _import_constraints_page(client, location, "2026-11-08")
    app.dependency_overrides.clear()

    assert response.status_code == 400
    assert (response.json()["code"], response.json()["params"]) == (
        "import_week_mismatch", {"page_week": "2026-11-01"})
    assert db_session.execute(select(WeeklyConstraint)).scalars().all() == []
    assert db_session.execute(select(WeeklyNote)).scalars().all() == []


# --- Constraints-board rows (groups) ---

WEEK = datetime.date(2026, 10, 25)


def _twin_mornings(db_session):
    """A location whose two 06:45 mornings share one board row, plus an evening on its own row."""
    location = make_location(db_session)
    reception = make_shift(db_session, location, "בוקר קבלה", "06:45", "15:00")
    guard = make_shift(db_session, location, "בוקר מאבטח", "06:45", "15:00")
    evening = make_shift(db_session, location, "ערב", "14:45", "23:00")
    old_guard_group = guard.constraint_group
    guard.constraint_group = reception.constraint_group
    db_session.delete(old_guard_group)
    employee = make_employee(db_session, location)
    db_session.commit()
    return location, reception, guard, evening, employee


def _sync(client, employee_id, constraints):
    return client.post(
        "/api/constraints/sync",
        params={"employee_id": employee_id, "start_date": str(WEEK), "end_date": str(WEEK + datetime.timedelta(days=6))},
        json={"constraints": constraints},
    )


def _item(employee_id, on_date=WEEK, constraint_type="cannot_work", **row):
    return {"employee_id": employee_id, "date": str(on_date), "constraint_type": constraint_type, **row}


def _stored(db_session):
    db_session.expire_all()
    rows = db_session.execute(select(WeeklyConstraint)).scalars().all()
    return {(r.group_id, r.date, r.constraint_type.value) for r in rows}


def test_sync_by_group_stores_one_row_and_get_returns_it_per_shift(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, admin_user())

    saved = _sync(client, employee.id, [_item(employee.id, group_id=reception.constraint_group_id)])
    read = client.get(
        "/api/constraints/",
        params={"employee_id": employee.id, "start_date": str(WEEK), "end_date": str(WEEK + datetime.timedelta(days=6))},
    )
    app.dependency_overrides.clear()

    assert saved.status_code == 200
    assert _stored(db_session) == {(reception.constraint_group_id, WEEK, "cannot_work")}
    items = read.json()["constraints"]
    assert sorted(i["shift_id"] for i in items) == sorted([reception.id, guard.id])
    assert {i["group_id"] for i in items} == {reception.constraint_group_id}


def test_sync_by_legacy_shift_id_lands_on_the_shifts_row(client, db_session):
    """Installed mobile builds send one item per shift; both shifts of a row collapse into one row."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, admin_user())

    response = _sync(client, employee.id, [
        _item(employee.id, shift_id=reception.id),
        _item(employee.id, shift_id=guard.id),
        _item(employee.id, shift_id=evening.id),
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert _stored(db_session) == {
        (reception.constraint_group_id, WEEK, "cannot_work"), (evening.constraint_group_id, WEEK, "cannot_work"),
    }


def test_sync_rejects_conflicting_marks_on_one_row(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, admin_user())

    response = _sync(client, employee.id, [
        _item(employee.id, shift_id=reception.id),
        _item(employee.id, shift_id=guard.id, constraint_type="must_work"),
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 400
    assert _stored(db_session) == set()


def test_sync_rejects_a_row_of_another_location(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    elsewhere = make_shift(db_session, make_location(db_session, "Other"))
    db_session.commit()
    login_as(app, admin_user())

    by_group = _sync(client, employee.id, [_item(employee.id, group_id=elsewhere.constraint_group_id)])
    by_shift = _sync(client, employee.id, [_item(employee.id, shift_id=elsewhere.id)])
    app.dependency_overrides.clear()

    assert by_group.status_code == 400 and by_shift.status_code == 400


def test_sync_requires_a_group_or_a_shift(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, admin_user())

    response = _sync(client, employee.id, [_item(employee.id)])
    app.dependency_overrides.clear()

    assert response.status_code == 422


def test_sync_keeps_rows_of_groups_that_left_the_board(client, db_session):
    """A row kept as history in a group without shifts is neither returned nor deleted by a save."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    history = ConstraintGroup(location_id=location.id)
    db_session.add(history)
    db_session.flush()
    db_session.add(WeeklyConstraint(employee_id=employee.id, group_id=history.id, date=WEEK, constraint_type="cannot_work"))
    db_session.commit()
    login_as(app, admin_user())

    response = _sync(client, employee.id, [])
    read = client.get(
        "/api/constraints/",
        params={"employee_id": employee.id, "start_date": str(WEEK), "end_date": str(WEEK + datetime.timedelta(days=6))},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert read.json()["constraints"] == []
    assert _stored(db_session) == {(history.id, WEEK, "cannot_work")}


def test_scheduler_out_of_scope_cannot_sync(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, scheduler_user([]))

    response = _sync(client, employee.id, [_item(employee.id, group_id=reception.constraint_group_id)])
    app.dependency_overrides.clear()

    assert response.status_code == 404


def test_employee_cannot_touch_another_employees_constraints(client, db_session):
    """An employee reaches only their own board: saving or reading a colleague's is refused."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    colleague = make_employee(db_session, location)
    db_session.commit()
    login_as(app, _as_employee(employee))

    saved = _sync(client, colleague.id, [_item(colleague.id, group_id=reception.constraint_group_id)])
    read = client.get("/api/constraints/", params=_week_params(colleague.id, WEEK))
    app.dependency_overrides.clear()

    assert saved.status_code == 403
    assert read.status_code == 403
    assert "Not authorized" in saved.json()["detail"]
    assert _stored(db_session) == set()


def test_scheduler_in_scope_can_sync_must_work(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, scheduler_user([location]))

    response = _sync(client, employee.id, [
        _item(employee.id, group_id=reception.constraint_group_id, constraint_type="must_work"),
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert _stored(db_session) == {(reception.constraint_group_id, WEEK, "must_work")}


def test_manager_in_scope_can_sync_must_work(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    manager = User(id=903, email="manager@test.com", role="manager")
    manager.locations = [location]
    login_as(app, manager)

    response = _sync(client, employee.id, [
        _item(employee.id, group_id=evening.constraint_group_id, constraint_type="must_work"),
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert _stored(db_session) == {(evening.constraint_group_id, WEEK, "must_work")}


def test_employee_cannot_add_must_work(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, User(id=902, email="employee@test.com", role="employee", employee_id=employee.id))

    response = _sync(client, employee.id, [
        _item(employee.id, group_id=reception.constraint_group_id, constraint_type="must_work"),
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 403
    assert _stored(db_session) == set()


def test_employee_keeps_a_managers_must_work_when_saving(client, db_session):
    """Saving sends the whole week back, so a must_work a manager set is resent as-is and accepted."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    db_session.add(WeeklyConstraint(
        employee_id=employee.id, group_id=reception.constraint_group_id, date=WEEK, constraint_type="must_work",
    ))
    db_session.commit()
    login_as(app, User(id=902, email="employee@test.com", role="employee", employee_id=employee.id))

    response = _sync(client, employee.id, [
        _item(employee.id, group_id=reception.constraint_group_id, constraint_type="must_work"),
        _item(employee.id, group_id=evening.constraint_group_id, constraint_type="cannot_work"),
    ])
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert _stored(db_session) == {
        (reception.constraint_group_id, WEEK, "must_work"), (evening.constraint_group_id, WEEK, "cannot_work"),
    }


def test_employee_can_sync_prefer_to_and_reads_it_back_per_shift(client, db_session):
    """prefer_to is a soft wish, so (unlike must_work) an employee may set it on their own board."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, User(id=902, email="employee@test.com", role="employee", employee_id=employee.id))

    saved = _sync(client, employee.id, [
        _item(employee.id, group_id=reception.constraint_group_id, constraint_type="prefer_to"),
    ])
    read = client.get(
        "/api/constraints/",
        params={"employee_id": employee.id, "start_date": str(WEEK), "end_date": str(WEEK + datetime.timedelta(days=6))},
    )
    app.dependency_overrides.clear()

    assert saved.status_code == 200
    assert _stored(db_session) == {(reception.constraint_group_id, WEEK, "prefer_to")}
    items = read.json()["constraints"]
    assert sorted(i["shift_id"] for i in items) == sorted([reception.id, guard.id])
    assert {i["constraint_type"] for i in items} == {"prefer_to"}


# --- Default constraints (the employee's default week) ---

def _future_week() -> datetime.date:
    """A Sunday whose week hasn't ended, so an unsubmitted week uses the defaults."""
    today = datetime.date.today()
    return today + datetime.timedelta(days=7 - (today.weekday() + 1) % 7)


def _week_params(employee_id, week):
    return {"employee_id": employee_id, "start_date": str(week), "end_date": str(week + datetime.timedelta(days=6))}


def _put_defaults(client, employee_id, items):
    return client.put("/api/constraints/defaults", params={"employee_id": employee_id}, json={"constraints": items})


def _default(group_id, day_of_week, constraint_type="cannot_work"):
    return {"group_id": group_id, "day_of_week": day_of_week, "constraint_type": constraint_type}


def _as_employee(employee):
    return User(id=902, email="employee@test.com", role="employee", employee_id=employee.id)


def test_defaults_round_trip_and_replace(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, _as_employee(employee))

    first = _put_defaults(client, employee.id, [
        _default(reception.constraint_group_id, 0), _default(evening.constraint_group_id, 5, "prefer_to"),
    ])
    second = _put_defaults(client, employee.id, [_default(evening.constraint_group_id, 5, "cannot_work")])
    read = client.get("/api/constraints/defaults", params={"employee_id": employee.id})
    app.dependency_overrides.clear()

    assert first.status_code == 200 and len(first.json()["constraints"]) == 2
    assert second.status_code == 200
    assert read.json() == {
        "employee_id": employee.id,
        "constraints": [_default(evening.constraint_group_id, 5, "cannot_work")],
        "long_shifts": [],
    }


def test_defaults_refusals(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    other = make_employee(db_session, location)
    elsewhere = make_shift(db_session, make_location(db_session, "Other"))
    db_session.commit()
    login_as(app, _as_employee(employee))

    must_work = _put_defaults(client, employee.id, [_default(reception.constraint_group_id, 0, "must_work")])
    foreign_group = _put_defaults(client, employee.id, [_default(elsewhere.constraint_group_id, 0)])
    bad_day = _put_defaults(client, employee.id, [_default(reception.constraint_group_id, 7)])
    someone_else = client.get("/api/constraints/defaults", params={"employee_id": other.id})
    app.dependency_overrides.clear()

    assert must_work.status_code == 403
    assert foreign_group.status_code == 400
    assert bad_day.status_code == 422
    assert someone_else.status_code == 403


def test_employee_keeps_a_managers_default_must_work(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    manager = User(id=903, email="manager@test.com", role="manager")
    manager.locations = [location]
    login_as(app, manager)
    by_manager = _put_defaults(client, employee.id, [_default(reception.constraint_group_id, 0, "must_work")])

    login_as(app, _as_employee(employee))
    week = _future_week()
    resent = _put_defaults(client, employee.id, [
        _default(reception.constraint_group_id, 0, "must_work"), _default(evening.constraint_group_id, 1),
    ])
    # The week shows the default must_work, and saving it back as loaded is accepted
    saved_week = _sync_week(client, employee.id, week, [
        _item(employee.id, week, "must_work", group_id=reception.constraint_group_id),
    ])
    app.dependency_overrides.clear()

    assert by_manager.status_code == 200
    assert resent.status_code == 200
    assert saved_week.status_code == 200, saved_week.text


def _sync_week(client, employee_id, week, constraints, note=None):
    body = {"constraints": constraints}
    if note is not None:
        body["note"] = note
    return client.post("/api/constraints/sync", params=_week_params(employee_id, week), json=body)


def test_unsubmitted_week_shows_the_defaults_until_saved(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    login_as(app, _as_employee(employee))

    _put_defaults(client, employee.id, [_default(reception.constraint_group_id, 1)])
    before = client.get("/api/constraints/", params=_week_params(employee.id, week)).json()
    saved = _sync_week(client, employee.id, week, [])
    after = client.get("/api/constraints/", params=_week_params(employee.id, week)).json()
    app.dependency_overrides.clear()

    monday = str(week + datetime.timedelta(days=1))
    assert before["uses_defaults"] is True
    # One item per shift of the row, with no stored id
    assert sorted(i["shift_id"] for i in before["constraints"]) == sorted([reception.id, guard.id])
    assert {(i["date"], i["id"], i["group_id"]) for i in before["constraints"]} == {
        (monday, None, reception.constraint_group_id),
    }
    assert saved.status_code == 200
    assert after == {"constraints": [], "note": None, "uses_defaults": False, "long_shifts": []}
    assert _stored(db_session) == set()


def test_a_week_with_saved_rows_ignores_the_defaults(client, db_session):
    """Rows written without a marker (legacy weeks, seeds) still decide the week."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    db_session.add(WeeklyConstraint(
        employee_id=employee.id, group_id=evening.constraint_group_id, date=week, constraint_type="prefer_to",
    ))
    db_session.commit()
    login_as(app, admin_user())

    _put_defaults(client, employee.id, [_default(reception.constraint_group_id, 1)])
    read = client.get("/api/constraints/", params=_week_params(employee.id, week)).json()
    app.dependency_overrides.clear()

    assert read["uses_defaults"] is False
    assert [(i["group_id"], i["constraint_type"]) for i in read["constraints"]] == [
        (evening.constraint_group_id, "prefer_to"),
    ]


def test_a_past_week_never_uses_the_defaults(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, admin_user())

    _put_defaults(client, employee.id, [_default(reception.constraint_group_id, 1)])
    read = client.get("/api/constraints/", params=_week_params(employee.id, WEEK)).json()
    app.dependency_overrides.clear()

    assert read == {"constraints": [], "note": None, "uses_defaults": False, "long_shifts": []}


def test_saving_a_note_submits_the_week_and_keeps_the_note(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    login_as(app, _as_employee(employee))

    _put_defaults(client, employee.id, [_default(reception.constraint_group_id, 1)])
    _sync_week(client, employee.id, week, [], note="חופש")
    # A later save without a note leaves the note as it is
    _sync_week(client, employee.id, week, [])
    read = client.get("/api/constraints/", params=_week_params(employee.id, week)).json()
    app.dependency_overrides.clear()

    assert read == {"constraints": [], "note": "חופש", "uses_defaults": False, "long_shifts": []}


# --- Submission status (who still shows their defaults) ---

def _status(client, location_id, week):
    return client.get(
        "/api/constraints/submission-status", params={"location_id": location_id, "week_start": str(week)}
    )


def test_submission_status_lists_employees_until_they_save(client, db_session):
    """Empty and non-empty defaults both count as not submitted; saving (even an empty week) submits."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    with_defaults = make_employee(db_session, location)
    saver = make_employee(db_session, location)
    inactive = make_employee(db_session, location)
    inactive.is_active = False
    db_session.commit()
    week = _future_week()
    login_as(app, scheduler_user([location]))

    _put_defaults(client, with_defaults.id, [_default(reception.constraint_group_id, 1)])
    before = _status(client, location.id, week)
    _sync_week(client, saver.id, week, [])
    # Any date of the week names the week
    after = _status(client, location.id, week + datetime.timedelta(days=3))
    app.dependency_overrides.clear()

    assert before.status_code == 200
    assert before.json() == {
        "week_start": str(week), "pending_employee_ids": sorted([employee.id, with_defaults.id, saver.id]),
    }
    assert after.json() == {"week_start": str(week), "pending_employee_ids": sorted([employee.id, with_defaults.id])}


def test_submission_status_counts_saved_rows_as_submitted(client, db_session):
    """Rows written without a marker (legacy weeks, seeds) decide the week."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    db_session.add(WeeklyConstraint(
        employee_id=employee.id, group_id=evening.constraint_group_id, date=week, constraint_type="prefer_to",
    ))
    db_session.commit()
    login_as(app, admin_user())

    response = _status(client, location.id, week)
    app.dependency_overrides.clear()

    assert response.json()["pending_employee_ids"] == []


def test_submission_status_is_empty_after_publishing_and_for_past_weeks(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    default_constraints_service.freeze_week(db_session, location.id, week)
    db_session.commit()
    login_as(app, admin_user())

    published = _status(client, location.id, week)
    past = _status(client, location.id, WEEK)
    app.dependency_overrides.clear()

    assert published.json()["pending_employee_ids"] == []
    assert past.json() == {"week_start": str(WEEK), "pending_employee_ids": []}


def test_submission_status_refusals(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()

    login_as(app, scheduler_user([]))
    out_of_scope = _status(client, location.id, week)
    app.dependency_overrides.clear()
    # Only get_current_user is overridden, so the real scheduler guard runs
    app.dependency_overrides[get_current_user] = lambda: _as_employee(employee)
    as_employee = _status(client, location.id, week)
    app.dependency_overrides.clear()

    assert out_of_scope.status_code == 404
    assert as_employee.status_code == 403


# --- Data scope of schedulers ---


def _import_txt(client, location_id):
    """An import whose file is rejected only after the scope check."""
    return client.post(
        "/api/constraints/import-html",
        data={"source": "yalam", "start_of_week": "2026-10-25", "location_id": str(location_id)},
        files={"file": ("constraints.txt", b"not html", "text/plain")},
    )


def test_scheduler_of_another_location_cannot_reach_the_employee(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    elsewhere = make_location(db_session, "Elsewhere")
    db_session.commit()
    login_as(app, scheduler_user([elsewhere]))

    read = client.get("/api/constraints/", params=_week_params(employee.id, WEEK))
    defaults = client.get("/api/constraints/defaults", params={"employee_id": employee.id})
    missing = client.get("/api/constraints/defaults", params={"employee_id": 9999})
    app.dependency_overrides.clear()

    assert (read.status_code, read.json()["detail"]) == (404, "Employee not found or access denied")
    assert defaults.status_code == 404
    assert missing.json() == defaults.json()


def test_client_link_reaches_the_board_and_the_submission_status(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    login_as(app, scheduler_user(clients=[location.client]))

    read = client.get("/api/constraints/", params=_week_params(employee.id, WEEK))
    submission = _status(client, location.id, _future_week())
    app.dependency_overrides.clear()

    assert read.status_code == 200
    assert submission.status_code == 200


def test_import_checks_the_scope_before_the_file(client, db_session):
    """Out of scope is a 404 even for a bad file; a client link passes the check and reaches the file check."""
    location = make_location(db_session, "Target")
    elsewhere = make_location(db_session, "Elsewhere")
    db_session.commit()

    login_as(app, scheduler_user([elsewhere]))
    out_of_scope = _import_txt(client, location.id)
    login_as(app, scheduler_user(clients=[location.client]))
    in_scope = _import_txt(client, location.id)
    app.dependency_overrides.clear()

    assert (out_of_scope.status_code, out_of_scope.json()["detail"]) == (404, "Location not found or access denied")
    assert in_scope.status_code == 400
    assert in_scope.json()["code"] == "import_invalid_file_type"


def test_admin_gets_404_for_a_missing_location(client, db_session):
    """Admins reach every location, but one that doesn't exist is a 404 (the import never reaches the file)."""
    login_as(app, admin_user())

    submission = _status(client, 9999, _future_week())
    imported = _import_txt(client, 9999)
    app.dependency_overrides.clear()

    assert submission.status_code == 404
    assert (imported.status_code, imported.json()["detail"]) == (404, "Location not found or access denied")


# --- Long-shift marks (consent to a 12-hour shift, beside the constraints) ---


def _long(shift, on_date):
    return {"group_id": shift.constraint_group_id, "date": str(on_date)}


def _default_long(shift, day_of_week):
    return {"group_id": shift.constraint_group_id, "day_of_week": day_of_week}


def _save_week(client, employee_id, week, constraints=(), **body):
    """Saves the week; long_shifts is sent only when it is passed."""
    return client.post(
        "/api/constraints/sync", params=_week_params(employee_id, week), json={"constraints": list(constraints), **body},
    )


def _save_defaults(client, employee_id, constraints=(), **body):
    return client.put(
        "/api/constraints/defaults", params={"employee_id": employee_id}, json={"constraints": list(constraints), **body},
    )


def _read_week(client, employee_id, week):
    return client.get("/api/constraints/", params=_week_params(employee_id, week)).json()


def _stored_long(db_session):
    db_session.expire_all()
    rows = db_session.execute(select(WeeklyLongShift)).scalars().all()
    return {(r.employee_id, r.group_id, r.date) for r in rows}


def _add_default_long(db_session, employee, shift, day_of_week):
    db_session.add(EmployeeDefaultLongShift(
        employee_id=employee.id, group_id=shift.constraint_group_id, day_of_week=day_of_week,
    ))
    db_session.commit()


def test_long_shifts_round_trip_on_every_row_and_combine_with_prefer(client, db_session):
    """The employee marks their own board; an evening row works too, and duplicates collapse."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    login_as(app, _as_employee(employee))

    saved = _save_week(
        client, employee.id, week,
        [_item(employee.id, week, "prefer_to", group_id=reception.constraint_group_id)],
        long_shifts=[_long(reception, week), _long(reception, week), _long(evening, week)],
    )
    read = _read_week(client, employee.id, week)
    app.dependency_overrides.clear()

    assert saved.status_code == 200, saved.text
    # One item per row, though the morning row holds two shifts
    assert sorted(read["long_shifts"], key=lambda m: m["group_id"]) == sorted(
        [_long(reception, week), _long(evening, week)], key=lambda m: m["group_id"]
    )
    assert {c["constraint_type"] for c in read["constraints"]} == {"prefer_to"}


def test_a_long_shift_on_a_cannot_work_cell_is_dropped(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    login_as(app, admin_user())

    blocked = [_item(employee.id, week, group_id=reception.constraint_group_id)]
    saved = _save_week(client, employee.id, week, blocked, long_shifts=[_long(reception, week)])
    default = _save_defaults(
        client, employee.id, [_default(evening.constraint_group_id, 2)], long_shifts=[_default_long(evening, 2)],
    )
    app.dependency_overrides.clear()

    assert saved.status_code == 200
    assert _stored_long(db_session) == set()
    assert default.json()["long_shifts"] == []


def test_leaving_long_shifts_out_keeps_them_and_an_empty_list_clears_them(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    login_as(app, admin_user())
    mark = [_long(evening, week)]
    default_mark = [_default_long(evening, 3)]

    _save_week(client, employee.id, week, long_shifts=mark)
    _save_week(client, employee.id, week)
    kept = _read_week(client, employee.id, week)["long_shifts"]
    _save_week(client, employee.id, week, long_shifts=[])
    cleared = _read_week(client, employee.id, week)["long_shifts"]

    _save_defaults(client, employee.id, long_shifts=default_mark)
    kept_default = _save_defaults(client, employee.id).json()["long_shifts"]
    cleared_default = _save_defaults(client, employee.id, long_shifts=[]).json()["long_shifts"]
    app.dependency_overrides.clear()

    assert (kept, cleared) == (mark, [])
    assert (kept_default, cleared_default) == (default_mark, [])


def test_long_shift_refusals_write_nothing(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    elsewhere = make_shift(db_session, make_location(db_session, "Elsewhere"))
    db_session.commit()
    week = _future_week()
    login_as(app, _as_employee(employee))

    foreign = _save_week(client, employee.id, week, long_shifts=[_long(elsewhere, week)])
    late = _save_week(client, employee.id, week, long_shifts=[_long(evening, week + datetime.timedelta(days=7))])
    foreign_default = _save_defaults(client, employee.id, long_shifts=[_default_long(elsewhere, 0)])
    bad_day = _save_defaults(client, employee.id, long_shifts=[_default_long(evening, 7)])
    app.dependency_overrides.clear()

    assert (foreign.status_code, late.status_code, foreign_default.status_code) == (400, 400, 400)
    assert bad_day.status_code == 422
    assert _stored_long(db_session) == set()


def test_long_shifts_of_an_employee_out_of_scope_are_not_found(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    elsewhere = make_location(db_session, "Elsewhere")
    db_session.commit()
    week = _future_week()
    login_as(app, scheduler_user([elsewhere]))

    weekly = _save_week(client, employee.id, week, long_shifts=[_long(evening, week)])
    default = _save_defaults(client, employee.id, long_shifts=[_default_long(evening, 0)])
    app.dependency_overrides.clear()

    assert (weekly.status_code, default.status_code) == (404, 404)
    assert _stored_long(db_session) == set()


def test_default_long_shifts_fill_an_unsubmitted_week(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    login_as(app, _as_employee(employee))

    _save_defaults(client, employee.id, long_shifts=[_default_long(evening, 1)])
    unsaved = _read_week(client, employee.id, week)
    past = _read_week(client, employee.id, WEEK)
    _save_week(client, employee.id, week, long_shifts=[])
    saved = _read_week(client, employee.id, week)
    app.dependency_overrides.clear()

    assert unsaved["uses_defaults"] is True
    assert unsaved["long_shifts"] == [_long(evening, week + datetime.timedelta(days=1))]
    assert past["long_shifts"] == []
    assert saved["long_shifts"] == []


def test_saving_a_default_week_without_long_shifts_keeps_the_default_ones(client, db_session):
    """An older client doesn't send long_shifts: its first save of the week must not lose them."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    _add_default_long(db_session, employee, evening, 1)
    login_as(app, _as_employee(employee))

    _save_week(client, employee.id, week)
    read = _read_week(client, employee.id, week)
    app.dependency_overrides.clear()

    assert read["uses_defaults"] is False
    assert read["long_shifts"] == [_long(evening, week + datetime.timedelta(days=1))]


def test_publishing_freezes_the_default_long_shifts(client, db_session):
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    week = _future_week()
    _add_default_long(db_session, employee, evening, 1)
    login_as(app, admin_user())

    default_constraints_service.freeze_week(db_session, location.id, week)
    db_session.commit()
    _save_defaults(client, employee.id, long_shifts=[_default_long(reception, 4)])
    read = _read_week(client, employee.id, week)
    app.dependency_overrides.clear()

    assert read["long_shifts"] == [_long(evening, week + datetime.timedelta(days=1))]


def test_an_import_keeps_saved_and_default_long_shifts(client, db_session):
    """A source without long shifts (an HTML export, Mishmarot) keeps them. A cell the import blocks shows none."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    on_defaults = make_employee(db_session, location)
    employee.yalam_id, on_defaults.yalam_id = "1", "2"
    week = _future_week()
    monday = week + datetime.timedelta(days=1)
    db_session.add(WeeklyLongShift(employee_id=employee.id, group_id=evening.constraint_group_id, date=week))
    db_session.add(WeeklyNote(employee_id=employee.id, week_start_date=week, submitted_at=datetime.datetime.now()))
    _add_default_long(db_session, on_defaults, evening, 1)
    _add_default_long(db_session, on_defaults, reception, 1)

    constraints_import_service.import_parsed_constraints(
        # Employee 2 can't work Monday morning
        db_session, ConstraintSource.YALAM, {"1": [(3, 0)], "2": [(1, 0)]}, None, week, location.id,
    )
    db_session.commit()
    login_as(app, admin_user())
    saved = _read_week(client, employee.id, week)
    was_default = _read_week(client, on_defaults.id, week)
    app.dependency_overrides.clear()

    assert saved["long_shifts"] == [_long(evening, week)]
    assert was_default["uses_defaults"] is False
    assert was_default["long_shifts"] == [_long(evening, monday)]


def test_long_shifts_of_a_row_no_longer_on_the_board_are_hidden(client, db_session):
    """Sending one back in the next save would be refused, so the board never gets it."""
    location, reception, guard, evening, employee = _twin_mornings(db_session)
    old_group = ConstraintGroup(location_id=location.id)
    db_session.add(old_group)
    db_session.flush()
    week = _future_week()
    db_session.add(WeeklyLongShift(employee_id=employee.id, group_id=old_group.id, date=week))
    db_session.add(WeeklyNote(employee_id=employee.id, week_start_date=week, submitted_at=datetime.datetime.now()))
    db_session.commit()
    login_as(app, admin_user())

    read = _read_week(client, employee.id, week)
    app.dependency_overrides.clear()

    assert read["long_shifts"] == []
