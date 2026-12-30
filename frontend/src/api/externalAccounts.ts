// frontend/src/api/externalAccounts.ts
// The current user's saved logins to external systems, for the constraints sync. Passwords are write-only.
import { apiClient } from './client';
import type { ExternalAccount, ExternalSignIn, ImportSource, YalamUnitOption } from '@/types';

export const getExternalAccounts = async (): Promise<ExternalAccount[]> => {
    const response = await apiClient.get<ExternalAccount[]>('/api/external-accounts/');
    return response.data;
};

/**
 * Saves the login after the server checks it by signing in; a wrong one is refused. When the system texts
 * a code to the phone, the login is saved only once that code is verified.
 */
export const saveExternalAccount = async (
    source: ImportSource,
    credentials: { username: string; password: string }
): Promise<ExternalSignIn> => {
    const response = await apiClient.put<ExternalSignIn>(`/api/external-accounts/${source}`, credentials, {
        timeout: 60_000,
    });
    return response.data;
};

export const deleteExternalAccount = async (source: ImportSource): Promise<void> => {
    await apiClient.delete(`/api/external-accounts/${source}`);
};

/** Signs in to Yalam with the saved login, which texts a code to the user's phone. */
export const sendYalamCode = async (): Promise<ExternalSignIn> => {
    const response = await apiClient.post<ExternalSignIn>('/api/external-accounts/yalam/send-code', undefined, {
        timeout: 60_000,
    });
    return response.data;
};

/** Completes the waiting Yalam sign-in with the code from the SMS. */
export const verifyYalamCode = async (code: string): Promise<ExternalAccount> => {
    const response = await apiClient.post<ExternalAccount>('/api/external-accounts/yalam/verify-code', { code }, {
        timeout: 60_000,
    });
    return response.data;
};

/** The Yalam units the saved Yalam login can see. */
export const getYalamUnits = async (): Promise<YalamUnitOption[]> => {
    const response = await apiClient.get<YalamUnitOption[]>('/api/external-accounts/yalam/units', {
        timeout: 60_000,
    });
    return response.data;
};
