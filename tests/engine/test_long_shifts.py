"""
Long shifts that cover an empty slot: a long morning (07-19) and a long night (19-07) of one role
cover its evening. Only for a run that may use them (long_cells), and only where a slot would stay empty.
"""
import random

import pytest

from app.core.enums import ConstraintType, DoubleShiftPreference
from app.core.models import Employee, EmployeeSettings, LocationWeights
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.inputs import EngineAssignment, FreezeInput
from app.engine.schedule_checker import Placement, check_schedule
from tests.engine.helpers import DEFAULT_POSITION, QUIET, constraint, shift, solve

M, E, N = 1, 2, 3
SHIFTS = [shift(M, "07:00", "15:00"), shift(E, "15:00", "23:00"), shift(N, "23:00", "07:00")]
# One person in each shift of day 0
ONE_DAY = {(M, 0): 1, (E, 0): 1, (N, 0): 1}
LONG_M, LONG_N = ("07:00", "19:00"), ("19:00", "07:00")
QUIET_WEIGHTS = LocationWeights(**QUIET)


def staff(*ids):
    return [Employee(id=i, is_active=True) for i in ids]


def settings(employee_id, **kwargs):
    values = dict(min_shifts_per_week=0, max_shifts_per_week=6, target_shifts=0)
    values.update(kwargs)
    return {employee_id: EmployeeSettings(employee_id=employee_id, **values)}


def agreed(*employee_ids, day=0):
    """These employees agreed to a long morning and a long night on the day."""
    return {(e, day, s) for e in employee_ids for s in (M, N)}


def run(employees, demand=ONE_DAY, *, num_days=1, **kwargs):
    return solve(employees, SHIFTS, demand, weights=QUIET_WEIGHTS, num_days=num_days, **kwargs)


def hours(result):
    """(day, shift) -> the hours of its cards; (None, None) for the shift's own."""
    found = {}
    for a in result.assignments:
        found.setdefault((a.day_idx, a.shift_id), []).append((a.start_time, a.end_time))
    return found


def empty(result):
    return {(u.shift_id, u.day_idx): u.missing for u in result.unfilled}


def card(employee_id, day_idx, shift_id, times=(None, None), position_id=DEFAULT_POSITION):
    return EngineAssignment(employee_id, shift_id, position_id, day_idx, *times)


def freeze(*board, **parts):
    """The board with every card on it frozen on its own, plus whole `rows` / `days` / `employee_ids`."""
    return FreezeInput(
        board=tuple(board),
        single_cards=frozenset((c.employee_id, c.day_idx, c.shift_id) for c in board),
        **{name: frozenset(values) for name, values in parts.items()},
    )


# --- When a pair is made ---

def test_two_people_cover_three_slots():
    result = run(staff(1, 2), long_cells=agreed(1, 2))

    assert result.status == "OPTIMAL"
    assert hours(result) == {(0, M): [LONG_M], (0, N): [LONG_N]}
    assert result.unfilled == []
    [cover] = result.long_covers
    assert (cover.shift_id, cover.position_id, cover.day_idx) == (E, DEFAULT_POSITION, 0)
    assert {(a.employee_id, a.day_idx, a.shift_id) for a in result.assignments} == {cover.first, cover.last}


def test_long_shifts_are_off_by_default():
    result = run(staff(1, 2))

    assert sum(empty(result).values()) == 1
    assert result.long_covers == []
    assert all(a.start_time is None and a.end_time is None for a in result.assignments)


def test_not_used_when_there_are_enough_people():
    result = run(staff(1, 2, 3), long_cells=agreed(1, 2, 3))

    assert hours(result) == {(0, s): [(None, None)] for s in (M, E, N)}
    assert result.long_covers == []


@pytest.mark.parametrize("cells", [
    {(1, 0, M), (1, 0, N)},                 # Only one of the two agreed
    {(1, 0, M), (2, 0, M)},                 # Both agreed only to a long morning
    {(1, 0, E), (2, 0, E)},                 # To the evening, which is no side of a pair
    agreed(1, 2, day=1),                    # On another day
])
def test_a_pair_needs_both_consents(cells):
    result = run(staff(1, 2), long_cells=cells)

    assert sum(empty(result).values()) == 1
    assert all(a.start_time is None for a in result.assignments), "Never half a cover"
    assert result.long_covers == []


def test_both_sides_work_the_covered_role():
    """The night's only person holds another role, so the guards' evening can't be covered."""
    guard, controller = 10, 20
    demand = {(M, 0, guard): 1, (E, 0, guard): 1, (N, 0, controller): 1}
    positions = {1: {guard}, 2: {controller}}

    result = run(staff(1, 2), demand, positions=positions, primary={}, long_cells=agreed(1, 2))

    assert sum(empty(result).values()) == 1
    assert result.long_covers == []


def test_only_as_many_pairs_as_needed():
    """5 people for 6 slots: one pair, and one regular evening."""
    demand = {(s, 0): 2 for s in (M, E, N)}

    result = run(staff(1, 2, 3, 4, 5), demand, long_cells=agreed(1, 2, 3, 4, 5))

    assert result.unfilled == []
    assert len(result.long_covers) == 1
    assert {cell: sorted(times, key=str) for cell, times in hours(result).items()} == {
        (0, M): sorted([LONG_M, (None, None)], key=str),
        (0, E): [(None, None)],
        (0, N): sorted([LONG_N, (None, None)], key=str),
    }


def test_two_pairs_cover_two_slots():
    demand = {(s, 0): 2 for s in (M, E, N)}

    result = run(staff(1, 2, 3, 4), demand, long_cells=agreed(1, 2, 3, 4))

    assert result.unfilled == []
    assert len(result.long_covers) == 2
    used = [key for c in result.long_covers for key in (c.first, c.last)]
    assert len(set(used)) == 4, "Each card covers one slot"


def test_each_pair_covers_one_role():
    """One long guard pair and one long controller pair, each for its own evening."""
    guard, controller = 10, 20
    demand = {(s, 0, p): 1 for s in (M, E, N) for p in (guard, controller)}
    positions = {1: {guard}, 2: {guard}, 3: {controller}, 4: {controller}}

    result = run(staff(1, 2, 3, 4), demand, positions=positions, primary={}, long_cells=agreed(1, 2, 3, 4))

    assert result.unfilled == []
    assert {(c.position_id, frozenset((c.first[0], c.last[0]))) for c in result.long_covers} == {
        (guard, frozenset({1, 2})), (controller, frozenset({3, 4})),
    }


# --- Rest and the other rules ---

def test_nobody_gets_a_long_morning_and_that_night():
    """One person allowed 2 shifts a day works the morning and the night, but not both ends of a pair."""
    allowed = settings(1, double_shift_pref=DoubleShiftPreference.DONT_CARE)

    result = run(staff(1), settings=allowed, long_cells=agreed(1))

    assert hours(result) == {(0, M): [(None, None)], (0, N): [(None, None)]}
    assert empty(result) == {(E, 0): 1}


def test_a_long_night_keeps_the_rest_from_last_week():
    """
    Their last shift ended Sunday 12:00 (edited hours): 11 hours before a regular night, 7 before a
    long one. An hour earlier there is enough rest.
    """
    cells = {(1, 0, M), (2, 0, N)}
    marks = [constraint(2, 0, [N], ConstraintType.MUST_WORK)]

    def solve_after(last_shift_end):
        state = EmployeeHistoricalState(employee_id=2, history_streak=1, last_shift_end=last_shift_end)
        return run(staff(1, 2), long_cells=cells, constraints=marks, states={2: state})

    assert solve_after(12 * 60).long_covers == []
    assert len(solve_after(11 * 60).long_covers) == 1


def test_a_long_night_keeps_the_rest_from_the_day_before():
    """Day 0's late shift ends at 12:00 of day 1: 11 hours before a regular night, 7 before a long one."""
    late = shift(4, "03:00", "12:00")  # The night after its day: until 12:00 of day 1
    demand = {(4, 0): 1, (M, 1): 1, (E, 1): 1, (N, 1): 1}
    marks = [
        constraint(1, 1, [M], ConstraintType.MUST_WORK),
        constraint(2, 0, [4], ConstraintType.MUST_WORK),
        constraint(2, 1, [N], ConstraintType.MUST_WORK),
    ]

    result = solve(
        staff(1, 2), [*SHIFTS, late], demand, weights=QUIET_WEIGHTS, num_days=2,
        constraints=marks, long_cells=agreed(1, 2, day=1),
    )

    assert empty(result) == {(E, 1): 1}
    assert result.long_covers == []


def test_must_work_on_the_evening_comes_before_a_pair():
    """The marked employee works the evening, so there is nothing to cover."""
    marks = [constraint(3, 0, [E], ConstraintType.MUST_WORK)]

    result = run(staff(1, 2, 3), constraints=marks, long_cells=agreed(1, 2, 3))

    assert [(a.employee_id, a.start_time) for a in result.assignments if a.shift_id == E] == [(3, None)]
    assert result.long_covers == [] and result.overstaffed == []


def test_minimums_come_before_the_empty_slots():
    """
    Employee 3 can work only the evening and has a minimum of 1: they get it, although a pair of the
    others would fill the day too.
    """
    blocks = [constraint(3, 0, [M, N], ConstraintType.CANNOT_WORK)]

    result = run(
        staff(1, 2, 3), constraints=blocks, settings=settings(3, min_shifts_per_week=1), long_cells=agreed(1, 2),
    )

    assert result.lowered_min_shifts == [] and result.unfilled == []
    assert result.long_covers == []


def test_weekly_maximum_counts_a_long_card_once():
    demand = {(s, d): 1 for s in (M, E, N) for d in range(2)}
    limits = {**settings(1, max_shifts_per_week=2), **settings(2, max_shifts_per_week=2)}

    result = run(staff(1, 2), demand, num_days=2, settings=limits, long_cells=agreed(1, 2) | agreed(1, 2, day=1))

    assert result.unfilled == []
    assert len(result.long_covers) == 2


# --- Freeze ---

@pytest.mark.parametrize("long_cells", [(), agreed(1, 2, 3)])
def test_a_frozen_pair_covers_its_slot(long_cells):
    """Nobody is put in the evening the pair covers, whether or not the run may use long shifts."""
    board = freeze(card(1, 0, M, LONG_M), card(2, 0, N, LONG_N))

    result = run(staff(1, 2, 3), freeze=board, long_cells=long_cells)

    assert set(result.assignments) == set(board.board), "The cards keep their hours"
    assert result.unfilled == []
    assert result.long_covers == [], "Only what this run covered"


def test_a_frozen_pair_covers_one_of_two_slots():
    board = freeze(card(1, 0, M, LONG_M), card(2, 0, N, LONG_N))

    result = run(staff(1, 2, 3, 4), {(M, 0): 1, (E, 0): 2, (N, 0): 1}, freeze=board)

    assert len([a for a in result.assignments if a.shift_id == E]) == 1
    assert result.unfilled == []


@pytest.mark.parametrize("first, last", [
    (("07:00", "18:00"), LONG_N),              # An hour open between them
    (LONG_M, (None, None)),                    # Only one is long
    (("07:00", "15:00"), ("15:00", "07:00")),  # The night does it all: not a pair
])
def test_frozen_cards_that_leave_a_gap_cover_nothing(first, last):
    board = freeze(card(1, 0, M, first), card(2, 0, N, last))

    assert empty(run(staff(1, 2), freeze=board)) == {(E, 0): 1}


def test_frozen_cards_of_another_role_cover_nothing():
    board = freeze(card(1, 0, M, LONG_M), card(2, 0, N, LONG_N, position_id=20))
    positions = {1: {DEFAULT_POSITION}, 2: {20}}

    result = run(staff(1, 2), {(M, 0): 1, (E, 0): 1, (N, 0, 20): 1}, positions=positions, freeze=board)

    assert empty(result) == {(E, 0): 1}


def test_must_work_on_a_slot_a_frozen_pair_covers_is_kept():
    """The scheduler's mark wins, and the evening is still within its demand."""
    board = freeze(card(1, 0, M, LONG_M), card(2, 0, N, LONG_N))
    marks = [constraint(3, 0, [E], ConstraintType.MUST_WORK)]

    result = run(staff(1, 2, 3, 4), freeze=board, constraints=marks)

    assert [a.employee_id for a in result.assignments if a.shift_id == E] == [3]
    assert result.frozen_must_work == [] and result.overstaffed == [] and result.unfilled == []


def test_a_frozen_long_card_gets_a_partner_without_a_mark_of_its_own():
    board = freeze(card(1, 0, M, LONG_M))

    result = run(staff(1, 2), freeze=board, long_cells={(2, 0, N)})

    assert hours(result) == {(0, M): [LONG_M], (0, N): [LONG_N]}
    [cover] = result.long_covers
    assert (cover.first, cover.last) == ((1, 0, M), (2, 0, N))


def test_a_frozen_regular_card_is_never_made_long():
    board = freeze(card(1, 0, M))

    result = run(staff(1, 2), freeze=board, long_cells=agreed(1, 2))

    assert card(1, 0, M) in result.assignments
    assert result.long_covers == []


@pytest.mark.parametrize("parts", [{"rows": [(E, DEFAULT_POSITION)]}, {"days": [0]}])
def test_an_empty_slot_of_a_frozen_row_or_day_is_not_covered(parts):
    result = run(staff(1, 2), freeze=freeze(**parts), long_cells=agreed(1, 2))

    assert empty(result)[(E, 0)] == 1
    assert result.long_covers == []


def test_a_frozen_long_card_keeps_the_rest_around_it():
    """
    A card frozen as a long evening, 15:00-07:00: the next morning (regular hours: 8 hours of rest)
    starts right when it ends, so it stays empty.
    """
    demand = {(E, 0): 1, (M, 1): 1}

    regular = run(staff(1), demand, num_days=2, freeze=freeze(card(1, 0, E)))
    edited = run(staff(1), demand, num_days=2, freeze=freeze(card(1, 0, E, ("15:00", "07:00"))))

    assert regular.unfilled == []
    assert empty(edited) == {(M, 1): 1}


def test_a_must_work_mark_wins_over_the_rest_after_an_edited_frozen_card_only_when_both_are_marked():
    demand = {(E, 0): 1, (M, 1): 1}
    board = freeze(card(1, 0, E, ("15:00", "07:00")))
    morning = constraint(1, 1, [M], ConstraintType.MUST_WORK)
    evening = constraint(1, 0, [E], ConstraintType.MUST_WORK)

    one = run(staff(1), demand, num_days=2, freeze=board, constraints=[morning])
    both = run(staff(1), demand, num_days=2, freeze=board, constraints=[evening, morning])

    assert len(one.frozen_must_work) == 1
    assert both.frozen_must_work == [] and both.unfilled == []


# --- The solver and the schedule check agree ---

@pytest.mark.parametrize("seed", range(12))
def test_random_weeks_stay_feasible_and_pass_the_check(seed):
    """
    Short-staffed weeks with random marks, consents, history and an optional frozen board: a run never
    fails, its draft breaks no rule the marks don't explain, and every slot is filled, covered or reported.
    """
    rng = random.Random(seed)
    people = staff(*range(1, 6))
    demand = {(s, d): rng.choice([1, 1, 2]) for s in (M, E, N) for d in range(7)}
    limits = {}
    for emp in people:
        limits.update(settings(
            emp.id, min_shifts_per_week=rng.randint(0, 5), max_shifts_per_week=rng.randint(4, 6), target_shifts=4,
            double_shift_pref=rng.choice(list(DoubleShiftPreference)),
        ))
    states = {
        emp.id: EmployeeHistoricalState(emp.id, history_streak=rng.randint(0, 5), last_shift_end=rng.choice([-60, 420, 720]))
        for emp in people if rng.random() < 0.5
    }
    marks = [
        constraint(emp.id, d, [s], rng.choice([ConstraintType.CANNOT_WORK, ConstraintType.CANNOT_WORK, ConstraintType.MUST_WORK]))
        for emp in people for d in range(7) for s in (M, E, N) if rng.random() < 0.08
    ]
    blocked = {(c.employee_id, c.day_idx, c.shift_ids[0]) for c in marks if c.type == ConstraintType.CANNOT_WORK}
    cells = {(emp.id, d, s) for emp in people for d in range(7) for s in (M, N) if rng.random() < 0.8} - blocked
    inputs = dict(settings=limits, states=states, constraints=marks, long_cells=cells, max_time_seconds=20.0)

    result = run(people, demand, num_days=7, **inputs)

    def check(draft):
        return check_schedule(
            [Placement(a.employee_id, a.shift_id, a.day_idx, a.position_id, a.start_time, a.end_time) for a in draft],
            SHIFTS, {(*key, DEFAULT_POSITION): n for key, n in demand.items()}, {e.id: {DEFAULT_POSITION} for e in people},
            marks, limits, states, [e.id for e in people],
        ).violations

    def assert_adds_up(solved):
        filled, covered, over = {}, {}, {(o.shift_id, o.day_idx): o.extra for o in solved.overstaffed}
        for a in solved.assignments:
            filled[(a.shift_id, a.day_idx)] = filled.get((a.shift_id, a.day_idx), 0) + 1
        for c in solved.long_covers:
            covered[(c.shift_id, c.day_idx)] = covered.get((c.shift_id, c.day_idx), 0) + 1
        for cell, required in demand.items():
            total = filled.get(cell, 0) + covered.get(cell, 0) + empty(solved).get(cell, 0)
            assert total == required + over.get(cell, 0), cell

    assert result.status in ("OPTIMAL", "FEASIBLE")
    assert [v for v in check(result.assignments) if not v.by_must_work] == []
    assert_adds_up(result)
    long_cards = [a for a in result.assignments if a.start_time is not None]
    assert result.long_covers, "The weeks are short enough of people to need pairs"
    assert len(long_cards) == 2 * len(result.long_covers), "Never half a cover"
    assert {(a.employee_id, a.day_idx, a.shift_id) for a in long_cards} <= cells

    # Freeze every card and run again: the pairs still cover their slots, so nothing changes
    again = run(people, demand, num_days=7, freeze=freeze(*result.assignments), **inputs)
    assert again.status in ("OPTIMAL", "FEASIBLE")
    assert set(result.assignments) <= set(again.assignments)
    assert sum(empty(again).values()) <= sum(empty(result).values())
