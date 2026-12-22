// src/api/queries.ts
// Query keys and fetchers for data that more than one screen reads, so they share one cached copy.
// A query that takes an id is disabled until the id is set. Data shaped for one screen stays in that
// screen's hook.
import { queryOptions } from '@tanstack/react-query';
import type { QueryClient } from '@tanstack/react-query';
import { getAllLocations, getClients, getOrganizations, getStaffUsers } from './admin';
import { getSchedulePublication } from './assignments';
import { getConstraintGroups } from './constraintGroups';
import { getConstraintSubmissionStatus, getDefaultConstraints, getEmployeeConstraints } from './constraints';
import { getDemoStatus } from './demo';
import { getEmployeesByLocation } from './employees';
import { getYalamUnits } from './externalAccounts';
import { getAllowedLocations, getDemandTemplate, getLocationRules } from './locations';
import { getPositions } from './positions';
import { getShiftDefinitions } from './shiftDefinitions';
import type { User } from '@/types';

// --- Account ---

/** Every account's location list starts with this key; invalidate it after adding a location. */
export const allowedLocationsKey = ['locations', 'allowed'] as const;

/** The header's location picker. Keyed by the account, whose role picks the endpoint. */
export const allowedLocationsQuery = (user: Pick<User, 'email' | 'role'> | null) => queryOptions({
    queryKey: [...allowedLocationsKey, user?.email ?? null, user?.role ?? null],
    queryFn: () => getAllowedLocations(user!.role),
    enabled: !!user,
});

/** Every listing of the Yalam units starts with this key; drop it when the saved Yalam login changes. */
export const yalamUnitsKey = ['externalAccounts', 'yalam', 'units'] as const;

// Listing the units signs in to Yalam and walks its customers and branches, which is slow and counts
// against the per-user sign-in limit. A login's units rarely change, so the next opening reuses them.
const YALAM_UNITS_FRESH_MS = 10 * 60_000;

/** The Yalam units the saved login can see: the constraints sync and the schedule export pick from them. */
export const yalamUnitsQuery = (enabled = true) => queryOptions({
    queryKey: yalamUnitsKey,
    queryFn: getYalamUnits,
    enabled,
    staleTime: YALAM_UNITS_FRESH_MS,
    gcTime: YALAM_UNITS_FRESH_MS,
});

/** Whether this instance is the public demo. It never changes while the app runs. */
export const demoStatusQuery = () => queryOptions({
    queryKey: ['demo', 'status'],
    queryFn: getDemoStatus,
    staleTime: Infinity,
});

// --- Admin dashboard ---

export const organizationsQuery = () => queryOptions({ queryKey: ['admin', 'organizations'], queryFn: getOrganizations });
export const clientsQuery = () => queryOptions({ queryKey: ['admin', 'clients'], queryFn: getClients });
export const adminLocationsQuery = () => queryOptions({ queryKey: ['admin', 'locations'], queryFn: getAllLocations });
export const staffUsersQuery = () => queryOptions({ queryKey: ['admin', 'staffUsers'], queryFn: getStaffUsers });

// --- A location ---

export const shiftDefinitionsQuery = (locationId: number | null) => queryOptions({
    queryKey: ['shiftDefinitions', locationId],
    queryFn: () => getShiftDefinitions(locationId!),
    enabled: !!locationId,
});

/** The rows of the location's constraints board. */
export const constraintGroupsQuery = (locationId: number | null) => queryOptions({
    queryKey: ['constraintGroups', locationId],
    queryFn: () => getConstraintGroups(locationId!),
    enabled: !!locationId,
});

/** The location's roles, archived ones included (they label past assignments). */
export const positionsQuery = (locationId: number | null) => queryOptions({
    queryKey: ['positions', locationId],
    queryFn: () => getPositions(locationId!, true),
    enabled: !!locationId,
});

/** Every location's employee list starts with this key. */
export const employeesKey = ['employees'] as const;

export const employeesQuery = (locationId: number | null) => queryOptions({
    queryKey: [...employeesKey, locationId],
    queryFn: () => getEmployeesByLocation(locationId!),
    enabled: !!locationId,
});

export const demandTemplateQuery = (locationId: number | null) => queryOptions({
    queryKey: ['demandTemplate', locationId],
    queryFn: () => getDemandTemplate(locationId!),
    enabled: !!locationId,
});

/** The location's hard scheduling rules: edited in site settings and in a modal on the schedule page. */
export const locationRulesQuery = (locationId: number | null) => queryOptions({
    queryKey: ['locationRules', locationId],
    queryFn: () => getLocationRules(locationId!),
    enabled: !!locationId,
});

/**
 * Refreshes what a location's shifts feed: the shift list, the constraints-board rows built from
 * them, and the demand template (one row per shift). Call after a shift or a board row changes.
 */
export const invalidateLocationShifts = (queryClient: QueryClient, locationId: number) => Promise.all([
    queryClient.invalidateQueries({ queryKey: shiftDefinitionsQuery(locationId).queryKey }),
    queryClient.invalidateQueries({ queryKey: constraintGroupsQuery(locationId).queryKey }),
    queryClient.invalidateQueries({ queryKey: demandTemplateQuery(locationId).queryKey }),
]);

// --- A location's week ---

export const publicationQuery = (locationId: number | null, weekStart: string) => queryOptions({
    queryKey: ['publication', locationId, weekStart],
    queryFn: () => getSchedulePublication(locationId!, weekStart),
    enabled: !!locationId,
});

/** Every week's submission status starts with this key. */
export const constraintSubmissionsKey = ['constraintSubmissions'] as const;

/** The employees who haven't submitted constraints for the week. */
export const constraintSubmissionsQuery = (locationId: number | null, weekStart: string) => queryOptions({
    queryKey: [...constraintSubmissionsKey, locationId, weekStart],
    queryFn: () => getConstraintSubmissionStatus(locationId!, weekStart),
    enabled: !!locationId,
});

// --- An employee ---

/** Every employee's constraints start with this key. */
export const allEmployeeConstraintsKey = ['employeeConstraints'] as const;

/** Every week of the employee's constraints, as the API returns them, starts with this key. */
export const employeeConstraintsKey = (employeeId: number) => [...allEmployeeConstraintsKey, employeeId] as const;

/** One week of the employee's constraints, as the API returns them (one per shift of a board row). */
export const employeeConstraintsQuery = (employeeId: number, startDate: string, endDate: string) => queryOptions({
    queryKey: [...employeeConstraintsKey(employeeId), startDate, endDate],
    queryFn: () => getEmployeeConstraints(employeeId, startDate, endDate),
});

/** The employee's default week ("אילוצים קבועים"). */
export const defaultConstraintsQuery = (employeeId: number | undefined) => queryOptions({
    queryKey: ['defaultConstraints', employeeId ?? null],
    queryFn: () => getDefaultConstraints(employeeId!),
    enabled: !!employeeId,
});
