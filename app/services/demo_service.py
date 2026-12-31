# app/services/demo_service.py
"""
Public demo sandboxes (DEMO_MODE only; see docker-compose.demo.yml).

Each visitor gets a private organization with one seeded location: roles, six shifts, a weekly
demand template, employees and two weeks of constraints, plus a manager user to log in as. The
manager works shifts too, so the visitor's own constraints board and shifts have something to show.
Isolation comes from the normal scoping: every sandbox user is linked only to its own client and
location. Sandboxes are throwaway; purge_expired deletes them after DEMO_SANDBOX_TTL_HOURS.
"""
import random
import secrets
from datetime import date, timedelta
from typing import List, Literal, Optional, Tuple

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core import config
from app.core.enums import ConstraintType, RoleEnum, SoftPreference
from app.core.models import (
    Assignment, Client, ConstraintGroup, Employee, EmployeeDefaultConstraint, EmployeeDefaultLongShift,
    EmployeePosition, EmployeeSettings, ExternalAccount,
    Location, LocationRules, LocationWeights,
    Organization, Position, ScheduleCopy, ScheduleWeek, ShiftDefinition, ShiftDemand, ShiftDemandOverride, User, WeeklyConstraint,
    WeeklyLongShift, WeeklyNote, YalamPostLink, user_clients_association, user_locations_association,
)
from app.core.security import get_password_hash
from app.services import position_service, shift_demand_service
from app.services.constraint_group_service import create_group_for

# Every sandbox organization is named "Demo-<token>"; cleanup and switch_role only touch these
DEMO_ORG_PREFIX = "Demo-"
DEMO_EMAIL_DOMAIN = "demo.autoshift.co.il"

# (constraints-board row, name, start, end, color): a guard shift and a supervisor shift of each category
# (see app/core/shift_timing.py). The two share one board row, so employees mark them together, and one
# color: green, blue and pink of the web's SHIFT_COLORS, so the shift's edit menu shows it as chosen.
_SHIFTS = [
    ("בוקר", "בוקר מאבטח", "07:00", "15:00", "ECFDF5"),
    ("בוקר", "בוקר אחמש", "07:00", "15:00", "ECFDF5"),
    ("ערב", "ערב מאבטח", "15:00", "23:00", "EFF6FF"),
    ("ערב", "ערב אחמש", "15:00", "23:00", "EFF6FF"),
    ("לילה", "לילה מאבטח", "23:00", "07:00", "FFF1F2"),
    ("לילה", "לילה אחמש", "23:00", "07:00", "FFF1F2"),
]

# (first name, last name, color, max shifts per week, max nights, shift-supervisor role)
# "primary": supervisor first, general too; "secondary": general first, supervisor too; None: general only
_EMPLOYEES = [
    ("יוסי", "כהן", "60A5FA", 5, None, "primary"),
    ("מיכל", "לוי", "F472B6", 5, None, "primary"),
    ("אבי", "מזרחי", "34D399", 6, None, "primary"),
    ("שירה", "פרץ", "FBBF24", 5, 1, "primary"),
    ("דניאל", "ביטון", "A78BFA", 5, None, "secondary"),
    ("נועה", "אברהם", "F87171", 4, 0, None),
    ("איתי", "פרידמן", "2DD4BF", 6, None, None),
    ("רוני", "שפירא", "FB923C", 5, None, None),
    ("תמר", "גולן", "C084FC", 3, 0, None),
    ("עומר", "חדד", "4ADE80", 5, None, None),
    ("ליאור", "אוחיון", "38BDF8", 6, None, None),
    ("הדר", "שלום", "E879F9", 4, None, None),
]
# The same fields for the manager: a supervisor who works fewer shifts and no nights
_MANAGER = ("רותם", "ברק", "94A3B8", 3, 0, "primary")
# Positions in _EMPLOYEES of the two who never submit a week: everything reads their default week.
# Not multiples of 4, so the "must work" marks stay with the other employees.
_ON_DEFAULTS = (7, 11)
# Positions of the employees with a few "can work a long shift" marks in the saved weeks: the one the
# visitor views the app as, another one, and the manager (last in the employees list)
_LONG_SHIFTERS = (0, 2, -1)
# Positions in _EMPLOYEES of two employees with opposite soft preferences, so the settings form shows
# them: (short rest gap, 2 nights in a row, 3 nights in a row). Everyone else is 'normal'
_SOFT_PREFERENCES = {
    2: (SoftPreference.DONT_CARE, SoftPreference.AVOID, SoftPreference.AVOID),
    6: (SoftPreference.AVOID, SoftPreference.DONT_CARE, SoftPreference.NORMAL),
}


def _upcoming_sunday(today: date) -> date:
    """The Sunday the web client opens on: the next one, a full week ahead when today is Sunday."""
    return today + timedelta(days=7 - shift_demand_service.system_day_of_week(today))


def _demand_cells(shift_ids: List[int], general_id: int, supervisor_id: int) -> List[tuple]:
    """
    The weekly template: (shift_id, day_of_week, position_id, required). Each supervisor shift
    needs one supervisor. The morning and evening guard shifts need two general employees on
    weekdays and one on the weekend (Friday 5, Saturday 6); the night guard shift needs one.
    """
    morning_guard, morning_supervisor, evening_guard, evening_supervisor, night_guard, night_supervisor = shift_ids
    cells = []
    for day in range(7):
        weekend = day in (5, 6)
        for shift_id in (morning_guard, evening_guard):
            cells.append((shift_id, day, general_id, 1 if weekend else 2))
        cells.append((night_guard, day, general_id, 1))
        for shift_id in (morning_supervisor, evening_supervisor, night_supervisor):
            cells.append((shift_id, day, supervisor_id, 1))
    return cells


def _random_marks(rng: random.Random, row_count: int) -> Tuple[List[tuple], List[tuple]]:
    """
    One employee's random week: 7-9 "cannot work" and 2-3 "prefer to" marks on distinct cells.
    Returns the (day, shift index, type) marks and the (day, shift index) cells left free.
    """
    cells = [(day, shift_idx) for day in range(7) for shift_idx in range(row_count)]
    rng.shuffle(cells)
    types = [ConstraintType.CANNOT_WORK] * rng.randint(7, 9) + [ConstraintType.PREFER_TO] * rng.randint(2, 3)
    marks = [(day, shift_idx, constraint_type) for (day, shift_idx), constraint_type in zip(cells, types)]
    return marks, cells[len(types):]


def _constraints_for_week(
    employees: List[Employee], group_ids: List[int], week_start: date, rng: random.Random
) -> List[WeeklyConstraint]:
    """
    The saved marks of a week, per employee: the _random_marks mix, plus a "must work" for every
    fourth employee (Monday to Saturday, on a morning or evening so it never clashes with a
    no-nights limit). The _ON_DEFAULTS employees get no rows, so the week uses their defaults.
    """
    rows = []
    for index, employee in enumerate(employees):
        if index in _ON_DEFAULTS:
            continue
        marks, free_cells = _random_marks(rng, len(group_ids))
        if index % 4 == 0:
            day, shift_idx = next(c for c in free_cells if c[0] != 0 and c[1] != 2)
            marks.append((day, shift_idx, ConstraintType.MUST_WORK))
        for day, shift_idx, constraint_type in marks:
            rows.append(WeeklyConstraint(
                employee_id=employee.id,
                group_id=group_ids[shift_idx],
                date=week_start + timedelta(days=day),
                constraint_type=constraint_type,
            ))
    return rows


def _default_week(employee: Employee, group_ids: List[int], marks: List[tuple]) -> List[EmployeeDefaultConstraint]:
    """The employee's default week from (day_of_week, shift index, type) marks."""
    return [
        EmployeeDefaultConstraint(
            employee_id=employee.id, group_id=group_ids[shift_idx], day_of_week=day, constraint_type=constraint_type,
        )
        for day, shift_idx, constraint_type in marks
    ]


def _long_cells(marks: List[tuple], row_count: int) -> List[tuple]:
    """
    Two (day, shift index) cells to mark as long: the first "prefer to" of the marks and the first cell
    without a mark. No randomness, so the other seeded marks stay as they are.
    """
    marked = {(day, shift_idx) for day, shift_idx, _ in marks}
    preferred = min((day, shift_idx) for day, shift_idx, c_type in marks if c_type == ConstraintType.PREFER_TO)
    free = next(
        (day, shift_idx) for day in range(7) for shift_idx in range(row_count) if (day, shift_idx) not in marked
    )
    return [preferred, free]


def _long_shifts_for_week(
    employees: List[Employee], group_ids: List[int], week_start: date, constraints: List[WeeklyConstraint]
) -> List[WeeklyLongShift]:
    """The saved long-shift marks of a week, for the _LONG_SHIFTERS (see _long_cells)."""
    rows = []
    for index in _LONG_SHIFTERS:
        employee = employees[index]
        marks = [
            ((row.date - week_start).days, group_ids.index(row.group_id), row.constraint_type)
            for row in constraints if row.employee_id == employee.id
        ]
        rows.extend(
            WeeklyLongShift(
                employee_id=employee.id, group_id=group_ids[shift_idx], date=week_start + timedelta(days=day),
            )
            for day, shift_idx in _long_cells(marks, len(group_ids))
        )
    return rows


def _default_long_shifts(
    employee: Employee, group_ids: List[int], cells: List[tuple]
) -> List[EmployeeDefaultLongShift]:
    """The long-shift marks of the employee's default week from (day_of_week, shift index) cells."""
    return [
        EmployeeDefaultLongShift(employee_id=employee.id, group_id=group_ids[shift_idx], day_of_week=day)
        for day, shift_idx in cells
    ]


def create_sandbox(db: Session) -> User:
    """
    Creates a private, seeded organization for one demo visitor and returns its manager user.
    Commits once at the end.
    """
    token = secrets.token_hex(4)
    # Nobody knows this password: sandbox users get in only through /api/demo
    hashed_password = get_password_hash(secrets.token_urlsafe(32))

    org = Organization(name=f"{DEMO_ORG_PREFIX}{token}")
    client = Client(name="חברת הדגמה", organization=org)
    general = position_service.new_default_position()
    supervisor = Position(name='אחמ"ש', color="F59E0B", sort_order=1, is_active=True)
    location = Location(
        name="סניף ראשי", client=client, weights=LocationWeights(), rules=LocationRules(),
        positions=[general, supervisor],
    )
    db.add_all([org, client, location])
    db.flush()

    shifts = []
    groups = {}  # Board row name -> its group, in board order
    for row, name, start, end, color in _SHIFTS:
        shift = ShiftDefinition(location_id=location.id, name=name, start_time=start, end_time=end, color=color)
        if row in groups:
            shift.constraint_group = groups[row]
        else:
            groups[row] = create_group_for(shift)
            groups[row].name = row
        db.add(shift)
        shifts.append(shift)
    db.flush()

    shift_demand_service.replace_template(
        db, location.id, _demand_cells([s.id for s in shifts], general.id, supervisor.id)
    )

    # (email name, role, entry); the manager is an employee of the location like everyone else
    people = [(f"e{n}", RoleEnum.EMPLOYEE, entry) for n, entry in enumerate(_EMPLOYEES, start=1)]
    people.append(("manager", RoleEnum.MANAGER, _MANAGER))

    employees = []
    manager = None
    for index, (email_name, role, entry) in enumerate(people):
        first_name, last_name, color, max_shifts, max_nights, supervisor_role = entry
        rest_gap_pref, two_nights_pref, three_nights_pref = _SOFT_PREFERENCES.get(index, (SoftPreference.NORMAL,) * 3)
        employee = Employee(location_id=location.id, color=color, is_active=True)
        db.add(employee)
        db.flush()
        db.add(EmployeeSettings(
            employee_id=employee.id, min_shifts_per_week=0, max_shifts_per_week=max_shifts, max_nights=max_nights,
            rest_gap_pref=rest_gap_pref, two_consecutive_nights_pref=two_nights_pref,
            consecutive_nights_pref=three_nights_pref,
        ))
        user = User(
            email=f"{email_name}.{token}@{DEMO_EMAIL_DOMAIN}",
            first_name=first_name,
            last_name=last_name,
            hashed_password=hashed_password,
            role=role,
            employee_id=employee.id,
            organization_id=org.id,
            clients=[client],
            locations=[location],
        )
        db.add(user)
        if role == RoleEnum.MANAGER:
            manager = user
        if supervisor_role == "primary":
            position_service.set_employee_positions(db, employee, [supervisor.id, general.id], supervisor.id)
        elif supervisor_role == "secondary":
            position_service.set_employee_positions(db, employee, [general.id, supervisor.id], general.id)
        else:
            position_service.set_employee_positions(db, employee, [general.id], general.id)
        employees.append(employee)

    # The week the web client opens on, and the one after (covers the hours when the server's
    # date is a day behind the visitor's)
    rng = random.Random(2026)
    group_ids = [group.id for group in groups.values()]
    first_week = _upcoming_sunday(date.today())
    for week_start in (first_week, first_week + timedelta(days=7)):
        constraints = _constraints_for_week(employees, group_ids, week_start, rng)
        db.add_all(constraints)
        db.add_all(_long_shifts_for_week(employees, group_ids, week_start, constraints))

    # A light default week for both demo views (the manager, and the first employee that
    # switch_role opens). The two seeded weeks have saved marks, so the defaults show from the
    # third week on, and on the "fixed constraints" board.
    db.add_all(_default_week(employees[-1], group_ids, [
        (6, 0, ConstraintType.CANNOT_WORK), (6, 1, ConstraintType.CANNOT_WORK),
    ]))
    db.add_all(_default_week(employees[0], group_ids, [
        (0, 0, ConstraintType.CANNOT_WORK), (2, 1, ConstraintType.PREFER_TO),
    ]))
    db.add_all(_default_long_shifts(employees[0], group_ids, [(3, 0)]))
    # The two who never submit: the board and auto-assign use this default week in every week
    for index in _ON_DEFAULTS:
        marks, _ = _random_marks(rng, len(group_ids))
        db.add_all(_default_week(employees[index], group_ids, marks))
        db.add_all(_default_long_shifts(employees[index], group_ids, _long_cells(marks, len(group_ids))))

    db.commit()
    return manager


def is_sandbox_user(db: Session, user: User) -> bool:
    """True when the user belongs to a demo sandbox organization."""
    if user.organization_id is None:
        return False
    name = db.execute(select(Organization.name).where(Organization.id == user.organization_id)).scalar_one_or_none()
    return bool(name and name.startswith(DEMO_ORG_PREFIX))


def switch_role(db: Session, current_user: User, role: Literal["manager", "employee"]) -> Optional[User]:
    """
    The user of the visitor's sandbox to view the app as: its manager, or its first active employee.
    None when the current user isn't in a sandbox (or the sandbox has no such user left).
    """
    if not is_sandbox_user(db, current_user):
        return None
    stmt = select(User).where(User.organization_id == current_user.organization_id)
    if role == "manager":
        stmt = stmt.where(User.role == RoleEnum.MANAGER).order_by(User.id)
    else:
        stmt = (
            stmt.join(Employee, Employee.id == User.employee_id)
            .where(User.role == RoleEnum.EMPLOYEE, Employee.is_active.is_(True))
            .order_by(Employee.id)
        )
    return db.execute(stmt.limit(1)).scalar_one_or_none()


def count_active(db: Session) -> int:
    """The number of sandboxes in the DB (expired ones included until the next cleanup)."""
    stmt = select(func.count()).select_from(Organization).where(Organization.name.like(f"{DEMO_ORG_PREFIX}%"))
    return db.execute(stmt).scalar_one()


def delete_sandbox(db: Session, org_id: int) -> None:
    """
    Deletes a sandbox organization and everything under it, including what the visitor added.
    Most foreign keys don't cascade, so children go first. Flushes; the caller commits.
    """
    client_ids = list(db.execute(select(Client.id).where(Client.organization_id == org_id)).scalars())
    location_ids = list(db.execute(select(Location.id).where(Location.client_id.in_(client_ids))).scalars())
    employee_ids = list(db.execute(select(Employee.id).where(Employee.location_id.in_(location_ids))).scalars())
    shift_ids = list(db.execute(
        select(ShiftDefinition.id).where(ShiftDefinition.location_id.in_(location_ids))
    ).scalars())
    user_ids = list(db.execute(
        select(User.id).where(or_(User.organization_id == org_id, User.employee_id.in_(employee_ids)))
    ).scalars())

    for model in (ScheduleWeek, ScheduleCopy):
        db.execute(delete(model).where(model.location_id.in_(location_ids)))
    db.execute(delete(Assignment).where(
        or_(Assignment.location_id.in_(location_ids), Assignment.employee_id.in_(employee_ids))
    ))
    for model in (
        WeeklyConstraint, WeeklyLongShift, WeeklyNote, EmployeeDefaultConstraint, EmployeeDefaultLongShift,
        EmployeeSettings, EmployeePosition,
    ):
        db.execute(delete(model).where(model.employee_id.in_(employee_ids)))
    db.execute(delete(user_locations_association).where(or_(
        user_locations_association.c.user_id.in_(user_ids),
        user_locations_association.c.location_id.in_(location_ids),
    )))
    db.execute(delete(user_clients_association).where(or_(
        user_clients_association.c.user_id.in_(user_ids),
        user_clients_association.c.client_id.in_(client_ids),
    )))
    db.execute(delete(ExternalAccount).where(ExternalAccount.user_id.in_(user_ids)))
    db.execute(delete(User).where(User.id.in_(user_ids)))
    db.execute(delete(Employee).where(Employee.id.in_(employee_ids)))
    for model in (ShiftDemandOverride, ShiftDemand):
        db.execute(delete(model).where(model.shift_definition_id.in_(shift_ids)))
    db.execute(delete(YalamPostLink).where(YalamPostLink.location_id.in_(location_ids)))
    for model in (ShiftDefinition, ConstraintGroup, Position, LocationWeights, LocationRules):
        db.execute(delete(model).where(model.location_id.in_(location_ids)))
    db.execute(delete(Location).where(Location.id.in_(location_ids)))
    db.execute(delete(Client).where(Client.id.in_(client_ids)))
    db.execute(delete(Organization).where(Organization.id == org_id))
    db.flush()


def purge_expired(db: Session) -> int:
    """
    Deletes every sandbox older than DEMO_SANDBOX_TTL_HOURS (by its first user's created_at),
    one transaction per sandbox. Returns how many were deleted.
    """
    cutoff = func.now() - timedelta(hours=config.DEMO_SANDBOX_TTL_HOURS)
    stmt = (
        select(Organization.id)
        .join(User, User.organization_id == Organization.id)
        .where(Organization.name.like(f"{DEMO_ORG_PREFIX}%"))
        .group_by(Organization.id)
        .having(func.min(User.created_at) < cutoff)
    )
    expired_ids = list(db.execute(stmt).scalars())
    for org_id in expired_ids:
        delete_sandbox(db, org_id)
        db.commit()
    return len(expired_ids)
