// src/features/constraints/hooks/useMishmarotSync.ts
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { importConstraintsFromHtml } from '@/api/constraints';
import { logError, toAppError } from '@/api/errors';
import { sundayOf, upcomingSunday } from '@/lib/dates';
import {
    type ExtensionFailure, type MishmarotDepartment, MishmarotExtensionError, isExtensionInstalled,
    listMishmarotDepartments, readMishmarotWeek, supportsExtension,
} from '@/lib/mishmarotExtension';
import { notify } from '@/lib/notify';
import type { ImportConstraintsResult } from '@/types';
import { invalidateConstraintViews } from './constraintCaches';
import { isCleanImport } from './useImportConstraints';

const EXTENSION_MESSAGES: Record<ExtensionFailure, string> = {
    not_installed: 'התוסף לא מגיב. ודא שהוא מותקן ופעיל, רענן את הדף ונסה שוב.',
    not_ready: 'דף האילוצים לא נפתח ב-Mishmarot. בלשונית שנפתחה, ודא שאתה מחובר ל-Mishmarot ולמחלקה, ואז חזור לכאן ונסה שוב.',
    no_department: 'לא נבחרה מחלקה ב-Mishmarot. בלשונית שנפתחה, לחץ "התחבר" ליד המחלקה הרצויה, ואז חזור לכאן ונסה שוב.',
    outdated: 'גרסת התוסף ישנה. רענן את התוסף בדף התוספים של הדפדפן, רענן את הדף הזה ונסה שוב.',
    unreadable_list: 'דף המחלקות נפתח ב-Mishmarot, אבל לא זוהתה בו רשימת מחלקות.',
    department_not_found: 'המחלקה שנבחרה לא נמצאת ברשימת המחלקות שלך ב-Mishmarot. רענן את הרשימה ובחר שוב.',
    wrong_department: 'Mishmarot הציג מחלקה אחרת מזו שנבחרה, ולכן לא יובא דבר. נסה שוב.',
    left_switched: 'לא יובא דבר, וייתכן ש-Mishmarot נשאר מחובר למחלקה אחרת. התחבר שוב למחלקה שלך לפני שתמשיך לעבוד שם.',
    tab_closed: 'הלשונית של Mishmarot נסגרה לפני שהקריאה הסתיימה. נסה שוב, והשאר אותה פתוחה עד שתיסגר מעצמה.',
    timeout: 'Mishmarot לא הגיב בזמן. נסה שוב.',
    failed: 'לא ניתן היה לקרוא את הנתונים מ-Mishmarot. נסה שוב.',
};

const messageOf = (error: unknown): string =>
    error instanceof MishmarotExtensionError ? EXTENSION_MESSAGES[error.reason] : toAppError(error).message;

// Loading the departments closes its tab, so there is no tab to send the user to
const listMessageOf = (error: unknown): string =>
    error instanceof MishmarotExtensionError && error.reason === 'not_ready'
        ? 'רשימת המחלקות לא נפתחה ב-Mishmarot. ודא שאתה מחובר ל-Mishmarot בדפדפן הזה ונסה שוב.'
        : messageOf(error);

// The departments and each location's choice are kept in this browser, beside the Mishmarot sign-in they
// belong to, so the list is read only once
const DEPARTMENTS_KEY = 'mishmarotDepartments';
const choiceKey = (locationId: number) => `mishmarotDepartment:${locationId}`;

const readStored = (key: string): string | null => {
    try {
        return localStorage.getItem(key);
    } catch {
        return null;
    }
};

const store = (key: string, value: string) => {
    try {
        localStorage.setItem(key, value);
    } catch {
        // No storage: it's only asked again next time
    }
};

const storedDepartments = (): MishmarotDepartment[] | undefined => {
    try {
        const saved: unknown = JSON.parse(readStored(DEPARTMENTS_KEY) ?? 'null');
        return Array.isArray(saved) && saved.length > 0 ? saved as MishmarotDepartment[] : undefined;
    } catch {
        return undefined;
    }
};

const NO_DEPARTMENTS: MishmarotDepartment[] = [];

/**
 * The constraints sync from Mishmarot: the browser extension reads the chosen week from the user's own
 * signed-in Mishmarot, for the department picked for this location, and the page it returns goes through the regular HTML import. A clean sync shows
 * a toast; one that needs explaining is kept as `result`. Mount it once per opening. While `active` is
 * false (another tab of the modal is shown) it doesn't look for the extension. When the departments can't
 * be listed (e.g. a user with a single one), the sync reads the department connected in Mishmarot.
 */
export function useMishmarotSync(locationId: number, active: boolean) {
    const queryClient = useQueryClient();
    const [weekStart, setWeekStart] = useState<string>(() => upcomingSunday());
    const [validationError, setValidationError] = useState<string | null>(null);
    const isSupported = supportsExtension();

    const extensionQuery = useQuery({
        queryKey: ['mishmarotExtension'],
        queryFn: isExtensionInstalled,
        enabled: active && isSupported,
        // It may have been installed since the last look
        staleTime: 0,
        gcTime: 0,
    });

    const departmentsQuery = useQuery({
        queryKey: ['mishmarotDepartments'],
        queryFn: async () => {
            const listed = await listMishmarotDepartments();
            store(DEPARTMENTS_KEY, JSON.stringify(listed));
            return listed;
        },
        initialData: storedDepartments,
        // After a failure only the user starts it again ("נסה שוב"), not reopening the modal or its tab
        enabled: (query) => active && extensionQuery.data === true && query.state.status !== 'error',
        // Reading it opens a tab, so only once, or when the user asks
        staleTime: Infinity,
        retry: false,
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
    });
    const departments = departmentsQuery.data ?? NO_DEPARTMENTS;
    const [chosenDepartment, setChosenDepartment] = useState(() => readStored(choiceKey(locationId)) ?? '');
    const departmentId = departments.find(({ id }) => id === chosenDepartment)?.id
        ?? (departments.length === 1 ? departments[0].id : '');

    const chooseDepartment = (id: string) => {
        setChosenDepartment(id);
        store(choiceKey(locationId), id);
    };

    const mutation = useMutation({
        mutationFn: async (sunday: string) => {
            const { html, switchedBack } = await readMishmarotWeek(sunday, departmentId || null);
            if (!switchedBack) {
                notify.warning(
                    'Mishmarot נשאר מחובר למחלקה שסונכרנה',
                    'לפני שממשיכים לעבוד ב-Mishmarot, יש להתחבר שוב למחלקה הקודמת.',
                );
            }
            const file = new File([html], 'mishmarot.html', { type: 'text/html' });
            return importConstraintsFromHtml(file, 'mishmarot', sunday, locationId);
        },
        onSuccess: (result) => {
            if (isCleanImport(result)) {
                const department = result.department ? ` (מחלקה: ${result.department})` : '';
                notify.success(
                    'האילוצים סונכרנו מ-Mishmarot',
                    `עודכנו אילוצים עבור ${result.processed_employees_count} עובדים${department}.`,
                );
            }
            if (result.processed_employees_count > 0) return invalidateConstraintViews(queryClient);
        },
        onError: (error) => logError('Failed to sync constraints from Mishmarot:', error),
    });

    /** Runs the sync. Returns true for a clean sync, so the modal can close. */
    const sync = async (): Promise<boolean> => {
        const missing = departments.length > 0 && !departmentId ? 'יש לבחור מחלקה ב-Mishmarot.'
            : !weekStart ? 'יש לבחור את תאריך תחילת השבוע.' : null;
        if (missing) {
            mutation.reset();
            setValidationError(missing);
            return false;
        }
        setValidationError(null);
        try {
            return isCleanImport(await mutation.mutateAsync(sundayOf(weekStart)));
        } catch {
            return false;
        }
    };

    const result: ImportConstraintsResult | null =
        mutation.data && !isCleanImport(mutation.data) ? mutation.data : null;

    return {
        isSupported,
        isChecking: extensionQuery.isLoading,
        isInstalled: extensionQuery.data === true,
        checkAgain: () => void extensionQuery.refetch(),
        departments,
        departmentId,
        chooseDepartment,
        isLoadingDepartments: departmentsQuery.isFetching,
        departmentsError: departmentsQuery.error ? listMessageOf(departmentsQuery.error) : null,
        reloadDepartments: () => void departmentsQuery.refetch(),
        weekStart,
        setWeekStart,
        sync,
        isSyncing: mutation.isPending,
        error: validationError ?? (mutation.error ? messageOf(mutation.error) : null),
        result,
    };
}

export type MishmarotSync = ReturnType<typeof useMishmarotSync>;
