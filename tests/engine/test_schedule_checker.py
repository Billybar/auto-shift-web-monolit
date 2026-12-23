import pytest
from app.core import shift_timing
from app.core.enums import ConstraintType, DoubleShiftPreference, WorkStreakScope
from app.core.models import Employee, EmployeeSettings, LocationWeights
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.inputs import LocationRulesInput
from app.engine.schedule_checker import Placement, check_schedule
from tests.engine.helpers import DEFAULT_POSITION, QUIET, constraint, shift, solve

MORNING, EVENING, NIGHT, MIDNIGHT = 1, 2, 3, 4
SHIFTS = [
    shift(MORNING, "07:00", "15:00"),
    shift(EVENING, "15:00", "23:00"),
    shift(NIGHT, "23:00", "07:00"),
    # Starts before 04:00, so it is the night after its column's day
    shift(MIDNIGHT, "00:00", "08:00"),
]
# Every shift needs one employee every day
DEMAND = {(s.id, d, DEFAULT_POSITION): 1 for s in SHIFTS for d in range(7)}


WEEK_ONLY = LocationRulesInput(work_streak_scope=WorkStreakScope.WEEK)


def check(
    placements, *, settings=None, states=None, constraints=None, positions=None, demand=None, active=(1,), rules=None,
):
    if positions is None:
        positions = {emp_id: {DEFAULT_POSITION} for emp_id in active}
    return check_schedule(
        placements,
        shifts=SHIFTS,
        demand=DEMAND if demand is None else demand,
        employee_positions=positions,
        weekly_constraints=constraints or [],
        employee_settings=settings or {},
        employee_states=states or {},
        active_employee_ids=active,
        rules=rules,
    )


def at(shift_id, day_idx, employee_id=1, **kwargs):
    return Placement(employee_id=employee_id, shift_id=shift_id, day_idx=day_idx, position_id=DEFAULT_POSITION, **kwargs)


def codes(issues):
    return [i.code for i in issues]


def test_clean_week_has_no_issues():
    result = check([at(MORNING, d) for d in range(5)])

    assert result.violations == []


def test_employee_without_settings_or_history_is_checked_on_placements_only():
    result = check([at(MORNING, 0), at(MORNING, 1)], settings={}, states={})

    assert result.violations == []


def test_two_shifts_on_one_work_day():
    result = check([at(MORNING, 2), at(NIGHT, 2)])

    assert codes(result.violations) == ["two_shifts_same_day"]
    assert set(result.violations[0].cells) == {(MORNING, 2), (NIGHT, 2)}
    assert result.violations[0].day_idx == 2


def _double(employee_id=1, pref=DoubleShiftPreference.DONT_CARE):
    return {employee_id: EmployeeSettings(
        employee_id=employee_id, min_shifts_per_week=0, max_shifts_per_week=7, double_shift_pref=pref,
    )}


def test_allowed_employee_may_work_morning_and_night():
    """07-15 and 23-07: 8 hours apart, and the employee allows 2 shifts a day."""
    for pref in (DoubleShiftPreference.NORMAL, DoubleShiftPreference.DONT_CARE):
        result = check([at(MORNING, 2), at(NIGHT, 2)], settings=_double(pref=pref))

        assert result.violations == []


def test_not_allowed_employee_still_gets_two_shifts_same_day():
    result = check([at(MORNING, 2), at(NIGHT, 2)], settings=_double(pref=DoubleShiftPreference.NOT_ALLOWED))

    assert codes(result.violations) == ["two_shifts_same_day"]


def test_allowed_employee_with_three_shifts_in_a_day():
    result = check([at(MORNING, 2), at(EVENING, 2), at(NIGHT, 2)], settings=_double())

    assert "two_shifts_same_day" in codes(result.violations)
    assert set(next(i for i in result.violations if i.code == "two_shifts_same_day").cells) == {
        (MORNING, 2), (EVENING, 2), (NIGHT, 2),
    }


def test_allowed_employee_same_day_rest_under_min_rest():
    """Morning then evening touch: 0 hours of rest."""
    result = check([at(MORNING, 2), at(EVENING, 2)], settings=_double())

    assert codes(result.violations) == ["short_rest"]
    assert result.violations[0].cells == ((MORNING, 2), (EVENING, 2))
    assert result.violations[0].rest_minutes == 0


def test_allowed_employee_same_day_rest_uses_the_rows_hours():
    """The morning edited to end at 16:00 leaves 7 hours before the 23:00 night."""
    result = check([at(MORNING, 2, end_time="16:00"), at(NIGHT, 2)], settings=_double())

    assert codes(result.violations) == ["short_rest"]
    assert result.violations[0].rest_minutes == 7 * 60


def test_night_then_next_morning_is_short_rest():
    result = check([at(NIGHT, 0), at(MORNING, 1)])

    assert codes(result.violations) == ["short_rest"]
    assert result.violations[0].rest_minutes == 0
    assert result.violations[0].cells == ((NIGHT, 0), (MORNING, 1))


def test_midnight_shift_overlaps_the_next_morning():
    """00:00-08:00 in Sunday's column runs into Monday 07:00."""
    result = check([at(MIDNIGHT, 0), at(MORNING, 1)])

    assert codes(result.violations) == ["short_rest"]
    assert result.violations[0].rest_minutes == -60


def test_evening_then_next_morning_is_allowed():
    """8 hours of rest: only penalized by the engine (a soft rule), so not checked."""
    result = check([at(EVENING, 0), at(MORNING, 1)])

    assert result.violations == []


def test_rest_of_exactly_min_rest_is_allowed():
    # Ends at 23:15, the next shift starts at 07:00: 7:45 of rest
    result = check([at(EVENING, 0, end_time="23:15"), at(MORNING, 1)])

    assert result.violations == []


def test_rest_one_minute_under_min_rest_is_a_violation():
    result = check([at(EVENING, 0, end_time="23:16"), at(MORNING, 1)])

    assert codes(result.violations) == ["short_rest"]
    assert result.violations[0].rest_minutes == shift_timing.MIN_REST - 1


def test_edited_hours_can_remove_a_short_rest():
    # The night ends at 23:59 instead of 07:00; the next morning starts at 10:00
    result = check([at(NIGHT, 0, end_time="23:59"), at(MORNING, 1, start_time="10:00")])

    assert result.violations == []


def test_short_rest_after_last_week():
    # Last week's night ended Sunday 07:00 (+420), and the Sunday morning starts at 07:00
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=7 * 60)}

    result = check([at(MORNING, 0)], states=states)

    assert codes(result.violations) == ["short_rest"]
    assert result.violations[0].from_previous_week
    assert result.violations[0].cells == ((MORNING, 0),)


def test_eight_hours_after_last_week_is_allowed():
    # Last week's evening ended Saturday 23:00 (-60): 8 hours before Sunday 07:00
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=-60)}

    result = check([at(MORNING, 0)], states=states)

    assert result.violations == []


def test_seven_days_in_a_row():
    result = check([at(MORNING, d) for d in range(7)])

    assert codes(result.violations) == ["work_streak"]
    issue = result.violations[0]
    assert (issue.days, issue.limit) == (7, shift_timing.MAX_WORK_STREAK)
    # Only the day past the limit is marked
    assert issue.cells == ((MORNING, 6),)
    assert issue.from_previous_week is False


def test_six_days_in_a_row_is_allowed():
    result = check([at(MORNING, d) for d in range(6)])

    assert result.violations == []


def test_streak_counts_last_week():
    states = {1: EmployeeHistoricalState(employee_id=1, history_streak=6)}

    result = check([at(MORNING, 0)], states=states)

    assert codes(result.violations) == ["work_streak"]
    assert result.violations[0].days == 7
    assert result.violations[0].cells == ((MORNING, 0),)
    assert result.violations[0].from_previous_week is True


def test_week_only_streak_ignores_last_week():
    states = {1: EmployeeHistoricalState(employee_id=1, history_streak=6)}

    result = check([at(MORNING, d) for d in range(6)], states=states, rules=WEEK_ONLY)

    assert result.violations == []


def test_week_only_streak_still_flags_seven_days_in_the_week():
    states = {1: EmployeeHistoricalState(employee_id=1, history_streak=6)}

    result = check([at(MORNING, d) for d in range(7)], states=states, rules=WEEK_ONLY)

    assert codes(result.violations) == ["work_streak"]
    issue = result.violations[0]
    assert (issue.days, issue.cells, issue.from_previous_week) == (7, ((MORNING, 6),), False)


def test_streak_of_last_week_alone_is_not_flagged():
    states = {1: EmployeeHistoricalState(employee_id=1, history_streak=7)}

    result = check([at(MORNING, 1)], states=states)

    assert result.violations == []


WEEKEND_RULE = LocationRulesInput(limit_weekend_streak=True)
FRI, SAT = 5, 6


def _weekend_state(weekend_streak):
    return {1: EmployeeHistoricalState(employee_id=1, weekend_streak=weekend_streak)}


def test_weekend_streak_flags_the_fourth_weekend():
    result = check([at(EVENING, FRI), at(MORNING, SAT)], states=_weekend_state(3), rules=WEEKEND_RULE)

    assert codes(result.violations) == ["weekend_streak"]
    issue = result.violations[0]
    assert issue.cells == ((EVENING, FRI), (MORNING, SAT))
    assert (issue.count, issue.limit) == (4, shift_timing.MAX_WEEKEND_STREAK)


def test_weekend_streak_flags_a_friday_night():
    result = check([at(NIGHT, FRI)], states=_weekend_state(3), rules=WEEKEND_RULE)

    assert codes(result.violations) == ["weekend_streak"]


@pytest.mark.parametrize("rules, weekend_streak", [(None, 3), (WEEKEND_RULE, 2)])
def test_weekend_streak_not_flagged_with_the_rule_off_or_a_shorter_streak(rules, weekend_streak):
    result = check([at(EVENING, FRI)], states=_weekend_state(weekend_streak), rules=rules)

    assert result.violations == []


def test_friday_morning_and_saturday_night_are_not_weekend_shifts():
    result = check([at(MORNING, FRI), at(NIGHT, SAT)], states=_weekend_state(3), rules=WEEKEND_RULE)

    assert result.violations == []


def test_weekend_streak_flagged_even_with_a_must_work_mark():
    constraints = [constraint(1, SAT, [MORNING], ConstraintType.MUST_WORK)]

    result = check([at(MORNING, SAT)], states=_weekend_state(3), constraints=constraints, rules=WEEKEND_RULE)

    assert codes(result.violations) == ["weekend_streak"]
    assert result.violations[0].by_must_work


def test_weekend_rule_doesnt_lower_the_minimum_the_warning_reports():
    """The requested minimum is reported even when the weekend rule takes the shifts that would meet it."""
    demand = {(EVENING, FRI, DEFAULT_POSITION): 1, (MORNING, SAT, DEFAULT_POSITION): 1, (MORNING, 0, DEFAULT_POSITION): 1}
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=3, max_shifts_per_week=7)}

    result = check([at(MORNING, 0)], states=_weekend_state(3), settings=settings, demand=demand, rules=WEEKEND_RULE)

    assert result.violations == []
    assert codes(result.warnings) == ["min_shifts"]
    assert (result.warnings[0].count, result.warnings[0].limit) == (1, 3)


def test_cannot_work():
    constraints = [constraint(1, 3, [MORNING, EVENING], ConstraintType.CANNOT_WORK)]

    result = check([at(EVENING, 3)], constraints=constraints)

    assert codes(result.violations) == ["cannot_work"]
    assert result.violations[0].cells == ((EVENING, 3),)


def test_must_work_missed():
    constraints = [constraint(1, 2, [MORNING], ConstraintType.MUST_WORK)]

    assert codes(check([at(EVENING, 2)], constraints=constraints).violations) == ["must_work_missed"]
    assert check([at(MORNING, 2)], constraints=constraints).violations == []


def test_must_work_with_no_eligible_role_is_ignored():
    """As in the engine: no shift of the row needs one of the employee's roles that day."""
    constraints = [constraint(1, 2, [MORNING], ConstraintType.MUST_WORK)]
    demand = {key: req for key, req in DEMAND.items() if key[:2] != (MORNING, 2)}

    result = check([], constraints=constraints, demand=demand)

    assert result.violations == []


def test_must_work_of_inactive_employee_is_ignored():
    constraints = [constraint(2, 2, [MORNING], ConstraintType.MUST_WORK)]

    result = check([], constraints=constraints, positions={1: {DEFAULT_POSITION}, 2: {DEFAULT_POSITION}})

    assert result.violations == []


def test_max_shifts():
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=0, max_shifts_per_week=2)}

    result = check([at(MORNING, d) for d in range(3)], settings=settings)

    assert codes(result.violations) == ["max_shifts"]
    assert (result.violations[0].count, result.violations[0].limit) == (3, 2)


def test_min_shifts():
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=3, max_shifts_per_week=6)}

    result = check([at(MORNING, 0)], settings=settings)

    assert result.violations == []
    assert codes(result.warnings) == ["min_shifts"]
    assert (result.warnings[0].count, result.warnings[0].limit) == (1, 3)


def test_min_shifts_warns_against_the_requested_minimum():
    """Blocked on every day but two: still reported against the minimum of 5, as a warning only."""
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=5, max_shifts_per_week=6)}
    constraints = [
        constraint(1, d, [s.id for s in SHIFTS], ConstraintType.CANNOT_WORK)
        for d in range(2, 7)
    ]

    result = check([at(MORNING, 0), at(MORNING, 1)], settings=settings, constraints=constraints)

    assert result.violations == []
    assert [(w.code, w.count, w.limit) for w in result.warnings] == [("min_shifts", 2, 5)]


def test_min_shifts_met_has_no_warning():
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=2, max_shifts_per_week=6)}

    result = check([at(MORNING, 0), at(MORNING, 1)], settings=settings)

    assert result.warnings == []


def test_position_not_held():
    placement = Placement(employee_id=1, shift_id=MORNING, day_idx=0, position_id=99)

    result = check([placement])

    assert codes(result.violations) == ["position_not_held"]
    assert result.violations[0].position_id == 99


def test_row_without_position_skips_the_role_check():
    result = check([Placement(employee_id=1, shift_id=MORNING, day_idx=0)])

    assert result.violations == []


def test_nights_in_a_row_are_not_checked():
    """Three nights in a row is a soft rule (only penalized by the engine)."""
    states = {1: EmployeeHistoricalState(employee_id=1, trailing_nights=2)}

    result = check([at(NIGHT, d) for d in range(4)], states=states)

    assert result.violations == []


# --- Breaks the must_work marks alone explain are tagged by_must_work ---

def _musts(*day_shifts, employee_id=1):
    return [constraint(employee_id, d, [s], ConstraintType.MUST_WORK) for d, s in day_shifts]


def _tags(result):
    return [(v.code, v.by_must_work) for v in result.violations]


def test_two_marked_shifts_on_one_day_are_tagged():
    placements = [at(MORNING, 2), at(NIGHT, 2)]

    assert _tags(check(placements, constraints=_musts((2, MORNING), (2, NIGHT)))) == [("two_shifts_same_day", True)]
    assert _tags(check(placements, constraints=_musts((2, MORNING)))) == [("two_shifts_same_day", False)]


def test_short_rest_between_two_marks_is_tagged():
    placements = [at(NIGHT, 0), at(MORNING, 1)]

    assert _tags(check(placements, constraints=_musts((0, NIGHT), (1, MORNING)))) == [("short_rest", True)]
    assert _tags(check(placements, constraints=_musts((0, NIGHT)))) == [("short_rest", False)]


def test_short_rest_after_last_week_on_a_mark_is_tagged():
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=7 * 60)}

    assert _tags(check([at(MORNING, 0)], states=states, constraints=_musts((0, MORNING)))) == [("short_rest", True)]
    assert _tags(check([at(MORNING, 0)], states=states)) == [("short_rest", False)]


def test_a_mark_of_a_row_counts_for_every_shift_of_the_row():
    """The mark is "one of the row's shifts", so whichever of them is worked is a mark cell."""
    constraints = [constraint(1, 1, [MORNING, EVENING], ConstraintType.MUST_WORK), *_musts((0, NIGHT))]

    assert _tags(check([at(NIGHT, 0), at(MORNING, 1)], constraints=constraints)) == [("short_rest", True)]


def test_work_streak_of_marked_days_is_tagged():
    marks = _musts(*[(d, MORNING) for d in range(7)])
    placements = [at(MORNING, d) for d in range(7)]

    assert _tags(check(placements, constraints=marks)) == [("work_streak", True)]
    assert _tags(check(placements, constraints=marks[1:])) == [("work_streak", False)]


def test_work_streak_from_last_week_is_tagged_when_this_weeks_days_are_marked():
    states = {1: EmployeeHistoricalState(employee_id=1, history_streak=4)}
    placements = [at(MORNING, d) for d in range(3)]

    result = check(placements, states=states, constraints=_musts(*[(d, MORNING) for d in range(3)]))

    assert _tags(result) == [("work_streak", True)]
    assert result.violations[0].from_previous_week


def test_weekend_streak_on_marked_shifts_is_tagged():
    marks = _musts((FRI, EVENING), (SAT, MORNING))
    placements = [at(EVENING, FRI), at(MORNING, SAT)]

    assert _tags(check(placements, states=_weekend_state(3), constraints=marks, rules=WEEKEND_RULE)) == [
        ("weekend_streak", True),
    ]
    assert _tags(check(placements, states=_weekend_state(3), constraints=marks[:1], rules=WEEKEND_RULE)) == [
        ("weekend_streak", False),
    ]


def test_max_shifts_is_tagged_when_the_marks_alone_are_over_it():
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=0, max_shifts_per_week=2)}
    placements = [at(MORNING, d) for d in range(3)]

    marks = _musts(*[(d, MORNING) for d in range(3)])
    assert _tags(check(placements, settings=settings, constraints=marks)) == [("max_shifts", True)]
    assert _tags(check(placements, settings=settings, constraints=marks[:2])) == [("max_shifts", False)]


def test_marks_never_tag_blocks_roles_or_another_employees_breaks():
    constraints = [
        *_musts((0, MORNING), (0, NIGHT), employee_id=2),
        constraint(1, 3, [EVENING], ConstraintType.CANNOT_WORK),
        *_musts((3, EVENING)),
    ]
    placements = [at(MORNING, 0), at(NIGHT, 0), at(EVENING, 3)]

    result = check(placements, constraints=constraints, active=(1, 2))

    assert [(v.code, v.by_must_work) for v in result.violations if v.employee_id == 1] == [
        ("two_shifts_same_day", False), ("cannot_work", False),
    ]


def test_a_mark_with_no_eligible_role_doesnt_tag():
    """The engine drops such a mark, so it can't explain a break either."""
    demand = {key: req for key, req in DEMAND.items() if key[:2] != (NIGHT, 2)}

    result = check([at(MORNING, 2), at(NIGHT, 2)], constraints=_musts((2, MORNING), (2, NIGHT)), demand=demand)

    assert _tags(result) == [("two_shifts_same_day", False)]


# --- Drift: whatever the engine produces passes the checker ---

def _engine_week_passes(employees, *, settings=None, states=None, constraints=None, demand=None, rules=None):
    shifts = SHIFTS[:3]
    demand = demand or {(s.id, d): 1 for s in shifts for d in range(7)}
    result = solve(
        employees, shifts, demand, weights=LocationWeights(**QUIET),
        settings=settings, states=states, constraints=constraints, rules=rules,
    )
    assert result.status in ("OPTIMAL", "FEASIBLE")
    placements = [
        Placement(employee_id=a.employee_id, shift_id=a.shift_id, day_idx=a.day_idx, position_id=a.position_id)
        for a in result.assignments
    ]
    full_demand = {(*key, DEFAULT_POSITION): req for key, req in demand.items()}
    checked = check_schedule(
        placements,
        shifts=shifts,
        demand=full_demand,
        employee_positions={e.id: {DEFAULT_POSITION} for e in employees},
        weekly_constraints=constraints or [],
        employee_settings=settings or {},
        employee_states=states or {},
        active_employee_ids=[e.id for e in employees],
        rules=rules,
    )
    # The engine breaks a rule only for must_work marks, and the checker tags exactly those breaks
    assert [v for v in checked.violations if not v.by_must_work] == []
    # The minimums the checker finds short are exactly the ones the engine lowered
    assert sorted((w.employee_id, w.count, w.limit) for w in checked.warnings) == sorted(
        (m.employee_id, m.applied, m.requested) for m in result.lowered_min_shifts
    )
    return result, checked


def test_engine_output_passes_with_history():
    employees = [Employee(id=i, is_active=True) for i in range(1, 5)]
    states = {
        1: EmployeeHistoricalState(employee_id=1, history_streak=6, last_shift_end=7 * 60),
        2: EmployeeHistoricalState(employee_id=2, history_streak=3, trailing_nights=2, last_shift_end=-60),
    }

    _engine_week_passes(employees, states=states)


def test_engine_output_passes_with_week_only_streak():
    """The engine may give a week-only location 6 days after 6 last week; the checker, with the same rules, agrees."""
    employees = [Employee(id=i, is_active=True) for i in range(1, 5)]
    states = {i: EmployeeHistoricalState(employee_id=i, history_streak=6) for i in range(1, 5)}

    _engine_week_passes(employees, states=states, rules=WEEK_ONLY)


def test_engine_output_passes_with_the_weekend_rule():
    employees = [Employee(id=i, is_active=True) for i in range(1, 5)]
    states = {i: EmployeeHistoricalState(employee_id=i, weekend_streak=3) for i in (1, 2)}
    settings = {i: EmployeeSettings(employee_id=i, min_shifts_per_week=6, max_shifts_per_week=7) for i in (1, 2)}

    _engine_week_passes(employees, settings=settings, states=states, rules=WEEKEND_RULE)


def test_engine_output_passes_with_requests_and_limits():
    employees = [Employee(id=i, is_active=True) for i in range(1, 6)]
    settings = {
        1: EmployeeSettings(employee_id=1, min_shifts_per_week=5, max_shifts_per_week=5),
        2: EmployeeSettings(employee_id=2, min_shifts_per_week=0, max_shifts_per_week=2),
        3: EmployeeSettings(employee_id=3, min_shifts_per_week=6, max_shifts_per_week=6),
    }
    constraints = [
        constraint(1, 0, [NIGHT], ConstraintType.MUST_WORK),
        constraint(3, 1, [MORNING, EVENING, NIGHT], ConstraintType.CANNOT_WORK),
        constraint(4, 4, [EVENING], ConstraintType.MUST_WORK),
    ]

    _engine_week_passes(employees, settings=settings, constraints=constraints)


def test_engine_output_passes_when_minimums_are_cut():
    """7 slots for two minimums of 6: the engine cuts them, and the checker warns about exactly those cuts."""
    employees = [Employee(id=i, is_active=True) for i in (1, 2)]
    settings = {i: EmployeeSettings(employee_id=i, min_shifts_per_week=6, max_shifts_per_week=7) for i in (1, 2)}
    demand = {(MORNING, d): 1 for d in range(7)}

    result, _ = _engine_week_passes(employees, settings=settings, demand=demand)

    assert sorted(m.applied for m in result.lowered_min_shifts) == [3, 4]


def test_engine_output_passes_with_clashing_marks():
    """Marks that break the rules: the draft keeps them, and the checker tags every break."""
    employees = [Employee(id=i, is_active=True) for i in range(1, 5)]
    settings = {2: EmployeeSettings(employee_id=2, min_shifts_per_week=0, max_shifts_per_week=2)}
    states = {
        3: EmployeeHistoricalState(employee_id=3, history_streak=5, last_shift_end=7 * 60, weekend_streak=3),
    }
    constraints = [
        *_musts((0, NIGHT), (1, MORNING), (2, MORNING), (2, NIGHT)),
        *_musts((0, EVENING), (3, EVENING), (5, EVENING), employee_id=2),
        *_musts((0, MORNING), (1, MORNING), (FRI, EVENING), employee_id=3),
    ]

    _, checked = _engine_week_passes(
        employees, settings=settings, states=states, constraints=constraints, rules=WEEKEND_RULE,
    )

    assert sorted(v.code for v in checked.violations) == [
        "max_shifts", "short_rest", "short_rest", "two_shifts_same_day", "weekend_streak", "work_streak",
    ]
