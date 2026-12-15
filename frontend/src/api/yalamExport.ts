// frontend/src/api/yalamExport.ts
// The schedule export to Yalam: the location's Yalam posts, which of its shifts each post holds, and a
// week's export (preview, then apply). The server signs in with the user's saved Yalam login.
import { apiClient } from './client';
import type { YalamExportResult, YalamPost, YalamPostLink } from '@/types';

// Each call may sign in to Yalam first; apply also saves one shift at a time
const READ_TIMEOUT_MS = 60_000;
const APPLY_TIMEOUT_MS = 180_000;

const base = (locationId: number) => `/api/locations/${locationId}/yalam-export`;

/** The posts of the location's Yalam unit in the week, each with the shift whose hours match it. */
export const getYalamPosts = async (locationId: number, startOfWeek: string): Promise<YalamPost[]> => {
    const response = await apiClient.get<YalamPost[]>(`${base(locationId)}/posts`, {
        params: { start_of_week: startOfWeek },
        timeout: READ_TIMEOUT_MS,
    });
    return response.data;
};

export const getYalamPostLinks = async (locationId: number): Promise<YalamPostLink[]> => {
    const response = await apiClient.get<YalamPostLink[]>(`${base(locationId)}/links`);
    return response.data;
};

/** Replaces the location's post links with `links` (the desired final state). */
export const saveYalamPostLinks = async (locationId: number, links: YalamPostLink[]): Promise<YalamPostLink[]> => {
    const response = await apiClient.put<YalamPostLink[]>(`${base(locationId)}/links`, { links });
    return response.data;
};

/** What exporting the week's saved schedule would add and change. Writes nothing to Yalam. */
export const previewYalamExport = async (locationId: number, startOfWeek: string): Promise<YalamExportResult> => {
    const response = await apiClient.post<YalamExportResult>(
        `${base(locationId)}/preview`,
        { start_of_week: startOfWeek },
        { timeout: READ_TIMEOUT_MS },
    );
    return response.data;
};

/** Exports the week's saved schedule: adds and updates shifts in Yalam's draft (never removes or publishes). */
export const applyYalamExport = async (locationId: number, startOfWeek: string): Promise<YalamExportResult> => {
    const response = await apiClient.post<YalamExportResult>(
        `${base(locationId)}/apply`,
        { start_of_week: startOfWeek },
        { timeout: APPLY_TIMEOUT_MS },
    );
    return response.data;
};
