# app/services/default_constraints_service.py
"""
Default constraints: an employee's recurring "default week" of board marks
(EmployeeDefaultConstraint: board row x day of week).

A week the employee hasn't decided uses the defaults; a decided week uses only its saved
WeeklyConstraint rows. An (employee, week starting Sunday) uses the defaults when all three hold:
1. no WeeklyNote of that week has submitted_at set (saving, importing and publishing set it),
2. the employee has no WeeklyConstraint row on any date of the week (rows written without a
   marker: legacy weeks, seeds, tests), and
3. the week hasn't ended. Weeks from before this feature keep their meaning.

Everything that reads availability goes through effective_constraints, so the board, the solver
and the schedule checker agree.

Long-shift marks (WeeklyLongShift, and EmployeeDefaultLongShift in the default week) follow the same
rule: an employee's consent to work a board row as a 12-hour shift. They live beside the constraints,
so a cell can be both "prefer to" and long, and effective_long_shifts is their only reader. The
engine doesn't use them.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.enums import ConstraintType
from app.core.models import (
    Employee, EmployeeDefaultConstraint, EmployeeDefaultLongShift, ShiftDefinition, WeeklyConstraint, WeeklyLongShift,
    WeeklyNote,
)
from app.services.shift_demand_service import system_day_of_week

# mark_submitted(note=UNSET) leaves the note as it is
UNSET = object()

EmployeeWeek = Tuple[int, date]


@dataclass(frozen=True)
class EffectiveConstraint:
    """One board mark of an employee on a date, saved or taken from the defaults."""
    employee_id: int
    group_id: int
    date: date
    constraint_type: ConstraintType
    # None when the mark comes from the employee's defaults
    row_id: Optional[int] = None


@dataclass(frozen=True)
class EffectiveLongShift:
    """An employee's consent to a long shift on one board row and date, saved or from the defaults."""
    employee_id: int
    group_id: int
    date: date


def week_start_of(on_date: date) -> date:
    """The Sunday starting the week of the date."""
    return on_date - timedelta(days=system_day_of_week(on_date))


def board_group_ids(db: Session, location_id: int) -> Set[int]:
    """The groups (board rows) that hold a shift of the location."""
    return set(db.execute(
        select(ShiftDefinition.constraint_group_id).where(ShiftDefinition.location_id == location_id)
    ).scalars().all())


def mark_submitted(db: Session, employee_ids: Iterable[int], week_start: date, note=UNSET) -> None:
    """
    Marks the employees' week as submitted, so it stops using their defaults. Touches the note
    only when one is passed (None clears it). Doesn't commit.
    """
    employee_ids = sorted(set(employee_ids))
    if not employee_ids:
        return
    now = datetime.now()
    values = [{"employee_id": emp_id, "week_start_date": week_start, "submitted_at": now} for emp_id in employee_ids]
    if note is not UNSET:
        for value in values:
            value["note"] = note
    stmt = pg_insert(WeeklyNote).values(values)
    update = {"submitted_at": stmt.excluded.submitted_at}
    if note is not UNSET:
        update["note"] = stmt.excluded.note
    db.execute(stmt.on_conflict_do_update(index_elements=["employee_id", "week_start_date"], set_=update))


def effective_constraints(
    db: Session,
    employee_ids: Iterable[int],
    start_date: date,
    end_date: date,
) -> Tuple[List[EffectiveConstraint], Set[EmployeeWeek]]:
    """
    The employees' marks in [start_date, end_date]: the saved rows of decided weeks, and the defaults
    spread over the dates of weeks that use them. Also returns the (employee, week start) pairs that
    used the defaults, including those whose defaults are empty.
    """
    employee_ids = sorted(set(employee_ids))
    if not employee_ids or end_date < start_date:
        return [], set()
    today = date.today()

    # Whole weeks: a row anywhere in the week decides it, even outside the requested range
    first_week, last_week = week_start_of(start_date), week_start_of(end_date)
    rows = db.execute(
        select(WeeklyConstraint).where(
            WeeklyConstraint.employee_id.in_(employee_ids),
            WeeklyConstraint.date >= first_week,
            WeeklyConstraint.date <= last_week + timedelta(days=6),
        )
    ).scalars().all()
    submitted: Set[EmployeeWeek] = set(db.execute(
        select(WeeklyNote.employee_id, WeeklyNote.week_start_date).where(
            WeeklyNote.employee_id.in_(employee_ids),
            WeeklyNote.week_start_date >= first_week,
            WeeklyNote.week_start_date <= last_week,
            WeeklyNote.submitted_at.is_not(None),
        )
    ).tuples().all())
    weeks_with_rows = {(row.employee_id, week_start_of(row.date)) for row in rows}

    weeks: List[date] = []
    week = first_week
    while week <= last_week:
        weeks.append(week)
        week += timedelta(days=7)
    using_defaults = {
        (emp_id, week)
        for emp_id in employee_ids
        for week in weeks
        if week + timedelta(days=6) >= today
        and (emp_id, week) not in submitted
        and (emp_id, week) not in weeks_with_rows
    }

    result = [
        EffectiveConstraint(row.employee_id, row.group_id, row.date, row.constraint_type, row.id)
        for row in rows
        if start_date <= row.date <= end_date
    ]

    if using_defaults:
        templates: Dict[int, List[EmployeeDefaultConstraint]] = {}
        for item in db.execute(
            select(EmployeeDefaultConstraint).where(
                EmployeeDefaultConstraint.employee_id.in_({emp_id for emp_id, _ in using_defaults})
            )
        ).scalars().all():
            templates.setdefault(item.employee_id, []).append(item)
        on_date = start_date
        while on_date <= end_date:
            week, day = week_start_of(on_date), system_day_of_week(on_date)
            for emp_id, items in templates.items():
                if (emp_id, week) not in using_defaults:
                    continue
                result.extend(
                    EffectiveConstraint(emp_id, item.group_id, on_date, item.constraint_type)
                    for item in items
                    if item.day_of_week == day
                )
            on_date += timedelta(days=1)

    result.sort(key=lambda c: (c.employee_id, c.date, c.group_id))
    return result, using_defaults


def effective_long_shifts(
    db: Session,
    employee_ids: Iterable[int],
    start_date: date,
    end_date: date,
    marks: Iterable[EffectiveConstraint],
    using_defaults: Set[EmployeeWeek],
) -> List[EffectiveLongShift]:
    """
    The employees' long-shift marks in [start_date, end_date]: the saved rows of decided weeks, and
    the default marks of the weeks that use the defaults. marks and using_defaults are what
    effective_constraints returned for the same employees and dates. A mark on a cell the employee
    cannot work is left out.
    """
    employee_ids = sorted(set(employee_ids))
    if not employee_ids or end_date < start_date:
        return []

    cells: Set[Tuple[int, int, date]] = {
        (emp_id, group_id, on_date)
        for emp_id, group_id, on_date in db.execute(
            select(WeeklyLongShift.employee_id, WeeklyLongShift.group_id, WeeklyLongShift.date).where(
                WeeklyLongShift.employee_id.in_(employee_ids),
                WeeklyLongShift.date >= start_date,
                WeeklyLongShift.date <= end_date,
            )
        ).tuples()
        if (emp_id, week_start_of(on_date)) not in using_defaults
    }

    if using_defaults:
        items = db.execute(
            select(
                EmployeeDefaultLongShift.employee_id,
                EmployeeDefaultLongShift.group_id,
                EmployeeDefaultLongShift.day_of_week,
            ).where(EmployeeDefaultLongShift.employee_id.in_({emp_id for emp_id, _ in using_defaults}))
        ).tuples().all()
        weeks = {week for _, week in using_defaults}
        for emp_id, group_id, day in items:
            for week in weeks:
                on_date = week + timedelta(days=day)
                if (emp_id, week) in using_defaults and start_date <= on_date <= end_date:
                    cells.add((emp_id, group_id, on_date))

    cells -= {
        (mark.employee_id, mark.group_id, mark.date)
        for mark in marks
        if mark.constraint_type == ConstraintType.CANNOT_WORK
    }
    return [
        EffectiveLongShift(emp_id, group_id, on_date)
        for emp_id, group_id, on_date in sorted(cells, key=lambda cell: (cell[0], cell[2], cell[1]))
    ]


def keep_default_long_shifts(db: Session, employee_ids: Iterable[int], week_start: date) -> None:
    """
    Saves the default long-shift marks as rows of the week, for the employees whose week still uses
    the defaults. Call it before anything decides the week (saving marks, mark_submitted) without
    saying what its long shifts are: publishing, an import from a source without them (HTML,
    Mishmarot), or a save from a client that doesn't send them. Doesn't commit.
    """
    employee_ids = set(employee_ids)
    week_end = week_start + timedelta(days=6)
    marks, using_defaults = effective_constraints(db, employee_ids, week_start, week_end)
    on_defaults = {emp_id for emp_id, _ in using_defaults}
    long_shifts = effective_long_shifts(db, on_defaults, week_start, week_end, marks, using_defaults)
    if long_shifts:
        db.execute(pg_insert(WeeklyLongShift).values([
            {"employee_id": mark.employee_id, "group_id": mark.group_id, "date": mark.date} for mark in long_shifts
        ]).on_conflict_do_nothing())


def replace_long_shifts(
    db: Session,
    employee_id: int,
    start_date: date,
    end_date: date,
    board_groups: Set[int],
    wanted: Iterable[Tuple[int, date]],
) -> None:
    """
    Replaces the employee's long-shift marks of the board's groups in [start_date, end_date] with
    wanted: (group_id, date) pairs, already validated. Doesn't commit.
    """
    db.execute(delete(WeeklyLongShift).where(
        WeeklyLongShift.employee_id == employee_id,
        WeeklyLongShift.date >= start_date,
        WeeklyLongShift.date <= end_date,
        WeeklyLongShift.group_id.in_(board_groups),
    ))
    db.add_all(
        WeeklyLongShift(employee_id=employee_id, group_id=group_id, date=on_date)
        for group_id, on_date in sorted(set(wanted))
    )


def get_long_template(db: Session, employee: Employee) -> List[EmployeeDefaultLongShift]:
    """
    The long-shift marks of the employee's default week, on their current board. A mark on a cell
    the defaults say they cannot work is left out.
    """
    groups = board_group_ids(db, employee.location_id)
    blocked = {
        (item.group_id, item.day_of_week)
        for item in get_template(db, employee)
        if item.constraint_type == ConstraintType.CANNOT_WORK
    }
    items = db.execute(
        select(EmployeeDefaultLongShift).where(EmployeeDefaultLongShift.employee_id == employee.id)
    ).scalars().all()
    return sorted(
        (item for item in items if item.group_id in groups and (item.group_id, item.day_of_week) not in blocked),
        key=lambda item: (item.day_of_week, item.group_id),
    )


def get_template(db: Session, employee: Employee) -> List[EmployeeDefaultConstraint]:
    """The employee's defaults on their current board (rows of groups no longer on it are left out)."""
    groups = board_group_ids(db, employee.location_id)
    items = db.execute(
        select(EmployeeDefaultConstraint).where(EmployeeDefaultConstraint.employee_id == employee.id)
    ).scalars().all()
    return sorted(
        (item for item in items if item.group_id in groups),
        key=lambda item: (item.day_of_week, item.group_id),
    )


def replace_template(
    db: Session,
    employee: Employee,
    wanted: Dict[Tuple[int, int], ConstraintType],
    long_shifts: Optional[Iterable[Tuple[int, int]]] = None,
) -> None:
    """
    Replaces the employee's defaults on their current board with wanted: (group_id, day_of_week) ->
    type, already validated, and their default long-shift marks with long_shifts: (group_id,
    day_of_week) pairs (None leaves them as they are). Rows of groups no longer on the board are left
    untouched, as sync does. Flushes; the caller commits.
    """
    groups = board_group_ids(db, employee.location_id)
    existing = {
        (item.group_id, item.day_of_week): item
        for item in db.execute(
            select(EmployeeDefaultConstraint).where(EmployeeDefaultConstraint.employee_id == employee.id)
        ).scalars().all()
        if item.group_id in groups
    }
    for key, item in existing.items():
        if key not in wanted:
            db.delete(item)
        elif item.constraint_type != wanted[key]:
            item.constraint_type = wanted[key]
    db.add_all(
        EmployeeDefaultConstraint(employee_id=employee.id, group_id=group_id, day_of_week=day, constraint_type=c_type)
        for (group_id, day), c_type in wanted.items()
        if (group_id, day) not in existing
    )
    if long_shifts is not None:
        db.execute(delete(EmployeeDefaultLongShift).where(
            EmployeeDefaultLongShift.employee_id == employee.id, EmployeeDefaultLongShift.group_id.in_(groups),
        ))
        db.add_all(
            EmployeeDefaultLongShift(employee_id=employee.id, group_id=group_id, day_of_week=day)
            for group_id, day in sorted(set(long_shifts))
        )
    db.flush()


def freeze_week(db: Session, location_id: int, week_start: date) -> None:
    """
    Publishing a week freezes it: every employee of the location whose week still uses the defaults
    gets them saved as WeeklyConstraint and WeeklyLongShift rows, and the week is marked submitted for every employee of
    the location, so a later change to the defaults leaves the published week as it was.
    A week that has ended never uses defaults, so it gets nothing. Flushes; the caller commits.
    """
    employee_ids = list(db.execute(select(Employee.id).where(Employee.location_id == location_id)).scalars().all())
    if not employee_ids or week_start + timedelta(days=6) < date.today():
        return
    keep_default_long_shifts(db, employee_ids, week_start)
    marks, _ = effective_constraints(db, employee_ids, week_start, week_start + timedelta(days=6))
    db.add_all(
        WeeklyConstraint(
            employee_id=mark.employee_id, group_id=mark.group_id, date=mark.date, constraint_type=mark.constraint_type,
        )
        for mark in marks
        if mark.row_id is None
    )
    mark_submitted(db, employee_ids, week_start)
    db.flush()
