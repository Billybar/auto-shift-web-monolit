# app/services/constraint_group_service.py
"""
Constraint groups: the rows of the constraints board. Each shift belongs to one group, and a
group may hold several shifts that employees mark together. WeeklyConstraint rows point at a group.

Regrouping is retroactive, since constraints are read through the group's current shifts. Merge
and split keep every submitted row: nothing here deletes a WeeklyConstraint. Long-shift marks
(WeeklyLongShift, EmployeeDefaultLongShift) follow the constraints.
"""
from dataclasses import dataclass
from typing import List, Type, Union

from sqlalchemy import exists, select
from sqlalchemy.orm import Session, selectinload

from app.core import shift_timing
from app.core.models import (
    ConstraintGroup, EmployeeDefaultConstraint, EmployeeDefaultLongShift, ShiftDefinition, WeeklyConstraint,
    WeeklyLongShift,
)

LongMark = Union[WeeklyLongShift, EmployeeDefaultLongShift]


@dataclass(frozen=True)
class MergeResult:
    # Rows moved from the source group into the target
    moved: int
    # Rows left in the emptied source group, because the target already had a row on that (employee, date)
    conflicts: int


def create_group_for(shift: ShiftDefinition) -> ConstraintGroup:
    """
    Gives a new shift its own unnamed group (its own board row). The shift needs its location_id;
    the group is saved with it.
    """
    group = ConstraintGroup(location_id=shift.location_id)
    shift.constraint_group = group
    return group


def list_groups(db: Session, location_id: int) -> List[ConstraintGroup]:
    """
    The location's groups that have shifts, in the order of the work day of their first shift.
    Groups without shifts are history only and are left out.
    """
    groups = db.execute(
        select(ConstraintGroup)
        .options(selectinload(ConstraintGroup.shifts))
        .where(ConstraintGroup.location_id == location_id)
    ).scalars().all()
    groups = [g for g in groups if g.shifts]
    return sorted(groups, key=lambda g: (min(shift_timing.display_key(s) for s in g.shifts), g.id))


def sorted_shift_ids(group: ConstraintGroup) -> List[int]:
    """The group's shifts, in the order of the work day."""
    return [s.id for s in sorted(group.shifts, key=shift_timing.display_key)]


def merge(db: Session, target: ConstraintGroup, source: ConstraintGroup) -> MergeResult:
    """
    Moves the source group's shifts and constraint rows into the target (both in one location).
    Where the target already has a row for the same (employee, date), the target's row wins and
    the source's row stays in the emptied source group as history. Default constraints move the
    same way, except that a conflicting source default is dropped (a template isn't history).
    Long-shift marks move too; one the target already has is the same mark, so the source's is dropped.
    The source group is deleted when nothing is left in it. Flushes; the caller commits.
    """
    for shift in list(source.shifts):
        shift.constraint_group = target

    taken = set(db.execute(
        select(WeeklyConstraint.employee_id, WeeklyConstraint.date).where(WeeklyConstraint.group_id == target.id)
    ).tuples().all())
    source_rows = db.execute(select(WeeklyConstraint).where(WeeklyConstraint.group_id == source.id)).scalars().all()
    moved = conflicts = 0
    for row in source_rows:
        if (row.employee_id, row.date) in taken:
            conflicts += 1
        else:
            row.group_id = target.id
            moved += 1

    # Default constraints are a template, not history: they move too, and where the target already
    # has one on the same (employee, day of week), the target's wins and the source's is dropped
    taken_defaults = set(db.execute(
        select(EmployeeDefaultConstraint.employee_id, EmployeeDefaultConstraint.day_of_week)
        .where(EmployeeDefaultConstraint.group_id == target.id)
    ).tuples().all())
    for item in db.execute(
        select(EmployeeDefaultConstraint).where(EmployeeDefaultConstraint.group_id == source.id)
    ).scalars().all():
        if (item.employee_id, item.day_of_week) in taken_defaults:
            db.delete(item)
        else:
            item.group_id = target.id

    _move_long_marks(db, WeeklyLongShift, "date", source.id, target.id)
    _move_long_marks(db, EmployeeDefaultLongShift, "day_of_week", source.id, target.id)
    db.flush()

    if not conflicts:
        db.delete(source)
        db.flush()
    return MergeResult(moved=moved, conflicts=conflicts)


def _move_long_marks(
    db: Session, model: Type[LongMark], slot: str, source_id: int, target_id: int
) -> None:
    """Moves a group's long-shift marks to another group; slot is the column that places a mark in the week."""
    column = getattr(model, slot)
    taken = set(db.execute(select(model.employee_id, column).where(model.group_id == target_id)).tuples().all())
    for mark in db.execute(select(model).where(model.group_id == source_id)).scalars().all():
        if (mark.employee_id, getattr(mark, slot)) in taken:
            db.delete(mark)
        else:
            mark.group_id = target_id


def split(db: Session, group: ConstraintGroup, shift: ShiftDefinition) -> ConstraintGroup:
    """
    Moves one shift of the group into a new unnamed group of its own. The group's constraint rows,
    default constraints and long-shift marks are copied to the new group, so the shift keeps the
    availability already submitted for it.
    Flushes; the caller commits.
    """
    new_group = create_group_for(shift)
    db.flush()
    rows = db.execute(select(WeeklyConstraint).where(WeeklyConstraint.group_id == group.id)).scalars().all()
    db.add_all(
        WeeklyConstraint(
            employee_id=row.employee_id, group_id=new_group.id, date=row.date, constraint_type=row.constraint_type,
        )
        for row in rows
    )
    defaults = db.execute(
        select(EmployeeDefaultConstraint).where(EmployeeDefaultConstraint.group_id == group.id)
    ).scalars().all()
    db.add_all(
        EmployeeDefaultConstraint(
            employee_id=item.employee_id, group_id=new_group.id, day_of_week=item.day_of_week,
            constraint_type=item.constraint_type,
        )
        for item in defaults
    )
    long_marks = db.execute(select(WeeklyLongShift).where(WeeklyLongShift.group_id == group.id)).scalars().all()
    db.add_all(
        WeeklyLongShift(employee_id=mark.employee_id, group_id=new_group.id, date=mark.date) for mark in long_marks
    )
    default_long_marks = db.execute(
        select(EmployeeDefaultLongShift).where(EmployeeDefaultLongShift.group_id == group.id)
    ).scalars().all()
    db.add_all(
        EmployeeDefaultLongShift(employee_id=mark.employee_id, group_id=new_group.id, day_of_week=mark.day_of_week)
        for mark in default_long_marks
    )
    db.flush()
    db.expire(group, ["shifts"])
    return new_group


def drop_if_unused(db: Session, group_id: int) -> None:
    """Deletes a group left with no shifts and no constraint rows (a group with history is kept). Flushes."""
    has_shifts = db.execute(select(exists().where(ShiftDefinition.constraint_group_id == group_id))).scalar()
    has_rows = db.execute(select(exists().where(WeeklyConstraint.group_id == group_id))).scalar()
    if has_shifts or has_rows:
        return
    group = db.get(ConstraintGroup, group_id)
    if group is not None:
        db.delete(group)
        db.flush()
