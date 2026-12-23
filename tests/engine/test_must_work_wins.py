"""must_work marks win over the hard rules: the draft keeps every mark, and the check tags each break."""
from app.core.enums import ConstraintType
from app.core.models import Employee, EmployeeSettings, LocationWeights
from app.engine.coverage import EngineOverstaff
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.inputs import EngineAssignment, FreezeInput
from app.engine.schedule_checker import Placement, check_schedule
from tests.engine.helpers import DEFAULT_POSITION, QUIET, constraint, shift, solve, worked

MORNING, EVENING, NIGHT = 1, 2, 3
SHIFTS = [shift(MORNING, "07:00", "15:00"), shift(EVENING, "15:00", "23:00"), shift(NIGHT, "23:00", "07:00")]


def _musts(*day_shifts, employee_id=1):
    return [constraint(employee_id, d, [s], ConstraintType.MUST_WORK) for d, s in day_shifts]


def _settings(employee_id=1, max_shifts=7, min_shifts=0):
    return EmployeeSettings(employee_id=employee_id, min_shifts_per_week=min_shifts, max_shifts_per_week=max_shifts)


def _run(demand, constraints, *, employees=(1,), shifts=SHIFTS, settings=None, states=None, num_days=7, freeze=None):
    """Solves, then checks the draft: (result, [(code, by_must_work)] of the check's violations)."""
    staff = [Employee(id=i, is_active=True) for i in employees]
    result = solve(
        staff, shifts, demand, weights=LocationWeights(**QUIET), settings=settings, states=states,
        constraints=constraints, num_days=num_days, freeze=freeze,
    )
    assert result.status == "OPTIMAL"
    checked = check_schedule(
        [Placement(a.employee_id, a.shift_id, a.day_idx, a.position_id) for a in result.assignments],
        shifts=shifts,
        demand={(*key, DEFAULT_POSITION): req for key, req in demand.items()},
        employee_positions={i: {DEFAULT_POSITION} for i in employees},
        weekly_constraints=constraints,
        employee_settings=settings or {},
        employee_states=states or {},
        active_employee_ids=employees,
        num_days=num_days,
    )
    return result, [(v.code, v.by_must_work) for v in checked.violations]


def _cells(result, employee_id=1):
    return {(a.day_idx, a.shift_id) for a in result.assignments if a.employee_id == employee_id}


def test_two_marks_too_close_are_both_kept():
    """Night, then the next morning: no rest at all, but both are marked."""
    result, violations = _run({(NIGHT, 0): 1, (MORNING, 1): 1}, _musts((0, NIGHT), (1, MORNING)), num_days=2)

    assert _cells(result) == {(0, NIGHT), (1, MORNING)}
    assert violations == [("short_rest", True)]


def test_a_mark_right_after_last_week_is_kept():
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=7 * 60)}

    result, violations = _run({(MORNING, 0): 1}, _musts((0, MORNING)), states=states, num_days=1)

    assert _cells(result) == {(0, MORNING)}
    assert violations == [("short_rest", True)]


def test_two_marks_on_one_day_are_both_kept():
    result, violations = _run({(MORNING, 0): 1, (NIGHT, 0): 1}, _musts((0, MORNING), (0, NIGHT)), num_days=1)

    assert _cells(result) == {(0, MORNING), (0, NIGHT)}
    assert violations == [("two_shifts_same_day", True)]


def test_more_marks_than_the_maximum_are_all_kept():
    demand = {(MORNING, d): 1 for d in range(5)}

    result, violations = _run(
        demand, _musts(*[(d, MORNING) for d in range(3)]), settings={1: _settings(max_shifts=2)},
    )

    assert _cells(result) == {(d, MORNING) for d in range(3)}
    assert violations == [("max_shifts", True)]


def test_seven_marked_days_are_all_kept():
    demand = {(MORNING, d): 1 for d in range(7)}

    result, violations = _run(demand, _musts(*[(d, MORNING) for d in range(7)]))

    assert worked(result, 1) == 7
    assert violations == [("work_streak", True)]


def test_marks_after_last_weeks_streak_are_kept_but_the_run_stops_there():
    """4 days at the end of last week, then 3 marked days: the 4th day is still off."""
    demand = {(MORNING, d): 1 for d in range(7)}
    states = {1: EmployeeHistoricalState(employee_id=1, history_streak=4)}

    result, violations = _run(demand, _musts(*[(d, MORNING) for d in range(3)]), states=states)

    assert {(d, MORNING) for d in range(3)} <= _cells(result)
    assert (3, MORNING) not in _cells(result)
    assert violations == [("work_streak", True)]


def test_more_marks_than_the_demand_staff_the_shift_above_it():
    result, violations = _run(
        {(MORNING, 0): 2}, [m for i in (1, 2, 3) for m in _musts((0, MORNING), employee_id=i)],
        employees=(1, 2, 3), num_days=1,
    )

    assert {a.employee_id for a in result.assignments} == {1, 2, 3}
    assert result.overstaffed == [EngineOverstaff(shift_id=MORNING, position_id=DEFAULT_POSITION, day_idx=0, extra=1)]
    assert result.unfilled == []
    assert violations == []


def test_no_overstaffing_when_the_marks_fit():
    result, _ = _run(
        {(MORNING, 0): 2}, [m for i in (1, 2) for m in _musts((0, MORNING), employee_id=i)],
        employees=(1, 2, 3), num_days=1,
    )

    assert result.overstaffed == []


def test_a_mark_with_a_choice_takes_the_shift_that_breaks_nothing():
    """The second day's row has two mornings: 06:00 comes 7 hours after the evening (too close), 07:00 8 hours."""
    m6, m7 = 4, 5
    shifts = [*SHIFTS, shift(m6, "06:00", "14:00"), shift(m7, "07:00", "15:00")]
    constraints = [*_musts((0, EVENING)), constraint(1, 1, [m6, m7], ConstraintType.MUST_WORK)]

    result, violations = _run({(EVENING, 0): 1, (m6, 1): 1, (m7, 1): 1}, constraints, shifts=shifts, num_days=2)

    assert _cells(result) == {(0, EVENING), (1, m7)}
    assert violations == []


def test_a_rule_never_gives_way_for_a_shift_without_a_mark():
    """A marked night, and an open morning right after it: the morning stays empty."""
    result, violations = _run({(NIGHT, 0): 1, (MORNING, 1): 1}, _musts((0, NIGHT)), num_days=2)

    assert _cells(result) == {(0, NIGHT)}
    assert [(u.day_idx, u.shift_id) for u in result.unfilled] == [(1, MORNING)]
    assert violations == []


def test_a_minimum_is_cut_rather_than_a_rule_broken():
    """
    The marked night leaves no rest before the next morning, and the employee's minimum of 2 needs it:
    the minimum is lowered, since only the marks may break a rule.
    """
    result, violations = _run(
        {(NIGHT, 0): 1, (MORNING, 1): 1}, _musts((0, NIGHT)), settings={1: _settings(min_shifts=2)}, num_days=2,
    )

    assert _cells(result) == {(0, NIGHT)}
    assert [(m.requested, m.applied) for m in result.lowered_min_shifts] == [(2, 1)]
    assert violations == []


def test_with_a_freeze_a_mark_is_kept_rather_than_missed():
    """With a freeze the marks have slack, but missing one costs more than breaking a rule for it."""
    card = EngineAssignment(employee_id=2, shift_id=MORNING, position_id=DEFAULT_POSITION, day_idx=0)
    freeze = FreezeInput(board=(card,), single_cards=frozenset({(2, 0, MORNING)}))

    result, violations = _run(
        {(MORNING, 0): 1, (NIGHT, 0): 1, (MORNING, 1): 1}, _musts((0, NIGHT), (1, MORNING)),
        employees=(1, 2), num_days=2, freeze=freeze,
    )

    assert {(0, NIGHT), (1, MORNING)} <= _cells(result)
    assert result.frozen_must_work == []
    assert violations == [("short_rest", True)]


def test_a_frozen_card_on_a_mark_still_counts_as_the_mark():
    """The marked night is frozen; the marked morning after it still wins over the rest rule."""
    card = EngineAssignment(employee_id=1, shift_id=NIGHT, position_id=DEFAULT_POSITION, day_idx=0)
    freeze = FreezeInput(board=(card,), days=frozenset({0}))

    result, violations = _run(
        {(NIGHT, 0): 1, (MORNING, 1): 1}, _musts((0, NIGHT), (1, MORNING)), num_days=2, freeze=freeze,
    )

    assert _cells(result) == {(0, NIGHT), (1, MORNING)}
    assert result.frozen_must_work == []
    assert violations == [("short_rest", True)]


def test_a_frozen_card_without_a_mark_wins_over_a_mark():
    """A frozen morning that is no mark, and a mark for the night that day: the mark is missed and reported."""
    card = EngineAssignment(employee_id=1, shift_id=MORNING, position_id=DEFAULT_POSITION, day_idx=0)
    freeze = FreezeInput(board=(card,), single_cards=frozenset({(1, 0, MORNING)}))

    result, violations = _run({(MORNING, 0): 1, (NIGHT, 0): 1}, _musts((0, NIGHT)), num_days=1, freeze=freeze)

    assert _cells(result) == {(0, MORNING)}
    assert [(m.day_idx, m.shift_id) for m in result.frozen_must_work] == [(0, NIGHT)]
    assert violations == [("must_work_missed", False)]


def test_a_week_without_clashing_marks_gets_no_break():
    """Marks that fit the rules: the same schedule as before, nothing tagged."""
    demand = {(s.id, d): 1 for s in SHIFTS for d in range(7)}
    constraints = _musts((0, MORNING), (2, EVENING), (4, NIGHT))

    result, violations = _run(demand, constraints, employees=(1, 2, 3, 4))

    assert {(0, MORNING), (2, EVENING), (4, NIGHT)} <= _cells(result)
    assert result.overstaffed == []
    assert violations == []
