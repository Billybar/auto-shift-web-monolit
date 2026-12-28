import enum
from datetime import date, datetime
from sqlalchemy import Integer, JSON, String, ForeignKey, Boolean, Date, Enum, Table, Column, DateTime, UniqueConstraint, Text, CheckConstraint, Index, text
from sqlalchemy.sql import func # for server_default timestamp
from sqlalchemy.orm import relationship, Mapped, mapped_column

from typing import Any, List, Optional

from app.core import shift_timing
from app.core.constants import DEFAULT_LOCATION_WEIGHTS, DEFAULT_POSITION_COLOR, MAX_SCHEDULE_COPIES
from app.core.database import Base
from app.core.enums import (
    ConstraintSource, ConstraintType, DoubleShiftPreference, PositionRank, RoleEnum, ShiftCategory,
    SoftPreference, WeekendPreference, WorkStreakScope,
)


# ==========================================
#       Level 1: The Service Provider
# ==========================================
class Organization(Base):
    """
    The top level entity. Example: 'Team3'.
    """
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String, unique=True, index=True)  # e.g., "Team3"

    # Relationship to Clients
    clients: Mapped[List["Client"]] = relationship("Client", back_populates="organization")


# ==========================================
#       Level 2: The Client
# ==========================================
class Client(Base):
    """
    The customer company. Example: 'SolarEdge', 'Microsoft'.
    """
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String, index=True)  # e.g., "SolarEdge"
    organization_id: Mapped[int] = mapped_column(Integer, ForeignKey("organizations.id"))

    # Relationships
    organization: Mapped["Organization"] = relationship("Organization", back_populates="clients")
    locations: Mapped[List["Location"]] = relationship("Location", back_populates="client")


# ==========================================
#       Level 3: The Specific Location (Operational Unit)
# ==========================================
class Location(Base):
    """
    The physical site where shifts happen. Example: 'SolarEdge - Gate 1'.
    """
    __tablename__ = "locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String, index=True)  # e.g., "Location 1"
    client_id: Mapped[int] = mapped_column(Integer, ForeignKey("clients.id"))

    # The Yalam unit whose constraints the sync imports: its customer, branch and company ids in
    # Yalam (one Yalam login can see several units). All three or none.
    yalam_customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    yalam_branch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    yalam_comp_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Relationships
    client: Mapped["Client"] = relationship("Client", back_populates="locations")

    # Operational Children
    employees: Mapped[List["Employee"]] = relationship("Employee", back_populates="location")
    shift_definitions: Mapped[List["ShiftDefinition"]] = relationship("ShiftDefinition", back_populates="location")
    assignments: Mapped[List["Assignment"]] = relationship("Assignment", back_populates="location")
    # Roles (תפקידים) defined for this site; the DB cascades their links and demand rows
    positions: Mapped[List["Position"]] = relationship(
        "Position", order_by="(Position.sort_order, Position.id)", cascade="all, delete-orphan", passive_deletes=True
    )
    # Weights are owned by the location: deleting the location deletes its weights row
    weights: Mapped[Optional["LocationWeights"]] = relationship(
        "LocationWeights", back_populates="location", uselist=False, cascade="all, delete-orphan"
    )
    # The location's hard scheduling rules (one row), owned like the weights
    rules: Mapped[Optional["LocationRules"]] = relationship(
        "LocationRules", back_populates="location", uselist=False, cascade="all, delete-orphan"
    )


# ==========================================
#       Level 4: Operational Data (Shifts, Employees)
# ==========================================

class Position(Base):
    """
    A role an employee fills in a shift (e.g. shift supervisor, guard), defined per location.
    Called "Position" in code because "role" already means the login permission (User.role).
    Archived roles (is_active=False) keep their history but are ignored by demand and the solver.
    """
    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("locations.id", ondelete="CASCADE", name="fk_positions_location_id"), index=True
    )
    name: Mapped[str] = mapped_column(String(40))
    # Hex without '#', like Employee.color
    color: Mapped[str] = mapped_column(String(6), default=DEFAULT_POSITION_COLOR)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (
        UniqueConstraint("location_id", "name", name="uix_position_location_name"),
    )


_POSITION_RANK_TYPE = Enum(PositionRank, name="positionrank", values_callable=lambda obj: [e.value for e in obj])


class EmployeePosition(Base):
    """
    The roles an employee can fill, each with a rank (PositionRank): at most one primary, which
    auto-assign prefers, then secondary (the default), then other. A shift in a secondary or other
    role costs LocationWeights.secondary_position / other_position.
    """
    __tablename__ = "employee_positions"

    employee_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE", name="fk_employee_positions_employee_id"),
        primary_key=True,
    )
    position_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="CASCADE", name="fk_employee_positions_position_id"),
        primary_key=True, index=True,
    )
    rank: Mapped[PositionRank] = mapped_column(
        _POSITION_RANK_TYPE, default=PositionRank.SECONDARY, server_default=PositionRank.SECONDARY.value,
        nullable=False,
    )

    position: Mapped["Position"] = relationship("Position")

    __table_args__ = (
        # At most one primary role per employee
        Index(
            "uix_employee_primary_position", "employee_id", unique=True,
            postgresql_where=text("rank = 'primary'"),
        ),
    )


class ConstraintGroup(Base):
    """
    A row of the constraints board: one or more shifts of a location that employees mark together
    (e.g. two morning shifts with the same hours). WeeklyConstraint rows point at a group; the
    scheduling service expands them to the group's current shifts.
    A group whose shifts were all moved or deleted is kept while constraint rows still point at it.
    """
    __tablename__ = "constraint_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("locations.id", ondelete="CASCADE", name="fk_constraint_groups_location_id"), index=True
    )
    # None: the board shows the names of the group's shifts
    name: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)

    shifts: Mapped[List["ShiftDefinition"]] = relationship("ShiftDefinition", back_populates="constraint_group")


class ShiftDefinition(Base):
    """
    Defines the generic 'type' of a shift (e.g., 'Morning', 'Evening').
    This acts as the parent template for the shift.
    The engine reads a shift by its hours only, never its name (see app/core/shift_timing.py).
    """
    __tablename__ = "shift_definitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(Integer, ForeignKey("locations.id"))
    name: Mapped[str] = mapped_column(String)  # e.g., "Morning", "Evening"
    start_time: Mapped[str] = mapped_column(String, default="00:00")  # "HH:MM"
    end_time: Mapped[str] = mapped_column(String, default="00:00")
    # The constraints-board row this shift is marked through (see constraint_group_service.create_group_for)
    constraint_group_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("constraint_groups.id", ondelete="RESTRICT", name="fk_shift_definitions_constraint_group_id"),
        index=True,
    )
    # Display order on the board and shift lists, set by a scheduler. Ties (and a location that never
    # reordered, where every shift is 0) fall back to the hours. The engine ignores it
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # The board's look of the shift, set from its edit menu; display only, the engine ignores both.
    # divider_below: the line under the shift, a ShiftDivider value (stored as a string, not a PG enum)
    divider_below: Mapped[str] = mapped_column(String(10), default="auto", server_default="auto", nullable=False)
    # Background colour as hex without '#' (like Position.color); None: no colour
    color: Mapped[Optional[str]] = mapped_column(String(6), nullable=True)

    location: Mapped["Location"] = relationship("Location", back_populates="shift_definitions")
    constraint_group: Mapped["ConstraintGroup"] = relationship("ConstraintGroup", back_populates="shifts")
    # Relationship to the weekly template (per day and role)
    daily_demands: Mapped[List["ShiftDemand"]] = relationship(
        "ShiftDemand", back_populates="shift_definition", cascade="all, delete-orphan"
    )
    # Relationship to specific date overrides
    demand_overrides: Mapped[List["ShiftDemandOverride"]] = relationship(
        "ShiftDemandOverride", back_populates="shift_definition", cascade="all, delete-orphan"
    )

    # Read by ShiftDefinitionResponse through from_attributes; None when the hours are invalid
    @property
    def category(self) -> Optional[ShiftCategory]:
        timing = shift_timing.try_timing(self)
        return timing.category if timing else None

class ShiftDemand(Base):
    """
    Weekly template: how many employees a shift needs in a role on a day of the week.
    Example: Friday (5) morning needs 1 supervisor and 2 guards. A missing row means 0.
    """
    __tablename__ = "shift_demands"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    shift_definition_id: Mapped[int] = mapped_column(Integer, ForeignKey("shift_definitions.id"))
    day_of_week: Mapped[int] = mapped_column(Integer)  # 0=Sunday, 6=Saturday
    position_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="CASCADE", name="fk_shift_demands_position_id"), index=True
    )
    required_employees: Mapped[int] = mapped_column(Integer)

    shift_definition: Mapped["ShiftDefinition"] = relationship("ShiftDefinition", back_populates="daily_demands")

    __table_args__ = (
        UniqueConstraint("shift_definition_id", "day_of_week", "position_id", name="uix_shift_demand_day_position"),
    )


class ShiftDemandOverride(Base):
    """
    Overrides the required staff count of one role for a specific date.
    Used when a specific date deviates from the standard weekly template (ShiftDemand).
    """
    __tablename__ = "shift_demand_overrides"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    shift_definition_id: Mapped[int] = mapped_column(Integer, ForeignKey("shift_definitions.id", ondelete="CASCADE"), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    position_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="CASCADE", name="fk_shift_demand_overrides_position_id"), index=True
    )
    required_employees: Mapped[int] = mapped_column(Integer)

    shift_definition: Mapped["ShiftDefinition"] = relationship("ShiftDefinition", back_populates="demand_overrides")

    __table_args__ = (
        UniqueConstraint("shift_definition_id", "date", "position_id", name="uix_shift_demand_override_date_position"),
    )

class LocationWeights(Base):
    """Optimization weights specific to this location."""
    __tablename__ = "location_weights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(Integer, ForeignKey("locations.id"), unique=True)

    # Optimization Penalties
    target_shifts: Mapped[int] = mapped_column(Integer, default=DEFAULT_LOCATION_WEIGHTS["target_shifts"])
    rest_gap: Mapped[int] = mapped_column(Integer, default=DEFAULT_LOCATION_WEIGHTS["rest_gap"])
    two_rest_gaps: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_LOCATION_WEIGHTS["two_rest_gaps"],
        server_default=str(DEFAULT_LOCATION_WEIGHTS["two_rest_gaps"]),
    )
    max_nights: Mapped[int] = mapped_column(Integer, default=DEFAULT_LOCATION_WEIGHTS["max_nights"])
    max_mornings: Mapped[int] = mapped_column(Integer, default=DEFAULT_LOCATION_WEIGHTS["max_mornings"])
    max_evenings: Mapped[int] = mapped_column(Integer, default=DEFAULT_LOCATION_WEIGHTS["max_evenings"])
    min_nights: Mapped[int] = mapped_column(Integer, default=DEFAULT_LOCATION_WEIGHTS["min_nights"])
    min_mornings: Mapped[int] = mapped_column(Integer, default=DEFAULT_LOCATION_WEIGHTS["min_mornings"])
    min_evenings: Mapped[int] = mapped_column(Integer, default=DEFAULT_LOCATION_WEIGHTS["min_evenings"])
    consecutive_nights: Mapped[int] = mapped_column(Integer, default=DEFAULT_LOCATION_WEIGHTS["consecutive_nights"])
    two_consecutive_nights: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_LOCATION_WEIGHTS["two_consecutive_nights"],
        server_default=str(DEFAULT_LOCATION_WEIGHTS["two_consecutive_nights"]),
    )
    secondary_position: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_LOCATION_WEIGHTS["secondary_position"],
        server_default=str(DEFAULT_LOCATION_WEIGHTS["secondary_position"]),
    )
    prefer_to: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_LOCATION_WEIGHTS["prefer_to"],
        server_default=str(DEFAULT_LOCATION_WEIGHTS["prefer_to"]),
    )
    weekend_fairness: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_LOCATION_WEIGHTS["weekend_fairness"],
        server_default=str(DEFAULT_LOCATION_WEIGHTS["weekend_fairness"]),
    )
    other_position: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_LOCATION_WEIGHTS["other_position"],
        server_default=str(DEFAULT_LOCATION_WEIGHTS["other_position"]),
    )
    position_fairness: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_LOCATION_WEIGHTS["position_fairness"],
        server_default=str(DEFAULT_LOCATION_WEIGHTS["position_fairness"]),
    )

    location: Mapped["Location"] = relationship("Location", back_populates="weights")


_WORK_STREAK_SCOPE_TYPE = Enum(
    WorkStreakScope, name="workstreakscope", values_callable=lambda obj: [e.value for e in obj],
)


class LocationRules(Base):
    """A location's hard scheduling rules (one row per location, unlike the soft `LocationWeights`).

    Each column is one rule. Its default must equal the engine's behaviour before the rule existed,
    so a location that never opened the rules screen (or has no row) schedules exactly as before.
    The engine reads them as `LocationRulesInput` (app/engine/inputs.py), and the schedule checker
    must read the same input.
    """
    __tablename__ = "location_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(Integer, ForeignKey("locations.id"), unique=True)

    # Whether the MAX_WORK_STREAK limit counts the trailing days of the previous week
    work_streak_scope: Mapped[WorkStreakScope] = mapped_column(
        _WORK_STREAK_SCOPE_TYPE, default=WorkStreakScope.ROLLING, server_default=WorkStreakScope.ROLLING.value,
        nullable=False,
    )
    # At most MAX_WEEKEND_STREAK (3) weekends in a row, counting the previous weekends; off by default
    limit_weekend_streak: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False,
    )

    location: Mapped["Location"] = relationship("Location", back_populates="rules")


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(Integer, ForeignKey("locations.id"))
    notes: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    color: Mapped[str] = mapped_column(String, default="FFFFFF")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # External Integrations (Nullable, Unique, Indexed for fast lookups)
    yalam_id: Mapped[Optional[str]] = mapped_column(String, unique=True, index=True, nullable=True)
    mishmarot_id: Mapped[Optional[str]] = mapped_column(String, unique=True, index=True, nullable=True)
    shiftorg_id: Mapped[Optional[str]] = mapped_column(String, unique=True, index=True, nullable=True)

    # Relationships
    location: Mapped["Location"] = relationship("Location", back_populates="employees")
    user: Mapped[Optional["User"]] = relationship("User", back_populates="employee")
    settings: Mapped[Optional["EmployeeSettings"]] = relationship(
        "EmployeeSettings", back_populates="employee", uselist=False, cascade="all, delete-orphan"
    )
    constraints: Mapped[List["WeeklyConstraint"]] = relationship(
        "WeeklyConstraint", back_populates="employee", cascade="all, delete-orphan"
    )
    assignments: Mapped[List["Assignment"]] = relationship(
        "Assignment", back_populates="employee", cascade="all, delete-orphan"
    )
    weekly_notes: Mapped[List["WeeklyNote"]] = relationship(
        "WeeklyNote", back_populates="employee", cascade="all, delete-orphan"
    )
    default_constraints: Mapped[List["EmployeeDefaultConstraint"]] = relationship(
        "EmployeeDefaultConstraint", back_populates="employee", cascade="all, delete-orphan", passive_deletes=True
    )
    # Roles this employee can fill (see EmployeePosition)
    position_links: Mapped[List["EmployeePosition"]] = relationship(
        "EmployeePosition", cascade="all, delete-orphan", passive_deletes=True
    )

    # Read by EmployeeResponse through from_attributes
    @property
    def position_ids(self) -> List[int]:
        return sorted(link.position_id for link in self.position_links)

    @property
    def primary_position_id(self) -> Optional[int]:
        return next((link.position_id for link in self.position_links if link.rank == PositionRank.PRIMARY), None)

    @property
    def other_position_ids(self) -> List[int]:
        """The roles ranked other (archived ones included, like position_ids)."""
        return sorted(link.position_id for link in self.position_links if link.rank == PositionRank.OTHER)


# One PG enum type shared by the preference columns, storing the lowercase values
_SOFT_PREFERENCE_TYPE = Enum(SoftPreference, name="softpreference", values_callable=lambda obj: [e.value for e in obj])
_DOUBLE_SHIFT_PREFERENCE_TYPE = Enum(
    DoubleShiftPreference, name="doubleshiftpreference", values_callable=lambda obj: [e.value for e in obj],
)
_WEEKEND_PREFERENCE_TYPE = Enum(
    WeekendPreference, name="weekendpreference", values_callable=lambda obj: [e.value for e in obj],
)


class EmployeeSettings(Base):
    """Personal preferences for specific employee."""
    __tablename__ = "employee_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    employee_id: Mapped[int] = mapped_column(Integer, ForeignKey("employees.id"), unique=True)

    # Limits
    min_shifts_per_week: Mapped[int] = mapped_column(Integer, default=0)
    max_shifts_per_week: Mapped[int] = mapped_column(Integer, default=6)
    target_shifts: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Specific Preference Limits (Mapped from Config)
    max_nights: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    min_nights: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_mornings: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    min_mornings: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_evenings: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    min_evenings: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # How much the employee minds each soft penalty; scales the location's weight for them
    # (SOFT_PREFERENCE_MULTIPLIER). 'normal' uses the location's weight as is
    rest_gap_pref: Mapped[SoftPreference] = mapped_column(
        _SOFT_PREFERENCE_TYPE, default=SoftPreference.NORMAL, server_default=SoftPreference.NORMAL.value,
    )
    two_rest_gaps_pref: Mapped[SoftPreference] = mapped_column(
        _SOFT_PREFERENCE_TYPE, default=SoftPreference.NORMAL, server_default=SoftPreference.NORMAL.value,
    )
    two_consecutive_nights_pref: Mapped[SoftPreference] = mapped_column(
        _SOFT_PREFERENCE_TYPE, default=SoftPreference.NORMAL, server_default=SoftPreference.NORMAL.value,
    )
    consecutive_nights_pref: Mapped[SoftPreference] = mapped_column(
        _SOFT_PREFERENCE_TYPE, default=SoftPreference.NORMAL, server_default=SoftPreference.NORMAL.value,
    )
    # Whether the employee may work 2 shifts in one work day (e.g. morning + night)
    double_shift_pref: Mapped[DoubleShiftPreference] = mapped_column(
        _DOUBLE_SHIFT_PREFERENCE_TYPE, default=DoubleShiftPreference.NOT_ALLOWED,
        server_default=DoubleShiftPreference.NOT_ALLOWED.value, nullable=False,
    )
    # How much the employee wants weekend shifts; scales the location's weekend_fairness weight for them
    # (WEEKEND_PREFERENCE_MULTIPLIER)
    weekend_pref: Mapped[WeekendPreference] = mapped_column(
        _WEEKEND_PREFERENCE_TYPE, default=WeekendPreference.NORMAL,
        server_default=WeekendPreference.NORMAL.value, nullable=False,
    )

    employee: Mapped["Employee"] = relationship("Employee", back_populates="settings")

# ==========================================
#       Constraints & Assignments
# ==========================================

class WeeklyConstraint(Base):
    """
    An employee's availability for one constraints-board row (a ConstraintGroup) on one date.
    It applies to every shift of the group: cannot_work blocks each of them, must_work means one of them,
    and prefer_to is a soft wish for one of them (a penalty when missed, weighted by LocationWeights.prefer_to).
    """
    __tablename__ = "weekly_constraints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    # RESTRICT: a group with submitted constraints is never deleted, so no history is lost
    group_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("constraint_groups.id", ondelete="RESTRICT", name="fk_weekly_constraints_group_id"),
        index=True,
    )
    date: Mapped[date] = mapped_column(Date, index=True)
    constraint_type: Mapped[ConstraintType] = mapped_column(
        Enum(ConstraintType)
    )

    employee: Mapped["Employee"] = relationship("Employee", back_populates="constraints")

    __table_args__ = (
        UniqueConstraint("employee_id", "group_id", "date", name="uix_weekly_constraint_employee_group_date"),
    )

class EmployeeDefaultConstraint(Base):
    """
    An employee's recurring availability for one constraints-board row on one day of the week
    (0=Sunday ... 6=Saturday): the "default week". It is a template, not history: a week the
    employee hasn't submitted uses it (see default_constraints_service.effective_constraints).
    """
    __tablename__ = "employee_default_constraints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    employee_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("employees.id", ondelete="CASCADE", name="fk_employee_default_constraints_employee_id"),
        index=True,
    )
    group_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("constraint_groups.id", ondelete="CASCADE", name="fk_employee_default_constraints_group_id"),
        index=True,
    )
    day_of_week: Mapped[int] = mapped_column(Integer)
    constraint_type: Mapped[ConstraintType] = mapped_column(Enum(ConstraintType))

    employee: Mapped["Employee"] = relationship("Employee", back_populates="default_constraints")

    __table_args__ = (
        UniqueConstraint("employee_id", "group_id", "day_of_week", name="uix_default_constraint_employee_group_day"),
        CheckConstraint("day_of_week BETWEEN 0 AND 6", name="ck_default_constraint_day_of_week"),
    )


class WeeklyLongShift(Base):
    """
    An employee's consent to stretch one constraints-board row (a ConstraintGroup) on one date to a
    long, 12-hour shift. A row means yes. It is consent only, neither a wish nor a limit: it stands
    beside the cell's WeeklyConstraint, if any, and the engine and the schedule check ignore it.
    Read it through default_constraints_service.effective_long_shifts.
    """
    __tablename__ = "weekly_long_shifts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    employee_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("employees.id", ondelete="CASCADE", name="fk_weekly_long_shifts_employee_id"),
        index=True,
    )
    group_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("constraint_groups.id", ondelete="CASCADE", name="fk_weekly_long_shifts_group_id"),
        index=True,
    )
    date: Mapped[date] = mapped_column(Date, index=True)

    __table_args__ = (
        UniqueConstraint("employee_id", "group_id", "date", name="uix_weekly_long_shift_employee_group_date"),
    )


class EmployeeDefaultLongShift(Base):
    """
    The long-shift consents of the employee's default week: one constraints-board row on one day of
    the week (0=Sunday ... 6=Saturday). A week that uses the defaults uses these too.
    """
    __tablename__ = "employee_default_long_shifts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    employee_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("employees.id", ondelete="CASCADE", name="fk_employee_default_long_shifts_employee_id"),
        index=True,
    )
    group_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("constraint_groups.id", ondelete="CASCADE", name="fk_employee_default_long_shifts_group_id"),
        index=True,
    )
    day_of_week: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint("employee_id", "group_id", "day_of_week", name="uix_default_long_shift_employee_group_day"),
        CheckConstraint("day_of_week BETWEEN 0 AND 6", name="ck_default_long_shift_day_of_week"),
    )


class WeeklyNote(Base):
    """
    The employee's record for one week (starting Sunday): their free-text note, and when the week
    was submitted (saved, imported or frozen by publishing). A submitted week uses only its saved
    WeeklyConstraint rows, never the employee's default week.
    """
    __tablename__ = "weekly_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), nullable=False)
    week_start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    employee: Mapped["Employee"] = relationship("Employee", back_populates="weekly_notes")

    __table_args__ = (
        UniqueConstraint('employee_id', 'week_start_date', name='uix_employee_week'),
    )

class ScheduleWeek(Base):
    """Tracks the publish status (draft vs published) of a weekly schedule."""
    __tablename__ = "schedule_weeks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(ForeignKey("locations.id", ondelete="CASCADE"), index=True)
    week_start_date: Mapped[date] = mapped_column(Date, index=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    published_by_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)

    location: Mapped["Location"] = relationship("Location")
    published_by: Mapped[Optional["User"]] = relationship("User")

    __table_args__ = (
        UniqueConstraint("location_id", "week_start_date", name="uix_location_week"),
    )

class Assignment(Base):
    """The final schedule result."""
    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(ForeignKey("locations.id"))
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    shift_id: Mapped[int] = mapped_column(ForeignKey("shift_definitions.id"))
    date: Mapped[date] = mapped_column(Date, index=True)
    # The role filled in this shift. RESTRICT: a role in use can be archived but not deleted
    position_id: Mapped[int] = mapped_column(
        ForeignKey("positions.id", ondelete="RESTRICT", name="fk_assignments_position_id"), index=True
    )

    start_time: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    end_time: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    location: Mapped["Location"] = relationship("Location", back_populates="assignments")
    employee: Mapped["Employee"] = relationship("Employee", back_populates="assignments")
    shift_def: Mapped["ShiftDefinition"] = relationship("ShiftDefinition")
    position: Mapped["Position"] = relationship("Position")

    __table_args__ = (
        # One row per employee per shift and date (the Smart Sync key)
        UniqueConstraint("employee_id", "shift_id", "date", name="uix_assignment_employee_shift_date"),
    )

class ScheduleCopy(Base):
    """
    A named copy of a week's board, kept beside the real schedule (Assignment) so a scheduler can try
    for a better one. At most MAX_SCHEDULE_COPIES per location and week, one per slot.
    Never the real schedule: loading a copy only fills the web client's unsaved board.
    """
    __tablename__ = "schedule_copies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(
        ForeignKey("locations.id", ondelete="CASCADE", name="fk_schedule_copies_location_id")
    )
    week_start_date: Mapped[date] = mapped_column(Date)
    slot: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(40))
    # The cards as schemas.BoardPlacement. JSON without foreign keys on purpose: an old copy never
    # blocks deleting a shift, a role or an employee. schedule_copy_service drops stale ids on load.
    cards: Mapped[List[Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", name="fk_schedule_copies_created_by_user_id"), nullable=True
    )

    created_by: Mapped[Optional["User"]] = relationship("User")

    @property
    def created_by_name(self) -> Optional[str]:
        """Full name of whoever saved the copy; None once their user is deleted."""
        if self.created_by is None:
            return None
        return f"{self.created_by.first_name} {self.created_by.last_name}".strip() or None

    __table_args__ = (
        # Enforce the limit in the DB, so two schedulers saving at once can't pass it
        UniqueConstraint("location_id", "week_start_date", "slot", name="uq_schedule_copies_location_week_slot"),
        CheckConstraint(f"slot BETWEEN 1 AND {MAX_SCHEDULE_COPIES}", name="ck_schedule_copies_slot"),
    )

# ==========================================
#       User M2M Association Tables
# ==========================================
# Association table linking users to multiple clients
user_clients_association = Table(
    "user_clients",
    Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("client_id", Integer, ForeignKey("clients.id"), primary_key=True)
)

# Association table linking users to multiple specific locations
user_locations_association = Table(
    "user_locations",
    Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("location_id", Integer, ForeignKey("locations.id"), primary_key=True)
)

class User(Base):
    """
    Handles authentication and authorization (Identity).
    """
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String, unique=True, index=True)
    first_name: Mapped[str] = mapped_column(String, index=True)
    last_name: Mapped[str] = mapped_column(String, index=True)
    hashed_password: Mapped[str] = mapped_column(String)

    # Audit and tracking timestamps
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # Define the access level
    role: Mapped[RoleEnum] = mapped_column(
        Enum(RoleEnum, values_callable=lambda obj: [e.value for e in obj]),
        default=RoleEnum.EMPLOYEE
    )
    # Organization link - useful for Managers and Schedulers
    organization_id: Mapped[Optional[int]] = mapped_column(ForeignKey("organizations.id"), nullable=True)
    # If the user is an employee, link them to their scheduling data.
    employee_id: Mapped[Optional[int]] = mapped_column(ForeignKey("employees.id"), nullable=True)

    # Password reset fields
    reset_otp: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    reset_otp_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Wrong guesses of the current code; at auth_service.OTP_MAX_ATTEMPTS the code is cleared
    reset_otp_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    # Embedded in every JWT as 'ver'; bumping it invalidates all of the user's existing tokens
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    # Emails are stored lowercase so lookups are case-insensitive (see schemas.normalize_email)
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
    )

    # --- Relationships ---
    organization: Mapped[Optional["Organization"]] = relationship("Organization")
    employee: Mapped[Optional["Employee"]] = relationship("Employee", back_populates="user")


    # M2M relationships for specific access control
    clients: Mapped[List["Client"]] = relationship(
        "Client", secondary=user_clients_association
    )
    locations: Mapped[List["Location"]] = relationship(
        "Location", secondary=user_locations_association
    )


class ExternalAccount(Base):
    """
    A user's login to an external system (Yalam), saved so AutoShift can sync the constraints for them.
    The password is encrypted (app/core/credentials_crypto.py) and never returned or logged.
    """
    __tablename__ = "external_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source: Mapped[ConstraintSource] = mapped_column(
        Enum(ConstraintSource, name="constraint_source", values_callable=lambda obj: [e.value for e in obj])
    )
    username: Mapped[str] = mapped_column(String)
    password_encrypted: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # One saved login per user and system
    __table_args__ = (UniqueConstraint("user_id", "source", name="uq_external_accounts_user_source"),)


class YalamPostLink(Base):
    """
    Which of the location's shifts a Yalam post (עמדה) holds, for the schedule export. One row per
    (post, shift, role); a row without a role takes every role of the shift, and a shift's role rows win
    over it. A post may hold several shifts, and a shift may fill several posts (in the posts' order).
    Posts with no row are never touched by the export.
    """
    __tablename__ = "yalam_post_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(
        ForeignKey("locations.id", ondelete="CASCADE", name="fk_yalam_post_links_location_id"), index=True
    )
    # The post's id in Yalam (Site.Id) and its name when linked, for showing a post Yalam no longer lists
    yalam_site_id: Mapped[int] = mapped_column(Integer)
    yalam_site_name: Mapped[str] = mapped_column(String)
    shift_id: Mapped[int] = mapped_column(
        ForeignKey("shift_definitions.id", ondelete="CASCADE", name="fk_yalam_post_links_shift_id"), index=True
    )
    position_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("positions.id", ondelete="CASCADE", name="fk_yalam_post_links_position_id"), nullable=True
    )

    __table_args__ = (
        # NULLS NOT DISTINCT: one "every role" row per post and shift
        UniqueConstraint(
            "location_id", "yalam_site_id", "shift_id", "position_id",
            name="uq_yalam_post_links_post_shift_position", postgresql_nulls_not_distinct=True,
        ),
    )
