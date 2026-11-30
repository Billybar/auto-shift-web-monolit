// src/features/constraints/hooks/useYalamSync.ts
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { syncConstraintsFromSource } from '@/api/constraints';
import { logError, toAppError } from '@/api/errors';
import { deleteExternalAccount, getExternalAccounts, getYalamUnits, saveExternalAccount } from '@/api/externalAccounts';
import { setLocationYalamUnit } from '@/api/locations';
import { allowedLocationsKey } from '@/api/queries';
import { useAppLocation } from '@/context/useAppLocation';
import { useConfirm } from '@/context/confirmContext';
import { upcomingSunday } from '@/lib/dates';
import { notify } from '@/lib/notify';
import type { ExternalAccount, ImportConstraintsResult, LocationData, YalamUnit, YalamUnitOption } from '@/types';
import { invalidateConstraintViews } from './constraintCaches';
import { isCleanImport } from './useImportConstraints';

export const externalAccountsKey = ['externalAccounts'] as const;
export const yalamUnitsKey = ['externalAccounts', 'yalam', 'units'] as const;

/** A unit's ids as one string, for a <select> value. */
export const unitKey = (unit: YalamUnit): string => `${unit.customer_id}:${unit.branch_id}:${unit.comp_id}`;

/** How a unit reads in the picker: the company, after its customer and branch when the login sees several. */
export const unitLabel = (unit: YalamUnitOption, units: YalamUnitOption[]): string => {
    const severalParents = new Set(units.map(u => `${u.customer_id}:${u.branch_id}`)).size > 1;
    return severalParents ? `${unit.customer_name} / ${unit.branch_name} / ${unit.comp_name}` : unit.comp_name;
};

const savedUnitOf = (location?: LocationData): YalamUnit | null =>
    location?.yalam_customer_id && location.yalam_branch_id && location.yalam_comp_id
        ? { customer_id: location.yalam_customer_id, branch_id: location.yalam_branch_id, comp_id: location.yalam_comp_id }
        : null;

const NO_UNITS: YalamUnitOption[] = [];

// Listing the units signs in to Yalam and walks its customers and branches, which is slow and counts
// against the per-user sign-in limit. A login's units rarely change, so reopening the modal reuses them.
const UNITS_FRESH_MS = 10 * 60_000;

/**
 * The constraints sync from Yalam, with no exported file:
 * 1. No saved login: a username / password form. The server signs in to check it before saving it.
 * 2. A saved login: the location's Yalam unit (remembered once picked) and the week, then "sync now".
 * A clean sync shows a toast; one that needs explaining is kept as `result`, like the file import.
 * Mount it once per opening, since it starts empty. While `active` is false (another tab of the modal
 * is shown) it fetches nothing.
 */
export function useYalamSync(locationId: number, active = true) {
    const queryClient = useQueryClient();
    const confirm = useConfirm();
    const { availableLocations } = useAppLocation();
    const savedUnit = savedUnitOf(availableLocations.find(loc => loc.id === locationId));

    // --- The saved login ---
    const accountsQuery = useQuery({ queryKey: externalAccountsKey, queryFn: getExternalAccounts, enabled: active });
    const account = accountsQuery.data?.find(a => a.source === 'yalam') ?? null;
    // Replacing the saved login shows the form again
    const [isReplacingAccount, setReplacingAccount] = useState(false);
    const showLoginForm = accountsQuery.isSuccess && (!account || isReplacingAccount);
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');

    // --- The unit and the week ---
    const unitsQuery = useQuery({
        queryKey: yalamUnitsKey,
        queryFn: getYalamUnits,
        enabled: active && !!account && !isReplacingAccount,
        staleTime: UNITS_FRESH_MS,
        gcTime: UNITS_FRESH_MS,
    });
    const units = unitsQuery.data ?? NO_UNITS;
    const [chosenUnitKey, setUnitKey] = useState('');
    const savedKey = savedUnit ? unitKey(savedUnit) : '';
    // The pick, else the location's saved unit, else the only one there is
    const selectedUnitKey = chosenUnitKey
        || (units.some(u => unitKey(u) === savedKey) ? savedKey : units.length === 1 ? unitKey(units[0]) : '');
    const [weekStart, setWeekStart] = useState<string>(() => upcomingSunday());
    const [validationError, setValidationError] = useState<string | null>(null);
    // A failed disconnect, shown in the panel (the dialog stays open)
    const [disconnectError, setDisconnectError] = useState<string | null>(null);

    const putAccount = (saved: ExternalAccount | null) =>
        queryClient.setQueryData<ExternalAccount[]>(externalAccountsKey, (old = []) => [
            ...old.filter(a => a.source !== 'yalam'),
            ...(saved ? [saved] : []),
        ]);

    const connectMutation = useMutation({
        mutationFn: () => saveExternalAccount('yalam', { username: username.trim(), password }),
        onSuccess: (saved) => {
            putAccount(saved);
            setReplacingAccount(false);
            setPassword('');
            // Another login may see other units
            setUnitKey('');
            queryClient.removeQueries({ queryKey: yalamUnitsKey });
            notify.success('חשבון Yalam חובר', 'מעכשיו אפשר לסנכרן אילוצים בלחיצה אחת.');
        },
        onError: (error) => logError('Failed to connect the Yalam account:', error),
    });

    const syncMutation = useMutation({
        mutationFn: async (unit: YalamUnitOption) => {
            // Remember the unit on the location, so the next sync is one click
            if (unitKey(unit) !== savedKey) {
                await setLocationYalamUnit(locationId, unit);
                await queryClient.invalidateQueries({ queryKey: allowedLocationsKey });
            }
            return syncConstraintsFromSource('yalam', weekStart, locationId);
        },
        onSuccess: (result) => {
            if (isCleanImport(result)) {
                notify.success('האילוצים סונכרנו מ-Yalam', `עודכנו אילוצים עבור ${result.processed_employees_count} עובדים.`);
            }
            void queryClient.invalidateQueries({ queryKey: externalAccountsKey });
            if (result.processed_employees_count > 0) return invalidateConstraintViews(queryClient);
        },
        onError: (error) => logError('Failed to sync constraints from Yalam:', error),
    });

    /** Checks and saves the login. */
    const connect = async (): Promise<void> => {
        if (!username.trim() || !password) {
            connectMutation.reset();
            setValidationError('יש להזין שם משתמש וסיסמה של Yalam.');
            return;
        }
        setValidationError(null);
        try {
            await connectMutation.mutateAsync();
        } catch {
            // Shown as `error`
        }
    };

    /** Forgets the saved login, after the user confirms. */
    const disconnect = async (): Promise<void> => {
        const confirmed = await confirm({
            title: 'לנתק את חשבון Yalam?',
            description: 'הסיסמה השמורה תימחק. כדי לסנכרן שוב יהיה צריך להזין אותה מחדש.',
            confirmText: 'נתק',
            tone: 'danger',
        });
        if (!confirmed) return;
        setDisconnectError(null);
        try {
            await deleteExternalAccount('yalam');
            putAccount(null);
            queryClient.removeQueries({ queryKey: yalamUnitsKey });
            setUnitKey('');
        } catch (error) {
            logError('Failed to disconnect the Yalam account:', error);
            setDisconnectError(toAppError(error).message);
        }
    };

    /** Runs the sync. Returns true for a clean sync, so the modal can close. */
    const sync = async (): Promise<boolean> => {
        const unit = units.find(u => unitKey(u) === selectedUnitKey);
        const missing = !unit ? 'יש לבחור את היחידה ב-Yalam.' : !weekStart ? 'יש לבחור את תאריך תחילת השבוע.' : null;
        if (missing || !unit) {
            syncMutation.reset();
            setValidationError(missing);
            return false;
        }
        setValidationError(null);
        setDisconnectError(null);
        try {
            return isCleanImport(await syncMutation.mutateAsync(unit));
        } catch {
            return false;
        }
    };

    const startReplacingAccount = () => {
        connectMutation.reset();
        syncMutation.reset();
        setValidationError(null);
        setDisconnectError(null);
        setUsername(account?.username ?? '');
        setReplacingAccount(true);
    };

    const cancelReplacingAccount = () => {
        connectMutation.reset();
        setValidationError(null);
        setReplacingAccount(false);
    };

    const failure = connectMutation.error ?? syncMutation.error;
    const error = validationError ?? (failure ? toAppError(failure).message : null);
    const result: ImportConstraintsResult | null =
        syncMutation.data && !isCleanImport(syncMutation.data) ? syncMutation.data : null;

    return {
        // Loading the saved login, and what went wrong
        isLoadingAccount: accountsQuery.isLoading,
        accountLoadError: accountsQuery.isError ? toAppError(accountsQuery.error).message : null,
        reloadAccount: () => void accountsQuery.refetch(),
        account,
        // The login form
        showLoginForm,
        isReplacingAccount,
        username,
        setUsername,
        password,
        setPassword,
        connect,
        isConnecting: connectMutation.isPending,
        startReplacingAccount,
        cancelReplacingAccount,
        disconnect,
        disconnectError,
        // The unit, the week and the sync
        units,
        isLoadingUnits: unitsQuery.isLoading,
        unitsLoadError: unitsQuery.isError ? toAppError(unitsQuery.error).message : null,
        reloadUnits: () => void unitsQuery.refetch(),
        selectedUnitKey,
        setUnitKey,
        weekStart,
        setWeekStart,
        sync,
        isSyncing: syncMutation.isPending,
        error,
        result,
    };
}

export type YalamSync = ReturnType<typeof useYalamSync>;
