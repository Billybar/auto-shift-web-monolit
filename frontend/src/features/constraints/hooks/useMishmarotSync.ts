// src/features/constraints/hooks/useMishmarotSync.ts
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { importConstraintsFromHtml } from '@/api/constraints';
import { logError } from '@/api/errors';
import { mishmarotMessageOf, useMishmarotDepartments } from '@/hooks/useMishmarotDepartments';
import { sundayOf, upcomingSunday } from '@/lib/dates';
import { readMishmarotWeek } from '@/lib/mishmarotExtension';
import { notify } from '@/lib/notify';
import type { ImportConstraintsResult } from '@/types';
import { invalidateConstraintViews } from './constraintCaches';
import { isCleanImport } from './useImportConstraints';

/**
 * The constraints sync from Mishmarot: the browser extension reads the chosen week from the user's own
 * signed-in Mishmarot, for the department picked for this location, and the page it returns goes through the
 * regular HTML import. A clean sync shows a toast; one that needs explaining is kept as `result`. Mount it
 * once per opening. While `active` is false (another tab of the modal is shown) it doesn't look for the extension.
 */
export function useMishmarotSync(locationId: number, active: boolean) {
    const queryClient = useQueryClient();
    const [weekStart, setWeekStart] = useState<string>(() => upcomingSunday());
    const [validationError, setValidationError] = useState<string | null>(null);
    const mishmarot = useMishmarotDepartments(locationId, active);
    const { departmentId } = mishmarot;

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
        const missing = mishmarot.needsDepartment ? 'יש לבחור מחלקה ב-Mishmarot.'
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
        mishmarot,
        weekStart,
        setWeekStart,
        sync,
        isSyncing: mutation.isPending,
        error: validationError ?? (mutation.error ? mishmarotMessageOf(mutation.error) : null),
        result,
    };
}

export type MishmarotSync = ReturnType<typeof useMishmarotSync>;
