"""
Saved copies of a week's schedule: up to MAX_SCHEDULE_COPIES named boards beside the real one.

A copy is never the real schedule. Nothing here reads or writes Assignment rows except to check a
board the way Smart Sync does; a loaded copy becomes real only when the scheduler saves the board.
Functions flush; the endpoint commits.
"""
import logging
from datetime import date, timedelta
from typing import List, Optional, Set

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core import models, schemas
from app.core.constants import MAX_SCHEDULE_COPIES
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.services.weekly_schedule_service import validate_board

logger = logging.getLogger(__name__)


class CopyNotFound(LookupError):
    """The copy to replace isn't there (the endpoint returns 404)."""


def list_copies(db: Session, location_id: int, week_start_date: date) -> List[models.ScheduleCopy]:
    """The week's copies by slot, with who saved each."""
    return list(db.execute(
        select(models.ScheduleCopy)
        .options(joinedload(models.ScheduleCopy.created_by))
        .where(
            models.ScheduleCopy.location_id == location_id,
            models.ScheduleCopy.week_start_date == week_start_date,
        )
        .order_by(models.ScheduleCopy.slot)
    ).scalars())


def create_copy(db: Session, payload: schemas.ScheduleCopyCreate, user_id: int) -> models.ScheduleCopy:
    """
    Saves the board as a copy in the first free slot, or in the slot of `replace_id`, which is deleted.
    Raises SyncValidationError for a board Smart Sync would reject, SCHEDULE_COPIES_FULL when every slot
    is used, CopyNotFound when `replace_id` is gone, and SCHEDULE_CONCURRENT_EDIT when someone else took
    the slot first.
    """
    validate_board(db, payload.location_id, payload.week_start_date, payload.assignments)

    if payload.replace_id is not None:
        # A replaced copy gets a new id, so an id from a stale list can't overwrite a newer copy
        slot = db.execute(
            delete(models.ScheduleCopy)
            .where(
                models.ScheduleCopy.id == payload.replace_id,
                models.ScheduleCopy.location_id == payload.location_id,
                models.ScheduleCopy.week_start_date == payload.week_start_date,
            )
            .returning(models.ScheduleCopy.slot)
        ).scalar_one_or_none()
        if slot is None:
            raise CopyNotFound(f"Copy {payload.replace_id} not found in this week")
    else:
        slot = _first_free_slot(db, payload.location_id, payload.week_start_date)

    copy = models.ScheduleCopy(
        location_id=payload.location_id,
        week_start_date=payload.week_start_date,
        slot=slot,
        name=payload.name,
        cards=[card.model_dump(mode="json") for card in payload.assignments],
        created_by_user_id=user_id,
    )
    db.add(copy)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        logger.exception(f"Concurrent save of a schedule copy for location {payload.location_id}")
        raise AppError(
            ErrorCode.SCHEDULE_CONCURRENT_EDIT,
            "Someone else saved a copy of this week at the same time",
            status_code=409,
        )
    return copy


def _first_free_slot(db: Session, location_id: int, week_start_date: date) -> int:
    used = set(db.execute(
        select(models.ScheduleCopy.slot).where(
            models.ScheduleCopy.location_id == location_id,
            models.ScheduleCopy.week_start_date == week_start_date,
        )
    ).scalars())
    for slot in range(1, MAX_SCHEDULE_COPIES + 1):
        if slot not in used:
            return slot
    raise AppError(
        ErrorCode.SCHEDULE_COPIES_FULL,
        f"This week already has {MAX_SCHEDULE_COPIES} saved copies",
        status_code=409,
        params={"limit": MAX_SCHEDULE_COPIES},
    )


def load_copy(db: Session, copy: models.ScheduleCopy) -> schemas.ScheduleCopyBoardResponse:
    """
    The copy's cards, without those whose employee, shift or role the location no longer has (`skipped`,
    each with its reason). What is left is a board Smart Sync accepts. An employee who left or is inactive
    stays when the week's saved schedule has them, so past weeks load whole; archived roles stay too.
    """
    shift_ids = _ids(db, select(models.ShiftDefinition.id).where(
        models.ShiftDefinition.location_id == copy.location_id
    ))
    position_ids = _ids(db, select(models.Position.id).where(models.Position.location_id == copy.location_id))
    employee_ids = _ids(db, select(models.Employee.id).where(
        models.Employee.location_id == copy.location_id, models.Employee.is_active.is_(True)
    )) | _ids(db, select(models.Assignment.employee_id).where(
        models.Assignment.location_id == copy.location_id,
        models.Assignment.date >= copy.week_start_date,
        models.Assignment.date <= copy.week_start_date + timedelta(days=6),
    ))

    def reason_to_skip(card: schemas.BoardPlacement) -> Optional[str]:
        if card.employee_id not in employee_ids:
            return "employee_gone"
        if card.shift_id not in shift_ids:
            return "shift_gone"
        if card.position_id not in position_ids:
            return "position_gone"
        return None

    board = schemas.ScheduleCopyBoardResponse(assignments=[], skipped=[])
    for raw in copy.cards:
        card = schemas.BoardPlacement.model_validate(raw)
        reason = reason_to_skip(card)
        if reason is None:
            board.assignments.append(card)
        else:
            board.skipped.append(schemas.SkippedCopyCard(**card.model_dump(), reason=reason))
    return board


def _ids(db: Session, stmt) -> Set[int]:
    return set(db.execute(stmt).scalars())
