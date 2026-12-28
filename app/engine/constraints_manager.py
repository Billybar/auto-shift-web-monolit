from collections import Counter

from app.core import shift_timing
from app.core.constants import PERSONAL_WEIGHTS
from app.core.enums import ConstraintType, DoubleShiftPreference, ShiftCategory
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.inputs import FreezeInput, LocationRulesInput, WeeklyConstraintInput
from app.engine.long_shifts import frozen_spans, rest_between
from app.engine.weights import personal_weight, resolve_weights, weekend_weight
from typing import FrozenSet, Iterable, List, Dict, Optional, Sequence, Tuple

# The soft limits per shift category: EmployeeSettings attributes, which are also the weight names
CATEGORY_LIMITS = (
    (ShiftCategory.MORNING, 'min_mornings', 'max_mornings'),
    (ShiftCategory.EVENING, 'min_evenings', 'max_evenings'),
    (ShiftCategory.NIGHT, 'min_nights', 'max_nights'),
)


def weekly_target(settings) -> int:
    """The shifts an employee should get in a week: target_shifts when set, else the middle of min and max."""
    target = getattr(settings, 'target_shifts', None)
    if target is not None:
        return target
    return (settings.min_shifts_per_week + settings.max_shifts_per_week) // 2


def weekend_streak_reached(state: Optional[EmployeeHistoricalState], rules: LocationRulesInput) -> bool:
    """
    True when the location limits weekends in a row (limit_weekend_streak) and the employee worked
    MAX_WEEKEND_STREAK weekends in a row before the week, so this week's weekend would be one too many.
    """
    return (
        rules.limit_weekend_streak and state is not None
        and state.weekend_streak >= shift_timing.MAX_WEEKEND_STREAK
    )


def mark_cells(marks: Iterable[WeeklyConstraintInput]) -> FrozenSet[Tuple[int, int, int]]:
    """(employee_id, day_idx, shift_id) of every shift the must_work marks cover."""
    return frozenset(
        (c.employee_id, c.day_idx, s) for c in marks if c.type == ConstraintType.MUST_WORK for s in c.shift_ids
    )


class ConstraintManager:
    """
    Hard rules and penalty terms over the shift variables y[(employee_id, day_idx, shift_id)].
    Demand coverage is not handled here; see CoverageModel.
    Shifts are read by their hours only (see app/core/shift_timing.py), so a location can have
    any number of them, in any order.

    The weekly minimum always has slack, so it can never make the model infeasible; the solver
    keeps the slack as low as possible (relaxation_cost). With a freeze, frozen cards stay even when
    they break a hard rule, and new placements still have to respect it around them; must_work
    marks then get slack too, so leaving every open cell empty is always a solution.

    must_work marks win over the hard rules (rest, the daily and weekly limits, the work and weekend
    streaks): a scheduler who marks a shift as a must means it. A rule gives way only where the marks
    alone break it (every shift worked in the break is a mark cell), through a break variable in
    rule_breaks that relaxation_cost keeps as low as possible. So a week without clashing marks gets
    no break variable, and without a freeze the model is never infeasible: placing one shift per
    mark and nothing else is always a solution. The schedule check tags the same breaks
    (by_must_work), with the same conditions, so every break the engine makes is tagged there.
    """

    def __init__(
        self, model, shift_vars, employees, shifts, weights, num_days=7,
        freeze: Optional[FreezeInput] = None, rules: Optional[LocationRulesInput] = None,
        must_work_marks: Optional[Sequence[WeeklyConstraintInput]] = None,
    ):
        """
        :param shifts: ShiftDefinitions with valid hours (raises InvalidShiftHours otherwise)
        :param freeze: the frozen parts of the board; None when nothing is frozen
        :param rules: the location's hard rules; None means the defaults (the behaviour before them)
        :param must_work_marks: the must_work marks that win over the rules, over the shifts the
            employee can fill, those a frozen card already meets included; None means the must_work
            marks given to apply_all_constraints
        """
        self.must_work_marks = must_work_marks
        self.model = model
        self.shift_vars = shift_vars
        self.employees = employees
        self.shifts = shifts
        self.weights = weights
        self.num_days = num_days
        self.has_freeze = freeze is not None
        self.freeze = freeze or FreezeInput()
        self.rules = rules or LocationRulesInput()
        self.frozen_per_day = Counter((e, d) for e, d, _ in self.freeze.cards)
        # How far each weekly minimum is missed, and the same as ordered unit steps (step k = the
        # k-th missed shift), which make each further unit of one employee cost more
        self.min_shifts_slack: Dict[int, object] = {}
        self.min_shifts_steps: Dict[int, List[object]] = {}
        # must_work marks a run with a freeze misses
        self.must_work_slack: List[Tuple[WeeklyConstraintInput, object]] = []
        # The hard rules broken for must_work marks: (variable, its upper bound)
        self.rule_breaks: List[Tuple[object, int]] = []
        # The must_work marks that win over the rules (set in apply_all_constraints): their cells, and
        # how many fall on each (employee, day) and in each employee's week
        self.mark_cells: FrozenSet[Tuple[int, int, int]] = frozenset()
        self.marks_per_day: Counter = Counter()
        self.marks_per_week: Counter = Counter()
        # Employees allowed 2 shifts in one work day (set from their settings in apply_all_constraints)
        self.double_ok: Dict[int, DoubleShiftPreference] = {}
        self.timings = shift_timing.build_timings(shifts)
        self.rest = shift_timing.rest_rules(self.timings.values())
        self.shifts_by_category: Dict[ShiftCategory, List[int]] = {category: [] for category in ShiftCategory}
        for timing in self.timings.values():
            self.shifts_by_category[timing.category].append(timing.shift_id)

    def apply_all_constraints(
        self,
        employee_settings: Dict[int, object],
        employee_states: Dict[int, EmployeeHistoricalState],
        weekly_constraints: Optional[Sequence[WeeklyConstraintInput]],
    ):
        """
        Main entry point.
        :param employee_settings: Dictionary mapping employee_id to its settings from DB.
        :param employee_states: Dictionary mapping employee_id to its dynamic state (last week history).
        :param weekly_constraints: the employees' marks on the constraints board
        """
        self.double_ok = {}
        for emp in self.employees:
            pref = getattr(employee_settings.get(emp.id), 'double_shift_pref', None)
            if pref is not None and pref != DoubleShiftPreference.NOT_ALLOWED:
                self.double_ok[emp.id] = DoubleShiftPreference(pref)
        employee_ids = {emp.id for emp in self.employees}
        marks = [
            c for c in ((weekly_constraints or []) if self.must_work_marks is None else self.must_work_marks)
            if c.type == ConstraintType.MUST_WORK and c.shift_ids and c.employee_id in employee_ids
        ]
        self.mark_cells = frozenset(cell for cell in mark_cells(marks) if cell in self.shift_vars)
        self.marks_per_day = Counter((c.employee_id, c.day_idx) for c in marks)
        self.marks_per_week = Counter(c.employee_id for c in marks)
        self._add_hard_constraints(employee_settings, employee_states, weekly_constraints)
        return self._get_objective_terms(employee_settings, employee_states, weekly_constraints)

    def relaxation_cost(self, extra_breaks: Sequence[Tuple[object, int]] = ()):
        """
        What the model gives up, to minimize before anything else, in three tiers. Each tier weighs
        more than the most the tiers below it can add up to, so a lower tier never pays for a higher one:
        1. must_work marks missed (only with a freeze): a mark is kept before anything else;
        2. hard rules broken for must_work marks (rule_breaks, plus extra_breaks: the shifts staffed
           above their demand, CoverageModel.overstaff), each unit counted once: the fewest breaks;
        3. weekly minimums missed: each missed unit costs M, more than all the spread terms together,
           so the smallest total wins first; then the k-th missed shift of one employee adds k, so
           the most even split of that total wins (two employees missing 1 each beat one missing 2).
        A tier with no variables adds nothing, so a week without clashing marks costs what it did.
        :param extra_breaks: (variable, its upper bound), like rule_breaks
        """
        spread_terms = [k * step for steps in self.min_shifts_steps.values() for k, step in enumerate(steps, 1)]
        most_spread = sum(len(steps) * (len(steps) + 1) // 2 for steps in self.min_shifts_steps.values())
        most_missed = sum(len(steps) for steps in self.min_shifts_steps.values())
        minimums = (most_spread + 1) * sum(self.min_shifts_slack.values()) + sum(spread_terms)
        break_weight = (most_spread + 1) * most_missed + most_spread + 1

        breaks = list(self.rule_breaks) + list(extra_breaks)
        broken = sum(var for var, _ in breaks)
        mark_weight = break_weight * (sum(most for _, most in breaks) + 1)

        missed_marks = sum(slack for _, slack in self.must_work_slack)
        return mark_weight * missed_marks + break_weight * broken + minimums

    def _daily_rule(self, emp_id: int, d: int) -> int:
        """
        The daily rule: one shift a day (2 for an employee whose double_shift_pref allows it), or the
        frozen cards of that day when there are more.
        """
        return max(2 if emp_id in self.double_ok else 1, self.frozen_per_day[(emp_id, d)])

    def daily_limit(self, emp_id: int, d: int) -> int:
        """
        The most shifts the employee can get on day d: the daily rule, or the must_work marks of that
        day when there are more (they win over the rule). A bound for the soft terms, not the rule.
        """
        return max(self._daily_rule(emp_id, d), self.marks_per_day[(emp_id, d)])

    def _new_break(self, name: str, most: int = 1):
        """A variable for a hard rule broken for must_work marks (0..most), counted in relaxation_cost."""
        var = self.model.NewBoolVar(name) if most == 1 else self.model.NewIntVar(0, most, name)
        self.rule_breaks.append((var, most))
        return var

    def _marked(self, emp_id: int, cells: Iterable[Tuple[int, int]]) -> bool:
        """True when every (day_idx, shift_id) of the employee is a must_work mark cell."""
        return all((emp_id, d, s) in self.mark_cells for d, s in cells)

    def _only_marks(self, emp_id: int, days: Iterable[int], brk, most: int) -> None:
        """The break `brk` (0..most) may be used only while the employee works no unmarked shift on `days`."""
        for d in days:
            for s in self.shifts:
                if (emp_id, d, s.id) not in self.mark_cells:
                    self.model.Add(brk + most * self.shift_vars[(emp_id, d, s.id)] <= most)

    def _marked_shift_worked(self, emp_id: int, d: int) -> list:
        """The shift variables of the employee's must_work mark cells on day d."""
        return [self.shift_vars[(emp_id, d, s.id)] for s in self.shifts if (emp_id, d, s.id) in self.mark_cells]

    def _most_shifts(self, emp_id: int) -> int:
        """The most shifts the daily limits allow in the week (num_days without a freeze)."""
        return sum(self.daily_limit(emp_id, d) for d in range(self.num_days))

    def _mark_variables(self, constraint: WeeklyConstraintInput) -> list:
        """The shift variables of the mark's shifts that day (shifts the model doesn't have are skipped)."""
        emp_id, day_idx = constraint.employee_id, constraint.day_idx
        return [
            self.shift_vars[(emp_id, day_idx, shift_id)]
            for shift_id in constraint.shift_ids
            if (emp_id, day_idx, shift_id) in self.shift_vars
        ]

    def _all_of(self, literals, name: str):
        """A BoolVar that is 1 exactly when every literal is 1."""
        all_true = self.model.NewBoolVar(name)
        self.model.AddBoolAnd(literals).OnlyEnforceIf(all_true)
        self.model.AddBoolOr([literal.Not() for literal in literals]).OnlyEnforceIf(all_true.Not())
        return all_true

    def _category_on_day(self, emp_id: int, d: int, category: ShiftCategory):
        """1 when the employee works a shift of `category` on day d (at most one, unless more are frozen)."""
        shift_ids = self.shifts_by_category[category]
        if len(shift_ids) == 1:
            return self.shift_vars[(emp_id, d, shift_ids[0])]
        works = self.model.NewBoolVar(f'{category.value}_e{emp_id}_d{d}')
        variables = [self.shift_vars[(emp_id, d, s)] for s in shift_ids]
        if self.daily_limit(emp_id, d) > 1:
            self.model.AddMaxEquality(works, variables)
        else:
            self.model.Add(works == sum(variables))
        return works

    def _rest_after_last_week(self, state) -> List[Tuple[int, int, int]]:
        """
        (day_idx, shift_id, rest in minutes) for each shift of this week that starts less than
        SHORT_REST after the employee's last shift of last week ended.
        """
        if state is None or state.last_shift_end is None:
            return []
        short = []
        for d in range(self.num_days):
            for shift_id, timing in self.timings.items():
                rest = d * shift_timing.MINUTES_PER_DAY + timing.start - state.last_shift_end
                if rest < shift_timing.SHORT_REST:
                    short.append((d, shift_id, rest))
        return short

    def _short_rest_chains(
        self, d: int, shift_id: int, steps: int, soft_pairs: List[Tuple[int, int, int]],
    ) -> List[List[Tuple[int, int]]]:
        """
        Every chain of (day_idx, shift_id) that starts at (d, shift_id) and goes on through `steps`
        short rests in a row (soft_pairs; a day_offset of 0 stays on the same day), inside the week.
        """
        chains = [[(d, shift_id)]]
        for _ in range(steps):
            chains = [
                chain + [(chain[-1][0] + offset, second)]
                for chain in chains
                for first, second, offset in soft_pairs
                if first == chain[-1][1] and chain[-1][0] + offset < self.num_days
            ]
        return chains

    def _short_rest_pairs(self, emp_id: int, state) -> list:
        """
        The shift-variable lists that make 2 short rests in a row: every 3-shift chain inside the
        week, and every pair that starts with the rest after the employee's last shift of last week
        (paired with the short rest before it, state.trailing_short_rests, or the next one this week).
        For an employee allowed 2 shifts a day, a short rest between them is a link too.
        """
        soft_pairs = self.rest.soft + self.rest.same_day_soft if emp_id in self.double_ok else self.rest.soft
        chains = [
            chain
            for d in range(self.num_days)
            for shift_id in self.timings
            for chain in self._short_rest_chains(d, shift_id, 2, soft_pairs)
        ]
        for d, shift_id, rest in self._rest_after_last_week(state):
            if rest < shift_timing.MIN_REST:
                continue  # blocked in the hard rules
            chains.extend(self._short_rest_chains(d, shift_id, 1, soft_pairs))
            if state.trailing_short_rests:
                chains.append([(d, shift_id)])
        return [[self.shift_vars[(emp_id, day, s)] for day, s in chain] for chain in chains]

    def _add_hard_constraints(self, employee_settings, employee_states, weekly_constraints):
        # 1. Demand coverage lives in CoverageModel (per role, with reported shortages)

        # 2. Daily Limit: One shift per day per employee (2 when their double_shift_pref allows it).
        # More must_work marks that day than that win over it, while only marked shifts are worked
        for emp in self.employees:
            for d in range(self.num_days):
                worked = sum(self.shift_vars[(emp.id, d, s.id)] for s in self.shifts)
                rule = self._daily_rule(emp.id, d)
                extra = self.marks_per_day[(emp.id, d)] - rule
                if extra > 0:
                    over = self._new_break(f'daily_break_e{emp.id}_d{d}', extra)
                    self._only_marks(emp.id, [d], over, extra)
                    self.model.Add(worked <= rule + over)
                else:
                    self.model.Add(worked <= rule)

        # 3. Weekly Limits (from EmployeeSettings)
        for emp in self.employees:
            settings = employee_settings.get(emp.id)
            if settings:
                all_emp_shifts = [self.shift_vars[(emp.id, d, s.id)] for d in range(self.num_days) for s in self.shifts]
                frozen_count = sum(self.frozen_per_day[(emp.id, d)] for d in range(self.num_days))
                max_shifts = max(settings.max_shifts_per_week, frozen_count)
                # More must_work marks than the maximum win over it, while only marked shifts are worked
                extra = self.marks_per_week[emp.id] - max_shifts
                if extra > 0:
                    over = self._new_break(f'max_break_e{emp.id}', extra)
                    self._only_marks(emp.id, range(self.num_days), over, extra)
                    self.model.Add(sum(all_emp_shifts) <= max_shifts + over)
                else:
                    self.model.Add(sum(all_emp_shifts) <= max_shifts)
                if emp.id in self.freeze.employee_ids:
                    continue  # The whole week is fixed, so there is no minimum to reach
                # A flexible lower bound: missed only when the week can't give the employee more
                # (relaxation_cost keeps the misses as few and as evenly spread as possible)
                min_shifts = settings.min_shifts_per_week
                if min_shifts > 0:
                    slack = self.model.NewIntVar(0, min_shifts, f'min_shifts_slack_e{emp.id}')
                    steps = [self.model.NewBoolVar(f'min_shifts_step_e{emp.id}_{k}') for k in range(1, min_shifts + 1)]
                    self.model.Add(sum(steps) == slack)
                    for earlier, later in zip(steps, steps[1:]):
                        self.model.AddImplication(later, earlier)
                    self.min_shifts_slack[emp.id] = slack
                    self.min_shifts_steps[emp.id] = steps
                    self.model.Add(sum(all_emp_shifts) + slack >= min_shifts)

        # 4. Enforce Specific Weekly Employee Constraints (Time-offs / Blocks).
        # A constraint covers a constraints-board row, which may stand for several shifts
        for constraint in weekly_constraints or []:
            variables = self._mark_variables(constraint)
            if not variables:
                continue
            if constraint.type == ConstraintType.CANNOT_WORK:
                # Hard block: Employee cannot be assigned to any of these shifts
                for variable in variables:
                    self.model.Add(variable == 0)
            elif constraint.type == ConstraintType.MUST_WORK:
                # Forced assignment: Employee works one of these shifts (exactly one, by the daily limit)
                if self.has_freeze:
                    slack = self.model.NewBoolVar(f'must_work_slack_{len(self.must_work_slack)}')
                    self.must_work_slack.append((constraint, slack))
                    variables = variables + [slack]
                self.model.Add(sum(variables) >= 1)

        for emp in self.employees:
            # 5. Minimum rest: no two shifts less than MIN_REST apart (e.g. night, then the next morning).
            # Two must_work marks win over it
            for first, second, offset in self.rest.hard:
                for d in range(self.num_days - offset):
                    self._add_rest_pair(emp.id, (d, first), (d + offset, second))

            # 5a. The same for 2 shifts on one work day, for an employee allowed them (the daily limit
            # keeps everyone else to one); two marks of that day win over it
            if emp.id in self.double_ok:
                for first, second, _ in self.rest.same_day_hard:
                    for d in range(self.num_days):
                        self._add_rest_pair(emp.id, (d, first), (d, second), self.marks_per_day[(emp.id, d)] > 1)

            # 5b. The same across the week boundary, from the end of the employee's last shift last week.
            # A must_work mark wins over it
            for d, shift_id, rest in self._rest_after_last_week(employee_states.get(emp.id)):
                if rest < shift_timing.MIN_REST and (emp.id, d, shift_id) not in self.freeze.cards:
                    variable = self.shift_vars[(emp.id, d, shift_id)]
                    if self._marked(emp.id, [(d, shift_id)]):
                        self.model.Add(variable <= self._new_break(f'rest_break_e{emp.id}_d{d}_s{shift_id}'))
                    else:
                        self.model.Add(variable == 0)

        # 5c. The same around frozen cards with edited hours, where the shift's own hours leave enough rest
        self._add_rest_around_edited_cards()

        # 6. Max Work Streak (at most MAX_WORK_STREAK days in a row). The previous week's trailing
        # streak counts only when the location's rules say so (work_streak_scope ROLLING)
        for emp in self.employees:
            work_days_vars = []
            for d in range(self.num_days):
                is_working_day = self.model.NewBoolVar(f'working_day_e{emp.id}_d{d}')
                # True if employee works any shift on day 'd'
                self.model.Add(sum(self.shift_vars[(emp.id, d, s.id)] for s in self.shifts) > 0).OnlyEnforceIf(
                    is_working_day)
                self.model.Add(sum(self.shift_vars[(emp.id, d, s.id)] for s in self.shifts) == 0).OnlyEnforceIf(
                    is_working_day.Not())
                work_days_vars.append(is_working_day)

            state = employee_states.get(emp.id)
            streak = state.history_streak if (state and self.rules.streak_counts_history) else 0
            self._limit_streak(emp.id, work_days_vars, streak)

        # 7. Weekends in a row (the location's limit_weekend_streak): after MAX_WEEKEND_STREAK worked
        # weekends, this week's weekend shifts are off. A frozen weekend card stays (the weekend is
        # worked anyway), and must_work marks on the weekend win (one break for the weekend), so the
        # rule never adds infeasibility. The weekend's other shifts stay off even then
        if self.rules.limit_weekend_streak:
            weekend = shift_timing.weekend_cells(self.timings, self.num_days)
            for emp in self.employees:
                if not weekend_streak_reached(employee_states.get(emp.id), self.rules):
                    continue
                if any((emp.id, d, s) in self.freeze.cards for d, s in weekend):
                    continue
                marked = [(d, s) for d, s in sorted(weekend) if self._marked(emp.id, [(d, s)])]
                weekend_break = self._new_break(f'weekend_break_e{emp.id}') if marked else None
                for d, s in weekend:
                    variable = self.shift_vars[(emp.id, d, s)]
                    if (d, s) in marked:
                        self.model.Add(variable <= weekend_break)
                    else:
                        self.model.Add(variable == 0)

    def _add_rest_around_edited_cards(self) -> None:
        """
        Keeps the employee's other shifts MIN_REST away from a frozen card's own hours (e.g. one worked
        long). Only for pairs the shifts' hours allow: the others are in the rules already, so a break
        isn't counted twice.
        """
        employee_ids = {emp.id for emp in self.employees}
        for (emp_id, d, s), span in frozen_spans(self.freeze, self.timings).items():
            own = (self.timings[s].start, self.timings[s].end)
            if emp_id not in employee_ids or span == own or not 0 <= d < self.num_days:
                continue
            # A card is under 24 hours and starts by 03:59 the next day, so 3 days apart is always enough rest
            for other_day in range(max(0, d - 2), min(self.num_days, d + 3)):
                same_day = other_day == d
                if same_day and emp_id not in self.double_ok:
                    continue  # The daily limit keeps the day to one shift
                for other, timing in self.timings.items():
                    regular = (timing.start, timing.end)
                    if (same_day and other == s) or rest_between(d, own, other_day, regular) < shift_timing.MIN_REST:
                        continue
                    if rest_between(d, span, other_day, regular) < shift_timing.MIN_REST:
                        pair = sorted([(d, s), (other_day, other)])
                        self._add_rest_pair(emp_id, *pair, not same_day or self.marks_per_day[(emp_id, d)] > 1)

    def _add_rest_pair(
        self, emp_id: int, first: Tuple[int, int], second: Tuple[int, int], marks_may_break: bool = True,
    ) -> None:
        """
        Not both of two (day_idx, shift_id) less than MIN_REST apart. Skipped when both are frozen
        cards (they stay as they are); when both are must_work mark cells (and marks_may_break), the
        marks win: a break variable lets both be worked.
        """
        cells = [(emp_id, d, s) for d, s in (first, second)]
        if set(cells) <= self.freeze.cards.keys():
            return
        both = sum(self.shift_vars[cell] for cell in cells)
        if marks_may_break and self._marked(emp_id, (first, second)):
            name = f'rest_break_e{emp_id}_d{first[0]}_s{first[1]}_d{second[0]}_s{second[1]}'
            self.model.Add(both <= 1 + self._new_break(name))
        else:
            self.model.Add(both <= 1)

    def _limit_streak(self, emp_id: int, work_days_vars: list, history: int) -> None:
        """
        At most MAX_WORK_STREAK work days in a row, counting the `history` days worked right before
        the week. Each run of MAX_WORK_STREAK + 1 days that ends inside the week needs a day off; its
        days inside the week are the week's first `length` days, from the shortest run (the most
        history) to the run of the week's own days.

        A window with a day off breaks every longer one too, so only the shortest is added, unless
        every day of it has a must_work mark: then the marks win (a break variable, usable only while
        a marked shift is worked on each of those days) and the next longer window is added as well,
        so the run isn't made longer than the marks. When frozen cards fill the window, they stay and
        the streak isn't made longer: the next day without one is off.
        """
        run = shift_timing.MAX_WORK_STREAK + 1
        frozen_days = [self.frozen_per_day[(emp_id, d)] > 0 for d in range(self.num_days)]
        for length in range(run - min(history, run - 1), min(run, self.num_days) + 1):
            window = work_days_vars[:length]
            if all(frozen_days[:length]):
                next_open = next((d for d in range(length, self.num_days) if not frozen_days[d]), None)
                if next_open is not None:
                    self.model.Add(work_days_vars[next_open] == 0)
                return
            if not all(self.marks_per_day[(emp_id, d)] for d in range(length)):
                self.model.Add(sum(window) < length)
                return
            streak_break = self._new_break(f'streak_break_e{emp_id}_n{length}')
            for d in range(length):
                self.model.Add(streak_break <= sum(self._marked_shift_worked(emp_id, d)))
            self.model.Add(sum(window) <= length - 1 + streak_break)

    def _get_objective_terms(self, employee_settings, employee_states, weekly_constraints=None):
        objective_terms = []

        # All weights from the DB model (LocationWeights), with fallback defaults
        w = {name.upper(): value for name, value in resolve_weights(self.weights).items()}

        for emp in self.employees:
            state = employee_states.get(emp.id)
            settings = employee_settings.get(emp.id)

            # This employee's short-rest and nights-in-a-row weights: the location's, scaled by their
            # preference level (0 for 'dont_care', so those penalties are left out entirely)
            personal = {
                weight_name.upper(): personal_weight(w[weight_name.upper()], getattr(settings, pref_attr, None))
                for pref_attr, weight_name in PERSONAL_WEIGHTS
            }
            rest_w = personal['REST_GAP']
            rest_pair_w = personal['TWO_REST_GAPS']
            pair_w = personal['TWO_CONSECUTIVE_NIGHTS']
            triple_w = personal['CONSECUTIVE_NIGHTS']

            # 1. Short rest: MIN_REST to SHORT_REST between two shifts (e.g. evening, then the next morning)
            if rest_w > 0:
                for first, second, offset in self.rest.soft:
                    for d in range(self.num_days - offset):
                        short_rest = self._all_of(
                            [self.shift_vars[(emp.id, d, first)], self.shift_vars[(emp.id, d + offset, second)]],
                            f'short_rest_e{emp.id}_d{d}_s{first}_s{second}',
                        )
                        objective_terms.append(short_rest * rest_w)

                # The same across the week boundary (the shorter gaps are blocked in the hard rules)
                for d, shift_id, rest in self._rest_after_last_week(state):
                    if rest >= shift_timing.MIN_REST:
                        objective_terms.append(self.shift_vars[(emp.id, d, shift_id)] * rest_w)

            # 1a. A short rest between 2 shifts of one work day: the location's rest_gap as is at 'normal'
            # (not scaled by rest_gap_pref), nothing at 'dont_care'
            if self.double_ok.get(emp.id) == DoubleShiftPreference.NORMAL and w['REST_GAP'] > 0:
                for first, second, _ in self.rest.same_day_soft:
                    for d in range(self.num_days):
                        short_rest = self._all_of(
                            [self.shift_vars[(emp.id, d, first)], self.shift_vars[(emp.id, d, second)]],
                            f'same_day_rest_e{emp.id}_d{d}_s{first}_s{second}',
                        )
                        objective_terms.append(short_rest * w['REST_GAP'])

            # 1b. 2 short rests in a row (e.g. night, evening, then morning): a penalty per pair (TWO_REST_GAPS),
            # on top of the rest_gap for each. Includes pairs that start last week
            if rest_pair_w > 0:
                for index, pair in enumerate(self._short_rest_pairs(emp.id, state)):
                    is_pair = pair[0] if len(pair) == 1 else self._all_of(pair, f'short_rest_pair_e{emp.id}_{index}')
                    objective_terms.append(is_pair * rest_pair_w)

            if settings:
                # 2. Target Shifts Delta calculation
                target = weekly_target(settings)

                all_emp_shifts = [self.shift_vars[(emp.id, d, s.id)] for d in range(self.num_days) for s in self.shifts]
                total_worked = sum(all_emp_shifts)

                # Wide enough for any week (a frozen one, or one where the employee gets nothing), so
                # the bound itself can't make the model infeasible
                most_shifts = self._most_shifts(emp.id)
                delta = self.model.NewIntVar(0, most_shifts + abs(target), f'delta_target_e{emp.id}')
                self.model.Add(total_worked - target <= delta)
                self.model.Add(target - total_worked <= delta)
                objective_terms.append(delta * w['TARGET_SHIFTS'])

                # 3. Shift category limits (min/max mornings, evenings, nights), over every shift of the
                # category; skipped when the location has none, so they can't add a constant penalty
                for category, min_attr, max_attr in CATEGORY_LIMITS:
                    shift_ids = self.shifts_by_category[category]
                    if not shift_ids:
                        continue
                    worked = sum(self.shift_vars[(emp.id, d, s)] for d in range(self.num_days) for s in shift_ids)
                    # Negative limits (the API doesn't reject them) are read as 0
                    max_value = getattr(settings, max_attr)
                    if max_value is not None:
                        excess = self.model.NewIntVar(0, most_shifts, f'{max_attr}_excess_e{emp.id}')
                        self.model.Add(worked <= max(max_value, 0) + excess)
                        objective_terms.append(excess * w[max_attr.upper()])
                    min_value = getattr(settings, min_attr)
                    if min_value is not None:
                        shortage = self.model.NewIntVar(0, max(min_value, 0), f'{min_attr}_shortage_e{emp.id}')
                        self.model.Add(worked + shortage >= min_value)
                        objective_terms.append(shortage * w[min_attr.upper()])

            # 4. Nights in a row, of any night shift: a penalty per pair (pair_w, from TWO_CONSECUTIVE_NIGHTS)
            # and per run of 3 (triple_w, from CONSECUTIVE_NIGHTS). They stack, so 3 nights cost 2 pairs + 1 run of 3
            if self.shifts_by_category[ShiftCategory.NIGHT] and (pair_w > 0 or triple_w > 0):
                nights = [self._category_on_day(emp.id, d, ShiftCategory.NIGHT) for d in range(self.num_days)]
                trailing = state.trailing_nights if state else 0

                # Pairs: within the week, then last week's last night with this week's first
                if pair_w > 0:
                    for d in range(self.num_days - 1):
                        is_two_nights = self._all_of(nights[d:d + 2], f'2nights_e{emp.id}_d{d}')
                        objective_terms.append(is_two_nights * pair_w)
                    if trailing >= 1 and self.num_days >= 1:
                        objective_terms.append(nights[0] * pair_w)

                if triple_w > 0:
                    # Runs of 3, Part A: Check within the current week
                    for d in range(self.num_days - 2):
                        is_three_nights = self._all_of(nights[d:d + 3], f'3nights_e{emp.id}_d{d}')
                        objective_terms.append(is_three_nights * triple_w)

                    # Runs of 3, Part B: Carry-over from the nights in a row at the end of the previous week
                    if trailing >= 2 and self.num_days >= 1:
                        # The last two nights of last week, then the first night of this week
                        objective_terms.append(nights[0] * triple_w)
                    if trailing >= 1 and self.num_days >= 2:
                        # The last night of last week, then the first two nights of this week
                        is_three_nights = self._all_of(nights[0:2], f'3nights_carryover_e{emp.id}')
                        objective_terms.append(is_three_nights * triple_w)

        # 5. Preferred rows: a penalty when the employee doesn't get one of the row's shifts that day
        # (the daily limit keeps the sum at 0 or 1; the solver drops wishes a frozen card already meets).
        # When 2 a day are allowed, getting 2 of the row's shifts counts once
        for index, constraint in enumerate(weekly_constraints or []):
            if constraint.type != ConstraintType.PREFER_TO:
                continue
            variables = self._mark_variables(constraint)
            if not variables:
                continue
            if len(variables) > 1 and self.daily_limit(constraint.employee_id, constraint.day_idx) > 1:
                got = self.model.NewBoolVar(f'prefer_to_{index}')
                self.model.AddMaxEquality(got, variables)
                objective_terms.append((1 - got) * w['PREFER_TO'])
            else:
                objective_terms.append((1 - sum(variables)) * w['PREFER_TO'])

        # 6. Weekend fairness: weekend shifts pay more, so they are split evenly over the last
        # WEEKEND_FAIRNESS_WEEKS weeks and this one
        objective_terms.extend(self._weekend_fairness_terms(employee_settings, employee_states, w['WEEKEND_FAIRNESS']))

        return objective_terms

    def _weekend_fairness_terms(self, employee_settings, employee_states, base_weight: int) -> list:
        """
        A rising cost per weekend shift (shift_timing.weekend_cells): an employee's k-th weekend shift
        this week costs weight × (their weekend shifts in the previous weeks + k), so the total grows with
        the square of their 4-week count and the cheapest split is the most even one. The weight is the
        location's, scaled by the employee's weekend_pref (0 for very_interested: free, so they take as
        many as the other rules allow). Frozen weekend cards count toward the load; nothing here is hard,
        so a freeze stays feasible.
        History means a new employee, or one back from a vacation, catches up with more weekends for a
        few weeks.
        """
        cells = sorted(shift_timing.weekend_cells(self.timings, self.num_days))
        if not cells or base_weight <= 0:
            return []
        cells_per_day = Counter(d for d, _ in cells)
        terms = []
        for emp in self.employees:
            emp_weight = weekend_weight(base_weight, getattr(employee_settings.get(emp.id), 'weekend_pref', None))
            if emp_weight <= 0:
                continue
            state = employee_states.get(emp.id)
            before = state.weekend_shifts if state else 0
            # One step per weekend shift the daily limits allow; the steps' costs rise, so the
            # minimizer always takes the cheap ones first and no ordering is needed
            most = sum(min(self.daily_limit(emp.id, d), count) for d, count in cells_per_day.items())
            steps = [self.model.NewBoolVar(f'weekend_e{emp.id}_k{k}') for k in range(1, most + 1)]
            self.model.Add(sum(steps) == sum(self.shift_vars[(emp.id, d, s)] for d, s in cells))
            terms.extend(step * (emp_weight * (before + k)) for k, step in enumerate(steps, start=1))
        return terms
