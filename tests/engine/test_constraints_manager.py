import pytest
from ortools.sat.python import cp_model
from app.core import shift_timing
from app.engine.constraints_manager import ConstraintManager
from app.core.enums import ConstraintType, WorkStreakScope
from app.core.models import Employee, ShiftDefinition, LocationWeights
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.inputs import EngineAssignment, FreezeInput, LocationRulesInput
from app.core.models import EmployeeSettings
from tests.engine.helpers import QUIET, constraint, shift, solve, worked

# ==========================================
#       Fixtures (Mock Data Setup)
# ==========================================
@pytest.fixture
def basic_setup():
    """Provides a minimal environment: 1 Day, 2 Shifts, 2 Employees."""
    # 1. Create Mock Employees
    emp1 = Employee(id=1, notes="Alice", is_active=True)
    emp2 = Employee(id=2, notes="Bob", is_active=True)
    employees = [emp1, emp2]

    # 2. Create Mock Shifts (Morning and Evening); the engine reads them by their hours
    shift_morning = ShiftDefinition(id=1, name="Morning", start_time="07:00", end_time="15:00")
    shift_evening = ShiftDefinition(id=2, name="Evening", start_time="15:00", end_time="23:00")
    shifts = [shift_morning, shift_evening]

    # 3. Create Mock Demands for Day 0, keyed (shift_id, day_idx) in the default role
    demands = {(1, 0): 1, (2, 0): 1}

    # 4. Create Default Weights
    weights = LocationWeights(location_id=1)

    return employees, shifts, demands, weights


# ================================================================
#                    Test Cases
# ================================================================


# ============================================
# ======       HARD CONSTRAINS       =========
# ============================================
def test_daily_limit_enforcement(basic_setup):
    """
    Test 1.2: Ensure an employee cannot work more than one shift per day.
    If forced to work two shifts via MUST_WORK, the model should become INFEASIBLE.
    """
    employees, shifts, demands, weights = basic_setup

    model = cp_model.CpModel()
    num_days = 1

    # Simulate variable creation
    shift_vars = {}
    for emp in employees:
        for d in range(num_days):
            for s_def in shifts:
                shift_vars[(emp.id, d, s_def.id)] = model.NewBoolVar(f'shift_e{emp.id}_d{d}_s{s_def.id}')

    # Create constraints that force Employee 1 to work BOTH Morning (1) and Evening (2) shifts
    conflicting_constraints = [
        constraint(1, 0, [1], ConstraintType.MUST_WORK),
        constraint(1, 0, [2], ConstraintType.MUST_WORK)
    ]

    manager = ConstraintManager(
        model=model,
        shift_vars=shift_vars,
        employees=employees,
        shifts=shifts,
        weights=weights,
        num_days=num_days
    )

    manager._add_hard_constraints(
        employee_settings={},
        employee_states={},
        weekly_constraints=conflicting_constraints
    )

    solver = cp_model.CpSolver()
    status = solver.Solve(model)

    # Assertion: The solver must fail to find a solution because the daily limit hard constraint is violated
    assert status == cp_model.INFEASIBLE, "Solver should return INFEASIBLE when daily limit is violated."


def test_weekly_limits_enforcement(basic_setup):
    """
    Test 1.3: Ensure min_shifts_per_week and max_shifts_per_week are strictly enforced.
    We set a 5-day period requiring 1 worker per day (5 shifts total).
    Employee 1 is restricted to exactly 2 shifts. Employee 2 takes the rest.
    """
    employees, original_shifts, _, weights = basic_setup
    num_days = 5

    # Use only one shift (Morning) to simplify the math
    shifts = [original_shifts[0]]

    # 1 worker required for every day
    demand = {(shifts[0].id, d): 1 for d in range(num_days)}

    # Define Employee Settings (Employee 1 must work exactly 2 shifts)
    employee_settings = {
        1: EmployeeSettings(employee_id=1, min_shifts_per_week=2, max_shifts_per_week=2),
        2: EmployeeSettings(employee_id=2, min_shifts_per_week=0, max_shifts_per_week=5)
    }

    result = solve(employees, shifts, demand, weights=weights, settings=employee_settings, num_days=num_days)

    assert result.status in ("OPTIMAL", "FEASIBLE"), "Solver should find a valid schedule."
    assert result.unfilled == []

    # Assertions to verify the limits were enforced
    assert worked(result, 1) == 2, f"Employee 1 should have exactly 2 shifts, but got {worked(result, 1)}."
    assert worked(result, 2) == 3, f"Employee 2 should have exactly 3 shifts, but got {worked(result, 2)}."


def test_specific_constraints_enforcement(basic_setup):
    """
    Test 1.4: Ensure MUST_WORK and CANNOT_WORK constraints are strictly followed.
    Employee 1 MUST work Morning (Shift 1).
    Employee 2 CANNOT work Morning (Shift 1).
    """
    employees, shifts, demands, weights = basic_setup

    model = cp_model.CpModel()
    num_days = 1

    # Simulate variable creation
    shift_vars = {}
    for emp in employees:
        for d in range(num_days):
            for s_def in shifts:
                shift_vars[(emp.id, d, s_def.id)] = model.NewBoolVar(f'shift_e{emp.id}_d{d}_s{s_def.id}')

    # Define specific constraints
    weekly_constraints = [
        constraint(1, 0, [1], ConstraintType.MUST_WORK),
        constraint(2, 0, [1], ConstraintType.CANNOT_WORK)
    ]

    manager = ConstraintManager(
        model=model,
        shift_vars=shift_vars,
        employees=employees,
        shifts=shifts,
        weights=weights,
        num_days=num_days
    )

    manager._add_hard_constraints(
        employee_settings={},
        employee_states={},
        weekly_constraints=weekly_constraints
    )

    solver = cp_model.CpSolver()
    status = solver.Solve(model)

    assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE), "Solver should find a valid schedule."

    # Verify assignments match the specific constraints
    assert solver.Value(shift_vars[(1, 0, 1)]) == 1, "Employee 1 MUST work Morning."
    assert solver.Value(shift_vars[(2, 0, 1)]) == 0, "Employee 2 CANNOT work Morning."

# 2 shift in a row
def test_rest_under_8_hours_is_forbidden(basic_setup):
    """
    Test 1.5: Less than 8 hours between two shifts is a hard rule.
    Employee 1 is forced to work Day 0 Night (23:00-07:00) and Day 1 Morning (07:00): no rest at all.
    The solver must return INFEASIBLE.
    """
    employees, _, _, weights = basic_setup
    shifts = [
        ShiftDefinition(id=1, name="Morning", start_time="07:00", end_time="15:00"),
        ShiftDefinition(id=3, name="Night", start_time="23:00", end_time="07:00"),
    ]

    model = cp_model.CpModel()
    num_days = 2

    # Simulate variable creation
    shift_vars = {}
    for emp in employees:
        for d in range(num_days):
            for s_def in shifts:
                shift_vars[(emp.id, d, s_def.id)] = model.NewBoolVar(f'shift_e{emp.id}_d{d}_s{s_def.id}')

    # Force Employee 1 into a back-to-back situation: Night today, Morning tomorrow
    weekly_constraints = [
        constraint(1, 0, [3], ConstraintType.MUST_WORK),
        constraint(1, 1, [1], ConstraintType.MUST_WORK)
    ]

    manager = ConstraintManager(
        model=model,
        shift_vars=shift_vars,
        employees=employees,
        shifts=shifts,
        weights=weights,
        num_days=num_days
    )

    manager._add_hard_constraints(
        employee_settings={},
        employee_states={},
        weekly_constraints=weekly_constraints
    )

    solver = cp_model.CpSolver()
    status = solver.Solve(model)

    assert status == cp_model.INFEASIBLE, "Solver should return INFEASIBLE when back-to-back constraint is violated."


def test_rest_of_8_to_10_hours_is_penalized(basic_setup):
    """
    Evening (15:00-23:00) then the next Morning (07:00) leaves exactly 8 hours: allowed, but it
    costs the rest_gap weight. Before shifts were read by their hours, a 2-shift site forbade it.
    """
    employees, shifts, _, _ = basic_setup
    weights = LocationWeights(**{**QUIET, "rest_gap": 40})
    constraints = [
        constraint(1, 0, [2], ConstraintType.MUST_WORK),
        constraint(1, 1, [1], ConstraintType.MUST_WORK),
    ]

    result = solve(employees, shifts, {(2, 0): 1, (1, 1): 1}, weights=weights, constraints=constraints, num_days=2)

    assert result.status == "OPTIMAL"
    assert result.penalty == 40

# 7 shifts in a row
def test_max_streak_and_history(basic_setup):
    """
    Test 1.6: Ensure the 7-day maximum streak is respected, including previous week history.
    Employee 1 has a history_streak of 5. This means they can only work 1 more consecutive day.
    If forced to work Day 0 and Day 1, they reach 7 consecutive days, which should trigger INFEASIBLE.
    """
    employees, shifts, _, weights = basic_setup

    model = cp_model.CpModel()
    num_days = 2

    # Simulate variable creation
    shift_vars = {}
    for emp in employees:
        for d in range(num_days):
            for s_def in shifts:
                shift_vars[(emp.id, d, s_def.id)] = model.NewBoolVar(f'shift_e{emp.id}_d{d}_s{s_def.id}')

    # Inject historical state for Employee 1
    employee_states = {
        1: EmployeeHistoricalState(employee_id=1, history_streak=5)
    }

    # Force Employee 1 to work both Day 0 and Day 1
    weekly_constraints = [
        constraint(1, 0, [shifts[0].id], ConstraintType.MUST_WORK),
        constraint(1, 1, [shifts[0].id], ConstraintType.MUST_WORK)
    ]

    manager = ConstraintManager(
        model=model,
        shift_vars=shift_vars,
        employees=employees,
        shifts=shifts,
        weights=weights,
        num_days=num_days
    )

    manager._add_hard_constraints(
        employee_settings={},
        employee_states=employee_states,
        weekly_constraints=weekly_constraints
    )

    solver = cp_model.CpSolver()
    status = solver.Solve(model)

    assert status == cp_model.INFEASIBLE, "Solver should return INFEASIBLE when max streak (including history) is exceeded."


WEEK_ONLY = LocationRulesInput(work_streak_scope=WorkStreakScope.WEEK)
STREAK_SHIFTS = [shift(1, "07:00", "15:00")]


def _one_worker(max_shifts: int = 7):
    employees = [Employee(id=1, is_active=True)]
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=0, max_shifts_per_week=max_shifts)}
    return employees, settings


def _streak_week(rules, history_streak, days):
    employees, settings = _one_worker()
    return solve(
        employees, STREAK_SHIFTS, {(1, d): 1 for d in days}, weights=LocationWeights(**QUIET),
        settings=settings, states={1: EmployeeHistoricalState(employee_id=1, history_streak=history_streak)},
        rules=rules,
    )


def test_rolling_streak_takes_the_first_day_off_after_six_days_last_week():
    result = _streak_week(None, 6, range(6))

    assert result.status == "OPTIMAL"
    assert sorted(a.day_idx for a in result.assignments) == [1, 2, 3, 4, 5]


def test_week_only_streak_ignores_last_week():
    result = _streak_week(WEEK_ONLY, 6, range(6))

    assert result.status == "OPTIMAL"
    assert sorted(a.day_idx for a in result.assignments) == [0, 1, 2, 3, 4, 5]


def test_week_only_streak_still_forbids_seven_days_in_the_week():
    result = _streak_week(WEEK_ONLY, 0, range(7))

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == shift_timing.MAX_WORK_STREAK


def test_week_only_streak_keeps_a_frozen_week_without_a_day_off():
    employees, settings = _one_worker()
    board = tuple(EngineAssignment(employee_id=1, shift_id=1, position_id=1, day_idx=d) for d in range(7))

    result = solve(
        employees, STREAK_SHIFTS, {(1, d): 1 for d in range(7)}, weights=LocationWeights(**QUIET),
        settings=settings, states={1: EmployeeHistoricalState(employee_id=1, history_streak=6)},
        freeze=FreezeInput(board=board, employee_ids=frozenset({1})), rules=WEEK_ONLY,
    )

    assert result.status == "OPTIMAL"
    assert set(result.assignments) == set(board)


# --- Weekends in a row (limit_weekend_streak) ---
WEEKEND_RULE = LocationRulesInput(limit_weekend_streak=True)
# Day 0 is a Sunday: Friday is day 5, Saturday day 6
FRI, SAT = 5, 6
W_MORNING, W_EVENING, W_NIGHT = 1, 2, 3
WEEKEND_SHIFTS = [shift(W_MORNING, "07:00", "15:00"), shift(W_EVENING, "15:00", "23:00"), shift(W_NIGHT, "23:00", "07:00")]
# Friday evening and Saturday morning: weekend shifts 8 hours apart
WEEKEND_DEMAND = {(W_EVENING, FRI): 1, (W_MORNING, SAT): 1}


def _weekend_week(rules, weekend_streak, demand=WEEKEND_DEMAND, min_shifts=0, **kwargs):
    employees = [Employee(id=1, is_active=True)]
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=min_shifts, max_shifts_per_week=7)}
    return solve(
        employees, WEEKEND_SHIFTS, demand, weights=LocationWeights(**QUIET), settings=settings,
        states={1: EmployeeHistoricalState(employee_id=1, weekend_streak=weekend_streak)}, rules=rules, **kwargs,
    )


def _cells(result):
    return {(a.day_idx, a.shift_id) for a in result.assignments}


def test_weekend_rule_keeps_the_fourth_weekend_off():
    result = _weekend_week(WEEKEND_RULE, 3)

    assert result.status == "OPTIMAL"
    assert result.assignments == []


def test_weekend_rule_leaves_friday_morning_and_saturday_night():
    demand = {(s.id, d): 1 for s in WEEKEND_SHIFTS for d in (FRI, SAT)}

    result = _weekend_week(WEEKEND_RULE, 3, demand=demand)

    assert result.status == "OPTIMAL"
    assert _cells(result) == {(FRI, W_MORNING), (SAT, W_NIGHT)}


@pytest.mark.parametrize("rules, weekend_streak", [(None, 3), (LocationRulesInput(), 3), (WEEKEND_RULE, 2)])
def test_weekend_allowed_with_the_rule_off_or_a_shorter_streak(rules, weekend_streak):
    result = _weekend_week(rules, weekend_streak)

    assert result.status == "OPTIMAL"
    assert _cells(result) == {(FRI, W_EVENING), (SAT, W_MORNING)}


def test_weekend_rule_keeps_a_frozen_weekend_card():
    card = EngineAssignment(employee_id=1, shift_id=W_EVENING, position_id=1, day_idx=FRI)

    result = _weekend_week(
        WEEKEND_RULE, 3, freeze=FreezeInput(board=(card,), single_cards=frozenset({(1, FRI, W_EVENING)})),
    )

    assert result.status == "OPTIMAL"
    assert card in result.assignments


def test_weekend_must_work_wins_over_the_rule():
    result = _weekend_week(
        WEEKEND_RULE, 3, constraints=[constraint(1, SAT, [W_MORNING], ConstraintType.MUST_WORK)],
    )

    assert result.status == "OPTIMAL"
    assert (SAT, W_MORNING) in _cells(result)


def test_must_work_with_a_weekday_shift_left_is_kept_off_the_weekend():
    """A Friday mark that Friday morning can meet doesn't lift the rule."""
    demand = {(W_MORNING, FRI): 1, (W_EVENING, FRI): 1}

    result = _weekend_week(
        WEEKEND_RULE, 3, demand=demand,
        constraints=[constraint(1, FRI, [W_MORNING, W_EVENING], ConstraintType.MUST_WORK)],
    )

    assert result.status == "OPTIMAL"
    assert _cells(result) == {(FRI, W_MORNING)}


def test_weekend_rule_lowers_a_minimum_that_needed_the_weekend():
    demand = {**WEEKEND_DEMAND, (W_MORNING, 0): 1}

    result = _weekend_week(WEEKEND_RULE, 3, demand=demand, min_shifts=3)

    assert result.status == "OPTIMAL"
    assert _cells(result) == {(0, W_MORNING)}
    assert [(m.requested, m.applied) for m in result.lowered_min_shifts] == [(3, 1)]


# ============================================
# ======       SOFT CONSTRAINS       =========
# ============================================
# target shift
def test_target_shifts_penalty(basic_setup):
    """
    Test 2.1: Ensure that the penalty increases when an employee
    deviates from their target shift count.
    """
    employees, original_shifts, _, _ = basic_setup
    num_days = 5

    # Use only morning shift to isolate tests from night/evening penalties
    shifts = [original_shifts[0]]
    demand = {(shifts[0].id, d): 1 for d in range(num_days)}

    # Setup weights: only Target Shifts penalty matters for this test
    weights = LocationWeights(location_id=1, target_shifts=40)

    # Force Employee 1 to take all 5 shifts
    weekly_constraints = [
        constraint(1, d, [shifts[0].id], ConstraintType.MUST_WORK) for d in range(num_days)
    ]

    # Target for both is explicitly set to 3
    # Employee 1 will work 5 shifts -> delta is 2 -> penalty: 2 * 40 = 80
    # Employee 2 will work 0 shifts -> delta is 3 -> penalty: 3 * 40 = 120
    # Total expected penalty: 200
    employee_settings = {
        1: EmployeeSettings(employee_id=1, min_shifts_per_week=0, max_shifts_per_week=6, target_shifts=3),
        2: EmployeeSettings(employee_id=2, min_shifts_per_week=0, max_shifts_per_week=6, target_shifts=3)
    }

    result = solve(
        employees, shifts, demand, weights=weights, settings=employee_settings,
        constraints=weekly_constraints, num_days=num_days,
    )

    assert result.status == "OPTIMAL", "Solver should find an optimal solution."
    assert result.penalty == 200, f"Expected penalty of 200, but got {result.penalty}"

# max/min prefer penalise
def test_shift_type_quotas_penalty(basic_setup):
    """
    Test 2.2: Ensure that exceeding specific shift type quotas (e.g., max_nights)
    applies the correct penalty.
    """
    employees, _, _, _ = basic_setup
    num_days = 3

    # Create 3 shifts; the 23:00 one is the Night shift
    shifts = [
        ShiftDefinition(id=1, name="Morning", start_time="07:00", end_time="15:00"),
        ShiftDefinition(id=2, name="Evening", start_time="15:00", end_time="23:00"),
        ShiftDefinition(id=3, name="Night", start_time="23:00", end_time="07:00")
    ]

    # Demand: 1 worker for the Night shift (id=3) for all 3 days
    demand = {(3, d): 1 for d in range(num_days)}

    # Set weights: Isolate the MAX_NIGHTS penalty by setting others to 0
    weights = LocationWeights(
        location_id=1,
        max_nights=50,
        target_shifts=0,
        consecutive_nights=0,
        two_consecutive_nights=0,
    )

    # Force Employee 1 to take all 3 Night shifts
    weekly_constraints = [
        constraint(1, d, [3], ConstraintType.MUST_WORK) for d in range(num_days)
    ]

    # Employee 1 max_nights = 1. They work 3. Excess = 2. Penalty = 2 * 50 = 100.
    employee_settings = {
        1: EmployeeSettings(employee_id=1, min_shifts_per_week=0, max_shifts_per_week=5, max_nights=1),
        2: EmployeeSettings(employee_id=2, min_shifts_per_week=0, max_shifts_per_week=5, max_nights=5)
    }

    result = solve(
        employees, shifts, demand, weights=weights, settings=employee_settings,
        constraints=weekly_constraints, num_days=num_days,
    )

    assert result.status == "OPTIMAL", "Solver should find an optimal solution."
    assert result.penalty == 100, f"Expected penalty of 100, but got {result.penalty}"


# 3 nights in a row
def test_consecutive_nights_penalty(basic_setup):
    """
    Test 2.3: Ensure that working 3 consecutive nights applies a penalty.
    Tests both intra-week sequences and carry-over from the previous week.
    """
    employees, _, _, _ = basic_setup
    num_days = 3

    # Create 3 shifts; the 23:00 one is the Night shift
    shifts = [
        ShiftDefinition(id=1, name="Morning", start_time="07:00", end_time="15:00"),
        ShiftDefinition(id=2, name="Evening", start_time="15:00", end_time="23:00"),
        ShiftDefinition(id=3, name="Night", start_time="23:00", end_time="07:00")
    ]

    # Isolate CONSECUTIVE_NIGHTS penalty
    weights = LocationWeights(
        location_id=1,
        consecutive_nights=100,
        two_consecutive_nights=0,
        target_shifts=0,
        max_nights=0,
        min_nights=0,
        rest_gap=0
    )

    # Employee 1: Works Day 0, Day 1, Day 2 Night (Intra-week penalty)
    # Employee 2: Works Day 0 Night (Carry-over penalty based on history)
    weekly_constraints = [
        constraint(1, 0, [3], ConstraintType.MUST_WORK),
        constraint(1, 1, [3], ConstraintType.MUST_WORK),
        constraint(1, 2, [3], ConstraintType.MUST_WORK),

        constraint(2, 0, [3], ConstraintType.MUST_WORK)
    ]

    # Setup History State for Employee 2: worked last Friday and Saturday nights
    employee_states = {
        2: EmployeeHistoricalState(employee_id=2, trailing_nights=2)
    }

    # Exact demands to match our MUST_WORK constraints
    demand = {
        (3, 0): 2,  # Emp 1 + Emp 2
        (3, 1): 1,  # Emp 1
        (3, 2): 1,  # Emp 1
    }

    # Empty employee_settings because we disabled Target and Quota penalties
    result = solve(
        employees, shifts, demand, weights=weights, states=employee_states,
        constraints=weekly_constraints, num_days=num_days,
    )

    assert result.status == "OPTIMAL", "Solver should find an optimal solution."
    # 100 from Emp1 + 100 from Emp2
    assert result.penalty == 200, f"Expected penalty of 200, but got {result.penalty}"

# rest gap 8-8 (include weekend before in calculate)
def test_weekend_rest_gap_penalty(basic_setup):
    """
    Test 2.4: Ensure that working Sunday morning/evening 8 hours after the end of a
    Saturday evening/night shift applies the REST_GAP penalty based on historical state.
    """
    employees, _, _, _ = basic_setup
    num_days = 1

    # Create Morning (id=1) and Evening (id=2) shifts
    shifts = [
        ShiftDefinition(id=1, name="Morning", start_time="07:00", end_time="15:00"),
        ShiftDefinition(id=2, name="Evening", start_time="15:00", end_time="23:00")
    ]

    # Isolate REST_GAP penalty, set all others to 0
    weights = LocationWeights(
        location_id=1,
        rest_gap=40,
        target_shifts=0,
        consecutive_nights=0,
        max_nights=0,
        max_mornings=0,
        max_evenings=0
    )

    # Employee 1 worked Saturday evening (ended 23:00, 60 minutes before Sunday),
    # Employee 2 worked Saturday night (ended Sunday 07:00)
    employee_states = {
        1: EmployeeHistoricalState(employee_id=1, last_shift_end=-60),
        2: EmployeeHistoricalState(employee_id=2, last_shift_end=7 * 60)
    }

    # Force assignments for Sunday (Day 0)
    weekly_constraints = [
        constraint(1, 0, [1], ConstraintType.MUST_WORK),  # Sunday Morning
        constraint(2, 0, [2], ConstraintType.MUST_WORK)  # Sunday Evening
    ]

    # Exact demands to match the forced assignments
    demand = {(1, 0): 1, (2, 0): 1}

    result = solve(
        employees, shifts, demand, weights=weights, states=employee_states,
        constraints=weekly_constraints, num_days=num_days,
    )

    assert result.status == "OPTIMAL", "Solver should find an optimal solution."
    # 40 (Emp 1) + 40 (Emp 2) = 80
    assert result.penalty == 80, f"Expected penalty of 80, but got {result.penalty}"

# edge case
def test_missing_data_fallbacks(basic_setup):
    """
    Test 3.2: Ensure the manager doesn't crash when settings or states are missing.
    It should use safe defaults for missing employees.
    """
    employees, shifts, demands, weights = basic_setup
    model = cp_model.CpModel()
    num_days = 2

    shift_vars = {}
    for emp in employees:
        for d in range(num_days):
            for s_def in shifts:
                shift_vars[(emp.id, d, s_def.id)] = model.NewBoolVar(f'shift_e{emp.id}_d{d}_s{s_def.id}')

    # CRITICAL: We only provide settings for Employee 1.
    # Employee 2 is completely missing from the settings dictionary.
    partial_settings = {
        1: EmployeeSettings(employee_id=1, min_shifts_per_week=1, max_shifts_per_week=2, target_shifts=None)
    }

    # We provide NO history state at all
    empty_states = {}

    manager = ConstraintManager(model, shift_vars, employees, shifts, weights, num_days=num_days)

    # This should NOT raise a KeyError
    try:
        manager._add_hard_constraints(partial_settings, empty_states, [])
        objective_terms = manager._get_objective_terms(partial_settings, empty_states)
        model.Minimize(sum(objective_terms))
    except KeyError as e:
        pytest.fail(f"ConstraintManager crashed with KeyError on missing data: {e}")
    except Exception as e:
        pytest.fail(f"ConstraintManager crashed with unexpected error: {e}")

    solver = cp_model.CpSolver()
    status = solver.Solve(model)

    assert status in [cp_model.OPTIMAL, cp_model.FEASIBLE], "Solver should still find a solution with missing data."

 # edge case - when no employees or shift defined
def test_empty_inputs_gracefully(basic_setup):
    """
    Test 3.3: Ensure the manager handles empty lists of employees or shifts
    without raising exceptions.
    """
    # We create our own empty shifts to avoid the default demand of 1
    model = cp_model.CpModel()
    num_days = 5

    # Scenario: Zero employees, and Shifts that don't require anyone
    empty_employees = []

    empty_requirement_shifts = [
        ShiftDefinition(id=1, name="Empty Morning", start_time="07:00", end_time="15:00"),
        ShiftDefinition(id=2, name="Empty Evening", start_time="15:00", end_time="23:00")
    ]

    shift_vars = {}  # No variables possible with 0 employees
    weights = LocationWeights(location_id=1)  # Default weights

    manager = ConstraintManager(model, shift_vars, empty_employees, empty_requirement_shifts, weights,
                                num_days=num_days)

    try:
        # Check if the logic crashes
        manager._add_hard_constraints({}, {}, [])
        objective_terms = manager._get_objective_terms({}, {})

        assert isinstance(objective_terms, list)
        assert len(objective_terms) == 0

    except Exception as e:
        pytest.fail(f"ConstraintManager crashed on empty inputs: {e}")

    # Now the solver should find an OPTIMAL solution (0 employees for 0 demand is possible!)
    solver = cp_model.CpSolver()
    status = solver.Solve(model)
    assert status == cp_model.OPTIMAL, f"Expected OPTIMAL (4), but got {status}. Check if demand is truly 0."

def test_sunday_morning_after_saturday_night_history(basic_setup):
    """
    Test 1.7: Ensure Sunday morning shift is blocked if the employee worked Saturday night last week.
    If forced via MUST_WORK, the model should become INFEASIBLE.
    """
    employees, shifts, demands, weights = basic_setup
    model = cp_model.CpModel()
    num_days = 1  # Testing only Sunday (Day 0)

    # Simulate variable creation
    shift_vars = {}
    for emp in employees:
        for d in range(num_days):
            for s_def in shifts:
                shift_vars[(emp.id, d, s_def.id)] = model.NewBoolVar(f'shift_e{emp.id}_d{d}_s{s_def.id}')

    # 1. Historical state: Employee 1 worked Saturday night last week, which ended Sunday 07:00
    # Using the actual EmployeeHistoricalState dataclass
    employee_states = {
        1: EmployeeHistoricalState(employee_id=1, last_shift_end=7 * 60)
    }

    # 2. Conflicting Constraint: Force Employee 1 to work Sunday Morning (Day 0, Shift ID 1)
    # This directly contradicts the new hard constraint
    conflicting_constraints = [
        constraint(1, 0, [shifts[0].id], ConstraintType.MUST_WORK)
    ]

    manager = ConstraintManager(
        model=model,
        shift_vars=shift_vars,
        employees=employees,
        shifts=shifts,
        weights=weights,
        num_days=num_days
    )

    # 3. Apply hard constraints
    manager._add_hard_constraints(
        employee_settings={},
        employee_states=employee_states,
        weekly_constraints=conflicting_constraints
    )

    solver = cp_model.CpSolver()
    status = solver.Solve(model)

    # Assertion: The solver must fail because Sunday morning is now strictly forbidden for this employee
    assert status == cp_model.INFEASIBLE, "Solver should return INFEASIBLE when Sunday morning is forced after Saturday night history."


# ============================================
# ======   SHIFTS READ BY THEIR HOURS   ======
# ============================================
# A site with two morning shifts, 06:00 and 07:00
M6, M7, EVENING, NIGHT = 1, 2, 3, 4
FOUR_SHIFTS = [shift(M6, "06:00", "14:00"), shift(M7, "07:00", "15:00"), shift(EVENING, "15:00", "23:00"), shift(NIGHT, "23:00", "07:00")]


def _one_employee():
    return [Employee(id=1, is_active=True)]


def _must_work(*day_shifts):
    return [constraint(1, d, [s], ConstraintType.MUST_WORK) for d, s in day_shifts]


def test_four_shift_site_rest_rules():
    """Evening, then the next 06:00 morning, leaves 7 hours (forbidden); the 07:00 morning 8 hours (penalized)."""
    weights = LocationWeights(**{**QUIET, "rest_gap": 40})

    def evening_then(morning):
        return solve(_one_employee(), FOUR_SHIFTS, {(EVENING, 0): 1, (morning, 1): 1}, weights=weights, num_days=2)

    too_short = evening_then(M6)
    short = evening_then(M7)

    assert too_short.status == "OPTIMAL" and worked(too_short, 1) == 1
    assert sum(u.missing for u in too_short.unfilled) == 1
    assert short.status == "OPTIMAL" and worked(short, 1) == 2 and short.penalty == 40


def test_category_limits_count_every_shift_of_the_category():
    """Both morning shifts are mornings: one of each makes 2, one over max_mornings=1."""
    weights = LocationWeights(**{**QUIET, "max_mornings": 50})
    settings = {1: EmployeeSettings(employee_id=1, min_shifts_per_week=0, max_shifts_per_week=6, max_mornings=1)}

    result = solve(
        _one_employee(), FOUR_SHIFTS, {(M6, 0): 1, (M7, 1): 1}, weights=weights, settings=settings,
        constraints=_must_work((0, M6), (1, M7)), num_days=2,
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == 50


def test_three_nights_over_two_night_shifts():
    """Any night-category shift counts toward 3 nights in a row, here 21:00 and 23:00 nights mixed."""
    early, late = 1, 2
    shifts = [shift(early, "21:00", "05:00"), shift(late, "23:00", "07:00")]
    weights = LocationWeights(**{**QUIET, "consecutive_nights": 100})
    plan = [(0, early), (1, late), (2, early)]

    result = solve(
        _one_employee(), shifts, {(s, d): 1 for d, s in plan}, weights=weights,
        constraints=_must_work(*plan), num_days=3,
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == 100


def test_night_then_evening_is_penalized_within_the_week():
    """Night (ends 07:00), then the next Evening (15:00): 8 hours of rest, penalized like evening then morning."""
    shifts = [shift(1, "07:00", "15:00"), shift(2, "15:00", "23:00"), shift(3, "23:00", "07:00")]
    weights = LocationWeights(**{**QUIET, "rest_gap": 40})

    result = solve(
        _one_employee(), shifts, {(3, 0): 1, (2, 1): 1}, weights=weights,
        constraints=_must_work((0, 3), (1, 2)), num_days=2,
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == 40


def test_after_midnight_shift_is_the_night_after_its_day():
    """
    The work day runs 04:00 to 04:00, so the 00:00-08:00 shift in day 0's column starts at the end
    of day 0, and day 1's 08:00 morning follows it with no rest at all.
    """
    shifts = [shift(1, "08:00", "16:00"), shift(2, "16:00", "00:00"), shift(3, "00:00", "08:00")]

    result = solve(_one_employee(), shifts, {(3, 0): 1, (1, 1): 1}, num_days=2)

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 1 and sum(u.missing for u in result.unfilled) == 1


def test_night_carryover_counts_both_windows():
    """
    After last Friday and Saturday nights, Sunday and Monday nights make two runs of 3,
    (Fri, Sat, Sun) and (Sat, Sun, Mon), like a 4-night run inside the week.
    """
    shifts = [shift(1, "23:00", "07:00")]
    weights = LocationWeights(**{**QUIET, "consecutive_nights": 100})
    states = {1: EmployeeHistoricalState(employee_id=1, trailing_nights=2)}

    result = solve(
        _one_employee(), shifts, {(1, 0): 1, (1, 1): 1}, weights=weights, states=states,
        constraints=_must_work((0, 1), (1, 1)), num_days=2,
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == 200


# 2 nights in a row
NIGHT_ONLY = [shift(1, "23:00", "07:00")]


def _forced_nights(days, num_days, weights, states=None):
    """Solve with employee 1 forced onto the 23:00 night on each of `days`."""
    plan = [(d, 1) for d in days]
    return solve(
        _one_employee(), NIGHT_ONLY, {(1, d): 1 for d in days}, weights=weights, states=states,
        constraints=_must_work(*plan), num_days=num_days,
    )


def test_two_nights_in_a_row_are_penalized():
    result = _forced_nights([0, 1], 2, LocationWeights(**{**QUIET, "two_consecutive_nights": 30}))

    assert result.status == "OPTIMAL"
    assert result.penalty == 30


def test_nights_with_a_day_between_are_not_a_pair():
    result = _forced_nights([0, 2], 3, LocationWeights(**{**QUIET, "two_consecutive_nights": 30}))

    assert result.status == "OPTIMAL"
    assert result.penalty == 0


def test_two_nights_over_two_night_shifts():
    """Any night-category shift counts toward a pair, here a 21:00 night then a 23:00 night."""
    early, late = 1, 2
    shifts = [shift(early, "21:00", "05:00"), shift(late, "23:00", "07:00")]
    plan = [(0, early), (1, late)]

    result = solve(
        _one_employee(), shifts, {(s, d): 1 for d, s in plan},
        weights=LocationWeights(**{**QUIET, "two_consecutive_nights": 30}),
        constraints=_must_work(*plan), num_days=2,
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == 30


def test_three_nights_stack_two_pairs_and_a_run_of_three():
    weights = LocationWeights(**{**QUIET, "two_consecutive_nights": 30, "consecutive_nights": 100})

    result = _forced_nights([0, 1, 2], 3, weights)

    assert result.status == "OPTIMAL"
    assert result.penalty == 2 * 30 + 100


def test_two_nights_carryover_from_last_week():
    """Last Saturday night, then Sunday night: a pair across the week boundary."""
    states = {1: EmployeeHistoricalState(employee_id=1, trailing_nights=1)}

    result = _forced_nights([0], 1, LocationWeights(**{**QUIET, "two_consecutive_nights": 30}), states)

    assert result.status == "OPTIMAL"
    assert result.penalty == 30


def test_two_nights_weight_zero_adds_nothing():
    states = {1: EmployeeHistoricalState(employee_id=1, trailing_nights=1)}

    result = _forced_nights([0, 1, 2], 3, LocationWeights(**QUIET), states)

    assert result.status == "OPTIMAL"
    assert result.penalty == 0


def test_two_nights_penalty_spreads_nights_out():
    """A night a day for 3 days, but the employee works at most 2: the solver keeps a day between them."""
    weights = LocationWeights(**{**QUIET, "two_consecutive_nights": 30})

    result = solve(
        _one_employee(), NIGHT_ONLY, {(1, d): 1 for d in range(3)}, weights=weights,
        settings={1: EmployeeSettings(employee_id=1, min_shifts_per_week=0, max_shifts_per_week=2)},
        num_days=3,
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == 0
    assert {a.day_idx for a in result.assignments} == {0, 2}


# Short rests in a row
N, E, M = 1, 2, 3
THREE_SHIFTS = [shift(N, "23:00", "07:00"), shift(E, "15:00", "23:00"), shift(M, "07:00", "15:00")]


def _forced(shifts, plan, weights, states=None):
    """Solve with employee 1 forced onto each (day, shift) of `plan`, over as many days as it spans."""
    return solve(
        _one_employee(), shifts, {(s, d): 1 for d, s in plan}, weights=weights, states=states,
        constraints=_must_work(*plan), num_days=max(d for d, _ in plan) + 1,
    )


def test_night_evening_morning_is_two_short_rests_in_a_row():
    """Night (ends 07:00), evening at 15:00, morning at 07:00: each short rest, plus the pair."""
    weights = LocationWeights(**{**QUIET, "rest_gap": 10, "two_rest_gaps": 30})

    result = _forced(THREE_SHIFTS, [(0, N), (1, E), (2, M)], weights)

    assert result.status == "OPTIMAL"
    assert result.penalty == 2 * 10 + 30


def test_one_short_rest_is_not_a_pair():
    weights = LocationWeights(**{**QUIET, "rest_gap": 10, "two_rest_gaps": 30})

    result = _forced(THREE_SHIFTS, [(0, E), (1, M)], weights)

    assert result.status == "OPTIMAL"
    assert result.penalty == 10


def test_short_rests_with_a_day_off_between_are_not_a_pair():
    weights = LocationWeights(**{**QUIET, "rest_gap": 10, "two_rest_gaps": 30})

    result = _forced(THREE_SHIFTS, [(0, N), (1, E), (3, E), (4, M)], weights)

    assert result.status == "OPTIMAL"
    assert result.penalty == 2 * 10


def test_short_rests_in_a_row_continue_from_last_weeks_shift():
    """Last Saturday night ended Sunday 07:00, then Sunday evening and Monday morning."""
    weights = LocationWeights(**{**QUIET, "two_rest_gaps": 30})
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=7 * 60)}

    result = _forced(THREE_SHIFTS, [(0, E), (1, M)], weights, states)

    assert result.status == "OPTIMAL"
    assert result.penalty == 30


def test_short_rests_in_a_row_continue_from_last_weeks_trailing_rests():
    """Last week ended night then evening (1 short rest); Sunday morning after the evening makes the pair."""
    weights = LocationWeights(**{**QUIET, "two_rest_gaps": 30})
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=-60, trailing_short_rests=1)}

    result = _forced(THREE_SHIFTS, [(0, M)], weights, states)

    assert result.status == "OPTIMAL"
    assert result.penalty == 30


def test_short_rests_in_a_row_weight_zero_adds_nothing():
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=7 * 60, trailing_short_rests=1)}

    result = _forced(THREE_SHIFTS, [(0, E), (1, M)], LocationWeights(**QUIET), states)

    assert result.status == "OPTIMAL"
    assert result.penalty == 0


def test_short_rests_in_a_row_penalty_changes_the_schedule():
    """
    Night Sunday and morning Tuesday are fixed; Monday evening (between them) can go to either
    employee, and only employee 1 would make it a pair.
    """
    weights = LocationWeights(**{**QUIET, "two_rest_gaps": 30})

    result = solve(
        [Employee(id=1, is_active=True), Employee(id=2, is_active=True)], THREE_SHIFTS,
        {(N, 0): 1, (E, 1): 1, (M, 2): 1}, weights=weights,
        constraints=[
            constraint(1, 0, [N], ConstraintType.MUST_WORK), constraint(1, 2, [M], ConstraintType.MUST_WORK),
        ],
        num_days=3,
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == 0
    assert [a.employee_id for a in result.assignments if a.day_idx == 1] == [2]


def test_history_rest_runs_from_the_end_of_last_weeks_shift():
    """
    Last Saturday's evening shift ended at 23:00: Sunday's 06:00 morning comes 7 hours later
    (forbidden), the 07:00 morning 8 hours later (penalized).
    """
    weights = LocationWeights(**{**QUIET, "rest_gap": 40})
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=-60)}

    def sunday(morning):
        return solve(_one_employee(), FOUR_SHIFTS, {(morning, 0): 1}, weights=weights, states=states, num_days=1)

    too_short = sunday(M6)
    short = sunday(M7)

    assert too_short.status == "OPTIMAL" and too_short.assignments == []
    assert short.status == "OPTIMAL" and worked(short, 1) == 1 and short.penalty == 40


def test_a_streak_of_seven_last_week_keeps_the_first_day_off():
    """Last week already broke the streak (a frozen or hand-edited week): the run isn't made longer."""
    states = {1: EmployeeHistoricalState(employee_id=1, history_streak=7)}

    result = solve(
        _one_employee(), [shift(1, "07:00", "15:00")], {(1, d): 1 for d in range(3)},
        weights=LocationWeights(**QUIET), states=states, num_days=3,
    )

    assert result.status == "OPTIMAL"
    assert {a.day_idx for a in result.assignments} == {1, 2}
