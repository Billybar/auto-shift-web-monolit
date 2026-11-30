// frontend/src/api/externalAccounts.ts
// The current user's saved logins to external systems, for the constraints sync. Passwords are write-only.
import { apiClient } from './client';
import type { ExternalAccount, ImportSource, YalamUnitOption } from '@/types';

export const getExternalAccounts = async (): Promise<ExternalAccount[]> => {
    const response = await apiClient.get<ExternalAccount[]>('/api/external-accounts/');
    return response.data;
};

/** Saves the login after the server checks it by signing in; a wrong one is refused. */
export const saveExternalAccount = async (
    source: ImportSource,
    credentials: { username: string; password: string }
): Promise<ExternalAccount> => {
    const response = await apiClient.put<ExternalAccount>(`/api/external-accounts/${source}`, credentials, {
        timeout: 60_000,
    });
    return response.data;
};

export const deleteExternalAccount = async (source: ImportSource): Promise<void> => {
    await apiClient.delete(`/api/external-accounts/${source}`);
};

/** The Yalam units the saved Yalam login can see. */
export const getYalamUnits = async (): Promise<YalamUnitOption[]> => {
    const response = await apiClient.get<YalamUnitOption[]>('/api/external-accounts/yalam/units', {
        timeout: 60_000,
    });
    return response.data;
};
