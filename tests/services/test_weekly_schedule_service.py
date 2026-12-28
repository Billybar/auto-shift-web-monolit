import datetime

import pytest
from sqlalchemy import select

from app.core.models import Assignment, EmployeeDefaultLongShift, ShiftDemand, WeeklyConstraint, WeeklyLongShift
from app.core.enums import ConstraintType, ErrorCode, WorkStreakScope
from app.core.errors import AppError
from app.services.weekly_schedule_service import (
    _load_week_inputs, calculate_historical_states, check_weekly_schedule, generate_weekly_schedule,
)
from app.core import schemas
from tests.factories import default_position, make_employee, make_location, make_position, make_shift

SUNDAY = datetime.date(2026, 10, 25)
FRIDAY, SATURDAY = SUNDAY - datetime.timedelta(days=2), SUNDAY - datetime.timedelta(days=1)


def _worked(db, location, employee, shift, on_date, position=None):
    db.add(Assignment(
        location_id=location.id, employee_id=employee.id, shift_id=shift.id, date=on_date,
        position_id=(position or default_position(location)).id,
    ))


def test_single_role_location_matches_the_pre_roles_penalty(db_session):
    """
    The scenario of test_target_shifts_penalty, run end to end through the DB: a single-role
    location must produce the same penalty as before roles existed (200).
    """
    location = make_location(db_session)
    location.weights.target_shifts = 40
    general = default_position(location)
    morning = make_shift(db_session, location)
    first = make_employee(db_session, location, [general], general, target_shifts=3)
    make_employee(db_session, location, [general], general, target_shifts=3)
    for day in range(5):
        db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=day, position_id=general.id, required_employees=1))
        db_session.add(WeeklyConstraint(
            employee_id=first.id, group_id=morning.constraint_group_id,
            date=SUNDAY + datetime.timedelta(days=day), constraint_type=ConstraintType.MUST_WORK,
        ))
    db_session.flush()

    result = generate_weekly_schedule(db_session, location.id, SUNDAY)

    # Emp 1: 5 shifts vs target 3 -> 2 × 40; Emp 2: 0 vs 3 -> 3 × 40; plus the default
    # min_mornings weight would only apply with a min_mornings setting, which is unset
    assert result.status == "OPTIMAL"
    assert result.penalty_score == 200
    assert result.unfilled_slots == [] and result.warnings == []
    assert all(a.position_id == general.id for a in result.draft_assignments)


def test_warnings_and_unfilled_slots_are_mapped_to_dates(db_session):
    location = make_location(db_session)
    general = default_position(location)
    guard = make_position(db_session, location, "מאבטח")
    morning = make_shift(db_session, location)
    holder = make_employee(db_session, location, [general], general)
    no_roles = make_employee(db_session, location)
    db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=0, position_id=guard.id, required_employees=1))
    db_session.add(WeeklyConstraint(
        employee_id=holder.id, group_id=morning.constraint_group_id, date=SUNDAY, constraint_type=ConstraintType.MUST_WORK,
    ))
    db_session.flush()

    result = generate_weekly_schedule(db_session, location.id, SUNDAY)

    assert result.status in ("OPTIMAL", "FEASIBLE")
    assert [(u.shift_id, u.position_id, u.date, u.missing) for u in result.unfilled_slots] == [
        (morning.id, guard.id, SUNDAY, 1)
    ]
    codes = {(w.code, w.employee_id) for w in result.warnings}
    assert ("employee_skipped_no_positions", no_roles.id) in codes
    assert ("must_work_ignored", holder.id) in codes


def test_history_reads_the_hours_not_the_names(db_session):
    """
    The carryover comes from the shifts' hours: names without 'לילה' or 'ערב' work the same.
    Times are minutes from Sunday 00:00, so Saturday 23:00-07:00 ends at +420.
    """
    location = make_location(db_session)
    general = default_position(location)
    morning = make_shift(db_session, location, "א", "07:00", "15:00")
    evening = make_shift(db_session, location, "ב", "15:00", "23:00")
    night = make_shift(db_session, location, "ג", "23:00", "07:00")
    after_midnight = make_shift(db_session, location, "ד", "00:00", "08:00")
    nights, late, mornings, midnight = (make_employee(db_session, location, [general], general) for _ in range(4))
    _worked(db_session, location, nights, night, FRIDAY)
    _worked(db_session, location, nights, night, SATURDAY)
    _worked(db_session, location, late, evening, SATURDAY)
    for days_before in (3, 2, 1):
        _worked(db_session, location, mornings, morning, SUNDAY - datetime.timedelta(days=days_before))
    # Saturday's 00:00 shift is the night after Saturday: it ends Sunday 08:00
    _worked(db_session, location, midnight, after_midnight, SATURDAY)
    db_session.flush()

    states = calculate_historical_states(db_session, location.id, SUNDAY)

    def summary(employee):
        state = states[employee.id]
        return state.history_streak, state.trailing_nights, state.last_shift_end

    assert summary(nights) == (2, 2, 7 * 60)
    assert summary(late) == (1, 0, -60)
    assert summary(mornings) == (3, 0, -24 * 60 + 15 * 60)
    assert summary(midnight) == (1, 1, 8 * 60)


def test_history_counts_short_rests_in_a_row_at_the_end(db_session):
    """
    Night, evening, morning on the last 3 days: 2 short rests in a row (8 hours each). Night then
    evening on the last 2: 1. Two nights: 16 hours between them, none. A long rest earlier breaks the run.
    """
    location = make_location(db_session)
    general = default_position(location)
    morning = make_shift(db_session, location, "א", "07:00", "15:00")
    evening = make_shift(db_session, location, "ב", "15:00", "23:00")
    night = make_shift(db_session, location, "ג", "23:00", "07:00")
    thursday = SUNDAY - datetime.timedelta(days=3)
    wednesday = SUNDAY - datetime.timedelta(days=4)
    chain, pair, nights, broken = (make_employee(db_session, location, [general], general) for _ in range(4))
    for employee, plan in (
        (chain, [(thursday, night), (FRIDAY, evening), (SATURDAY, morning)]),
        (pair, [(FRIDAY, night), (SATURDAY, evening)]),
        (nights, [(FRIDAY, night), (SATURDAY, night)]),
        # Wednesday morning to Thursday night is a long rest; only Friday's and Saturday's count
        (broken, [(wednesday, morning), (thursday, night), (FRIDAY, evening), (SATURDAY, morning)]),
    ):
        for on_date, worked_shift in plan:
            _worked(db_session, location, employee, worked_shift, on_date)
    db_session.flush()

    states = calculate_historical_states(db_session, location.id, SUNDAY)

    assert states[chain.id].trailing_short_rests == 2
    assert states[pair.id].trailing_short_rests == 1
    assert states[nights.id].trailing_short_rests == 0
    assert states[broken.id].trailing_short_rests == 2


def test_saturday_night_blocks_sunday_morning(db_session):
    """End to end: last Saturday's night shift ends Sunday 07:00, so Sunday's 07:00 morning goes to someone else."""
    location = make_location(db_session)
    general = default_position(location)
    morning = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    night = make_shift(db_session, location, "לילה", "23:00", "07:00")
    tired = make_employee(db_session, location, [general], general)
    rested = make_employee(db_session, location, [general], general)
    _worked(db_session, location, tired, night, SATURDAY)
    db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=0, position_id=general.id, required_employees=1))
    db_session.flush()

    result = generate_weekly_schedule(db_session, location.id, SUNDAY)

    assert result.unfilled_slots == []
    assert [(a.employee_id, a.shift_id, a.date) for a in result.draft_assignments] == [(rested.id, morning.id, SUNDAY)]


def test_invalid_shift_hours_stop_auto_assign(db_session):
    """A shift that starts when it ends has no hours the rules can read: a 409 naming it, not a guess."""
    location = make_location(db_session)
    general = default_position(location)
    broken = make_shift(db_session, location, "משמרת", "08:00", "08:00")
    make_employee(db_session, location, [general], general)
    db_session.flush()

    with pytest.raises(AppError) as raised:
        generate_weekly_schedule(db_session, location.id, SUNDAY)

    assert raised.value.code == ErrorCode.SHIFT_INVALID_HOURS
    assert raised.value.status_code == 409
    assert raised.value.params == {"shift_id": broken.id, "shift_name": "משמרת"}


def test_a_constraint_on_a_merged_row_applies_to_each_of_its_shifts(db_session):
    """Two mornings with the same hours share one board row: cannot_work on it keeps the employee off both."""
    location = make_location(db_session)
    general = default_position(location)
    reception = make_shift(db_session, location, "בוקר קבלה", "06:45", "15:00")
    guard = make_shift(db_session, location, "בוקר מאבטח", "06:45", "15:00")
    merged_row = reception.constraint_group
    guard.constraint_group = merged_row
    blocked = make_employee(db_session, location, [general], general)
    free = make_employee(db_session, location, [general], general)
    for shift in (reception, guard):
        db_session.add(ShiftDemand(shift_definition_id=shift.id, day_of_week=0, position_id=general.id, required_employees=1))
    db_session.add(WeeklyConstraint(
        employee_id=blocked.id, group_id=merged_row.id, date=SUNDAY, constraint_type=ConstraintType.CANNOT_WORK,
    ))
    db_session.flush()

    result = generate_weekly_schedule(db_session, location.id, SUNDAY)

    assert all(a.employee_id != blocked.id for a in result.draft_assignments)
    assert [a.employee_id for a in result.draft_assignments] == [free.id]
    assert sum(u.missing for u in result.unfilled_slots) == 1


def test_auto_assign_respects_the_defaults_of_an_unsubmitted_week(db_session):
    """An employee who never opened the app is kept off the cells of their default week."""
    from app.core.models import EmployeeDefaultConstraint

    today = datetime.date.today()
    week = today + datetime.timedelta(days=7 - (today.weekday() + 1) % 7)
    location = make_location(db_session)
    general = default_position(location)
    morning = make_shift(db_session, location)
    blocked = make_employee(db_session, location, [general], general)
    free = make_employee(db_session, location, [general], general)
    db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=0, position_id=general.id, required_employees=1))
    db_session.add(EmployeeDefaultConstraint(
        employee_id=blocked.id, group_id=morning.constraint_group_id, day_of_week=0,
        constraint_type=ConstraintType.CANNOT_WORK,
    ))
    db_session.flush()

    result = generate_weekly_schedule(db_session, location.id, week)

    assert [(a.employee_id, a.date) for a in result.draft_assignments] == [(free.id, week)]


def test_long_shift_marks_do_not_reach_the_engine(db_session):
    """Agreeing to a long shift is consent: without use_long_shifts the engine's inputs stay the same."""
    today = datetime.date.today()
    week = today + datetime.timedelta(days=7 - (today.weekday() + 1) % 7)
    location = make_location(db_session)
    general = default_position(location)
    morning = make_shift(db_session, location)
    saver = make_employee(db_session, location, [general], general)
    on_defaults = make_employee(db_session, location, [general], general)
    db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=0, position_id=general.id, required_employees=1))
    db_session.add(WeeklyConstraint(
        employee_id=saver.id, group_id=morning.constraint_group_id, date=week, constraint_type=ConstraintType.PREFER_TO,
    ))
    db_session.flush()

    def engine_inputs():
        inputs = _load_week_inputs(db_session, location.id, week)
        return inputs.weekly_constraints, inputs.settings, inputs.states, inputs.demand, inputs.rules, inputs.long_cells

    before = engine_inputs()
    db_session.add(WeeklyLongShift(employee_id=saver.id, group_id=morning.constraint_group_id, date=week))
    db_session.add(EmployeeDefaultLongShift(
        employee_id=on_defaults.id, group_id=morning.constraint_group_id, day_of_week=0,
    ))
    db_session.flush()

    assert engine_inputs() == before
    assert len(before[0]) == 1


def _short_day(db, week):
    """Two employees for a morning, an evening and a night on `week`'s Sunday (06:45 / 14:45 / 22:45)."""
    location = make_location(db)
    general = default_position(location)
    shifts = [
        make_shift(db, location, "בוקר", "06:45", "15:00"),
        make_shift(db, location, "ערב", "14:45", "23:00"),
        make_shift(db, location, "לילה", "22:45", "07:00"),
    ]
    for shift in shifts:
        db.add(ShiftDemand(shift_definition_id=shift.id, day_of_week=0, position_id=general.id, required_employees=1))
    employees = [make_employee(db, location, [general], general) for _ in range(2)]
    db.flush()
    return location, shifts, employees


def _next_sunday():
    today = datetime.date.today()
    return today + datetime.timedelta(days=7 - (today.weekday() + 1) % 7)


def test_long_shifts_cover_the_empty_evening_when_asked(db_session):
    """
    One employee agreed in their saved week and the other in their default one. Only a run that may use
    long shifts reads the marks; its draft passes the schedule check.
    """
    week = _next_sunday()
    location, (morning, evening, night), (saver, on_defaults) = _short_day(db_session, week)
    db_session.add(WeeklyConstraint(
        employee_id=saver.id, group_id=morning.constraint_group_id, date=week, constraint_type=ConstraintType.PREFER_TO,
    ))
    db_session.add(WeeklyLongShift(employee_id=saver.id, group_id=morning.constraint_group_id, date=week))
    db_session.add(EmployeeDefaultLongShift(
        employee_id=on_defaults.id, group_id=night.constraint_group_id, day_of_week=0,
    ))
    db_session.flush()

    off = generate_weekly_schedule(db_session, location.id, week)
    on = generate_weekly_schedule(db_session, location.id, week, use_long_shifts=True)

    assert sum(u.missing for u in off.unfilled_slots) == 1 and off.long_covers == []
    assert all(a.start_time is None and a.end_time is None for a in off.draft_assignments)
    assert on.unfilled_slots == []
    assert [(a.employee_id, a.shift_id, a.start_time, a.end_time) for a in on.draft_assignments] == [
        (saver.id, morning.id, "07:00", "19:00"), (on_defaults.id, night.id, "19:00", "07:00"),
    ]
    assert [(c.shift_id, c.date, c.employee_ids) for c in on.long_covers] == [
        (evening.id, week, [saver.id, on_defaults.id]),
    ]
    assert on.rule_breaks == []
    board = [
        schemas.AssignmentCreate(**a.model_dump(include={
            "employee_id", "shift_id", "position_id", "date", "start_time", "end_time",
        }))
        for a in on.draft_assignments
    ]
    assert check_weekly_schedule(db_session, location.id, week, board).violations == []


def test_long_marks_of_a_merged_row_cover_each_of_its_shifts(db_session):
    """A mark is on a constraints-board row, so it counts for every shift of the row."""
    week = _next_sunday()
    location, (morning, _, _), (first, _) = _short_day(db_session, week)
    twin = make_shift(db_session, location, "בוקר ב", "06:45", "15:00")
    twin.constraint_group = morning.constraint_group
    db_session.add(EmployeeDefaultLongShift(employee_id=first.id, group_id=morning.constraint_group_id, day_of_week=0))
    db_session.flush()

    inputs = _load_week_inputs(db_session, location.id, week, use_long_shifts=True)

    assert inputs.long_cells == {(first.id, 0, morning.id), (first.id, 0, twin.id)}
    assert _load_week_inputs(db_session, location.id, week).long_cells == frozenset()


def test_auto_assign_reads_last_weeks_edited_hours(db_session):
    """
    Saturday's evening was worked until 07:00 on Sunday (edited hours), so Sunday's morning would
    follow it with no rest. By the shift's own hours there would be enough.
    """
    location = make_location(db_session)
    general = default_position(location)
    morning = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    evening = make_shift(db_session, location, "ערב", "15:00", "23:00")
    employee = make_employee(db_session, location, [general], general)
    db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=0, position_id=general.id, required_employees=1))
    _worked(db_session, location, employee, evening, SATURDAY)
    db_session.flush()

    regular = generate_weekly_schedule(db_session, location.id, SUNDAY)
    db_session.execute(select(Assignment)).scalar_one().end_time = "07:00"
    db_session.flush()
    edited = generate_weekly_schedule(db_session, location.id, SUNDAY)

    assert len(regular.draft_assignments) == 1
    assert edited.draft_assignments == []
    assert calculate_historical_states(db_session, location.id, SUNDAY)[employee.id].last_shift_end == 7 * 60


def _six_days_last_week_then_six_this_week(db, scope):
    """One employee worked the 6 days before SUNDAY; Sunday-Friday each need one morning."""
    location = make_location(db)
    location.rules.work_streak_scope = scope
    general = default_position(location)
    morning = make_shift(db, location, "בוקר", "07:00", "15:00")
    employee = make_employee(db, location, [general], general)
    for back in range(1, 7):
        _worked(db, location, employee, morning, SUNDAY - datetime.timedelta(days=back))
    for day in range(6):
        db.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=day, position_id=general.id, required_employees=1))
    db.flush()
    return location, employee, morning, general


def test_rolling_streak_keeps_sunday_off_after_six_days_last_week(db_session):
    location, _, _, _ = _six_days_last_week_then_six_this_week(db_session, WorkStreakScope.ROLLING)

    result = generate_weekly_schedule(db_session, location.id, SUNDAY)

    assert sorted(a.date for a in result.draft_assignments) == [SUNDAY + datetime.timedelta(days=d) for d in range(1, 6)]
    assert [u.date for u in result.unfilled_slots] == [SUNDAY]


def test_week_only_streak_ignores_last_week_in_auto_assign_and_check(db_session):
    location, employee, morning, general = _six_days_last_week_then_six_this_week(db_session, WorkStreakScope.WEEK)

    result = generate_weekly_schedule(db_session, location.id, SUNDAY)

    assert sorted(a.date for a in result.draft_assignments) == [SUNDAY + datetime.timedelta(days=d) for d in range(6)]
    assert result.unfilled_slots == []
    board = [
        schemas.AssignmentCreate(
            employee_id=employee.id, shift_id=morning.id, date=SUNDAY + datetime.timedelta(days=d),
            position_id=general.id,
        )
        for d in range(6)
    ]
    assert check_weekly_schedule(db_session, location.id, SUNDAY, board).violations == []


def test_location_without_a_rules_row_uses_the_rolling_streak(db_session):
    location = make_location(db_session)
    general = default_position(location)
    make_shift(db_session, location)
    make_employee(db_session, location, [general], general)
    location.rules = None
    db_session.flush()

    assert _load_week_inputs(db_session, location.id, SUNDAY).rules.work_streak_scope == WorkStreakScope.ROLLING


def _weekends_back(count, day=FRIDAY):
    """`day` in each of the `count` weekends before SUNDAY, the most recent first."""
    return [day - datetime.timedelta(days=7 * back) for back in range(count)]


def test_history_counts_weekends_in_a_row(db_session):
    location = make_location(db_session)
    general = default_position(location)
    morning = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    evening = make_shift(db_session, location, "ערב", "15:00", "23:00")
    night = make_shift(db_session, location, "לילה", "23:00", "07:00")
    three, gap, four, mixed, weekday_hours = (make_employee(db_session, location, [general], general) for _ in range(5))
    for on_date in _weekends_back(3):
        _worked(db_session, location, three, evening, on_date)
    # Last weekend and the one 3 weeks back, not the one between them
    _worked(db_session, location, gap, evening, FRIDAY)
    _worked(db_session, location, gap, morning, SATURDAY - datetime.timedelta(days=14))
    for on_date in _weekends_back(4, SATURDAY):
        _worked(db_session, location, four, morning, on_date)
    # Friday night, Saturday evening, Friday evening: one weekend shift in each counts
    _worked(db_session, location, mixed, night, FRIDAY)
    _worked(db_session, location, mixed, evening, SATURDAY - datetime.timedelta(days=7))
    _worked(db_session, location, mixed, evening, FRIDAY - datetime.timedelta(days=14))
    # Friday mornings and Saturday nights are not weekend shifts
    for on_date in _weekends_back(3):
        _worked(db_session, location, weekday_hours, morning, on_date)
        _worked(db_session, location, weekday_hours, night, on_date + datetime.timedelta(days=1))
    db_session.flush()

    states = calculate_historical_states(db_session, location.id, SUNDAY)

    assert states[three.id].weekend_streak == 3
    assert states[gap.id].weekend_streak == 1
    # Capped at MAX_WEEKEND_STREAK
    assert states[four.id].weekend_streak == 3
    assert states[mixed.id].weekend_streak == 3
    assert states[weekday_hours.id].weekend_streak == 0


def test_history_counts_weekend_shifts_of_the_last_4_weeks(db_session):
    location = make_location(db_session)
    general = default_position(location)
    morning = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    evening = make_shift(db_session, location, "ערב", "15:00", "23:00")
    night = make_shift(db_session, location, "לילה", "23:00", "07:00")
    busy, early, none = (make_employee(db_session, location, [general], general) for _ in range(3))
    # Friday evening and night count as 2; the Saturday morning 3 weeks back too
    _worked(db_session, location, busy, evening, FRIDAY)
    _worked(db_session, location, busy, night, FRIDAY)
    _worked(db_session, location, busy, morning, SATURDAY - datetime.timedelta(days=21))
    # Out of the 4 weeks: the weekend 5 weeks back, and this week's own Friday
    _worked(db_session, location, busy, evening, SATURDAY - datetime.timedelta(days=28))
    _worked(db_session, location, busy, evening, SUNDAY + datetime.timedelta(days=5))
    # Friday morning and Saturday night are not weekend shifts
    _worked(db_session, location, busy, morning, FRIDAY - datetime.timedelta(days=7))
    _worked(db_session, location, busy, night, SATURDAY - datetime.timedelta(days=7))
    # Only the oldest weekend of the 4: no streak, still counted
    _worked(db_session, location, early, evening, SATURDAY - datetime.timedelta(days=21))
    _worked(db_session, location, none, morning, FRIDAY)
    db_session.flush()

    states = calculate_historical_states(db_session, location.id, SUNDAY)

    assert states[busy.id].weekend_shifts == 3
    assert states[busy.id].weekend_streak == 1
    assert (states[early.id].weekend_shifts, states[early.id].weekend_streak) == (1, 0)
    assert states[none.id].weekend_shifts == 0


def test_history_counts_last_week_shifts_per_role(db_session):
    location = make_location(db_session)
    general = default_position(location)
    supervisor = make_position(db_session, location, "אחמ\"ש")
    morning = make_shift(db_session, location)
    employee = make_employee(db_session, location, [supervisor, general], supervisor)
    for days_before in (7, 6):
        _worked(db_session, location, employee, morning, SUNDAY - datetime.timedelta(days=days_before), supervisor)
    _worked(db_session, location, employee, morning, SATURDAY, general)
    # 8 days before: out of the week
    _worked(db_session, location, employee, morning, SUNDAY - datetime.timedelta(days=8), general)
    db_session.flush()

    states = calculate_historical_states(db_session, location.id, SUNDAY)

    assert states[employee.id].last_week_positions == {supervisor.id: 2, general.id: 1}


def test_auto_assign_gives_the_roles_outside_the_primary_to_whoever_had_fewer_last_week(db_session):
    """
    Both hold supervisor (primary) and controller, with target 3, and the default weights. Last week one
    worked 3 controller shifts and the other 3 supervisor shifts, so position_fairness gives this week's
    3 controller shifts to the second.
    """
    location = make_location(db_session)
    supervisor = make_position(db_session, location, "אחמ\"ש")
    controller = make_position(db_session, location, "בקר", sort_order=2)
    morning = make_shift(db_session, location)
    had_controller, had_supervisor = (
        make_employee(db_session, location, [supervisor, controller], supervisor, target_shifts=3) for _ in range(2)
    )
    for days_before in (6, 5, 4):
        on_date = SUNDAY - datetime.timedelta(days=days_before)
        _worked(db_session, location, had_controller, morning, on_date, controller)
        _worked(db_session, location, had_supervisor, morning, on_date, supervisor)
    for day in range(3):
        for position in (supervisor, controller):
            db_session.add(ShiftDemand(
                shift_definition_id=morning.id, day_of_week=day, position_id=position.id, required_employees=1,
            ))
    db_session.flush()

    result = generate_weekly_schedule(db_session, location.id, SUNDAY)

    assert result.status == "OPTIMAL"
    roles = {(a.employee_id, a.position_id) for a in result.draft_assignments}
    assert roles == {(had_controller.id, supervisor.id), (had_supervisor.id, controller.id)}


def test_weekend_rule_in_auto_assign_and_check(db_session):
    location = make_location(db_session)
    location.rules.limit_weekend_streak = True
    general = default_position(location)
    morning = make_shift(db_session, location, "בוקר", "07:00", "15:00")
    evening = make_shift(db_session, location, "ערב", "15:00", "23:00")
    employee = make_employee(db_session, location, [general], general)
    for on_date in _weekends_back(3):
        _worked(db_session, location, employee, evening, on_date)
    db_session.add(ShiftDemand(shift_definition_id=morning.id, day_of_week=0, position_id=general.id, required_employees=1))
    db_session.add(ShiftDemand(shift_definition_id=evening.id, day_of_week=5, position_id=general.id, required_employees=1))
    db_session.flush()
    this_friday = SUNDAY + datetime.timedelta(days=5)

    result = generate_weekly_schedule(db_session, location.id, SUNDAY)

    assert [(a.shift_id, a.date) for a in result.draft_assignments] == [(morning.id, SUNDAY)]
    assert [(u.shift_id, u.date) for u in result.unfilled_slots] == [(evening.id, this_friday)]
    board = [
        schemas.AssignmentCreate(employee_id=employee.id, shift_id=s.id, date=on_date, position_id=general.id)
        for s, on_date in ((morning, SUNDAY), (evening, this_friday))
    ]
    violations = check_weekly_schedule(db_session, location.id, SUNDAY, board).violations
    assert [(v.code, v.count, v.limit) for v in violations] == [("weekend_streak", 4, 3)]
    assert [(c.shift_id, c.date) for c in violations[0].cells] == [(evening.id, this_friday)]


def test_location_without_a_rules_row_has_no_weekend_limit(db_session):
    location = make_location(db_session)
    general = default_position(location)
    make_shift(db_session, location)
    make_employee(db_session, location, [general], general)
    location.rules = None
    db_session.flush()

    assert _load_week_inputs(db_session, location.id, SUNDAY).rules.limit_weekend_streak is False
