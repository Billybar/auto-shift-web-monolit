// src/features/schedule/hooks/useScheduleCopies.ts
import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { logError, toAppError } from '@/api/errors';
import type { AppError, ErrorMessageOverrides } from '@/api/errors';
import { loadStatus } from '@/api/query';
import { createScheduleCopy, deleteScheduleCopy, getScheduleCopies, loadScheduleCopy } from '@/api/scheduleCopies';
import type { NewScheduleCopy } from '@/api/scheduleCopies';
import type { Employee, ScheduleCopy, ScheduleCopyBoard, SkippedCopyCard } from '@/types';
import { formatDayLabel } from './scheduleLabels';
import type { NameLookups } from './scheduleLabels';

/** Copies per location and week, beside the real schedule (MAX_SCHEDULE_COPIES on the server). */
export const MAX_SCHEDULE_COPIES = 2;

const NO_COPIES: ScheduleCopy[] = [];

const scheduleCopiesQuery = (locationId: number | null, weekStart: string) => queryOptions({
    queryKey: ['scheduleCopies', locationId, weekStart],
    queryFn: () => getScheduleCopies(locationId!, weekStart),
    enabled: !!locationId,
});

/** "used/limit" for the toolbar button; null until the list loads. Employees may not read it. */
export function useScheduleCopiesUsage(locationId: number | null, weekStart: string, isStaff: boolean): string | null {
    const { data } = useQuery({ ...scheduleCopiesQuery(locationId, weekStart), enabled: !!locationId && isStaff });
    return data ? `${data.length}/${MAX_SCHEDULE_COPIES}` : null;
}

const SKIP_REASONS: Record<SkippedCopyCard['reason'], string> = {
    employee_gone: 'העובד כבר לא פעיל באתר',
    shift_gone: 'המשמרת נמחקה',
    position_gone: 'התפקיד נמחק',
};

/** One line for a card the loaded copy couldn't bring back: who, when, which shift, and why. */
export const describeSkippedCard = (card: SkippedCopyCard, names: NameLookups, employeesMap: Record<number, Employee>): string =>
    [
        employeesMap[card.employee_id] ? names.employeeName(card.employee_id) : 'עובד שנמחק',
        formatDayLabel(card.date),
        card.reason !== 'shift_gone' && names.shiftName(card.shift_id),
        SKIP_REASONS[card.reason],
    ].filter(Boolean).join(' · ');

const ERROR_MESSAGES: ErrorMessageOverrides = {
    byStatus: { 404: 'העותק כבר לא קיים. ייתכן שמשתמש אחר מחק או החליף אותו.' },
    byCode: { schedule_concurrent_edit: 'משתמש אחר שמר עותק באותו רגע. הרשימה עודכנה, נסה שוב.' },
};

/**
 * The saved copies of a week's schedule: the list, and saving, loading and deleting a copy.
 * Nothing here touches the real schedule. Mount it once per opening of the dialog, so an old failure
 * isn't shown again.
 */
export function useScheduleCopies(locationId: number, weekStart: string) {
    const queryClient = useQueryClient();
    const listOptions = scheduleCopiesQuery(locationId, weekStart);
    const listQuery = useQuery(listOptions);
    const copies = listQuery.data ?? NO_COPIES;

    // After a failure too: it usually means the list on screen is out of date
    const refreshList = () => queryClient.invalidateQueries({ queryKey: listOptions.queryKey });

    const saveMutation = useMutation({
        mutationFn: (copy: NewScheduleCopy) => createScheduleCopy(locationId, weekStart, copy),
        onError: (error) => logError('Failed to save a schedule copy:', error),
        onSettled: refreshList,
    });
    const loadMutation = useMutation({
        mutationFn: loadScheduleCopy,
        onError: (error) => {
            logError('Failed to load a schedule copy:', error);
            return refreshList();
        },
    });
    const deleteMutation = useMutation({
        mutationFn: deleteScheduleCopy,
        onError: (error) => logError('Failed to delete a schedule copy:', error),
        onSettled: refreshList,
    });

    // One message at a time: a new action clears the last one's failure
    const resetErrors = () => [saveMutation, loadMutation, deleteMutation].forEach(mutation => mutation.reset());

    /** Saves the board as a copy. Returns false when it failed (see `failure`). */
    const save = async (copy: NewScheduleCopy): Promise<boolean> => {
        resetErrors();
        try {
            await saveMutation.mutateAsync(copy);
            return true;
        } catch {
            return false;
        }
    };

    /** The copy's cards, or null when it failed (see `failure`). */
    const load = async (copyId: number): Promise<ScheduleCopyBoard | null> => {
        resetErrors();
        try {
            return await loadMutation.mutateAsync(copyId);
        } catch {
            return null;
        }
    };

    const remove = async (copyId: number): Promise<void> => {
        resetErrors();
        try {
            await deleteMutation.mutateAsync(copyId);
        } catch {
            // Shown as `failure`
        }
    };

    const failures: [string, unknown][] = [
        ['שמירת העותק נכשלה', saveMutation.error],
        ['טעינת העותק נכשלה', loadMutation.error],
        ['מחיקת העותק נכשלה', deleteMutation.error],
    ];
    const failed = failures.find(([, error]) => error);
    const failure: { title: string; error: AppError } | null =
        failed ? { title: failed[0], error: toAppError(failed[1], ERROR_MESSAGES) } : null;

    return {
        copies,
        isFull: copies.length >= MAX_SCHEDULE_COPIES,
        ...loadStatus(listQuery),
        reload: () => void listQuery.refetch(),
        save,
        isSaving: saveMutation.isPending,
        load,
        // The copy being loaded, for its button's spinner
        loadingId: loadMutation.isPending ? loadMutation.variables : null,
        remove,
        isBusy: saveMutation.isPending || loadMutation.isPending || deleteMutation.isPending,
        failure,
    };
}
