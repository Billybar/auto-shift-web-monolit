import re

from pydantic import BaseModel, ConfigDict, Field, EmailStr, field_validator, model_validator, BeforeValidator, AfterValidator
from typing import Annotated, Any, List, Literal, Optional, Union
from datetime import date, datetime
from app.core.constants import DEFAULT_LOCATION_WEIGHTS, DEFAULT_POSITION_COLOR
from app.core.enums import (
    ConstraintSource, ConstraintType, DoubleShiftPreference, RoleEnum, ShiftCategory, ShiftDivider, SoftPreference,
    WeekendPreference, WorkStreakScope,
)
from app.core.shift_timing import normalize_clock


def normalize_email(value: str) -> str:
    """
    Canonical form of an email address: trimmed and lowercased.
    Emails are stored this way, so every lookup must normalize its input first.
    """
    return value.strip().lower()


def _strip_if_str(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


# EmailStr only lowercases the domain part, so lowercase the whole address after validation
NormalizedEmail = Annotated[EmailStr, BeforeValidator(_strip_if_str), AfterValidator(normalize_email)]


def _normalize_hex_color(value: Any) -> Any:
    """Accepts 'RRGGBB' or '#RRGGBB'; stores uppercase without '#', like Employee.color."""
    if not isinstance(value, str):
        return value
    value = value.strip().lstrip('#').upper()
    if not re.fullmatch(r'[0-9A-F]{6}', value):
        raise ValueError("color must be a 6-digit hex value, e.g. 94A3B8")
    return value


HexColor = Annotated[str, BeforeValidator(_normalize_hex_color)]
PositionName = Annotated[str, BeforeValidator(_strip_if_str), Field(min_length=1, max_length=40)]


def _require_sunday(value: date) -> date:
    if value.weekday() != 6:
        raise ValueError("week_start_date must be a Sunday")
    return value


WeekStartDate = Annotated[date, AfterValidator(_require_sunday)]
# Accepts 'H:MM', 'HH:MM' or 'HH:MM:SS' and stores 'HH:MM'. Only on input schemas, so rows saved
# before the validation still serialize
ShiftHours = Annotated[str, BeforeValidator(normalize_clock)]

# =======================
# Organization & Hierarchy
# =======================
class OrganizationBase(BaseModel):
    name: str

class OrganizationCreate(OrganizationBase):
    pass

class OrganizationResponse(OrganizationBase):
    id: int
    model_config = ConfigDict(from_attributes=True)

class ClientBase(BaseModel):
    name: str
    organization_id: int

class ClientCreate(ClientBase):
    pass

class ClientResponse(ClientBase):
    id: int
    model_config = ConfigDict(from_attributes=True)


# =======================
# Optimization Settings & Weights
# =======================

class EmployeeSettingsUpdate(BaseModel):
    min_shifts_per_week: Optional[int] = None
    max_shifts_per_week: Optional[int] = None
    target_shifts: Optional[int] = None
    max_nights: Optional[int] = None
    min_nights: Optional[int] = None
    max_mornings: Optional[int] = None
    min_mornings: Optional[int] = None
    max_evenings: Optional[int] = None
    min_evenings: Optional[int] = None
    rest_gap_pref: Optional[SoftPreference] = None
    two_rest_gaps_pref: Optional[SoftPreference] = None
    two_consecutive_nights_pref: Optional[SoftPreference] = None
    consecutive_nights_pref: Optional[SoftPreference] = None
    double_shift_pref: Optional[DoubleShiftPreference] = None
    weekend_pref: Optional[WeekendPreference] = None
    # The employee's comment (stored on Employee): leave it out to keep it, null clears it
    notes: Optional[str] = None

    @field_validator(
        'rest_gap_pref', 'two_rest_gaps_pref', 'two_consecutive_nights_pref', 'consecutive_nights_pref',
        'double_shift_pref', 'weekend_pref',
    )
    @classmethod
    def preference_not_null(cls, value):
        """Leave a level out to keep it; an explicit null is rejected (the columns are non-null)."""
        if value is None:
            raise ValueError("send a level, or leave the field out")
        return value

class EmployeeSettingsResponse(BaseModel):
    id: int
    min_shifts_per_week: int
    max_shifts_per_week: int
    target_shifts: Optional[int]
    max_nights: Optional[int]
    min_nights: Optional[int]
    max_mornings: Optional[int]
    min_mornings: Optional[int]
    max_evenings: Optional[int]
    min_evenings: Optional[int]
    rest_gap_pref: SoftPreference
    two_rest_gaps_pref: SoftPreference
    two_consecutive_nights_pref: SoftPreference
    consecutive_nights_pref: SoftPreference
    double_shift_pref: DoubleShiftPreference
    weekend_pref: WeekendPreference
    model_config = ConfigDict(from_attributes=True)

# =======================
# Location Weights
# =======================

class LocationWeightsBase(BaseModel):
    """
    Base properties for location optimization weights.
    We use ge=0 to ensure the user cannot send negative penalty weights.
    """
    target_shifts: int = Field(default=DEFAULT_LOCATION_WEIGHTS["target_shifts"], ge=0)
    rest_gap: int = Field(default=DEFAULT_LOCATION_WEIGHTS["rest_gap"], ge=0)
    two_rest_gaps: int = Field(default=DEFAULT_LOCATION_WEIGHTS["two_rest_gaps"], ge=0)
    consecutive_nights: int = Field(default=DEFAULT_LOCATION_WEIGHTS["consecutive_nights"], ge=0)
    two_consecutive_nights: int = Field(default=DEFAULT_LOCATION_WEIGHTS["two_consecutive_nights"], ge=0)
    max_nights: int = Field(default=DEFAULT_LOCATION_WEIGHTS["max_nights"], ge=0)
    max_mornings: int = Field(default=DEFAULT_LOCATION_WEIGHTS["max_mornings"], ge=0)
    max_evenings: int = Field(default=DEFAULT_LOCATION_WEIGHTS["max_evenings"], ge=0)
    min_nights: int = Field(default=DEFAULT_LOCATION_WEIGHTS["min_nights"], ge=0)
    min_mornings: int = Field(default=DEFAULT_LOCATION_WEIGHTS["min_mornings"], ge=0)
    min_evenings: int = Field(default=DEFAULT_LOCATION_WEIGHTS["min_evenings"], ge=0)
    secondary_position: int = Field(default=DEFAULT_LOCATION_WEIGHTS["secondary_position"], ge=0)
    prefer_to: int = Field(default=DEFAULT_LOCATION_WEIGHTS["prefer_to"], ge=0)
    weekend_fairness: int = Field(default=DEFAULT_LOCATION_WEIGHTS["weekend_fairness"], ge=0)
    other_position: int = Field(default=DEFAULT_LOCATION_WEIGHTS["other_position"], ge=0)
    position_fairness: int = Field(default=DEFAULT_LOCATION_WEIGHTS["position_fairness"], ge=0)

class LocationWeightsUpdate(LocationWeightsBase):
    """
    Used for updating weights from the UI form.
    Every field is optional: on an existing row only the fields sent are updated,
    and on a new row the missing fields take the defaults.
    """
    pass

class LocationWeightsResponse(LocationWeightsBase):
    """
    Returned to the client after fetch/update.
    """
    id: int
    location_id: int

    model_config = ConfigDict(from_attributes=True)

# =======================
# Location Rules
# =======================

class LocationRulesBase(BaseModel):
    """A location's hard scheduling rules. Each default is the engine's behaviour before the rule existed."""
    # Whether "at most 6 work days in a row" counts the end of the previous week (rolling) or only this week
    work_streak_scope: WorkStreakScope = WorkStreakScope.ROLLING
    # At most 3 weekends in a row (Friday evening / night, Saturday morning / evening), counting the previous weekends
    limit_weekend_streak: bool = False

class LocationRulesUpdate(LocationRulesBase):
    """Partial update (applied with exclude_unset): only the rules sent change; null is refused."""
    pass

class LocationRulesResponse(LocationRulesBase):
    # None when the location has no saved row yet (the defaults apply)
    id: Optional[int] = None
    location_id: int

    model_config = ConfigDict(from_attributes=True)

# =======================
# Locations
# =======================
class LocationBase(BaseModel):
    # Old clients may still send cycle_length / shifts_per_day; Pydantic ignores unknown fields
    name: str
    client_id: int

class LocationCreate(LocationBase):
    pass

class LocationResponse(LocationBase):
    id: int
    # The Yalam unit the constraints sync imports (all three or none; see PUT /{id}/yalam-unit)
    yalam_customer_id: Optional[int] = None
    yalam_branch_id: Optional[int] = None
    yalam_comp_id: Optional[int] = None
    # Embed weights directly into the location response
    weights: Optional["LocationWeightsResponse"] = None
    model_config = ConfigDict(from_attributes=True)

# =======================
# Positions (employee roles per shift)
# =======================
class PositionCreate(BaseModel):
    location_id: int
    name: PositionName
    color: HexColor = DEFAULT_POSITION_COLOR
    # Omitted: placed after the location's last role
    sort_order: Optional[int] = Field(default=None, ge=0)

class PositionUpdate(BaseModel):
    """Partial update; is_active=False archives the role, True restores it."""
    name: Optional[PositionName] = None
    color: Optional[HexColor] = None
    sort_order: Optional[int] = Field(default=None, ge=0)
    is_active: Optional[bool] = None

class PositionResponse(BaseModel):
    id: int
    location_id: int
    name: str
    color: str
    sort_order: int
    is_active: bool
    model_config = ConfigDict(from_attributes=True)

# =======================
# Employees
# =======================
class EmployeeBase(BaseModel):
    location_id: int # Changed from workplace_id
    color: Optional[str] = "FFFFFF"
    is_active: Optional[bool] = True
    notes: Optional[str] = None

    # NEW: External Integrations (Optional)
    yalam_id: Optional[str] = None
    mishmarot_id: Optional[str] = None
    shiftorg_id: Optional[str] = None

class EmployeeCreate(EmployeeBase):
    """
    Unified schema for creating an Employee and their associated User.
    Inherits Employee fields (location_id, notes, etc.) from EmployeeBase,
    and adds the required User fields here.
    """
    first_name: str
    last_name: str
    email: NormalizedEmail
    password: str

    # Roles the employee can fill (active roles of their location). Omitted or empty in a
    # location with exactly one active role: the employee gets that role.
    position_ids: Optional[List[int]] = None
    # Must be one of position_ids; omitted means the first of them not ranked other
    primary_position_id: Optional[int] = None
    # The roles ranked other (the least wanted): a subset of position_ids without the primary.
    # Every other role is ranked secondary
    other_position_ids: Optional[List[int]] = None

class EmployeeResponse(EmployeeBase):
    id: int

    # All the employee's roles, archived ones included
    position_ids: List[int] = []
    primary_position_id: Optional[int] = None
    # The roles ranked other, archived ones included; the rest of position_ids but the primary are secondary
    other_position_ids: List[int] = []

    # Include related User data automatically
    user: Optional["UserResponse"] = None

    # Embed settings directly into the employee response
    settings: Optional[EmployeeSettingsResponse] = None
    model_config = ConfigDict(from_attributes=True)

class EmployeeUpdate(BaseModel):
    """
    Unified schema for updating an Employee and/or their associated User.
    All fields are optional because a PATCH/PUT might only update one field.
    """
    # Optional User fields
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[NormalizedEmail] = None
    # (Password update is usually handled in a separate dedicated endpoint for security)

    # Optional Employee fields
    location_id: Optional[int] = None
    color: Optional[str] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None
    yalam_id: Optional[str] = None
    mishmarot_id: Optional[str] = None
    shiftorg_id: Optional[str] = None

    # Replaces the employee's active roles; archived ones are kept
    position_ids: Optional[List[int]] = None
    # Omitted: the current primary if it is still in the set, otherwise the first id not ranked other
    primary_position_id: Optional[int] = None
    # Omitted: the current "other" roles that are still in the set and aren't the primary
    other_position_ids: Optional[List[int]] = None

# =======================
# Shifts Definition
# =======================

class ShiftDefinitionBase(BaseModel):
    """
    Shared properties for all Shift Definition schemas.
    """
    name: str = Field(..., description="Name of the shift, e.g., Morning, Evening")
    start_time: str = Field(..., description="Start time in HH:MM format")
    end_time: str = Field(..., description="End time in HH:MM format")

class ShiftDefinitionCreate(ShiftDefinitionBase):
    """
    Properties required explicitly for creation.
    """
    location_id: int
    start_time: ShiftHours = Field(..., description="Start time in HH:MM format")
    end_time: ShiftHours = Field(..., description="End time in HH:MM format")

class ShiftDefinitionUpdate(BaseModel):
    """
    Properties allowed to be updated.
    We don't inherit from Base here because all fields must be Optional for a PATCH/PUT request.
    Usually, location_id is not allowed to be updated once a shift is created.
    """
    name: Optional[str] = None
    start_time: Optional[ShiftHours] = None
    end_time: Optional[ShiftHours] = None
    # Display order within the location (see ShiftDefinition.sort_order)
    sort_order: Optional[int] = Field(default=None, ge=0)
    # The board's look of the shift (see ShiftDefinition.divider_below / color).
    # An explicit null color clears it; null on any other field means "no change"
    divider_below: Optional[ShiftDivider] = None
    color: Optional[HexColor] = None

class ShiftDefinitionResponse(ShiftDefinitionBase):
    """
    Properties returned to the client.
    Inherits name, start_time, end_time from Base.
    """
    id: int
    location_id: int
    # The constraints-board row this shift is marked through
    constraint_group_id: int
    # Display order within the location; lists come sorted by it, then by the hours
    sort_order: int
    # The line the board draws under the shift, and its background colour (hex without '#', None: none)
    divider_below: ShiftDivider
    color: Optional[str] = None
    # From the start time: morning from 04:00, evening from 12:00, night from 21:00.
    # None for a shift saved with invalid hours
    category: Optional[ShiftCategory] = None

    # Pydantic V2 syntax for ORM mode
    model_config = ConfigDict(from_attributes=True)


# =======================
# Constraint groups (constraints-board rows)
# =======================
class ConstraintGroupResponse(BaseModel):
    """A constraints-board row and its shifts, in the order of the work day."""
    id: int
    location_id: int
    # None: the board shows the names of the shifts
    name: Optional[str] = None
    shift_ids: List[int]


class ConstraintGroupUpdate(BaseModel):
    # An empty name clears it (the board then shows the shift names)
    name: Annotated[Optional[str], BeforeValidator(_strip_if_str), Field(max_length=40)] = None


class ConstraintGroupMerge(BaseModel):
    # The group merged into this one; its shifts and constraint rows move here
    source_group_id: int


class ConstraintGroupSplit(BaseModel):
    # The shift that moves out into a new row of its own
    shift_id: int


class ConstraintGroupMergeResponse(BaseModel):
    group: ConstraintGroupResponse
    # Constraint rows moved into the merged row
    moved: int
    # Rows not moved, because the merged row already had one for that employee and date (kept as history)
    conflicts: int


# =======================
# Shifts Demand
# =======================
class DemandTemplateCell(BaseModel):
    """One cell of a location's weekly template: a shift needs N people in a role on a weekday."""
    shift_id: int
    position_id: int
    day_of_week: int = Field(..., ge=0, le=6, description="0=Sunday, 6=Saturday")
    required_employees: int = Field(..., ge=0, le=50, description="Number of employees needed")

class DemandTemplateUpdate(BaseModel):
    """The full desired template for the location's active roles; cells left out (or 0) are cleared."""
    cells: List[DemandTemplateCell]

class DemandTemplateResponse(BaseModel):
    location_id: int
    # Only cells above 0, for active roles
    cells: List[DemandTemplateCell]

class ShiftDemandOverrideSet(BaseModel):
    """Payload for setting one role's demand on a specific date."""
    position_id: int
    required_employees: int = Field(..., ge=0, le=50, description="Number of employees needed on this specific date")

class ShiftDayDemandResponse(BaseModel):
    """One role's demand on one date, merging template and override."""
    shift_id: int
    position_id: int
    date: date
    required_employees: int
    is_override: bool

# =======================
# Schedule Publication
# =======================
class SchedulePublicationUpdate(BaseModel):
    location_id: int
    week_start_date: WeekStartDate
    is_published: bool

class SchedulePublicationResponse(BaseModel):
    location_id: int
    week_start_date: date
    is_published: bool
    published_at: Optional[datetime] = None
    published_by_user_id: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)

# =======================
# Assignment
# =======================
class AssignmentCreate(BaseModel):
    employee_id: int
    shift_id: int
    date: date
    # Installed mobile builds never send it: an existing row keeps its role, a new one gets one inferred
    position_id: Optional[int] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None

class AssignmentResponse(BaseModel):
    employee_id: int
    shift_id: int
    date: date
    position_id: int
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)

class AssignmentSyncResponse(BaseModel):
    added: int
    # Rows whose role or hours changed (kept in place, same id)
    updated: int
    removed: int
    unchanged: int

# =======================
# Auto-assign (engine) request and result
# =======================
class BoardPlacement(AssignmentCreate):
    """A card on the board as the web client shows it, always with its role."""
    position_id: int

class ScheduleCopyCreate(BaseModel):
    """Save the board, unsaved edits included, as a named copy of the week."""
    location_id: int
    week_start_date: WeekStartDate
    name: Annotated[str, BeforeValidator(_strip_if_str), Field(min_length=1, max_length=40)]
    assignments: List[BoardPlacement] = Field(..., min_length=1, max_length=2000)
    # The copy this one takes the place of; required once every slot is used
    replace_id: Optional[int] = None

class ScheduleCopyResponse(BaseModel):
    id: int
    slot: int
    name: str
    created_at: datetime
    # None once the user who saved it was deleted
    created_by_name: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)

class SkippedCopyCard(BoardPlacement):
    """A card of the copy that no longer fits the location, left out of the loaded board."""
    reason: Literal["employee_gone", "shift_gone", "position_gone"]

class ScheduleCopyBoardResponse(BaseModel):
    """What to put on the board when a copy is loaded."""
    assignments: List[BoardPlacement]
    skipped: List[SkippedCopyCard]

class FrozenRow(BaseModel):
    """A board row: one role of one shift, for the whole week."""
    shift_id: int
    position_id: int

class FrozenCard(BaseModel):
    """One card on the board; its role and hours are read from the board itself."""
    employee_id: int
    shift_id: int
    date: date

class AutoScheduleFreeze(BaseModel):
    """
    The parts of the board auto-assign leaves exactly as they are, empty slots included. A cell is
    frozen when its row, its date or its employee is. A card frozen on its own stays too, but the
    other slots of its cell are still filled. Ids, dates and cards that match nothing are ignored.
    """
    # The whole week's board, unsaved edits included
    assignments: List[BoardPlacement]
    rows: List[FrozenRow] = []
    dates: List[date] = []
    employee_ids: List[int] = []
    cards: List[FrozenCard] = []

class DraftAssignment(BaseModel):
    location_id: int
    employee_id: int
    shift_id: int
    position_id: int
    date: date
    # The card's own hours, null for its shift's: a frozen card's as sent, or those of a card made long
    start_time: Optional[str] = None
    end_time: Optional[str] = None

class UnfilledSlot(BaseModel):
    shift_id: int
    position_id: int
    date: date
    missing: int

class LongCover(BaseModel):
    """
    A slot that needs nobody because two employees who agreed to a long shift cover it from the shifts
    around it (only with use_long_shifts). It isn't in unfilled_slots.
    """
    shift_id: int
    position_id: int
    date: date
    # The one who stays late, then the one who comes early
    employee_ids: List[int]

class EmployeeSkippedWarning(BaseModel):
    """Active employee with no active role: left out of auto-assign."""
    code: Literal["employee_skipped_no_positions"] = "employee_skipped_no_positions"
    employee_id: int

class MustWorkIgnoredWarning(BaseModel):
    """MUST_WORK on a board row whose shifts need none of the employee's roles that day (shift_id: its first shift)."""
    code: Literal["must_work_ignored"] = "must_work_ignored"
    employee_id: int
    shift_id: int
    date: date

class MustWorkFrozenWarning(BaseModel):
    """MUST_WORK that couldn't be kept around the frozen parts (shift_id: one of the board row's shifts)."""
    code: Literal["must_work_frozen"] = "must_work_frozen"
    employee_id: int
    shift_id: int
    date: date

class MinShiftsLoweredWarning(BaseModel):
    """
    The week couldn't give the employee their weekly minimum within the rules and the marks (or
    around the frozen parts), so it was lowered. The engine lowers minimums only when nothing else
    works, by the smallest total, spread as evenly as possible between the employees.
    """
    code: Literal["min_shifts_lowered"] = "min_shifts_lowered"
    employee_id: int
    requested: int
    applied: int

class MinShiftsCutUnprovenWarning(BaseModel):
    """The engine ran out of time before proving that the lowered minimums are the smallest cut possible."""
    code: Literal["min_shifts_cut_unproven"] = "min_shifts_cut_unproven"

class MustWorkOverDemandWarning(BaseModel):
    """A role slot staffed `extra` people above its demand, because more employees have a MUST_WORK on it."""
    code: Literal["must_work_over_demand"] = "must_work_over_demand"
    shift_id: int
    position_id: int
    date: date
    extra: int

AutoScheduleWarning = Annotated[
    Union[
        EmployeeSkippedWarning, MustWorkIgnoredWarning, MustWorkFrozenWarning, MinShiftsLoweredWarning,
        MinShiftsCutUnprovenWarning, MustWorkOverDemandWarning,
    ],
    Field(discriminator="code"),
]

# =======================
# Schedule check (the board against the engine's rules)
# =======================
class ScheduleCell(BaseModel):
    """A placement on the board: the employee's row in this shift and date."""
    shift_id: int
    date: date

class _ScheduleIssue(BaseModel):
    employee_id: int
    # The placements to mark on the board; empty for weekly totals and missed requests
    cells: List[ScheduleCell] = []

class _RuleViolation(_ScheduleIssue):
    # The employee's MUST_WORK marks alone break the rule: auto-assign lets them win over it
    by_must_work: bool = False

class TwoShiftsSameDayViolation(_RuleViolation):
    code: Literal["two_shifts_same_day"] = "two_shifts_same_day"
    date: date

class ShortRestViolation(_RuleViolation):
    """Less than the minimum rest (7:45) between two shifts; negative when they overlap."""
    code: Literal["short_rest"] = "short_rest"
    rest_minutes: int
    # Counted from the employee's last shift of the previous week (cells then holds one placement)
    from_previous_week: bool = False

class WorkStreakViolation(_RuleViolation):
    """More days in a row than the limit; cells: the days past it. Counts the end of the previous week
    unless the location's work_streak_scope is 'week'."""
    code: Literal["work_streak"] = "work_streak"
    days: int
    limit: int
    # The run began in the previous week (only possible with work_streak_scope 'rolling')
    from_previous_week: bool = False

class WeekendStreakViolation(_RuleViolation):
    """Weekend shifts that make more weekends in a row than the limit (the location's limit_weekend_streak);
    cells: this week's weekend shifts; count: the weekends in a row, the previous ones included."""
    code: Literal["weekend_streak"] = "weekend_streak"
    count: int
    limit: int

class CannotWorkViolation(_RuleViolation):
    code: Literal["cannot_work"] = "cannot_work"
    shift_id: int
    date: date

class MustWorkMissedViolation(_RuleViolation):
    """No shift of a MUST_WORK board row (shift_ids: its shifts)."""
    code: Literal["must_work_missed"] = "must_work_missed"
    shift_ids: List[int]
    date: date

class MaxShiftsViolation(_RuleViolation):
    code: Literal["max_shifts"] = "max_shifts"
    count: int
    limit: int

class PositionNotHeldViolation(_RuleViolation):
    code: Literal["position_not_held"] = "position_not_held"
    position_id: int
    shift_id: int
    date: date

ScheduleViolation = Annotated[
    Union[
        TwoShiftsSameDayViolation, ShortRestViolation, WorkStreakViolation, WeekendStreakViolation,
        CannotWorkViolation, MustWorkMissedViolation, MaxShiftsViolation, PositionNotHeldViolation,
    ],
    Field(discriminator="code"),
]

class AutoScheduleResponse(BaseModel):
    status: Literal["OPTIMAL", "FEASIBLE", "FAILED"]
    # Set when FAILED: 'time_limit', or 'infeasible' (the hard rules contradict each other; a guard:
    # the rules give way to MUST_WORK marks and a freeze has slack)
    failure_reason: Optional[Literal["infeasible", "time_limit"]] = None
    # Total penalty of the draft (lower is better); None when FAILED
    penalty_score: Optional[int] = None
    draft_assignments: List[DraftAssignment] = []
    unfilled_slots: List[UnfilledSlot] = []
    long_covers: List[LongCover] = []
    warnings: List[AutoScheduleWarning] = []
    # The hard rules the draft breaks because MUST_WORK marks win over them (by_must_work is set)
    rule_breaks: List[ScheduleViolation] = []

class MinShiftsWarning(_ScheduleIssue):
    """
    Fewer shifts than the employee's weekly minimum, as requested. Not a violation: the engine
    itself lowers a minimum when the week can't meet it.
    """
    code: Literal["min_shifts"] = "min_shifts"
    count: int
    limit: int

class ScheduleCheckResponse(BaseModel):
    # Hard rules the engine never breaks (soft rules are not checked)
    violations: List[ScheduleViolation] = []
    # Worth a look but not broken rules. One kind for now; make it a discriminated union when a second arrives
    warnings: List[MinShiftsWarning] = []

# =======================
# Constraints
# =======================
class WeeklyConstraintBase(BaseModel):
    employee_id: int
    date: date
    constraint_type: ConstraintType

class WeeklyConstraintCreate(WeeklyConstraintBase):
    """
    One mark on the constraints board. New clients send the row's group_id; installed mobile
    builds send a shift_id, which is read as the shift's group.
    """
    group_id: Optional[int] = None
    shift_id: Optional[int] = None

    @model_validator(mode="after")
    def _group_or_shift(self) -> "WeeklyConstraintCreate":
        if self.group_id is None and self.shift_id is None:
            raise ValueError("Either group_id or shift_id is required")
        return self

class WeeklyConstraintResponse(WeeklyConstraintBase):
    """
    A constraint as it applies to one shift: a row of a group with several shifts is returned once
    per shift, so clients that read shift_id (installed mobile builds) see every shift it covers.
    id is the stored row's id, shared by those items; None when the mark comes from the
    employee's default constraints (the week isn't submitted yet).
    """
    id: Optional[int] = None
    group_id: int
    shift_id: int

class LongShiftMark(BaseModel):
    """The employee can work this board row (group) as a long, 12-hour shift on this date."""
    group_id: int
    date: date

    model_config = ConfigDict(from_attributes=True)

# wrapper schema for Submitting Constraints + Note
class SyncConstraintsPayload(BaseModel):
    constraints: List[WeeklyConstraintCreate]
    note: Optional[str] = None
    # The whole range's long-shift marks (state replacement); left out, they stay as they are
    long_shifts: Optional[List[LongShiftMark]] = None

class SyncConstraintsResponse(BaseModel):
    detail: str
    saved_constraints_count: int

# wrapper schema for Reading Constraints + Note (For Manager/Employee view)
class WeeklyDataResponse(BaseModel):
    constraints: List[WeeklyConstraintResponse]
    note: Optional[str] = None
    # True when the week isn't submitted and shows the employee's default constraints
    uses_defaults: bool = False
    # One item per board row and date (not per shift, unlike constraints)
    long_shifts: List[LongShiftMark] = []

class DefaultConstraintItem(BaseModel):
    """One mark of the employee's default week: a board row (group) on a day of the week."""
    group_id: int
    # 0 = Sunday ... 6 = Saturday
    day_of_week: int = Field(ge=0, le=6)
    constraint_type: ConstraintType

    model_config = ConfigDict(from_attributes=True)

class DefaultLongShiftMark(BaseModel):
    """The employee can usually work this board row (group) as a long shift on this day of the week."""
    group_id: int
    # 0 = Sunday ... 6 = Saturday
    day_of_week: int = Field(ge=0, le=6)

    model_config = ConfigDict(from_attributes=True)

class DefaultConstraintsPayload(BaseModel):
    """The employee's whole default week (state replacement)."""
    constraints: List[DefaultConstraintItem]
    # Left out, the default long-shift marks stay as they are
    long_shifts: Optional[List[DefaultLongShiftMark]] = None

class DefaultConstraintsResponse(BaseModel):
    employee_id: int
    constraints: List[DefaultConstraintItem]
    long_shifts: List[DefaultLongShiftMark] = []

class ConstraintSubmissionStatusResponse(BaseModel):
    """Employees of the location whose week isn't submitted yet (it shows their defaults)."""
    week_start: date
    pending_employee_ids: List[int]

class MissingExternalEmployee(BaseModel):
    """An employee of the external system that no employee in the location is linked to."""
    external_id: str
    # As the system shows it; None when the export has no name for them
    name: Optional[str] = None

class NoConstraintsEmployee(BaseModel):
    """An employee of the location that the import updated with an empty week (no mark at all)."""
    employee_id: int
    # The employee's name, or the external system's when they have no login; None when neither is known
    name: Optional[str] = None

class ImportConstraintsResponse(BaseModel):
    """Outcome of a constraints import from an external system's export."""
    status: Literal["success"]
    # The system the file came from: as chosen, or detected from the HTML
    source: ConstraintSource
    processed_employees_count: int
    imported_notes_count: int
    # Employees found in the file that no employee in this location is linked to
    missing_employees: List[MissingExternalEmployee]
    # Linked employees the system has no mark at all for this week (often: they didn't submit)
    no_constraints_employees: List[NoConstraintsEmployee]
    # Mishmarot's constraints page only: the department it shows, and how many of its cells
    # have a status we don't know (nothing was imported from them)
    department: Optional[str] = None
    unrecognized_cells: int = 0

class ImportSyncRequest(BaseModel):
    """Syncs one week of constraints from an external system, with the user's saved login."""
    source: ConstraintSource
    location_id: int
    # Any date of the week; the week starts on its Sunday
    start_of_week: date

# =======================
# External system accounts (the constraints sync)
# =======================
class ExternalAccountSave(BaseModel):
    """A login to an external system. Checked by signing in before it is saved."""
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)

class ExternalAccountResponse(BaseModel):
    """A saved login. The password is never returned."""
    source: ConstraintSource
    username: str
    last_synced_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

class ExternalSignInResponse(BaseModel):
    """
    What a sign-in led to; exactly one is set. `code_sent_to` is the masked phone Yalam texted a code to
    (empty when Yalam doesn't say which): the sign-in waits for it, and a new login isn't saved yet.
    """
    account: Optional[ExternalAccountResponse] = None
    code_sent_to: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class YalamCodeVerify(BaseModel):
    """The code from Yalam's SMS."""
    code: str = Field(pattern=r"^[0-9]{6}$")

class YalamUnitIds(BaseModel):
    """A Yalam unit by its ids in Yalam: customer, branch and company."""
    customer_id: int = Field(gt=0)
    branch_id: int = Field(gt=0)
    comp_id: int = Field(gt=0)

class YalamUnitOptionResponse(YalamUnitIds):
    """A unit the saved Yalam login can see, with its names."""
    customer_name: str
    branch_name: str
    comp_name: str

# =======================
# Schedule export to Yalam (see schedule_export_service)
# =======================
class YalamPostResponse(BaseModel):
    """A post (עמדה) in the location's Yalam unit, as Yalam lists it for a week."""
    site_id: int
    name: str
    # The post's standard hours, "HH:MM"
    standard_start: str
    standard_end: str
    # How many employees the post takes on its busiest day
    slots: int
    # The days of the week the post has cells on
    days: List[date]
    # The location's shift with exactly the post's hours, when only one has them
    suggested_shift_id: Optional[int] = None

class YalamPostLinkItem(BaseModel):
    """A Yalam post holding one of the location's shifts; without a role, every role of the shift."""
    yalam_site_id: int = Field(gt=0)
    yalam_site_name: str = Field(max_length=200)
    shift_id: int
    position_id: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)

class YalamPostLinksUpdate(BaseModel):
    """The location's full set of post links (the desired final state)."""
    links: List[YalamPostLinkItem] = Field(max_length=500)

class YalamExportRequest(BaseModel):
    """A week to export. Any date of it; the week starts on its Sunday."""
    start_of_week: date

YalamExportSkipReason = Literal[
    "not_linked",          # no post holds the assignment's shift and role
    "no_yalam_code",       # the employee has no Yalam code (Employee.yalam_id)
    "not_in_yalam_unit",   # no employee of the Yalam unit has that code
    "invalid_hours",       # the shift's hours don't parse
    "no_cell_that_day",    # the posts aren't staffed that day in Yalam
    "no_free_slot",        # the posts are full that day
    "absent",              # Yalam says the employee is absent that day (checked on export)
]

class YalamExportItem(BaseModel):
    """One shift in an export's result."""
    # Ours; None for a shift that is only in Yalam
    employee_id: Optional[int] = None
    employee_name: str
    date: date
    shift_id: Optional[int] = None
    yalam_site_id: Optional[int] = None
    yalam_site_name: str = ""
    # The hours we send, "HH:MM" (for a Yalam-only shift: its hours in Yalam)
    start: str
    end: str
    # The hours in Yalam now, for an update
    yalam_start: Optional[str] = None
    yalam_end: Optional[str] = None
    reason: Optional[YalamExportSkipReason] = None
    # Yalam's warning text, when it gave one
    detail: str = ""

class YalamExportResult(BaseModel):
    """
    What an export would do (preview) or did (apply). Shifts only in Yalam are never removed:
    yalam_only lists them, for the manager to handle in Yalam.
    """
    start_of_week: date
    applied: bool
    added: List[YalamExportItem]
    updated: List[YalamExportItem]
    unchanged: List[YalamExportItem]
    skipped: List[YalamExportItem]
    yalam_only: List[YalamExportItem]
    # Apply only: the saves Yalam refused or didn't answer
    failed: List[YalamExportItem]
    # Apply only: saved, but Yalam warned (e.g. the employee has another shift that day)
    warnings: List[YalamExportItem]
    # How many of this unit's posts (those with cells in the week) have a link. 0 while the location's
    # links all belong to another Yalam unit: a location may span several, exported one at a time.
    linked_posts: int

# =======================
# Authentication & Tokens
# =======================
class Token(BaseModel):
    """
    Schema for the token response payload.
    """
    access_token: str
    token_type: str

class MessageResponse(BaseModel):
    """Plain confirmation message returned by actions with no resource body."""
    message: str

class DemoStatusResponse(BaseModel):
    """Whether this instance is the public demo, and how long a visitor's sandbox lives."""
    enabled: bool
    sandbox_ttl_hours: float

class DemoSwitchRequest(BaseModel):
    """The user of the visitor's sandbox to view the app as."""
    role: Literal["manager", "employee"]

# initial forgot-password request
class ForgotPasswordRequest(BaseModel):
    email: NormalizedEmail

# submitting the OTP and the new password
class ResetPasswordRequest(BaseModel):
    email: NormalizedEmail
    # OTP must be exactly 6 characters long
    otp: str = Field(..., min_length=6, max_length=6, description="6-digit OTP code")
    # Enforcing a minimum length for the new password
    new_password: str = Field(..., min_length=8, description="New password for the user")

# =======================
# Users
# =======================
class UserBase(BaseModel):
    email: NormalizedEmail
    first_name: str
    last_name: str
    role: RoleEnum = RoleEnum.EMPLOYEE
    # Organization ID is required for Managers/Schedulers, None for Global Admin
    organization_id: Optional[int] = None
    # employee_id can be None if the user is an Admin without a shift profile
    employee_id: Optional[int] = None

class StaffUserFields(BaseModel):
    """What an admin sets on a staff login (admin, manager or scheduler), at creation and on edit."""
    email: NormalizedEmail
    first_name: str = Field(..., min_length=1)
    last_name: str = Field(..., min_length=1)
    role: Literal[RoleEnum.ADMIN, RoleEnum.MANAGER, RoleEnum.SCHEDULER]

    # Required for managers and schedulers; a global admin has none of these
    organization_id: Optional[int] = None
    client_ids: List[int] = Field(default_factory=list)
    location_ids: List[int] = Field(default_factory=list)

class UserCreate(StaffUserFields):
    """
    Schema used by an admin to create a staff login.
    Employees are created through POST /api/employees/, which also builds their Employee row.
    """
    password: str = Field(..., min_length=8, description="Initial password for the user")

class UserUpdate(StaffUserFields):
    """Full desired state of a staff login. The password is left alone (users reset it themselves)."""

class UserResponse(UserBase):
    """
    Schema used when returning user data.
    Never expose the hashed_password here!
    """
    id: int

    created_at: datetime
    last_login: Optional[datetime] = None

    # Nested relationships populated by SQLAlchemy's ORM mode
    clients: List[ClientResponse] = []
    locations: List[LocationResponse] = []

    model_config = ConfigDict(from_attributes=True)
