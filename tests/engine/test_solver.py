from ortools.sat.python import cp_model

from app.core.constants import DEFAULT_LOCATION_WEIGHTS
from app.core.enums import ConstraintType, DoubleShiftPreference
from app.core.models import Employee, ShiftDefinition, LocationWeights, EmployeeSettings
from app.engine.constraints_manager import ConstraintManager
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.solver import ShiftOptimizer
from tests.engine.helpers import QUIET, constraint, solve, worked

SHIFTS = [
    ShiftDefinition(id=1, name="Morning", start_time="07:00", end_time="15:00"),
    ShiftDefinition(id=2, name="Evening", start_time="15:00", end_time="23:00"),
]


def test_phase_two_keeps_phase_one_shortage():
    """
    Working is penalized (target 0), so phase 2 alone would rather leave the slots empty.
    It must keep phase 1's minimum shortage: one slot can't be filled (one employee, two slots
    on day 0), the other three are.
    """
    weights = LocationWeights(target_shifts=50)
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=0, max_shifts_per_week=6, target_shifts=0)}
    demand = {(1, 0): 1, (2, 0): 1, (1, 2): 1, (1, 4): 1}

    result = solve([Employee(id=1, is_active=True)], SHIFTS, demand, weights=weights, settings=settings, num_days=5)

    assert sum(u.missing for u in result.unfilled) == 1
    assert worked(result, 1) == 3
    assert result.penalty == 3 * 50


def test_status_failed_when_hard_rules_conflict():
    """A MUST_WORK and a CANNOT_WORK on the same shift: the one contradiction the marks don't win."""
    demand = {(1, 0): 1}
    constraints = [
        constraint(1, 0, [1], ConstraintType.MUST_WORK),
        constraint(1, 0, [1], ConstraintType.CANNOT_WORK),
    ]

    result = solve([Employee(id=1, is_active=True)], SHIFTS, demand, constraints=constraints, num_days=1)

    assert result.status == "FAILED"
    assert result.failure_reason == "infeasible"
    assert result.assignments == [] and result.penalty is None


def test_status_optimal_when_both_phases_prove_it():
    result = solve([Employee(id=1, is_active=True)], SHIFTS, {(1, 0): 1}, num_days=1)

    assert result.status == "OPTIMAL"
    assert result.failure_reason is None


def test_time_limit_is_split_between_phases(monkeypatch):
    limits = []
    original = ShiftOptimizer._new_solver

    def recording(self, time_limit):
        limits.append(time_limit)
        return original(self, time_limit)

    monkeypatch.setattr(ShiftOptimizer, "_new_solver", recording)

    optimizer = ShiftOptimizer(
        [Employee(id=1, is_active=True)], SHIFTS, None, {(1, 0, 1): 1}, {1: {1}}, {1: 1},
        num_days=1, max_time_seconds=8, num_workers=1,
    )
    optimizer.solve({}, {})

    # Phase 1 gets half the budget, phase 2 whatever phase 1 left (a one-variable model takes far less than 4 s)
    assert len(limits) == 2
    assert limits[0] == 4
    assert 4 < limits[1] <= 8


# Two shifts with the same hours, marked through one constraints-board row
TWIN_SHIFTS = [
    ShiftDefinition(id=1, name="Morning A", start_time="06:45", end_time="15:00"),
    ShiftDefinition(id=2, name="Morning B", start_time="06:45", end_time="15:00"),
]


def test_must_work_on_a_group_assigns_exactly_one_of_its_shifts():
    """must_work on a row of two shifts means one of them, not both (which the daily limit forbids)."""
    constraints = [constraint(1, 0, [1, 2], ConstraintType.MUST_WORK)]

    result = solve(
        [Employee(id=1, is_active=True), Employee(id=2, is_active=True)], TWIN_SHIFTS,
        {(1, 0): 1, (2, 0): 1}, constraints=constraints, num_days=1,
    )

    assert result.status != "FAILED"
    assert [a.shift_id for a in result.assignments if a.employee_id == 1] in ([1], [2])


def test_must_work_on_a_group_keeps_only_the_eligible_shifts():
    """Only shift 2 needs the employee's role, so the request is kept and lands on shift 2."""
    constraints = [constraint(1, 0, [1, 2], ConstraintType.MUST_WORK)]

    result = solve([Employee(id=1, is_active=True)], TWIN_SHIFTS, {(2, 0): 1}, constraints=constraints, num_days=1)

    assert result.ignored_must_work == []
    assert [(a.employee_id, a.shift_id) for a in result.assignments] == [(1, 2)]


def test_must_work_on_a_group_none_eligible_is_reported_with_its_first_shift():
    constraints = [constraint(1, 0, [1, 2], ConstraintType.MUST_WORK)]

    result = solve([Employee(id=1, is_active=True)], TWIN_SHIFTS, {}, constraints=constraints, num_days=1)

    assert [(i.employee_id, i.shift_id, i.day_idx) for i in result.ignored_must_work] == [(1, 1, 0)]


def test_cannot_work_on_a_group_blocks_each_of_its_shifts():
    constraints = [constraint(1, 0, [1, 2], ConstraintType.CANNOT_WORK)]

    result = solve(
        [Employee(id=1, is_active=True)], TWIN_SHIFTS, {(1, 0): 1, (2, 0): 1}, constraints=constraints, num_days=1,
    )

    assert result.assignments == []
    assert sum(u.missing for u in result.unfilled) == 2


# --- prefer_to (soft wish for one of a row's shifts) ---

PREFER = LocationWeights(**{**QUIET, "prefer_to": DEFAULT_LOCATION_WEIGHTS["prefer_to"]})


def test_prefer_to_places_each_employee_in_the_row_they_prefer():
    constraints = [
        constraint(1, 0, [2], ConstraintType.PREFER_TO),
        constraint(2, 0, [1], ConstraintType.PREFER_TO),
    ]

    result = solve(
        [Employee(id=1, is_active=True), Employee(id=2, is_active=True)], SHIFTS,
        {(1, 0): 1, (2, 0): 1}, weights=PREFER, constraints=constraints, num_days=1,
    )

    assert sorted((a.employee_id, a.shift_id) for a in result.assignments) == [(1, 2), (2, 1)]
    assert result.penalty == 0


def test_prefer_to_on_a_group_is_kept_by_either_of_its_shifts():
    constraints = [constraint(1, 0, [1, 2], ConstraintType.PREFER_TO)]

    result = solve(
        [Employee(id=1, is_active=True), Employee(id=2, is_active=True)], TWIN_SHIFTS,
        {(1, 0): 1, (2, 0): 1}, weights=PREFER, constraints=constraints, num_days=1,
    )

    assert worked(result, 1) == 1
    assert result.penalty == 0


def test_prefer_to_does_not_push_an_employee_past_their_target_at_default_weights():
    """
    Two mornings, two employees with a target of one each; employee 1 prefers both. Giving them both
    would keep both wishes but miss two targets (2 x 15), so they get one and one wish is missed (5).
    """
    weights = LocationWeights(**{**QUIET, "target_shifts": DEFAULT_LOCATION_WEIGHTS["target_shifts"],
                                 "prefer_to": DEFAULT_LOCATION_WEIGHTS["prefer_to"]})
    settings = {
        emp_id: EmployeeSettings(employee_id=emp_id, min_shifts_per_week=0, max_shifts_per_week=2, target_shifts=1)
        for emp_id in (1, 2)
    }
    constraints = [constraint(1, d, [1], ConstraintType.PREFER_TO) for d in (0, 1)]

    result = solve(
        [Employee(id=1, is_active=True), Employee(id=2, is_active=True)], SHIFTS,
        {(1, 0): 1, (1, 1): 1}, weights=weights, settings=settings, constraints=constraints, num_days=2,
    )

    assert worked(result, 1) == 1 and worked(result, 2) == 1
    assert result.penalty == DEFAULT_LOCATION_WEIGHTS["prefer_to"]


def test_prefer_to_on_a_row_the_employee_cannot_fill_is_dropped_without_penalty():
    """Only shift 2 needs the employee's role, so a wish for shift 1 can't be kept and is ignored."""
    constraints = [constraint(1, 0, [1], ConstraintType.PREFER_TO)]

    result = solve(
        [Employee(id=1, is_active=True)], TWIN_SHIFTS, {(2, 0): 1}, weights=PREFER, constraints=constraints, num_days=1,
    )

    assert [(a.employee_id, a.shift_id) for a in result.assignments] == [(1, 2)]
    assert result.penalty == 0
    assert result.ignored_must_work == []


# --- The weekly minimum: lowered only when the week can't meet it, by the smallest total, spread ---

MORNING_NIGHT = [
    ShiftDefinition(id=1, name="Morning", start_time="07:00", end_time="15:00"),
    ShiftDefinition(id=3, name="Night", start_time="23:00", end_time="07:00"),
]
THREE_SHIFTS = [
    ShiftDefinition(id=1, name="Morning", start_time="07:00", end_time="15:00"),
    ShiftDefinition(id=2, name="Evening", start_time="15:00", end_time="23:00"),
    ShiftDefinition(id=3, name="Night", start_time="23:00", end_time="07:00"),
]


def _employees(*ids):
    return [Employee(id=i, is_active=True) for i in ids]


def _minimum(emp_id, min_shifts, max_shifts=7, **kwargs):
    return EmployeeSettings(employee_id=emp_id, min_shifts_per_week=min_shifts, max_shifts_per_week=max_shifts, **kwargs)


def _lowered(result):
    return sorted((m.employee_id, m.requested, m.applied) for m in result.lowered_min_shifts)


def _solve_with_total_cut_at_most(monkeypatch, cap, *args, **kwargs):
    """solve(), with the total of the minimums' cuts capped, to show a smaller cut is impossible."""
    original = ConstraintManager.relaxation_cost

    def capped(self, *args, **kwargs):
        self.model.Add(sum(self.min_shifts_slack.values()) <= cap)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ConstraintManager, "relaxation_cost", capped)
    try:
        return solve(*args, **kwargs)
    finally:
        monkeypatch.setattr(ConstraintManager, "relaxation_cost", original)


def test_minimum_cut_for_rest_between_shifts():
    """Two open days, but night (day 0) then morning (day 1) leaves no rest: one shift is all the week gives."""
    result = solve(
        _employees(1), MORNING_NIGHT, {(3, 0): 1, (1, 1): 1}, weights=LocationWeights(**QUIET),
        settings={1: _minimum(1, 2)}, num_days=2,
    )

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 1
    assert _lowered(result) == [(1, 2, 1)]
    assert result.min_shifts_cut_proven


def test_minimum_cut_for_rest_after_last_week():
    """Last week's shift ended at 07:00 on day 0, so the 07:00 morning that day is out."""
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=7 * 60)}

    result = solve(
        _employees(1), SHIFTS, {(1, 0): 1}, weights=LocationWeights(**QUIET),
        settings={1: _minimum(1, 1)}, states=states, num_days=1,
    )

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 0
    assert _lowered(result) == [(1, 1, 0)]


def test_minimum_cut_for_the_work_streak():
    """Six days in a row at the end of last week: day 0 would be the seventh."""
    states = {1: EmployeeHistoricalState(employee_id=1, history_streak=6)}

    result = solve(
        _employees(1), SHIFTS, {(1, 0): 1}, weights=LocationWeights(**QUIET),
        settings={1: _minimum(1, 1)}, states=states, num_days=1,
    )

    assert result.status == "OPTIMAL"
    assert _lowered(result) == [(1, 1, 0)]


def test_minimum_cut_when_employees_compete_for_the_slots():
    """Two minimums of 4 and 5 slots: 3 shifts are cut in all, 2 from one and 1 from the other."""
    demand = {(1, d): 1 for d in range(5)}

    result = solve(
        _employees(1, 2), SHIFTS, demand, weights=LocationWeights(**QUIET),
        settings={1: _minimum(1, 4), 2: _minimum(2, 4)},
    )

    assert result.status == "OPTIMAL"
    assert result.unfilled == []
    assert sorted(m.applied for m in result.lowered_min_shifts) == [2, 3]


def test_minimum_above_the_maximum_is_cut_to_the_maximum():
    demand = {(1, d): 1 for d in range(7)}

    result = solve(
        _employees(1), SHIFTS, demand, weights=LocationWeights(**QUIET), settings={1: _minimum(1, 5, max_shifts=3)},
    )

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 3
    assert _lowered(result) == [(1, 5, 3)]


def test_minimum_above_seven_kept_with_double_shifts():
    """An employee allowed 2 shifts a day can reach a minimum of 8 in 6 days, so nothing is cut."""
    demand = {(s.id, d): 1 for s in THREE_SHIFTS for d in range(7)}
    settings = {1: _minimum(1, 8, max_shifts=8, double_shift_pref=DoubleShiftPreference.DONT_CARE)}

    result = solve(_employees(1), THREE_SHIFTS, demand, weights=LocationWeights(**QUIET), settings=settings)

    assert result.status in ("OPTIMAL", "FEASIBLE")
    assert worked(result, 1) == 8
    assert result.lowered_min_shifts == []


def test_minimum_cut_is_spread_between_employees():
    """4 slots for two minimums of 3: each loses 1, rather than one losing 2."""
    demand = {(1, d): 1 for d in range(4)}

    result = solve(
        _employees(1, 2), SHIFTS, demand, weights=LocationWeights(**QUIET),
        settings={1: _minimum(1, 3), 2: _minimum(2, 3)},
    )

    assert _lowered(result) == [(1, 3, 2), (2, 3, 2)]


def test_minimum_cut_spread_beats_the_penalties():
    """Employee 2 is the costly choice (secondary role), yet the cut is still split 1 and 1."""
    demand = {(1, d): 1 for d in range(4)}
    weights = LocationWeights(**{**QUIET, "secondary_position": 100})

    result = solve(
        _employees(1, 2), SHIFTS, demand, weights=weights,
        settings={1: _minimum(1, 3), 2: _minimum(2, 3)}, primary={1: 1, 2: None},
    )

    assert _lowered(result) == [(1, 3, 2), (2, 3, 2)]


def test_nothing_cut_when_the_week_meets_every_minimum():
    demand = {(1, d): 1 for d in range(7)}

    result = solve(
        _employees(1, 2), SHIFTS, demand, weights=LocationWeights(**QUIET),
        settings={1: _minimum(1, 3), 2: _minimum(2, 3)},
    )

    assert result.status == "OPTIMAL"
    assert result.lowered_min_shifts == []
    assert worked(result, 1) >= 3 and worked(result, 2) >= 3


def test_minimum_never_lowered_to_fill_a_slot():
    """Meeting a minimum comes before filling slots: the employee's 2 shifts stay, a third slot stays empty."""
    demand = {(1, 0): 1, (1, 1): 1, (1, 2): 1}
    settings = {1: _minimum(1, 2, max_shifts=2), 2: _minimum(2, 1, max_shifts=1)}
    # Employee 2 can only take day 0, the one slot employee 1 also needs
    constraints = [constraint(2, d, [1, 2], ConstraintType.CANNOT_WORK) for d in (1, 2)]

    result = solve(
        _employees(1, 2), SHIFTS, demand, weights=LocationWeights(**QUIET),
        settings=settings, constraints=constraints, num_days=3,
    )

    assert result.lowered_min_shifts == []
    assert worked(result, 1) == 2 and worked(result, 2) == 1


def test_minimum_cut_is_the_smallest_possible(monkeypatch):
    """The cut of 3 in the competition case can't be 2."""
    demand = {(1, d): 1 for d in range(5)}
    args = (_employees(1, 2), SHIFTS, demand)
    kwargs = dict(weights=LocationWeights(**QUIET), settings={1: _minimum(1, 4), 2: _minimum(2, 4)})

    assert sum(m.requested - m.applied for m in solve(*args, **kwargs).lowered_min_shifts) == 3
    smaller = _solve_with_total_cut_at_most(monkeypatch, 2, *args, **kwargs)

    assert smaller.status == "FAILED"
    assert smaller.failure_reason == "infeasible"


class _UnprovenSolver(cp_model.CpSolver):
    """Solves for real, but reports that it stopped before proving anything."""

    def solve(self, model, *args, **kwargs):
        super().solve(model, *args, **kwargs)
        return cp_model.FEASIBLE

    @property
    def best_objective_bound(self):
        return 0.0


def _phase_one_unproven(monkeypatch):
    original = ShiftOptimizer._new_solver
    calls = []

    def new_solver(self, time_limit):
        solver = original(self, time_limit)
        if not calls:
            unproven = _UnprovenSolver()
            unproven.parameters.copy_from(solver.parameters)
            solver = unproven
        calls.append(time_limit)
        return solver

    monkeypatch.setattr(ShiftOptimizer, "_new_solver", new_solver)


def test_cut_unproven_when_phase_one_stops_on_the_time_limit(monkeypatch):
    _phase_one_unproven(monkeypatch)
    demand = {(1, d): 1 for d in range(4)}

    result = solve(
        _employees(1, 2), SHIFTS, demand, weights=LocationWeights(**QUIET),
        settings={1: _minimum(1, 3), 2: _minimum(2, 3)},
    )

    assert result.status == "FEASIBLE"
    assert result.lowered_min_shifts != []
    assert result.min_shifts_cut_proven is False


def test_nothing_cut_is_always_proven(monkeypatch):
    _phase_one_unproven(monkeypatch)

    result = solve(
        _employees(1), SHIFTS, {(1, 0): 1}, weights=LocationWeights(**QUIET), settings={1: _minimum(1, 1)}, num_days=1,
    )

    assert result.lowered_min_shifts == []
    assert result.min_shifts_cut_proven is True


def test_phase_two_gets_no_hint_for_a_variable_phase_one_did_not_solve(monkeypatch):
    """
    The bounds of phase 2 can add a constant variable. Phase 1 has no value for it, and asking returns
    garbage: INT64_MIN as a hint makes OR-Tools reject the whole model, which left phase 1's schedule.
    """
    original_solve, original_value = cp_model.CpSolver.solve, cp_model.CpSolver.value
    variable_counts = []

    def solve_and_count(self, model, *args, **kwargs):
        variable_counts.append(len(model.proto.variables))
        return original_solve(self, model, *args, **kwargs)

    def value(self, expression):
        if isinstance(expression, cp_model.IntVar) and expression.index >= len(self.response_proto.solution):
            return -2 ** 63  # What OR-Tools returns now and then, here every time
        return original_value(self, expression)

    monkeypatch.setattr(cp_model.CpSolver, "solve", solve_and_count)
    monkeypatch.setattr(cp_model.CpSolver, "value", value)

    # No weekly minimum and no clashing marks: the relaxation is the constant 0
    result = solve(_employees(1), SHIFTS, {(1, 0): 1, (2, 0): 1}, weights=LocationWeights(**QUIET), num_days=1)

    phase1_count, phase2_count = variable_counts
    assert phase2_count > phase1_count, "phase 2 added no variable, so this test checks nothing"
    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 1
