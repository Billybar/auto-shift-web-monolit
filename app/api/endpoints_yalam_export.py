"""
The schedule export to Yalam, under /api/locations/{location_id}/yalam-export: the location's Yalam
posts, which of its shifts each post holds (the links), and the export of a week (preview, then apply).
It signs in with the caller's saved Yalam login (see endpoints_external_accounts), so like the
constraints sync it is closed in the demo.
"""
from datetime import date
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.access import ensure_location_access
from app.api.dependencies import get_current_scheduler_user, require_not_demo
from app.core import models, schemas
from app.core.database import get_db
from app.services import schedule_export_service

router = APIRouter(dependencies=[Depends(require_not_demo)])


def _location(db: Session, user: models.User, location_id: int) -> models.Location:
    ensure_location_access(db, user, location_id)
    return db.get(models.Location, location_id)


@router.get("/{location_id}/yalam-export/posts", response_model=List[schemas.YalamPostResponse])
def list_yalam_posts(
        location_id: int,
        start_of_week: date,
        db: Session = Depends(get_db),
        # Guard: whoever builds the schedule exports it
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """The posts (עמדות) of the location's Yalam unit in the week, each with the shift whose hours match it."""
    location = _location(db, current_user, location_id)
    return schedule_export_service.list_posts(db, current_user, location, start_of_week)


@router.get("/{location_id}/yalam-export/links", response_model=List[schemas.YalamPostLinkItem])
def read_yalam_post_links(
        location_id: int,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """Which of the location's shifts (and roles) each Yalam post holds."""
    location = _location(db, current_user, location_id)
    return schedule_export_service.get_links(db, location)


@router.put("/{location_id}/yalam-export/links", response_model=List[schemas.YalamPostLinkItem])
def save_yalam_post_links(
        location_id: int,
        links_in: schemas.YalamPostLinksUpdate,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """Replaces the location's post links with the given set."""
    location = _location(db, current_user, location_id)
    try:
        links = schedule_export_service.save_links(db, location, links_in.links)
    except schedule_export_service.InvalidLink:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Shift or role not found in this location",
        )
    db.commit()
    return links


@router.post("/{location_id}/yalam-export/preview", response_model=schemas.YalamExportResult)
def preview_yalam_export(
        location_id: int,
        request: schemas.YalamExportRequest,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """What exporting the week's saved schedule to Yalam would add and change. Writes nothing to Yalam."""
    location = _location(db, current_user, location_id)
    return schedule_export_service.export_week(db, current_user, location, request.start_of_week, apply=False)


@router.post("/{location_id}/yalam-export/apply", response_model=schemas.YalamExportResult)
def apply_yalam_export(
        location_id: int,
        request: schemas.YalamExportRequest,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """
    Exports the week's saved schedule to Yalam: adds and updates shifts in the linked posts (never removes,
    never publishes). Answers with what was saved, skipped and failed.
    """
    location = _location(db, current_user, location_id)
    result = schedule_export_service.export_week(db, current_user, location, request.start_of_week, apply=True)
    db.commit()
    return result
