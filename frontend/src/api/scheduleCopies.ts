// src/api/scheduleCopies.ts
// Named copies of a week's board, kept beside the real schedule (see assignments.ts)
import { toAssignmentPayload } from './assignments';
import { apiClient } from './client';
import type { Assignment, ScheduleCopy, ScheduleCopyBoard } from '@/types';

export const getScheduleCopies = async (locationId: number, weekStart: string): Promise<ScheduleCopy[]> => {
    const response = await apiClient.get<ScheduleCopy[]>('/api/schedule-copies/', {
        params: { location_id: locationId, week_start_date: weekStart },
    });
    return response.data;
};

export interface NewScheduleCopy {
    name: string;
    assignments: Assignment[];
    // The copy this one takes the place of; needed once every place is used
    replaceId: number | null;
}

export const createScheduleCopy = async (locationId: number, weekStart: string, copy: NewScheduleCopy): Promise<ScheduleCopy> => {
    const response = await apiClient.post<ScheduleCopy>('/api/schedule-copies/', {
        location_id: locationId,
        week_start_date: weekStart,
        name: copy.name,
        assignments: toAssignmentPayload(copy.assignments),
        replace_id: copy.replaceId,
    });
    return response.data;
};

// The cards to put on the board; changes nothing on the server
export const loadScheduleCopy = async (copyId: number): Promise<ScheduleCopyBoard> => {
    const response = await apiClient.get<ScheduleCopyBoard>(`/api/schedule-copies/${copyId}`);
    return response.data;
};

export const deleteScheduleCopy = async (copyId: number): Promise<void> => {
    await apiClient.delete(`/api/schedule-copies/${copyId}`);
};
