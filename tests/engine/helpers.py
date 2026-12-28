from typing import Dict, Iterable, Optional, Set, Tuple

from app.core.enums import ConstraintType
from app.core.models import ShiftDefinition
from app.engine.inputs import FreezeInput, LocationRulesInput, WeeklyConstraintInput
from app.engine.solver import ShiftOptimizer, SolveResult

# The role every employee holds unless a test says otherwise
DEFAULT_POSITION = 1

# Weights that make every penalty zero except the ones a test turns on
QUIET = dict(target_shifts=0, rest_gap=0, two_rest_gaps=0,consecutive_nights=0, two_consecutive_nights=0, max_nights=0, max_mornings=0,
             max_evenings=0, min_nights=0, min_mornings=0, min_evenings=0, secondary_position=0, prefer_to=0,
             weekend_fairness=0, other_position=0, position_fairness=0)


def shift(shift_id: int, start: str, end: str) -> ShiftDefinition:
    """A shift definition with hours, which is all the engine reads of it."""
    return ShiftDefinition(id=shift_id, name=f"{start}-{end}", start_time=start, end_time=end)


def constraint(
    employee_id: int, day_idx: int, shift_ids: Iterable[int], type: ConstraintType
) -> WeeklyConstraintInput:
    """An employee's mark on one constraints-board row (its shift_ids) on day_idx."""
    return WeeklyConstraintInput(employee_id, day_idx, tuple(shift_ids), type)


def solve(
    employees,
    shifts,
    demand: Dict[tuple, int],
    *,
    weights=None,
    settings: Optional[dict] = None,
    states: Optional[dict] = None,
    constraints: Optional[list] = None,
    positions: Optional[Dict[int, Set[int]]] = None,
    primary: Optional[Dict[int, Optional[int]]] = None,
    other: Optional[Dict[int, Set[int]]] = None,
    num_days: int = 7,
    max_time_seconds: float = 10.0,
    freeze: Optional[FreezeInput] = None,
    rules: Optional[LocationRulesInput] = None,
    long_cells: Iterable[Tuple[int, int, int]] = (),
) -> SolveResult:
    """
    Runs the full two-phase solve.
    `demand` keys are (shift_id, day_idx, position_id), or (shift_id, day_idx) for DEFAULT_POSITION.
    By default every employee holds DEFAULT_POSITION as their primary role, and no role is ranked other.
    """
    full_demand: Dict[Tuple[int, int, int], int] = {}
    for key, required in demand.items():
        full_demand[key if len(key) == 3 else (*key, DEFAULT_POSITION)] = required
    if positions is None:
        positions = {e.id: {DEFAULT_POSITION} for e in employees}
    if primary is None:
        primary = {e.id: DEFAULT_POSITION for e in employees}

    optimizer = ShiftOptimizer(
        employees, shifts, weights, full_demand, positions, primary,
        weekly_constraints=constraints, num_days=num_days, max_time_seconds=max_time_seconds, num_workers=4,
        freeze=freeze, rules=rules, other_positions=other, long_cells=long_cells,
    )
    return optimizer.solve(settings or {}, states or {})


def worked(result: SolveResult, employee_id: int) -> int:
    """Number of shifts the employee got."""
    return sum(1 for a in result.assignments if a.employee_id == employee_id)
