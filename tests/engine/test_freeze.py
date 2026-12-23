"""Auto-assign with parts of the board frozen: they stay as they are, and the rest is solved around them."""
import random

import pytest

from app.core.enums import ConstraintType
from app.core.models import Employee, EmployeeSettings, LocationWeights
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.inputs import EngineAssignment, FreezeInput
from app.engine.schedule_checker import Placement, check_schedule
from app.engine.solver import IgnoredMustWork, LoweredMinShifts, ShiftOptimizer
from tests.engine.helpers import DEFAULT_POSITION, QUIET, constraint, shift, solve, worked

MORNING, EVENING, NIGHT = 1, 2, 3
SHIFTS = [shift(MORNING, "07:00", "15:00"), shift(EVENING, "15:00", "23:00"), shift(NIGHT, "23:00", "07:00")]
WEEK = range(7)


def card(employee_id, day_idx, shift_id, position_id=DEFAULT_POSITION):
    """A card on the board."""
    return EngineAssignment(employee_id=employee_id, shift_id=shift_id, position_id=position_id, day_idx=day_idx)


def frozen(board, *, rows=(), days=(), employees=(), cards=()):
    """The board, with these parts frozen. A row is a shift_id, or (shift_id, position_id); cards are frozen on their own."""
    rows = [row if isinstance(row, tuple) else (row, DEFAULT_POSITION) for row in rows]
    return FreezeInput(tuple(board), frozenset(rows), frozenset(days), frozenset(employees), single(cards))


def single(cards):
    """The keys of cards frozen on their own."""
    return frozenset((c.employee_id, c.day_idx, c.shift_id) for c in cards)


def staff(*ids):
    return [Employee(id=i, is_active=True) for i in ids]


def limits(employee_id, *, min_shifts=0, max_shifts=6, **kwargs):
    """One employee's settings, as `solve` takes them."""
    return {employee_id: EmployeeSettings(
        employee_id=employee_id, min_shifts_per_week=min_shifts, max_shifts_per_week=max_shifts, **kwargs,
    )}


def missing(result):
    """The empty slots: (shift_id, day_idx) -> how many."""
    return {(u.shift_id, u.day_idx): u.missing for u in result.unfilled}


# --- What is frozen stays, empty slots included ---

def test_a_frozen_row_keeps_its_cards_and_its_empty_slots():
    demand = {(s, d): 1 for s in (MORNING, EVENING) for d in WEEK}
    row = {card(1, 0, MORNING), card(1, 2, MORNING)}

    result = solve(staff(1, 2, 3), SHIFTS, demand, freeze=frozen(row, rows=[MORNING]))

    assert result.status == "OPTIMAL"
    assert {a for a in result.assignments if a.shift_id == MORNING} == row
    # The other row is filled; the frozen one's empty slots are still reported
    assert missing(result) == {(MORNING, d): 1 for d in WEEK if d not in (0, 2)}


def test_a_frozen_row_is_one_role_of_the_shift():
    guard, supervisor = 1, 2
    demand = {(MORNING, 0, guard): 1, (MORNING, 0, supervisor): 1}

    result = solve(
        staff(1, 2), SHIFTS, demand, positions={1: {guard, supervisor}, 2: {guard, supervisor}},
        freeze=frozen([card(1, 0, MORNING, guard)], rows=[(MORNING, guard)]),
    )

    assert set(result.assignments) == {card(1, 0, MORNING, guard), card(2, 0, MORNING, supervisor)}


def test_a_frozen_day_keeps_its_cards_and_its_empty_slots():
    demand = {(s, d): 1 for s in (MORNING, EVENING) for d in WEEK}

    result = solve(staff(1, 2, 3), SHIFTS, demand, freeze=frozen([card(2, 3, EVENING)], days=[3]))

    assert result.status == "OPTIMAL"
    assert [a for a in result.assignments if a.day_idx == 3] == [card(2, 3, EVENING)]
    assert missing(result) == {(MORNING, 3): 1}


def test_a_frozen_employee_keeps_their_week_and_gets_nothing_else():
    """Their minimum and their must_work are not chased or reported: the scheduler fixed the whole week."""
    demand = {(MORNING, d): 2 for d in range(4)}

    result = solve(
        staff(1, 2), SHIFTS, demand, settings=limits(1, min_shifts=3),
        constraints=[constraint(1, 2, [MORNING], ConstraintType.MUST_WORK)],
        freeze=frozen([card(1, 1, MORNING)], employees=[1]),
    )

    assert [a for a in result.assignments if a.employee_id == 1] == [card(1, 1, MORNING)]
    assert worked(result, 2) == 4
    assert result.lowered_min_shifts == []
    assert result.frozen_must_work == []
    assert result.ignored_must_work == []


def test_cards_outside_the_frozen_parts_are_planned_again():
    """The open card sits where nobody is needed, so it goes; the frozen one doesn't."""
    board = [card(1, 0, MORNING), card(2, 1, MORNING)]

    result = solve(staff(1, 2), SHIFTS, {(EVENING, 4): 1}, freeze=frozen(board, days=[0]))

    assert card(1, 0, MORNING) in result.assignments
    assert card(2, 1, MORNING) not in result.assignments
    assert missing(result) == {}


# --- A card frozen on its own ---

def test_a_single_frozen_card_stays_and_the_rest_of_its_cell_is_filled():
    """The engine alone would put 1 in role 2, the only way to fill both slots; the card keeps them in role 1."""
    demand = {(MORNING, 0, 1): 2, (MORNING, 0, 2): 1}
    kept = card(1, 0, MORNING, 1)

    result = solve(
        staff(1, 2, 3), SHIFTS, demand, positions={1: {1, 2}, 2: {1}, 3: {1}},
        freeze=frozen([kept, card(2, 1, EVENING, 1)], cards=[kept]),
    )

    roles = [a.position_id for a in result.assignments]
    assert kept in result.assignments
    assert roles == [1, 1]
    assert [(u.position_id, u.missing) for u in result.unfilled] == [(2, 1)]


def test_nobody_joins_a_single_frozen_card_above_the_demand():
    """It stays where nobody is needed, and takes the only slot where one person is."""
    board = [card(1, 0, MORNING), card(1, 1, MORNING)]

    result = solve(staff(1, 2), SHIFTS, {(MORNING, 1): 1}, freeze=frozen(board, cards=board))

    assert set(result.assignments) == set(board)
    assert missing(result) == {}


def test_a_single_frozen_card_leaves_the_employees_other_days_open():
    """Their minimum still counts, and a must_work the card gets in the way of is reported."""
    kept = card(1, 0, MORNING)

    result = solve(
        staff(1), SHIFTS, {(MORNING, d): 1 for d in range(3)} | {(EVENING, 0): 1}, settings=limits(1, min_shifts=3),
        constraints=[constraint(1, 0, [EVENING], ConstraintType.MUST_WORK)], freeze=frozen([kept], cards=[kept]),
    )

    assert set(result.assignments) == {card(1, d, MORNING) for d in range(3)}
    assert result.lowered_min_shifts == []
    assert result.frozen_must_work == [IgnoredMustWork(employee_id=1, shift_id=EVENING, day_idx=0)]


def test_a_frozen_card_that_is_not_on_the_board_is_ignored():
    result = solve(staff(1), SHIFTS, {(EVENING, 0): 1}, freeze=frozen([], cards=[card(1, 0, MORNING)]))

    assert result.assignments == [card(1, 0, EVENING)]


# --- Frozen cards that break a hard rule stay, and new placements respect it around them ---

def test_a_frozen_card_on_a_blocked_shift_stays():
    result = solve(
        staff(1), SHIFTS, {(MORNING, 0): 1, (MORNING, 1): 1},
        constraints=[constraint(1, d, [MORNING, EVENING], ConstraintType.CANNOT_WORK) for d in (0, 1)],
        freeze=frozen([card(1, 0, MORNING)], days=[0]),
    )

    assert result.assignments == [card(1, 0, MORNING)]
    assert missing(result) == {(MORNING, 1): 1}


@pytest.mark.parametrize("max_shifts", [0, 1, 2])
def test_frozen_cards_use_up_the_weekly_maximum(max_shifts):
    board = [card(1, 0, MORNING), card(1, 2, MORNING)]

    result = solve(
        staff(1), SHIFTS, {(MORNING, 0): 1, (MORNING, 2): 1, (MORNING, 4): 1},
        settings=limits(1, max_shifts=max_shifts), freeze=frozen(board, days=[0, 2]),
    )

    assert set(result.assignments) == set(board)
    assert missing(result) == {(MORNING, 4): 1}


def test_two_frozen_cards_without_rest_between_them_stay():
    board = [card(1, 0, NIGHT), card(1, 1, MORNING)]

    result = solve(staff(1), SHIFTS, {(NIGHT, 0): 1, (MORNING, 1): 1}, freeze=frozen(board, employees=[1]))

    assert result.status == "OPTIMAL"
    assert set(result.assignments) == set(board)


def test_nobody_is_placed_too_close_to_their_frozen_card():
    result = solve(
        staff(1), SHIFTS, {(NIGHT, 0): 1, (MORNING, 1): 1, (EVENING, 1): 1},
        freeze=frozen([card(1, 0, NIGHT)], rows=[NIGHT]),
    )

    # The evening starts 8 hours after the frozen night; the morning right after it
    assert set(result.assignments) == {card(1, 0, NIGHT), card(1, 1, EVENING)}
    assert missing(result) == {(MORNING, 1): 1}


def test_a_frozen_card_too_close_to_last_week_stays():
    """Saturday's night ended at 07:00 on Sunday, when both mornings start; only the frozen one is kept."""
    early = shift(4, "08:00", "16:00")
    states = {i: EmployeeHistoricalState(i, history_streak=1, last_shift_end=7 * 60) for i in (1, 2)}

    result = solve(
        staff(1, 2), [*SHIFTS, early], {(MORNING, 0): 1, (early.id, 0): 1}, states=states,
        freeze=frozen([card(1, 0, MORNING)], rows=[MORNING]),
    )

    assert result.assignments == [card(1, 0, MORNING)]
    assert missing(result) == {(early.id, 0): 1}


def test_a_frozen_streak_stays_but_is_not_made_longer():
    """6 days in a row carried over, then a frozen Sunday: Monday is off, Tuesday is free again."""
    result = solve(
        staff(1), SHIFTS, {(MORNING, d): 1 for d in range(3)},
        states={1: EmployeeHistoricalState(1, history_streak=6, last_shift_end=-9 * 60)},
        freeze=frozen([card(1, 0, MORNING)], days=[0]),
    )

    assert result.status == "OPTIMAL"
    assert set(result.assignments) == {card(1, 0, MORNING), card(1, 2, MORNING)}
    assert missing(result) == {(MORNING, 1): 1}


def test_a_whole_frozen_week_without_a_day_off_stays():
    board = [card(1, d, MORNING) for d in WEEK]

    result = solve(staff(1), SHIFTS, {(MORNING, d): 1 for d in WEEK}, freeze=frozen(board, employees=[1]))

    assert result.status == "OPTIMAL"
    assert set(result.assignments) == set(board)


def test_two_frozen_cards_on_one_day_stay_and_take_the_day():
    """Two nights and a wish for them, so the soft rules that count one shift a day are covered too."""
    second_night = shift(4, "22:30", "06:30")
    board = [card(1, 0, NIGHT), card(1, 0, second_night.id)]
    weights = LocationWeights(**{**QUIET, "max_nights": 10, "consecutive_nights": 10, "prefer_to": 10, "target_shifts": 10})

    result = solve(
        staff(1), [*SHIFTS, second_night], {(NIGHT, 0): 1, (second_night.id, 0): 1, (EVENING, 0): 1},
        weights=weights, settings=limits(1, target_shifts=2, max_nights=2),
        constraints=[constraint(1, 0, [NIGHT, second_night.id], ConstraintType.PREFER_TO)],
        freeze=frozen(board, rows=[NIGHT, second_night.id]),
    )

    assert result.status == "OPTIMAL"
    assert set(result.assignments) == set(board)
    assert missing(result) == {(EVENING, 0): 1}
    assert result.penalty == 0


def test_the_day_of_a_frozen_card_is_taken():
    result = solve(
        staff(1), SHIFTS, {(MORNING, 0): 1, (EVENING, 0): 1}, freeze=frozen([card(1, 0, MORNING)], rows=[MORNING]),
    )

    assert result.assignments == [card(1, 0, MORNING)]
    assert missing(result) == {(EVENING, 0): 1}


# --- Frozen cards against the demand ---

def test_frozen_cards_above_the_demand_stay_and_nobody_joins_them():
    board = [card(1, 0, MORNING), card(2, 0, MORNING)]

    result = solve(staff(1, 2, 3), SHIFTS, {(MORNING, 0): 1}, freeze=frozen(board, employees=[1, 2]))

    assert set(result.assignments) == set(board)
    assert missing(result) == {}


def test_a_frozen_card_where_nobody_is_needed_stays():
    result = solve(staff(1), SHIFTS, {(MORNING, 1): 1}, freeze=frozen([card(1, 0, EVENING)], days=[0]))

    assert set(result.assignments) == {card(1, 0, EVENING), card(1, 1, MORNING)}
    assert missing(result) == {}


def test_a_frozen_card_in_a_role_the_employee_does_not_hold_stays_and_fills_the_slot():
    result = solve(
        staff(1, 2), SHIFTS, {(MORNING, 0, 2): 1}, positions={1: {1}, 2: {2}},
        freeze=frozen([card(1, 0, MORNING, 2)], employees=[1]),
    )

    assert result.assignments == [card(1, 0, MORNING, 2)]
    assert missing(result) == {}


@pytest.mark.parametrize("gone", [
    pytest.param(dict(is_active=False, roles={1}), id="left"),
    pytest.param(dict(is_active=True, roles=set()), id="no active role"),
])
def test_a_frozen_card_of_someone_the_engine_does_not_schedule_stays_and_fills_the_slot(gone):
    employees = [Employee(id=1, is_active=gone["is_active"]), *staff(2, 3)]

    result = solve(
        employees, SHIFTS, {(MORNING, 0): 2}, positions={1: gone["roles"], 2: {1}, 3: {1}},
        freeze=frozen([card(1, 0, MORNING)], employees=[1]),
    )

    assert card(1, 0, MORNING) in result.assignments
    assert len(result.assignments) == 2
    assert missing(result) == {}


# --- Minimums and must_work that the frozen parts make impossible ---

def test_a_minimum_out_of_reach_is_lowered_and_reported():
    result = solve(
        staff(1), SHIFTS, {(MORNING, d): 1 for d in WEEK}, settings=limits(1, min_shifts=4),
        freeze=frozen([], days=range(5)),
    )

    assert result.status == "OPTIMAL"
    assert {a.day_idx for a in result.assignments} == {5, 6}
    assert result.lowered_min_shifts == [LoweredMinShifts(employee_id=1, requested=4, applied=2)]


def test_frozen_cards_count_toward_the_minimum():
    result = solve(
        staff(1), SHIFTS, {(MORNING, d): 1 for d in range(3)}, settings=limits(1, min_shifts=3),
        freeze=frozen([card(1, 0, MORNING)], days=[0]),
    )

    assert worked(result, 1) == 3
    assert result.lowered_min_shifts == []


def test_a_must_work_in_a_frozen_empty_row_is_reported():
    result = solve(
        staff(1), SHIFTS, {(MORNING, 2): 1}, constraints=[constraint(1, 2, [MORNING], ConstraintType.MUST_WORK)],
        freeze=frozen([], rows=[MORNING]),
    )

    assert result.status == "OPTIMAL"
    assert result.assignments == []
    assert result.frozen_must_work == [IgnoredMustWork(employee_id=1, shift_id=MORNING, day_idx=2)]


def test_a_must_work_met_by_a_frozen_card_is_not_reported():
    result = solve(
        staff(1), SHIFTS, {(MORNING, 2): 1, (EVENING, 2): 1},
        constraints=[constraint(1, 2, [MORNING, EVENING], ConstraintType.MUST_WORK)],
        freeze=frozen([card(1, 2, EVENING)], rows=[EVENING]),
    )

    assert result.assignments == [card(1, 2, EVENING)]
    assert result.frozen_must_work == []


def test_must_work_still_comes_before_filling_slots():
    """The Monday night costs two mornings around it, and is kept all the same."""
    demand = {(NIGHT, 1): 1, (MORNING, 1): 1, (MORNING, 2): 1}

    result = solve(
        staff(1), SHIFTS, demand, constraints=[constraint(1, 1, [NIGHT], ConstraintType.MUST_WORK)],
        freeze=frozen([], days=[5]),
    )

    assert result.assignments == [card(1, 1, NIGHT)]
    assert result.frozen_must_work == []


# --- The run itself ---

@pytest.mark.parametrize("freeze", [None, frozen([card(1, 0, MORNING)], days=[0])], ids=["no freeze", "freeze"])
def test_the_solve_has_two_phases(monkeypatch, freeze):
    solvers = []
    new_solver = ShiftOptimizer._new_solver
    monkeypatch.setattr(
        ShiftOptimizer, "_new_solver", lambda self, limit: solvers.append(limit) or new_solver(self, limit),
    )

    result = solve(staff(1), SHIFTS, {(MORNING, 0): 1, (MORNING, 1): 1}, freeze=freeze)

    assert result.status == "OPTIMAL"
    assert len(solvers) == 2


def _random_run(seed):
    """
    A random board that breaks every rule, with random parts of it frozen. Employee 5 holds no role and
    employee 6 left. Returns the freeze, the result, and a function that checks a schedule's hard rules.
    """
    rng = random.Random(seed)
    shifts = [*SHIFTS, shift(4, "22:45", "07:00"), shift(5, "10:00", "18:00")]
    shift_ids, ids, roles = range(1, 6), range(1, 7), (1, 2)
    positions = {i: {1} if i % 2 else {1, 2} for i in ids} | {5: set()}
    demand = {(s, d, p): rng.randint(0, 2) for s in shift_ids for d in WEEK for p in roles}

    cards = [card(rng.choice(ids), rng.choice(WEEK), rng.choice(shift_ids), rng.choice(roles)) for _ in range(rng.randint(5, 60))]
    board = {(c.employee_id, c.day_idx, c.shift_id): c for c in cards}.values()
    freeze = frozen(
        board,
        rows=[(rng.choice(shift_ids), rng.choice(roles)) for _ in range(rng.randint(0, 4))],
        days=rng.sample(WEEK, rng.randint(0, 4)),
        employees=rng.sample(ids, rng.randint(0, 3)),
        cards=rng.sample(list(board), rng.randint(0, min(5, len(board)))),
    )
    marks = [
        constraint(rng.choice(ids), rng.choice(WEEK), rng.choice([[1], [2], [3, 4], [5]]), rng.choice(list(ConstraintType)))
        for _ in range(20)
    ]
    settings = {}
    for i in ids:
        settings |= limits(
            i, min_shifts=rng.randint(0, 6), max_shifts=rng.randint(0, 6), target_shifts=rng.choice([None, 0, 5, 9]),
            max_nights=rng.choice([None, 0, 2]), min_mornings=rng.choice([None, 3]),
        )
    states = {
        i: EmployeeHistoricalState(i, rng.randint(0, 6), rng.randint(0, 2), rng.randint(0, 1), rng.choice([None, 420, -60]))
        for i in ids
    }

    def violations(assignments):
        found = check_schedule(
            [Placement(a.employee_id, a.shift_id, a.day_idx, a.position_id) for a in assignments],
            shifts=shifts, demand=demand, employee_positions=positions, weekly_constraints=marks,
            employee_settings=settings, employee_states=states, active_employee_ids=[1, 2, 3, 4, 5], num_days=7,
        ).violations
        # The must_work marks win over the rules they alone break
        return {(v.code, v.employee_id, v.cells) for v in found if not v.by_must_work}

    employees = [Employee(id=i, is_active=i != 6) for i in ids]
    result = solve(
        employees, shifts, demand, settings=settings, states=states, constraints=marks, positions=positions, freeze=freeze,
    )
    return freeze, result, violations


@pytest.mark.parametrize("seed", range(25))
def test_any_board_can_be_frozen(seed):
    """A run with a freeze never fails, keeps the frozen parts exactly, and breaks no rule of its own."""
    freeze, result, violations = _random_run(seed)

    def closed(assignments):
        return {
            a for a in assignments
            if freeze.is_closed(a.employee_id, a.day_idx, a.shift_id, a.position_id)
            or (a.employee_id, a.day_idx, a.shift_id) in freeze.single_cards
        }

    assert result.status != "FAILED"
    assert closed(result.assignments) == closed(freeze.board)
    new = violations(result.assignments) - violations(closed(result.assignments))
    # The lower bounds may be missed around the frozen parts; the result reports those
    assert {v for v in new if "min" not in v[0] and "must" not in v[0]} == set()
