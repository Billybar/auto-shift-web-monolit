// src/features/constraints/hooks/useYalamSync.ts
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { syncConstraintsFromSource } from '@/api/constraints';
import { logError, toAppError } from '@/api/errors';
import { deleteExternalAccount, getExternalAccounts, saveExternalAccount, sendYalamCode } from '@/api/externalAccounts';
import { setLocationYalamUnit } from '@/api/locations';
import { allowedLocationsKey, yalamUnitsKey, yalamUnitsQuery } from '@/api/queries';
import { useAppLocation } from '@/context/useAppLocation';
import { useConfirm } from '@/context/confirmContext';
import { isYalamCodeRequired } from '@/hooks/useYalamCode';
import { upcomingSunday } from '@/lib/dates';
import { notify } from '@/lib/notify';
import { savedUnitOf, selectedUnitKeyOf, unitKey } from '@/lib/yalamUnits';
import type { ExternalAccount, ImportConstraintsResult, YalamUnitOption } from '@/types';
import { invalidateConstraintViews } from './constraintCaches';
import { isCleanImport } from './useImportConstraints';

export const externalAccountsKey = ['externalAccounts'] as const;

const NO_UNITS: YalamUnitOption[] = [];

/**
 * The constraints sync from Yalam, with no exported file:
 * 1. No saved login: a username / password form. The server signs in to check it before saving it, and
 *    Yalam usually texts a code first: `codeStep` then asks for it.
 * 2. A saved login: the location's Yalam unit (remembered once picked) and the week, then "sync now".
 * Once Yalam ends the server's session, listing the units or syncing needs a new code: `codeStep` again.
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
    // The masked phone that got the code of a login being connected; null while none is waited for
    const [connectCodeSentTo, setConnectCodeSentTo] = useState<string | null>(null);

    // --- The unit and the week ---
    const unitsQuery = useQuery(yalamUnitsQuery(active && !!account && !isReplacingAccount));
    const units = unitsQuery.data ?? NO_UNITS;
    const [chosenUnitKey, setUnitKey] = useState('');
    const savedKey = savedUnit ? unitKey(savedUnit) : '';
    const selectedUnitKey = selectedUnitKeyOf(chosenUnitKey, savedKey, units);
    const [weekStart, setWeekStart] = useState<string>(() => upcomingSunday());
    const [validationError, setValidationError] = useState<string | null>(null);
    // A failed disconnect, shown in the panel (the dialog stays open)
    const [disconnectError, setDisconnectError] = useState<string | null>(null);

    const putAccount = (saved: ExternalAccount | null) =>
        queryClient.setQueryData<ExternalAccount[]>(externalAccountsKey, (old = []) => [
            ...old.filter(a => a.source !== 'yalam'),
            ...(saved ? [saved] : []),
        ]);

    const handleConnected = (saved: ExternalAccount) => {
        putAccount(saved);
        setReplacingAccount(false);
        setConnectCodeSentTo(null);
        setPassword('');
        // Another login may see other units
        setUnitKey('');
        queryClient.removeQueries({ queryKey: yalamUnitsKey });
        notify.success('חשבון Yalam חובר', 'מעכשיו אפשר לסנכרן אילוצים בלחיצה אחת.');
    };

    const sendLogin = () => saveExternalAccount('yalam', { username: username.trim(), password });

    const connectMutation = useMutation({
        mutationFn: sendLogin,
        onSuccess: ({ account: saved, code_sent_to }) => {
            if (saved) handleConnected(saved);
            else setConnectCodeSentTo(code_sent_to ?? '');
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
            syncMutation.reset();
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

    /** Signed in again with the saved login: load what failed. The user presses sync again. */
    const handleSignedInAgain = (saved: ExternalAccount) => {
        putAccount(saved);
        syncMutation.reset();
        if (unitsQuery.isError) void unitsQuery.refetch();
    };

    const needsCode = !showLoginForm
        && (isYalamCodeRequired(syncMutation.error) || (!unitsQuery.isFetching && isYalamCodeRequired(unitsQuery.error)));
    // The SMS code to ask for now, as the props of YalamCodeForm. Connecting: the login isn't saved yet, so a
    // new code means sending it again.
    const codeStep = showLoginForm && connectCodeSentTo !== null
        ? { initialSentTo: connectCodeSentTo, sendCode: sendLogin, onSignedIn: handleConnected }
        : needsCode
            ? { initialSentTo: null, sendCode: sendYalamCode, onSignedIn: handleSignedInAgain }
            : null;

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
        // The SMS code
        codeStep,
        // Back to the username and password
        cancelConnectCode: () => setConnectCodeSentTo(null),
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
