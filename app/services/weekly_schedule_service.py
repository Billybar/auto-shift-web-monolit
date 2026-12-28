import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple

from pydantic import TypeAdapter
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core import config, models, schemas, shift_timing
from app.core.constants import DEFAULT_LOCATION_WEIGHTS
from app.core.enums import ErrorCode, ShiftCategory
from app.core.errors import AppError
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.inputs import EngineAssignment, FreezeInput, LocationRulesInput, WeeklyConstraintInput
from app.engine.schedule_checker import CheckIssue, Placement, check_schedule
from app.engine.solver import ShiftOptimizer
from app.services import assignment_sync_service, default_constraints_service, shift_demand_service

logger = logging.getLogger(__name__)


def _days_back(dates: Set[date], last_day: date, first_day: date) -> int:
    """How many days in a row, counted back from last_day and not before first_day, are in `dates`."""
    count = 0
    day = last_day
    while day >= first_day and day in dates:
        count += 1
        day -= timedelta(days=1)
    return count


def _trailing_short_rests(spans: Sequence[Tuple[int, int]]) -> int:
    """
    How many gaps in a row, counted back from the last of `spans` ((start, end) sorted by start),
    are shorter than SHORT_REST.
    """
    count = 0
    for (_, prev_end), (next_start, _) in zip(reversed(spans[:-1]), reversed(spans[1:])):
        if next_start - prev_end >= shift_timing.SHORT_REST:
            break
        count += 1
    return count


def _weekend_history(db: Session, location_id: int, start_date: date) -> Dict[int, Tuple[int, int]]:
    """
    employee_id -> (weekend_streak, weekend_shifts), from the real assignments before start_date:
    - weekend_streak: weekends in a row worked up to the last weekend before start_date, capped at
      MAX_WEEKEND_STREAK. A weekend counts when the employee had any weekend shift in it.
    - weekend_shifts: the weekend shifts worked in the WEEKEND_FAIRNESS_WEEKS weeks before start_date.
    Weekend shifts are read by their hours (shift_timing.is_weekend_shift); a shift with invalid hours
    is skipped. Employees with neither are left out.
    """
    fairness_start = start_date - timedelta(days=7 * shift_timing.WEEKEND_FAIRNESS_WEEKS)
    history_start = start_date - timedelta(
        days=7 * max(shift_timing.MAX_WEEKEND_STREAK, shift_timing.WEEKEND_FAIRNESS_WEEKS)
    )
    rows = db.execute(
        select(models.Assignment).options(joinedload(models.Assignment.shift_def)).where(
            models.Assignment.location_id == location_id,
            models.Assignment.date >= history_start,
            models.Assignment.date < start_date,
        )
    ).scalars().all()

    # employee_id -> the weekends worked, each keyed by its Saturday
    worked: Dict[int, Set[date]] = {}
    # employee_id -> weekend shifts in the fairness window
    counts: Dict[int, int] = {}
    for a in rows:
        weekday = shift_demand_service.system_day_of_week(a.date)
        if weekday not in (shift_timing.FRIDAY, shift_timing.SATURDAY):
            continue
        timing = shift_timing.try_timing(a.shift_def)
        if timing is None or not shift_timing.is_weekend_shift(weekday, timing.category):
            continue
        saturday = a.date + timedelta(days=shift_timing.SATURDAY - weekday)
        worked.setdefault(a.employee_id, set()).add(saturday)
        if a.date >= fairness_start:
            counts[a.employee_id] = counts.get(a.employee_id, 0) + 1

    # The last Saturday before start_date
    last_saturday = start_date - timedelta(
        days=(shift_demand_service.system_day_of_week(start_date) - shift_timing.SATURDAY - 1) % 7 + 1
    )
    history: Dict[int, Tuple[int, int]] = {}
    for emp_id, saturdays in worked.items():
        streak = 0
        while streak < shift_timing.MAX_WEEKEND_STREAK and last_saturday - timedelta(days=7 * streak) in saturdays:
            streak += 1
        if streak or counts.get(emp_id):
            history[emp_id] = (streak, counts.get(emp_id, 0))
    return history


def calculate_historical_states(db: Session, location_id: int, start_date: date) -> Dict[int, EmployeeHistoricalState]:
    """
    Calculates the historical state of all employees in a given location from the 7 days
    preceding the start_date: the streak of worked days, the nights worked in a row at the end,
    the short rests in a row at the end, when their last shift ended, and their shifts per role.
    Read from the shifts' hours, not their names; a card's own start/end time (when set, e.g. one
    worked long) gives when it started and ended.
    The weekends worked in a row and the weekend shifts of the previous weeks come from _weekend_history.
    Raises InvalidShiftHours for a shift whose hours are invalid.
    """
    history_start = start_date - timedelta(days=7)
    history_end = start_date - timedelta(days=1)

    stmt = select(models.Assignment).options(
        joinedload(models.Assignment.shift_def)
    ).where(
        models.Assignment.location_id == location_id,
        models.Assignment.date >= history_start,
        models.Assignment.date <= history_end
    )
    assignments = db.execute(stmt).scalars().all()
    timings = shift_timing.build_timings({a.shift_def for a in assignments})

    emp_assignments: Dict[int, List[models.Assignment]] = {}
    for assignment in assignments:
        emp_assignments.setdefault(assignment.employee_id, []).append(assignment)

    def span_of(a: models.Assignment) -> Tuple[int, int]:
        """(start, end) in minutes from 00:00 of start_date, so a Saturday night shift ending at 07:00 ends at +420."""
        start, end = shift_timing.placement_span(timings[a.shift_id], a.start_time, a.end_time)
        offset = (a.date - start_date).days * shift_timing.MINUTES_PER_DAY
        return offset + start, offset + end

    states: Dict[int, EmployeeHistoricalState] = {}

    for emp_id, worked in emp_assignments.items():
        worked_dates = {a.date for a in worked}
        night_dates = {a.date for a in worked if timings[a.shift_id].category == ShiftCategory.NIGHT}
        spans = sorted(span_of(a) for a in worked)

        states[emp_id] = EmployeeHistoricalState(
            employee_id=emp_id,
            history_streak=_days_back(worked_dates, history_end, history_start),
            trailing_nights=_days_back(night_dates, history_end, history_start),
            trailing_short_rests=_trailing_short_rests(spans),
            last_shift_end=max(end for _, end in spans),
            last_week_positions=dict(Counter(a.position_id for a in worked)),
        )

    for emp_id, (streak, weekend_shifts) in _weekend_history(db, location_id, start_date).items():
        state = states.setdefault(emp_id, EmployeeHistoricalState(employee_id=emp_id))
        state.weekend_streak = streak
        state.weekend_shifts = weekend_shifts

    return states

NUM_DAYS = 7


@dataclass
class WeekInputs:
    """Everything the engine (and the schedule checker) reads for one week of a location."""
    employees: List[models.Employee]
    shifts: List[models.ShiftDefinition]
    weights: models.LocationWeights
    # (shift_id, day_idx, position_id) -> required employees
    demand: Dict[Tuple[int, int, int], int]
    employee_positions: Dict[int, Set[int]]
    primary_position: Dict[int, int]
    # employee_id -> their active roles ranked other (PositionRank.OTHER)
    other_positions: Dict[int, Set[int]]
    settings: Dict[int, models.EmployeeSettings]
    weekly_constraints: List[WeeklyConstraintInput]
    states: Dict[int, EmployeeHistoricalState]
    # The location's hard rules; the solver and the checker both read this one
    rules: LocationRulesInput
    # (employee_id, day_idx, shift_id) of the long-shift marks; empty unless the run may use them
    long_cells: FrozenSet[Tuple[int, int, int]] = field(default_factory=frozenset)


def _load_week_inputs(
    db: Session,
    location_id: int,
    start_date: date,
    extra_employee_ids: Iterable[int] = (),
    require_staff: bool = True,
    use_long_shifts: bool = False,
) -> WeekInputs:
    """
    Loads the week's inputs for the location's active employees, plus `extra_employee_ids`
    (employees who left but are still on the board).
    With require_staff, raises SCHEDULE_NO_ACTIVE_EMPLOYEES / SCHEDULE_NO_STAFFABLE_EMPLOYEES when
    there is no one to schedule. Raises SHIFT_INVALID_HOURS for a shift with invalid hours.
    use_long_shifts loads the employees' long-shift marks too (long_cells).
    """
    end_date = start_date + timedelta(days=NUM_DAYS - 1)

    location = db.execute(select(models.Location).where(models.Location.id == location_id)).scalar_one_or_none()
    if not location:
        raise AppError(ErrorCode.LOCATION_NOT_FOUND, f"Location with ID {location_id} not found", status_code=404)

    # Active employees with their settings and roles
    extra_ids = set(extra_employee_ids)
    wanted = and_(models.Employee.location_id == location_id, models.Employee.is_active == True)
    stmt_emp = (
        select(models.Employee)
        .options(selectinload(models.Employee.settings), selectinload(models.Employee.position_links))
        .where(or_(wanted, models.Employee.id.in_(extra_ids)) if extra_ids else wanted)
    )
    employees = list(db.execute(stmt_emp).scalars().all())
    if require_staff and not employees:
        raise AppError(
            ErrorCode.SCHEDULE_NO_ACTIVE_EMPLOYEES,
            "No active employees found for this location",
            status_code=409,
        )

    # Archived roles are ignored: no demand, and an employee can't be placed in them
    active_position_ids = set(db.execute(
        select(models.Position.id).where(models.Position.location_id == location_id, models.Position.is_active.is_(True))
    ).scalars().all())
    employee_positions: Dict[int, Set[int]] = {}
    primary_position: Dict[int, int] = {}
    other_positions: Dict[int, Set[int]] = {}
    for emp in employees:
        employee_positions[emp.id] = {link.position_id for link in emp.position_links if link.position_id in active_position_ids}
        if emp.primary_position_id in active_position_ids:
            primary_position[emp.id] = emp.primary_position_id
        other = {pid for pid in emp.other_position_ids if pid in active_position_ids}
        if other:
            other_positions[emp.id] = other
    if require_staff and not any(employee_positions.values()):
        raise AppError(
            ErrorCode.SCHEDULE_NO_STAFFABLE_EMPLOYEES,
            "No active employee holds an active role in this location",
            status_code=409,
        )

    # Shifts in the order of the work day; the rules read their hours, not their order
    shifts = sorted(
        db.execute(
            select(models.ShiftDefinition).where(models.ShiftDefinition.location_id == location_id)
        ).scalars().all(),
        key=shift_timing.display_key,
    )
    # Every rule reads the shifts' hours, so a shift with invalid hours stops the run before the
    # solver; the carryover from the previous week reads them too
    try:
        shift_timing.build_timings(shifts)
        calculated_states = calculate_historical_states(db, location_id, start_date)
    except shift_timing.InvalidShiftHours as e:
        raise AppError(
            ErrorCode.SHIFT_INVALID_HOURS,
            f"Shift {e.shift_id} has invalid hours; set an HH:MM start and end time that differ",
            status_code=409,
            params={"shift_id": e.shift_id, "shift_name": e.shift_name},
        ) from e

    demand_map = shift_demand_service.resolve_demand(db, location_id, start_date, end_date)
    demand = {(s_id, (d - start_date).days, p_id): cell.required for (s_id, d, p_id), cell in demand_map.items()}

    weights = db.execute(
        select(models.LocationWeights).where(models.LocationWeights.location_id == location_id)
    ).scalar_one_or_none()
    if not weights:
        # Every location created through the API has a row; this covers locations inserted directly (e.g. seed)
        logger.warning(f"No weights row for location {location_id}, using the default weights")
        weights = models.LocationWeights(location_id=location_id, **DEFAULT_LOCATION_WEIGHTS)

    rules = _location_rules(db, location_id)

    emp_settings_dict = {emp.id: emp.settings for emp in employees if emp.settings is not None}

    # --- Weekly Constraints (employee requests/blocks), as day indexes (0-6) for OR-Tools ---
    # Saved marks of submitted weeks, and the employee's defaults for weeks they haven't submitted
    emp_ids = [e.id for e in employees]
    db_constraints, using_defaults = default_constraints_service.effective_constraints(db, emp_ids, start_date, end_date)
    # Each row covers a constraints-board row: expand it to the group's current shifts in this location
    shifts_by_group: Dict[int, List[int]] = {}
    for s in shifts:
        shifts_by_group.setdefault(s.constraint_group_id, []).append(s.id)
    weekly_constraints = [
        WeeklyConstraintInput(
            employee_id=c.employee_id,
            day_idx=(c.date - start_date).days,
            shift_ids=tuple(shifts_by_group[c.group_id]),
            type=c.constraint_type,
        )
        for c in db_constraints
        # A group without shifts here (kept as history, or the employee moved location) applies to nothing
        if c.group_id in shifts_by_group
    ]

    # --- Long-shift marks: consent only, so they reach the engine only when the run asks for them ---
    long_cells: FrozenSet[Tuple[int, int, int]] = frozenset()
    if use_long_shifts:
        long_marks = default_constraints_service.effective_long_shifts(
            db, emp_ids, start_date, end_date, db_constraints, using_defaults,
        )
        long_cells = frozenset(
            (mark.employee_id, (mark.date - start_date).days, shift_id)
            for mark in long_marks for shift_id in shifts_by_group.get(mark.group_id, ())
        )

    # --- Employee States (carryover from the previous week, calculated above) ---
    employee_states_dict = {
        emp.id: calculated_states.get(emp.id) or EmployeeHistoricalState(employee_id=emp.id) for emp in employees
    }

    return WeekInputs(
        employees=employees,
        shifts=shifts,
        weights=weights,
        demand=demand,
        employee_positions=employee_positions,
        primary_position=primary_position,
        other_positions=other_positions,
        settings=emp_settings_dict,
        weekly_constraints=weekly_constraints,
        states=employee_states_dict,
        rules=rules,
        long_cells=long_cells,
    )


def _location_rules(db: Session, location_id: int) -> LocationRulesInput:
    """The location's hard rules as the engine's input; the defaults when it has no row."""
    row = db.execute(
        select(models.LocationRules).where(models.LocationRules.location_id == location_id)
    ).scalar_one_or_none()
    if row is None:
        return LocationRulesInput()
    return LocationRulesInput(
        work_streak_scope=row.work_streak_scope,
        limit_weekend_streak=row.limit_weekend_streak,
    )


def validate_board(
    db: Session, location_id: int, start_date: date, items: Sequence[schemas.AssignmentCreate]
) -> Dict[assignment_sync_service.AssignmentKey, models.Assignment]:
    """
    Raises SyncValidationError for a week's board Smart Sync would reject. Returns the week's saved
    rows by (employee_id, shift_id, date).
    """
    end_date = start_date + timedelta(days=NUM_DAYS - 1)
    existing = db.execute(
        select(models.Assignment).where(
            models.Assignment.location_id == location_id,
            models.Assignment.date >= start_date,
            models.Assignment.date <= end_date,
        )
    ).scalars().all()
    existing_map = {(a.employee_id, a.shift_id, a.date): a for a in existing}
    assignment_sync_service.validate_items(db, location_id, start_date, end_date, items, existing_map)
    return existing_map


def _freeze_input(freeze: schemas.AutoScheduleFreeze, start_date: date) -> Optional[FreezeInput]:
    """The request's freeze as the engine reads it (dates become day indexes), or None when it freezes nothing."""
    if not (freeze.rows or freeze.dates or freeze.employee_ids or freeze.cards):
        return None
    return FreezeInput(
        board=tuple(
            EngineAssignment(
                a.employee_id, a.shift_id, a.position_id, (a.date - start_date).days, a.start_time, a.end_time,
            )
            for a in freeze.assignments
        ),
        rows=frozenset((r.shift_id, r.position_id) for r in freeze.rows),
        days=frozenset((d - start_date).days for d in freeze.dates),
        employee_ids=frozenset(freeze.employee_ids),
        single_cards=frozenset((c.employee_id, (c.date - start_date).days, c.shift_id) for c in freeze.cards),
    )


def generate_weekly_schedule(
    db: Session,
    location_id: int,
    start_date: date,
    freeze: Optional[schemas.AutoScheduleFreeze] = None,
    use_long_shifts: bool = False,
) -> schemas.AutoScheduleResponse:
    """
    Orchestrates the schedule process:
    1. Fetch data from DB
    2. Run Solver
    3. Return the draft (nothing is saved; the client saves it through Smart Sync)

    With a freeze, its frozen cards come back in the draft as sent and the engine schedules the
    rest around them. Raises SyncValidationError when its board is one Smart Sync would reject.

    With use_long_shifts, a slot that would stay empty may be covered by two employees who agreed to
    a long shift: their cards come back with 12-hour times, and the slot in long_covers.
    """
    num_days = NUM_DAYS

    # --- 1. Fetch Data ---
    frozen: Optional[FreezeInput] = None
    if freeze is not None:
        validate_board(db, location_id, start_date, freeze.assignments)
        frozen = _freeze_input(freeze, start_date)
    inputs = _load_week_inputs(db, location_id, start_date, use_long_shifts=use_long_shifts)

    # --- 2. Run Engine ---
    logger.info(f"Starting optimization for location {location_id} with {len(inputs.employees)} employees")
    optimizer = ShiftOptimizer(
        employees=inputs.employees,
        shifts=inputs.shifts,
        weights=inputs.weights,
        demand=inputs.demand,
        employee_positions=inputs.employee_positions,
        primary_position=inputs.primary_position,
        other_positions=inputs.other_positions,
        weekly_constraints=inputs.weekly_constraints,
        num_days=num_days,
        max_time_seconds=config.SOLVER_MAX_SECONDS,
        num_workers=config.SOLVER_NUM_WORKERS,
        freeze=frozen,
        rules=inputs.rules,
        long_cells=inputs.long_cells,
    )
    result = optimizer.solve(inputs.settings, inputs.states)
    logger.info(
        f"Optimization finished: {result.status}, penalty {result.penalty}, "
        f"unfilled slots {sum(u.missing for u in result.unfilled)}, covered by long shifts {len(result.long_covers)}"
    )

    # --- 3. Map the result ---
    def day(idx: int) -> date:
        return start_date + timedelta(days=idx)

    def draft_row(a: EngineAssignment) -> schemas.DraftAssignment:
        return schemas.DraftAssignment(
            location_id=location_id,
            employee_id=a.employee_id,
            shift_id=a.shift_id,
            position_id=a.position_id,
            date=day(a.day_idx),
            start_time=a.start_time,
            end_time=a.end_time,
        )

    warnings: List[schemas.AutoScheduleWarning] = [
        schemas.EmployeeSkippedWarning(employee_id=emp_id) for emp_id in result.skipped_employee_ids
    ]
    warnings += [
        schemas.MustWorkIgnoredWarning(employee_id=i.employee_id, shift_id=i.shift_id, date=day(i.day_idx))
        for i in result.ignored_must_work
    ]
    warnings += [
        schemas.MustWorkFrozenWarning(employee_id=i.employee_id, shift_id=i.shift_id, date=day(i.day_idx))
        for i in result.frozen_must_work
    ]
    warnings += [
        schemas.MinShiftsLoweredWarning(employee_id=m.employee_id, requested=m.requested, applied=m.applied)
        for m in result.lowered_min_shifts
    ]
    if result.lowered_min_shifts and not result.min_shifts_cut_proven:
        warnings.append(schemas.MinShiftsCutUnprovenWarning())
    warnings += [
        schemas.MustWorkOverDemandWarning(
            shift_id=o.shift_id, position_id=o.position_id, date=day(o.day_idx), extra=o.extra,
        )
        for o in sorted(result.overstaffed, key=lambda o: (o.day_idx, o.shift_id, o.position_id))
    ]

    # The rules the draft breaks for must_work marks, as the schedule check reports them
    rule_breaks: List[schemas.ScheduleViolation] = []
    if result.assignments:
        check = check_schedule(
            [
                Placement(a.employee_id, a.shift_id, a.day_idx, a.position_id, a.start_time, a.end_time)
                for a in result.assignments
            ],
            shifts=inputs.shifts,
            demand=inputs.demand,
            employee_positions=inputs.employee_positions,
            weekly_constraints=inputs.weekly_constraints,
            employee_settings=inputs.settings,
            employee_states=inputs.states,
            active_employee_ids=[e.id for e in inputs.employees if e.is_active],
            num_days=num_days,
            rules=inputs.rules,
        )
        for v in check.violations:
            if v.by_must_work:
                rule_breaks.append(_violation_adapter.validate_python(_issue_payload(v, start_date)))
            elif frozen is None:
                # The engine breaks a rule only for must_work marks (or around frozen cards)
                logger.warning(f"Auto-assign draft for location {location_id} breaks {v.code} (employee {v.employee_id})")

    return schemas.AutoScheduleResponse(
        status=result.status,
        failure_reason=result.failure_reason,
        penalty_score=result.penalty,
        draft_assignments=[
            draft_row(a)
            for a in sorted(result.assignments, key=lambda a: (a.day_idx, a.shift_id, a.position_id, a.employee_id))
        ],
        unfilled_slots=[
            schemas.UnfilledSlot(shift_id=u.shift_id, position_id=u.position_id, date=day(u.day_idx), missing=u.missing)
            for u in sorted(result.unfilled, key=lambda u: (u.day_idx, u.shift_id, u.position_id))
        ],
        long_covers=[
            schemas.LongCover(
                shift_id=c.shift_id, position_id=c.position_id, date=day(c.day_idx),
                employee_ids=[c.first[0], c.last[0]],
            )
            for c in sorted(result.long_covers, key=lambda c: (c.day_idx, c.shift_id, c.position_id, c.first, c.last))
        ],
        warnings=warnings,
        rule_breaks=rule_breaks,
    )


_violation_adapter = TypeAdapter(schemas.ScheduleViolation)


def _issue_payload(issue: CheckIssue, start_date: date) -> dict:
    """A checker issue as the fields of its response model (day indexes become dates)."""
    payload = {
        "code": issue.code,
        "employee_id": issue.employee_id,
        "cells": [{"shift_id": s, "date": start_date + timedelta(days=d)} for s, d in issue.cells],
        "shift_ids": list(issue.shift_ids),
        "from_previous_week": issue.from_previous_week,
        "by_must_work": issue.by_must_work,
    }
    if issue.day_idx is not None:
        payload["date"] = start_date + timedelta(days=issue.day_idx)
    for name in ("shift_id", "position_id", "rest_minutes", "days", "count", "limit"):
        value = getattr(issue, name)
        if value is not None:
            payload[name] = value
    return payload


def check_weekly_schedule(
    db: Session, location_id: int, start_date: date, items: Sequence[schemas.AssignmentCreate]
) -> schemas.ScheduleCheckResponse:
    """
    Checks the week's board as sent (unsaved edits included) against the engine's hard rules.
    Writes nothing. Raises SyncValidationError for a payload Smart Sync would reject, and
    SHIFT_INVALID_HOURS for a shift with invalid hours.
    """
    existing_map = validate_board(db, location_id, start_date, items)

    inputs = _load_week_inputs(
        db, location_id, start_date,
        extra_employee_ids={a.employee_id for a in items},
        require_staff=False,
    )

    placements = []
    for a in items:
        position_id = a.position_id
        if position_id is None:
            # Installed mobile builds don't send the role: an existing row keeps its own
            row = existing_map.get((a.employee_id, a.shift_id, a.date))
            position_id = row.position_id if row else None
        placements.append(Placement(
            employee_id=a.employee_id,
            shift_id=a.shift_id,
            day_idx=(a.date - start_date).days,
            position_id=position_id,
            start_time=a.start_time,
            end_time=a.end_time,
        ))

    result = check_schedule(
        placements,
        shifts=inputs.shifts,
        demand=inputs.demand,
        employee_positions=inputs.employee_positions,
        weekly_constraints=inputs.weekly_constraints,
        employee_settings=inputs.settings,
        employee_states=inputs.states,
        active_employee_ids=[e.id for e in inputs.employees if e.is_active and e.location_id == location_id],
        num_days=NUM_DAYS,
        rules=inputs.rules,
    )
    return schemas.ScheduleCheckResponse(
        violations=[_violation_adapter.validate_python(_issue_payload(v, start_date)) for v in result.violations],
        warnings=[schemas.MinShiftsWarning.model_validate(_issue_payload(w, start_date)) for w in result.warnings],
    )
