"""
Position fairness (LocationWeights.position_fairness): the shifts outside an employee's primary role are
split among the employees who can take them, in proportion to their targets, over the previous week
(EmployeeHistoricalState.last_week_positions) and this one. Every role but the primary counts 1. The k-th
such shift this week costs weight × POSITION_FAIRNESS_SCALE (10) × (before + k - 1) / (last week + target),
rounded half up, so the first is free for an employee who had none last week.
"""
import pytest

from app.core.models import Employee, EmployeeSettings, LocationWeights
from app.engine.coverage import position_fairness_step_costs
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.inputs import EngineAssignment, FreezeInput
from tests.engine.helpers import QUIET, shift, solve, worked

# Supervisor (everyone's primary), controller, general
SV, CTRL, GEN = 1, 2, 3
FLEXIBLE = {SV, CTRL}
MORNING, EVENING = 1, 2
SHIFTS = [shift(MORNING, "07:00", "15:00"), shift(EVENING, "15:00", "23:00")]
WEIGHTS = LocationWeights(**{**QUIET, "position_fairness": 2})


def _employees(*ids):
    return [Employee(id=i, is_active=True) for i in ids]


def _settings(*targets):
    """Employee i gets the i-th target; min 0, so the weekly minimum doesn't steer who works."""
    return {
        i: EmployeeSettings(employee_id=i, min_shifts_per_week=0, max_shifts_per_week=7, target_shifts=target)
        for i, target in enumerate(targets, start=1)
    }


def _controller_mornings(*days):
    return {(MORNING, d, CTRL): 1 for d in days}


def _outside(result, employee_id: int) -> int:
    """The employee's shifts outside SV, their primary."""
    return sum(1 for a in result.assignments if a.employee_id == employee_id and a.position_id != SV)


@pytest.mark.parametrize("weight, before, last_week, target, steps, expected", [
    # A typical employee (5 shifts last week, target 5): weight × (before + k - 1); the first is free
    (2, 0, 5, 5, 3, [0, 2, 4]),
    # ...unless they had some last week
    (2, 3, 5, 5, 2, [6, 8]),
    # 20(k - 1) / 6 = 0, 3.3, 6.7
    (2, 0, 0, 6, 3, [0, 3, 7]),
    # 10(k - 1) / 4 = 0, 2.5, 5: halves round up
    (1, 0, 0, 4, 3, [0, 3, 5]),
    # No shifts last week and no target: the denominator is 1, not 0
    (2, 0, 0, 0, 2, [0, 20]),
    (0, 4, 5, 5, 2, [0, 0]),
    (2, 0, 5, 5, 0, []),
])
def test_step_costs(weight, before, last_week, target, steps, expected):
    assert position_fairness_step_costs(weight, before, last_week, target, steps) == expected


def test_step_costs_never_decrease():
    """The minimizer takes the cheap steps first only because the costs never fall."""
    for weight in range(4):
        for before in range(4):
            for last_week in range(8):
                for target in range(-1, 8):
                    costs = position_fairness_step_costs(weight, before, last_week, target, 10)
                    assert costs == sorted(costs)


def test_shifts_outside_the_primary_are_split_evenly():
    """
    Employees 1 and 2 hold SV (primary) and controller, employee 3 SV only. The targets (5, 5, 4) add
    up to the 14 slots. The 7 controller shifts go 4 / 3: with target 5 the k-th costs 4(k - 1), so
    4 + 3 costs 24 + 12 and 5 + 2 costs 40 + 4. Nobody's count moves off their target.
    """
    demand = {**{(MORNING, d, SV): 1 for d in range(7)}, **_controller_mornings(*range(7))}
    weights = LocationWeights(**{**QUIET, "target_shifts": 15, "position_fairness": 2})

    result = solve(
        _employees(1, 2, 3), SHIFTS, demand, weights=weights, settings=_settings(5, 5, 4),
        positions={1: FLEXIBLE, 2: FLEXIBLE, 3: {SV}}, primary={1: SV, 2: SV, 3: SV},
    )

    assert result.status == "OPTIMAL"
    assert result.unfilled == []
    assert sorted((_outside(result, 1), _outside(result, 2))) == [3, 4]
    assert [worked(result, i) for i in (1, 2, 3)] == [5, 5, 4]
    assert result.penalty == 36


def test_split_in_proportion_to_the_targets():
    """
    Targets 6 and 3, 3 controller shifts: the full-timer's steps cost 20(k - 1) / 6 (0, 3, 7), the
    part-timer's 20(k - 1) / 3 (0, 7, 13). 2 + 1 costs 0 + 3 + 0 = 3; 3 + 0 costs 10, 1 + 2 costs 7.
    """
    result = solve(
        _employees(1, 2), SHIFTS, _controller_mornings(0, 1, 2), weights=WEIGHTS, settings=_settings(6, 3),
        positions={1: FLEXIBLE, 2: FLEXIBLE}, primary={1: SV, 2: SV},
    )

    assert result.status == "OPTIMAL"
    assert (_outside(result, 1), _outside(result, 2)) == (2, 1)
    assert result.penalty == 3


def test_last_week_counts_and_every_role_but_the_primary_counts_one():
    """
    Equal targets (5). Last week employee 1 worked 3 of their 5 shifts outside SV (1 controller and 2
    general, a role ranked other), employee 2 none. Employee 1's next costs 2 × (3 + k - 1), employee
    2's 2 × (k - 1), so all 3 controller shifts go to employee 2 (0 + 2 + 4, where 1 + 2 costs 6 + 0 + 2)
    and both end the 2 weeks with 3 of 10 outside SV.
    """
    states = {
        1: EmployeeHistoricalState(employee_id=1, last_week_positions={SV: 2, CTRL: 1, GEN: 2}),
        2: EmployeeHistoricalState(employee_id=2, last_week_positions={SV: 5}),
    }

    result = solve(
        _employees(1, 2), SHIFTS, _controller_mornings(0, 1, 2), weights=WEIGHTS, settings=_settings(5, 5),
        states=states, positions={1: {SV, CTRL, GEN}, 2: FLEXIBLE}, primary={1: SV, 2: SV}, other={1: {GEN}},
    )

    assert result.status == "OPTIMAL"
    assert (_outside(result, 1), _outside(result, 2)) == (0, 3)
    assert result.penalty == 6


@pytest.mark.parametrize("primary, settings", [
    # No active primary: they prefer no role, as in role_cost
    ({1: None}, _settings(5)),
    # No settings row: no target to measure the share against
    ({1: SV}, {}),
])
def test_employees_left_out(primary, settings):
    result = solve(
        _employees(1), SHIFTS, _controller_mornings(0, 1), weights=WEIGHTS, settings=settings,
        positions={1: FLEXIBLE}, primary=primary,
    )

    assert worked(result, 1) == 2
    assert result.penalty == 0


@pytest.mark.parametrize("roles, expected_penalty", [
    # Only SV: nothing to split, so even frozen controller cards are free here
    ({SV}, 0),
    # SV and controller: the same 2 cards are their 1st and 2nd shifts outside SV, 0 + 20 × 1 / 5
    (FLEXIBLE, 4),
])
def test_only_employees_with_another_role_take_part(roles, expected_penalty):
    board = tuple(EngineAssignment(employee_id=1, shift_id=MORNING, position_id=CTRL, day_idx=d) for d in (0, 1))
    freeze = FreezeInput(board=board, single_cards=frozenset({(1, 0, MORNING), (1, 1, MORNING)}))

    result = solve(
        _employees(1), SHIFTS, _controller_mornings(0, 1), weights=WEIGHTS, settings=_settings(5),
        positions={1: roles}, primary={1: SV}, freeze=freeze,
    )

    assert worked(result, 1) == 2
    assert result.penalty == expected_penalty


def test_weight_zero_turns_it_off():
    result = solve(
        _employees(1, 2), SHIFTS, _controller_mornings(0, 1, 2), weights=LocationWeights(**QUIET),
        settings=_settings(6, 3), positions={1: FLEXIBLE, 2: FLEXIBLE}, primary={1: SV, 2: SV},
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == 0


def test_frozen_cards_outside_the_primary_count_and_stay_feasible():
    """
    Employee 1 is frozen as controller on Sunday morning and evening (2 shifts in one day with no rest
    between them: both break hard rules). They count as 2 of employee 1's, so Monday's and Tuesday's
    controller shifts go to employee 2: 0 + 4 each (target 5), where a 3rd for employee 1 would cost 8
    against employee 2's 2nd at 4.
    """
    board = (
        EngineAssignment(employee_id=1, shift_id=MORNING, position_id=CTRL, day_idx=0),
        EngineAssignment(employee_id=1, shift_id=EVENING, position_id=CTRL, day_idx=0),
    )
    freeze = FreezeInput(board=board, single_cards=frozenset({(1, 0, MORNING), (1, 0, EVENING)}))
    demand = {(MORNING, 0, CTRL): 1, (EVENING, 0, CTRL): 1, **_controller_mornings(1, 2)}

    result = solve(
        _employees(1, 2), SHIFTS, demand, weights=WEIGHTS, settings=_settings(5, 5),
        positions={1: FLEXIBLE, 2: FLEXIBLE}, primary={1: SV, 2: SV}, freeze=freeze,
    )

    assert result.status == "OPTIMAL"
    placed = {(a.employee_id, a.day_idx, a.shift_id) for a in result.assignments}
    assert placed == {(1, 0, MORNING), (1, 0, EVENING), (2, 1, MORNING), (2, 2, MORNING)}
    assert result.penalty == 8
