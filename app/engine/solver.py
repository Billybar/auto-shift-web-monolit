import logging
import time
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Sequence, Set, Tuple

from ortools.sat.python import cp_model

from app.core import shift_timing
from app.core.enums import ConstraintType
from app.engine.constraints_manager import ConstraintManager, weekend_must_work, weekend_streak_reached, weekly_target
from app.engine.coverage import CoverageModel, EngineShortage
from app.engine.inputs import EngineAssignment, FreezeInput, LocationRulesInput, WeeklyConstraintInput
from app.engine.weights import resolve_weights

logger = logging.getLogger(__name__)


def is_eligible(
    demand: Dict[Tuple[int, int, int], int],
    employee_positions: Dict[int, Set[int]],
    employee_id: int,
    day_idx: int,
    shift_id: int,
) -> bool:
    """True when the employee holds a role this shift needs on this day."""
    return any(demand.get((shift_id, day_idx, p), 0) > 0 for p in employee_positions.get(employee_id, ()))


def workable_days(
    demand: Dict[Tuple[int, int, int], int],
    employee_positions: Dict[int, Set[int]],
    employee_id: int,
    shift_ids: List[int],
    blocked: Set[Tuple[int, int, int]],
    num_days: int,
) -> int:
    """
    The days with a shift that needs one of the employee's roles and isn't blocked for them
    ((employee_id, day_idx, shift_id) in `blocked`): the most shifts they can work this week.
    """
    return sum(
        1 for d in range(num_days)
        if any(
            is_eligible(demand, employee_positions, employee_id, d, s) and (employee_id, d, s) not in blocked
            for s in shift_ids
        )
    )


@dataclass(frozen=True)
class IgnoredMustWork:
    """A MUST_WORK request the schedule doesn't keep. shift_id is one of the request's shifts."""
    employee_id: int
    shift_id: int
    day_idx: int


@dataclass(frozen=True)
class LoweredMinShifts:
    """
    An employee's weekly minimum, lowered to the number of days they can actually work, or with a
    freeze to the shifts they could get around the frozen parts.
    """
    employee_id: int
    requested: int
    applied: int


@dataclass
class SolveResult:
    # 'OPTIMAL' | 'FEASIBLE' | 'FAILED'
    status: str
    assignments: List[EngineAssignment] = field(default_factory=list)
    unfilled: List[EngineShortage] = field(default_factory=list)
    # Total penalty of the returned schedule (lower is better); None when FAILED
    penalty: Optional[int] = None
    # Why FAILED: 'infeasible' (the hard rules contradict each other) or 'time_limit'
    failure_reason: Optional[str] = None
    skipped_employee_ids: List[int] = field(default_factory=list)
    # Dropped because the employee holds no role any of the request's shifts needs that day
    ignored_must_work: List[IgnoredMustWork] = field(default_factory=list)
    # Only with a freeze: requests that couldn't be kept around the frozen parts
    frozen_must_work: List[IgnoredMustWork] = field(default_factory=list)
    lowered_min_shifts: List[LoweredMinShifts] = field(default_factory=list)


class ShiftOptimizer:
    """
    Builds and solves the weekly CP-SAT model.

    The solve has two phases, so filling the demand always comes first regardless of how large the
    penalties grow: phase 1 minimizes the number of unfilled role slots (S1); phase 2 keeps
    Σshort ≤ S1 and minimizes the penalties, starting from phase 1's solution.

    With a freeze, the frozen parts are fixed and the rest is solved around them. The weekly minimums
    and must_work marks may then be missed, but only as a last resort: phase 1 minimizes that first,
    before the unfilled slots. A run with a freeze is never infeasible.
    """

    def __init__(
        self,
        employees,
        shifts,
        weights,
        demand: Dict[Tuple[int, int, int], int],
        employee_positions: Dict[int, Set[int]],
        primary_position: Dict[int, Optional[int]],
        weekly_constraints: Optional[Sequence[WeeklyConstraintInput]] = None,
        num_days: int = 7,
        max_time_seconds: float = 60.0,
        num_workers: int = 8,
        freeze: Optional[FreezeInput] = None,
        rules: Optional[LocationRulesInput] = None,
        other_positions: Optional[Dict[int, Set[int]]] = None,
    ):
        """
        :param shifts: ShiftDefinitions with valid hours, in any order (the rules read each shift's hours)
        :param demand: (shift_id, day_idx, position_id) -> required employees; only active roles
        :param employee_positions: employee_id -> the active roles the employee holds
        :param primary_position: employee_id -> their primary role, or None
        :param weekly_constraints: the employees' marks. must_work means one of the mark's shifts;
            prefer_to is a soft wish for one of them
        :param freeze: the parts of the current board to leave as they are; None when nothing is frozen
        :param rules: the location's hard rules; None means the defaults
        :param other_positions: employee_id -> their active roles ranked other (PositionRank.OTHER),
            which cost the other_position weight; every role that is neither primary nor other is
            secondary. None means none ranked other
        """
        self.employees = [e for e in employees if getattr(e, 'is_active', True)]
        self.shifts = shifts
        self.weights = weights
        self.demand = demand
        self.employee_positions = employee_positions
        self.primary_position = primary_position
        self.other_positions = other_positions or {}
        self.weekly_constraints = list(weekly_constraints or [])
        self.num_days = num_days
        self.max_time_seconds = max_time_seconds
        self.num_workers = num_workers
        self.freeze = freeze
        self.rules = rules

    def _eligible(self, employee_id: int, day_idx: int, shift_id: int) -> bool:
        """True when the employee holds a role this shift needs on this day."""
        return is_eligible(self.demand, self.employee_positions, employee_id, day_idx, shift_id)

    def _new_solver(self, time_limit: float) -> cp_model.CpSolver:
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = max(time_limit, 0.1)
        solver.parameters.num_workers = self.num_workers
        return solver

    def solve(self, employee_settings: Dict[int, object], employee_states: Dict[int, object]) -> SolveResult:
        """
        :param employee_settings: employee_id -> EmployeeSettings
        :param employee_states: employee_id -> EmployeeHistoricalState
        """
        # --- Inputs the model can't satisfy are dropped up front, and reported ---
        staffable = [e for e in self.employees if self.employee_positions.get(e.id)]
        staffable_ids = {e.id for e in staffable}
        skipped = [e.id for e in self.employees if e.id not in staffable_ids]
        freeze = self.freeze or FreezeInput()

        constraints: List[WeeklyConstraintInput] = []
        ignored: List[IgnoredMustWork] = []
        blocked: Set[Tuple[int, int, int]] = set()
        for c in self.weekly_constraints:
            emp_id, day_idx, shift_ids = c.employee_id, c.day_idx, c.shift_ids
            if emp_id not in staffable_ids or not shift_ids:
                continue
            # Frozen cards stay whatever the marks say: one that meets a mark settles it, and a block
            # covers only the mark's other shifts
            open_shift_ids = tuple(s for s in shift_ids if (emp_id, day_idx, s) not in freeze.cards)
            if len(open_shift_ids) < len(shift_ids):
                if c.type != ConstraintType.CANNOT_WORK or not open_shift_ids:
                    continue
                shift_ids = open_shift_ids
                c = replace(c, shift_ids=shift_ids)
            if c.type == ConstraintType.MUST_WORK:
                if emp_id in freeze.employee_ids:
                    continue  # The scheduler fixed this employee's whole week
                # "Works one of these shifts", over the shifts that need one of the employee's roles
                eligible = tuple(s for s in shift_ids if self._eligible(emp_id, day_idx, s))
                if not eligible:
                    ignored.append(IgnoredMustWork(employee_id=emp_id, shift_id=shift_ids[0], day_idx=day_idx))
                    continue
                c = replace(c, shift_ids=eligible)
            elif c.type == ConstraintType.PREFER_TO:
                # A wish the employee can't be given (no role any of the shifts needs) is dropped
                # silently, so it can't add a constant penalty
                eligible = tuple(s for s in shift_ids if self._eligible(emp_id, day_idx, s))
                if not eligible:
                    continue
                c = replace(c, shift_ids=eligible)
            elif c.type == ConstraintType.CANNOT_WORK:
                blocked.update((emp_id, day_idx, s) for s in shift_ids)
            constraints.append(c)

        caps, lowered = {}, []
        shift_ids = [s.id for s in self.shifts]
        rules = self.rules or LocationRulesInput()
        weekend = (
            shift_timing.weekend_cells(shift_timing.build_timings(self.shifts), self.num_days)
            if rules.limit_weekend_streak else frozenset()
        )
        # With a freeze the minimum has slack instead, and what was missed is read from the solution
        for emp in staffable if self.freeze is None else ():
            emp_blocked = blocked
            # The weekend the location's limit_weekend_streak keeps the employee off (as ConstraintManager does)
            if (
                weekend and weekend_streak_reached(employee_states.get(emp.id), rules)
                and not weekend_must_work(emp.id, constraints, weekend)
            ):
                emp_blocked = blocked | {(emp.id, d, s) for d, s in weekend}
            workable = workable_days(
                self.demand, self.employee_positions, emp.id, shift_ids, emp_blocked, self.num_days
            )
            caps[emp.id] = workable
            settings = employee_settings.get(emp.id)
            if settings is not None and settings.min_shifts_per_week > workable:
                lowered.append(LoweredMinShifts(emp.id, settings.min_shifts_per_week, workable))

        # --- Model ---
        model = cp_model.CpModel()
        shift_vars = {
            (emp.id, d, s.id): model.NewBoolVar(f'shift_e{emp.id}_d{d}_s{s.id}')
            for emp in staffable for d in range(self.num_days) for s in self.shifts
        }
        coverage = CoverageModel(
            model, shift_vars, staffable_ids, [s.id for s in self.shifts],
            self.demand, self.employee_positions, self.num_days, freeze=freeze,
        )
        manager = ConstraintManager(
            model, shift_vars, staffable, self.shifts, self.weights,
            num_days=self.num_days, min_shift_caps=caps, freeze=self.freeze, rules=self.rules,
        )
        penalty_terms = manager.apply_all_constraints(employee_settings, employee_states, constraints)
        resolved = resolve_weights(self.weights)
        penalty_terms += coverage.role_rank_terms(
            self.primary_position, self.other_positions,
            resolved['secondary_position'], resolved['other_position'],
        )
        # After apply_all_constraints, which sets the daily limits
        targets = {e.id: weekly_target(employee_settings[e.id]) for e in staffable if employee_settings.get(e.id)}
        penalty_terms += coverage.position_fairness_terms(
            self.primary_position, self.employee_positions, targets, employee_states,
            resolved['position_fairness'], manager.daily_limit,
        )
        penalty = sum(penalty_terms)
        total_short = coverage.total_shortage()
        total_slack = manager.total_slack()

        result = SolveResult(
            status='FAILED', skipped_employee_ids=skipped, ignored_must_work=ignored, lowered_min_shifts=lowered
        )

        def read_solution(solver: cp_model.CpSolver) -> None:
            """Puts the schedule, and what it misses because of a freeze, in the result."""
            result.assignments, result.unfilled = coverage.extract(solver)
            if self.freeze is None:
                return
            result.lowered_min_shifts = [
                LoweredMinShifts(emp_id, requested, requested - solver.value(slack))
                for emp_id, slack in manager.min_shifts_slack.items() if solver.value(slack)
                for requested in [employee_settings[emp_id].min_shifts_per_week]
            ]
            result.frozen_must_work = [
                IgnoredMustWork(employee_id=c.employee_id, shift_id=c.shift_ids[0], day_idx=c.day_idx)
                for c, slack in manager.must_work_slack if solver.value(slack)
            ]

        started = time.monotonic()

        # --- Phase 1: fill as many role slots as possible ---
        if self.freeze is None:
            model.minimize(total_short)
        else:
            # One missed minimum or must_work weighs more than every slot together
            model.minimize(total_slack * (sum(self.demand.values()) + 1) + total_short)
        phase1 = self._new_solver(self.max_time_seconds / 2)
        status1 = phase1.solve(model)
        if status1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            result.failure_reason = 'infeasible' if status1 == cp_model.INFEASIBLE else 'time_limit'
            logger.info(f"Phase 1 found no schedule (status {phase1.status_name(status1)})")
            return result
        min_short = int(round(phase1.value(total_short)))
        min_slack = int(round(phase1.value(total_slack)))
        read_solution(phase1)
        # Phase 1 doesn't minimize the penalties, so this is only an upper bound for a fallback
        result.penalty = int(round(phase1.value(penalty)))
        result.status = 'FEASIBLE'

        # --- Phase 2: best quality without leaving more slots empty ---
        model.add(total_short <= min_short)
        if self.freeze is not None:
            model.add(total_slack <= min_slack)
        model.clear_hints()
        for index in range(len(model.proto.variables)):
            var = model.get_int_var_from_proto_index(index)
            model.add_hint(var, phase1.value(var))
        model.minimize(penalty)
        remaining = self.max_time_seconds - (time.monotonic() - started)
        phase2 = self._new_solver(remaining)
        status2 = phase2.solve(model)
        if status2 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            logger.warning(f"Phase 2 found no schedule (status {phase2.status_name(status2)}); using phase 1's")
            return result

        read_solution(phase2)
        result.penalty = int(round(phase2.objective_value))
        both_optimal = status1 == cp_model.OPTIMAL and status2 == cp_model.OPTIMAL
        result.status = 'OPTIMAL' if both_optimal else 'FEASIBLE'
        logger.info(f"Solved: {result.status}, unfilled slots {min_short}, penalty {result.penalty}")
        return result
