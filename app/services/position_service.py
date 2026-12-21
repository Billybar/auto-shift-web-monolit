# app/services/position_service.py
from typing import List, Optional, Sequence, Set

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.constants import DEFAULT_POSITION_COLOR, DEFAULT_POSITION_NAME
from app.core.enums import ErrorCode, PositionRank
from app.core.errors import AppError
from app.core.models import Employee, EmployeePosition, Position


def new_default_position() -> Position:
    """The role a new location starts with (also what existing data was migrated to)."""
    return Position(name=DEFAULT_POSITION_NAME, color=DEFAULT_POSITION_COLOR, sort_order=0, is_active=True)


def get_active_positions(db: Session, location_id: int) -> List[Position]:
    stmt = (
        select(Position)
        .where(Position.location_id == location_id, Position.is_active.is_(True))
        .order_by(Position.sort_order, Position.id)
    )
    return list(db.execute(stmt).scalars().all())


def set_employee_positions(
    db: Session,
    employee: Employee,
    position_ids: Sequence[int],
    primary_position_id: Optional[int],
    other_position_ids: Sequence[int] = (),
) -> None:
    """
    Replaces the employee's active roles with `position_ids` (archived roles stay linked with their
    rank, so restoring one brings it back). Each role gets a rank (PositionRank): the primary must be
    one of the ids, or None for the first one not ranked other (or the first one, which then leaves
    "other", when all are); `other_position_ids` are ranked other and must be ids of the set other than
    a primary sent; every other id is ranked secondary.

    Raises AppError POSITION_INVALID for an id that isn't an active role of the employee's
    location, a primary outside the set, or an "other" id outside the set or equal to the primary.
    Rows are replaced with a Core delete, a flush, then the inserts, so the old primary is gone
    before the new one is written (one primary per employee is a unique index).
    Flushes; the caller commits.
    """
    active_ids = {p.id for p in get_active_positions(db, employee.location_id)}
    requested = list(dict.fromkeys(position_ids))  # dedupe, keep order
    other = set(other_position_ids)
    if primary_position_id is None and requested:
        primary_position_id = next((pid for pid in requested if pid not in other), requested[0])
        other.discard(primary_position_id)
    invalid = [pid for pid in requested if pid not in active_ids]
    if not invalid and primary_position_id is not None and primary_position_id not in requested:
        invalid = [primary_position_id]
    if not invalid:
        invalid = sorted(pid for pid in other if pid not in requested or pid == primary_position_id)
    if invalid:
        raise AppError(
            ErrorCode.POSITION_INVALID,
            "Positions must be active roles of the employee's location, the primary one of them, "
            "and the roles ranked other the rest of them",
            status_code=400,
            params={"position_ids": invalid},
        )

    if active_ids:
        db.execute(delete(EmployeePosition).where(
            EmployeePosition.employee_id == employee.id,
            EmployeePosition.position_id.in_(active_ids),
        ))
    if primary_position_id is not None:
        # An archived role may still be ranked primary; the new primary replaces it
        db.execute(
            update(EmployeePosition)
            .where(EmployeePosition.employee_id == employee.id, EmployeePosition.rank == PositionRank.PRIMARY)
            .values(rank=PositionRank.SECONDARY)
        )
    db.flush()
    db.add_all(
        EmployeePosition(employee_id=employee.id, position_id=pid, rank=_rank(pid, primary_position_id, other))
        for pid in requested
    )
    db.flush()
    db.expire(employee, ["position_links"])


def _rank(position_id: int, primary_position_id: Optional[int], other: Set[int]) -> PositionRank:
    if position_id == primary_position_id:
        return PositionRank.PRIMARY
    return PositionRank.OTHER if position_id in other else PositionRank.SECONDARY


def clear_employee_positions(db: Session, employee: Employee) -> None:
    """Removes every role link (used when the employee moves to another location). Flushes."""
    db.execute(delete(EmployeePosition).where(EmployeePosition.employee_id == employee.id))
    db.flush()
    db.expire(employee, ["position_links"])


def assign_single_position_if_unambiguous(db: Session, employee: Employee) -> None:
    """
    When the location has exactly one active role, an employee without roles gets it as primary,
    so single-role locations work exactly as before roles existed. Flushes.
    """
    active = get_active_positions(db, employee.location_id)
    if len(active) == 1:
        set_employee_positions(db, employee, [active[0].id], active[0].id)


def resolve_primary(
    current_primary_id: Optional[int], position_ids: Sequence[int], primary_position_id: Optional[int]
) -> Optional[int]:
    """
    Primary for an update: as sent, else the current one if still in the set, else None, so
    set_employee_positions picks the first role not ranked other.
    """
    if primary_position_id is not None:
        return primary_position_id
    if current_primary_id in position_ids:
        return current_primary_id
    return None


def resolve_other(
    current_other_ids: Sequence[int],
    position_ids: Sequence[int],
    primary_position_id: Optional[int],
    other_position_ids: Optional[Sequence[int]],
) -> List[int]:
    """Roles ranked other for an update: as sent, else the current ones still in the set and not the primary."""
    if other_position_ids is not None:
        return list(other_position_ids)
    return [pid for pid in current_other_ids if pid in position_ids and pid != primary_position_id]
