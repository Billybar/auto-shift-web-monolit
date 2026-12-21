"""Small builders for API and service tests (rows are flushed, not committed)."""
from typing import Optional, Sequence

from app.api.dependencies import get_current_scheduler_user, get_current_user
from app.core.enums import PositionRank
from app.core.models import (
    Client, Employee, EmployeePosition, EmployeeSettings, Location, LocationRules, LocationWeights, Organization,
    Position, ShiftDefinition, User,
)
from app.services.constraint_group_service import create_group_for
from app.services.position_service import new_default_position


def admin_user() -> User:
    return User(id=900, email="admin@test.com", role="admin")


def scheduler_user(locations: Sequence[Location] = (), clients: Sequence[Client] = ()) -> User:
    """A scheduler scoped to `locations` and to every location of `clients`."""
    user = User(id=901, email="scheduler@test.com", role="scheduler")
    user.locations = list(locations)
    user.clients = list(clients)
    return user



def login_as(app, user: User) -> None:
    """Every guard returns `user`; clear app.dependency_overrides after the test."""
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_scheduler_user] = lambda: user


def make_location(db, name: str = "Loc", client: Optional[Client] = None) -> Location:
    """
    A location with its default role ('כללי'), default weights and default rules, like POST /api/locations.
    It gets its own organization and client unless `client` is given.
    """
    if client is None:
        org = Organization(name=f"{name} Org")
        db.add(org)
        db.flush()
        client = Client(name=f"{name} Client", organization_id=org.id)
        db.add(client)
        db.flush()
    location = Location(
        name=name, client_id=client.id, weights=LocationWeights(), rules=LocationRules(),
        positions=[new_default_position()],
    )
    db.add(location)
    db.flush()
    return location


def default_position(location: Location) -> Position:
    return location.positions[0]


def make_position(db, location: Location, name: str, sort_order: int = 1, is_active: bool = True) -> Position:
    position = Position(location_id=location.id, name=name, sort_order=sort_order, is_active=is_active)
    db.add(position)
    db.flush()
    return position


def make_shift(db, location: Location, name: str = "בוקר", start: str = "07:00", end: str = "15:00") -> ShiftDefinition:
    """A shift with its own constraints-board row (group), like POST /api/shift-definitions."""
    shift = ShiftDefinition(location_id=location.id, name=name, start_time=start, end_time=end)
    create_group_for(shift)
    db.add(shift)
    db.flush()
    return shift


def make_employee(
    db,
    location: Location,
    positions: Sequence[Position] = (),
    primary: Optional[Position] = None,
    min_shifts: int = 0,
    max_shifts: int = 6,
    target_shifts: Optional[int] = None,
    other: Sequence[Position] = (),
) -> Employee:
    """An active employee holding `positions`: `primary` ranked primary, `other` ranked other, the rest secondary."""
    employee = Employee(location_id=location.id, is_active=True)
    db.add(employee)
    db.flush()
    db.add(EmployeeSettings(
        employee_id=employee.id, min_shifts_per_week=min_shifts, max_shifts_per_week=max_shifts,
        target_shifts=target_shifts,
    ))
    for position in positions:
        if position is primary:
            rank = PositionRank.PRIMARY
        elif any(position is o for o in other):
            rank = PositionRank.OTHER
        else:
            rank = PositionRank.SECONDARY
        db.add(EmployeePosition(employee_id=employee.id, position_id=position.id, rank=rank))
    db.flush()
    db.expire(employee, ["position_links"])
    return employee


def employee_user(db, employee: Employee, email: str = "worker@test.com") -> User:
    """A stored employee-role user linked to `employee` (their data scope is their own location)."""
    user = User(
        email=email, first_name="W", last_name="K", hashed_password="x",
        role="employee", employee_id=employee.id,
    )
    db.add(user)
    db.flush()
    return user
