// frontend/src/api/assignments.ts
import { apiClient } from './client';
import type { Assignment, AssignmentSyncResult, AutoScheduleFreeze, AutoScheduleResult, ScheduleCheckResult, SchedulePublication } from '@/types';

// Fetch schedule for a specific week
export const getAssignments = async (locationId: number, startDate: string, endDate: string): Promise<Assignment[]> => {
    const response = await apiClient.get('/api/assignments/', {
        params: { location_id: locationId, start_date: startDate, end_date: endDate }
    });
    return response.data;
};

// Map to the AssignmentCreate schema expected by the backend
export const toAssignmentPayload = (assignments: Assignment[]) =>
    assignments.map(a => ({
        employee_id: a.employee_id,
        shift_id: a.shift_id,
        position_id: a.position_id,
        date: a.date,
        start_time: a.start_time,
        end_time: a.end_time
    }));

// Trigger the OR-Tools engine to generate a new schedule. With a freeze it schedules only the rest of the week.
// With useLongShifts it may cover a slot that would stay empty with two employees who agreed to a long shift.
export const generateAutoSchedule = async (
    locationId: number,
    startDate: string,
    freeze?: AutoScheduleFreeze,
    useLongShifts = false
): Promise<AutoScheduleResult> => {
    const payload = freeze ? { ...freeze, assignments: toAssignmentPayload(freeze.assignments) } : null;

    // Note: start_date is passed as a query parameter as expected by the backend
    const response = await apiClient.post<AutoScheduleResult>(`/api/assignments/auto-generate/${locationId}`, payload, {
        params: { start_date: startDate, ...(useLongShifts && { use_long_shifts: true }) },
        // The solver stops at SOLVER_MAX_SECONDS (60 s by default); allow well over that
        timeout: 300_000
    });
    return response.data;
};

// Smart Sync: sends the desired final state of the week; the server diffs it against the DB
export const saveAssignments = async (
    locationId: number,
    startDate: string,
    endDate: string,
    assignments: Assignment[]
): Promise<AssignmentSyncResult> => {
    const payload = toAssignmentPayload(assignments);

    // Send a POST request with query parameters and the payload body
    const response = await apiClient.post<AssignmentSyncResult>('/api/assignments/', payload, {
        params: {
            location_id: locationId,
            start_date: startDate,
            end_date: endDate
        }
    });
    
    return response.data;
};

// Checks the week's board as it is on screen (unsaved edits included) against the engine's rules; saves nothing
export const checkSchedule = async (
    locationId: number,
    startDate: string,
    assignments: Assignment[]
): Promise<ScheduleCheckResult> => {
    const response = await apiClient.post<ScheduleCheckResult>(
        `/api/assignments/check/${locationId}`,
        toAssignmentPayload(assignments),
        { params: { start_date: startDate } }
    );
    return response.data;
};

// ---- fetching and updating schedule publication status  ---
export const getSchedulePublication = async (locationId: number, weekStartDate: string): Promise<SchedulePublication> => {
    const response = await apiClient.get('/api/assignments/publication', {
        params: { location_id: locationId, week_start_date: weekStartDate }
    });
    return response.data;
};

export const setSchedulePublication = async (locationId: number, weekStartDate: string, isPublished: boolean): Promise<SchedulePublication> => {
    const response = await apiClient.put('/api/assignments/publication', {
        location_id: locationId,
        week_start_date: weekStartDate,
        is_published: isPublished
    });
    return response.data;
};