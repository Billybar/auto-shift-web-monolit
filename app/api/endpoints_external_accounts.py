"""
The current user's saved logins to external systems (Yalam), used by the constraints sync
(POST /api/constraints/import-sync). Every route reads and writes the caller's own logins only.
Passwords are write-only: no response carries one.
"""
from typing import List

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_scheduler_user, require_not_demo
from app.core import models, schemas
from app.core.database import get_db
from app.core.enums import ConstraintSource
from app.services import constraints_sync_service

# None of it exists on the public demo: a visitor could make the server sign in to Yalam with any login
router = APIRouter(dependencies=[Depends(require_not_demo)])


@router.get("/", response_model=List[schemas.ExternalAccountResponse])
def list_external_accounts(
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """The caller's saved logins, without their passwords."""
    return constraints_sync_service.list_accounts(db, current_user)


@router.put("/{source}", response_model=schemas.ExternalAccountResponse)
def save_external_account(
        source: ConstraintSource,
        account_in: schemas.ExternalAccountSave,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """
    Saves the caller's login to the system, replacing an earlier one. The login is checked by signing
    in first; a wrong one is refused and not saved.
    """
    account = constraints_sync_service.save_account(
        db, current_user, source, account_in.username, account_in.password
    )
    db.commit()
    db.refresh(account)
    return account


@router.delete("/{source}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_external_account(
        source: ConstraintSource,
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """Forgets the caller's login to the system."""
    constraints_sync_service.delete_account(db, current_user, source)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/yalam/units", response_model=List[schemas.YalamUnitOptionResponse])
def list_yalam_units(
        db: Session = Depends(get_db),
        current_user: models.User = Depends(get_current_scheduler_user),
):
    """The Yalam units (customer, branch, company) the caller's saved Yalam login can see."""
    return [
        schemas.YalamUnitOptionResponse(
            customer_id=option.unit.customer_id,
            branch_id=option.unit.branch_id,
            comp_id=option.unit.comp_id,
            customer_name=option.customer_name,
            branch_name=option.branch_name,
            comp_name=option.comp_name,
        )
        for option in constraints_sync_service.list_yalam_units(db, current_user)
    ]
