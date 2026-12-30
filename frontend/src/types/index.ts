// src/types/index.ts


// Define the roles exactly as they will be represented in the system/JWT
export const UserRole = {
    EMPLOYEE: 'employee',
    SCHEDULER: 'scheduler',
    MANAGER: 'manager',
    ADMIN: 'admin',
} as const;

// Extract the type from the object values (replaces the type enum behavior)
export type UserRole = (typeof UserRole)[keyof typeof UserRole];

export interface User {
    email: string;
    first_name: string;
    last_name: string;
    role: UserRole;
    employee_id: number;
    locations?: LocationData[];
}

export interface UserResponse {
    id: number;
    email: string;
    first_name: string;
    last_name: string;
    created_at: string;
}

export interface AuthState {
    user: User | null;
    isAuthenticated: boolean;
    isLoading: boolean;
}

// Data returned from the FastAPI login endpoint
export interface LoginResponse {
    access_token: string;
    token_type: string;
}

// Public demo (mirrors DemoStatusResponse); `enabled` only on the demo instance
export interface DemoStatus {
    enabled: boolean;
    sandbox_ttl_hours: number;
}

export type DemoRole = 'manager' | 'employee';

export interface ForgotPasswordRequest {
    email: string;
}

export interface ResetPasswordRequest {
    email: string;
    otp: string;
    new_password: string;
}

export interface GenericResponse {
    message: string;
}

/**
 * Matches the EmployeeResponse schema from the FastAPI backend.
 */
export interface Employee {
    id: number;
    user?: UserResponse | null;
    location_id: number;
    color: string;
    is_active: boolean;
    notes?: string | null;
    settings?: EmployeeSettings | null;

    // External Integrations
    yalam_id?: string | null;
    mishmarot_id?: string | null;
    shiftorg_id?: string | null;

    // Roles (תפקידים) the employee can fill, archived ones included. Each has a rank: the primary,
    // the ones ranked other (the least wanted), and every other one is secondary
    position_ids: number[];
    primary_position_id: number | null;
    other_position_ids: number[];
}

/**
 * Matches the EmployeeCreate schema from the FastAPI backend.
 * Used when sending a POST request to create a new employee.
 */
export interface EmployeeCreate {
    email: string;
    password?: string; // Optional here because the same type might be used in generic forms, but required in the actual API call
    first_name: string;
    last_name: string;

    location_id: number;
    notes?: string | null;
    color: string;
    is_active: boolean;

    // External Integrations
    yalam_id?: string | null;
    mishmarot_id?: string | null;
    shiftorg_id?: string | null;

    // Omitted or empty in a location with one role: the employee gets that role
    position_ids?: number[];
    // One of position_ids; omitted means the first of them not ranked other
    primary_position_id?: number | null;
    // Ranked other: some of position_ids, never the primary. The rest are secondary
    other_position_ids?: number[];
}

export interface EmployeeUpdate {
    email?: string;
    first_name?: string;
    last_name?: string;
    location_id?: number;
    color?: string;
    is_active?: boolean;
    notes?: string | null;
    yalam_id?: string | null;
    mishmarot_id?: string | null;
    shiftorg_id?: string | null;
    // Replaces the active roles (archived ones are kept)
    position_ids?: number[];
    primary_position_id?: number | null;
    // Omitted: the current ones still in the set
    other_position_ids?: number[];
}

// How much an employee wants to fill one of their roles (PositionRank in app/core/enums.py)
export type PositionRank = 'primary' | 'secondary' | 'other';

// How much an employee minds a soft penalty; scales the location's weight for them (SoftPreference in app/core/enums.py)
export type SoftPreference = 'dont_care' | 'normal' | 'prefer_not' | 'avoid';

// Whether an employee may work 2 shifts in one work day, e.g. morning + night (DoubleShiftPreference in app/core/enums.py)
export type DoubleShiftPreference = 'not_allowed' | 'normal' | 'dont_care';

// How much an employee wants weekend shifts (Friday evening / night, Saturday morning / evening); scales the
// location's weekend_fairness weight for them (WeekendPreference in app/core/enums.py)
export type WeekendPreference = 'not_interested' | 'normal' | 'very_interested';

export interface EmployeeSettings {
    id: number;
    min_shifts_per_week: number;
    max_shifts_per_week: number;
    max_nights?: number;
    min_nights?: number;
    max_mornings?: number;
    min_mornings?: number;
    max_evenings?: number;
    min_evenings?: number;
    rest_gap_pref: SoftPreference;
    two_rest_gaps_pref: SoftPreference;
    two_consecutive_nights_pref: SoftPreference;
    consecutive_nights_pref: SoftPreference;
    double_shift_pref: DoubleShiftPreference;
    weekend_pref: WeekendPreference;
}

export interface EmployeeSettingsUpdate {
    min_shifts_per_week?: number;
    max_shifts_per_week?: number;
    max_nights?: number;
    min_nights?: number;
    max_mornings?: number;
    min_mornings?: number;
    max_evenings?: number;
    min_evenings?: number;
    rest_gap_pref?: SoftPreference;
    two_rest_gaps_pref?: SoftPreference;
    two_consecutive_nights_pref?: SoftPreference;
    consecutive_nights_pref?: SoftPreference;
    double_shift_pref?: DoubleShiftPreference;
    weekend_pref?: WeekendPreference;
    // The employee's comment, saved with the settings (left out keeps it, null clears it)
    notes?: string | null;
}

// --------------------------------
// --- Location & Weights Types ---
// --------------------------------
export interface Weights {
    id: number;
    target_shifts: number;
    rest_gap: number;
    two_rest_gaps: number;
    max_nights: number;
    max_mornings: number;
    max_evenings: number;
    min_nights: number;
    min_mornings: number;
    min_evenings: number;
    consecutive_nights: number;
    two_consecutive_nights: number;
    secondary_position: number;
    prefer_to: number;
    weekend_fairness: number;
    other_position: number;
    position_fairness: number;
}

export interface WeightsUpdate {
    target_shifts?: number;
    rest_gap?: number;
    two_rest_gaps?: number;
    max_nights?: number;
    max_mornings?: number;
    max_evenings?: number;
    min_nights?: number;
    min_mornings?: number;
    min_evenings?: number;
    consecutive_nights?: number;
    two_consecutive_nights?: number;
    secondary_position?: number;
    prefer_to?: number;
    weekend_fairness?: number;
    other_position?: number;
    position_fairness?: number;
}

// --------------------------------
// --- Positions (employee roles per shift) ---
// --------------------------------

/**
 * A role an employee fills in a shift (e.g. אחמ"ש, מאבטח), defined per location.
 * Matches PositionResponse. Called "position" because "role" is the login permission (UserRole).
 */
export interface Position {
    id: number;
    location_id: number;
    name: string;
    color: string; // hex without '#'
    sort_order: number;
    is_active: boolean; // false = archived: kept for history, no demand, not auto-assigned
}

export interface PositionCreate {
    location_id: number;
    name: string;
    color?: string;
    sort_order?: number;
}

export interface PositionUpdate {
    name?: string;
    color?: string;
    sort_order?: number;
    is_active?: boolean;
}

export interface LocationData {
    id: number;
    name: string;
    client_id: number;
    weights?: Weights;
    // The Yalam unit the constraints sync imports (all three or none)
    yalam_customer_id?: number | null;
    yalam_branch_id?: number | null;
    yalam_comp_id?: number | null;
}

// --------------------------------
// --- Admin Dashboard Types ---
// --------------------------------

export interface Organization {
    id: number;
    name: string;
}

export interface OrganizationCreate {
    name: string;
}

export interface Client {
    id: number;
    name: string;
    organization_id: number;
}

export interface ClientCreate {
    name: string;
    organization_id: number;
}

export interface LocationCreate {
    name: string;
    client_id: number;
}

export interface ShiftDefinitionCreate {
    name: string;
    location_id: number;
    start_time: string; // HH:MM
    end_time: string; // HH:MM
}

// A partial update; sort_order is the shift's place in the location's display order (>= 0).
// color: null clears it
export type ShiftDefinitionUpdate = Partial<Omit<ShiftDefinitionCreate, 'location_id'>> & {
    sort_order?: number;
    divider_below?: ShiftDivider;
    color?: string | null;
};

// Login roles an admin can create here; employees are added through employee management
export type StaffRole = Exclude<UserRole, 'employee'>;

export interface StaffUserCreate {
    email: string;
    first_name: string;
    last_name: string;
    password: string;
    role: StaffRole;
    organization_id: number | null;
    client_ids: number[];
    location_ids: number[];
}

export type StaffUserUpdate = Omit<StaffUserCreate, 'password'>;

// Matches UserResponse in app/core/schemas.py
export interface StaffUser {
    id: number;
    email: string;
    first_name: string;
    last_name: string;
    role: UserRole;
    organization_id: number | null;
    employee_id: number | null;
    created_at: string;
    last_login: string | null;
    clients: Client[];
    locations: LocationData[];
}

// --------------------------------
// --- Constraints Types ---
// --------------------------------

// prefer_to is a soft wish: auto-assign tries to give the employee one of the row's shifts
export type ConstraintType = 'cannot_work' | 'must_work' | 'prefer_to';

// A constraint covers a constraints-board row (group); the API returns it once per shift of the row.
// id is null when the mark comes from the employee's default constraints (the week isn't saved yet).
export interface WeeklyConstraint {
    id: number | null;
    employee_id: number;
    group_id: number;
    shift_id: number;
    date: string; // "YYYY-MM-DD"
    constraint_type: ConstraintType
}

export interface WeeklyConstraintCreate {
    employee_id: number;
    group_id: number;
    date: string;
    constraint_type: ConstraintType
}

// The employee agreed to work this board row as a long, 12-hour shift on this date. It stands beside
// the cell's constraint, if any, and auto-assign ignores it.
export interface LongShiftMark {
    group_id: number;
    date: string; // "YYYY-MM-DD"
}

export interface SyncConstraintsPayload {
    constraints: WeeklyConstraintCreate[];
    note?: string | null;
    // The week's long-shift marks (replaced as a whole); left out, they stay as they are
    long_shifts?: LongShiftMark[];
}

export interface WeeklyDataResponse {
    constraints: WeeklyConstraint[];
    note?: string | null;
    // True when the week isn't saved yet and shows the employee's default constraints
    uses_defaults: boolean;
    // One item per board row and date (constraints come once per shift of the row)
    long_shifts: LongShiftMark[];
}

// One mark of the employee's default week ("אילוצים קבועים"): a board row on a day of the week
export interface DefaultConstraint {
    group_id: number;
    day_of_week: number; // 0 = Sunday ... 6 = Saturday
    constraint_type: ConstraintType;
}

// A long-shift mark of the default week
export interface DefaultLongShiftMark {
    group_id: number;
    day_of_week: number; // 0 = Sunday ... 6 = Saturday
}

export interface DefaultConstraintsPayload {
    constraints: DefaultConstraint[];
    // Left out, the default long-shift marks stay as they are
    long_shifts?: DefaultLongShiftMark[];
}

export interface DefaultConstraintsResponse {
    employee_id: number;
    constraints: DefaultConstraint[];
    long_shifts: DefaultLongShiftMark[];
}

/** Employees of a location who haven't submitted the week (it shows their defaults). */
export interface ConstraintSubmissionStatus {
    week_start: string; // "YYYY-MM-DD", the Sunday of the week
    pending_employee_ids: number[];
}

export interface SyncConstraintsResponse {
    detail: string;
    saved_constraints_count: number;
}

export interface SchedulePublication {
    location_id: number;
    week_start_date: string; // "YYYY-MM-DD"
    is_published: boolean;
    published_at?: string | null;
    published_by_user_id?: number | null;
}

export interface Assignment {
    id?: number;          // optional for new shift created in the UI (there is no ID until we send to DB)
    location_id?: number;
    employee_id: number;
    shift_id: number;
    position_id: number;  // the role filled in this shift; the slot owns it
    date: string;         // comes from server as "YYYY-MM-DD"
    start_time?: string | null;
    end_time?: string | null;
}

// Result of POST /api/assignments/ (Smart Sync)
export interface AssignmentSyncResult {
    added: number;
    updated: number; // role or hours changed in place
    removed: number;
    unchanged: number;
}

/** A named copy of a week's board, kept beside the real schedule. Employees never see it. */
export interface ScheduleCopy {
    id: number;
    slot: number;
    name: string;
    created_at: string;
    // null once the user who saved it was deleted
    created_by_name: string | null;
}

/** A card of a copy that no longer fits the location, so it isn't loaded. */
export interface SkippedCopyCard extends Assignment {
    reason: 'employee_gone' | 'shift_gone' | 'position_gone';
}

/** GET /api/schedule-copies/{id}: what to put on the board. */
export interface ScheduleCopyBoard {
    assignments: Assignment[];
    skipped: SkippedCopyCard[];
}

// From the start time: morning from 04:00, evening from 12:00, night from 21:00
export type ShiftCategory = 'morning' | 'evening' | 'night';

// The line the board draws under a shift. auto: thick when the next shift's hours differ, thin when they are the same
export type ShiftDivider = 'auto' | 'none' | 'medium' | 'thick';

export interface ShiftDefinition {
    id: number;
    name: string;
    start_time: string;
    end_time: string;
    location_id: number;
    // The constraints-board row this shift is marked through
    constraint_group_id: number;
    category: ShiftCategory | null; // null when the saved hours are invalid
    // Display order, set from the board; ties (all 0 until someone reorders) fall back to the hours.
    // The API returns the list already sorted
    sort_order: number;
    // The board's look of the shift, set from its menu; display only
    divider_below: ShiftDivider;
    color: string | null; // background hex without '#', null for none
}

// A row of the constraints board: one or more shifts that employees mark together
export interface ConstraintGroup {
    id: number;
    location_id: number;
    name: string | null; // null: the board shows the shift names
    shift_ids: number[]; // in the order of the work day
}

export interface ConstraintGroupMergeResult {
    group: ConstraintGroup;
    moved: number; // constraints moved into the merged row
    conflicts: number; // constraints not moved (the row already had one that day), kept as history
}

// One role's demand on one date (template merged with the date's override)
export interface ShiftDayDemand {
    shift_id: number;
    position_id: number;
    date: string; // "YYYY-MM-DD"
    required_employees: number;
    is_override: boolean;
}

// One cell of a location's weekly template
export interface DemandTemplateCell {
    shift_id: number;
    position_id: number;
    day_of_week: number; // 0 = Sunday, 6 = Saturday
    required_employees: number;
}

export interface DemandTemplate {
    location_id: number;
    cells: DemandTemplateCell[]; // only cells above 0
}

// Whether "at most 6 work days in a row" counts the end of the previous week (rolling) or only this week
export type WorkStreakScope = 'rolling' | 'week';

// A location's hard scheduling rules (LocationRulesResponse). id is null until the location saves them
export interface LocationRules {
    id: number | null;
    location_id: number;
    work_streak_scope: WorkStreakScope;
    // At most 3 weekends in a row (Friday evening / night, Saturday morning / evening), counting the previous ones
    limit_weekend_streak: boolean;
}

export interface LocationWeights {
    id?: number;
    location_id?: number;
    target_shifts: number;
    rest_gap: number;
    two_rest_gaps: number;
    consecutive_nights: number;
    two_consecutive_nights: number;
    max_nights: number;
    max_mornings: number;
    max_evenings: number;
    min_nights: number;
    min_mornings: number;
    min_evenings: number;
    secondary_position: number;
    prefer_to: number;
    weekend_fairness: number;
    other_position: number;
    position_fairness: number;
}
// The external systems a constraints export comes from (backend ConstraintSource)
export type ImportSource = 'yalam' | 'mishmarot';

/** A saved login to an external system, for the constraints sync. The password never comes back. */
export interface ExternalAccount {
    source: ImportSource;
    username: string;
    last_synced_at: string | null;
}

/**
 * What a sign-in to an external system led to; exactly one is set. `code_sent_to` is the masked phone that
 * was texted a code ('' when the system doesn't say which); the sign-in waits for it.
 */
export interface ExternalSignIn {
    account: ExternalAccount | null;
    code_sent_to: string | null;
}

/** A Yalam unit by its ids in Yalam. */
export interface YalamUnit {
    customer_id: number;
    branch_id: number;
    comp_id: number;
}

/** A unit the saved Yalam login can see, with its names. */
export interface YalamUnitOption extends YalamUnit {
    customer_name: string;
    branch_name: string;
    comp_name: string;
}

// --------------------------------
// Schedule export to Yalam (/api/locations/{id}/yalam-export)
// --------------------------------

/** A post (עמדה) of the location's Yalam unit, as Yalam lists it for a week. */
export interface YalamPost {
    site_id: number;
    name: string;
    // The post's standard hours, "HH:MM"
    standard_start: string;
    standard_end: string;
    // How many employees it takes on its busiest day
    slots: number;
    // The days of the week it has cells on, "YYYY-MM-DD"
    days: string[];
    // The location's one shift with exactly the post's hours
    suggested_shift_id: number | null;
}

/** A Yalam post holding one of the location's shifts; position_id null = every role of the shift. */
export interface YalamPostLink {
    yalam_site_id: number;
    yalam_site_name: string;
    shift_id: number;
    position_id: number | null;
}

/** Why one of our shifts isn't sent to Yalam. */
export type YalamExportSkipReason =
    | 'not_linked'
    | 'no_yalam_code'
    | 'not_in_yalam_unit'
    | 'invalid_hours'
    | 'no_cell_that_day'
    | 'no_free_slot'
    | 'absent';

/** One shift in an export's result. */
export interface YalamExportItem {
    // Ours; null for a shift that is only in Yalam
    employee_id: number | null;
    employee_name: string;
    date: string;
    shift_id: number | null;
    yalam_site_id: number | null;
    yalam_site_name: string;
    // The hours sent, "HH:MM" (a Yalam-only shift: its hours in Yalam)
    start: string;
    end: string;
    // The hours in Yalam now, for an update
    yalam_start: string | null;
    yalam_end: string | null;
    reason: YalamExportSkipReason | null;
    // Yalam's warning text, when it gave one
    detail: string;
}

/** What an export would do (preview) or did (apply). Shifts only in Yalam are never removed. */
export interface YalamExportResult {
    start_of_week: string;
    applied: boolean;
    added: YalamExportItem[];
    updated: YalamExportItem[];
    unchanged: YalamExportItem[];
    skipped: YalamExportItem[];
    yalam_only: YalamExportItem[];
    // Apply only: the saves Yalam refused or didn't answer
    failed: YalamExportItem[];
    // Apply only: saved, but Yalam warned
    warnings: YalamExportItem[];
    // How many of this unit's posts have a link: 0 while all the location's links are of another unit
    linked_posts: number;
}

// Result of POST /api/constraints/import-html (constraints_import_service.process_external_constraints)
export interface ImportConstraintsResult {
    status: 'success';
    // As chosen, or detected from the file when no source was sent
    source: ImportSource;
    processed_employees_count: number;
    imported_notes_count: number;
    // Employees found in the file that no employee in this location is linked to
    missing_employees: MissingExternalEmployee[];
    // Linked employees the system has no mark at all for this week (often: they didn't submit)
    no_constraints_employees: NoConstraintsEmployee[];
    // Mishmarot's constraints page only: its department, and how many cells had a status we don't know
    department: string | null;
    unrecognized_cells: number;
}

// An employee of the external system that no employee in the location is linked to
export interface MissingExternalEmployee {
    external_id: string;
    // As the system shows it; null when the export has no name for them
    name: string | null;
}

// An employee of the location that the import updated with an empty week
export interface NoConstraintsEmployee {
    employee_id: number;
    // Their name, or the external system's when they have no login; null when neither is known
    name: string | null;
}

// The parts of the board auto-assign leaves exactly as they are, empty slots included: the optional
// body of POST /api/assignments/auto-generate/{location_id}. Nothing of it is saved.
export interface AutoScheduleFreeze {
    assignments: Assignment[]; // the whole week's board, unsaved edits included
    rows: { shift_id: number; position_id: number }[]; // one role of one shift, for the whole week
    dates: string[]; // "YYYY-MM-DD"
    employee_ids: number[];
    cards: { employee_id: number; shift_id: number; date: string }[]; // single cards; the rest of their cell stays open
}

// A role slot auto-assign could not fill
export interface UnfilledSlot {
    shift_id: number;
    position_id: number;
    date: string;
    missing: number;
}

// An empty slot two long cards cover, so it isn't in unfilled_slots
export interface LongCover {
    shift_id: number;
    position_id: number;
    date: string;
    employee_ids: number[]; // The one who stays late, then the one who comes early
}

// Inputs the engine set aside, keyed on `code`
export type AutoScheduleWarning =
    | { code: 'employee_skipped_no_positions'; employee_id: number }
    | { code: 'must_work_ignored'; employee_id: number; shift_id: number; date: string }
    // Couldn't be kept around the frozen parts
    | { code: 'must_work_frozen'; employee_id: number; shift_id: number; date: string }
    // Lowered only when the week couldn't meet it: by the smallest total, spread between the employees
    | { code: 'min_shifts_lowered'; employee_id: number; requested: number; applied: number }
    // The engine ran out of time before proving the lowered minimums are the smallest cut
    | { code: 'min_shifts_cut_unproven' }
    // More employees with a "must work" on the slot than its demand: all are placed, `extra` above it
    | { code: 'must_work_over_demand'; shift_id: number; position_id: number; date: string; extra: number };

// Result of POST /api/assignments/auto-generate/{location_id} (weekly_schedule_service.generate_weekly_schedule)
export interface AutoScheduleResult {
    status: 'OPTIMAL' | 'FEASIBLE' | 'FAILED';
    // Why FAILED: the time ran out ('infeasible' is a guard: the rules give way to "must work" marks)
    failure_reason: 'infeasible' | 'time_limit' | null;
    penalty_score: number | null; // Total penalties; lower is better
    draft_assignments: Assignment[]; // Empty when FAILED
    unfilled_slots: UnfilledSlot[];
    // Only from a run that may use long shifts; the two cards are in the draft with their 12-hour times
    long_covers: LongCover[];
    warnings: AutoScheduleWarning[];
    // The hard rules the draft breaks because "must work" marks win over them (by_must_work is set)
    rule_breaks: ScheduleViolation[];
}

// A placement on the board: the employee's row in this shift and date
export interface ScheduleCell {
    shift_id: number;
    date: string;
}

// Hard rules, keyed on `code`. `cells`: the placements to mark (empty for weekly totals).
// by_must_work: the employee's "must work" marks alone break it (auto-assign lets them win over the rule)
export type ScheduleViolation = { employee_id: number; cells: ScheduleCell[]; by_must_work?: boolean } & (
    | { code: 'two_shifts_same_day'; date: string }
    // Negative when the shifts overlap; from_previous_week: counted from last week's last shift
    | { code: 'short_rest'; rest_minutes: number; from_previous_week: boolean }
    // from_previous_week: the run began last week (only when the location counts last week)
    | { code: 'work_streak'; days: number; limit: number; from_previous_week?: boolean }
    | { code: 'weekend_streak'; count: number; limit: number }
    | { code: 'cannot_work'; shift_id: number; date: string }
    | { code: 'must_work_missed'; shift_ids: number[]; date: string }
    | { code: 'max_shifts'; count: number; limit: number }
    | { code: 'position_not_held'; position_id: number; shift_id: number; date: string }
);

// Worth a look but not broken rules: fewer shifts than the requested weekly minimum (the engine itself
// lowers a minimum the week can't meet)
export type ScheduleCheckWarning = { employee_id: number; cells: ScheduleCell[] } & (
    | { code: 'min_shifts'; count: number; limit: number }
);

// Result of POST /api/assignments/check/{location_id} (weekly_schedule_service.check_weekly_schedule); hard rules only
export interface ScheduleCheckResult {
    violations: ScheduleViolation[];
    warnings: ScheduleCheckWarning[];
}

// --- API errors ---

// Machine-readable codes the backend attaches to failures a user can act on.
// Mirrors ErrorCode in app/core/enums.py; keep the two in sync.
export type ErrorCode =
    | 'location_not_found'
    | 'schedule_no_active_employees'
    | 'import_invalid_file_type'
    | 'import_unreadable_file'
    | 'import_unsupported_encoding'
    | 'import_source_not_supported'
    | 'import_source_not_detected'
    | 'import_no_shift_definitions'
    | 'import_parse_failed'
    | 'import_week_mismatch'
    | 'position_name_taken'
    | 'position_in_use'
    | 'position_invalid'
    | 'employee_has_no_positions'
    | 'schedule_no_staffable_employees'
    | 'schedule_concurrent_edit'
    | 'schedule_copies_full'
    | 'shift_invalid_hours'
    | 'shift_in_use'
    | 'demo_limit_reached'
    | 'auth_rate_limited'
    | 'email_taken'
    | 'user_scope_invalid'
    | 'user_self_change_forbidden'
    | 'user_linked_to_employee'
    | 'external_account_missing'
    | 'external_login_failed'
    | 'external_two_factor'
    | 'external_code_required'
    | 'external_code_invalid'
    | 'external_code_expired'
    | 'external_fetch_failed'
    | 'external_unit_not_set'
    | 'external_rate_limited'
    | 'external_push_failed';

// Error body returned by the API. `detail` is a developer-facing string, or a list of
// field errors for request validation (422). `code` and `params` come only with AppError.
export interface ApiErrorBody {
    detail?: string | { loc: (string | number)[]; msg: string; type: string }[];
    code?: ErrorCode;
    params?: Record<string, unknown>;
}
