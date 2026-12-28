from collections import Counter
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from ortools.sat.python import cp_model

from app.core.constants import POSITION_FAIRNESS_SCALE
from app.core.shift_timing import ShiftTiming
from app.engine.inputs import EngineAssignment, FreezeInput
from app.engine.long_shifts import EngineLongCover, LongShiftModel, frozen_covers


@dataclass(frozen=True)
class EngineShortage:
    """A role slot the solver could not fill: `missing` people short of the demand."""
    shift_id: int
    position_id: int
    day_idx: int
    missing: int


@dataclass(frozen=True)
class EngineOverstaff:
    """A role slot staffed `extra` people above its demand, for must_work marks."""
    shift_id: int
    position_id: int
    day_idx: int
    extra: int


def role_cost(p: int, primary: Optional[int], other: Set[int], secondary_weight: int, other_weight: int) -> int:
    """
    What one shift in role p costs an employee whose active primary role is `primary` and whose active
    roles ranked other are `other`: nothing in the primary role, `other_weight` in a role ranked other,
    `secondary_weight` in any other role. An employee without an active primary prefers no role, so
    every role is free for them.
    """
    if primary is None or p == primary:
        return 0
    return other_weight if p in other else secondary_weight


def position_fairness_step_costs(weight: int, before: int, last_week: int, target: int, steps: int) -> List[int]:
    """
    The position_fairness price of an employee's 1st … steps-th shift outside their primary role this
    week: weight × POSITION_FAIRNESS_SCALE × (before + k - 1) / (last_week + target), rounded half up.
    `before` is their shifts outside the primary role last week and `last_week` all their shifts last week.

    The price grows with their share of shifts outside the primary over the 2 weeks, so the cheapest
    split gives everyone about the same share. The share is measured against the target, a constant,
    rather than the shifts actually worked, so the model stays linear; the split is off by how far
    someone ends up from their target. The share before the k-th shift (k - 1, not k) is what is priced,
    so the first one is free for an employee who had none last week: the rule spreads those shifts
    without pushing everyone back into their primary role on top of secondary_position. The costs
    never decrease with k.
    """
    denominator = max(last_week + target, 1)
    numerator = weight * POSITION_FAIRNESS_SCALE
    return [(2 * numerator * (before + k - 1) + denominator) // (2 * denominator) for k in range(1, steps + 1)]


class CoverageModel:
    """
    The role layer on top of the shift variables y[(e, d, s)].

    x[(e, d, s, p)] = 1 when employee e fills role p in shift s on day d. It exists only where p is
    one of e's roles and the shift needs that role that day, and Σ_p x = y, so an employee fills
    exactly one role in each shift they work. Every hard rule and penalty keeps working on y.

    Coverage per (s, d, p): Σ_e x + short == demand, with short in [0, demand]. Slots can stay
    empty (reported as shortages) but a shift is never staffed above its demand, unless more
    employees with a must_work mark on it (mark_cells) hold the role than it has free slots: then
    the marks win, through `over` in overstaff (a rule break, see ConstraintManager.relaxation_cost).

    Frozen parts (FreezeInput): a frozen card's x always exists and is 1, even when the employee
    doesn't hold the role or the shift doesn't need it, and the other closed cells get no x.
    Frozen cards above the demand stay; nobody is added to them, except for must_work marks.

    Long shifts (app/engine/long_shifts.py): two long cards of the day cover a slot between them, so
    it isn't short: Σ_e x + covered + short == demand. Pairs of frozen cards that are long already
    lower what the slot needs; new pairs are made only with long_cells. The demand itself stays, so
    a must_work mark on a covered shift still counts.
    """

    def __init__(
        self,
        model: cp_model.CpModel,
        shift_vars: Dict[Tuple[int, int, int], cp_model.IntVar],
        employee_ids: Iterable[int],
        shift_ids: Iterable[int],
        demand: Dict[Tuple[int, int, int], int],
        employee_positions: Dict[int, Set[int]],
        num_days: int,
        freeze: FreezeInput = FreezeInput(),
        mark_cells: Iterable[Tuple[int, int, int]] = (),
        timings: Optional[Dict[int, ShiftTiming]] = None,
        long_cells: Iterable[Tuple[int, int, int]] = (),
    ):
        """
        :param mark_cells: (employee_id, day_idx, shift_id) of the must_work marks, which win over the
            demand (constraints_manager.mark_cells)
        :param timings: shift_id -> its hours; without them no slot is covered by long shifts
        :param long_cells: (employee_id, day_idx, shift_id) the run may make long; none by default
        """
        self.model = model
        self.role_vars: Dict[Tuple[int, int, int, int], cp_model.IntVar] = {}
        self.shortages: Dict[Tuple[int, int, int], cp_model.IntVar] = {}
        # (s, d, p) -> (people above the demand, its upper bound), only where the marks can force it
        self.overstaff: Dict[Tuple[int, int, int], Tuple[cp_model.IntVar, int]] = {}
        mark_cells = set(mark_cells)

        shift_ids = list(shift_ids)
        shift_id_set = set(shift_ids)
        positions_needed: Dict[Tuple[int, int], List[int]] = {}
        for (s, d, p), required in sorted(demand.items()):
            if required > 0 and s in shift_id_set and 0 <= d < num_days:
                positions_needed.setdefault((s, d), []).append(p)

        employee_ids = set(employee_ids)
        self.freeze = freeze
        # Frozen cards of people outside the model (they left, or hold no active role)
        self.outside_cards = [card for (e, _, _), card in freeze.frozen_board.items() if e not in employee_ids]
        frozen_count = Counter((s, d, p) for (_, d, s), p in freeze.cards.items())
        outside_count = Counter((a.shift_id, a.day_idx, a.position_id) for a in self.outside_cards)

        for e in employee_ids:
            roles = employee_positions.get(e, set())
            for d in range(num_days):
                for s in shift_ids:
                    y = shift_vars[(e, d, s)]
                    frozen_role = freeze.cards.get((e, d, s))
                    if frozen_role is not None:
                        x = model.NewBoolVar(f'role_e{e}_d{d}_s{s}_p{frozen_role}')
                        self.role_vars[(e, d, s, frozen_role)] = x
                        model.Add(x == 1)
                        model.Add(y == 1)
                        continue
                    eligible = [
                        p for p in positions_needed.get((s, d), [])
                        if p in roles and not freeze.is_closed(e, d, s, p)
                    ]
                    if not eligible:
                        model.Add(y == 0)
                        continue
                    xs = []
                    for p in eligible:
                        x = model.NewBoolVar(f'role_e{e}_d{d}_s{s}_p{p}')
                        self.role_vars[(e, d, s, p)] = x
                        xs.append(x)
                    model.Add(sum(xs) == y)

        already_covered = frozen_covers(freeze, timings or {}, demand)
        frozen_covered = Counter((c.shift_id, c.day_idx, c.position_id) for c in already_covered)
        self.long_shifts = LongShiftModel(
            model, self.role_vars, timings or {}, demand, long_cells, freeze,
            already_covering=[key for c in already_covered for key in (c.first, c.last)],
        )
        newly_covered = self.long_shifts.covered()

        filled: Dict[Tuple[int, int, int], List[cp_model.IntVar]] = {}
        # Employees with a must_work mark on the shift who could fill the role
        marked: Dict[Tuple[int, int, int], List[cp_model.IntVar]] = {}
        for (e, d, s, p), x in self.role_vars.items():
            filled.setdefault((s, d, p), []).append(x)
            if (e, d, s) in mark_cells and (e, d, s) not in freeze.cards:
                marked.setdefault((s, d, p), []).append(x)

        for (s, d), positions in positions_needed.items():
            for p in positions:
                on_marks = marked.get((s, d, p), [])
                covered = frozen_covered[(s, d, p)]
                required = max(demand[(s, d, p)] - covered, frozen_count[(s, d, p)])
                short = model.NewIntVar(0, required, f'short_s{s}_d{d}_p{p}')
                staffed = sum(filled.get((s, d, p), [])) + newly_covered.get((s, d, p), 0) + short
                extra = len(on_marks) - (required - frozen_count[(s, d, p)])
                if extra > 0 and covered:
                    # A marked shift is worked even where a frozen pair covers it. That stays within
                    # the demand, so it breaks nothing
                    spare = model.NewIntVar(0, min(extra, covered), f'spare_s{s}_d{d}_p{p}')
                    model.Add(spare <= sum(on_marks))
                    staffed -= spare
                    extra -= covered
                if extra > 0:
                    over = model.NewIntVar(0, extra, f'over_s{s}_d{d}_p{p}')
                    self.overstaff[(s, d, p)] = (over, extra)
                    model.Add(staffed == required - outside_count[(s, d, p)] + over)
                else:
                    model.Add(staffed == required - outside_count[(s, d, p)])
                self.shortages[(s, d, p)] = short

    def total_shortage(self) -> cp_model.LinearExpr:
        return sum(self.shortages.values())

    def role_rank_terms(
        self,
        primary_position: Dict[int, Optional[int]],
        other_positions: Dict[int, Set[int]],
        secondary_weight: int,
        other_weight: int,
    ) -> list:
        """
        Penalty terms for shifts worked outside the employee's primary role: `secondary_weight` per
        shift in a role ranked secondary, `other_weight` per shift in a role ranked other (see role_cost).
        """
        terms = []
        for (e, d, s, p), x in self.role_vars.items():
            cost = role_cost(p, primary_position.get(e), other_positions.get(e, set()), secondary_weight, other_weight)
            if cost > 0:
                terms.append(x * cost)
        return terms

    def position_fairness_terms(
        self,
        primary_position: Dict[int, Optional[int]],
        employee_positions: Dict[int, Set[int]],
        targets: Dict[int, int],
        employee_states: Dict[int, object],
        weight: int,
        daily_limit: Callable[[int, int], int],
    ) -> list:
        """
        A rising price per shift outside the primary role (position_fairness_step_costs), so those
        shifts are split among the employees who can take them in proportion to their targets, over the
        previous week (EmployeeHistoricalState.last_week_positions) and this one. Every role but the
        primary counts 1.

        Only an employee with an active primary role, another active role and a target (`targets`:
        employee_id -> weekly target, for those with settings) takes part. One who holds only the primary
        has nothing to split, and one without a primary prefers no role, as in role_cost.
        Frozen cards outside the primary count toward the load; nothing here is hard, so a freeze stays
        feasible. daily_limit(e, d) caps the shifts per day, as in ConstraintManager.
        """
        if weight <= 0:
            return []
        # employee_id -> day -> the (shift, x) of their roles other than the primary
        outside: Dict[int, Dict[int, List[Tuple[int, cp_model.IntVar]]]] = {}
        for (e, d, s, p), x in self.role_vars.items():
            primary = primary_position.get(e)
            if primary is None or p == primary or e not in targets:
                continue
            if not employee_positions.get(e, set()) - {primary}:
                continue
            outside.setdefault(e, {}).setdefault(d, []).append((s, x))

        terms = []
        for e, by_day in sorted(outside.items()):
            primary = primary_position[e]
            last_week = getattr(employee_states.get(e), 'last_week_positions', None) or {}
            before = sum(count for p, count in last_week.items() if p != primary)
            # One step per shift outside the primary the daily limits allow (one role per shift); the
            # steps' costs never decrease, so the minimizer takes the cheap ones first and no ordering is needed
            most = sum(min(daily_limit(e, d), len({s for s, _ in cells})) for d, cells in by_day.items())
            costs = position_fairness_step_costs(weight, before, sum(last_week.values()), targets[e], most)
            steps = [self.model.NewBoolVar(f'position_fairness_e{e}_k{k}') for k in range(1, most + 1)]
            self.model.Add(sum(steps) == sum(x for cells in by_day.values() for _, x in cells))
            terms.extend(step * cost for step, cost in zip(steps, costs) if cost > 0)
        return terms

    def extract(self, solver: cp_model.CpSolver) -> Tuple[List[EngineAssignment], List[EngineShortage]]:
        """
        Reads the solution: who fills which role where (every frozen card included, as it was, and the
        cards made long with their hours), and which slots stayed empty.
        """
        long_hours = self.long_shifts.extract_hours(solver)

        def card(e: int, d: int, s: int, p: int) -> EngineAssignment:
            frozen = self.freeze.frozen_board.get((e, d, s))
            if frozen is not None:
                return frozen
            start_time, end_time = long_hours.get((e, d, s), (None, None))
            return EngineAssignment(
                employee_id=e, shift_id=s, position_id=p, day_idx=d, start_time=start_time, end_time=end_time,
            )

        assignments = [card(*key) for key, x in self.role_vars.items() if solver.Value(x)] + self.outside_cards
        shortages = []
        for (s, d, p), short in self.shortages.items():
            missing = solver.Value(short)
            if missing > 0:
                shortages.append(EngineShortage(shift_id=s, position_id=p, day_idx=d, missing=missing))
        return assignments, shortages

    def extract_long_covers(self, solver: cp_model.CpSolver) -> List[EngineLongCover]:
        """The slots this solution covers with long cards (those two frozen cards covered before are left out)."""
        return self.long_shifts.extract_covers(solver)

    def extract_overstaff(self, solver: cp_model.CpSolver) -> List[EngineOverstaff]:
        """The slots the solution staffs above their demand, for must_work marks."""
        overstaffed = []
        for (s, d, p), (over, _) in self.overstaff.items():
            extra = solver.Value(over)
            if extra > 0:
                overstaffed.append(EngineOverstaff(shift_id=s, position_id=p, day_idx=d, extra=extra))
        return overstaffed
