"""Shift definitions (hours, category, order) and demand per role: the weekly view and date overrides."""
import datetime

from app.core.models import Assignment, ShiftDefinition, ShiftDemand, ShiftDemandOverride
from app.services.constraint_group_service import create_group_for
from main import app
from tests.factories import (
    admin_user,
    default_position,
    login_as,
    make_employee,
    make_location,
    make_position,
    make_shift,
    scheduler_user,
)

SUNDAY = "2026-10-25"


def test_create_normalizes_and_validates_hours(client, db_session):
    location = make_location(db_session)
    db_session.commit()
    login_as(app, admin_user())

    def create(start, end):
        return client.post(
            "/api/shift-definitions/",
            json={"location_id": location.id, "name": "בוקר", "start_time": start, "end_time": end},
        )

    created = create("7:00", "15:00")
    out_of_range = create("25:00", "15:00")
    same_time = create("08:00", "08:00")
    app.dependency_overrides.clear()

    assert created.status_code == 201
    assert (created.json()["start_time"], created.json()["category"]) == ("07:00", "morning")
    assert out_of_range.status_code == 422
    assert same_time.status_code == 422 and same_time.json()["code"] == "shift_invalid_hours"


def test_update_checks_the_merged_hours(client, db_session):
    location = make_location(db_session)
    shift = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    db_session.commit()
    login_as(app, admin_user())

    ends_when_it_starts = client.put(f"/api/shift-definitions/{shift.id}", json={"end_time": "07:00"})
    null_start_is_ignored = client.put(f"/api/shift-definitions/{shift.id}", json={"start_time": None, "end_time": "16:00"})
    app.dependency_overrides.clear()

    assert ends_when_it_starts.status_code == 422 and ends_when_it_starts.json()["code"] == "shift_invalid_hours"
    assert null_start_is_ignored.status_code == 200
    assert (null_start_is_ignored.json()["start_time"], null_start_is_ignored.json()["end_time"]) == ("07:00", "16:00")


def test_update_changes_name_and_hours_and_category_follows(client, db_session):
    location = make_location(db_session)
    shift = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    db_session.commit()
    login_as(app, admin_user())

    response = client.put(
        f"/api/shift-definitions/{shift.id}",
        json={"name": "ערב", "start_time": "15:00", "end_time": "23:00"},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["start_time"], body["end_time"], body["category"]) == ("ערב", "15:00", "23:00", "evening")


def test_update_and_delete_of_a_missing_shift_are_404(client, db_session):
    login_as(app, admin_user())

    updated = client.put("/api/shift-definitions/999999", json={"name": "ערב"})
    deleted = client.delete("/api/shift-definitions/999999")
    app.dependency_overrides.clear()

    assert updated.status_code == 404
    assert deleted.status_code == 404


def test_delete_of_a_scheduled_shift_is_refused_and_keeps_everything(client, db_session):
    location = make_location(db_session)
    position = default_position(location)
    shift = make_shift(db_session, location)
    employee = make_employee(db_session, location, [position], position)
    db_session.add(ShiftDemand(shift_definition_id=shift.id, day_of_week=0, position_id=position.id, required_employees=1))
    db_session.add(Assignment(
        location_id=location.id,
        employee_id=employee.id,
        shift_id=shift.id,
        date=datetime.date(2026, 10, 25),
        position_id=position.id,
    ))
    db_session.commit()
    shift_id = shift.id
    login_as(app, admin_user())

    response = client.delete(f"/api/shift-definitions/{shift_id}")
    app.dependency_overrides.clear()

    assert response.status_code == 409 and response.json()["code"] == "shift_in_use"
    db_session.expire_all()
    assert db_session.get(ShiftDefinition, shift_id) is not None
    assert db_session.query(ShiftDemand).filter_by(shift_definition_id=shift_id).count() == 1
    assert db_session.query(Assignment).filter_by(shift_id=shift_id).count() == 1


def test_delete_of_an_unscheduled_shift_removes_its_demand(client, db_session):
    location = make_location(db_session)
    position = default_position(location)
    shift = make_shift(db_session, location)
    db_session.add(ShiftDemand(shift_definition_id=shift.id, day_of_week=0, position_id=position.id, required_employees=1))
    db_session.add(ShiftDemandOverride(
        shift_definition_id=shift.id, date=datetime.date(2026, 10, 25), position_id=position.id, required_employees=2,
    ))
    db_session.commit()
    shift_id = shift.id
    login_as(app, admin_user())

    response = client.delete(f"/api/shift-definitions/{shift_id}")
    app.dependency_overrides.clear()

    assert response.status_code == 204
    db_session.expire_all()
    assert db_session.get(ShiftDefinition, shift_id) is None
    assert db_session.query(ShiftDemand).filter_by(shift_definition_id=shift_id).count() == 0
    assert db_session.query(ShiftDemandOverride).filter_by(shift_definition_id=shift_id).count() == 0


def test_delete_by_a_scheduler_of_another_location_is_refused(client, db_session):
    location = make_location(db_session)
    other_location = make_location(db_session, "Other")
    shift = make_shift(db_session, location)
    db_session.commit()
    shift_id = shift.id
    login_as(app, scheduler_user([other_location]))

    response = client.delete(f"/api/shift-definitions/{shift_id}")
    app.dependency_overrides.clear()

    assert response.status_code == 404
    db_session.expire_all()
    assert db_session.get(ShiftDefinition, shift_id) is not None


def test_list_follows_the_work_day_with_categories(client, db_session):
    """Morning, evening, then the 00:00 night (the night after its day); a row with invalid hours is still listed, last."""
    location = make_location(db_session)
    night = make_shift(db_session, location, "לילה", "00:00", "08:00")
    legacy = ShiftDefinition(location_id=location.id, name="ישן", start_time="abc", end_time="15:00")
    create_group_for(legacy)
    db_session.add(legacy)
    evening = make_shift(db_session, location, "ערב", "16:00", "00:00")
    morning = make_shift(db_session, location, "בוקר", "08:00", "16:00")
    db_session.commit()
    login_as(app, admin_user())

    response = client.get("/api/shift-definitions/", params={"location_id": location.id})
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert [(s["id"], s["category"]) for s in response.json()] == [
        (morning.id, "morning"), (evening.id, "evening"), (night.id, "night"), (legacy.id, None),
    ]
    assert {s["sort_order"] for s in response.json()} == {0}


def _list_ids(client, location_id):
    return [s["id"] for s in client.get("/api/shift-definitions/", params={"location_id": location_id}).json()]


def test_list_follows_sort_order_after_a_reorder(client, db_session):
    """A scheduler puts the 02:00 night first; the other shifts keep their places after it."""
    location = make_location(db_session)
    night = make_shift(db_session, location, "לילה", "02:00", "08:00")
    evening = make_shift(db_session, location, "ערב", "15:00", "23:00")
    morning = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    db_session.commit()
    login_as(app, scheduler_user([location]))

    before = _list_ids(client, location.id)
    updates = [
        client.put(f"/api/shift-definitions/{shift_id}", json={"sort_order": order})
        for order, shift_id in enumerate([night.id, morning.id, evening.id])
    ]
    after = _list_ids(client, location.id)
    app.dependency_overrides.clear()

    assert before == [morning.id, evening.id, night.id]
    assert all(r.status_code == 200 for r in updates)
    assert updates[0].json()["sort_order"] == 0 and updates[2].json()["sort_order"] == 2
    assert after == [night.id, morning.id, evening.id]


def test_create_joins_by_hours_until_reordered_then_goes_last(client, db_session):
    location = make_location(db_session)
    evening = make_shift(db_session, location, "ערב", "15:00", "23:00")
    db_session.commit()
    login_as(app, scheduler_user([location]))

    def create(name, start, end):
        return client.post(
            "/api/shift-definitions/",
            json={"location_id": location.id, "name": name, "start_time": start, "end_time": end},
        ).json()

    # Untouched location: the new morning shift gets 0 and sorts before the evening by its hours
    morning = create("בוקר", "07:00", "15:00")
    untouched = _list_ids(client, location.id)

    # Reordered: evening first, then morning; a new shift goes after the last one
    client.put(f"/api/shift-definitions/{evening.id}", json={"sort_order": 0})
    client.put(f"/api/shift-definitions/{morning['id']}", json={"sort_order": 1})
    early = create("מוקדם", "05:00", "13:00")
    reordered = _list_ids(client, location.id)
    app.dependency_overrides.clear()

    assert morning["sort_order"] == 0
    assert untouched == [morning["id"], evening.id]
    assert early["sort_order"] == 2
    assert reordered == [evening.id, morning["id"], early["id"]]


def test_negative_sort_order_is_422(client, db_session):
    location = make_location(db_session)
    shift = make_shift(db_session, location)
    db_session.commit()
    login_as(app, admin_user())

    response = client.put(f"/api/shift-definitions/{shift.id}", json={"sort_order": -1})
    app.dependency_overrides.clear()

    assert response.status_code == 422


def test_reorder_by_a_scheduler_of_another_location_is_404(client, db_session):
    location = make_location(db_session)
    other_location = make_location(db_session, "Other")
    shift = make_shift(db_session, location)
    db_session.commit()
    shift_id = shift.id
    login_as(app, scheduler_user([other_location]))

    response = client.put(f"/api/shift-definitions/{shift_id}", json={"sort_order": 3})
    app.dependency_overrides.clear()

    assert response.status_code == 404
    db_session.expire_all()
    assert db_session.get(ShiftDefinition, shift_id).sort_order == 0


def test_new_shift_has_the_default_look(client, db_session):
    location = make_location(db_session)
    db_session.commit()
    login_as(app, admin_user())

    response = client.post(
        "/api/shift-definitions/",
        json={"location_id": location.id, "name": "בוקר", "start_time": "07:00", "end_time": "15:00"},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 201
    assert (response.json()["divider_below"], response.json()["color"]) == ("auto", None)


def test_update_sets_and_clears_the_look(client, db_session):
    """The divider and colour are saved and listed; an explicit null clears the colour, not the name."""
    location = make_location(db_session)
    shift = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    db_session.commit()
    login_as(app, scheduler_user([location]))

    styled = client.put(f"/api/shift-definitions/{shift.id}", json={"divider_below": "thick", "color": "#dbeafe"})
    listed = client.get("/api/shift-definitions/", params={"location_id": location.id}).json()
    cleared = client.put(f"/api/shift-definitions/{shift.id}", json={"color": None, "name": None})
    app.dependency_overrides.clear()

    assert styled.status_code == 200
    assert (styled.json()["divider_below"], styled.json()["color"]) == ("thick", "DBEAFE")
    assert (listed[0]["divider_below"], listed[0]["color"]) == ("thick", "DBEAFE")
    assert cleared.status_code == 200
    body = cleared.json()
    assert (body["color"], body["divider_below"], body["name"]) == (None, "thick", "בוקר")
    db_session.expire_all()
    saved = db_session.get(ShiftDefinition, shift.id)
    assert (saved.divider_below, saved.color) == ("thick", None)


def test_unknown_divider_or_colour_is_422(client, db_session):
    location = make_location(db_session)
    shift = make_shift(db_session, location)
    db_session.commit()
    login_as(app, admin_user())

    bad_divider = client.put(f"/api/shift-definitions/{shift.id}", json={"divider_below": "huge"})
    bad_color = client.put(f"/api/shift-definitions/{shift.id}", json={"color": "blue"})
    app.dependency_overrides.clear()

    assert bad_divider.status_code == 422
    assert bad_color.status_code == 422


def test_look_change_by_a_scheduler_of_another_location_is_404(client, db_session):
    location = make_location(db_session)
    other_location = make_location(db_session, "Other")
    shift = make_shift(db_session, location)
    db_session.commit()
    shift_id = shift.id
    login_as(app, scheduler_user([other_location]))

    response = client.put(f"/api/shift-definitions/{shift_id}", json={"color": "DBEAFE", "divider_below": "thick"})
    app.dependency_overrides.clear()

    assert response.status_code == 404
    db_session.expire_all()
    saved = db_session.get(ShiftDefinition, shift_id)
    assert (saved.divider_below, saved.color) == ("auto", None)


def test_weekly_demand_is_per_role_and_dense(client, db_session):
    location = make_location(db_session)
    general = default_position(location)
    guard = make_position(db_session, location, "מאבטח")
    morning = make_shift(db_session, location)
    db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=0, position_id=guard.id, required_employees=2))
    db_session.commit()
    login_as(app, admin_user())

    response = client.get("/api/shift-definitions/weekly-demand", params={"location_id": location.id, "start_date": SUNDAY})
    app.dependency_overrides.clear()

    cells = response.json()
    assert len(cells) == 7 * 2, "Every date × active role, including zeros"
    sunday_guard = next(c for c in cells if c["position_id"] == guard.id and c["date"] == SUNDAY)
    assert sunday_guard["required_employees"] == 2 and sunday_guard["is_override"] is False
    assert all(c["required_employees"] == 0 for c in cells if c["position_id"] == general.id)


def test_override_per_role_and_reset(client, db_session):
    location = make_location(db_session)
    guard = make_position(db_session, location, "מאבטח")
    morning = make_shift(db_session, location)
    db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=0, position_id=guard.id, required_employees=2))
    db_session.commit()
    login_as(app, admin_user())
    url = f"/api/shift-definitions/{morning.id}/demand-overrides/{SUNDAY}"

    raised = client.put(url, json={"position_id": guard.id, "required_employees": 3})
    weekly = client.get("/api/shift-definitions/weekly-demand", params={"location_id": location.id, "start_date": SUNDAY})
    reset = client.put(url, json={"position_id": guard.id, "required_employees": 2})
    foreign = client.put(url, json={"position_id": 999_999, "required_employees": 1})
    app.dependency_overrides.clear()

    assert raised.json() == {
        "shift_id": morning.id, "position_id": guard.id, "date": SUNDAY, "required_employees": 3, "is_override": True,
    }
    sunday_guard = next(c for c in weekly.json() if c["position_id"] == guard.id and c["date"] == SUNDAY)
    assert sunday_guard["required_employees"] == 3
    assert reset.json()["is_override"] is False, "Back to the template value removes the override"
    assert foreign.status_code == 400 and foreign.json()["code"] == "position_invalid"


def test_old_per_shift_demand_routes_are_gone(client, db_session):
    location = make_location(db_session)
    morning = make_shift(db_session, location)
    db_session.commit()
    login_as(app, admin_user())

    response = client.get(f"/api/shift-definitions/{morning.id}/demands")
    app.dependency_overrides.clear()

    assert response.status_code in (404, 405)
