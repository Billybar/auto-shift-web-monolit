"""
Saved copies of a week's schedule, under /api/schedule-copies: named boards kept beside the real
schedule, so a scheduler can try for a better one without losing it. Copies are shared by everyone who
can schedule the location. Saving or loading one never changes the week's assignments or publication.
"""
from datetime import date
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.access import AccessScope, ensure_location_access
from app.api.dependencies import get_current_scheduler_user
from app.core import models, schemas
from app.core.database import get_db
from app.services import schedule_copy_service
from app.services.assignment_sync_service import SyncValidationError

router = APIRouter()


def _copy_not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail="Schedule copy not found or access denied"
    )


def _get_copy(db: Session, user: models.User, copy_id: int) -> models.ScheduleCopy:
    """The copy, or the same 404 whether it doesn't exist or belongs to a location out of scope."""
    copy = db.execute(
        select(models.ScheduleCopy).where(
            models.ScheduleCopy.id == copy_id,
            AccessScope.of(user).location_filter(models.ScheduleCopy.location_id),
        )
    ).scalar_one_or_none()
    if copy is None:
        raise _copy_not_found()
    return copy


@router.get("/", response_model=List[schemas.ScheduleCopyResponse])
def list_schedule_copies(
        location_id: int,
        week_start_date: date,
        db: Session = Depends(get_db),
        # Guard: whoever builds the schedule keeps its copies
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """The week's saved copies, without their cards."""
    ensure_location_access(db, current_user, location_id)
    return schedule_copy_service.list_copies(db, location_id, week_start_date)


@router.post("/", response_model=schemas.ScheduleCopyResponse, status_code=status.HTTP_201_CREATED)
def create_schedule_copy(
        copy_in: schemas.ScheduleCopyCreate,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """
    Saves the board as a named copy. Returns 409 (schedule_copies_full) when the week has no free place and
    replace_id isn't given, 404 when the copy to replace is gone, and 422 for a board Smart Sync would reject.
    """
    ensure_location_access(db, current_user, copy_in.location_id)
    try:
        copy = schedule_copy_service.create_copy(db, copy_in, current_user.id)
    except SyncValidationError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
    except schedule_copy_service.CopyNotFound:
        raise _copy_not_found()
    db.commit()
    return copy


@router.get("/{copy_id}", response_model=schemas.ScheduleCopyBoardResponse)
def load_schedule_copy(
        copy_id: int,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """
    The copy's cards to put on the board, and the ones left out because their employee, shift or role
    is gone. Changes nothing: the board becomes the schedule only through Smart Sync.
    """
    return schedule_copy_service.load_copy(db, _get_copy(db, current_user, copy_id))


@router.delete("/{copy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule_copy(
        copy_id: int,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """Deletes a saved copy. The real schedule is untouched."""
    db.delete(_get_copy(db, current_user, copy_id))
    db.commit()
