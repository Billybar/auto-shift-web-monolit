# Define user roles using an Enum
import enum


class RoleEnum(str, enum.Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    SCHEDULER = "scheduler"
    EMPLOYEE = "employee"


class ConstraintType(str, enum.Enum):
    CANNOT_WORK = "cannot_work"
    MUST_WORK = "must_work"
    PREFER_NOT = "prefer_not"
    PREFER_TO = "prefer_to"

# A shift's type, derived from its start time (see app/core/shift_timing.py)
class ShiftCategory(str, enum.Enum):
    MORNING = "morning"
    EVENING = "evening"
    NIGHT = "night"

# The line the board draws under a shift (ShiftDefinition.divider_below). AUTO: thick when the next
# shift's hours differ, thin when they are the same. Display only; the engine ignores it
class ShiftDivider(str, enum.Enum):
    AUTO = "auto"
    NONE = "none"
    MEDIUM = "medium"
    THICK = "thick"

# How much an employee minds a soft penalty (short rest, nights in a row); the solver multiplies
# the location's weight by SOFT_PREFERENCE_MULTIPLIER (app/core/constants.py)
class SoftPreference(str, enum.Enum):
    DONT_CARE = "dont_care"
    NORMAL = "normal"
    PREFER_NOT = "prefer_not"
    AVOID = "avoid"

# Whether an employee may work 2 shifts in one work day (e.g. a morning and that night), still
# MIN_REST apart: not at all (the default), with the location's rest_gap fine for a short rest
# between them, or with no fine
class DoubleShiftPreference(str, enum.Enum):
    NOT_ALLOWED = "not_allowed"
    NORMAL = "normal"
    DONT_CARE = "dont_care"

# How much an employee wants weekend shifts (Friday evening / night, Saturday morning / evening), which
# pay more: the solver multiplies the location's weekend_fairness weight by WEEKEND_PREFERENCE_MULTIPLIER
# (app/core/constants.py). NOT_INTERESTED gets them only when the others have clearly more (it is not a
# block; cannot_work marks are), VERY_INTERESTED takes as many as the other rules allow
class WeekendPreference(str, enum.Enum):
    NOT_INTERESTED = "not_interested"
    NORMAL = "normal"
    VERY_INTERESTED = "very_interested"

# How much an employee wants to fill one of their roles (EmployeePosition.rank). Auto-assign prefers
# the primary role (at most one per employee), then secondary (the default), then other; a shift in a
# secondary or other role costs the location's secondary_position / other_position weight
class PositionRank(str, enum.Enum):
    PRIMARY = "primary"
    SECONDARY = "secondary"
    OTHER = "other"

# Which days a location's "at most MAX_WORK_STREAK days in a row" rule counts (LocationRules):
# ROLLING (the default) carries over the trailing streak from the end of the previous week; WEEK
# counts only the days of the scheduled week (Sun-Sat), ignoring last week
class WorkStreakScope(str, enum.Enum):
    ROLLING = "rolling"
    WEEK = "week"

# Define allowed external sources
class ConstraintSource(str, enum.Enum):
    YALAM = "yalam"
    MISHMAROT = "mishmarot"


# failures a user can act on.
# Clients map them to their own (Hebrew) messages; keep in sync with ErrorCode in frontend/src/types/index.ts.
class ErrorCode(str, enum.Enum):
    LOCATION_NOT_FOUND = "location_not_found"
    SCHEDULE_NO_ACTIVE_EMPLOYEES = "schedule_no_active_employees"
    IMPORT_INVALID_FILE_TYPE = "import_invalid_file_type"
    IMPORT_UNREADABLE_FILE = "import_unreadable_file"
    IMPORT_UNSUPPORTED_ENCODING = "import_unsupported_encoding"
    IMPORT_SOURCE_NOT_SUPPORTED = "import_source_not_supported"
    IMPORT_SOURCE_NOT_DETECTED = "import_source_not_detected"
    IMPORT_NO_SHIFT_DEFINITIONS = "import_no_shift_definitions"
    IMPORT_PARSE_FAILED = "import_parse_failed"
    IMPORT_WEEK_MISMATCH = "import_week_mismatch"
    POSITION_NAME_TAKEN = "position_name_taken"
    POSITION_IN_USE = "position_in_use"
    POSITION_INVALID = "position_invalid"
    EMPLOYEE_HAS_NO_POSITIONS = "employee_has_no_positions"
    SCHEDULE_NO_STAFFABLE_EMPLOYEES = "schedule_no_staffable_employees"
    SCHEDULE_CONCURRENT_EDIT = "schedule_concurrent_edit"
    SCHEDULE_COPIES_FULL = "schedule_copies_full"
    SHIFT_INVALID_HOURS = "shift_invalid_hours"
    SHIFT_IN_USE = "shift_in_use"
    DEMO_LIMIT_REACHED = "demo_limit_reached"
    AUTH_RATE_LIMITED = "auth_rate_limited"
    EMAIL_TAKEN = "email_taken"
    USER_SCOPE_INVALID = "user_scope_invalid"
    USER_SELF_CHANGE_FORBIDDEN = "user_self_change_forbidden"
    USER_LINKED_TO_EMPLOYEE = "user_linked_to_employee"
    EXTERNAL_ACCOUNT_MISSING = "external_account_missing"
    EXTERNAL_LOGIN_FAILED = "external_login_failed"
    EXTERNAL_TWO_FACTOR = "external_two_factor"
    EXTERNAL_CODE_REQUIRED = "external_code_required"
    EXTERNAL_CODE_INVALID = "external_code_invalid"
    EXTERNAL_CODE_EXPIRED = "external_code_expired"
    EXTERNAL_FETCH_FAILED = "external_fetch_failed"
    EXTERNAL_UNIT_NOT_SET = "external_unit_not_set"
    EXTERNAL_RATE_LIMITED = "external_rate_limited"
    EXTERNAL_PUSH_FAILED = "external_push_failed"
