from datetime import date, timedelta
from types import SimpleNamespace
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy import func, select

from app.api.access import ensure_location_access
from app.core import models, schemas, shift_timing
from app.core.database import get_db
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.api.dependencies import get_current_user, get_current_scheduler_user
from app.services import constraint_group_service, shift_demand_service

router = APIRouter()


def _ensure_valid_hours(shift_id: Optional[int], name: str, start_time: str, end_time: str) -> None:
    """Refuses hours the engine can't read: a time that isn't HH:MM, or a shift that starts when it ends."""
    hours = SimpleNamespace(id=shift_id, name=name, start_time=start_time, end_time=end_time)
    if shift_timing.try_timing(hours) is None:
        raise AppError(
            ErrorCode.SHIFT_INVALID_HOURS,
            "A shift's start and end times must be valid HH:MM times, and different from each other",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            params={"shift_id": shift_id, "shift_name": name},
        )


def _shift_in_use_error() -> AppError:
    return AppError(
        ErrorCode.SHIFT_IN_USE,
        "This shift is used by existing assignments, so it can't be deleted",
        status_code=status.HTTP_409_CONFLICT,
    )


# ==========================================
# Shift Definitions CRUD Operations
# ==========================================

@router.get("/", response_model=List[schemas.ShiftDefinitionResponse])
def read_shift_definitions(
    location_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user) # GUARD ADDED
):
    """
    Retrieve all shift definitions for a specific location, in display order: by sort_order, then
    in the order of the work day (morning, evening, then night; a shift that starts before 04:00
    comes last). A location that never reordered has every sort_order at 0, so it gets the time order.
    """
    ensure_location_access(db, current_user, location_id, allow_own_employee_location=True)

    stmt = select(models.ShiftDefinition).where(models.ShiftDefinition.location_id == location_id)
    return sorted(
        db.execute(stmt).scalars().all(),
        key=lambda s: (s.sort_order, *shift_timing.display_key(s)),
    )


@router.post("/", response_model=schemas.ShiftDefinitionResponse, status_code=status.HTTP_201_CREATED)
def create_shift_definition(
        shift_in: schemas.ShiftDefinitionCreate,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user) # GUARD ADDED
):
    """
    Create a new shift definition (e.g., Morning, Evening) for a location.
    It gets its own row on the constraints board (a new group), which a manager can merge later.
    While the location's shifts are in time order (all sort_order 0) it joins them by its hours;
    once they were reordered it goes last.
    """
    ensure_location_access(db, current_user, shift_in.location_id)
    _ensure_valid_hours(None, shift_in.name, shift_in.start_time, shift_in.end_time)

    max_order = db.execute(
        select(func.max(models.ShiftDefinition.sort_order))
        .where(models.ShiftDefinition.location_id == shift_in.location_id)
    ).scalar_one_or_none()

    # Use model_dump() for Pydantic V2
    new_shift = models.ShiftDefinition(**shift_in.model_dump(), sort_order=(max_order + 1) if max_order else 0)
    constraint_group_service.create_group_for(new_shift)

    db.add(new_shift)
    db.commit()
    db.refresh(new_shift)

    return new_shift


# ShiftDefinitionUpdate fields an explicit null clears instead of leaving unchanged
_NULLABLE_FIELDS = {"color"}


@router.put("/{shift_id}", response_model=schemas.ShiftDefinitionResponse)
def update_shift_definition(
        shift_id: int,
        shift_in: schemas.ShiftDefinitionUpdate,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user) # GUARD ADDED
):
    """
    Update an existing shift definition: its name, hours, display order (sort_order), or its look on
    the board (divider_below, color). Reordering a location sends a sort_order for each shift whose
    place changed. An explicit null color clears the colour; null on any other field means "no change".
    """
    stmt = select(models.ShiftDefinition).where(models.ShiftDefinition.id == shift_id)
    shift: Optional[models.ShiftDefinition] = db.execute(stmt).scalar_one_or_none()

    if not shift:
        raise HTTPException(status_code=404, detail="Shift definition not found")

    # Verify access to the location this shift belongs to
    ensure_location_access(db, current_user, shift.location_id)

    # Explicit nulls mean "no change" on the required columns; only the colour can be cleared.
    # mode="json" stores the divider as its plain string value
    update_data = {
        key: value
        for key, value in shift_in.model_dump(exclude_unset=True, mode="json").items()
        if value is not None or key in _NULLABLE_FIELDS
    }
    # Checked on the merged hours, so changing one time can't leave the shift starting when it ends
    _ensure_valid_hours(
        shift.id,
        update_data.get("name", shift.name),
        update_data.get("start_time", shift.start_time),
        update_data.get("end_time", shift.end_time),
    )
    for key, value in update_data.items():
        setattr(shift, key, value)

    db.commit()
    db.refresh(shift)

    return shift


@router.delete("/{shift_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_shift_definition(
    shift_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_scheduler_user) # GUARD ADDED
):
    """
    Delete a shift definition, with its demand. Refused with 409 SHIFT_IN_USE when any assignment
    uses it, so past schedules stay intact. Its constraints-board row is deleted with it when no
    other shift and no submitted constraint uses it; otherwise it is kept.
    """
    stmt = select(models.ShiftDefinition).where(models.ShiftDefinition.id == shift_id)
    shift = db.execute(stmt).scalar_one_or_none()

    if not shift:
        raise HTTPException(status_code=404, detail="Shift definition not found")

    ensure_location_access(db, current_user, shift.location_id)

    in_use = db.execute(
        select(models.Assignment.id).where(models.Assignment.shift_id == shift.id).limit(1)
    ).first()
    if in_use:
        raise _shift_in_use_error()

    group_id = shift.constraint_group_id
    db.delete(shift)
    try:
        db.flush()
    except IntegrityError:
        # An assignment of this shift was saved between the check and the delete
        db.rollback()
        raise _shift_in_use_error()
    constraint_group_service.drop_if_unused(db, group_id)
    db.commit()

    return None

# ==========================================
# Shift Demands (required employees per role)
# ==========================================
# The weekly template is edited under /api/locations/{location_id}/demand-template

@router.get("/weekly-demand", response_model=List[schemas.ShiftDayDemandResponse])
def get_weekly_demand(
    location_id: int,
    start_date: date,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    """
    The effective demand of the 7 days from start_date (template + overrides), one cell per
    shift × active role × date, including cells of 0.
    """
    ensure_location_access(db, current_user, location_id, allow_own_employee_location=True)

    demand_map = shift_demand_service.resolve_demand(db, location_id, start_date, start_date + timedelta(days=6))

    return [
        schemas.ShiftDayDemandResponse(
            shift_id=s_id,
            position_id=p_id,
            date=d,
            required_employees=cell.required,
            is_override=cell.is_override
        )
        for (s_id, d, p_id), cell in demand_map.items()
    ]

# specific date demand override
@router.put("/{shift_id}/demand-overrides/{on_date}", response_model=schemas.ShiftDayDemandResponse)
def update_demand_override(
    shift_id: int,
    on_date: date,
    payload: schemas.ShiftDemandOverrideSet,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_scheduler_user)
):
    """Set one role's demand for a shift on a date; the template's value resets the override."""
    shift = db.execute(select(models.ShiftDefinition).where(models.ShiftDefinition.id == shift_id)).scalars().first()

    if not shift:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shift definition not found")

    ensure_location_access(db, current_user, shift.location_id)

    position = db.execute(select(models.Position).where(
        models.Position.id == payload.position_id,
        models.Position.location_id == shift.location_id,
        models.Position.is_active.is_(True),
    )).scalar_one_or_none()
    if not position:
        raise AppError(
            ErrorCode.POSITION_INVALID,
            "The role must be an active role of the shift's location",
            status_code=status.HTTP_400_BAD_REQUEST,
            params={"position_ids": [payload.position_id]},
        )

    cell = shift_demand_service.set_demand_override(
        db=db,
        shift=shift,
        position_id=position.id,
        on_date=on_date,
        required_employees=payload.required_employees
    )
    db.commit()

    return schemas.ShiftDayDemandResponse(
        shift_id=shift_id,
        position_id=position.id,
        date=on_date,
        required_employees=cell.required,
        is_override=cell.is_override
    )
