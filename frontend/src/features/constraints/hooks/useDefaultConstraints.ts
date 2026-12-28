// src/features/constraints/hooks/useDefaultConstraints.ts
import { useCallback, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { saveDefaultConstraints } from '@/api/constraints';
import { defaultConstraintsQuery, employeeConstraintsKey } from '@/api/queries';
import { loadStatus } from '@/api/query';
import { notify } from '@/lib/notify';
import type { DefaultConstraint, DefaultLongShiftMark } from '@/types';
import { toggleInList, toggleLongInList, withoutBlocked } from './tapCycle';
import { constraintBoardKey } from './useWeeklyConstraints';

interface UseDefaultConstraintsProps {
    employeeId: number | undefined;
    isManager: boolean;
}

// The user's unsaved edits of the default week
interface DefaultsDraft {
    constraints: DefaultConstraint[];
    // The cells the employee can usually work as a long (12-hour) shift
    longShifts: DefaultLongShiftMark[];
}

const NO_DEFAULTS: DefaultsDraft = { constraints: [], longShifts: [] };

/**
 * The employee's default week ("אילוצים קבועים"): the marks every week they haven't saved starts with.
 */
export const useDefaultConstraints = ({ employeeId, isManager }: UseDefaultConstraintsProps) => {
    const queryClient = useQueryClient();
    const query = useQuery(defaultConstraintsQuery(employeeId));
    const { data } = query;
    const server = useMemo<DefaultsDraft | undefined>(
        () => data && { constraints: data.constraints, longShifts: data.long_shifts },
        [data]
    );
    // Saving replaces the whole default week, so a failed load blocks saving
    const { isLoading, loadError } = loadStatus(query);

    // Edits stay on top of the loaded week until saved, so a refetch never overwrites them
    const [draft, setDraft] = useState<DefaultsDraft | null>(null);
    const shown = draft ?? server ?? NO_DEFAULTS;

    /** Moves the cell (a board row on a day of the week) to its next mark. */
    const toggleDefault = useCallback((dayOfWeek: number, groupId: number) => {
        if (!server) return;
        setDraft(prev => {
            const base = prev ?? server;
            return {
                // Kept on a "cannot work" cell until the save, as on the week's board
                longShifts: base.longShifts,
                constraints: toggleInList(
                    base.constraints,
                    c => c.day_of_week === dayOfWeek && c.group_id === groupId,
                    type => ({ group_id: groupId, day_of_week: dayOfWeek, constraint_type: type }),
                    isManager
                ),
            };
        });
    }, [isManager, server]);

    /** Turns the cell's "can work a long shift" mark on or off; its constraint stays. Not on a "cannot work" cell. */
    const toggleDefaultLongShift = useCallback((dayOfWeek: number, groupId: number) => {
        if (!server) return;
        const isCell = (mark: { day_of_week: number; group_id: number }) =>
            mark.day_of_week === dayOfWeek && mark.group_id === groupId;
        setDraft(prev => {
            const base = prev ?? server;
            const longShifts = toggleLongInList(
                base.longShifts, base.constraints, isCell, { group_id: groupId, day_of_week: dayOfWeek }
            );
            return longShifts === base.longShifts ? prev : { constraints: base.constraints, longShifts };
        });
    }, [server]);

    const saveMutation = useMutation({
        mutationFn: (week: { employeeId: number; shown: DefaultsDraft }) =>
            saveDefaultConstraints(week.employeeId, {
                constraints: week.shown.constraints,
                long_shifts: withoutBlocked(
                    week.shown.longShifts,
                    week.shown.constraints,
                    (a, b) => a.day_of_week === b.day_of_week && a.group_id === b.group_id
                ),
            }),
        onSuccess: (response, week) => {
            queryClient.setQueryData(defaultConstraintsQuery(week.employeeId).queryKey, response);
            // Weeks that still show the defaults now show the new ones
            void queryClient.invalidateQueries({ queryKey: constraintBoardKey(week.employeeId) });
            void queryClient.invalidateQueries({ queryKey: employeeConstraintsKey(week.employeeId) });
        },
    });

    /** Saves the default week and reports the result to the user. Returns true when saved. */
    const saveDefaults = async (): Promise<boolean> => {
        if (!employeeId || !server) return false;
        try {
            await saveMutation.mutateAsync({ employeeId, shown });
            // Edits made while saving stay unsaved
            setDraft(current => (current === draft ? null : current));
            notify.success('האילוצים הקבועים נשמרו', 'כל שבוע שעוד לא נשמר יתחיל מהם');
            return true;
        } catch (err) {
            notify.error(err, 'שמירת האילוצים הקבועים נכשלה');
            return false;
        }
    };

    const { refetch } = query;
    const reload = useCallback(async () => { await refetch(); }, [refetch]);

    return {
        defaults: shown.constraints,
        longShifts: shown.longShifts,
        isLoading,
        loadError,
        isSubmitting: saveMutation.isPending,
        toggleDefault,
        toggleDefaultLongShift,
        saveDefaults,
        reload,
    };
};
